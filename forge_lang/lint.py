"""`qasida lint`: opt-in ergonomics lints (Python-only in v1).

Reuses the diagnostics warning engine (W001 unused variable,
W002 unused function) and adds four rules, capped deliberately:

  W003  unused import (no symbol from the imported file is used)
  W004  silently discarded Result/bool return value
  W005  shadowing an outer binding in a nested scope
  W006  `let mut` binding that is never written after declaration

W002 is suppressed for library files (no `main`, or `--lib`):
every function in an imported/stdlib file is "unused" from that
file's own point of view, so reporting it would flood. Names
starting with `_` opt out of W001/W005/W006. Rules can be allowed
per project with `[lint] allow = "W005, W006"` in forge.toml or
per run with `--allow W005`.

`--fix` applies only the mechanically safe edits: the W001
`_`-rename (diagnostics.suggested_fix) and deleting a W003
unused-import line. Everything else is hint-only.
"""

import os
import re

from . import ast_nodes as A
from .diagnostics import collect_warnings, suggested_fix
from .effects import BUILTIN_RET
from .errors import ForgeError
from .parser import parse

# Builtins that only read their arguments: passing a `let mut`
# binding to one of these cannot be a hidden write (W006).
_READONLY_CALLS = frozenset({
    "println", "print", "len", "str_compare", "starts_with",
    "ends_with", "substr", "trim", "split", "join", "abs",
    "sqrt", "exp", "log", "sin", "cos", "tan", "pow",
    "parse_int", "parse_float", "file_exists", "is_dir",
    "assert", "range",
})
# Builtins whose first argument is written in place (W006).
_MUTATING_CALLS = frozenset({"push", "pop", "sort", "reverse",
                             "insert", "remove", "clear"})


def _walk(node, seen=None):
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


def _warn(code, message, line, col, hint, edits=None):
    return ForgeError(message, line, col, code=code,
                      severity="warning", hint=hint,
                      suggested_edits=edits or [])


# ------------------------------------------------------------------
# W003 unused import
# ------------------------------------------------------------------

def _resolve_import(imp, source_dir):
    stdlib = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "stdlib")
    for base in (source_dir, os.getcwd(), stdlib):
        if base:
            path = os.path.join(base, imp)
            if os.path.isfile(path):
                return path
    return None


def _defined_names(program):
    names = set()
    for group in (program.funcs, program.structs, program.enums,
                  program.traits, program.aliases, program.newtypes):
        for item in group or []:
            if getattr(item, "name", None):
                names.add(item.name)
    for impl in program.impls or []:
        for method in impl.methods or []:
            names.add(method.name)
    return names


