"""Function-value types (Top-500 #103).

A fn type is a plain string, like every other Qasida type:
    "fn(int, str) -> bool"
    "fn(int)"             -- -> void is the default, as in fn declarations
    "fn() -> void"
    "fn(fn(int) -> int) -> int"
    "fn(str) -> str needs { fs }"
    "fn(int) -> int capabilities { console }"
    "fn(int) -> Result<int, Err> capabilities {}"
    "fn(int) -> Result<int, Err> needs { fs } fails { Io }"
    "fn(T) -> T row R"    -- row variable (below)

The trailing row (capabilities/needs/fails, in
fn-declaration clause order) is part of the type: a
callback parameter declaring `needs { fs }` may only be
called where fs is provided or propagated, a parameter
declaring `capabilities { console }` bounds the IO
domains calling it may touch (so an indirect call joins
that set instead of widening to all six), and only a
value whose own row is a subset may be passed. A plain
fn type means needs {} and fails/capabilities TOP
(undeclared: any variant may escape / any domain may be
touched, the pre-row meaning); an explicit `fails {}`
means no variant escapes and `capabilities {}` means no
IO domain is touched. A named function's value row is
its declared capabilities ceiling (or the file default,
or [] for `effect total`, own or file-default);
undeclared is TOP, so a pure callback fits
`capabilities {}` only once it declares
`capabilities none` (or total). The row is erased at
runtime: row and plain spellings share one C closure
type (fn_mangle ignores the row). Unlike a needs row, a
capabilities row carries no provide scope, so it may sit
in a container type (struct field, array element).

Row polymorphism: a function may bind one row variable,
`fn map<T, row R>(xs: [T], f: fn(T) -> T row R) -> [T]
row R`. The variable stands for the callback's whole
row (capabilities + needs + fails triple); the trailing
`row R` clause declares the function's own row as the
concrete clauses it also carries (capabilities/needs/
fails, usually none) unioned with R. At a call site R
binds to the callback argument's row, so a pure callback
keeps the caller capability-free, a console callback
joins console at the call site, a needs callback is
created (and its provider captured) at the call site,
and a fails callback's variants join the caller's error
set. A row variable may only appear as the trailing row
of a direct parameter fn type of its binder (v1); it is
erased at runtime like every row.

The parser (parser.py::parse_type) is the single funnel that
produces these spellings; everything here consumes them.
"""

SERVICE_KINDS = ("fs", "clock", "stdio", "env")
# Capability domains, canonical order (effects.CAPABILITIES).
CAPABILITY_KINDS = ("clock", "console", "file", "machine",
                    "net", "process")


FN_PREFIX = "fn("


def is_fn_type(t):
    """True when t is a fn-type string."""
    return isinstance(t, str) and t.startswith(FN_PREFIX)


def row_suffix(needs=None, fails=None, caps=None, row_var=None):
    """Canonical row suffix, clause order capabilities,
    needs, fails: " capabilities { console } needs { fs }".

    needs is a list of service kinds (canonical kind order)
    or None/[] for no needs clause; fails is a list of
    variant names, [] for an explicit `fails {}`, or None
    for no fails clause (TOP); caps is a list of capability
    domains, [] for an explicit `capabilities {}`, or None
    for no capabilities clause (TOP). A fails/caps list of
    ["*"] is the internal TOP marker for a value whose
    producer declared no such clause; it never parses from
    source.
    """
    if row_var:
        # A row variable is the whole row; concrete clauses
        # never combine with it inside one fn type (the
        # parser rejects that spelling).
        return " row " + row_var
    out = ""
    if caps is not None:
        if caps == ["*"]:
            out += " capabilities { * }"
        elif caps:
            kinds = [k for k in CAPABILITY_KINDS if k in caps]
            out += " capabilities { " + ", ".join(kinds) + " }"
        else:
            out += " capabilities {}"
    if needs:
        kinds = [k for k in SERVICE_KINDS if k in needs]
        out += " needs { " + ", ".join(kinds) + " }"
    if fails is not None:
        out += (" fails { " + ", ".join(fails) + " }"
                if fails else " fails {}")
    return out


