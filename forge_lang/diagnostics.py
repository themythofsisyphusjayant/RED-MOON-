"""Diagnostics tooling: warnings, minimization, auto-fix, comptime
errors, expansion view, incremental caching, and error recovery.

Top-500 #346 (warnings vs errors), #349 (error minimization),
#350 (auto-fix suggestions), #357 (compile-time evaluation
errors), #358 (macro/desugar expansion view), #359 (incremental
error caching), #360 (IDE-grade error recovery).

This module sits beside the checker, it does not replace it:
semantic truth still comes from ``checker.check_multi`` (which
already collects one error per function). Recovery here is
line-oriented and parser-grammar-free: when a parse or check
fails at a line, that line is blanked in a *scratch copy* and
the pass retries, so independent later errors surface in the
same run instead of hiding behind the first one. The user's
file is never modified except by an explicit ``--fix``.
"""

import hashlib
import json
import os
import re

from . import __version__ as _COMPILER_VERSION
from . import ast_nodes as A
from .errors import ForgeError

# Bump when diagnostic semantics change so stale disk-cache
# entries (keyed partly on this) are never served.
DIAGNOSTICS_VERSION = "4"  # E205/E403/E504/E505/E506 hints+fixes

_IDENT = r"[A-Za-z_][A-Za-z0-9_]*"
_DID_YOU_MEAN_RE = re.compile(r"Did you mean '(" + _IDENT + r")'\?")
_UNDEFINED_RE = re.compile(r"undefined (?:variable|function) '(" + _IDENT + r")'")
_IMPORT_RE = re.compile(r'^\s*import\s+"([^"]+)"\s*;', re.MULTILINE)


def _walk(node, seen=None):
    """Yield every AST node reachable from ``node`` (cycle-safe)."""
    if seen is None:
        seen = set()
    if id(node) in seen:
        return
    if isinstance(node, (list, tuple)):
        seen.add(id(node))
        for item in node:
            yield from _walk(item, seen)
        return
    if not hasattr(node, "__dict__"):
        return
    seen.add(id(node))
    yield node
    for value in vars(node).values():
        yield from _walk(value, seen)


# ------------------------------------------------------------------
# #346 warnings vs errors
# ------------------------------------------------------------------

def collect_warnings(program):
    """Warning-level diagnostics for a parsed program.

    v1 warns on (a) a ``let`` binding that is never read in its
    function and (b) a top-level function that is never called
    or referenced (``main`` and externs exempt). Names starting
    with ``_`` are the documented opt-out. Warnings never fail
    a check by themselves; ``-Werror`` promotes them.
    """
    warnings = []
    called = set()
    for node in _walk(program):
        if isinstance(node, A.Call) or isinstance(node, A.Var) and getattr(node, "is_fn_value", False):
            called.add(node.name)
    for fn in getattr(program, "funcs", []) or []:
        if fn.body is None:
            continue
        reads = {}
        for node in _walk(fn.body):
            if isinstance(node, A.Var):
                reads[node.name] = reads.get(node.name, 0) + 1
        for node in _walk(fn.body):
            if isinstance(node, A.Let) and not node.name.startswith("_"):
                # A read inside its own initializer is the outer
                # binding, not this one; whole-function counting
                # is the v1 approximation (shadowing can only
                # hide a warning, never invent one).
                if reads.get(node.name, 0) == 0:
                    warnings.append(ForgeError(
                        f"unused variable '{node.name}'; prefix it with "
                        f"'_' (_{node.name}) if it is intentional",
                        node.line, node.col,
                        code="W001", severity="warning",
                        hint=f"rename to '_{node.name}' or use the value"))
        if (fn.name != "main" and not getattr(fn, "is_extern", False)
                and not fn.name.startswith("_")
                and fn.name not in called
                and "__" not in fn.name):
            warnings.append(ForgeError(
                f"unused function '{fn.name}' is never called",
                fn.line, fn.col, code="W002", severity="warning",
                hint="call it, export it, or remove it"))
    warnings.sort(key=lambda e: (e.line, e.col, e.code))
    return warnings


