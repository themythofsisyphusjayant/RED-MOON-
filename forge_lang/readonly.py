"""Readonly views, deep for arrays and structs (Top-500 #13).

A readonly view is spelled ``readonly [T]`` (or ``readonly
[T; N]`` for a sized array) or ``readonly Box`` for a struct:
a handle through which a value can be read (index, len,
iteration, field reads) but not written (no push, no index
assignment, no field assignment, and no write through any
array or struct reachable from it). A mutable array or struct
coerces to a readonly view of the same type; a view never
coerces back, and array kinds never mix.

Semantics, all checked:
- The underlying arrays are shared (the same refcounted
  buffers), so mutations through the original mutable handle
  are visible through the view. Deep: an array or struct
  retrieved from a view (element, field, match binding,
  loop variable) is itself a readonly view, so interior
  mutation through a plain parameter is a compile error,
  never a hidden caller-visible write.
- Explicit mut parameters: `fn f(mut xs: [int])` /
  `fn f(mut b: Box)` may write through the parameter; a
  plain array parameter, and a plain struct parameter whose
  type transitively contains an array (a heap interior),
  bind as readonly views inside the body, so mutation
  through a call is visible in the signature, never hidden.
  A heap-free struct (only scalars, strings and heap-free
  composites) is a plain value copy: writes on the copy are
  never caller-visible, so it binds plain and the
  copy-to-let-mut idiom keeps working. A method receiver
  follows the same rule.
  The spelling is stored as the type prefix "mut " (like
  "readonly "). A mut parameter is exclusive at the call
  site: no other argument (or the receiver) may come from
  the same root variable. Note a mut array parameter still
  receives the array handle by value: index writes are
  caller-visible, but push (which may reallocate) grows
  only the callee's handle, so the caller's length is
  unchanged. Likewise a mut struct parameter is the struct
  value itself: scalar field assignment is local to the
  callee, array index writes through it are caller-visible,
  and push on an array field grows only the callee's handle.
- Representation is the existing heap array / struct value:
  like sized arrays, the view is a type-level contract over
  shared runtime.
- Tuple and enum interiors deepen too: a plain
  ``(int, [int])`` parameter binds as ``(int, readonly
  [int])`` and a plain enum parameter whose payloads
  transitively contain an array binds as ``readonly E``;
  match bindings extracted from a readonly enum are
  themselves readonly views. ``readonly (int, [int])``
  and ``readonly E`` may also be written directly.
- Limits: readonly applies to array, struct, tuple and
  enum types (strings are already immutable); `mut self`
  is not supported (a
  method that must write takes the struct as an explicit
  mut parameter of a free function); big32 and WASM reject
  readonly programs with named errors.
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


def deep_readonly(t, is_struct=None, deepen=None):
    """The readonly view of a heap-carrying type, else t.
    deepen(t), when given, is the checker's full deepening
    (arrays, heap structs, tuples element-wise, heap
    enums); is_struct(t) is the legacy struct-only form."""
    if deepen is not None:
        return deepen(t)
    if not isinstance(t, str) or is_readonly(t) or is_mut_param(t):
        return t
    if t.startswith("[") and t.endswith("]"):
        return PREFIX + t
    if is_struct is not None and is_struct(t):
        return PREFIX + t
    return t


def param_binding_type(t, variadic=False, is_struct=None, deepen=None):
    """Type a parameter is bound as inside the callee body.
    A non-mut array or struct parameter is a readonly view
    (deep: elements and fields retrieved from it are
    readonly too, via elem_type and field access); a mut
    parameter binds as the plain mutable type. The variadic
    pack is a fresh caller-built array, so it binds mutable.
    Everything else binds as declared."""
    if is_mut_param(t):
        return mut_inner(t)
    if variadic:
        return t
    return deep_readonly(t, is_struct, deepen)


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
