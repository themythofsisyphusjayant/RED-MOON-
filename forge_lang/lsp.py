"""Qasida language server (qasida lsp).

Speaks LSP over stdio with Content-Length framing. Supported:
  initialize -> capabilities (full sync, completion, hover, definition,
                documentSymbol, formatting, references)
  textDocument/didOpen, didChange, didClose -> publishDiagnostics from
    the real Qasida checker (with import resolution when uri is file://)
  textDocument/completion -> keywords, builtins, file + imported symbols,
    local bindings, and struct fields/methods after '.'
  textDocument/hover -> signatures, doc comments, contracts, invariants,
    effect/capabilities/assurance declarations, and local types
  textDocument/definition -> functions, structs, enums, traits, impl
    methods, aliases, newtypes, and imported files/symbols
  textDocument/documentSymbol -> outline view with nested children
  textDocument/formatting -> canonical output via forge_lang.pretty
  textDocument/references -> token-accurate in-document references
  shutdown, exit
"""
import json
import os
import re
import sys
from urllib.parse import unquote, urlparse

from . import ast_nodes as A
from .checker import BUILTINS, Checker
from .docgen import format_fn_signature, leading_comments
from .errors import ForgeError
from .lexer import KEYWORDS as LEXER_KEYWORDS
from .lexer import tokenize
from .parser import Parser
from .pretty import fmt_expr, format_source

# Completions come from the same sources the compiler uses, so
# they cannot drift stale: lexer keywords plus `scope` (a
# contextual construct, not a lexer keyword), and the checker's
# builtin set.
KEYWORDS = LEXER_KEYWORDS | {"scope"}
_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_STDLIB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stdlib")


def _uri_to_path(uri):
    if not uri or not uri.startswith("file://"):
        return None
    parsed = urlparse(uri)
    return unquote(parsed.path)


def _path_to_uri(path):
    return "file://" + os.path.abspath(path)


def _resolve_import_path(imp, doc_uri=None):
    candidates = []
    doc_path = _uri_to_path(doc_uri)
    if doc_path:
        candidates.append(os.path.join(os.path.dirname(doc_path), imp))
    candidates.append(os.path.join(os.getcwd(), imp))
    candidates.append(os.path.join(_STDLIB_DIR, os.path.basename(imp)))
    for c in candidates:
        if os.path.isfile(c):
            return os.path.abspath(c)
    return None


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
    row = lines[line]
    m = re.search(r'\bimport\s+"([^"]+)"', row)
    if not m:
        return None
    if m.start(1) <= character <= m.end(1):
        return m.group(1)
    return None


def _dot_receiver_at(text, line, character):
    """If cursor is right after `<ident>.` (with optional prefix), return ident."""
    lines = text.splitlines()
    if line < 0 or line >= len(lines):
        return None
    prefix = lines[line][:character]
    m = re.search(r"([A-Za-z_][A-Za-z0-9_]*)\.[A-Za-z0-9_]*$", prefix)
    return m.group(1) if m else None


def _walk_locals(block, out):
    """Collect (name, type_hint, line, col) from Let bindings inside a block."""
    if not block:
        return
    for stmt in getattr(block, "stmts", None) or []:
        if isinstance(stmt, A.Let):
            ann = stmt.ann or _infer_simple_type(stmt.expr)
            out.append((stmt.name, ann, stmt.line, stmt.col))
        elif isinstance(stmt, A.For):
            out.append((stmt.name, "int", stmt.line, stmt.col))
            _walk_locals(stmt.body, out)
        elif isinstance(stmt, A.While):
            _walk_locals(stmt.body, out)
        elif isinstance(stmt, A.If):
            _walk_locals(stmt.then, out)
            _walk_locals(stmt.els, out)
        elif isinstance(stmt, A.Scope):
            _walk_locals(stmt.body, out)
        elif isinstance(stmt, A.Match):
            for _pat, arm_body in stmt.arms:
                _walk_locals(arm_body, out)


