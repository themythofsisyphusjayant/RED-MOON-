"""Semantic program graph / agent IR emitter (`qasida graph <file.fg> [--json]`).

Produces a deterministic JSON graph of symbols, types, contracts, effects,
capabilities, assurance declarations, doc comments, and call-graph edges so
tools and AI coding agents can understand a program in one structured call.
"""

import json

from . import ast_nodes as A
from .checker import check_multi
from .compiler import load_program
from .docgen import format_fn_signature, leading_comments
from .effects import LEVEL_NAMES
from .pretty import fmt_expr


def _effect_name(val):
    if isinstance(val, int) and 0 <= val < len(LEVEL_NAMES):
        return LEVEL_NAMES[val]
    return val


def _collect_calls(node, out):
    """Collect direct function and method call names inside an AST node."""
    if node is None:
        return
    if isinstance(node, (list, tuple)):
        for item in node:
            _collect_calls(item, out)
        return
    if isinstance(node, A.Call):
        out.add(node.name)
    elif isinstance(node, A.MethodCall):
        out.add(f".{node.method}")
    fields = getattr(type(node), "__dataclass_fields__", None)
    if not fields:
        return
    for name in fields:
        _collect_calls(getattr(node, name, None), out)


def _caps_list(val):
    if isinstance(val, list):
        return list(val)
    if val is None:
        return None
    return [str(val)]


def _fn_node(fn, source, effect_levels, capability_sets):
    req = getattr(fn, "requires", None)
    ens = getattr(fn, "ensures", None)
    calls = set()
    _collect_calls(getattr(fn, "body", None), calls)
    return {
        "name": fn.name,
        "kind": "extern_fn" if getattr(fn, "is_extern", False) else "fn",
        "signature": format_fn_signature(fn),
        "line": fn.line,
        "col": fn.col,
        "doc": leading_comments(source, fn.line),
        "type_params": list(getattr(fn, "type_params", None) or []),
        "variadic": getattr(fn, "variadic", -1),
        "requires": fmt_expr(req) if req is not None else None,
        "ensures": fmt_expr(ens) if ens is not None else None,
        "declared_effect": getattr(fn, "effect", None) or getattr(fn, "file_effect", None),
        "inferred_effect": _effect_name(effect_levels.get(fn.name)),
        "declared_capabilities": _caps_list(getattr(fn, "capabilities", None)),
        "inferred_capabilities": capability_sets.get(fn.name),
        "assurance": getattr(fn, "assurance", None) or getattr(fn, "file_assurance", None),
        "calls": sorted(calls),
    }


def _struct_node(sd, source):
    inv = getattr(sd, "invariant", None)
    return {
        "name": sd.name,
        "type_params": list(getattr(sd, "type_params", None) or []),
        "fields": [{"name": n, "type": t} for n, t in sd.fields],
        "embeds": list(getattr(sd, "embeds", None) or []),
        "invariant": fmt_expr(inv) if inv is not None else None,
        "doc": leading_comments(source, sd.line),
        "line": sd.line,
        "col": sd.col,
    }


def _enum_node(ed, source):
    payloads = getattr(ed, "payloads", None) or {}
    return {
        "name": ed.name,
        "type_params": list(getattr(ed, "type_params", None) or []),
        "variants": [{"name": v, "payload": payloads.get(v)} for v in ed.variants],
        "doc": leading_comments(source, ed.line),
        "line": ed.line,
        "col": ed.col,
    }


def _trait_node(td, source):
    methods = []
    for m in (td.methods or []):
        mname, mparams, mret = m[0], m[1], m[2]
        methods.append({
            "name": mname,
            "params": [{"name": n, "type": t} for n, t in mparams],
            "ret": mret,
            "default": len(m) > 5 and m[5] is not None,
        })
    return {
        "name": td.name,
        "methods": methods,
        "doc": leading_comments(source, td.line),
        "line": td.line,
        "col": td.col,
    }


def _impl_node(idf):
    return {
        "trait": getattr(idf, "trait", None),
        "target": idf.struct,
        "methods": [m.name for m in (idf.methods or [])],
        "line": idf.line,
        "col": idf.col,
    }


def build_graph(path, mode="safe", target="native"):
    """Load, check (non-fatally), and return the semantic program graph dict."""
    with open(path, encoding="utf-8") as f:
        source = f.read()
    prog = load_program(path)
    effect_levels, capability_sets, errors = check_multi(
        prog, require_main=False, target=target, mode=mode,
    )
    fn_nodes = [_fn_node(fn, source, effect_levels, capability_sets)
                for fn in (prog.funcs or [])]
    defined = {f["name"] for f in fn_nodes}
    call_edges = [
        {"from": f["name"], "to": callee, "external": callee not in defined}
        for f in fn_nodes
        for callee in f["calls"]
    ]
    return {
        "schema_version": "1.0",
        "file": path,
        "ok": len(errors) == 0,
        "diagnostics": [e.to_dict(path) for e in errors],
        "imports": list(getattr(prog, "imports", None) or []),
        "aliases": [{"name": a.name, "target": a.target, "line": a.line}
                    for a in (getattr(prog, "aliases", None) or [])],
        "newtypes": [{"name": n.name, "target": n.target, "line": n.line}
                     for n in (getattr(prog, "newtypes", None) or [])],
        "structs": [_struct_node(s, source) for s in (prog.structs or [])],
        "enums": [_enum_node(e, source) for e in (prog.enums or [])],
        "traits": [_trait_node(t, source) for t in (getattr(prog, "traits", None) or [])],
        "impls": [_impl_node(i) for i in (getattr(prog, "impls", None) or [])],
        "functions": fn_nodes,
        "call_graph": call_edges,
    }


def graph_for_file(path, mode="safe", target="native"):
    """Return formatted JSON string for the semantic program graph of `path`."""
    return json.dumps(build_graph(path, mode=mode, target=target), indent=2) + "\n"
