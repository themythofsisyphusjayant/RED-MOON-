"""Qasida language server (qasida lsp).

Speaks LSP over stdio with Content-Length framing. Supported:
  initialize -> capabilities (full sync, completion, hover, definition,
                documentSymbol, workspaceSymbol, formatting, references,
                rename + prepareRename)
  textDocument/didOpen, didChange, didClose -> publishDiagnostics from
    the real Qasida checker (with import resolution when uri is file://)
  textDocument/completion -> keywords, builtins, file + imported symbols,
    local bindings, and struct fields/methods after '.'
  textDocument/hover -> signatures (with capabilities/needs/fails
    clauses), doc comments, contracts, invariants,
    effect/capabilities/needs/fails/assurance declarations, local types
  textDocument/signatureHelp -> callee signature (same clauses) with
    parameters and the active parameter at the call site
  textDocument/definition -> functions, structs, enums, traits, impl
    methods, aliases, newtypes, and imported files/symbols
  textDocument/documentSymbol -> outline view with nested children
  workspace/symbol -> search symbols across open docs and imports
  textDocument/formatting -> canonical output via forge_lang.pretty
  textDocument/references -> token-accurate in-document references
  textDocument/prepareRename & textDocument/rename -> cross-file token-
    accurate rename across open docs and resolved imports
  shutdown, exit
"""
import json
import os
import re
import sys
from urllib.parse import unquote, urlparse

from . import ast_nodes as A
from .checker import BUILTINS
from .docgen import format_fn_signature, leading_comments
from .errors import ForgeError
from .lexer import KEYWORDS as LEXER_KEYWORDS
from .lexer import tokenize
from .parser import Parser
from .pretty import fmt_expr, format_source

KEYWORDS = LEXER_KEYWORDS | {"scope", "fails"}
_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_STDLIB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stdlib")


def _uri_to_path(uri):
    if not uri or not uri.startswith("file://"):
        return None
    return unquote(urlparse(uri).path)


def _path_to_uri(path):
    return "file://" + os.path.abspath(path)


def _resolve_import_path(imp, doc_uri=None):
    candidates = []
    doc_path = _uri_to_path(doc_uri)
    if doc_path:
        candidates.append(os.path.join(os.path.dirname(doc_path), imp))
    candidates.append(os.path.join(os.getcwd(), imp))
    candidates.append(os.path.join(_STDLIB_DIR, os.path.basename(imp)))
    return next((os.path.abspath(c) for c in candidates if os.path.isfile(c)), None)


def _parse_safe(text):
    try:
        return Parser(tokenize(text)).parse_program()
    except Exception:  # noqa: BLE001 - partial/invalid buffer during editing
        return None


def _load_imports(prog, doc_uri=None):
    """Return list of (path, source, parsed_program) for resolvable imports."""
    out = []
    seen = set()
    for imp in (getattr(prog, "imports", None) or []):
        path = _resolve_import_path(imp, doc_uri)
        if not path or path in seen:
            continue
        seen.add(path)
        try:
            with open(path, encoding="utf-8") as f:
                src = f.read()
            sub = _parse_safe(src)
            if sub is not None:
                out.append((path, src, sub))
        except OSError:
            continue
    return out


def _word_at(text, line, character):
    """Return identifier under 0-based (line, character), or ('', 0, 0)."""
    lines = text.splitlines()
    if line < 0 or line >= len(lines):
        return "", 0, 0
    row = lines[line]
    pos = max(0, min(character, len(row)))
    for m in _IDENT_RE.finditer(row):
        if m.start() <= pos <= m.end():
            return m.group(0), m.start(), m.end()
    return "", pos, pos


def _import_at(text, line, character):
    """If cursor lies inside an import \"...\" string, return the import path."""
    lines = text.splitlines()
    if line < 0 or line >= len(lines):
        return None
    m = re.search(r'\bimport\s+"([^"]+)"', lines[line])
    if m and m.start(1) <= character <= m.end(1):
        return m.group(1)
    return None


def _dot_receiver_at(text, line, character):
    """If cursor is right after `<ident>.` (with optional prefix), return ident."""
    lines = text.splitlines()
    if line < 0 or line >= len(lines):
        return None
    m = re.search(r"([A-Za-z_][A-Za-z0-9_]*)\.[A-Za-z0-9_]*$", lines[line][:character])
    return m.group(1) if m else None