def suppress_explained_warnings(warnings, errors):
    """Drop unused warnings a did-you-mean error already explains.

    `let count = 2; println(coutn);` makes count look unused,
    but the real problem is the typo; warning too is cascade
    noise (#349).
    """
    targets = set()
    for e in errors:
        m = _DID_YOU_MEAN_RE.search(e.message)
        if m:
            targets.add(m.group(1))
    if not targets:
        return warnings
    out = []
    for w in warnings:
        m = re.search(r"unused (?:variable|function) '(" + _IDENT + r")'",
                      w.message)
        if m and m.group(1) in targets:
            continue
        out.append(w)
    return out


# ------------------------------------------------------------------
# #357 compile-time evaluation errors
# ------------------------------------------------------------------

def _const_int(node):
    """Value of a constant integer expression, else None.

    Covers literals, unary minus, and + - * / % << >> & | ^ over
    constants. Division/modulo by a constant zero and shifts by
    a constant outside 0..63 raise _ComptimeFailure instead of
    returning a value, so the caller can report them at compile
    time with a location (the Zig comptime behaviour).
    """
    if isinstance(node, A.IntLit):
        return node.value
    if isinstance(node, A.UnaryOp) and node.op == "-":
        v = _const_int(node.expr)
        return -v if v is not None else None
    if isinstance(node, A.BinOp):
        left = _const_int(node.left)
        right = _const_int(node.right)
        if left is None or right is None:
            return None
        if node.op in ("/", "%") and right == 0:
            raise _ComptimeFailure(
                f"compile-time evaluation failed: integer "
                f"{'division' if node.op == '/' else 'modulo'} by zero "
                f"in constant expression {left} {node.op} {right}",
                node.line, node.col)
        if node.op in ("<<", ">>") and not 0 <= right < 64:
            raise _ComptimeFailure(
                f"compile-time evaluation failed: shift amount "
                f"{right} is outside 0..63 in constant expression",
                node.line, node.col)
        ops = {
            "+": lambda a, b: a + b, "-": lambda a, b: a - b,
            "*": lambda a, b: a * b,
            "/": lambda a, b: int(a / b) if b else 0,
            "%": lambda a, b: a - int(a / b) * b if b else 0,
            "<<": lambda a, b: a << b, ">>": lambda a, b: a >> b,
            "&": lambda a, b: a & b, "|": lambda a, b: a | b,
            "^": lambda a, b: a ^ b,
        }
        fn = ops.get(node.op)
        return fn(left, right) if fn else None
    return None


class _ComptimeFailure(Exception):
    def __init__(self, message, line, col):
        super().__init__(message)
        self.message = message
        self.line = line
        self.col = col


def comptime_errors(program):
    """Compile-time evaluation failures in constant expressions.

    A constant integer division/modulo by zero, a constant shift
    outside 0..63, or a constant index outside an array literal
    is reported now, at compile time, with its location --
    instead of as a runtime trap (or, worse, a folded wrong
    answer). Non-constant expressions keep their runtime checks.
    """
    errors = []
    seen = set()
    for node in _walk(program):
        try:
            if isinstance(node, A.BinOp):
                _const_int(node)
            elif isinstance(node, A.Index) and isinstance(node.base, A.ArrayLit):
                idx = _const_int(node.index)
                if idx is not None and not 0 <= idx < len(node.base.elems):
                    raise _ComptimeFailure(
                        f"compile-time evaluation failed: constant index "
                        f"{idx} is out of bounds for array literal of "
                        f"length {len(node.base.elems)}",
                        node.line, node.col)
        except _ComptimeFailure as e:
            key = (e.line, e.col, e.message)
            if key not in seen:
                seen.add(key)
                errors.append(ForgeError(e.message, e.line, e.col,
                                         code="E801"))
    errors.sort(key=lambda e: (e.line, e.col))
    return errors


# ------------------------------------------------------------------
# #349 error minimization + friendly format
# ------------------------------------------------------------------

_CASCADE_MARKERS = (
    "must define fn main",
    "does not end with a return",
)


def minimize(errors):
    """Shrink a diagnostic list to its primary, independent set.

    Drops exact duplicates, later errors on the same line with
    the same code (the classic cascade: one bad name, five
    follow-on type errors), repeated undefined-name errors for
    the same name, and whole-program cascade markers when a
    real primary error already explains the failure. The
    result is sorted by location; the first entry is the
    primary error to fix first.
    """
    errors = sorted(errors, key=lambda e: (e.line or 0, e.col or 0))
    has_primary = any(
        not any(m in e.message for m in _CASCADE_MARKERS) for e in errors)
    out = []
    seen_exact = set()
    seen_line_code = set()
    seen_undefined = set()
    for e in errors:
        exact = (e.line, e.col, e.message)
        if exact in seen_exact:
            continue
        seen_exact.add(exact)
        if has_primary and any(m in e.message for m in _CASCADE_MARKERS):
            continue
        m = _UNDEFINED_RE.search(e.message)
        if m:
            if m.group(1) in seen_undefined:
                continue
            seen_undefined.add(m.group(1))
        line_code = (e.line, e.code)
        if e.line and line_code in seen_line_code:
            continue
        seen_line_code.add(line_code)
        out.append(e)
    return out