def _used_names(program, source):
    used = set()
    for node in _walk(program):
        if isinstance(node, (A.Call, A.Var, A.StructLit)):
            used.add(node.name)
        elif isinstance(node, A.MethodCall):
            used.add(node.method)
    # Type spellings (Result<int, str>, annotations, params) are
    # strings in the AST, so scan identifier tokens in the source
    # outside the import lines themselves.
    body = re.sub(r'^\s*import\s+"[^"]+"\s*;', "", source,
                  flags=re.MULTILINE)
    used.update(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", body))
    return used


def _unused_imports(program, source, source_dir):
    out = []
    if not program.imports:
        return out
    used = _used_names(program, source)
    lines = source.splitlines()
    for imp in program.imports:
        path = _resolve_import(imp, source_dir)
        if path is None:
            continue  # unresolvable: cannot prove it unused
        try:
            with open(path, encoding="utf-8") as f:
                imported = parse(f.read())
        except (OSError, ForgeError):
            continue
        defined = _defined_names(imported)
        if not defined or defined & used:
            continue
        line_no = next(
            (i for i, text in enumerate(lines, 1)
             if re.match(r'\s*import\s+"' + re.escape(imp) + r'"\s*;',
                         text)), 1)
        text = lines[line_no - 1] if line_no <= len(lines) else ""
        out.append(_warn(
            "W003", f"unused import '{imp}': no symbol it defines "
            f"is used in this file", line_no, 1,
            "remove the import, or use one of its symbols",
            edits=[{"line": line_no, "col": 1, "old": text,
                    "new": "", "kind": "unused-import"}]))
    return out


# ------------------------------------------------------------------
# W004 discarded Result/bool
# ------------------------------------------------------------------

def _discarded(program):
    ret_types = {fn.name: (fn.ret or "") for fn in program.funcs or []}
    out = []
    for node in _walk(program):
        if not isinstance(node, A.ExprStmt):
            continue
        call = node.expr
        if not isinstance(call, A.Call):
            continue
        ret = ret_types.get(call.name) or BUILTIN_RET.get(call.name, "")
        if ret == "bool" or ret.startswith("Result<"):
            out.append(_warn(
                "W004",
                f"return value of '{call.name}' ({ret}) is "
                f"silently discarded",
                call.line, call.col,
                f"check the {ret} result, or bind it explicitly "
                f"with 'let _ = {call.name}(...);' if ignoring "
                f"it is intentional"))
    return out


# ------------------------------------------------------------------
# W005 shadowing + W006 mut-never-written (scope walk)
# ------------------------------------------------------------------

def _root_var_name(base):
    while isinstance(base, (A.Index, A.FieldAccess)):
        base = base.base
    return base.name if isinstance(base, A.Var) else None


def _collect_written_vars(body):
    written = set()
    for node in _walk(body):
        if isinstance(node, A.Assign):
            written.add(node.name)
        elif isinstance(node, (A.IndexAssign, A.FieldAssign)):
            base = node.base if isinstance(node, A.IndexAssign) \
                else node.target
            root = _root_var_name(base)
            if root is not None:
                written.add(root)
        elif isinstance(node, A.Call):
            if node.name in _MUTATING_CALLS and node.args \
                    and isinstance(node.args[0], A.Var):
                written.add(node.args[0].name)
            elif node.name not in _READONLY_CALLS:
                # A user/other call may take a `mut` parameter and
                # write through it; treat bare-Var args as writes.
                for arg in node.args:
                    if isinstance(arg, A.Var):
                        written.add(arg.name)
        elif isinstance(node, A.MethodCall):
            root = _root_var_name(node.base)
            if root is not None:
                written.add(root)
    return written


def _declare_binding(name, line, col, scopes, kind, out):
    if not name.startswith("_") and \
            any(name in s for s in scopes[:-1]):
        out.append(_warn(
            "W005",
            f"{kind} '{name}' shadows an outer binding of "
            f"the same name",
            line, col,
            "rename one of the bindings so both stay readable"))
    scopes[-1].add(name)


def _visit_scope_block(block, scopes, written, out):
    scopes.append(set())
    for stmt in getattr(block, "stmts", []) or []:
        _visit_scope_node(stmt, scopes, written, out)
    scopes.pop()


def _param_name(param):
    raw = param[0] if isinstance(param, (list, tuple)) else str(param)
    return raw.lstrip("mut ").strip()


def _visit_scope_node(node, scopes, written, out):
    if node is None or isinstance(node, (str, int, float, bool)):
        return
    if isinstance(node, A.Block):
        _visit_scope_block(node, scopes, written, out)
        return
    if isinstance(node, A.Let):
        _visit_scope_node(node.expr, scopes, written, out)
        _declare_binding(node.name, node.line, node.col, scopes,
                         "binding", out)
        if node.mutable and not node.name.startswith("_") \
                and node.name not in written:
            out.append(_warn(
                "W006",
                f"'{node.name}' is declared 'let mut' but is "
                f"never written after declaration",
                node.line, node.col,
                f"drop 'mut' (let {node.name} = ...) or write "
                f"to it"))
        return
    if isinstance(node, (A.For,)):
        _visit_scope_node(node.expr, scopes, written, out)
        scopes.append(set())
        _declare_binding(node.name, node.line, node.col, scopes,
                         "loop variable", out)
        # Loop body shares the loop variable's scope.
        for stmt in getattr(node.body, "stmts", []) or []:
            _visit_scope_node(stmt, scopes, written, out)
        scopes.pop()
        return
    if isinstance(node, (A.Lambda, A.NestedFn)):
        inner = [{_param_name(p) for p in node.params or []}]
        if isinstance(node.body, A.Block):
            _visit_scope_block(node.body, inner, written, out)
        else:
            _visit_scope_node(node.body, inner, written, out)
        return
    for value in vars(node).values() if hasattr(node, "__dict__") \
            else ():
        if isinstance(value, (list, tuple)):
            for item in value:
                _visit_scope_node(item, scopes, written, out)
        else:
            _visit_scope_node(value, scopes, written, out)


def _scope_findings(fn):
    out = []
    written = _collect_written_vars(fn.body)
    scopes = [{p[0].replace("mut ", "", 1).strip()
               if isinstance(p, (list, tuple)) else str(p)
               for p in fn.params or []}]
    if isinstance(fn.body, A.Block):
        _visit_scope_block(fn.body, scopes, written, out)
    return out


# ------------------------------------------------------------------
# Entry points
# ------------------------------------------------------------------

def lint_source(source, filename="", source_dir=None, allow=(),
                library=False):
    """Lint one source string; return [ForgeError] sorted."""
    program = parse(source)
    has_main = any(fn.name == "main" for fn in program.funcs or [])
    findings = [w for w in collect_warnings(program)
                if w.code == "W001"
                or (w.code == "W002" and has_main and not library)]
    findings += _unused_imports(program, source, source_dir)
    findings += _discarded(program)
    for fn in program.funcs or []:
        if fn.body is not None:
            findings += _scope_findings(fn)
    for impl in program.impls or []:
        for method in impl.methods or []:
            if getattr(method, "body", None) is not None:
                findings += _scope_findings(method)
    allowed = {c.strip().upper() for c in allow if c.strip()}
    findings = [f for f in findings if f.code not in allowed]
    # Attach the safe W001 edit so JSON consumers can apply it.
    for finding in findings:
        if finding.code == "W001" and not finding.suggested_edits:
            fix = suggested_fix(finding, source)
            if fix:
                finding.suggested_edits = [fix]
    findings.sort(key=lambda e: (e.line, e.col, e.code))
    return findings


def read_lint_allow(start_dir):
    """`[lint] allow = "W005, W006"` from the nearest forge.toml."""
    current = os.path.abspath(start_dir or os.getcwd())
    while True:
        path = os.path.join(current, "forge.toml")
        if os.path.isfile(path):
            section = None
            try:
                with open(path, encoding="utf-8") as f:
                    for raw in f:
                        line = raw.strip()
                        if line.startswith("[") and line.endswith("]"):
                            section = line[1:-1].strip()
                        elif section == "lint":
                            m = re.match(r'allow\s*=\s*"([^"]*)"', line)
                            if m:
                                return [c for c in
                                        re.split(r"[,\s]+", m.group(1))
                                        if c]
            except OSError:
                return []
            return []
        parent = os.path.dirname(current)
        if parent == current:
            return []
        current = parent


def apply_lint_fixes(source, findings):
    """Apply safe suggested edits; return (new_source, applied)."""
    edits = []
    for finding in findings:
        for edit in finding.suggested_edits or []:
            if edit not in edits:
                edits.append(edit)
    lines = source.split("\n")
    applied = []
    for edit in sorted(edits, key=lambda e: (e["line"], e["col"]),
                       reverse=True):
        idx = edit["line"] - 1
        if not 0 <= idx < len(lines):
            continue
        text, start = lines[idx], edit["col"] - 1
        if text[start:start + len(edit["old"])] != edit["old"]:
            continue
        lines[idx] = text[:start] + edit["new"] + \
            text[start + len(edit["old"]):]
        applied.append(edit)
    applied.reverse()
    return "\n".join(lines), applied


def lint_file(path, allow=(), library=False):
    """Return (source, findings) for one file."""
    with open(path, encoding="utf-8") as f:
        source = f.read()
    config_allow = read_lint_allow(
        os.path.dirname(os.path.abspath(path)))
    findings = lint_source(
        source, filename=path,
        source_dir=os.path.dirname(os.path.abspath(path)),
        allow=list(allow) + config_allow, library=library)
    return source, findings