def _walk_locals(block, out):
    """Collect (name, type_hint, line, col) from bindings inside a block."""
    if not block:
        return
    for stmt in getattr(block, "stmts", None) or []:
        _walk_stmt_locals(stmt, out)


def _walk_stmt_locals(stmt, out):
    if isinstance(stmt, A.Let):
        out.append((stmt.name, stmt.ann or _infer_simple_type(stmt.expr), stmt.line, stmt.col))
    elif isinstance(stmt, A.For):
        out.append((stmt.name, "int", stmt.line, stmt.col))
        _walk_locals(stmt.body, out)
    elif isinstance(stmt, (A.While, A.Scope)):
        _walk_locals(stmt.body, out)
    elif isinstance(stmt, A.If):
        _walk_locals(stmt.then, out)
        _walk_locals(stmt.els, out)
    elif isinstance(stmt, A.Match):
        for _pat, arm_body in stmt.arms:
            _walk_locals(arm_body, out)


def _infer_simple_type(expr):
    mapping = {
        A.IntLit: "int",
        A.FloatLit: "float",
        A.StrLit: "str",
        A.BoolLit: "bool",
    }
    if isinstance(expr, A.StructLit):
        return expr.name
    return mapping.get(type(expr))


def _all_methods(prog):
    return [m for idf in (prog.impls or []) for m in idf.methods]


def _fn_in_line(prog, line1):
    """Return the FuncDef (or impl method) closest above/containing 1-based line1."""
    candidates = [fn for fn in list(prog.funcs) + _all_methods(prog) if (fn.line or 0) <= line1]
    return max(candidates, key=lambda fn: fn.line or 0, default=None)


def _local_bindings(prog, line0):
    fn = _fn_in_line(prog, line0 + 1)
    if fn is None:
        return []
    out = [(pname, ptype, fn.line, fn.col) for pname, ptype in fn.params]
    _walk_locals(fn.body, out)
    return out


def _fn_meta_lines(fn):
    meta = []
    req = getattr(fn, "requires", None)
    ens = getattr(fn, "ensures", None)
    eff = getattr(fn, "effect", None) or getattr(fn, "file_effect", None)
    caps = getattr(fn, "capabilities", None)
    assur = getattr(fn, "assurance", None) or getattr(fn, "file_assurance", None)
    fails = getattr(fn, "fails", None)
    needs = getattr(fn, "needs", None)
    if req is not None:
        meta.append(f"- **requires:** `{fmt_expr(req)}`")
    if ens is not None:
        meta.append(f"- **ensures:** `{fmt_expr(ens)}`")
    if eff is not None:
        meta.append(f"- **effect:** `{eff}`")
    if isinstance(caps, list):
        meta.append(f"- **capabilities:** `{'none' if not caps else ', '.join(caps)}`")
    elif caps is not None:
        meta.append(f"- **capabilities:** `{caps}`")
    if needs:
        meta.append("- **needs:** `{ " + ", ".join(needs) + " }`")
    if fails is not None:
        meta.append("- **fails:** `{" + ", ".join(fails) + "}`")
    if assur is not None:
        meta.append(f"- **assurance:** `{assur}`")
    return meta


def _fn_hover_md(fn, source):
    parts = [f"```qasida\n{format_fn_signature(fn)}\n```"]
    doc = leading_comments(source, fn.line)
    if doc:
        parts.append(doc)
    meta = _fn_meta_lines(fn)
    if meta:
        parts.append("\n".join(meta))
    return "\n\n".join(parts)


def _md_hover(value):
    return {"contents": {"kind": "markdown", "value": value}}


def _symbol_range(line1, col1, name):
    l0 = max(0, (line1 or 1) - 1)
    c0 = max(0, (col1 or 1) - 1)
    return {
        "start": {"line": l0, "character": c0},
        "end": {"line": l0, "character": c0 + max(1, len(name))},
    }


def _location(uri, line1, col1, name_len=1):
    return {
        "uri": uri,
        "range": _symbol_range(line1, col1, "x" * max(1, name_len)),
    }


