"""Qasida doc generator (qasida doc <file.fg> [--format md|json]).

Parses a file and emits Markdown or structured JSON for every struct
(with fields and invariant), enum (with variants/payloads), trait, impl
methods, alias, newtype, and function (with leading // comments, default
and variadic params, requires/ensures contracts, effect, capabilities,
needs, fails, and assurance declarations; capabilities/needs/fails also
ride in the rendered signature, in clause order). Does not require
fn main(), so it works on stdlib modules directly.
"""
import json

from .lexer import tokenize
from .parser import Parser
from .pretty import fmt_expr, fmt_params


def leading_comments(source, line):
    """Collect // comment lines directly above a 1-based definition line."""
    lines = source.splitlines()
    out = []
    i = (line or 1) - 2
    while i >= 0:
        s = lines[i].strip()
        if s.startswith("//"):
            out.append(s[2:].strip())
            i -= 1
        else:
            break
    return "\n".join(reversed(out))


def _caps_str(caps):
    if isinstance(caps, list):
        return "none" if not caps else ", ".join(caps)
    return caps


def format_fn_signature(fn):
    """Render a function signature string with generics, defaults,
    variadic, return type, and the capabilities / needs / fails
    clauses (canonical clause order) when declared, so docgen, LSP
    hover/completion/signature help, and graph all surface the same
    service and error surface the checker enforces."""
    tparams = list(getattr(fn, "type_params", None) or []) + [
        f"row {r}" for r in (getattr(fn, "row_params", None) or [])]
    gen = f"<{', '.join(tparams)}>" if tparams else ""
    params = fmt_params(
        fn.params,
        getattr(fn, "defaults", None),
        getattr(fn, "variadic", -1),
    )
    ret = f" -> {fn.ret}" if fn.ret != "void" else ""
    prefix = "extern " if getattr(fn, "is_extern", False) else ""
    clauses = ""
    caps = _caps_str(getattr(fn, "capabilities", None))
    if caps is not None:
        clauses += f" capabilities {caps}"
    needs = getattr(fn, "needs", None)
    if needs:
        clauses += " needs { " + ", ".join(needs) + " }"
    fails = getattr(fn, "fails", None)
    if fails is not None:
        clauses += " fails { " + ", ".join(fails) + " }" if fails else " fails {}"
    if getattr(fn, "row_var", None):
        clauses += f" row {fn.row_var}"
    return f"{prefix}fn {fn.name}{gen}({params}){ret}{clauses}"


def _fn_metadata(fn, source):
    """Build structured documentation metadata for a FuncDef."""
    req = getattr(fn, "requires", None)
    ens = getattr(fn, "ensures", None)
    caps_str = _caps_str(getattr(fn, "capabilities", None))
    return {
        "kind": "extern_fn" if getattr(fn, "is_extern", False) else "fn",
        "name": fn.name,
        "signature": format_fn_signature(fn),
        "doc": leading_comments(source, fn.line),
        "line": fn.line,
        "col": fn.col,
        "requires": fmt_expr(req) if req is not None else None,
        "ensures": fmt_expr(ens) if ens is not None else None,
        "effect": getattr(fn, "effect", None) or getattr(fn, "file_effect", None),
        "capabilities": caps_str,
        "needs": getattr(fn, "needs", None),
        "fails": getattr(fn, "fails", None),
        "assurance": getattr(fn, "assurance", None) or getattr(fn, "file_assurance", None),
    }


def extract_doc_items(source):
    """Parse source and return a structured documentation dictionary."""
    prog = Parser(tokenize(source)).parse_program()
    structs = []
    for sd in (prog.structs or []):
        inv = getattr(sd, "invariant", None)
        tparams = getattr(sd, "type_params", None) or []
        structs.append({
            "kind": "struct",
            "name": sd.name,
            "type_params": tparams,
            "fields": [{"name": n, "type": t} for n, t in sd.fields],
            "embeds": list(getattr(sd, "embeds", None) or []),
            "invariant": fmt_expr(inv) if inv is not None else None,
            "doc": leading_comments(source, sd.line),
            "line": sd.line,
            "col": sd.col,
        })
    enums = []
    for ed in (prog.enums or []):
        payloads = getattr(ed, "variant_payloads", None) or {}
        enums.append({
            "kind": "enum",
            "name": ed.name,
            "type_params": getattr(ed, "type_params", None) or [],
            "variants": [
                {"name": v, "payload": payloads.get(v)} for v in ed.variants
            ],
            "doc": leading_comments(source, ed.line),
            "line": ed.line,
            "col": ed.col,
        })
    traits = []
    for td in (prog.traits or []):
        methods = []
        for (mname, mparams, mret, mline, _mcol, mbody,
             mself) in td.methods:
            ret = f" -> {mret}" if mret != "void" else ""
            ps = fmt_params(mparams)
            if mself:
                ps = "self" + (", " + ps if ps else "")
            methods.append({
                "name": mname,
                "signature": f"fn {mname}({ps}){ret}",
                "default": mbody is not None,
                "line": mline,
            })
        traits.append({
            "kind": "trait",
            "name": td.name,
            "methods": methods,
            "doc": leading_comments(source, td.line),
            "line": td.line,
            "col": td.col,
        })
    impls = []
    for idf in (prog.impls or []):
        impls.append({
            "kind": "impl",
            "struct": idf.struct,
            "trait": idf.trait,
            "methods": [_fn_metadata(m, source) for m in idf.methods],
            "line": idf.line,
            "col": idf.col,
        })
    aliases = [
        {
            "kind": "alias",
            "name": ad.name,
            "target": ad.target,
            "doc": leading_comments(source, ad.line),
            "line": ad.line,
            "col": ad.col,
        }
        for ad in (prog.aliases or [])
    ]
    newtypes = [
        {
            "kind": "newtype",
            "name": nd.name,
            "target": nd.target,
            "doc": leading_comments(source, nd.line),
            "line": nd.line,
            "col": nd.col,
        }
        for nd in (prog.newtypes or [])
    ]
    functions = [_fn_metadata(fn, source) for fn in prog.funcs]
    return {
        "file_effect": getattr(prog, "effect_default", None),
        "file_capabilities": (
            "none" if isinstance(getattr(prog, "capabilities_default", None), list)
            and not prog.capabilities_default
            else (", ".join(prog.capabilities_default)
                  if isinstance(getattr(prog, "capabilities_default", None), list)
                  else getattr(prog, "capabilities_default", None))
        ),
        "file_assurance": getattr(prog, "assurance_default", None),
        "structs": structs,
        "enums": enums,
        "traits": traits,
        "impls": impls,
        "aliases": aliases,
        "newtypes": newtypes,
        "functions": functions,
    }