def declared_cap_row(fn):
    """Capability row of a named function used as a value.

    Its declared ceiling (own clause wins, then the file
    default; `capabilities partial` opts out to TOP), []
    for `effect total` (total implies no IO) -- its own
    clause, or the file effect-total default when it has
    no effect clause of its own (`effect partial` and
    `effect never_panics` both keep the value TOP, as
    does a file capabilities default, which wins over
    the file effect default exactly as an own
    capabilities clause wins over an own effect clause)
    -- else the TOP marker ["*"]: undeclared proves
    nothing, so the value fits only a TOP expected row.
    """
    declared = getattr(fn, "capabilities", None)
    if isinstance(declared, list):
        return list(declared)
    if declared != "partial":
        file_default = getattr(fn, "file_capabilities", None)
        if isinstance(file_default, list):
            return list(file_default)
        if getattr(fn, "effect", None) == "total":
            return []
        if getattr(fn, "effect", None) is None and \
                getattr(fn, "file_effect", None) == "total":
            return []
    return ["*"]


def lambda_cap_row(expr):
    """Capability row of a lambda value: its declared
    `capabilities <set>` clause, else TOP ["*"]."""
    declared = getattr(expr, "capabilities", None)
    if isinstance(declared, list):
        return list(declared)
    return ["*"]


def fn_type_string(params, ret, needs=None, fails=None,
                   caps=None, row_var=None):
    """Build the canonical fn-type string.

    params is a list of (name, type) pairs (the FuncDef.params
    shape) or a list of type strings; ret is the return type
    string (\"void\" when the function returns nothing).
    """
    types = []
    for p in params:
        types.append(p[1] if isinstance(p, tuple) else p)
    return ("fn(" + ", ".join(types) + ") -> " + ret
            + row_suffix(needs, fails, caps, row_var))


def _row_split(t):
    """Split a fn type into (base, needs, fails, caps, row_var).

    The row is a trailing ` capabilities { ... }` and/or
    ` needs { ... }` and/or ` fails { ... }` after the
    return type. A row binds
    to the innermost fn type it follows (the parser's
    reading), so in "fn(int) -> fn(int) -> int needs
    { fs }" the row is the inner type's: stripping it
    would leave a base whose ret is a fn type, which is
    exactly the signal not to strip -- unless a second
    row group precedes it (an internally built outer row
    over a row-carrying inner ret), where the last group
    is the outer row.
    """
    needs, fails, caps = [], None, None
    row_var = None
    base = t
    # Trailing ` row R`: the whole row is the variable.
    # Same innermost-binding rule as the concrete groups:
    # a row after a fn-typed return belongs to the inner
    # type unless a concrete group precedes it.
    idx = base.rfind(" row ")
    if idx >= 0:
        tail = base[idx + 5:]
        if tail.isidentifier():
            cand = base[:idx]
            parts = _fn_parts_raw(cand)
            if not (parts is not None and is_fn_type(parts[1])
                    and not cand.endswith("}")):
                row_var = tail
                base = cand
    for kw in ("fails", "needs", "capabilities"):
        marker = " " + kw + " {"
        idx = base.rfind(marker)
        if idx < 0 or not base.endswith("}"):
            continue
        inner = base[idx + len(marker):-1].strip()
        names = [n.strip() for n in inner.split(",")
                 if n.strip()] if inner else []
        cand = base[:idx]
        parts = _fn_parts_raw(cand)
        if parts is not None and is_fn_type(parts[1]) \
                and not cand.endswith("}"):
            continue
        if kw == "fails":
            fails = names
        elif kw == "needs":
            needs = names
        else:
            caps = names
        base = cand
    return base, needs, fails, caps, row_var


def fn_row(t):
    """(needs, fails) row of a fn type string.

    needs is a list of kinds ([] when no clause); fails is
    a list of variants, [] for `fails {}`, ["*"] for the
    internal TOP marker, or None when no clause (also TOP
    in a declared position). Non-fn types give ([], None).
    """
    if not is_fn_type(t):
        return [], None
    _base, needs, fails, _caps, _rv = _row_split(t)
    return needs, fails


def fn_cap_row(t):
    """Capability row of a fn type string: a list of
    domains, [] for `capabilities {}`, ["*"] for the
    internal TOP marker, or None when no clause (also TOP
    in a declared position). Non-fn types give None."""
    if not is_fn_type(t):
        return None
    return _row_split(t)[3]


def fn_row_var(t):
    """Row variable of a fn type string ("R" for
    `fn(T) -> T row R`), or None. Non-fn types give None."""
    if not is_fn_type(t):
        return None
    return _row_split(t)[4]