def format_diagnostic(error, source="", filename=""):
    """Elm-style friendly rendering: headline, snippet, caret, hint."""
    severity = getattr(error, "severity", "error")
    where = filename or "<source>"
    if error.line:
        where += f":{error.line}:{error.col or 1}"
    lines = [f"{severity}[{error.code}]: {error.message}", f"  --> {where}"]
    src_lines = source.splitlines()
    if error.line and 1 <= error.line <= len(src_lines):
        text = src_lines[error.line - 1]
        lines.append(f"{error.line:>4} | {text}")
        caret_col = max(1, error.col or 1)
        lines.append("     | " + " " * (caret_col - 1) + "^")
    if error.hint:
        lines.append(f"  hint: {error.hint}")
    lines.append(f"  run `qasida explain {error.code}` for details")
    return "\n".join(lines)


# ------------------------------------------------------------------
# #350 auto-fix suggestions
# ------------------------------------------------------------------

def _close_match(name, candidates):
    """The one candidate ``name`` is an unambiguous typo of,
    or None (no candidate close enough, or two equally close)."""
    import difflib
    scored = sorted(
        ((difflib.SequenceMatcher(None, name, c).ratio(), c)
         for c in candidates if c != name), reverse=True)
    if not scored or scored[0][0] < 0.6:
        return None
    if len(scored) > 1 and scored[0][0] - scored[1][0] < 0.05:
        return None
    return scored[0][1]


def _set_add_edit(lines, line_no, keyword, item, kind):
    """Edit adding ``item`` inside ``keyword { ... }`` on one
    line, or None when the set is absent or already has it."""
    text = lines[line_no - 1]
    m = re.search(r"\b" + keyword + r"\s*\{([^}]*)\}", text)
    if not m or re.search(r"\b" + re.escape(item) + r"\b",
                          m.group(1)):
        return None
    inner = m.group(1)
    if inner.strip():
        new = inner.rstrip() + ", " + item
        new += " " if inner.endswith(" ") else ""
    else:
        new = (" " + item + " ") if inner else item
    return {"line": line_no, "col": m.start(1) + 1,
            "old": inner, "new": new, "kind": kind}


def _clause_lines(lines, decl_line):
    """Declaration line plus following contract-clause lines
    (requires/ensures/effect/capabilities/fails/needs/
    assurance), where a clause set may live in multiline form."""
    out = [decl_line]
    for ln in range(decl_line + 1, min(len(lines), decl_line + 10) + 1):
        stripped = lines[ln - 1].strip()
        if re.match(r"(requires|ensures|effect|capabilities|"
                    r"fails|needs|assurance)\b", stripped):
            out.append(ln)
        else:
            break
    return out


def _fn_decl_line(lines, name):
    """The unique top-level ``fn name(`` line, or None.
    Indented (method/nested) and extern declarations return
    None: contract clauses are top-level-only in v1."""
    hits = [ln for ln, text in enumerate(lines, 1)
            if re.match(r"fn\s+" + re.escape(name) + r"\s*\(",
                        text)]
    return hits[0] if len(hits) == 1 else None


def _fails_fix(error, lines):
    """Add the undeclared variant to the fails { ... } set."""
    m = re.search(r"fails clause on '(" + _IDENT + r")' does "
                  r"not declare '(" + _IDENT + r")'",
                  error.message)
    if not m:
        return None
    decl = _fn_decl_line(lines, m.group(1))
    if decl is None:
        return None
    for ln in _clause_lines(lines, decl):
        fix = _set_add_edit(lines, ln, "fails", m.group(2),
                            "fails-add-variant")
        if fix:
            return fix
    return None