def _single_diag(message, line1=1, col1=1):
    l0 = max(0, (line1 or 1) - 1)
    c0 = max(0, (col1 or 1) - 1)
    return [{
        "range": {"start": {"line": l0, "character": c0},
                  "end": {"line": l0, "character": c0 + 1}},
        "severity": 1,
        "source": "qasida",
        "message": message,
    }]


def _merge_imports_for_check(prog, uri):
    from .compiler import load_program
    seen = set()
    doc_path = _uri_to_path(uri)
    if doc_path:
        seen.add(os.path.realpath(doc_path))
    buckets = [list(prog.funcs), list(prog.structs or []), list(prog.enums or []),
               list(prog.traits or []), list(prog.impls or []),
               list(prog.aliases or []), list(prog.newtypes or [])]
    for imp in prog.imports:
        found = _resolve_import_path(imp, uri)
        if found is None:
            return None, imp
        sub = load_program(found, seen)
        for idx, attr in enumerate(("funcs", "structs", "enums", "traits", "impls", "aliases", "newtypes")):
            buckets[idx].extend(getattr(sub, attr, None) or [])
    return A.Program([], *buckets), None


def diagnostics_for(text, uri=None):
    """Return a list of LSP diagnostic dicts (0-based lines), incrementally cached."""
    from .cache import GLOBAL_CACHE
    base_dir = os.path.dirname(_uri_to_path(uri)) if uri else os.getcwd()

    def _compute():
        # #360: recovery collects multiple independent errors in
        # one pass; #346 warnings ride along at severity 2.
        try:
            prog = Parser(tokenize(text)).parse_program()
        except ForgeError:
            prog = None
        try:
            if prog is not None and prog.imports:
                merged, missing = _merge_imports_for_check(prog, uri)
                if missing is not None:
                    return _single_diag(f"import not found: {missing}")
                from .checker import check_multi
                from .diagnostics import (
                    collect_warnings,
                    comptime_errors,
                    minimize,
                )
                _eff, _cap, errors = check_multi(merged,
                                                 require_main=False)
                diags = minimize(list(errors) + comptime_errors(merged))
                from .diagnostics import suppress_explained_warnings
                diags += suppress_explained_warnings(
                    collect_warnings(merged), diags)
            else:
                from .diagnostics import collect_diagnostics
                result = collect_diagnostics(text, require_main=False)
                diags = result["errors"] + result["warnings"]
            out = []
            for e in diags:
                if "must define fn main" in e.message:
                    continue
                l0 = max(0, (e.line or 1) - 1)
                c0 = max(0, (e.col or 1) - 1)
                out.append({
                    "range": {"start": {"line": l0, "character": c0},
                              "end": {"line": l0, "character": c0 + 1}},
                    "severity": 2 if e.severity == "warning" else 1,
                    "source": "qasida",
                    "code": e.code,
                    "message": e.message,
                })
            return out
        except Exception as e:  # noqa: BLE001 - never crash the editor on a weird file
            return _single_diag(f"qasida: {e}")

    return GLOBAL_CACHE.lsp_diagnostics(uri, text, base_dir, _compute)


def _repair_for_dot_completion(text, line):
    lines = text.splitlines()
    if not (0 <= line < len(lines)):
        return None
    repaired = list(lines)
    repaired[line] = ""
    prog = _parse_safe("\n".join(repaired))
    if prog is not None:
        return prog
    repaired[line] = re.sub(r"([A-Za-z_][A-Za-z0-9_]*)\.[A-Za-z0-9_]*\s*$", "0;", lines[line])
    return _parse_safe("\n".join(repaired))


def _dot_completions(prog, recv, line, uri):
    recv_type = next(
        (ltype for lname, ltype, _ln, _cl in _local_bindings(prog, line) if lname == recv and ltype),
        None,
    )
    if not recv_type:
        return []
    base = recv_type.split("<", 1)[0]
    items, seen = [], set()
    progs = [prog] + [sub for _p, _s, sub in _load_imports(prog, uri)]
    structs = {}
    for p in progs:
        for sd in (p.structs or []):
            structs.setdefault(sd.name, sd)
    # #111: promoted members complete too -- outer struct
    # first (it wins), then embedded structs transitively.
    order, queue = [], [base]
    while queue:
        name = queue.pop(0)
        if name in order or name not in structs:
            continue
        order.append(name)
        queue.extend(getattr(structs[name], "embeds", None) or [])
    for name in order:
        sd = structs[name]
        _add_unique(items, seen, ((fn, 5, ft) for fn, ft in sd.fields))
        for p in progs:
            for idf in (p.impls or []):
                if idf.struct == name:
                    _add_unique(items, seen, ((m.name, 2, format_fn_signature(m)) for m in idf.methods))
    return items