def strip_row(t):
    """Fn type without its row (identity for non-fn types)."""
    if not is_fn_type(t):
        return t
    return _row_split(t)[0]


def row_accepts(value_t, expected_t):
    """Row subtyping: value row must fit the expected row.

    Needs: value kinds subset of expected kinds (a plain
    expected type allows none). Fails/capabilities: an
    expected type with no such clause is TOP (anything
    fits); otherwise the value's set must be declared and
    a subset (an undeclared/TOP value fits only TOP).
    Row variables: an expected `row R` binds to any value
    row (concrete or another variable); a value `row R`
    is abstract -- it fits only an expected row that
    covers every instantiation (needs all four kinds,
    capabilities/fails TOP), never a narrower concrete
    row, so an abstract callback cannot be laundered
    into a pure parameter.
    """
    if fn_row_var(expected_t):
        return True
    if fn_row_var(value_t):
        e_needs, e_fails = fn_row(expected_t)
        return (set(SERVICE_KINDS) <= set(e_needs)
                and fn_cap_row(expected_t) is None
                and e_fails is None)
    v_needs, v_fails = fn_row(value_t)
    e_needs, e_fails = fn_row(expected_t)
    if not set(v_needs) <= set(e_needs):
        return False
    e_caps = fn_cap_row(expected_t)
    if e_caps is not None:
        v_caps = fn_cap_row(value_t)
        if v_caps is None or "*" in v_caps:
            return False
        if not set(v_caps) <= set(e_caps):
            return False
    if e_fails is None:
        return True
    if v_fails is None or "*" in v_fails:
        return False
    return set(v_fails) <= set(e_fails)


def join_fn_type(a, b):
    """Least fn type both a and b fit, or None.

    Same base signature (row stripped); needs union,
    capabilities/fails union when both sides declare
    the row, else the plain spelling (TOP: no clause).
    Array-literal element unification uses this so a
    mixed literal `[bare_fn, pure_fn]` -- top row and
    empty row -- has the plain element type both fit,
    instead of rejecting on element order."""
    if not (is_fn_type(a) and is_fn_type(b)):
        return None
    if strip_row(a) != strip_row(b):
        return None
    if fn_row_var(a) or fn_row_var(b):
        # Abstract row joined with anything: only the
        # plain TOP spelling covers every instantiation
        # (needs all-kinds cannot be spelled in a
        # container element type, so plain is the join;
        # storing an abstract callback is rejected by
        # the needs escape check before this matters).
        return strip_row(a)
    a_needs, a_fails = fn_row(a)
    b_needs, b_fails = fn_row(b)
    needs = [k for k in SERVICE_KINDS
             if k in a_needs or k in b_needs]
    a_caps, b_caps = fn_cap_row(a), fn_cap_row(b)
    if a_caps is None or b_caps is None \
            or "*" in a_caps or "*" in b_caps:
        caps = None
    else:
        caps = [k for k in CAPABILITY_KINDS
                if k in a_caps or k in b_caps]
    if a_fails is None or b_fails is None \
            or "*" in a_fails or "*" in b_fails:
        fails = None
    else:
        fails = list(a_fails) + [v for v in b_fails
                                 if v not in a_fails]
    return strip_row(a) + row_suffix(needs, fails, caps)


def _split_top_level_commas(s):
    """Split s on top-level commas, tracking (), [], <> depth.

    The fn-type arrow `->` is a single token: its `>` must not
    count as an angle-bracket close, or a fn type with a comma
    after its arrow mis-splits.
    """
    out = []
    depth_p = depth_a = depth_b = 0
    cur = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "-" and i + 1 < len(s) and s[i + 1] == ">":
            cur.append("->")
            i += 2
            continue
        if ch == "(":
            depth_p += 1
        elif ch == ")":
            depth_p -= 1
        elif ch == "<":
            depth_a += 1
        elif ch == ">":
            depth_a -= 1
        elif ch == "[":
            depth_b += 1
        elif ch == "]":
            depth_b -= 1
        if ch == "," and depth_p == 0 and depth_a == 0 and depth_b == 0:
            out.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
        i += 1
    out.append("".join(cur).strip())
    return [o for o in out if o]