def _needs_fix(error, lines):
    """Declare the missing service on the caller: add it to an
    existing needs { ... } set, or insert the clause before
    assurance / the body brace on a single-line declaration.
    ``main`` is refused (it has no caller to propagate to;
    provide { ... } is the fix there), as are declarations
    whose shape cannot be edited unambiguously."""
    m = re.search(r"needs service '(" + _IDENT + r")': declare "
                  r"needs \{ [^}]+ \} on '(" + _IDENT + r")'",
                  error.message)
    if not m or m.group(2) == "main":
        return None
    kind, caller = m.group(1), m.group(2)
    decl = _fn_decl_line(lines, caller)
    if decl is None:
        return None
    for ln in _clause_lines(lines, decl):
        fix = _set_add_edit(lines, ln, "needs", kind,
                            "needs-add-service")
        if fix:
            return fix
        if re.search(r"\bneeds\s*\{", lines[ln - 1]):
            return None  # set exists but spans lines / has it
    text = lines[decl - 1]
    if '"' in text:
        return None  # a string default could hide a brace
    assurance = re.search(r"\bassurance\b", text)
    if assurance:
        return {"line": decl, "col": assurance.start() + 1,
                "old": "assurance",
                "new": f"needs {{ {kind} }} assurance",
                "kind": "needs-add-service"}
    # Body brace: the first '{' after the parameter list that
    # does not open a fails/capabilities set (needs is absent,
    # handled above; clause order puts needs before the body).
    depth = 0
    close = None
    for i, ch in enumerate(text):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                close = i
                break
    if close is None:
        return None
    rest = text[close + 1:]
    brace = None
    for bm in re.finditer(r"\{", rest):
        before = rest[:bm.start()].rstrip()
        if re.search(r"\b(fails|capabilities)$", before):
            continue
        brace = close + 1 + bm.start()
        break
    if brace is None:
        return None
    return {"line": decl, "col": brace + 1, "old": "{",
            "new": f"needs {{ {kind} }} {{",
            "kind": "needs-add-service"}


def _derive_fix(error, lines):
    """Rename an unknown derive/attribute that is an
    unambiguous typo of a supported name, at the error token.
    A name with no close match (Bogus) gets no edit."""
    m = re.search(r"unknown derive '(" + _IDENT + r")'",
                  error.message)
    candidates = ["Json", "Eq", "Debug", "Cli"]
    if not m:
        m = re.search(r"unknown attribute '@(" + _IDENT + r")'",
                      error.message)
        candidates = ["derive"]
    if not m or not error.line or error.line > len(lines):
        return None
    target = _close_match(m.group(1), candidates)
    if target is None:
        return None
    text = lines[error.line - 1]
    if re.search(r"\b" + target + r"\b", text):
        return None  # rename would duplicate an existing entry
    token = re.search(r"\b" + re.escape(m.group(1)) + r"\b",
                      text)
    if not token:
        return None
    return {"line": error.line, "col": token.start() + 1,
            "old": m.group(1), "new": target,
            "kind": "derive-rename"}


def _field_fix(error, lines, source):
    """Rename a has-no-field token that is an unambiguous typo
    of a field declared on the struct in this source. An
    imported struct (declaration not in source), no close
    match, or a rename that would duplicate a literal field
    all return None."""
    m = re.search(r"struct '(" + _IDENT + r")' has no field "
                  r"'(" + _IDENT + r")'", error.message)
    if not m or not error.line or error.line > len(lines):
        return None
    decl = re.search(r"\bstruct\s+" + re.escape(m.group(1))
                     + r"\s*(?:<[^>]*>)?\s*\{", source)
    if not decl:
        return None
    depth = 0
    end = None
    for i in range(decl.end() - 1, len(source)):
        if source[i] == "{":
            depth += 1
        elif source[i] == "}":
            depth -= 1
            if depth == 0:
                end = i
                break
    if end is None:
        return None
    body = source[decl.end():end]
    fields = [f for f in re.findall(
        r"(?:^|[;{])\s*(?:embed\s+)?(" + _IDENT + r")\s*:",
        body, re.MULTILINE) if f != "invariant"]
    target = _close_match(m.group(2), fields)
    if target is None:
        return None
    text = lines[error.line - 1]
    hits = list(re.finditer(r"\b" + re.escape(m.group(2))
                            + r"\b", text))
    token = None
    for hit in hits:
        if hit.start() + 1 == error.col:
            token = hit
            break
    if token is None and len(hits) == 1:
        token = hits[0]
    if token is None:
        return None
    # Literal/pattern context (field: value): renaming onto a
    # field already present on the line would duplicate it.
    if text[token.end():].lstrip().startswith(":") and re.search(
            r"\b" + target + r"\s*:", text):
        return None
    return {"line": error.line, "col": token.start() + 1,
            "old": m.group(2), "new": target,
            "kind": "field-rename"}