def _add_unique(items, seen, entries):
    for label, kind, detail in entries:
        if label in seen:
            continue
        item = {"label": label, "kind": kind}
        if detail:
            item["detail"] = detail
        items.append(item)
        seen.add(label)


def _program_completion_entries(p):
    for fn in p.funcs:
        yield fn.name, 3, format_fn_signature(fn)
    for sd in (p.structs or []):
        yield sd.name, 22, "struct"
    for ed in (p.enums or []):
        yield ed.name, 13, "enum"
    for td in (p.traits or []):
        yield td.name, 11, "trait"
    for ad in (p.aliases or []):
        yield ad.name, 22, f"type = {ad.target}"
    for nd in (p.newtypes or []):
        yield nd.name, 22, f"newtype = {nd.target}"


def completions_for(text, line=None, character=None, uri=None):
    prog = _parse_safe(text)
    if prog is None and line is not None and character is not None:
        prog = _repair_for_dot_completion(text, line)
    if prog is not None and line is not None and character is not None:
        recv = _dot_receiver_at(text, line, character)
        if recv:
            dot_items = _dot_completions(prog, recv, line, uri)
            if dot_items:
                return dot_items
    items, seen = [], set()
    _add_unique(items, seen, ((w, 14, None) for w in sorted(KEYWORDS)))
    _add_unique(items, seen, ((w, 3, None) for w in sorted(BUILTINS)))
    if prog is None:
        return items
    if line is not None:
        _add_unique(items, seen, ((n, 6, t) for n, t, _ln, _cl in _local_bindings(prog, line)))
    for p in [prog] + [sub for _p, _s, sub in _load_imports(prog, uri)]:
        _add_unique(items, seen, _program_completion_entries(p))
    return items


def _struct_hover_md(sd, src):
    embeds = set(getattr(sd, "embeds", None) or [])
    fields = "\n".join(
        f"    embed {ft};" if fn in embeds and fn == ft
        else f"    {fn}: {ft};"
        for fn, ft in sd.fields)
    block = f"struct {sd.name} {{\n{fields}\n}}" if fields else f"struct {sd.name} {{}}"
    parts = [f"```qasida\n{block}\n```"]
    doc = leading_comments(src, sd.line)
    if doc:
        parts.append(doc)
    inv = getattr(sd, "invariant", None)
    if inv is not None:
        parts.append(f"- **invariant:** `{fmt_expr(inv)}`")
    return "\n\n".join(parts)


def _type_decl_hover_md(word, src, p):
    for ed in (p.enums or []):
        if ed.name == word:
            doc = leading_comments(src, ed.line)
            head = f"```qasida\nenum {ed.name} {{ {', '.join(ed.variants)} }}\n```"
            return f"{head}\n\n{doc}" if doc else head
    for attr, kw in (("aliases", "type"), ("newtypes", "newtype")):
        for td in (getattr(p, attr, None) or []):
            if td.name == word:
                return f"```qasida\n{kw} {td.name} = {td.target};\n```"
    return None


def _lookup_hover_in_prog(word, src, p):
    for fn in list(p.funcs) + _all_methods(p):
        if fn.name == word:
            return _fn_hover_md(fn, src)
    for sd in (p.structs or []):
        if sd.name == word:
            return _struct_hover_md(sd, src)
    return _type_decl_hover_md(word, src, p)