def _fn_parts_raw(t):
    """Split a fn-type string into (params, ret), or None.

    params is a list of type strings, ret a type string. Returns
    None when t is not a fn type or is malformed (unbalanced
    parens, missing '->'). Never raises: callers treat None as
    \"not a fn type\".
    """
    if not is_fn_type(t):
        return None
    # Find the closing paren of the parameter list, depth-aware.
    depth = 0
    close = -1
    for i, ch in enumerate(t):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                close = i
                break
    if close < 0:
        return None
    inner = t[len(FN_PREFIX):close]
    rest = t[close + 1:].strip()
    if not rest.startswith("->"):
        return None
    ret = rest[2:].strip()
    if not ret:
        return None
    params = _split_top_level_commas(inner) if inner.strip() else []
    return params, ret


def fn_parts(t):
    """(params, ret) of a fn type, row stripped, or None."""
    if not is_fn_type(t):
        return None
    return _fn_parts_raw(strip_row(t))


def fn_mangle(t):
    """C identifier fragment for a fn type.

    fn(int, str) -> bool  ->  ForgeFn_int_str_bool
    fn() -> bool          ->  ForgeFn_void_bool  (empty params = void)
    fn(int) -> void       ->  ForgeFn_int_void
    Nested fn types recurse: fn(fn(int) -> int) -> int becomes
    ForgeFn_ForgeFn_int_int_int. Array fragments use mangle_type
    ([int] -> Array_int); struct names pass through.
    """
    parts = fn_parts(t)
    if parts is None:
        raise ValueError(f"not a fn type: {t!r}")
    params, ret = parts
    from .generics import mangle_type
    frags = [mangle_type(p) if p != "void" else "void" for p in params]
    if not frags:
        frags = ["void"]
    return "ForgeFn_" + "_".join(frags + [mangle_type(ret)])


def fn_c_name(t):
    """Typedef name for a fn type (alias for fn_mangle)."""
    return fn_mangle(t)


def fn_closure_name(t):
    """C struct name for a closure value of fn type t.

    fn(int) -> int  ->  ForgeClosure_int_int. The closure struct
    holds the trampoline pointer plus the env pointer (Top-500
    #101); fn_c_name keeps naming the trampoline typedef.
    """
    return "ForgeClosure_" + fn_mangle(t)[len("ForgeFn_"):]


def fn_env_name(n):
    """Env struct name for lambda id n."""
    return f"ForgeEnv_{n}"


def fn_lambda_name(n):
    """Trampoline function name for lambda id n."""
    return f"__forge_lambda_{n}"


def fn_wrap_name(fn_name):
    """Wrapper function name adapting a plain function to the
    trampoline signature (env first)."""
    return f"__forge_wrap_{fn_name}"


def fn_env_free_name(n):
    """Env-free function name for lambda id n."""
    return f"__forge_env_free_{n}"


def fn_depth(t):
    """Nesting depth of fn types inside t (for typedef order)."""
    return t.count("fn(") if isinstance(t, str) else 0


def extract_fn_types(t, out):
    """Add every fn type occurring in type string t to set out.

    Recurses into fn params/ret, array elements, tuple elements,
    and generic arguments, so nested fn types get their own
    typedefs too.
    """
    if not isinstance(t, str) or "fn(" not in t:
        return
    if is_fn_type(t):
        # Row erased at runtime: one typedef per base type.
        out.add(strip_row(t))
        params, ret = fn_parts(t)
        for p in params:
            extract_fn_types(p, out)
        extract_fn_types(ret, out)
        return
    if t.startswith("[") and t.endswith("]"):
        extract_fn_types(t[1:-1], out)
        return
    if t.startswith("(") and t.endswith(")"):
        from .tuples import is_tuple_type, tuple_elems
        if is_tuple_type(t):
            for e in tuple_elems(t):
                extract_fn_types(e, out)
        return
    from .generics import parse_generic
    g = parse_generic(t)
    if g is not None:
        for a in g[1]:
            extract_fn_types(a, out)