def _unused_var_fix(error, line_text):
    """W001: prefix the unused variable with ``_``."""
    m = re.search(r"unused variable '(" + _IDENT + r")'", error.message)
    if m:
        decl = re.search(r"\blet\s+(?:mut\s+)?(" + re.escape(m.group(1)) + r")\b",
                         line_text)
        if decl:
            return {"line": error.line, "col": decl.start(1) + 1,
                    "old": m.group(1), "new": "_" + m.group(1),
                    "kind": "unused-variable"}
    return None


def _immutable_fix(error, src_lines):
    """E303: insert `mut` at the unique `let` declaration.
    Ambiguous (zero or several declarations of the name, or
    a parameter) -> no edit, hint only."""
    m = re.search(r"immutable variable '(" + _IDENT + r")'",
                  error.message)
    if m:
        decls = []
        for ln, text in enumerate(src_lines, 1):
            d = re.search(r"\blet\s+(" + re.escape(m.group(1))
                          + r")\b", text)
            if d:
                decls.append((ln, d))
        if len(decls) == 1:
            ln, d = decls[0]
            return {"line": ln, "col": d.start() + 1,
                    "old": "let", "new": "let mut",
                    "kind": "immutable-let-mut"}
    return None


def _readonly_fix(error, src_lines, line_text, source):
    """E402 readonly write: name the target from the error
    line (xs[i] = v / push(xs, v)), then insert `mut` at
    its unique parameter declaration. A `let` of the same
    name makes the fix ambiguous -> no edit."""
    target = re.match(r"\s*(?:push\(\s*)?(" + _IDENT + r")\b",
                      line_text)
    if target:
        name = target.group(1)
        if not re.search(r"\blet\s+(?:mut\s+)?"
                         + re.escape(name) + r"\b", source):
            params = []
            for ln, text in enumerate(src_lines, 1):
                for d in re.finditer(
                        r"(?<![\w.])(mut\s+)?(" + re.escape(name)
                        + r")\s*:", text):
                    if re.search(r"\bfn\b.*\(", text):
                        params.append((ln, d))
            params = [(ln, d) for ln, d in params if not d.group(1)]
            if len(params) == 1:
                ln, d = params[0]
                return {"line": ln, "col": d.start(2) + 1,
                        "old": name, "new": "mut " + name,
                        "kind": "readonly-mut-param"}
    return None


def suggested_fix(error, source):
    """A safe mechanical edit for ``error``, or None.

    Safe means: a did-you-mean rename of the exact undefined
    token on the error line, prefixing an unused variable
    with ``_``, adding the named variant/service to a
    fails/needs clause set, or renaming an unambiguous typo
    of a derive/field name. Anything needing judgement (which
    overlapping argument to copy for E403, a field with no
    close match) returns None and is only ever shown as a hint.
    """
    src_lines = source.splitlines()
    if not error.line or not 1 <= error.line <= len(src_lines):
        return None
    line_text = src_lines[error.line - 1]
    if error.code == "W001":
        return _unused_var_fix(error, line_text)
    if error.code == "E303":
        return _immutable_fix(error, src_lines)
    if error.code == "E402" and "readonly" in error.message:
        return _readonly_fix(error, src_lines, line_text, source)
    if error.code == "E504":
        return _fails_fix(error, src_lines)
    if error.code == "E505":
        return _needs_fix(error, src_lines)
    if error.code == "E506":
        return _derive_fix(error, src_lines)
    if error.code == "E205":
        return _field_fix(error, src_lines, source)
    mean = _DID_YOU_MEAN_RE.search(error.message)
    undef = _UNDEFINED_RE.search(error.message)
    if mean and undef:
        token = re.search(r"\b" + re.escape(undef.group(1)) + r"\b", line_text)
        if token:
            return {"line": error.line, "col": token.start() + 1,
                    "old": undef.group(1), "new": mean.group(1),
                    "kind": "did-you-mean"}
    return None