def hover_for(text, line, character, uri=None):
    """Return an LSP Hover dict for the symbol at (line, character), or None."""
    word, _s, _e = _word_at(text, line, character)
    if not word:
        return None
    prog = _parse_safe(text)
    if prog is not None:
        local = next(
            ((n, t) for n, t, _ln, _cl in reversed(_local_bindings(prog, line)) if n == word and t),
            None,
        )
        if local is not None:
            return _md_hover(f"```qasida\nlet {local[0]}: {local[1]}\n```")
        sources = [(text, prog)] + [(ss, sp) for _p, ss, sp in _load_imports(prog, uri)]
        for src, p in sources:
            md = _lookup_hover_in_prog(word, src, p)
            if md is not None:
                return _md_hover(md)
    if word in BUILTINS:
        return _md_hover(f"```qasida\nbuiltin {word}(...)\n```")
    if word in KEYWORDS:
        return _md_hover(f"keyword `{word}`")
    return None


def _call_site_at(text, line, character):
    """(callee name, active parameter index) for the innermost call
    whose argument list contains (line, character), else None.
    Scans backwards from the cursor tracking bracket depth and
    skipping string literals; commas at the call's own depth count
    parameters. Comments and char literals are not special-cased
    (Qasida has no char literal; a // comment above the cursor with
    unbalanced brackets can mislead it -- hover still works)."""
    lines = text.splitlines()
    if line >= len(lines):
        return None
    upto = "\n".join(lines[:line] + [lines[line][:character]])
    depth = 0
    commas = 0
    i = len(upto) - 1
    while i >= 0:
        ch = upto[i]
        if ch == '"':
            i -= 1
            while i >= 0 and upto[i] != '"':
                if upto[i] == "\\":
                    i -= 1
                i -= 1
        elif ch in ")]}":
            depth += 1
        elif ch in "([{":
            if depth == 0:
                if ch != "(":
                    return None
                j = i - 1
                while j >= 0 and upto[j] in " \t\n":
                    j -= 1
                k = j
                while k >= 0 and (upto[k].isalnum() or upto[k] == "_"):
                    k -= 1
                name = upto[k + 1:j + 1]
                return (name, commas) if name else None
            depth -= 1
        elif ch == "," and depth == 0:
            commas += 1
        i -= 1
    return None


def signature_help_for(text, line, character, uri=None):
    """Return an LSP SignatureHelp dict for the call at the cursor,
    or None. The label is format_fn_signature, so capabilities /
    needs / fails clauses surface exactly as in hover."""
    site = _call_site_at(text, line, character)
    if site is None:
        return None
    name, active = site
    prog = _parse_safe(text)
    if prog is None:
        return None
    for _path, _src, p in [(None, text, prog)] + _load_imports(prog, uri):
        for fn in list(p.funcs) + _all_methods(p):
            if fn.name == name:
                params = [{"label": f"{n}: {t}"} for n, t in fn.params]
                return {
                    "signatures": [{
                        "label": format_fn_signature(fn),
                        "parameters": params,
                    }],
                    "activeSignature": 0,
                    "activeParameter": min(active, max(0, len(params) - 1)),
                }
    return None


def _iter_top_defs(prog):
    for fn in prog.funcs:
        yield fn.name, fn.line, fn.col
    for attr in ("structs", "enums", "traits", "aliases", "newtypes"):
        for node in (getattr(prog, attr, None) or []):
            yield node.name, node.line, node.col
    for m in _all_methods(prog):
        yield m.name, m.line, m.col


def definition_for(text, line, character, uri="file:///document.fg"):
    """Return an LSP Location dict for the definition of the symbol at cursor."""
    imp = _import_at(text, line, character)
    if imp:
        resolved = _resolve_import_path(imp, uri)
        return _location(_path_to_uri(resolved), 1, 1, 1) if resolved else None
    word, _s, _e = _word_at(text, line, character)
    prog = _parse_safe(text) if word else None
    if not word or prog is None:
        return None
    for lname, _lt, ln, cl in _local_bindings(prog, line):
        if lname == word and ln:
            return _location(uri, ln, cl, len(word))
    targets = [(uri, prog)] + [(_path_to_uri(path), sub) for path, _s, sub in _load_imports(prog, uri)]
    for target_uri, p in targets:
        for name, ln, cl in _iter_top_defs(p):
            if name == word:
                return _location(target_uri, ln, cl, len(word))
    return None