def _infer_simple_type(expr):
    if isinstance(expr, A.StructLit):
        return expr.name
    if isinstance(expr, A.IntLit):
        return "int"
    if isinstance(expr, A.FloatLit):
        return "float"
    if isinstance(expr, A.StrLit):
        return "str"
    if isinstance(expr, A.BoolLit):
        return "bool"
    return None


def _fn_in_line(prog, line1):
    """Return the FuncDef (or impl method) closest above/containing 1-based line1."""
    best = None
    all_fns = list(prog.funcs)
    for idf in (prog.impls or []):
        all_fns.extend(idf.methods)
    for fn in all_fns:
        if (fn.line or 0) <= line1 and (best is None or (fn.line or 0) >= (best.line or 0)):
            best = fn
    return best


def _local_bindings(prog, line0):
    fn = _fn_in_line(prog, line0 + 1)
    if fn is None:
        return []
    out = [(pname, ptype, fn.line, fn.col) for pname, ptype in fn.params]
    _walk_locals(fn.body, out)
    return out


def _fn_hover_md(fn, source):
    sig = format_fn_signature(fn)
    parts = [f"```qasida\n{sig}\n```"]
    doc = leading_comments(source, fn.line)
    if doc:
        parts.append(doc)
    meta = []
    req = getattr(fn, "requires", None)
    ens = getattr(fn, "ensures", None)
    eff = getattr(fn, "effect", None) or getattr(fn, "file_effect", None)
    caps = getattr(fn, "capabilities", None)
    assur = getattr(fn, "assurance", None) or getattr(fn, "file_assurance", None)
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
    if assur is not None:
        meta.append(f"- **assurance:** `{assur}`")
    if meta:
        parts.append("\n".join(meta))
    return "\n\n".join(parts)


def _location(uri, line1, col1, name_len=1):
    l0 = max(0, (line1 or 1) - 1)
    c0 = max(0, (col1 or 1) - 1)
    return {
        "uri": uri,
        "range": {
            "start": {"line": l0, "character": c0},
            "end": {"line": l0, "character": c0 + max(1, name_len)},
        },
    }


def _symbol_range(line1, col1, name):
    l0 = max(0, (line1 or 1) - 1)
    c0 = max(0, (col1 or 1) - 1)
    return {
        "start": {"line": l0, "character": c0},
        "end": {"line": l0, "character": c0 + max(1, len(name))},
    }


def diagnostics_for(text, uri=None):
    """Return a list of LSP diagnostic dicts (0-based lines)."""
    try:
        prog = Parser(tokenize(text)).parse_program()
        # A single open file has no main requirement for diagnostics
        # purposes if it is a stdlib-style file; still run the checker
        # and report its errors, except the missing-main error which
        # is not a per-line diagnostic.
        # Merge resolvable imports only for the checker pass so imported
        # stdlib symbols don't trigger false "undefined" diagnostics.
        merged = prog
        if prog.imports:
            from .compiler import load_program
            all_funcs = list(prog.funcs)
            all_structs = list(prog.structs or [])
            all_enums = list(prog.enums or [])
            all_traits = list(prog.traits or [])
            all_impls = list(prog.impls or [])
            all_aliases = list(prog.aliases or [])
            all_newtypes = list(prog.newtypes or [])
            seen = set()
            doc_path = _uri_to_path(uri)
            if doc_path:
                seen.add(os.path.realpath(doc_path))
            missing = []
            for imp in prog.imports:
                found = _resolve_import_path(imp, uri)
                if found is None:
                    missing.append(imp)
                    continue
                sub = load_program(found, seen)
                all_funcs.extend(sub.funcs)
                all_structs.extend(sub.structs or [])
                all_enums.extend(sub.enums or [])
                all_traits.extend(sub.traits or [])
                all_impls.extend(sub.impls or [])
                all_aliases.extend(sub.aliases or [])
                all_newtypes.extend(sub.newtypes or [])
            if missing:
                return [{
                    "range": {"start": {"line": 0, "character": 0},
                              "end": {"line": 0, "character": 1}},
                    "severity": 1,
                    "source": "qasida",
                    "message": f"import not found: {missing[0]}",
                }]
            merged = A.Program([], all_funcs, all_structs, all_enums,
                               all_traits, all_impls, all_aliases, all_newtypes)
        try:
            Checker(merged).check()
        except ForgeError as e:
            if "must define fn main" in str(e):
                return []
            raise
        return []
    except ForgeError as e:
        line = max(0, (e.line or 1) - 1)
        col = max(0, (e.col or 1) - 1)
        return [{
            "range": {"start": {"line": line, "character": col},
                      "end": {"line": line, "character": col + 1}},
            "severity": 1,
            "source": "qasida",
            "message": str(e),
        }]
    except Exception as e:  # noqa: BLE001 - never crash the editor on a weird file
        return [{
            "range": {"start": {"line": 0, "character": 0},
                      "end": {"line": 0, "character": 1}},
            "severity": 1,
            "source": "qasida",
            "message": f"qasida: {e}",
        }]