def find_lambdas(program):
    """Every Lambda node in the program, in deterministic visit
    order (Top-500 #101).

    Functions in program.funcs order (including checker-appended
    generic instantiations), statements in order, expressions in
    source order — a generic walk over the dataclass fields, so
    the order is the field order of each node (Let visits its
    expr, If visits cond/then/els, BinOp visits left/right, and
    so on). Each lambda's id is its index in this list; the ids
    appear in emitted C (ForgeEnv_N, __forge_lambda_N), so the
    hosted mirror implements the same order and the parity gate
    verifies they agree.
    """
    from . import ast_nodes as A
    found = []

    def walk(node):
        if isinstance(node, A.Lambda):
            found.append(node)
        if isinstance(node, (list, tuple)):
            for x in node:
                walk(x)
            return
        if isinstance(node, dict):
            for v in node.values():
                walk(v)
            return
        if hasattr(node, "__dict__"):
            for v in vars(node).values():
                walk(v)

    for fn in getattr(program, "funcs", []) or []:
        if getattr(fn, "type_params", None):
            # Generic template: its lambdas are unchecked (no
            # captures stamped, types mention type params) and
            # templates are never codegen'd — the concrete
            # instantiations appended by the checker carry the
            # checked copies. Skipping them keeps ids over
            # codegen'd lambdas only (Top-500 #101).
            continue
        if getattr(fn, "body", None) is not None:
            walk(fn.body)
    return found


def find_fn_types(program, extra_types=None):
    """Every fn type used in a program, inner typedefs first.

    Walks the type positions only: function signatures, struct
    fields, enum payloads, and inside bodies the let annotations
    and cast targets. extra_types (the infer pass's per-node types)
    covers fn types that only ever flow through inference — a
    `let f = add_one;` with no annotation and no fn-typed
    parameter still needs its typedef. Returns a list sorted by
    (nesting depth, name) so an inner fn typedef is always emitted
    before an outer one that references it. Mirrors find_unions.
    """
    from . import ast_nodes as A
    found = set()

    def add(t):
        extract_fn_types(t, found)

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
            for attr in ("expr", "cond"):
                e = getattr(s, attr, None)
                if e is not None:
                    walk_expr(e)

    def walk_expr(e):
        if e is None:
            return
        if isinstance(e, A.Lambda):
            # A lambda's fn type needs its typedef even when it
            # only ever flows through inference (Top-500 #101).
            add(getattr(e, "fn_type", None))
            if getattr(e, "body", None) is not None:
                walk_block(e.body)
            return
        for attr in ("args", "elems"):
            for child in getattr(e, attr, []) or []:
                walk_expr(child)
        for attr in ("expr", "callee", "base", "left", "right", "index", "start", "end"):
            walk_expr(getattr(e, attr, None))
        if isinstance(e, A.Cast):
            add(getattr(e, "target", None))

    for fn in getattr(program, "funcs", []) or []:
        if getattr(fn, "type_params", None):
            # Generic template: its fn types mention type params
            # (fn(T) -> T) and have no C typedef. The check epilogue
            # appends every concrete instantiation to program.funcs,
            # and those are the ones codegen emits.
            continue
        for _n, pt in fn.params:
            add(pt)
        add(fn.ret)
        if getattr(fn, "body", None) is not None:
            walk_block(fn.body)
    for sd in getattr(program, "structs", None) or []:
        if getattr(sd, "type_params", None):
            continue
        fields = sd.fields
        pairs = fields.items() if isinstance(fields, dict) else fields
        for _fname, ft in pairs:
            add(ft)
    for ed in getattr(program, "enums", None) or []:
        if getattr(ed, "type_params", None):
            continue
        for pt in (getattr(ed, "variant_payloads", None) or {}).values():
            add(pt)
    for t in extra_types or []:
        add(t)
    return sorted(found, key=lambda t: (fn_depth(t), t))


def row_carrier_args(params, row_var, args):
    """Callback argument expressions binding `row_var`.

    params is the callee's [(name, type)] list; a carrier
    is a parameter whose fn type carries `row <row_var>`.
    args are the call-site argument nodes as written
    (positional fill from the left, NamedArg nodes --
    duck-typed by .name/.expr -- fill by name; defaults
    never bind a carrier, the checker rejects a defaulted
    carrier). Returns the unwrapped carrier argument
    expressions in parameter order (possibly empty for a
    malformed call the checker will reject)."""
    if not row_var:
        return []
    supplied = {}
    pos = 0
    for a in args:
        name = getattr(a, "name", None)
        inner = getattr(a, "expr", None)
        if name is not None and inner is not None \
                and type(a).__name__ == "NamedArg":
            supplied[name] = inner
        else:
            if pos < len(params):
                supplied[params[pos][0]] = a
            pos += 1
    out = []
    for pname, ptype in params:
        if fn_row_var(ptype) == row_var \
                and pname in supplied:
            out.append(supplied[pname])
    return out