def apply_fixes(source, diagnostics):
    """Apply every safe fix; return (new_source, applied_edits).

    Edits apply right-to-left per line so columns stay valid.
    A fix whose ``old`` text no longer matches is skipped, so
    re-running --fix is idempotent.
    """
    edits = []
    for d in diagnostics:
        fix = suggested_fix(d, source)
        if fix and fix not in edits:
            edits.append(fix)
    # A did-you-mean fix that renames a use TO a name makes that
    # name used, so its unused-variable rename must not also run.
    fix_targets = {f["new"] for f in edits if f["kind"] == "did-you-mean"}
    edits = [f for f in edits
             if not (f["kind"] == "unused-variable"
                     and f["old"] in fix_targets)]
    lines = source.split("\n")
    applied = []
    for fix in sorted(edits, key=lambda f: (f["line"], f["col"]), reverse=True):
        idx = fix["line"] - 1
        if not 0 <= idx < len(lines):
            continue
        text = lines[idx]
        start = fix["col"] - 1
        if text[start:start + len(fix["old"])] != fix["old"]:
            continue
        lines[idx] = text[:start] + fix["new"] + text[start + len(fix["old"]):]
        applied.append(fix)
    applied.reverse()
    return "\n".join(lines), applied


# ------------------------------------------------------------------
# #360 IDE-grade error recovery
# ------------------------------------------------------------------

def _blank_line(source, line_no):
    lines = source.split("\n")
    if 1 <= line_no <= len(lines):
        lines[line_no - 1] = ""
    return "\n".join(lines)


def _recoverable_line(source, line_no):
    """True when blanking the line can plausibly unblock parsing.

    Declaration lines (fn/struct/enum/trait/impl/import) are
    never blanked: removing one manufactures cascades instead
    of revealing independent errors.
    """
    lines = source.splitlines()
    if not 1 <= line_no <= len(lines):
        return False
    stripped = lines[line_no - 1].strip()
    if not stripped or stripped in ("{", "}", "};"):
        return False
    return not re.match(r"(fn|struct|enum|trait|impl|import|effect|"
                        r"capabilities|assurance)\b", stripped)


def recover_parse(source, max_errors=10):
    """Parse with recovery: (program_or_None, parse_errors).

    On a parse error the offending statement line is blanked
    in a scratch copy and parsing retries, collecting
    independent syntax errors in one pass. The returned
    program (when recovery succeeds) is the scratch parse,
    suitable for further checking; its line numbers still
    match the original because blanking preserves lines.
    """
    from .lexer import tokenize
    from .parser import Parser

    errors = []
    scratch = source
    for _ in range(max_errors + 1):
        try:
            return Parser(tokenize(scratch)).parse_program(), errors
        except ForgeError as e:
            if all((e.line, e.message) != (x.line, x.message) for x in errors):
                errors.append(e)
            if len(errors) >= max_errors or not _recoverable_line(scratch, e.line):
                return None, errors
            scratch = _blank_line(scratch, e.line)
    return None, errors


def _all_sites(errors, recovery_declared=()):
    """Every distinct error site, exact duplicates removed.

    Unlike minimize(), repeat uses of one stale name are all
    kept (a rename refactor reports every stale call site).
    Undefined-name errors for a name whose declaration line was
    blanked by recovery are recovery artifacts, not real sites.
    """
    out = []
    seen = set()
    has_primary = any(
        not any(m in e.message for m in _CASCADE_MARKERS) for e in errors)
    for e in sorted(errors, key=lambda e: (e.line or 0, e.col or 0)):
        exact = (e.line, e.col, e.message)
        if exact in seen:
            continue
        seen.add(exact)
        if has_primary and any(m in e.message for m in _CASCADE_MARKERS):
            continue
        m = _UNDEFINED_RE.search(e.message)
        if m and m.group(1) in recovery_declared:
            continue
        out.append(e)
    return out


