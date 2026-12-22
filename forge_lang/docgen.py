"""Qasida doc generator (qasida doc <file.fg> [--format md|json]).

Parses a file and emits Markdown or structured JSON for every struct
(with fields and invariant), enum (with variants/payloads), trait, impl
methods, alias, newtype, and function (with leading // comments, default
and variadic params, requires/ensures contracts, effect, capabilities,
and assurance declarations). Does not require fn main(), so it works on
stdlib modules directly.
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


def format_fn_signature(fn):
    """Render a function signature string with generics, defaults, variadic, and return type."""
    tparams = getattr(fn, "type_params", None) or []
    gen = f"<{', '.join(tparams)}>" if tparams else ""
    params = fmt_params(
        fn.params,
        getattr(fn, "defaults", None),
        getattr(fn, "variadic", -1),
    )
    ret = f" -> {fn.ret}" if fn.ret != "void" else ""
    prefix = "extern " if getattr(fn, "is_extern", False) else ""
    return f"{prefix}fn {fn.name}{gen}({params}){ret}"


def _fn_metadata(fn, source):
    """Build structured documentation metadata for a FuncDef."""
    req = getattr(fn, "requires", None)
    ens = getattr(fn, "ensures", None)
    caps = getattr(fn, "capabilities", None)
    if isinstance(caps, list):
        caps_str = "none" if not caps else ", ".join(caps)
    else:
        caps_str = caps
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
        for mname, mparams, mret, mline, _mcol in td.methods:
            ret = f" -> {mret}" if mret != "void" else ""
            methods.append({
                "name": mname,
                "signature": f"fn {mname}({fmt_params(mparams)}){ret}",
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
    if fn["assurance"] is not None:
        clauses.append(f"- `assurance`: `{fn['assurance']}`")
    if clauses:
        lines.append("\n".join(clauses) + "\n")
    lines.append("\n")
    return "".join(lines)


def generate_docs(source, fmt="md"):
    """Generate documentation in Markdown ('md') or JSON ('json')."""
    data = extract_doc_items(source)
    if fmt == "json":
        return json.dumps(data, indent=2) + "\n"
    out = []
    header_notes = []
    if data["file_effect"]:
        header_notes.append(f"effect: `{data['file_effect']}`")
    if data["file_capabilities"]:
        header_notes.append(f"capabilities: `{data['file_capabilities']}`")
    if data["file_assurance"]:
        header_notes.append(f"assurance: `{data['file_assurance']}`")
    if header_notes:
        out.append("Module defaults: " + ", ".join(header_notes) + "\n\n")
    for ad in data["aliases"]:
        out.append(f"## type {ad['name']} = {ad['target']}\n")
        if ad["doc"]:
            out.append(ad["doc"] + "\n")
        out.append("\n")
    for nd in data["newtypes"]:
        out.append(f"## newtype {nd['name']} = {nd['target']}\n")
        if nd["doc"]:
            out.append(nd["doc"] + "\n")
        out.append("\n")
    for sd in data["structs"]:
        gen = f"<{', '.join(sd['type_params'])}>" if sd["type_params"] else ""
        out.append(f"## struct {sd['name']}{gen}\n")
        if sd["doc"]:
            out.append(sd["doc"] + "\n")
        for fld in sd["fields"]:
            out.append(f"- `{fld['name']}: {fld['type']}`\n")
        if sd["invariant"] is not None:
            out.append(f"- `invariant`: `{sd['invariant']}`\n")
        out.append("\n")
    for ed in data["enums"]:
        gen = f"<{', '.join(ed['type_params'])}>" if ed["type_params"] else ""
        out.append(f"## enum {ed['name']}{gen}\n")
        if ed["doc"]:
            out.append(ed["doc"] + "\n")
        parts = [
            f"{v['name']}({v['payload']})" if v["payload"] else v["name"]
            for v in ed["variants"]
        ]
        out.append(f"Variants: {', '.join(parts)}\n\n")
    for td in data["traits"]:
        out.append(f"## trait {td['name']}\n")
        if td["doc"]:
            out.append(td["doc"] + "\n")
        for m in td["methods"]:
            out.append(f"- `{m['signature']}`\n")
        out.append("\n")
    for fn in data["functions"]:
        out.append(_render_fn_md(fn))
    for idf in data["impls"]:
        target = f"{idf['trait']} for {idf['struct']}" if idf["trait"] else idf["struct"]
        out.append(f"## impl {target}\n\n")
        for m in idf["methods"]:
            out.append(_render_fn_md(m, heading="###"))
    return "".join(out)


def docs_for_file(path, fmt="md"):
    with open(path, encoding="utf-8") as f:
        return generate_docs(f.read(), fmt=fmt)