def completions_for(text, line=None, character=None, uri=None):
    prog = _parse_safe(text)
    if prog is None and line is not None and character is not None:
        # While typing `v.`, the current line is syntactically incomplete;
        # strip the dangling member access so structs and prior lets parse.
        lines = text.splitlines()
        if 0 <= line < len(lines):
            repaired = list(lines)
            repaired[line] = ""
            prog = _parse_safe("\n".join(repaired))
            if prog is None:
                # Fallback: drop trailing incomplete `let ... = v.` with a stub.
                repaired[line] = re.sub(r"([A-Za-z_][A-Za-z0-9_]*)\.[A-Za-z0-9_]*\s*$", "0;", lines[line])
                prog = _parse_safe("\n".join(repaired))
    if prog is not None and line is not None and character is not None:
        recv = _dot_receiver_at(text, line, character)
        if recv:
            recv_type = None
            for lname, ltype, _ln, _cl in _local_bindings(prog, line):
                if lname == recv and ltype:
                    recv_type = ltype
                    break
            if recv_type:
                base_type = recv_type.split("<", 1)[0]
                dot_items = []
                dot_seen = set()
                all_progs = [prog] + [sub for _p, _s, sub in _load_imports(prog, uri)]
                for p in all_progs:
                    for sd in (p.structs or []):
                        if sd.name == base_type:
                            for fname, ftype in sd.fields:
                                if fname not in dot_seen:
                                    dot_items.append({
                                        "label": fname,
                                        "kind": 5,  # Field
                                        "detail": ftype,
                                    })
                                    dot_seen.add(fname)
                    for idf in (p.impls or []):
                        if idf.struct == base_type:
                            for m in idf.methods:
                                if m.name not in dot_seen:
                                    dot_items.append({
                                        "label": m.name,
                                        "kind": 2,  # Method
                                        "detail": format_fn_signature(m),
                                    })
                                    dot_seen.add(m.name)
                if dot_items:
                    return dot_items
    items = []
    seen = set()
    for word in sorted(KEYWORDS) + sorted(BUILTINS):
        items.append({"label": word, "kind": 14 if word in KEYWORDS else 3})
        seen.add(word)
    if prog is not None:
        if line is not None:
            for lname, ltype, _ln, _cl in _local_bindings(prog, line):
                if lname not in seen:
                    entry = {"label": lname, "kind": 6}  # Variable
                    if ltype:
                        entry["detail"] = ltype
                    items.append(entry)
                    seen.add(lname)
        all_progs = [prog] + [sub for _p, _s, sub in _load_imports(prog, uri)]
        for p in all_progs:
            for fn in p.funcs:
                if fn.name not in seen:
                    items.append({"label": fn.name, "kind": 3,
                                  "detail": format_fn_signature(fn)})
                    seen.add(fn.name)
            for sd in (p.structs or []):
                if sd.name not in seen:
                    items.append({"label": sd.name, "kind": 22, "detail": "struct"})
                    seen.add(sd.name)
            for ed in (p.enums or []):
                if ed.name not in seen:
                    items.append({"label": ed.name, "kind": 13, "detail": "enum"})
                    seen.add(ed.name)
            for td in (p.traits or []):
                if td.name not in seen:
                    items.append({"label": td.name, "kind": 11, "detail": "trait"})
                    seen.add(td.name)
            for ad in (p.aliases or []):
                if ad.name not in seen:
                    items.append({"label": ad.name, "kind": 22,
                                  "detail": f"type = {ad.target}"})
                    seen.add(ad.name)
            for nd in (p.newtypes or []):
                if nd.name not in seen:
                    items.append({"label": nd.name, "kind": 22,
                                  "detail": f"newtype = {nd.target}"})
                    seen.add(nd.name)
    return items


