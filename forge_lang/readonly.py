"""Readonly collection views (Top-500 #13, v1).

A readonly view is spelled ``readonly [T]`` (or ``readonly
[T; N]`` for a sized array): a handle through which a collection
can be read (index, len, iteration) but not written (no push,
no index assignment). A mutable array coerces to a readonly
view of the same array kind (dynamic to dynamic, sized to
sized with the same length); a view never coerces back to a
mutable array, and kinds never mix.

v1 semantics, all checked:
- The underlying array is shared (the same refcounted buffer),
  so mutations through the original mutable handle are visible
  through the view. Array elements retrieved from a view are
  themselves readonly views (deep for arrays); struct elements
  are copies, as everywhere in Qasida.
- Explicit mut parameters: `fn f(mut xs: [int])` may write
  through xs; a plain `[int]` parameter binds as a readonly
  view inside the body, so mutation through a call is visible
  in the signature, never hidden. The spelling is stored as
  the type prefix "mut " (like "readonly ").
- Representation is the existing heap array: like sized arrays,
  the view is a type-level contract over shared runtime.
- v1 limits: readonly applies to array types only (strings are
  already immutable; readonly structs are a later slice);
  big32 and WASM reject readonly programs with named errors.
"""

PREFIX = "readonly "
MUT_PREFIX = "mut "


def is_mut_param(t):
    """True for a 'mut [T]' parameter type spelling (explicit
    mut parameter: the callee may write through the array)."""
    return isinstance(t, str) and t.startswith(MUT_PREFIX)


def mut_inner(t):
    return t[len(MUT_PREFIX):]


def strip_mut(t):
    return mut_inner(t) if is_mut_param(t) else t


def strip_mut_params(program):
    """Remove the mut marker from every parameter type in a
    program (checker-only semantics; called after checking,
    before infer/codegen, so downstream sees plain types)."""
    seen = set()

    def walk(node):
        if id(node) in seen or not hasattr(node, "__dict__"):
            return
        seen.add(id(node))
        params = getattr(node, "params", None)
        if isinstance(params, list) and params and all(
                isinstance(p, tuple) and len(p) == 2
                and isinstance(p[1], str) for p in params):
            node.params = [(n, strip_mut(t)) for n, t in params]
        for v in vars(node).values():
            if isinstance(v, list):
                for item in v:
                    walk(item)
            elif isinstance(v, dict):
                for item in v.values():
                    walk(item)
            else:
                walk(v)

    walk(program)


def param_binding_type(t, variadic=False):
    """Type a parameter is bound as inside the callee body.
    A non-mut array parameter is a readonly view (deep: its
    array elements are readonly too, via elem_type); a mut
    array parameter binds as the plain mutable array. The
    variadic pack is a fresh caller-built array, so it binds
    mutable. Everything else binds as declared."""
    if is_mut_param(t):
        return mut_inner(t)
    if variadic:
        return t
    if isinstance(t, str) and t.startswith("[") and t.endswith("]"):
        return PREFIX + t
    return t


def is_readonly(t):
    """True for a 'readonly ...' type spelling."""
    return isinstance(t, str) and t.startswith(PREFIX)


def readonly_inner(t):
    """The array type inside a readonly view spelling."""
    return t[len(PREFIX):]


def strip_readonly(t):
    """Remove a readonly prefix if present, else return t."""
    return readonly_inner(t) if is_readonly(t) else t


def find_readonly(program):
    """Every readonly type spelling used in a program, sorted.
    Mirrors the union/fixed/sized walks."""
    from . import ast_nodes as A
    found = set()

    def add(t):
        if isinstance(t, str) and is_readonly(t):
            found.add(t)

    def walk_block(block):
        for s in getattr(block, "stmts", []) or []:
            if isinstance(s, A.Let):
                add(s.ann)
            if isinstance(s, A.Cast):
                add(getattr(s, "target", None))
            if isinstance(s, A.Block):
                walk_block(s)
            for attr in ("body", "then", "els"):
                b = getattr(s, attr, None)
                if b is not None:
                    walk_block(b)
            for _pat, arm_body in getattr(s, "arms", []) or []:
                walk_block(arm_body)
            walk_expr(getattr(s, "expr", None))

    def walk_expr(e):
        if e is None:
            return
        if isinstance(e, A.Cast):
            add(getattr(e, "target", None))
        for v in vars(e).values():
            if isinstance(v, list):
                for item in v:
                    if hasattr(item, "__dict__"):
                        walk_expr(item)
            elif hasattr(v, "__dict__"):
                walk_expr(v)

    for fn in getattr(program, "funcs", []) or []:
        for _n, pt in getattr(fn, "params", []) or []:
            add(pt)
        add(getattr(fn, "ret", None))
        if getattr(fn, "body", None) is not None:
            walk_block(fn.body)
    for sd in getattr(program, "structs", None) or []:
        fields = sd.fields
        pairs = fields.items() if isinstance(fields, dict) else fields
        for _fname, ft in pairs:
            add(ft)
    for ed in getattr(program, "enums", None) or []:
        for pt in (getattr(ed, "variant_payloads", None) or {}).values():
            add(pt)
    from .traits import scan_trait_types
    scan_trait_types(program, add, walk_block)
    for impl in getattr(program, "impls", None) or []:
        for m in getattr(impl, "methods", []) or []:
            for _n, pt in getattr(m, "params", []) or []:
                add(pt)
            add(getattr(m, "ret", None))
            if getattr(m, "body", None) is not None:
                walk_block(m.body)
    return sorted(found)