def _make_doc_symbol(name, kind, line, col, detail="", children=None):
    r = _symbol_range(line, col, name)
    sym = {"name": name, "kind": kind, "range": r, "selectionRange": r}
    if detail:
        sym["detail"] = detail
    if children is not None:
        sym["children"] = children
    return sym


def document_symbols_for(text):
    """Return LSP DocumentSymbol entries for the outline view."""
    prog = _parse_safe(text)
    if prog is None:
        return []
    syms = [
        _make_doc_symbol(
            sd.name, 23, sd.line, sd.col,
            children=[_make_doc_symbol(fn, 8, sd.line, sd.col, ft) for fn, ft in sd.fields],
        )
        for sd in (prog.structs or [])
    ]
    syms.extend(
        _make_doc_symbol(
            ed.name, 10, ed.line, ed.col,
            children=[_make_doc_symbol(v, 22, ed.line, ed.col) for v in ed.variants],
        )
        for ed in (prog.enums or [])
    )
    syms.extend(_make_doc_symbol(td.name, 11, td.line, td.col, children=[]) for td in (prog.traits or []))
    syms.extend(_make_doc_symbol(ad.name, 26, ad.line, ad.col, ad.target) for ad in (prog.aliases or []))
    syms.extend(_make_doc_symbol(nd.name, 23, nd.line, nd.col, nd.target) for nd in (prog.newtypes or []))
    syms.extend(_make_doc_symbol(fn.name, 12, fn.line, fn.col, format_fn_signature(fn)) for fn in prog.funcs)
    for idf in (prog.impls or []):
        label = f"impl {idf.trait} for {idf.struct}" if idf.trait else f"impl {idf.struct}"
        children = [_make_doc_symbol(m.name, 6, m.line, m.col, format_fn_signature(m)) for m in idf.methods]
        syms.append(_make_doc_symbol(label, 5, idf.line, idf.col, children=children))
    return syms


def workspace_symbols_for(docs, query=""):
    """Search symbols across all open documents and their resolved imports."""
    q = (query or "").lower()
    out = []
    seen = set()
    kind_map = {"funcs": 12, "structs": 23, "enums": 10, "traits": 11, "aliases": 26, "newtypes": 23}
    for uri, text in docs.items():
        prog = _parse_safe(text)
        if prog is None:
            continue
        sources = [(uri, prog)] + [(_path_to_uri(p), sub) for p, _s, sub in _load_imports(prog, uri)]
        for src_uri, p in sources:
            for attr, kind in kind_map.items():
                for node in (getattr(p, attr, None) or []):
                    key = (src_uri, node.name, node.line)
                    if key in seen or (q and q not in node.name.lower()):
                        continue
                    seen.add(key)
                    out.append({"name": node.name, "kind": kind,
                                "location": _location(src_uri, node.line, node.col, len(node.name))})
    return out


def formatting_for(text):
    """Return LSP TextEdit list formatting the full document, or [] if unchanged."""
    try:
        formatted = format_source(text)
    except Exception:  # noqa: BLE001 - unparseable buffer cannot be formatted
        return []
    if formatted == text:
        return []
    lines = text.splitlines(keepends=True)
    end_line, end_char = len(lines), 0
    if lines and not lines[-1].endswith("\n"):
        end_line, end_char = len(lines) - 1, len(lines[-1])
    return [{
        "range": {"start": {"line": 0, "character": 0},
                  "end": {"line": end_line, "character": end_char}},
        "newText": formatted,
    }]


def references_for(text, line, character, uri="file:///document.fg"):
    """Return token-accurate in-document LSP Location dicts for word at cursor."""
    word, _s, _e = _word_at(text, line, character)
    if not word:
        return []
    try:
        toks = tokenize(text)
    except Exception:  # noqa: BLE001 - invalid token stream during editing
        return []
    return [_location(uri, tok.line, tok.col, len(word))
            for tok in toks if tok.kind == "IDENT" and tok.value == word]


def prepare_rename_for(text, line, character):
    """Return the renameable identifier range at cursor, or None if invalid."""
    word, start, end = _word_at(text, line, character)
    if not word or word in KEYWORDS or word in BUILTINS:
        return None
    return {
        "range": {"start": {"line": line, "character": start},
                  "end": {"line": line, "character": end}},
        "placeholder": word,
    }