def hover_for(text, line, character, uri=None):
    """Return an LSP Hover dict for the symbol at (line, character), or None."""
    word, _s, _e = _word_at(text, line, character)
    if not word:
        return None
    prog = _parse_safe(text)
    sources = [(text, prog)] if prog is not None else []
    if prog is not None:
        sources.extend((sub_src, sub_prog) for _p, sub_src, sub_prog in _load_imports(prog, uri))
        # Prefer local variable / parameter info inside the enclosing function.
        for lname, ltype, _ln, _cl in reversed(_local_bindings(prog, line)):
            if lname == word and ltype:
                return {"contents": {"kind": "markdown",
                                     "value": f"```qasida\nlet {lname}: {ltype}\n```"}}
    for src, p in sources:
        for fn in p.funcs:
            if fn.name == word:
                return {"contents": {"kind": "markdown",
                                     "value": _fn_hover_md(fn, src)}}
        for idf in (p.impls or []):
            for m in idf.methods:
                if m.name == word:
                    return {"contents": {"kind": "markdown",
                                         "value": _fn_hover_md(m, src)}}
        for sd in (p.structs or []):
            if sd.name == word:
                fields = "\n".join(f"    {fn}: {ft};" for fn, ft in sd.fields)
                block = f"struct {sd.name} {{\n{fields}\n}}" if fields else f"struct {sd.name} {{}}"
                parts = [f"```qasida\n{block}\n```"]
                doc = leading_comments(src, sd.line)
                if doc:
                    parts.append(doc)
                inv = getattr(sd, "invariant", None)
                if inv is not None:
                    parts.append(f"- **invariant:** `{fmt_expr(inv)}`")
                return {"contents": {"kind": "markdown", "value": "\n\n".join(parts)}}
        for ed in (p.enums or []):
            if ed.name == word:
                vars_str = ", ".join(ed.variants)
                parts = [f"```qasida\nenum {ed.name} {{ {vars_str} }}\n```"]
                doc = leading_comments(src, ed.line)
                if doc:
                    parts.append(doc)
                return {"contents": {"kind": "markdown", "value": "\n\n".join(parts)}}
        for ad in (p.aliases or []):
            if ad.name == word:
                return {"contents": {"kind": "markdown",
                                     "value": f"```qasida\ntype {ad.name} = {ad.target};\n```"}}
        for nd in (p.newtypes or []):
            if nd.name == word:
                return {"contents": {"kind": "markdown",
                                     "value": f"```qasida\nnewtype {nd.name} = {nd.target};\n```"}}
    if word in BUILTINS:
        return {"contents": {"kind": "markdown",
                             "value": f"```qasida\nbuiltin {word}(...)\n```"}}
    if word in KEYWORDS:
        return {"contents": {"kind": "markdown",
                             "value": f"keyword `{word}`"}}
    return None