def collect_diagnostics(source, require_main=True, mode="safe",
                        target="native", freestanding=False,
                        max_errors=20, all_sites=False):
    """All diagnostics for one source text, minimized.

    Returns {"errors": [...], "warnings": [...]} of ForgeError.
    Parse recovery (#360) runs first; then check_multi collects
    per-function semantic errors, and a blank-and-retry loop
    surfaces further independent errors inside a function that
    check_multi stopped at. Comptime failures (#357) and
    warnings (#346) join the same report.
    """
    from .checker import check_multi

    program, parse_errors = recover_parse(source)
    if program is None:
        errs = (_all_sites(parse_errors) if all_sites
                else minimize(parse_errors))
        return {"errors": errs, "warnings": []}
    warnings = collect_warnings(program)
    errors = list(parse_errors)
    errors.extend(comptime_errors(program))
    scratch = source
    recovery_declared = set()
    for _ in range(12 if all_sites else 6):
        prog, _pe = recover_parse(scratch)
        if prog is None:
            break
        _eff, _cap, found = check_multi(
            prog, require_main=require_main, freestanding=freestanding,
            target=target, mode=mode)
        fresh = [e for e in found
                 if all((e.line, e.message) != (x.line, x.message)
                        for x in errors)]
        if not fresh:
            break
        errors.extend(fresh)
        blanked = False
        for e in fresh:
            if _recoverable_line(scratch, e.line):
                decl = re.search(r"\blet\s+(?:mut\s+)?(" + _IDENT
                                 + r")\b",
                                 scratch.splitlines()[e.line - 1])
                if decl:
                    recovery_declared.add(decl.group(1))
                scratch = _blank_line(scratch, e.line)
                blanked = True
        if not blanked or len(errors) >= max_errors:
            break
    errors = (_all_sites(errors, recovery_declared) if all_sites
              else minimize(errors))[:max_errors]
    return {"errors": errors,
            "warnings": minimize(
                suppress_explained_warnings(warnings, errors))}


def collect_file_diagnostics(path, require_main=True, mode="safe",
                             target="native", freestanding=False,
                             all_sites=False):
    """collect_diagnostics for a file, honouring its imports.

    Import-free files get full recovery. Files with imports go
    through load_program + check_multi with the same
    blank-and-retry recovery applied to the main file's lines
    (load_program's _source override re-resolves the imports
    against the scratch copy, so independent later errors in
    one function surface instead of hiding behind the first;
    errors inside imported files keep check_multi's
    one-per-function collection). Warnings and comptime errors
    come from the first program that loads.
    """
    with open(path, encoding="utf-8") as f:
        source = f.read()
    # Expansion-layer forms (@derive, macros, modules, ...)
    # must expand before diagnostics parse the file, or a
    # valid program reports parse errors at the attribute /
    # macro. An expansion error is itself the diagnostic
    # (it carries the original line/column). Expanded files
    # skip blank-line recovery: the expanded text is one
    # line, so recovery would blank the whole program.
    from .expand import expand_source
    try:
        expanded = expand_source(source)
    except ForgeError as e:
        return source, {"errors": [e], "warnings": []}
    if expanded != source:
        from .checker import check_multi
        from .compiler import load_program
        try:
            program = load_program(path, _source=expanded)
        except ForgeError as e:
            return source, {"errors": [e], "warnings": []}
        _eff, _cap, errors = check_multi(
            program, require_main=require_main,
            freestanding=freestanding, target=target, mode=mode)
        errors = list(errors) + comptime_errors(program)
        errors = (_all_sites(errors, set()) if all_sites
                  else minimize(errors))
        warnings = minimize(suppress_explained_warnings(
            collect_warnings(program), errors))
        return source, {"errors": errors, "warnings": warnings}
    if not _IMPORT_RE.search(source):
        return source, collect_diagnostics(
            source, require_main=require_main, mode=mode,
            target=target, freestanding=freestanding,
            all_sites=all_sites)
    from .checker import check_multi
    from .compiler import load_program

    errors = []
    program = None
    scratch = source
    recovery_declared = set()
    for _ in range(8):
        try:
            loaded = load_program(path, _source=scratch)
        except ForgeError as e:
            if all((e.line, e.message) != (x.line, x.message)
                   for x in errors):
                errors.append(e)
            if not _recoverable_line(scratch, e.line):
                break
            scratch = _blank_line(scratch, e.line)
            continue
        if program is None:
            program = loaded
            errors.extend(comptime_errors(program))
        _eff, _cap, found = check_multi(
            loaded, require_main=require_main,
            freestanding=freestanding, target=target, mode=mode)
        fresh = [e for e in found
                 if all((e.line, e.message) != (x.line, x.message)
                        for x in errors)]
        if not fresh:
            break
        errors.extend(fresh)
        blanked = False
        # Not `e`: that name is the except-block variable above
        # (mypy: assignment to `e` outside except block).
        for err in fresh:
            if _recoverable_line(scratch, err.line):
                decl = re.search(r"\blet\s+(?:mut\s+)?(" + _IDENT
                                 + r")\b",
                                 scratch.splitlines()[err.line - 1])
                if decl:
                    recovery_declared.add(decl.group(1))
                scratch = _blank_line(scratch, err.line)
                blanked = True
        if not blanked:
            break
    errors = (_all_sites(errors, recovery_declared) if all_sites
              else minimize(errors))
    warnings = []
    if program is not None:
        warnings = minimize(suppress_explained_warnings(
            collect_warnings(program), errors))
    return source, {"errors": errors, "warnings": warnings}