def _ident_edits_in_text(text, old_name, new_name):
    try:
        toks = tokenize(text)
    except Exception:  # noqa: BLE001 - invalid token stream during editing
        return []
    return [
        {"range": _symbol_range(tok.line, tok.col, old_name), "newText": new_name}
        for tok in toks
        if tok.kind == "IDENT" and tok.value == old_name
    ]


def rename_for(docs, uri, line, character, new_name):
    """Cross-file token-accurate rename returning an LSP WorkspaceEdit or None."""
    if not _IDENT_RE.fullmatch(new_name or "") or new_name in KEYWORDS or new_name in BUILTINS:
        return None
    text = docs.get(uri, "")
    word, _s, _e = _word_at(text, line, character)
    if not word or word in KEYWORDS or word in BUILTINS:
        return None
    targets = dict(docs)
    prog = _parse_safe(text)
    if prog is not None:
        for path, src, _sub in _load_imports(prog, uri):
            targets.setdefault(_path_to_uri(path), src)
    changes = {}
    for target_uri, target_text in targets.items():
        edits = _ident_edits_in_text(target_text, word, new_name)
        if edits:
            changes[target_uri] = edits
    return {"changes": changes} if changes else None


_SEMANTIC_TOKEN_TYPES = [
    "keyword", "type", "function", "enum", "struct",
    "interface", "variable", "string", "number",
]
_SEMANTIC_TYPE_IDX = {name: i for i, name in enumerate(_SEMANTIC_TOKEN_TYPES)}
_SCALAR_TYPES = frozenset(("int", "float", "bool", "str", "void", "i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64"))


def _collect_semantic_names(text):
    prog = _parse_safe(text)
    if prog is None:
        return {}, set()
    kinds = {}
    for fn in list(prog.funcs or []) + _all_methods(prog):
        kinds[fn.name] = "function"
    for sd in (prog.structs or []):
        kinds[sd.name] = "struct"
    for ed in (prog.enums or []):
        kinds[ed.name] = "enum"
    for td in (prog.traits or []):
        kinds[td.name] = "interface"
    for td in list(prog.aliases or []) + list(prog.newtypes or []):
        kinds[td.name] = "type"
    return kinds, set()


def _classify_semantic_token(tok, decl_kinds):
    if tok.kind == "STR":
        return "string", len(str(tok.value)) + 2
    if tok.kind in ("INT", "FLOAT"):
        return "number", len(str(tok.value))
    if tok.kind == "IDENT":
        val = str(tok.value)
        if val in decl_kinds:
            return decl_kinds[val], len(val)
        if val in BUILTINS:
            return "function", len(val)
        if val in _SCALAR_TYPES:
            return "type", len(val)
        if val in KEYWORDS:
            return "keyword", len(val)
        return "variable", len(val)
    if tok.kind in KEYWORDS or (isinstance(tok.value, str) and tok.value in KEYWORDS):
        return "keyword", len(str(tok.value))
    return None, 0


def semantic_tokens_for(text):
    """Return LSP SemanticTokens delta-encoded payload for `text`."""
    try:
        toks = tokenize(text)
    except Exception:  # noqa: BLE001 - invalid token stream during editing
        return {"data": []}
    decl_kinds, _ = _collect_semantic_names(text)
    data = []
    prev_line = 0
    prev_col = 0
    for tok in toks:
        ttype, length = _classify_semantic_token(tok, decl_kinds)
        if ttype is None or length <= 0:
            continue
        ln = max(0, tok.line - 1)
        col = max(0, tok.col - 1)
        dline = ln - prev_line
        dcol = col - prev_col if dline == 0 else col
        data.extend((dline, dcol, length, _SEMANTIC_TYPE_IDX[ttype], 0))
        prev_line, prev_col = ln, col
    return {"data": data}


def read_message(stream):
    headers = {}
    while True:
        line = stream.readline()
        if not line:
            return None
        line = line.strip()
        if not line:
            break
        if b":" in line:
            key, val = line.split(b":", 1)
            headers[key.strip().lower().decode()] = val.strip().decode()
    length = int(headers.get("content-length", "0"))
    return json.loads(stream.read(length)) if length > 0 else None