def definition_for(text, line, character, uri="file:///document.fg"):
    """Return an LSP Location dict for the definition of the symbol at cursor."""
    imp = _import_at(text, line, character)
    if imp:
        resolved = _resolve_import_path(imp, uri)
        if resolved:
            return _location(_path_to_uri(resolved), 1, 1, 1)
        return None
    word, _s, _e = _word_at(text, line, character)
    if not word:
        return None
    prog = _parse_safe(text)
    if prog is None:
        return None
    # Check local params/bindings in enclosing function first.
    for lname, _ltype, ln, cl in _local_bindings(prog, line):
        if lname == word and ln:
            return _location(uri, ln, cl, len(word))
    targets = [(uri, prog)]
    targets.extend((_path_to_uri(path), sub) for path, _s, sub in _load_imports(prog, uri))
    for target_uri, p in targets:
        for fn in p.funcs:
            if fn.name == word:
                return _location(target_uri, fn.line, fn.col, len(word))
        for sd in (p.structs or []):
            if sd.name == word:
                return _location(target_uri, sd.line, sd.col, len(word))
        for ed in (p.enums or []):
            if ed.name == word:
                return _location(target_uri, ed.line, ed.col, len(word))
        for td in (p.traits or []):
            if td.name == word:
                return _location(target_uri, td.line, td.col, len(word))
        for ad in (p.aliases or []):
            if ad.name == word:
                return _location(target_uri, ad.line, ad.col, len(word))
        for nd in (p.newtypes or []):
            if nd.name == word:
                return _location(target_uri, nd.line, nd.col, len(word))
        for idf in (p.impls or []):
            for m in idf.methods:
                if m.name == word:
                    return _location(target_uri, m.line, m.col, len(word))
    return None


def document_symbols_for(text):
    """Return LSP DocumentSymbol entries for the outline view."""
    prog = _parse_safe(text)
    if prog is None:
        return []
    syms = []
    for sd in (prog.structs or []):
        r = _symbol_range(sd.line, sd.col, sd.name)
        children = [
            {
                "name": fn,
                "detail": ft,
                "kind": 8,  # Field
                "range": _symbol_range(sd.line, sd.col, fn),
                "selectionRange": _symbol_range(sd.line, sd.col, fn),
            }
            for fn, ft in sd.fields
        ]
        syms.append({
            "name": sd.name,
            "kind": 23,  # Struct
            "range": r,
            "selectionRange": r,
            "children": children,
        })
    for ed in (prog.enums or []):
        r = _symbol_range(ed.line, ed.col, ed.name)
        children = [
            {
                "name": v,
                "kind": 22,  # EnumMember
                "range": r,
                "selectionRange": r,
            }
            for v in ed.variants
        ]
        syms.append({
            "name": ed.name,
            "kind": 10,  # Enum
            "range": r,
            "selectionRange": r,
            "children": children,
        })
    for td in (prog.traits or []):
        r = _symbol_range(td.line, td.col, td.name)
        syms.append({
            "name": td.name,
            "kind": 11,  # Interface
            "range": r,
            "selectionRange": r,
            "children": [],
        })
    for ad in (prog.aliases or []):
        r = _symbol_range(ad.line, ad.col, ad.name)
        syms.append({
            "name": ad.name,
            "detail": ad.target,
            "kind": 26,  # TypeParameter
            "range": r,
            "selectionRange": r,
        })
    for nd in (prog.newtypes or []):
        r = _symbol_range(nd.line, nd.col, nd.name)
        syms.append({
            "name": nd.name,
            "detail": nd.target,
            "kind": 23,
            "range": r,
            "selectionRange": r,
        })
    for fn in prog.funcs:
        r = _symbol_range(fn.line, fn.col, fn.name)
        syms.append({
            "name": fn.name,
            "detail": format_fn_signature(fn),
            "kind": 12,  # Function
            "range": r,
            "selectionRange": r,
        })
    for idf in (prog.impls or []):
        r = _symbol_range(idf.line, idf.col, idf.struct)
        label = f"impl {idf.trait} for {idf.struct}" if idf.trait else f"impl {idf.struct}"
        children = [
            {
                "name": m.name,
                "detail": format_fn_signature(m),
                "kind": 6,  # Method
                "range": _symbol_range(m.line, m.col, m.name),
                "selectionRange": _symbol_range(m.line, m.col, m.name),
            }
            for m in idf.methods
        ]
        syms.append({
            "name": label,
            "kind": 5,  # Class/container
            "range": r,
            "selectionRange": r,
            "children": children,
        })
    return syms