# ------------------------------------------------------------------
# #358 expansion view
# ------------------------------------------------------------------

def expand_file(path):
    """Desugared/expanded source view of a checked program.

    Qasida has no user macros in v1; the expansion that exists
    is checker desugaring, and this shows it: promoted
    embedded fields/methods become explicit paths (#111),
    trait default methods materialise per impl (#110),
    operator/extension/overload methods appear under their
    mangled names (#107-#109), and generic instantiations are
    appended as concrete functions. The output is a reading
    view, not guaranteed re-compilable source.
    """
    from .checker import Checker
    from .compiler import load_program
    from .pretty import Formatter

    program = load_program(path)
    Checker(program).check(require_main=False)
    header = (
        "// qasida expand: desugared view (reading aid, not "
        "necessarily recompilable)\n"
        "// embedded promotion -> explicit paths; trait defaults "
        "materialised per impl;\n"
        "// operator/extension/overload methods under mangled "
        "names; generics instantiated.\n\n")
    return header + Formatter().fmt_program(program)


# ------------------------------------------------------------------
# #359 incremental error caching (persistent, per file hash)
# ------------------------------------------------------------------

def _cache_dir():
    return os.environ.get(
        "QASIDA_DIAG_CACHE",
        os.path.join(os.path.expanduser("~"), ".cache",
                     "qasida-diagnostics"))


def _content_key(path, mode, target, freestanding, werror):
    """Hash of the file plus its transitive local imports."""
    digest = hashlib.sha256()
    # The compiler version is part of the key (perf slice,
    # 30 Dec 2026): diagnostics semantics can change across
    # releases without DIAGNOSTICS_VERSION being bumped, and a
    # stale entry from an older compiler must never be served.
    digest.update(f"v{DIAGNOSTICS_VERSION}|qasida-{_COMPILER_VERSION}|"
                  f"{mode}|{target}|{freestanding}|{werror}\n".encode())
    seen = set()
    stack = [os.path.realpath(path)]
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        try:
            with open(current, "rb") as f:
                raw = f.read()
        except OSError:
            raw = b""
        digest.update(current.encode() + b"\0" + raw + b"\0")
        base = os.path.dirname(current)
        for imp in _IMPORT_RE.findall(raw.decode("utf-8", errors="ignore")):
            candidate = os.path.join(base, imp)
            if os.path.exists(candidate):
                stack.append(os.path.realpath(candidate))
    return digest.hexdigest()


def cached_file_diagnostics(path, mode="safe", target="native",
                            freestanding=False, werror=False):
    """Diagnostics for ``path``, reusing the on-disk cache.

    Returns (result_dict, cache_hit) where result_dict holds
    JSON-serializable diagnostic dicts. The key is a content
    hash of the file and its transitive imports plus the
    check flags, so any edit -- in the file or an import --
    invalidates automatically; unchanged files never re-check.
    """
    key = _content_key(path, mode, target, freestanding, werror)
    cache_path = os.path.join(_cache_dir(), key + ".json")
    try:
        with open(cache_path, encoding="utf-8") as f:
            return json.load(f), True
    except (OSError, ValueError):
        pass
    source, result = collect_file_diagnostics(
        path, mode=mode, target=target, freestanding=freestanding,
        all_sites=True)

    def _dicts(diags):
        out = []
        for e in diags:
            d = e.to_dict(path)
            fix = suggested_fix(e, source)
            if fix:
                d["suggested_edits"] = [fix]
            out.append(d)
        return out

    payload = {
        "errors": _dicts(result["errors"]),
        "warnings": _dicts(result["warnings"]),
    }
    try:
        os.makedirs(_cache_dir(), exist_ok=True)
        tmp = cache_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, sort_keys=True)
        os.replace(tmp, cache_path)
    except OSError:
        pass  # cache is an optimisation; never fail a check for it
    return payload, False