def send_message(stream, obj):
    data = json.dumps(obj).encode()
    stream.write(f"Content-Length: {len(data)}\r\n\r\n".encode())
    stream.write(data)
    stream.flush()


_CAPABILITIES = {
    "textDocumentSync": 1,
    "completionProvider": {"triggerCharacters": ["."]},
    "hoverProvider": True,
    "signatureHelpProvider": {"triggerCharacters": ["(", ","]},
    "definitionProvider": True,
    "documentSymbolProvider": True,
    "workspaceSymbolProvider": True,
    "documentFormattingProvider": True,
    "referencesProvider": True,
    "renameProvider": {"prepareProvider": True},
    "semanticTokensProvider": {
        "legend": {"tokenTypes": _SEMANTIC_TOKEN_TYPES, "tokenModifiers": []},
        "full": True,
    },
}


def _handle_request(method, params, docs):
    uri = (params.get("textDocument") or {}).get("uri", "")
    pos = params.get("position") or {}
    line, char = pos.get("line", 0), pos.get("character", 0)
    handlers = {
        "initialize": lambda: {"capabilities": _CAPABILITIES,
                               "serverInfo": {"name": "qasida-lsp", "version": "0.4.0"}},
        "textDocument/completion": lambda: {
            "isIncomplete": False,
            "items": completions_for(docs.get(uri, ""), pos.get("line"), pos.get("character"), uri),
        },
        "textDocument/hover": lambda: hover_for(docs.get(uri, ""), line, char, uri),
        "textDocument/signatureHelp": lambda: signature_help_for(docs.get(uri, ""), line, char, uri),
        "textDocument/definition": lambda: definition_for(docs.get(uri, ""), line, char, uri),
        "textDocument/documentSymbol": lambda: document_symbols_for(docs.get(uri, "")),
        "workspace/symbol": lambda: workspace_symbols_for(docs, params.get("query", "")),
        "textDocument/formatting": lambda: formatting_for(docs.get(uri, "")),
        "textDocument/references": lambda: references_for(docs.get(uri, ""), line, char, uri),
        "textDocument/prepareRename": lambda: prepare_rename_for(docs.get(uri, ""), line, char),
        "textDocument/rename": lambda: rename_for(docs, uri, line, char, params.get("newName", "")),
        "textDocument/semanticTokens/full": lambda: semantic_tokens_for(docs.get(uri, "")),
    }
    fn = handlers.get(method)
    return fn() if fn is not None else None


def _handle_notification(method, params, docs, notify):
    if method == "textDocument/didOpen":
        doc = params["textDocument"]
        docs[doc["uri"]] = doc["text"]
        notify("textDocument/publishDiagnostics",
               {"uri": doc["uri"], "diagnostics": diagnostics_for(doc["text"], doc["uri"])})
    elif method == "textDocument/didChange":
        uri = params["textDocument"]["uri"]
        text = params["contentChanges"][-1]["text"]
        docs[uri] = text
        notify("textDocument/publishDiagnostics",
               {"uri": uri, "diagnostics": diagnostics_for(text, uri)})
    elif method == "textDocument/didClose":
        docs.pop(params["textDocument"]["uri"], None)


def serve(in_stream=None, out_stream=None):
    in_stream = in_stream or sys.stdin.buffer
    out_stream = out_stream or sys.stdout.buffer
    docs = {}
    shutdown = False
    while True:
        msg = read_message(in_stream)
        if msg is None:
            break
        method = msg.get("method", "")
        msg_id = msg.get("id")
        params = msg.get("params") or {}

        def respond(result, _msg_id=msg_id):
            if _msg_id is not None:
                send_message(out_stream, {"jsonrpc": "2.0", "id": _msg_id, "result": result})

        def notify(notif_method, notif_params):
            send_message(out_stream, {"jsonrpc": "2.0", "method": notif_method, "params": notif_params})

        if method == "exit":
            break
        if method == "shutdown":
            shutdown = True
            respond(None)
        elif msg_id is not None:
            respond(_handle_request(method, params, docs))
        else:
            _handle_notification(method, params, docs, notify)
    return 0 if shutdown else 1


if __name__ == "__main__":
    raise SystemExit(serve())