def formatting_for(text):
    """Return LSP TextEdit list formatting the full document, or [] if unchanged."""
    try:
        formatted = format_source(text)
    except Exception:  # noqa: BLE001 - unparseable buffer cannot be formatted
        return []
    if formatted == text:
        return []
    lines = text.splitlines(keepends=True)
    end_line = len(lines)
    end_char = 0
    if lines and not lines[-1].endswith("\n"):
        end_line = len(lines) - 1
        end_char = len(lines[-1])
    return [{
        "range": {
            "start": {"line": 0, "character": 0},
            "end": {"line": end_line, "character": end_char},
        },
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
    locs = []
    for tok in toks:
        if tok.kind == "IDENT" and tok.value == word:
            locs.append(_location(uri, tok.line, tok.col, len(word)))
    return locs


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
    if length <= 0:
        return None
    body = stream.read(length)
    return json.loads(body)


def send_message(stream, obj):
    data = json.dumps(obj).encode()
    stream.write(f"Content-Length: {len(data)}\r\n\r\n".encode())
    stream.write(data)
    stream.flush()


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
                send_message(out_stream, {"jsonrpc": "2.0", "id": _msg_id,
                                          "result": result})

        def notify(notif_method, notif_params):
            send_message(out_stream, {"jsonrpc": "2.0", "method": notif_method,
                                      "params": notif_params})

        if method == "initialize":
            respond({
                "capabilities": {
                    "textDocumentSync": 1,
                    "completionProvider": {"triggerCharacters": ["."]},
                    "hoverProvider": True,
                    "definitionProvider": True,
                    "documentSymbolProvider": True,
                    "documentFormattingProvider": True,
                    "referencesProvider": True,
                },
                "serverInfo": {"name": "qasida-lsp", "version": "0.2.0"},
            })
        elif method == "initialized":
            pass
        elif method == "shutdown":
            shutdown = True
            respond(None)
        elif method == "exit":
            break
        elif method == "textDocument/didOpen":
            doc = params["textDocument"]
            docs[doc["uri"]] = doc["text"]
            notify("textDocument/publishDiagnostics",
                   {"uri": doc["uri"],
                    "diagnostics": diagnostics_for(doc["text"], doc["uri"])})
        elif method == "textDocument/didChange":
            uri = params["textDocument"]["uri"]
            text = params["contentChanges"][-1]["text"]
            docs[uri] = text
            notify("textDocument/publishDiagnostics",
                   {"uri": uri, "diagnostics": diagnostics_for(text, uri)})
        elif method == "textDocument/didClose":
            docs.pop(params["textDocument"]["uri"], None)
        elif method == "textDocument/completion":
            uri = params["textDocument"]["uri"]
            pos = params.get("position") or {}
            respond({"isIncomplete": False,
                     "items": completions_for(docs.get(uri, ""),
                                              pos.get("line"),
                                              pos.get("character"),
                                              uri)})
        elif method == "textDocument/hover":
            uri = params["textDocument"]["uri"]
            pos = params.get("position") or {}
            respond(hover_for(docs.get(uri, ""),
                              pos.get("line", 0),
                              pos.get("character", 0),
                              uri))
        elif method == "textDocument/definition":
            uri = params["textDocument"]["uri"]
            pos = params.get("position") or {}
            respond(definition_for(docs.get(uri, ""),
                                   pos.get("line", 0),
                                   pos.get("character", 0),
                                   uri))
        elif method == "textDocument/documentSymbol":
            uri = params["textDocument"]["uri"]
            respond(document_symbols_for(docs.get(uri, "")))
        elif method == "textDocument/formatting":
            uri = params["textDocument"]["uri"]
            respond(formatting_for(docs.get(uri, "")))
        elif method == "textDocument/references":
            uri = params["textDocument"]["uri"]
            pos = params.get("position") or {}
            respond(references_for(docs.get(uri, ""),
                                   pos.get("line", 0),
                                   pos.get("character", 0),
                                   uri))
        elif msg_id is not None:
            respond(None)
    return 0 if shutdown else 1


if __name__ == "__main__":
    raise SystemExit(serve())