def _render_fn_md(fn, heading="##"):
    lines = [f"{heading} {fn['signature']}\n"]
    if fn["doc"]:
        lines.append(fn["doc"] + "\n")
    clauses = []
    if fn["requires"] is not None:
        clauses.append(f"- `requires`: `{fn['requires']}`")
    if fn["ensures"] is not None:
        clauses.append(f"- `ensures`: `{fn['ensures']}`")
    if fn["effect"] is not None:
        clauses.append(f"- `effect`: `{fn['effect']}`")
    if fn["capabilities"] is not None:
        clauses.append(f"- `capabilities`: `{fn['capabilities']}`")
    if fn.get("needs"):
        clauses.append("- `needs`: `{ " + ", ".join(fn["needs"]) + " }`")
    if fn["fails"] is not None:
        clauses.append("- `fails`: `{ " + ", ".join(fn["fails"]) + " }`"
                       if fn["fails"] else "- `fails`: `{}`")
    if fn["assurance"] is not None:
        clauses.append(f"- `assurance`: `{fn['assurance']}`")
    if clauses:
        lines.append("\n".join(clauses) + "\n")
    lines.append("\n")
    return "".join(lines)


def _render_defaults_md(data):
    notes = [
        f"{label}: `{data[key]}`"
        for label, key in (
            ("effect", "file_effect"),
            ("capabilities", "file_capabilities"),
            ("assurance", "file_assurance"),
        )
        if data[key]
    ]
    return f"Module defaults: {', '.join(notes)}\n\n" if notes else ""


def _render_simple_def_md(heading, doc):
    return f"{heading}\n{doc}\n\n" if doc else f"{heading}\n\n"


def _render_struct_md(sd):
    gen = f"<{', '.join(sd['type_params'])}>" if sd["type_params"] else ""
    parts = [f"## struct {sd['name']}{gen}\n"]
    if sd["doc"]:
        parts.append(sd["doc"] + "\n")
    parts.extend(f"- `{fld['name']}: {fld['type']}`\n" for fld in sd["fields"])
    if sd["invariant"] is not None:
        parts.append(f"- `invariant`: `{sd['invariant']}`\n")
    parts.append("\n")
    return "".join(parts)


def _render_enum_md(ed):
    gen = f"<{', '.join(ed['type_params'])}>" if ed["type_params"] else ""
    variants = [
        f"{v['name']}({v['payload']})" if v["payload"] else v["name"]
        for v in ed["variants"]
    ]
    head = f"## enum {ed['name']}{gen}\n"
    body = f"{ed['doc']}\n" if ed["doc"] else ""
    return f"{head}{body}Variants: {', '.join(variants)}\n\n"


def _render_trait_md(td):
    parts = [f"## trait {td['name']}\n"]
    if td["doc"]:
        parts.append(td["doc"] + "\n")
    parts.extend(
        f"- `{m['signature']}`"
        + (" (default)" if m.get("default") else "") + "\n"
        for m in td["methods"])
    parts.append("\n")
    return "".join(parts)


def _render_impl_md(idf):
    target = f"{idf['trait']} for {idf['struct']}" if idf["trait"] else idf["struct"]
    return f"## impl {target}\n\n" + "".join(_render_fn_md(m, heading="###") for m in idf["methods"])


def generate_docs(source, fmt="md"):
    """Generate documentation in Markdown ('md') or JSON ('json')."""
    data = extract_doc_items(source)
    if fmt == "json":
        return json.dumps(data, indent=2) + "\n"
    out = [_render_defaults_md(data)]
    out.extend(_render_simple_def_md(f"## type {a['name']} = {a['target']}", a["doc"]) for a in data["aliases"])
    out.extend(_render_simple_def_md(f"## newtype {n['name']} = {n['target']}", n["doc"]) for n in data["newtypes"])
    out.extend(_render_struct_md(sd) for sd in data["structs"])
    out.extend(_render_enum_md(ed) for ed in data["enums"])
    out.extend(_render_trait_md(td) for td in data["traits"])
    out.extend(_render_fn_md(fn) for fn in data["functions"])
    out.extend(_render_impl_md(idf) for idf in data["impls"])
    return "".join(out)


def docs_for_file(path, fmt="md"):
    with open(path, encoding="utf-8") as f:
        return generate_docs(f.read(), fmt=fmt)
