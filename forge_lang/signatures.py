"""Machine-readable stdlib signatures (`qasida signatures`).

Blood (Anomaly) steal, 26 Dec 2026: Blood bundles machine-readable
signature files for its standard library so an agent can load the
callable surface without reading bodies. Qasida already had
`specs/stdlib.md`, but that lists only contracted/declared
functions; most of the stdlib surface was invisible to an agent
that did not grep 698 files. This module extracts every top-level
signature -- functions, structs, enums, traits, impl methods,
aliases, newtypes -- from a .fg file (or the whole stdlib) with
the real parser, and emits deterministic JSON. Bodies, contracts
and inferred levels stay where they already live
(`specs/stdlib.md`, `check --dump-effects`); this is the index.

Usage:
    qasida signatures result.fg     one module (stdlib name or path)
    qasida signatures --all         every stdlib module
    qasida signatures --list        module names only
Output is JSON on stdout, sorted, no timestamps, no absolute
paths, so two runs byte-compare equal.
"""

import os

STDLIB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "stdlib")


def _fn_sig(fn):
    from .pretty import fmt_params
    tp_items = list(fn.type_params or []) + [
        f"row {r}" for r in (getattr(fn, "row_params", None) or [])]
    tp = "<" + ", ".join(tp_items) + ">" if tp_items else ""
    ret = f" -> {fn.ret}" if fn.ret and fn.ret != "void" else ""
    params = fmt_params(fn.params, getattr(fn, "defaults", None),
                        getattr(fn, "variadic", -1))
    extern = "extern " if getattr(fn, "is_extern", False) else ""
    row = f" row {fn.row_var}" if getattr(fn, "row_var", None) else ""
    return f"{extern}fn {fn.name}{tp}({params}){ret}{row}"


def module_signatures(path, display_name=None):
    """Signature dict for one .fg file, parsed with the real parser."""
    from .parser import parse
    with open(path, encoding="utf-8") as f:
        prog = parse(f.read())
    out = {
        "module": display_name or os.path.basename(path),
        "imports": sorted(prog.imports or []),
        "functions": sorted(_fn_sig(fn) for fn in (prog.funcs or [])),
        "structs": [],
        "enums": [],
        "traits": [],
        "impls": [],
        "aliases": [],
        "newtypes": [],
    }
    for s in prog.structs or []:
        tp = ""
        if s.type_params:
            tp = "<" + ", ".join(s.type_params) + ">"
        fields = [f"{n}: {t}" for n, t in (s.fields or [])]
        out["structs"].append({
            "name": s.name,
            "signature": f"struct {s.name}{tp} {{ " +
                         "; ".join(fields) + " }",
            "fields": fields,
        })
    for e in prog.enums or []:
        tp = ""
        if e.type_params:
            tp = "<" + ", ".join(e.type_params) + ">"
        payloads = e.variant_payloads or {}
        variants = []
        for v in e.variants or []:
            variants.append(f"{v}({payloads[v]})" if payloads.get(v)
                            else v)
        out["enums"].append({
            "name": e.name,
            "signature": f"enum {e.name}{tp} {{ " +
                         ", ".join(variants) + " }",
            "variants": variants,
        })
    for t in prog.traits or []:
        methods = []
        for m in t.methods or []:
            name, params, ret = m[0], m[1], m[2]
            from .pretty import fmt_params
            r = f" -> {ret}" if ret and ret != "void" else ""
            methods.append(f"fn {name}({fmt_params(params)}){r}")
        out["traits"].append({
            "name": t.name,
            "signature": f"trait {t.name}",
            "methods": sorted(methods),
        })
    for im in prog.impls or []:
        head = (f"impl {im.trait} for {im.struct}" if im.trait
                else f"impl {im.struct}")
        out["impls"].append({
            "signature": head,
            "methods": sorted(_fn_sig(m) for m in (im.methods or [])),
        })
    for a in prog.aliases or []:
        out["aliases"].append({
            "name": a.name,
            "signature": f"type {a.name} = {getattr(a, 'target', '')}",
        })
    for nt in prog.newtypes or []:
        out["newtypes"].append({
            "name": nt.name,
            "signature": f"newtype {nt.name}({getattr(nt, 'target', '')})",
        })
    for key in ("structs", "enums", "traits", "impls", "aliases",
                "newtypes"):
        out[key].sort(key=lambda d: d["signature"])
    return out


def stdlib_modules():
    return sorted(f for f in os.listdir(STDLIB_DIR)
                  if f.endswith(".fg"))


def resolve_module(name):
    """A stdlib module name ('result' / 'result.fg') or a file path."""
    if os.path.isfile(name):
        return name
    cand = name if name.endswith(".fg") else name + ".fg"
    path = os.path.join(STDLIB_DIR, cand)
    if os.path.isfile(path):
        return path
    return None


def all_signatures():
    modules = []
    errors = []
    for name in stdlib_modules():
        try:
            modules.append(module_signatures(
                os.path.join(STDLIB_DIR, name), name))
        except Exception as exc:  # noqa: BLE001 - a module that does not parse is
            # reported by name, never silently dropped or guessed.
            errors.append({"module": name, "error": str(exc)})
    return {"modules": modules, "errors": errors}
