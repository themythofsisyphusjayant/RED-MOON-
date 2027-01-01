"""Static checker for Qasida.

Types: int, float, bool, str, void, and [T] dynamic arrays.
Builtins:
  statement-only: print, println, push, fail, fail_compile, eprintln
  expression: len, range, clock_micros, sqrt, exp, log, pow, abs, run_command
Rules: no null, no implicit conversion (except int->float via `as`),
immutable by default, bool conditions only, checked calls, and a
non-void function must end with a return.
"""

import copy
from dataclasses import dataclass

from . import ast_nodes as A
from .checker_call import CheckerCallMixin
from .checker_common import (
    BUILTINS,
    C_KEYWORDS,
    EXT_PREFIX,
    OPERATOR_ARITY,
    OPERATOR_METHODS,
    OVL_PREFIX,
    SCALARS,
    _ext_identity,
    _ext_mangle,
    _ext_sig,
    _ovl_candidates,
    _ovl_identity,
    _ovl_mangle,
    _ovl_sig,
    cast_hint,
    elem_type,
    suggest,
)
from .checker_stmt import CheckerStmtMixin
from .embedding import embedding_cycle, promoted_paths
from .errors import ForgeError
from .fixedints import fixed_range, is_fixed_int, is_int_type, literal_value
from .fntypes import (
    CAPABILITY_KINDS,
    SERVICE_KINDS,
    declared_cap_row,
    fn_cap_row,
    fn_parts,
    fn_row,
    fn_row_var,
    fn_type_string,
    is_fn_type,
    join_fn_type,
    lambda_cap_row,
    row_accepts,
    row_carrier_args,
    strip_row,
)
from .generics import (
    contains_type_param,
    mangle_type,
    parse_generic,
    substitute_type,
    unify,
)
from .opaques import is_opaque_type, opaque_trait
from .readonly import (
    deep_readonly,
    is_mut_param,
    is_readonly,
    mut_inner,
    param_binding_type,
    readonly_inner,
)
from .sizedarrays import is_sized_array, sized_len
from .tuples import is_tuple_type, tuple_elems
from .unions import UNION_MEMBERS_V1, is_union_type, union_members


def type_matches(value, expected):
    """Value type accepted where an expected type is declared.

    Exact equality, plus a member value where a union is expected:
    an int is a valid `int | str`. A union value is never accepted
    for a single member (it might hold the other member), and a
    union is never accepted for a different union (subset
    conversions are a later slice).
    """
    if value == expected:
        return True
    return is_union_type(expected) and value in union_members(expected)


def matches_up_to_unknown(value, expected):
    """Value type matches expected where empty literals leave holes.

    An empty array literal has no element type of its own, so
    checking it yields `[?]`; nested, that becomes `[[?]]` and so
    on. A hole matches any expected type in the same position,
    except a sized array (an empty literal has 0 elements, never
    the sized length) — so `[[?]]` is a valid `[[int]]` but not a
    valid `[[int; 2]]`. Holes only count inside array/tuple
    positions: a bare `?` never matches, so generic `?`
    placeholders are untouched.
    """
    if value == expected:
        return True
    if (value.startswith("[") and value.endswith("]")
            and expected.startswith("[") and expected.endswith("]")):
        if is_sized_array(value) or is_sized_array(expected):
            return False
        return matches_up_to_unknown(value[1:-1], expected[1:-1])
    if is_tuple_type(value) and is_tuple_type(expected):
        ve, ee = tuple_elems(value), tuple_elems(expected)
        return (len(ve) == len(ee)
                and all(matches_up_to_unknown(v, e)
                        for v, e in zip(ve, ee, strict=True)))
    return value == "?"

# C keywords that are not Qasida keywords: user names colliding
# with these compile to invalid C on the native backend (e.g. a
# function named `double` becomes `long long double(...)`), so
# the checker rejects them with a clear message instead of
# letting the C compiler fail cryptically.
def _type_tokens(t):
    """Identifier tokens of a type spelling (invariants v1
    backend reference scan): "Result<Account, str>" ->
    {"Result", "Account", "str"}."""
    out = set()
    cur = ""
    for ch in t or "":
        if ch.isalnum() or ch == "_":
            cur += ch
        elif cur:
            out.add(cur)
            cur = ""
    if cur:
        out.add(cur)
    return out


def _type_tokens_ordered(t):
    """Identifier tokens of a type spelling, in order
    (Top-500 #108 receiver-pattern type parameters)."""
    out = []
    cur = ""
    for ch in t or "":
        if ch.isalnum() or ch == "_":
            cur += ch
        elif cur:
            out.append(cur)
            cur = ""
    if cur:
        out.append(cur)
    return out


class _ExtPseudoCall:
    """Call-shaped view (receiver + args) so extension
    candidates reuse the #107 exact-match machinery."""

    def __init__(self, args):
        self.args = args


# ------------------------------------------------------------------
# Top-500 #70 (comptime if): the build target record — the one place
# that knows what the program is being compiled for. arch/os derive
# 1:1 from target; mode/debug/freestanding come from the CLI flags.
# The checker resolves `comptime if` against this record and splices
# the taken branch in place, so infer and all three codegens see
# resolved code and need no change.
# ------------------------------------------------------------------

@dataclass
class Target:
    target: str  # "native" | "big32" | "wasm" | "cuda"
    arch: str  # "x86_64" | "riscv32" | "wasm32" | "sm_75"
    os: str  # "linux" | "none" | "wasm"
    mode: str  # "safe" | "fast"
    debug: bool
    freestanding: bool


_TARGET_DERIVED = {
    "native": ("x86_64", "linux"),
    "big32": ("riscv32", "none"),
    "wasm": ("wasm32", "wasm"),
    # GPU backend (Phase 1): the Kaggle T4 is sm_75, Linux image.
    "cuda": ("sm_75", "linux"),
}


def make_target(target, mode="safe", debug=False, freestanding=False):
    if target not in _TARGET_DERIVED:
        raise ForgeError(
            f"unknown target '{target}'; allowed: native, big32, wasm, cuda")
    arch, os_name = _TARGET_DERIVED[target]
    return Target(target, arch, os_name, mode, debug, freestanding)


class Checker(CheckerStmtMixin, CheckerCallMixin):
    def __init__(self, program, freestanding=False, dump_error_sets=False,
                 target=None, dump_tail_calls=False, dump_contracts=False,
                 dump_effects=False, dump_assurance=False,
                 dump_capabilities=False):
        self.program = program
        self.freestanding = freestanding
        self.dump_error_sets = dump_error_sets  # Top-500 #50: print
        self.dump_tail_calls = dump_tail_calls  # Top-500 #78: print
        self.dump_contracts = dump_contracts  # Contracts v1: print
        self.dump_effects = dump_effects  # Effect levels: print
        # inferred effect levels to stderr after checking
        # (qasida check --dump-effects).
        self.dump_assurance = dump_assurance  # Assurance
        # levels: print declared levels + evidence counts to
        # stderr after checking (--dump-assurance).
        self.dump_capabilities = dump_capabilities
        # Capability effects: print inferred capability
        # sets + governing ceilings to stderr after checking
        # (--dump-capabilities).
        # proved/runtime contract sites to stderr after checking
        # (qasida check --dump-contracts).
        # tail calls in tail position to stderr after checking
        # (qasida check --dump-tail-calls).
        self.tail_calls = []  # Top-500 #78: (fn name, line, col, callee)
        # Top-500 #70: the build target this check resolves
        # `comptime if` against (default: native, from the flags).
        self.target = (target if target is not None
                       else make_target("native", freestanding=freestanding))
        # inferred error sets to stderr after checking (qasida check
        # --dump-error-sets).
        # Top-500 #50 (inferred error sets, ES-C1–ES-C9): per-function
        # summaries, name -> (enum, members) where members is a
        # frozenset of variant names, or None for TOP. The empty set
        # is real (ES-C7) and distinct from TOP.
        self.error_sets = {}
        self.value_sets = {}
        self.effect_levels = {}
        self.capability_sets = {}
        # Deferred match verdicts (ES-C5): id(stmt) -> (fn name, base
        # enum, seen arm patterns, has_wildcard). Recorded in phase 1;
        # the verdict is issued by the post-fixpoint walk.
        self._pending_matches = {}
        self._es_fn_table = {}  # name -> FuncDef (built in the 2nd pass)
        self._es_bound_hit = False  # worklist bound hit: summaries widened
        self.funcs = {}
        self.overload_groups = {}
        self.structs = {}  # name -> {field: type}
        self.struct_params = {}  # name -> [type params]
        self.struct_embeds = {}  # name -> [embedded type] (#111)
        self.enums = {}  # name -> [variants]
        self.enum_variants = {}  # variant -> enum name
        self.enum_params = {}  # enum name -> [type params]
        self.enum_payloads = {}  # enum name -> {variant: payload type or None}
        self.enum_instantiations = {}  # concrete type -> {variant: (tag, payload type)}
        self.scopes = []
        self.current_ret = "void"
        self.current_fn = None
        self.current_file = ""  # file the function being checked lives in (Top-500 #48)
        self.current_type_params = []
        self.current_row_params = []
        self.loop_depth = 0
        self.branch_depth = 0
        # Top-500 #62: labels of the enclosing labeled loops,
        # innermost last — a separate namespace from variables, so
        # a label may share a name with one. Reset on fn entry
        # (like loop_depth): a labeled break/continue inside a
        # nested function must not see the outer fn's labels.
        self.label_stack = []
        # Top-500 #72: (label, has_walrus) for every enclosing
        # loop, innermost last — parallel to the loop nesting
        # (while AND for), so a `continue` can tell whether its
        # target loop is a walrus-while (a `continue` there
        # would skip the body-end re-read). Reset on fn/lambda
        # entry, like label_stack.
        self._loop_info = []
        self.moved = set()
        self.moved_fields = set()
        self.pinned = set()
        self._in_field_base = 0
        self._in_pinned_base = 0
        self._pinned_write_root = None
        self._pinned_observe = 0
        self._moved_field_target = None
        self.loop_vars = []
        # Top-500 #494: (scope-dict id, name) of loop-variable
        # scope entries, so a `let` with a loop var's name keeps
        # the duplicate error instead of becoming a rebind.
        self._loop_var_entries = set()
        # For-iterable stack (Top-500 #40): (root name, field path or
        # None) for each enclosing for loop's iterable, so a move of
        # the iterable inside the body is rejected — the loop reads
        # the buffer again on the next iteration, after the moved-to
        # binding's scope-end free.
        self._for_iterables = []
        self.func_instantiations = {}  # (name, bindings tuple) -> FuncDef
        self.struct_instantiations = {}  # concrete type -> {field: type}
        self._instantiating = set()
        # Lambda frames (Top-500 #101, CL-C1/CL-C2): a stack of
        # {"boundary": scope depth at lambda entry, "captures":
        # {name: type}} — one frame per lambda being checked.
        # The boundary is len(self.scopes) BEFORE the lambda's
        # param scope is pushed, so a name resolving to a scope
        # at index < boundary is a capture of that lambda.
        self._lambda_frames = []
        # Syntax-sugar batch: return-type inference frames
        # for lambdas with an omitted `-> R` (the #482/#483/
        # #485/#488 desugar target). Each frame collects
        # (type, expr) per return statement; current_ret is
        # the sentinel below while such a lambda is checked.
        self._ret_infer_stack = []
        self.unresolved = {}  # (scope id, name) -> Let node, for empty
        # array literals whose element type no later use has fixed yet.

    def _is_concrete_array(self, t):
        """A usable inference constraint: an array type with no
        unknown element (no '?' anywhere in it)."""
        return (isinstance(t, str) and t.startswith("[")
                and t.endswith("]") and "?" not in t)

    def _resolve_empty(self, name, concrete):
        """Resolve an unresolved empty-array let to a concrete
        array type: rewrite its scope entry and its AST annotation
        (so later checks, and the infer pass that runs after this
        one, see an ordinary annotated let). Returns True when
        a resolution happened."""
        if not self._is_concrete_array(concrete):
            return False
        scope = None
        for sc in reversed(self.scopes):
            if name in sc:
                scope = sc
                break
        if scope is None:
            return False
        t, mutable = scope[name]
        if t != "[?]":
            return False
        key = (id(scope), name)
        let = self.unresolved.get(key)
        if let is None:
            return False
        scope[name] = (concrete, mutable)
        let.ann = concrete
        del self.unresolved[key]
        return True

    def _is_struct_type(self, t):
        return self.struct_fields_for(t) is not None

    def _has_heap_interior(self, t, _seen=None):
        """True when a value of type t transitively contains
        an array: the only interior a callee could write
        through a shared handle. A heap-free struct (scalars,
        strings, heap-free structs/enums/tuples) is a plain
        value copy -- field writes on the copy are never
        caller-visible -- so plain parameters of heap-free
        struct type bind plain, not readonly. This exemption
        is what keeps the copy-to-let-mut idiom working for
        the large class of scalar state structs."""
        if not isinstance(t, str):
            return False
        if is_readonly(t):
            t = readonly_inner(t)
        if is_mut_param(t):
            t = mut_inner(t)
        if t.startswith("[") and t.endswith("]"):
            return True
        if is_tuple_type(t):
            return any(self._has_heap_interior(e, _seen)
                       for e in tuple_elems(t))
        if t in getattr(self, "newtype_targets", {}):
            return self._has_heap_interior(
                self.newtype_targets[t], _seen)
        _seen = _seen or set()
        if t in _seen:
            return False
        fields = self.struct_fields_for(t)
        if fields is not None:
            _seen.add(t)
            return any(self._has_heap_interior(ft, _seen)
                       for ft in fields.values())
        info = self.enum_info_for(t)
        if info is not None:
            _seen.add(t)
            return any(pt is not None
                       and self._has_heap_interior(pt, _seen)
                       for _tag, pt in info[1].values())
        return False

    def _deepenable_struct(self, t):
        """Struct type whose plain parameter binds readonly:
        a struct with a heap interior (see above)."""
        return (self._is_struct_type(t)
                and self._has_heap_interior(t))

    def _is_enum_type(self, t):
        if not isinstance(t, str):
            return False
        if is_readonly(t):
            t = readonly_inner(t)
        if t in self.enums:
            return True
        g = parse_generic(t)
        return g is not None and g[0] in self.enums

    def _deepen_type(self, t):
        """Readonly view of any heap-carrying type: arrays and
        heap structs/enums take the readonly prefix, tuples
        deepen element-wise ((int, [int]) binds as (int,
        readonly [int]), so extraction cannot write through
        a plain parameter). Heap-free types bind plain: their
        copies are never caller-visible. A written readonly
        tuple normalises to the element-wise form; other
        readonly/mut spellings pass through."""
        if not isinstance(t, str) or is_mut_param(t):
            return t
        if is_readonly(t):
            inner = readonly_inner(t)
            if is_tuple_type(inner):
                return self._deepen_type(inner)
            return t
        if t.startswith("[") and t.endswith("]"):
            return "readonly " + t
        if is_tuple_type(t):
            return "(" + ", ".join(
                self._deepen_type(e) for e in tuple_elems(t)) + ")"
        if (self._deepenable_struct(t)
                or (self._is_enum_type(t)
                    and self._has_heap_interior(t))):
            return "readonly " + t
        return t

    def _valid_prefixed_type(self, t):
        # mut [T] / readonly [T] / mut Box / readonly Box: a
        # plain, valid array or struct inside.
        inner = mut_inner(t) if is_mut_param(t) else readonly_inner(t)
        if is_readonly(inner) or is_mut_param(inner):
            return False
        if ((inner.startswith("[") and inner.endswith("]")
                and self.valid_type(inner))
                or self._is_struct_type(inner)):
            return True
        # Written readonly tuple/enum views; mut stays
        # array/struct only (no mut tuple/enum parameter).
        return (is_readonly(t)
                and ((is_tuple_type(inner) and self.valid_type(inner))
                     or (self._is_enum_type(inner)
                         and self.valid_type(inner))))

    def _valid_fn_type(self, t, allow_row, allow_row_var=False):
        # Fn type (Top-500 #103): every param a valid value type
        # (not void, no union anywhere inside — a union nested in
        # a fn type would never get its C typedef emitted), the
        # ret void or a valid value type (same union rule).
        # Type params inside a fn type are valid when in scope
        # (generic map needs fn(T) -> T); they pass through the
        # recursive valid_type calls below.
        parts = fn_parts(t)
        if parts is None:
            return False
        row_var = fn_row_var(t)
        if row_var is not None and not (
                allow_row_var and row_var in getattr(
                    self, "current_row_params", [])):
            # A row variable is only a value type as the
            # direct callback parameter type of its binder
            # (row polymorphism v1): not in containers,
            # return types, let annotations, lambda
            # signatures, or another function's parameters.
            return False
        params, ret = parts
        needs, fails = fn_row(t)
        caps = fn_cap_row(t)
        if caps is not None and caps != ["*"] and any(
                k not in CAPABILITY_KINDS for k in caps):
            return False
        if needs and not allow_row:
            # A row-carrying callback may not be stored
            # in a container type (array/tuple/generic/
            # struct field/enum payload): the container
            # would outlive the provide scope.
            return False
        if any(k not in SERVICE_KINDS for k in needs):
            return False
        if fails and fails != ["*"]:
            # A non-empty fails row needs a Result<T, E>
            # return with E an enum and every variant
            # real. An explicit `fails {}` is the empty
            # set: it fits any return type (a pure
            # `fn() -> int capabilities none fails {}`
            # value carries exactly that row), so the
            # row-spelled type must be a value type too,
            # in a container as well as directly.
            rp = self._es_result_parts(ret)
            if rp is None:
                return False
            base = self._es_enum_base(rp[1])
            if base is None:
                return False
            variants = self.enums.get(base, [])
            if any(v not in variants for v in fails):
                return False
        if any(" | " in p for p in params) or " | " in ret:
            return False
        if not all(self.valid_type(p) for p in params):
            return False
        return ret == "void" or self.valid_type(ret)

    def valid_type(self, t, allow_row=True, allow_row_var=False):
        if t in SCALARS:
            return True
        if t in self.current_type_params:
            return True
        if t in self.structs or t in self.enums:
            return True
        if t in getattr(self, "newtypes", set()):
            return True
        if is_fn_type(t):
            return self._valid_fn_type(t, allow_row, allow_row_var)
        if is_union_type(t):
            # v1 unions: at least two distinct scalar members.
            members = union_members(t)
            return (len(members) >= 2 and len(set(members)) == len(members)
                    and all(m in UNION_MEMBERS_V1 for m in members))
        if is_opaque_type(t):
            # An opaque type needs a real trait with at least one
            # implementation: otherwise no value of it can exist.
            trait = opaque_trait(t)
            return (trait in getattr(self, "trait_names", set())
                    and len(getattr(self, "trait_impls", {}).get(trait, [])) >= 1)
        if is_mut_param(t) or is_readonly(t):
            return self._valid_prefixed_type(t)
        if is_tuple_type(t):
            # Every element type must itself be valid (recurses
            # into nested tuples, arrays, unions, and generics).
            return all(self.valid_type(e, allow_row=False)
                       for e in tuple_elems(t))
        g = parse_generic(t)
        if g is not None:
            base, args = g
            if base in self.structs:
                if len(args) != len(self.struct_params.get(base, [])):
                    return False
                return all(self.valid_type(a, allow_row=False)
                           for a in args)
            if base in self.enums:
                if len(args) != len(self.enum_params.get(base, [])):
                    return False
                return all(self.valid_type(a, allow_row=False)
                           for a in args)
            return False
        if t.startswith("[") and t.endswith("]"):
            # Sized arrays: the element type recurses, and the
            # size must be a non-negative integer literal.
            from .sizedarrays import is_sized_array, sized_elem, sized_len
            if is_sized_array(t):
                try:
                    n = sized_len(t)
                except ValueError:
                    return False
                return n >= 0 and self.valid_type(
                    sized_elem(t), allow_row=False)
            # Element types recurse: structs, generics, and nested
            # arrays are all valid element types.
            return self.valid_type(t[1:-1], allow_row=False)
        return False

    def enum_info_for(self, t):
        """Return (base, {variant: (tag, concrete payload type)}) for an enum type.
        A readonly enum view has the same variants; match
        bindings deepen the payload (see _check_match_enum)."""
        if is_readonly(t):
            t = readonly_inner(t)
        if t in self.enums and not self.enum_params.get(t):
            return t, {v: (i, self.enum_payloads[t][v])
                       for i, v in enumerate(self.enums[t])}
        g = parse_generic(t)
        if g is not None and g[0] in self.enums:
            base, args = g
            params = self.enum_params.get(base, [])
            if len(args) != len(params):
                return None
            if "?" in args:
                return None
            bindings = dict(zip(params, args, strict=True))
            info = {}
            for i, v in enumerate(self.enums[base]):
                pt = self.enum_payloads[base][v]
                info[v] = (i, substitute_type(pt, bindings) if pt is not None else None)
            self.enum_instantiations[t] = info
            return base, info
        return None

    def fill_placeholder(self, provided, expected):
        """If provided is a generic type with '?' params and expected is
        the same base with concrete params, return expected; else provided."""
        gp = parse_generic(provided)
        ge = parse_generic(expected)
        if gp is not None and ge is not None and gp[0] == ge[0] and len(gp[1]) == len(ge[1]):
            if "?" in gp[1]:
                return expected
        return provided

    def struct_fields_for(self, t):
        """Concrete field dict for a struct type string, or None.
        A readonly struct view has the same fields; callers
        that hand field types out deepen them (field access,
        match bindings)."""
        if is_readonly(t):
            t = readonly_inner(t)
        if t in self.structs and not self.struct_params.get(t):
            return self.structs[t]
        g = parse_generic(t)
        if g is not None:
            base, args = g
            if base not in self.structs:
                return None
            params = self.struct_params.get(base, [])
            if len(args) != len(params):
                return None
            bindings = dict(zip(params, args, strict=True))
            return {f: substitute_type(ft, bindings)
                    for f, ft in self.structs[base].items()}
        return None

    def _value_pattern_key(self, pat, et, fields):
        """Validate one value pattern (Top-500 #69, VP-C1..C6) and
        return its duplicate-detection key. `et` is the scrutinee
        type; `fields` is the scrutinee struct's concrete field
        dict ({} for non-structs). Raises ForgeError on any rule
        violation. Binding/wildcard field patterns contribute the
        same key component ("any") — two struct patterns that
        differ only in binding names match the same values and
        are duplicates."""
        if pat.kind == "lit_int":
            if et != "int":
                raise ForgeError(f"int pattern '{pat.value}' does not match "
                                 f"scrutinee of type {et}", pat.line, pat.col)
            if pat.value < -(2 ** 63) or pat.value > 2 ** 63 - 1:
                raise ForgeError(f"int pattern {pat.value} does not fit in i64",
                                 pat.line, pat.col)
            return ("lit_int", pat.value)
        if pat.kind == "lit_bool":
            if et != "bool":
                raise ForgeError(f"bool pattern '{pat.value}' does not match "
                                 f"scrutinee of type {et}", pat.line, pat.col)
            return ("lit_bool", pat.value)
        if pat.kind == "lit_str":
            if et != "str":
                raise ForgeError(f"string pattern does not match "
                                 f"scrutinee of type {et}", pat.line, pat.col)
            return ("lit_str", pat.value)
        if pat.kind == "struct":
            bare = readonly_inner(et) if is_readonly(et) else et
            base = parse_generic(bare)[0] if parse_generic(bare) else bare
            if pat.value != base:
                raise ForgeError(f"struct pattern '{pat.value}' does not match "
                                 f"scrutinee of type {et}", pat.line, pat.col)
            have = {fn for fn, _fp in (pat.fields or [])}
            missing = [fn for fn in fields if fn not in have]
            if missing:
                raise ForgeError(f"struct pattern '{pat.value}' is missing "
                                 f"fields: {', '.join(missing)}", pat.line, pat.col)
            parts = []
            for fname, fp in (pat.fields or []):
                if fname not in fields:
                    raise ForgeError(f"struct '{pat.value}' has no field '{fname}'",
                                     pat.line, pat.col)
                if fp.kind in ("binding", "wildcard"):
                    parts.append((fname, "any"))
                else:
                    parts.append((fname, self._value_pattern_key(fp, fields[fname], {})))
            return ("struct", tuple(parts))
        raise ForgeError("unsupported pattern in a value match", pat.line, pat.col)

    def _validate_embeds(self, structs):
        """Top-500 #111: validate `embed T;` declarations.

        Only named non-generic structs may be embedded (no
        primitives, str, arrays, generic structs, enums,
        traits, newtypes or aliases); embedding cycles are a
        checker error naming the chain. The embedded value is
        an ordinary field named by its type, so a duplicate
        embed or a field of the same name is the duplicate-
        field error above / the duplicate-embed error here.
        """
        self.struct_embeds = {
            sd.name: list(getattr(sd, "embeds", None) or [])
            for sd in structs}
        struct_names = {sd.name for sd in structs}
        generic_names = {sd.name for sd in structs
                         if getattr(sd, "type_params", None)}
        for sd in structs:
            seen = set()
            for target in self.struct_embeds[sd.name]:
                if target in seen:
                    raise ForgeError(
                        f"duplicate embed '{target}' in struct "
                        f"'{sd.name}'", sd.line, sd.col)
                seen.add(target)
                generic = parse_generic(target)
                if generic is not None or target in generic_names:
                    raise ForgeError(
                        f"generic embedded structs are not "
                        f"supported in v1 (embed '{target}' in "
                        f"struct '{sd.name}'; embed a named "
                        f"non-generic struct instead)",
                        sd.line, sd.col)
                if target not in struct_names:
                    raise ForgeError(
                        f"embed target '{target}' in struct "
                        f"'{sd.name}' is not a named struct; "
                        f"embedding supports named structs only "
                        f"in v1", sd.line, sd.col)
            cycle = embedding_cycle(self.struct_embeds, sd.name)
            if cycle is not None:
                chain = " embeds ".join(cycle)
                raise ForgeError(
                    f"embedding cycle: {chain} is not supported",
                    sd.line, sd.col)

    def _embed_ambiguity(self, struct_name, member, paths,
                         line, col, kind="member"):
        """The two-embed ambiguity error (#111 F3): naming
        both embedded types, never a silent pick; the
        explicit path still resolves it."""
        first, second = paths[0], paths[1]
        raise ForgeError(
            f"ambiguous promoted {kind} '{member}' on struct "
            f"'{struct_name}': embedded structs '{first[0]}' "
            f"and '{second[0]}' both promote '{member}' and "
            f"no outer declaration resolves it; use the "
            f"explicit path ('.{'.'.join(first)}.{member}' "
            f"or '.{'.'.join(second)}.{member}')",
            line, col)

    def check_structs(self):
        structs = getattr(self.program, "structs", None) or []
        self._validate_embeds(structs)
        for sd in structs:
            if sd.name in self.structs:
                raise ForgeError(f"duplicate struct '{sd.name}'", sd.line, sd.col)
            if sd.name in C_KEYWORDS:
                raise ForgeError(f"'{sd.name}' is a C keyword and cannot be used as a "
                                 f"name; rename it", sd.line, sd.col)
            if sd.name in SCALARS or sd.name in BUILTINS:
                raise ForgeError(f"'{sd.name}' cannot be a struct name", sd.line, sd.col)
            seen = set()
            fields = {}
            embed_names = set(getattr(sd, "embeds", None) or [])
            for fname, ftype in sd.fields:
                if fname in seen:
                    raise ForgeError(f"duplicate field '{fname}' in struct '{sd.name}'",
                                     sd.line, sd.col)
                if fname in C_KEYWORDS and fname not in embed_names:
                    raise ForgeError(f"'{fname}' is a C keyword and cannot be used as a "
                                     f"field name; rename it", sd.line, sd.col)
                seen.add(fname)
                fields[fname] = ftype
            self.structs[sd.name] = fields
            self.struct_params[sd.name] = list(getattr(sd, "type_params", None) or [])
        # Validate field types now that all struct names are known, and
        # reject recursive structs (C value fields cannot be recursive).
        for sd in structs:
            self.current_type_params = list(getattr(sd, "type_params", None) or [])
            for fname, ftype in sd.fields:
                if not self.valid_type(ftype, allow_row=False):
                    raise ForgeError(f"unknown field type '{ftype}' in struct '{sd.name}'",
                                     sd.line, sd.col)
                if is_opaque_type(ftype):
                    raise ForgeError(f"opaque struct fields are not supported in v1; "
                                     f"struct '{sd.name}' field '{fname}' cannot be "
                                     f"'{ftype}'", sd.line, sd.col)
            self.current_type_params = []
            # Invariants v1: validate the clause with the fields
            # in scope by bare name. Generic structs are a named
            # v1 rejection (the clause would need per-instantiation
            # checking like a generic contract; deferred).
            invariant = getattr(sd, "invariant", None)
            if invariant is not None:
                if getattr(sd, "type_params", None):
                    raise ForgeError(
                        f"invariants are not supported on generic "
                        f"structs in v1 (struct '{sd.name}')",
                        sd.line, sd.col)
                saved = (self.scopes, self.current_ret,
                         self.current_fn, self.current_file,
                         self.moved, self.moved_fields, self.pinned,
                         self.unresolved)
                try:
                    self.scopes = [{f: (t, False)
                                    for f, t in sd.fields}]
                    self.current_ret = "void"
                    self.current_fn = None
                    self.current_file = ""
                    self.moved = set()
                    self.moved_fields = set()
                    self.pinned = set()
                    self.unresolved = {}
                    t = self.check_expr(invariant)
                    if t != "bool":
                        raise ForgeError(
                            f"invariant clause of '{sd.name}' must "
                            f"be bool, got {t}",
                            invariant.line, invariant.col)
                finally:
                    (self.scopes, self.current_ret, self.current_fn,
                     self.current_file, self.moved,
                     self.moved_fields, self.pinned,
                     self.unresolved) = saved
            # Cycle check: follow struct-typed fields.
            stack = [sd.name]
            visited = set()
            while stack:
                cur = stack.pop()
                if cur in visited:
                    continue
                visited.add(cur)
                for ftype in self.structs.get(cur, {}).values():
                    if ftype in self.structs:
                        if ftype == sd.name:
                            raise ForgeError(f"recursive struct '{sd.name}' is not supported",
                                             sd.line, sd.col)
                        stack.append(ftype)

    def check_enums(self):
        enums = getattr(self.program, "enums", None) or []
        for ed in enums:
            if ed.name in self.enums or ed.name in self.structs or ed.name in SCALARS:
                raise ForgeError(f"duplicate type '{ed.name}'", ed.line, ed.col)
            seen = set()
            for v in ed.variants:
                if v in seen or v in self.enum_variants:
                    raise ForgeError(f"duplicate enum variant '{v}'", ed.line, ed.col)
                seen.add(v)
                self.enum_variants[v] = ed.name
            self.enums[ed.name] = list(ed.variants)
            self.enum_params[ed.name] = list(getattr(ed, "type_params", None) or [])
            payloads = getattr(ed, "variant_payloads", None) or {}
            self.enum_payloads[ed.name] = {v: payloads.get(v) for v in ed.variants}
            # Validate payload types (type params of this enum are allowed).
            self.current_type_params = list(getattr(ed, "type_params", None) or [])
            for v, pt in self.enum_payloads[ed.name].items():
                if pt is not None and not self.valid_type(
                        pt, allow_row=False):
                    raise ForgeError(f"unknown payload type '{pt}' for variant '{v}'",
                                     ed.line, ed.col)
            self.current_type_params = []

    def collect_newtypes(self):
        """Collect `newtype` declarations (v1).

        A newtype is DISTINCT from its underlying type: only the
        name is registered here (targets are validated after the
        struct/enum tables exist, like alias targets). Chains are
        allowed: newtype B = A where A is itself a newtype.
        """
        self.newtypes = set()
        self.newtype_targets = {}
        self.newtype_lines = {}
        struct_names = {sd.name for sd in
                        (getattr(self.program, "structs", None) or [])}
        enum_names = {ed.name for ed in
                      (getattr(self.program, "enums", None) or [])}
        alias_names = {ad.name for ad in
                       (getattr(self.program, "aliases", None) or [])}
        generic_names = {}
        for sd in (getattr(self.program, "structs", None) or []):
            if getattr(sd, "type_params", None):
                generic_names[sd.name] = "struct"
        for ed in (getattr(self.program, "enums", None) or []):
            if getattr(ed, "type_params", None):
                generic_names[ed.name] = "enum"
        for nd in (getattr(self.program, "newtypes", None) or []):
            if nd.name in self.newtypes:
                raise ForgeError(f"duplicate newtype '{nd.name}'",
                                 nd.line, nd.col)
            if nd.name in SCALARS:
                raise ForgeError(f"newtype '{nd.name}' collides with the "
                                 f"built-in type '{nd.name}'", nd.line, nd.col)
            if (nd.name in struct_names or nd.name in enum_names
                    or nd.name in alias_names):
                raise ForgeError(f"newtype '{nd.name}' collides with an "
                                 f"existing type of the same name",
                                 nd.line, nd.col)
            if nd.target in generic_names:
                kind = generic_names[nd.target]
                raise ForgeError(f"newtype '{nd.name}' cannot target "
                                 f"generic {kind} '{nd.target}' without "
                                 f"type arguments; write {nd.target}<...>",
                                 nd.line, nd.col)
            self.newtypes.add(nd.name)
            self.newtype_targets[nd.name] = nd.target
            self.newtype_lines[nd.name] = (nd.line, nd.col)

    def validate_newtype_targets(self):
        for name, target in self.newtype_targets.items():
            if not self.valid_type(target):
                line, col = self.newtype_lines[name]
                raise ForgeError(f"newtype '{name}' targets unknown "
                                 f"type '{target}'", line, col)

    def collect_aliases(self):
        """Collect `type` aliases and resolve their targets (v1).

        Aliases are transparent shorthands: `type UserId = int`
        means UserId IS int everywhere. Chains resolve here, once,
        so later expansion is shallow. Cycles, collisions with
        existing type names, and bare-generic targets are errors.
        """
        raw = {}
        for ad in (getattr(self.program, "aliases", None) or []):
            if ad.name in raw:
                raise ForgeError(f"duplicate type alias '{ad.name}'",
                                 ad.line, ad.col)
            raw[ad.name] = ad
        struct_names = {sd.name for sd in
                        (getattr(self.program, "structs", None) or [])}
        enum_names = {ed.name for ed in
                      (getattr(self.program, "enums", None) or [])}
        generic_names = {}
        for sd in (getattr(self.program, "structs", None) or []):
            if getattr(sd, "type_params", None):
                generic_names[sd.name] = "struct"
        for ed in (getattr(self.program, "enums", None) or []):
            if getattr(ed, "type_params", None):
                generic_names[ed.name] = "enum"
        for name, ad in raw.items():
            if name in SCALARS:
                raise ForgeError(f"type alias '{name}' collides with the "
                                 f"built-in type '{name}'", ad.line, ad.col)
            if name in struct_names or name in enum_names:
                raise ForgeError(f"type alias '{name}' collides with an "
                                 f"existing type of the same name",
                                 ad.line, ad.col)
            if ad.target in generic_names:
                kind = generic_names[ad.target]
                raise ForgeError(f"type alias '{name}' cannot target "
                                 f"generic {kind} '{ad.target}' without "
                                 f"type arguments; write {ad.target}<...>",
                                 ad.line, ad.col)
        self.aliases = {}
        self.alias_lines = {}
        for name, ad in raw.items():
            self.aliases[name] = self._resolve_alias(ad.target, raw, {name}, ad)
            self.alias_lines[name] = (ad.line, ad.col)

    def _resolve_alias(self, target, raw, seen, ad):
        if target in raw:
            if target in seen:
                raise ForgeError(f"cyclic type alias involving '{target}'",
                                 ad.line, ad.col)
            return self._resolve_alias(raw[target].target, raw,
                                       seen | {target}, ad)
        if target.startswith("[") and target.endswith("]"):
            return "[" + self._resolve_alias(target[1:-1], raw, seen, ad) + "]"
        g = parse_generic(target)
        if g is not None:
            base, args = g
            if base in raw:
                raise ForgeError(f"type alias '{base}' takes no type "
                                 f"arguments", ad.line, ad.col)
            return base + "<" + ", ".join(
                self._resolve_alias(a, raw, seen, ad) for a in args) + ">"
        return target

    def validate_alias_targets(self):
        # After struct/enum tables exist: every resolved target must
        # name a real type, even if no code ever uses the alias.
        for name, target in (getattr(self, "aliases", None) or {}).items():
            if not self.valid_type(target):
                line, col = self.alias_lines[name]
                raise ForgeError(f"type alias '{name}' targets unknown "
                                 f"type '{target}'", line, col)

    def expand_aliases(self):
        """Rewrite every type spelling in the program through aliases.

        Runs before any other checking, so every later pass sees
        only concrete types. Type spellings live in a small set of
        positions (function signatures, struct fields, enum
        payloads, trait signatures, let annotations, cast targets,
        struct literal names); everything else is reached by
        generic recursion into blocks and expressions.
        """
        aliases = getattr(self, "aliases", None) or {}
        if not aliases:
            return

        def expand(t):
            if t in aliases:
                return aliases[t]
            from .tuples import is_tuple_type, tuple_elems
            if is_tuple_type(t):
                return "(" + ", ".join(expand(e) for e in tuple_elems(t)) + ")"
            from .sizedarrays import is_sized_array, sized_elem, sized_len
            if is_sized_array(t):
                # Sized arrays need their own branch: the plain
                # "[...]" branch below would try to expand "N; 3"
                # as one name, so an alias element survived
                # unexpanded (the batch-12 gap: "[N; 3]" reached
                # struct checking as an unknown field type). The
                # length is a literal int in v1, kept as-is.
                return (f"[{expand(sized_elem(t).strip())}; "
                        f"{sized_len(t)}]")
            if t.startswith("[") and t.endswith("]"):
                return "[" + expand(t[1:-1]) + "]"
            g = parse_generic(t)
            if g is not None:
                base, args = g
                if base in aliases:
                    raise ForgeError(f"type alias '{base}' takes no type "
                                     f"arguments")
                return base + "<" + ", ".join(expand(a) for a in args) + ">"
            return t

        def walk(node):
            if node is None or isinstance(node, (str, int, float, bool)):
                return
            if isinstance(node, (list, tuple)):
                for x in node:
                    walk(x)
                return
            if isinstance(node, A.FuncDef):
                node.params = [(n, expand(t)) for n, t in node.params]
                node.ret = expand(node.ret)
            elif isinstance(node, A.StructDef):
                node.fields = [(n, expand(t)) for n, t in node.fields]
            elif isinstance(node, A.EnumDef):
                payloads = getattr(node, "variant_payloads", None) or {}
                for v, pt in list(payloads.items()):
                    if pt is not None:
                        payloads[v] = expand(pt)
            elif isinstance(node, A.TraitDef):
                node.methods = [(mn, [(pn, expand(pt)) for pn, pt in ps],
                                 expand(rt), ml, mc, bd, hs)
                                for (mn, ps, rt, ml, mc, bd, hs)
                                in node.methods]
            elif isinstance(node, A.Let):
                if node.ann is not None:
                    node.ann = expand(node.ann)
            elif isinstance(node, A.Lambda):
                # Lambda param/return types (Top-500 #101): aliases
                # inside them expand like fn-declaration types.
                node.params = [(n, expand(t)) for n, t in node.params]
                node.ret = expand(node.ret)
            elif isinstance(node, (A.Cast, A.NewtypeDef)):
                node.target = expand(node.target)
            elif isinstance(node, A.StructLit):
                target = aliases.get(node.name)
                if (target is not None and "<" not in target
                        and "[" not in target):
                    node.name = target
            if hasattr(node, "__dict__"):
                for v in vars(node).values():
                    walk(v)

        self._expand_impl_aliases(expand)
        for decls in (self.program.funcs,
                      getattr(self.program, "structs", None) or [],
                      getattr(self.program, "enums", None) or [],
                      getattr(self.program, "traits", None) or [],
                      getattr(self.program, "impls", None) or [],
                      getattr(self.program, "newtypes", None) or []):
            for d in decls:
                walk(d)
        # The walk rewrote newtype targets in place; refresh the
        # map so it never holds a pre-expansion (alias) spelling.
        if hasattr(self, "newtype_targets"):
            for nd in (getattr(self.program, "newtypes", None) or []):
                self.newtype_targets[nd.name] = nd.target


    def _expand_impl_aliases(self, expand):
        """Top-500 #108: an extension target may be an alias
        (impl MyStr { ... } where MyStr = str); expand it
        like every other type spelling. Trait impls keep
        the plain struct name."""
        for idf in (getattr(self.program, "impls", None) or []):
            if idf.trait is None:
                idf.struct = expand(idf.struct)


    def _ext_reject_named(self, idf, target, enum_names,
                          trait_names):
        """Named v1 extension-receiver limits (Top-500 #108).

        Raises for opaque/union/tuple/readonly/sized-array/
        fn/scalar/enum/newtype targets; returns True for an
        extendable primitive (str/int/float/bool)."""
        # Named v1 limits, in spelling order.
        if is_opaque_type(target) or target in trait_names:
            raise ForgeError(
                f"extension methods on opaque types are not "
                f"supported in v1 (impl {target}); an extension "
                f"cannot make a type implement a trait",
                idf.line, idf.col)
        if is_union_type(target):
            raise ForgeError(
                f"extension methods on union types are not "
                f"supported in v1 (impl {target})",
                idf.line, idf.col)
        if is_tuple_type(target):
            raise ForgeError(
                f"extension methods on tuple types are not "
                f"supported in v1 (impl {target})",
                idf.line, idf.col)
        if is_readonly(target):
            raise ForgeError(
                f"extension methods on readonly views are not "
                f"supported in v1 (impl {target}); extend the "
                f"array type itself", idf.line, idf.col)
        if is_sized_array(target):
            raise ForgeError(
                f"extension methods on sized arrays are not "
                f"supported in v1 (impl {target}); extend the "
                f"dynamic array type", idf.line, idf.col)
        if is_fn_type(target):
            raise ForgeError(
                f"extension methods on function types are not "
                f"supported in v1 (impl {target})",
                idf.line, idf.col)
        if target in ("str", "int", "float", "bool"):
            return True
        if target in SCALARS or is_fixed_int(target):
            raise ForgeError(
                f"extension methods on '{target}' are not "
                f"supported in v1 (extendable primitives are "
                f"int, float, bool and str)",
                idf.line, idf.col)
        if target in enum_names:
            raise ForgeError(
                f"extension methods on enum types are not "
                f"supported in v1 (impl {target})",
                idf.line, idf.col)
        if target in getattr(self, "newtypes", set()):
            raise ForgeError(
                f"extension methods on newtype types are not "
                f"supported in v1 (impl {target})",
                idf.line, idf.col)
        return False

    def _ext_tparams(self, target, known):
        """Implicit receiver type parameters: unknown
        identifier tokens, in order."""
        tparams = []
        for tok in _type_tokens_ordered(target):
            if tok not in known and tok not in tparams:
                tparams.append(tok)
        return tparams

    def _ext_classify(self, idf, struct_params, struct_files,
                      enum_names, trait_names):
        """Classify one impl block (Top-500 #108).

        Returns (kind, receiver, tparams): kind is "real"
        (inherent impl in the struct's own file, or any
        trait impl) or "ext" (extension impl). receiver is
        the receiver type pattern; tparams are the implicit
        type parameters of an extension receiver pattern
        (unknown identifier tokens, in order: impl [T] and
        impl Box<T>). The named v1 limits are checker
        errors here: no extending opaque/enum/union/tuple/
        newtype/sized-array/readonly/fixed-width/range/fn
        types.
        """
        target = idf.struct
        if idf.trait is not None:
            # Trait impls stay non-extension (F6): an
            # extension cannot make a type implement a
            # trait, and impl Trait for X keeps its rules.
            if target not in struct_params:
                raise ForgeError(
                    f"impl targets unknown struct '{target}'",
                    idf.line, idf.col)
            if struct_params[target]:
                raise ForgeError(
                    "generic structs cannot have impl blocks "
                    "in traits v1", idf.line, idf.col)
            return ("real", target, [])
        if self._ext_reject_named(idf, target, enum_names,
                                  trait_names):
            return ("ext", target, [])
        known = (set(SCALARS) | set(struct_params)
                 | set(enum_names)
                 | set(getattr(self, "newtypes", set()))
                 | set(trait_names))
        if target.startswith("[") and target.endswith("]"):
            if "opaque" in _type_tokens(target):
                raise ForgeError(
                    f"extension methods on opaque types are not "
                    f"supported in v1 (impl {target})",
                    idf.line, idf.col)
            return ("ext", target,
                    self._ext_tparams(target, known))
        generic = parse_generic(target)
        if generic is not None:
            base, args = generic
            if base in enum_names:
                raise ForgeError(
                    f"extension methods on enum types are not "
                    f"supported in v1 (impl {target})",
                    idf.line, idf.col)
            if base not in struct_params:
                raise ForgeError(
                    f"impl targets unknown struct '{base}'",
                    idf.line, idf.col)
            if len(args) != len(struct_params[base]):
                raise ForgeError(
                    f"extension impl '{target}' names "
                    f"{len(args)} type argument(s) but struct "
                    f"'{base}' takes {len(struct_params[base])}",
                    idf.line, idf.col)
            return ("ext", target,
                    self._ext_tparams(target, known))
        if target not in struct_params:
            raise ForgeError(
                f"impl targets unknown struct '{target}'",
                idf.line, idf.col)
        if struct_params[target]:
            raise ForgeError(
                "generic structs cannot have impl blocks "
                "in traits v1", idf.line, idf.col)
        impl_file = getattr(idf, "file", "") or ""
        struct_file = struct_files.get(target, "") or ""
        if impl_file and struct_file and impl_file != struct_file:
            # impl Point in a file that does not define
            # Point is an extension impl (F1).
            return ("ext", target, [])
        return ("real", target, [])

    def check_traits(self):
        """Validate trait declarations and impl blocks.

        A trait is a contract: method signatures, plus (Top-500
        #110) default methods carrying a body. An impl block
        supplies the methods for one struct, each with the
        receiver as its first parameter; a trait impl must
        implement every required trait method with matching
        parameter types (after the receiver) and return type,
        and may override a default with an exact-signature
        method. Extra methods are allowed. Impl methods are
        then appended to program.funcs
        under mangled names (Struct__method) so their bodies get
        checked and infer/codegen see them as ordinary functions,
        exactly like generic instantiations.

        Top-500 #108: extension impls (impl str / impl [T] /
        impl Point in another file / impl Box<T>) append
        under __qasida_ext__... names instead, may overload
        by arity/type, and are visible only where their
        defining file is imported. A real method always
        wins: an extension duplicating a real method's
        name+signature is an error at the impl site, and
        two extensions with one identity are an error
        naming both files -- never a silent pick.

        Top-500 #110: a default method an impl does not
        override is specialised at compile time as that
        struct's ordinary Struct__method (receiver type
        substituted), so static dispatch, opaque dispatch
        and #108/#109 resolution see a real method and there
        is no vtable change. An inherent method wins over a
        default; two traits defaulting the same method for
        one struct with no override is an ambiguity error
        naming both traits -- never a silent pick.
        """
        traits = {}
        # Top-500 #110: trait -> {method: (params, ret, body,
        # line, col)} for default methods, in declaration order.
        defaults = {}
        for td in (getattr(self.program, "traits", None) or []):
            if td.name in traits:
                raise ForgeError(f"duplicate trait '{td.name}'", td.line, td.col)
            sigs = {}
            tdefaults = {}
            for (mname, params, ret, ml, mc, body, _hs) in td.methods:
                if mname in sigs:
                    raise ForgeError(f"duplicate method '{mname}' in trait "
                                     f"'{td.name}'", ml, mc)
                for (_pn, pt) in params:
                    if not self.valid_type(pt):
                        raise ForgeError(f"unknown type '{pt}' in trait "
                                         f"'{td.name}' method '{mname}'",
                                         ml, mc)
                if ret != "void" and not self.valid_type(ret):
                    raise ForgeError(f"unknown return type '{ret}' in trait "
                                     f"'{td.name}' method '{mname}'", ml, mc)
                sigs[mname] = (params, ret)
                if body is not None:
                    tdefaults[mname] = (params, ret, body, ml, mc,
                                        getattr(td, "file", "") or "")
            traits[td.name] = sigs
            defaults[td.name] = tdefaults
        # Trait signatures, for method calls on opaque receivers
        # (which resolve against the trait, not a concrete struct).
        self.trait_sigs = traits
        struct_params = {}
        struct_files = {}
        for sd in (getattr(self.program, "structs", None) or []):
            struct_params[sd.name] = getattr(sd, "type_params", None) or []
            struct_files[sd.name] = getattr(sd, "file", "") or ""
        enum_names = {ed.name for ed
                      in (getattr(self.program, "enums", None) or [])}
        free_names = {fn.name for fn in self.program.funcs}
        # struct -> {method: (params after receiver, ret)} for calls.
        self.method_types = {}
        # Top-500 #108: extension candidates for call
        # resolution: dicts with receiver pattern, name,
        # spec FuncDef (mangled, type_params set), file.
        self.ext_methods = []
        impls = getattr(self.program, "impls", None) or []
        classified = [
            (idf,) + self._ext_classify(idf, struct_params,
                                         struct_files, enum_names,
                                         set(traits))
            for idf in impls]
        self._check_real_impls(classified, traits, free_names, defaults)
        self._check_ext_impls(classified)
        self._append_impl_specs(classified)


    def _check_real_impls(self, classified, traits, free_names,
                          defaults=None):
        """Pass 1: real methods (trait + inherent), so an
        extension colliding with one is caught whatever
        order the merged program lists the impls in."""
        seen_trait_impls = set()
        # Pass 1: real methods (trait + inherent), so an
        # extension colliding with one is caught whatever
        # order the merged program lists the impls in.
        for idf, kind, receiver, _tp in classified:
            if kind != "real":
                continue
            if idf.trait is not None:
                if idf.trait not in traits:
                    raise ForgeError(f"impl names unknown trait '{idf.trait}'",
                                     idf.line, idf.col)
                if (idf.trait, idf.struct) in seen_trait_impls:
                    raise ForgeError(f"duplicate impl of trait '{idf.trait}' "
                                     f"for '{idf.struct}'", idf.line, idf.col)
                seen_trait_impls.add((idf.trait, idf.struct))
            methods = self.method_types.setdefault(idf.struct, {})
            for m in idf.methods:
                # Top-500 #109: operator methods may overload
                # by exact parameter types in a real impl
                # (add(Vec2) beside add(int) for vec+vec and
                # vec+int); every other name keeps the
                # duplicate-method error, and an operator
                # method with an identical signature is still
                # a duplicate. method_types values are lists
                # of [params-after-receiver, ret, mangled]
                # (mangled filled in after pass 1, once the
                # overload group sizes are known).
                if m.name in methods and not (
                        m.name in OPERATOR_ARITY
                        and all(tuple(t for _n, t in e[0])
                                != tuple(t for _n, t in m.params[1:])
                                for e in methods[m.name])):
                    raise ForgeError(f"duplicate method '{m.name}' for "
                                     f"struct '{idf.struct}'", m.line, m.col)
                if not m.params or m.params[0][1] != idf.struct:
                    raise ForgeError(f"first parameter of method '{m.name}' "
                                     f"must be the struct '{idf.struct}'",
                                     m.line, m.col)
                if m.name == "drop":
                    # Destructor hook (Top-500 #33): the hook is a
                    # plain method the native backend calls when an
                    # owned binding dies, so it must take only its
                    # struct as receiver and return nothing. In
                    # freestanding mode scope-end frees do not run,
                    # so a hook would silently never fire — reject.
                    if len(m.params) != 1:
                        raise ForgeError("drop must take only its struct "
                                         "as receiver", m.line, m.col)
                    if m.ret != "void":
                        raise ForgeError("drop must return void",
                                         m.line, m.col)
                    if self.freestanding:
                        raise ForgeError("drop is not supported in "
                                         "freestanding v1 (scope-end frees "
                                         "do not run there)",
                                         m.line, m.col)
                methods.setdefault(m.name, []).append(
                    [m.params[1:], m.ret, None, m])
        self._materialize_defaults(classified, defaults or {})
        self._finish_real_impls(classified, traits, free_names)

    def _materialize_defaults(self, classified, defaults):
        """Top-500 #110: specialise trait default methods.

        For each trait impl, every default the struct does not
        already provide (an exact-signature override in the
        trait impl, or an inherent method, wins; a same-name
        different-signature method is left for the conformance
        check to reject as a signature mismatch, not an
        overload) becomes an ordinary method entry whose spec
        _append_impl_specs appends after that impl's methods.
        Two traits defaulting one method for one struct with
        no override is an ambiguity error naming both.
        """
        self._default_specs = []
        candidates = {}
        for idf, kind, _receiver, _tp in classified:
            if kind != "real" or idf.trait is None:
                continue
            for mname, spec in (defaults.get(idf.trait) or {}).items():
                candidates.setdefault((idf.struct, mname), []).append(
                    (idf.trait, idf, spec))
        for (struct_name, mname), cands in candidates.items():
            methods = self.method_types.setdefault(struct_name, {})
            if mname in methods:
                continue
            if len(cands) > 1:
                raise ForgeError(
                    f"ambiguous default method '{mname}' for struct "
                    f"'{struct_name}': traits '{cands[0][0]}' and "
                    f"'{cands[1][0]}' both provide a default and no "
                    f"override is defined; define '{mname}' in an "
                    f"impl for '{struct_name}' to resolve it",
                    cands[1][1].line, cands[1][1].col)
            _trait, idf, (params, ret, body, ml, mc, tfile) = cands[0]
            if mname == "drop":
                raise ForgeError(
                    "trait default method 'drop' is not supported "
                    "in v1 (drop is a destructor hook; define it "
                    "in the struct's own impl)", ml, mc)
            spec = A.FuncDef(mname, [("self", struct_name)]
                             + list(params), ret,
                             copy.deepcopy(body), ml, mc)
            spec.file = tfile or getattr(idf, "file", "") or ""
            methods[mname] = [[params, ret, None, spec]]
            self._default_specs.append((idf, spec))

    def _finish_real_impls(self, classified, traits, free_names):
        from .traits import mangle
        # Mangling (#109): a lone real method keeps
        # Struct__method; an overloaded operator-method group
        # reuses the extension mangling per signature, so no
        # two definitions share a symbol. The free-function
        # collision check runs here, once names are final.
        for struct_name, methods in self.method_types.items():
            for mname, entries in methods.items():
                for entry in entries:
                    if len(entries) == 1:
                        entry[2] = mangle(struct_name, mname)
                    else:
                        spec = copy.deepcopy(entry[3])
                        spec.type_params = []
                        entry[2] = _ext_mangle(struct_name, mname,
                                               spec)
                    entry[3]._mangled = entry[2]
                    if entry[2] in free_names:
                        raise ForgeError(
                            f"method '{mname}' on '{struct_name}' "
                            f"collides with an existing function "
                            f"'{entry[2]}'",
                            entry[3].line, entry[3].col)
        # Trait conformance, after every real impl is in (an
        # operator overload group may span impl blocks; the
        # trait signature must match one entry exactly).
        for idf, kind, _receiver, _tp in classified:
            if kind != "real" or idf.trait is None:
                continue
            methods = self.method_types.get(idf.struct, {})
            for tname, (tparams, tret) in traits[idf.trait].items():
                if tname not in methods:
                    raise ForgeError(f"impl of trait '{idf.trait}' for "
                                     f"'{idf.struct}' is missing method "
                                     f"'{tname}'", idf.line, idf.col)
                if not any([t for (_n, t) in e[0]] ==
                           [t for (_n, t) in tparams] and e[1] == tret
                           for e in methods[tname]):
                    raise ForgeError(
                        f"method '{tname}' in impl of trait "
                        f"'{idf.trait}' for '{idf.struct}' does not "
                        f"match the trait signature", idf.line, idf.col)

    def _check_ext_impls(self, classified):
        """Pass 2: extension methods (Top-500 #108)."""
        # Pass 2: extension methods. Duplicate identity and
        # real-method duplication are impl-site errors (F3).
        ext_seen = {}
        for idf, kind, receiver, tparams in classified:
            if kind != "ext":
                continue
            for m in idf.methods:
                if not m.params or m.params[0][1] != receiver:
                    raise ForgeError(
                        f"first parameter of extension method "
                        f"'{m.name}' must be the receiver type "
                        f"'{receiver}'", m.line, m.col)
                if m.name == "drop":
                    raise ForgeError(
                        "drop is a destructor hook, not an "
                        "extension method in v1 (define it in "
                        "the struct's own file)",
                        m.line, m.col)
                # Top-500 #109 (F3): operator methods live on
                # structs only. An operator-named method with
                # the operator arity on a built-in receiver
                # (int/float/bool/str/array) would redefine a
                # fixed built-in meaning, so it is a named
                # error at the impl site. A generic-struct
                # receiver (impl Box<T>) is a struct and may
                # define operators; other arities of the same
                # name stay ordinary extension methods.
                recv_base = receiver.split("<")[0]
                if (m.name in OPERATOR_ARITY
                        and len(m.params) - 1
                        == OPERATOR_ARITY[m.name]
                        and recv_base not in self.structs):
                    raise ForgeError(
                        f"operator method '{m.name}' cannot be "
                        f"defined on built-in type '{receiver}' "
                        f"in v1: built-in operator meanings are "
                        f"fixed and cannot be redefined (operator "
                        f"overloading is for structs only)",
                        m.line, m.col)
                spec = copy.deepcopy(m)
                spec.type_params = list(tparams)
                ident = _ext_identity(receiver, m.name, spec)
                if ident in ext_seen:
                    other_file = ext_seen[ident]
                    here = getattr(idf, "file", "") or "<this file>"
                    raise ForgeError(
                        f"duplicate extension method '{m.name}' "
                        f"for '{receiver}' with the same "
                        f"signature (defined in {other_file} "
                        f"and {here}); rename one of them",
                        m.line, m.col)
                ext_seen[ident] = (getattr(idf, "file", "")
                                   or "<this file>")
                real = self.method_types.get(receiver, {})
                if m.name in real:
                    ext_types = tuple(t for _n, t in m.params[1:])
                    if any(tuple(t for _n, t in e[0]) == ext_types
                           for e in real[m.name]):
                        raise ForgeError(
                            f"extension method '{m.name}' "
                            f"duplicates the real method "
                            f"'{m.name}' on '{receiver}' with "
                            f"the same signature; a real method "
                            f"always wins, so rename the "
                            f"extension", m.line, m.col)
                spec.name = _ext_mangle(receiver, m.name, spec)
                spec.ext_receiver = receiver
                spec.ext_name = m.name
                spec.ext_file = getattr(idf, "file", "") or ""
                self.ext_methods.append({
                    "receiver": receiver, "name": m.name,
                    "fn": spec, "file": spec.ext_file,
                    "tparams": list(tparams)})
                idf._ext_specs = getattr(idf, "_ext_specs", []) + [spec]

    def _append_impl_specs(self, classified):
        """Append impl specs to program.funcs."""
        from .traits import mangle
        # Append extension specs before real-method specs:
        # the hosted transform rewrites extensions into
        # FuncDefs (emitted with the top-level functions)
        # while real impls stay ImplDefs (emitted after),
        # so this order keeps emitted C byte-identical.
        for idf, kind, receiver, _tp in classified:
            if kind == "ext":
                for spec in getattr(idf, "_ext_specs", []):
                    self.program.funcs.append(spec)
        for idf, kind, receiver, _tp in classified:
            if kind == "real":
                for m in idf.methods:
                    spec = copy.deepcopy(m)
                    # #109: overloaded operator methods carry
                    # their extension-mangled name (stamped in
                    # pass 1); lone methods keep Struct__name.
                    spec.name = getattr(m, "_mangled", None) or \
                        mangle(idf.struct, m.name)
                    if spec.name.startswith(EXT_PREFIX):
                        # Overloaded real operator method: mark
                        # it so the reserved-marker check knows
                        # the mangled name is compiler-made.
                        spec.op_name = m.name
                    self.program.funcs.append(spec)
                # Top-500 #110: specialised default methods
                # follow their trait impl's own methods (the
                # hosted transform appends them to the impl
                # node the same way, keeping emitted C
                # byte-identical).
                for d_idf, d_spec in getattr(
                        self, "_default_specs", []):
                    if d_idf is not idf:
                        continue
                    spec = copy.deepcopy(d_spec)
                    spec.name = getattr(d_spec, "_mangled", None) or \
                        mangle(idf.struct, d_spec.name)
                    self.program.funcs.append(spec)

    def _ext_visible(self, ext_file):
        """F4: an extension is visible only in its defining
        file and in files that directly import it. Unknown
        files (compile_source, programmatic programs) see
        everything: there is only the one source."""
        if not ext_file or not self.current_file:
            return True
        if ext_file == self.current_file:
            return True
        edges = getattr(self.program, "import_edges", None) or []
        return (self.current_file, ext_file) in edges

    def check_method_call(self, call):
        if isinstance(call.base, A.Var):
            # #111: a promoted method's receiver is the
            # embedded value, not the whole outer value, so
            # the Var whole-value moved-field check is
            # deferred to resolution, which knows which
            # receiver path is actually copied.
            self._in_field_base += 1
            try:
                rt = self.check_expr(call.base)
            finally:
                self._in_field_base -= 1
        else:
            rt = self.check_expr(call.base)
        if rt == "range":
            # Built-in range methods: len, contains, start, end, sum.
            # A range is lazy (start/end only, no array), so these
            # are all O(1); sum uses the arithmetic-series formula.
            methods = {"len": ([], "int"), "contains": (["int"], "bool"),
                       "start": ([], "int"), "end": ([], "int"),
                       "sum": ([], "int")}
            if call.method not in methods:
                raise ForgeError(f"range has no method '{call.method}'",
                                 call.line, call.col)
            params, ret = methods[call.method]
            if len(call.args) != len(params):
                raise ForgeError(f"method '{call.method}' on 'range' takes "
                                 f"{len(params)} arguments, got {len(call.args)}",
                                 call.line, call.col)
            for arg, pt in zip(call.args, params, strict=True):
                at = self.check_expr(arg)
                if at != pt:
                    raise ForgeError(f"method '{call.method}' on 'range' expects "
                                     f"{pt}, got {at}", call.line, call.col)
            return ret
        if is_opaque_type(rt):
            # An opaque receiver resolves against the trait, not a
            # concrete struct: the implementation stays hidden.
            # Extension methods never apply through an opaque
            # receiver (F2: opaque is not extendable).
            trait = opaque_trait(rt)
            sigs = getattr(self, "trait_sigs", {}).get(trait)
            if sigs is None:
                raise ForgeError(f"no methods on type '{rt}' (unknown trait "
                                 f"'{trait}')", call.line, call.col)
            if call.method not in sigs:
                raise ForgeError(f"trait '{trait}' has no method '{call.method}'",
                                 call.line, call.col)
            params, ret = sigs[call.method]
            if len(call.args) != len(params):
                raise ForgeError(f"method '{call.method}' on '{rt}' takes "
                                 f"{len(params)} arguments, got {len(call.args)}",
                                 call.line, call.col)
            for arg, (_pn, pt) in zip(call.args, params, strict=True):
                at = self.check_expr(arg)
                if not self.accepts_param(at, pt, arg):
                    raise ForgeError(f"method '{call.method}' on '{rt}' expects "
                                     f"{pt}, got {at}", call.line, call.col)
            self._check_mut_exclusivity(
                [(f"argument {i + 1}", pt) for i, (_pn, pt)
                 in enumerate(params)],
                list(call.args), call.line, call.col,
                receiver=call.base,
                what=f"call to method '{call.method}'")
            return ret
        return self._check_method_call_resolved(
            call, self._method_receiver_type(rt))

    def _method_receiver_type(self, rt):
        # A readonly struct receiver resolves methods on the
        # struct; the receiver binds readonly inside the
        # method like any plain struct parameter.
        if is_readonly(rt) and self._is_struct_type(rt):
            return readonly_inner(rt)
        return rt

    def _check_receiver_moved(self, call):
        """Deferred whole-value moved-field check for a bare
        variable receiver (see check_method_call, #111)."""
        if isinstance(call.base, A.Var):
            moved_field = sorted(
                p for p in self.moved_fields
                if p.startswith(call.base.name + "."))
            if moved_field:
                raise ForgeError(
                    f"use of value '{call.base.name}' with "
                    f"moved field '{moved_field[0]}'",
                    call.line, call.col)

    def _promote_method(self, call, rt, arg_types):
        """Top-500 #111: resolve a promoted method call.

        No real or visible extension method of this name is
        declared on rt (the outer declaration would win);
        if an embedded struct promotes it -- a real method
        (inherent, trait, or #110 default) or a visible
        #108 extension on the embedded struct -- rewrite
        the receiver to the explicit path and resolve there,
        so #107/#108/#109 exact-match rules apply unchanged
        on the owning struct. Returns the return type, or
        None when nothing promotes the method. Ambiguity is
        a checker error naming both embedded types.
        """
        base_name = rt.split("<", 1)[0]
        if base_name not in self.struct_embeds:
            return None
        if not self.struct_embeds[base_name]:
            return None
        exts = [e for e in (getattr(self, "ext_methods", None)
                            or [])
                if e["name"] == call.method
                and self._ext_visible(e["file"])]

        def has_member(struct_name, member):
            if member in self.method_types.get(struct_name, {}):
                return True
            return any(unify(e["receiver"], struct_name, {},
                             e["tparams"]) for e in exts)

        paths = promoted_paths(self.struct_embeds, has_member,
                               base_name, call.method)
        if not paths or paths == [()]:
            return None
        if len(paths) > 1:
            self._embed_ambiguity(base_name, call.method, paths,
                                  call.line, call.col, "method")
        path = paths[0]
        for embedded in path:
            call.base = A.FieldAccess(call.base, embedded,
                                      call.line, call.col)
        resolved = self._field_path(call.base)
        if resolved is not None:
            if resolved in self.moved_fields:
                raise ForgeError(
                    f"use of moved value '{resolved}'",
                    call.line, call.col)
            moved_field = sorted(
                p for p in self.moved_fields
                if p.startswith(resolved + "."))
            if moved_field:
                raise ForgeError(
                    f"use of value '{resolved}' with moved "
                    f"field '{moved_field[0]}'",
                    call.line, call.col)
        return self._check_method_call_resolved(
            call, path[-1], arg_types=arg_types)

    def _check_fn_field_call(self, call, rt, matching,
                             arg_types):
        """Direct fn-field call: b.f(x) where f is a
        fn-typed field of the receiver and no real or
        visible extension method of that name wins (an
        outer declaration, so it also wins over a promoted
        embedded method; a matching extension that is not
        visible here still shadows it and gets its named
        visibility error in the caller). The call is an
        indirect call through the field's fn type: its row
        joins exactly, as through a let binding, and the
        receiver is read in place (no whole-value copy, so
        a moved sibling field does not block it; the field
        itself moved, or a pin on the receiver, still
        rejects like the let-bound read). Operator
        desugaring (arg_types pre-checked) never resolves
        to a field. Returns the return type, or None when
        no fn field of that name exists."""
        if matching or arg_types is not None:
            return None
        fields = self.struct_fields_for(rt)
        if fields is None or call.method not in fields \
                or not is_fn_type(fields[call.method]):
            return None
        path = self._field_path(A.FieldAccess(
            call.base, call.method, call.line, call.col))
        if path is not None and path in self.moved_fields:
            raise ForgeError(f"use of moved value '{path}'",
                             call.line, call.col)
        return self._check_indirect_args(
            call, fields[call.method],
            f"field '{call.method}'")

    def _check_method_call_unresolved(self, call, rt,
                                      matching, arg_types):
        """No real/visible-extension/fn-field resolution:
        #111 promoted method, else the named error. An
        outer extension that is not visible here still
        shadows promotion and gets its named visibility
        error (#108 rule)."""
        promoted = None
        if not matching:
            promoted = self._promote_method(
                call, rt, arg_types)
        if promoted is not None:
            return promoted
        self._check_receiver_moved(call)
        if matching:
            e = matching[0]
            raise ForgeError(
                f"extension method '{call.method}' on "
                f"'{rt}' is defined in {e['file']} and is "
                f"not visible here; import that file to "
                f"use it", call.line, call.col)
        if "<" in rt or rt not in self.method_types:
            raise ForgeError(
                f"no methods on type '{rt}' (trait methods "
                f"need a struct with an impl block)",
                call.line, call.col)
        raise ForgeError(
            f"struct '{rt}' has no method '{call.method}'",
            call.line, call.col)

    def _check_method_call_resolved(self, call, rt,
                                    arg_types=None):
        """Real + extension method resolution (Top-500 #108).

        Exact-match over the candidate set (the real methods
        of that name -- an operator-method overload group
        under #109 -- plus every visible extension whose
        receiver pattern unifies with the receiver type),
        under the #107 rules: zero or 2+ matches are errors
        listing the candidates, never a silent pick. With no
        extension candidate in play the legacy messages are
        preserved byte-for-byte. arg_types is pre-checked by
        the #109 operator path, whose operands were already
        checked as BinOp sides (re-checking would double the
        move/capture side effects).
        """
        exts = getattr(self, "ext_methods", []) or []
        named = [e for e in exts if e["name"] == call.method]
        # Receiver-pattern match (before visibility, so a
        # not-imported extension gets its named error).
        def pattern_matches(e):
            bindings = {}
            return unify(e["receiver"], rt, bindings,
                         e["tparams"])
        matching = [e for e in named if pattern_matches(e)]
        visible = [e for e in matching
                   if self._ext_visible(e["file"])]
        real_methods = self.method_types.get(rt, {})
        has_real = call.method in real_methods
        if visible or has_real:
            self._check_receiver_moved(call)
        if not visible and not has_real:
            field_ret = self._check_fn_field_call(
                call, rt, matching, arg_types)
            if field_ret is not None:
                return field_ret
            return self._check_method_call_unresolved(
                call, rt, matching, arg_types)
        if arg_types is None:
            arg_types = [self.check_expr(a) for a in call.args]
        # Candidate list: real entries are
        # ("real", params, ret, mangled); extensions are
        # ("ext", entry, None). Matches append the bindings.
        candidates = []
        if has_real:
            for params, ret, mangled, _m in \
                    real_methods[call.method]:
                candidates.append(("real", params, ret, mangled))
        for e in visible:
            candidates.append(("ext", e, None))
        matches = self._ext_method_matches(
            call, rt, arg_types, candidates)
        if not matches:
            return self._ext_method_no_match(
                call, rt, arg_types, candidates, visible,
                real_methods)
        if len(matches) > 1:
            sigs = "; ".join(self._ext_cand_sig(c, rt, call.method)
                             for c in matches)
            all_sigs = "; ".join(self._ext_cand_sig(c, rt, call.method)
                                 for c in candidates)
            raise ForgeError(
                f"call to method '{call.method}' on '{rt}' is "
                f"ambiguous; matching methods: {sigs}; "
                f"candidates: {all_sigs}",
                call.line, call.col)
        return self._ext_method_chosen(
            call, rt, arg_types, matches[0])


    def _ext_method_chosen(self, call, rt, arg_types, cand):
        """Apply the one exact method match (Top-500 #108):
        empty-array resolution, resolved stamp, return type."""
        from .traits import mangle
        if cand[0] == "real":
            _k, params, ret, mangled, _b = cand
            self._check_mut_exclusivity(
                [(f"argument {i + 1}", pt) for i, (_pn, pt)
                 in enumerate(params)],
                list(call.args), call.line, call.col,
                receiver=call.base,
                what=f"call to method '{call.method}'")
            # Empty-array resolution side effect, as in the
            # concrete call loop.
            for a, t, (_pn, pt) in zip(call.args, arg_types,
                                       params, strict=True):
                if isinstance(a, A.Var):
                    self._resolve_empty(a.name, pt)
                if self.fill_placeholder(t, pt) != t \
                        and isinstance(a, A.Call):
                    a.concrete_type = pt
            call.resolved = mangled or mangle(rt, call.method)
            return ret
        e = cand[1]
        fn = e["fn"]
        bindings = cand[3]
        self._check_mut_exclusivity(
            [(f"argument {i + 1}", substitute_type(pt, bindings)
              if bindings else pt)
             for i, (_pn, pt) in enumerate(fn.params[1:])],
            list(call.args), call.line, call.col,
            receiver=call.base,
            what=f"call to method '{call.method}'")
        for a, t, (_pn, pt) in zip(call.args, arg_types,
                                   fn.params[1:], strict=True):
            want = substitute_type(pt, bindings) if bindings else pt
            if isinstance(a, A.Var):
                self._resolve_empty(a.name, want)
            if self.fill_placeholder(t, want) != t \
                    and isinstance(a, A.Call):
                a.concrete_type = want
        if bindings:
            if self.current_type_params:
                # Inside a generic template the body is only
                # checked on instantiation, where the
                # receiver is concrete; this path is the
                # abstract-receiver backstop.
                call.resolved = fn.name
                return substitute_type(fn.ret, bindings)
            spec = self.instantiate_func(fn, bindings,
                                         call.line, call.col)
            if spec is not None:
                call.resolved = spec.name
                return spec.ret
            call.resolved = fn.name
            return substitute_type(fn.ret, bindings)
        call.resolved = fn.name
        return fn.ret


    def _ext_method_matches(self, call, rt, arg_types, candidates):
        """Exact-match candidates for a method call (#108)."""
        matches = []
        for cand in candidates:
            if cand[0] == "real":
                _k, params, _ret, _mangled = cand
                if len(call.args) != len(params):
                    continue
                if all(self._ovl_arg_matches(a, t, pt)
                       for a, t, (_pn, pt)
                       in zip(call.args, arg_types, params,
                              strict=True)):
                    matches.append(cand + ({},))
            else:
                e = cand[1]
                fn = e["fn"]
                pseudo = _ExtPseudoCall([call.base] + list(call.args))
                bindings = self._ovl_candidate(
                    fn, pseudo, [rt] + arg_types)
                if bindings is not None:
                    matches.append(cand + (bindings,))
        return matches


    def _ext_method_no_match(self, call, rt, arg_types,
                             candidates, visible, real_methods):
        """Zero-match method call: legacy errors or the
        candidate list (Top-500 #108)."""
        if not visible and len(real_methods[call.method]) == 1:
            # Legacy single-real-method errors.
            params, ret = real_methods[call.method][0][:2]
            if len(call.args) != len(params):
                raise ForgeError(
                    f"method '{call.method}' on '{rt}' takes "
                    f"{len(params)} arguments, got "
                    f"{len(call.args)}", call.line, call.col)
            for arg, at, (_pn, pt) in zip(
                    call.args, arg_types, params, strict=True):
                if not self.accepts_param(at, pt, arg):
                    raise ForgeError(
                        f"method '{call.method}' on '{rt}' "
                        f"expects {pt}, got {at}",
                        call.line, call.col)
            return ret
        shown = ", ".join(arg_types)
        sigs = "; ".join(self._ext_cand_sig(c, rt, call.method)
                         for c in candidates)
        raise ForgeError(
            f"no method '{call.method}' on '{rt}' matches "
            f"({shown}); candidates: {sigs}",
            call.line, call.col)

    def _ext_cand_sig(self, cand, rt, method):
        if cand[0] == "real":
            _k, params, ret = cand[:3]
            ps = ", ".join(f"{pn}: {pt}" for pn, pt in params)
            return f"impl {rt} fn {method}(self{', ' + ps if ps else ''}) -> {ret}"
        e = cand[1]
        return _ext_sig(e["receiver"], e["name"], e["fn"])


    def collect_impls(self):
        """Trait names and impl-block order, before any validation.

        valid_type needs them (an opaque type requires a trait with
        at least one implementation), and it runs during
        check_structs, which precedes check_traits.
        """
        self.trait_names = set()
        for td in (getattr(self.program, "traits", None) or []):
            self.trait_names.add(td.name)
        self.trait_impls = {}
        for idf in (getattr(self.program, "impls", None) or []):
            if getattr(idf, "trait", None) is not None:
                impls = self.trait_impls.setdefault(idf.trait, [])
                if idf.struct not in impls:
                    impls.append(idf.struct)

    def accepts(self, value, expected, expr=None):
        """Value type accepted where an expected type is declared.

        Exact equality, a union member for its union, or a struct
        implementing the trait of an opaque type. A union value is
        never accepted for a single member, and an opaque value is
        never accepted for a concrete struct (the concrete type
        stays hidden). An integer literal adapts to an expected
        fixed-width type when it fits; a general int expression
        does not adapt.
        """
        if is_mut_param(expected):
            # A mut parameter needs a genuinely mutable value;
            # a readonly view never satisfies it.
            return value == mut_inner(expected)
        if type_matches(value, expected):
            return True
        if is_fn_type(value) and is_fn_type(expected) \
                and strip_row(value) == strip_row(expected) \
                and row_accepts(value, expected):
            # Fn-type row subtyping: a callback needing /
            # failing less fits a parameter declaring more.
            return True
        if value == "never":
            # Bottom type: a diverging expression stands in for
            # any expected type (the code after it never runs).
            return True
        if is_opaque_type(expected):
            trait = opaque_trait(expected)
            return value in getattr(self, "trait_impls", {}).get(trait, [])
        if is_readonly(expected):
            # A mutable array, struct, enum or tuple coerces
            # to a readonly view of the same type (arrays:
            # same kind, dynamic to dynamic, sized to the same
            # sized type); a view never coerces back, and
            # kinds never mix.
            return (value == expected
                    or value == self._deepen_type(expected)
                    or self.accepts(value, readonly_inner(expected),
                                    expr))
        if is_tuple_type(value) and is_tuple_type(expected):
            # Element-wise: a plain element coerces to a
            # readonly element, never the reverse, so a
            # deepened tuple cannot launder back to mutable.
            ve, ee = tuple_elems(value), tuple_elems(expected)
            return (len(ve) == len(ee)
                    and all(self.accepts(v, e) for v, e in zip(ve, ee)))
        if expr is not None and is_fixed_int(expected):
            v = literal_value(expr)
            if v is not None:
                lo, hi = fixed_range(expected)
                return lo <= v <= hi
        # Empty-literal holes (Top-500 fix track): a value type
        # carrying `[?]` holes matches the expected type where
        # every hole sits in a dynamic-array/tuple position.
        return bool(value != "?" and matches_up_to_unknown(value, expected))

    def accepts_param(self, value, expected, expr=None):
        """Call-argument acceptance. A non-mut array or struct
        parameter binds readonly inside the callee, so both a
        mutable value and a readonly view may be passed; a mut
        parameter needs a mutable value. Everywhere else
        (let/return/field) accepts() stays strict, so a
        readonly view cannot be laundered back to mutable."""
        if is_mut_param(expected):
            return value == mut_inner(expected)
        if self._readonly_param_compatible(value, expected):
            return True
        if self.accepts(value, expected, expr):
            return True
        return self._param_container_compatible(value, expected)

    def _param_container_compatible(self, value, expected):
        """Fn-row subtyping inside a container parameter.

        A direct fn parameter accepts a value whose row
        fits (row_accepts, via accepts()); an array-of-fn
        parameter (`[fn() -> int]`, structured.fg
        sc_scope_sum) must accept the same values element
        by element -- a bare function carries the top row
        `capabilities { * } fails { * }` and a
        `capabilities none fails {}` function carries the
        empty row, and both fit the plain element type.
        This is parameter-only: the callee binds the
        container readonly (deep), so no element can be
        written back through the wider spelling, while
        accepts() (let/return/field) stays exact for
        containers because index assignment aliases the
        caller's buffer and element subtyping there
        would launder a wider-row function into a
        narrower-row array. A mut parameter never
        reaches here (exact match above)."""
        if not isinstance(value, str) or not isinstance(expected, str):
            return False
        if is_readonly(expected):
            return self.accepts_param(value, readonly_inner(expected))
        if is_readonly(value):
            return self.accepts_param(readonly_inner(value), expected)
        if (value.startswith("[") and value.endswith("]")
                and expected.startswith("[")
                and expected.endswith("]")):
            v_sized = is_sized_array(value)
            e_sized = is_sized_array(expected)
            if v_sized or e_sized:
                if not (v_sized and e_sized
                        and sized_len(value) == sized_len(expected)):
                    return False
                from .sizedarrays import sized_elem
                return self.accepts_param(sized_elem(value),
                                          sized_elem(expected))
            return self.accepts_param(value[1:-1], expected[1:-1])
        if is_tuple_type(value) and is_tuple_type(expected):
            ve, ee = tuple_elems(value), tuple_elems(expected)
            return (len(ve) == len(ee)
                    and all(self.accepts_param(v, e)
                            for v, e in zip(ve, ee, strict=True)))
        vg = parse_generic(value)
        eg = parse_generic(expected)
        if vg is not None and eg is not None:
            return (vg[0] == eg[0] and len(vg[1]) == len(eg[1])
                    and all(self.accepts_param(v, e)
                            for v, e in zip(vg[1], eg[1],
                                            strict=True)))
        return False

    def _readonly_param_compatible(self, value, expected):
        """A readonly view (or a tuple carrying readonly
        elements) may be passed to a plain parameter: the
        callee re-binds it readonly, so no write can leak.
        The reverse (mutable expected, e.g. a mut parameter
        or a let/return) never goes through here."""
        if not isinstance(value, str) or not isinstance(expected, str):
            return False
        if value == "readonly " + expected and (
                (expected.startswith("[") and expected.endswith("]"))
                or is_tuple_type(expected)
                or self._is_struct_type(expected)
                or self._is_enum_type(expected)):
            return True
        if is_readonly(value) and is_tuple_type(readonly_inner(value)):
            return self._readonly_param_compatible(
                self._deepen_type(value), expected)
        if is_tuple_type(value) and is_tuple_type(expected):
            ve, ee = tuple_elems(value), tuple_elems(expected)
            return (len(ve) == len(ee) and all(
                v == e or self._readonly_param_compatible(v, e)
                or self.accepts(v, e)
                for v, e in zip(ve, ee)))
        return False

    def _check_mut_exclusivity(self, params, args, line, col,
                               receiver=None, what="call"):
        """Mut parameters are exclusive (inout): no other
        argument, and not the receiver, may come from the same
        root variable as a mut argument. Root-variable overlap
        is deliberately conservative: f(mut s, s.field) and
        f(mut s.field, s) both reject, as do f(mut a, a) and
        f(mut a, mut a). Only place arguments (variable, field,
        index, tuple-index chains) have a root; a computed
        argument cannot alias the mut root through this call.
        params is [(label, type)], args the aligned argument
        expressions (None for a defaulted slot)."""
        places = []
        if receiver is not None:
            places.append((None, "the receiver", receiver))
        for i, ((label, pt), arg) in enumerate(
                zip(params, args, strict=False)):
            if arg is not None:
                places.append((i, label, arg))
        roots = {}
        for i, label, arg in places:
            expr = arg.expr if isinstance(arg, A.NamedArg) else arg
            root = self._access_root(expr)
            roots[i] = (root, self._scope_id_for(root)) \
                if root is not None else None
        for i, label, _arg in places:
            if i is None or not is_mut_param(params[i][1]):
                continue
            if roots[i] is None:
                continue
            for j, other_label, _other in places:
                if j == i or roots[j] is None:
                    continue
                if roots[j] == roots[i]:
                    raise ForgeError(
                        f"mut {label} overlaps "
                        f"{other_label} in {what}: both arguments "
                        f"come from '{roots[i][0]}', and a mut "
                        f"parameter is exclusive (pass a copy "
                        f"for one of them)", line, col)

    def _param_scope(self, params, variadic=-1):
        if getattr(self, "_in_generic_instantiation", False):
            # Type-parameter-derived params bind plain (the
            # call-site unify keeps a readonly argument
            # readonly in the result; re-deepening would
            # reject sound generic bodies like copy_arr).
            # Concrete params of a generic function deepen
            # like any plain parameter: f<T>(t: (int, [int]))
            # must not write through t either.
            deepen_names = getattr(
                self, "_instantiation_deepen_params", None) or set()
            return {n: (param_binding_type(
                            t, variadic=(i == variadic),
                            deepen=self._deepen_type)
                        if n in deepen_names
                        else (mut_inner(t) if is_mut_param(t) else t),
                        is_mut_param(t))
                    for i, (n, t) in enumerate(params)}
        # A mut parameter binds mutable: it is a true inout,
        # so field assignment and rebinding write through to
        # the caller's place (native codegen pointer).
        return {n: (param_binding_type(
                        t, variadic=(i == variadic),
                        deepen=self._deepen_type),
                    is_mut_param(t))
                for i, (n, t) in enumerate(params)}

    def _expr_diverges(self, e):
        """True when evaluating e necessarily diverges: it
        contains a fail call or a call to a never function.
        Only the expression itself is walked, never nested
        statement bodies (those are conditional)."""
        if e is None:
            return False
        if isinstance(e, A.Call):
            if e.name in ("fail", "fail_compile"):
                return True
            fn = self.funcs.get(e.name)
            if fn is not None and fn.ret == "never":
                return True
            group = self.overload_groups.get(e.name)
            if group and all(f.ret == "never" for f in group):
                return True
        for v in vars(e).values():
            if isinstance(v, list):
                for item in v:
                    if hasattr(item, "__dict__") and self._expr_diverges(item):
                        return True
            elif hasattr(v, "__dict__") and self._expr_diverges(v):
                return True
        return False

    def _stmt_diverges(self, stmt):
        """True when a top-level statement necessarily diverges.

        Blocks and scopes recurse (they run unconditionally);
        if/while/for/match count only through their conditions
        and scrutinees (evaluated unconditionally), never their
        bodies (control can skip those). Returns are not
        divergers here: they are exits, handled by the return
        rule, and are rejected outright inside never functions.
        """
        if isinstance(stmt, A.Block):
            return any(self._stmt_diverges(s) for s in stmt.stmts)
        if isinstance(stmt, A.Scope):
            return self._stmt_diverges(stmt.body)
        if isinstance(stmt, A.If):
            return self._expr_diverges(stmt.cond)
        if isinstance(stmt, A.While):
            return self._expr_diverges(stmt.cond)
        if isinstance(stmt, A.For):
            return self._expr_diverges(stmt.expr)
        if isinstance(stmt, A.Match):
            return self._expr_diverges(stmt.expr)
        if isinstance(stmt, A.Return):
            return False
        for v in vars(stmt).values():
            if isinstance(v, list):
                for item in v:
                    if hasattr(item, "__dict__") and self._expr_diverges(item):
                        return True
            elif hasattr(v, "__dict__") and self._expr_diverges(v):
                return True
        return False

    def _body_diverges(self, body):
        """True when a function body cannot fall off its end:
        some top-level statement necessarily diverges."""
        return any(self._stmt_diverges(s) for s in body.stmts)

    def _has_return(self, node):
        """True when a return statement appears anywhere under
        node (including nested blocks and branches)."""
        if isinstance(node, A.Return):
            return True
        for v in vars(node).values():
            if isinstance(v, list):
                for item in v:
                    if hasattr(item, "__dict__") and self._has_return(item):
                        return True
            elif hasattr(v, "__dict__") and self._has_return(v):
                return True
        return False

    def _literal_fit_msg(self, expr, expected):
        """Specific error when a literal does not fit an expected
        fixed type, or None (the caller falls back to its generic
        mismatch message)."""
        if is_fixed_int(expected):
            v = literal_value(expr)
            if v is not None:
                lo, hi = fixed_range(expected)
                if not (lo <= v <= hi):
                    return f"integer literal {v} does not fit in {expected}"
        return None

    def _sized_literal_ok(self, expr, expected):
        """True when expr is an array literal matching a sized
        annotation at any depth.

        A length mismatch at any sized level raises its own
        precise error (the generic mismatch message would hide
        the count); an element-type mismatch returns False so
        the caller reports its generic message. Non-literals
        and expectations with no sized array anywhere return
        False without raising. Recursion handles nested sized
        literals (`[[1, 2], [3, 4]]` against `[[int; 2]; 2]`)
        and sized literals nested under a dynamic array
        (`[[1, 2]]` against `[[int; 2]]`): without it the inner
        literal checks as dynamic `[int]` and the whole literal
        is rejected. Non-literal elements (variables of a sized
        type) still go through `accepts`.
        """
        from .sizedarrays import contains_sized, is_sized_array, sized_elem, sized_len
        if not isinstance(expr, A.ArrayLit):
            return False
        if is_sized_array(expected):
            elem, n = sized_elem(expected), sized_len(expected)
            if len(expr.elems) != n:
                raise ForgeError(f"sized array {expected} needs {n} elements, "
                                 f"got {len(expr.elems)}", expr.line, expr.col)
        elif (isinstance(expected, str) and expected.startswith("[")
              and expected.endswith("]") and contains_sized(expected[1:-1])):
            elem = expected[1:-1]
        else:
            return False
        for e in expr.elems:
            if (isinstance(e, A.ArrayLit) and isinstance(elem, str)
                    and elem.startswith("[") and elem.endswith("]")):
                if not self._sized_literal_ok(e, elem):
                    return False
            elif not self.accepts(self.check_expr(e), elem, e):
                return False
        return True

    def _reject_parallel_in_generators(self):
        """Named error for `parallel for` inside a generator fn.

        The #74 state-machine desugar lifts generator locals into
        slots; a kernel body is not liftable, so the combination
        is rejected before the desugar runs rather than miscompiled.
        """
        def find_parallel(node):
            if isinstance(node, A.ParallelFor):
                return node
            for v in vars(node).values():
                if isinstance(v, list):
                    for item in v:
                        if hasattr(item, "__dict__"):
                            found = find_parallel(item)
                            if found is not None:
                                return found
                elif hasattr(v, "__dict__"):
                    found = find_parallel(v)
                    if found is not None:
                        return found
            return None

        for fn in self.program.funcs:
            if (fn.ret or "").startswith("Generator<"):
                found = find_parallel(fn.body)
                if found is not None:
                    raise ForgeError(
                        "parallel for is not supported inside a generator "
                        "function in v1 (the generator state machine cannot "
                        "lift a kernel body); compute the parallel part in "
                        "an ordinary function instead",
                        found.line, found.col)

    def check(self, require_main=True):
        # needs/provide v1: monomorphise service functions
        # and desugar provide blocks before anything else,
        # so checker/infer/codegen see ordinary functions.
        from .needs import resolve_needs
        resolve_needs(self.program)
        self.collect_aliases()
        # Refinement types v1: enforce predicates on constant
        # values at let/assign/call/return/cast/default sites
        # before expand_aliases erases the refined spellings.
        from .refine import check_refinement_sites
        check_refinement_sites(self.program, self.aliases)
        self.collect_newtypes()
        self.collect_impls()
        self.expand_aliases()
        self.check_structs()
        self.check_enums()
        self.validate_alias_targets()
        self.validate_newtype_targets()
        self.check_traits()
        # GPU backend (Phase 1): `parallel for` inside a generator
        # function cannot be desugared — the state machine lifts
        # locals into slots, and a kernel body is not liftable.
        # Reject it before the generator desugar runs, with a
        # named error, instead of letting the desugar miscompile it.
        self._reject_parallel_in_generators()
        self._reject_contracts_on_generators()
        # Top-500 #74: generator desugar (checker-side state machine).
        # Runs before the walrus/comptime splicing in _check_stmts
        # and before the original_funcs snapshot below, so the
        # generated constructor and step function are checked as
        # ordinary functions. Idempotent: a second pass finds no
        # Yield nodes and returns the program unchanged.
        from .generators import resolve_generators
        resolve_generators(self.program, self.structs, self.struct_params,
                           self.target, self.freestanding)
        original_funcs = list(self.program.funcs)
        self._collect_overload_groups(original_funcs)
        if require_main and "main" not in self.funcs:
            raise ForgeError("a Forge program must define fn main()")
        if "main" in self.funcs:
            main = self.funcs["main"]
            if main.params:
                raise ForgeError("fn main() must take no arguments", main.line, main.col)
            if main.ret not in ("int", "void"):
                raise ForgeError("fn main() must return int or nothing", main.line, main.col)
        self._reject_contracts_on_backend()
        self._reject_opaques_on_backend()
        self._reject_readonly_on_backend()
        self._reject_sized_on_backend()
        for fn in original_funcs:
            self.check_func(fn)
        # Append every generic instantiation found during checking, so
        # infer/codegen see them as ordinary concrete functions/structs.
        for inst in self.func_instantiations.values():
            if inst not in self.program.funcs:
                self.program.funcs.append(inst)
        for ctype, fields in self.struct_instantiations.items():
            from . import ast_nodes as _A
            self.program.structs.append(
                _A.StructDef(mangle_type(ctype), list(fields.items()), 0, 0))
        # Top-500 #50: second pass — inferred error sets (ES-C1–ES-C9).
        # Walks already-checked bodies, computes per-function value-sets
        # and error-sets by a worklist fixpoint, then issues the deferred
        # match-exhaustiveness verdicts (ES-C5).
        self._infer_error_sets()
        # Top-500 #78: tail-call classification (TC-C1–TC-C7).
        # Walks already-checked bodies and, when the dump flag is
        # set, prints every user call in tail position to stderr.
        self._analyze_tail_calls()
        # Contracts v1: prover analysis (marks proved checks for
        # codegen) and the --dump-contracts report. Runs on every
        # check so elision marks exist for emit/build too.
        from .contracts import ContractAnalysis
        analysis = ContractAnalysis(self.program).run()
        if self.dump_contracts:
            import sys
            for line in analysis.dump_lines():
                sys.stderr.write(line + "\n")
        # Effect levels: inference over the checked bodies
        # (after contracts, so proved marks exist) and the
        # declared-vs-inferred check. Runs on every check;
        # erased at runtime, no codegen change.
        from .effects import EffectAnalysis
        effects = EffectAnalysis(
            self.program, self.structs, self.method_types,
            self.enum_variants, self.enum_payloads).run()
        self.effect_levels = effects.summaries
        from .effects import CAPABILITIES as _CAPS
        self.capability_sets = {
            key: [c for c in _CAPS
                  if c in effects.cap_summaries[key]]
            for key in effects.cap_summaries}
        if self.dump_effects:
            import sys
            for line in effects.dump_lines():
                sys.stderr.write(line + "\n")
        if self.dump_capabilities:
            import sys
            for line in effects.cap_dump_lines():
                sys.stderr.write(line + "\n")
        # Assurance levels: declared levels checked against
        # the contract counts and effect summaries above
        # (after both, so the evidence exists) and the
        # --dump-assurance report. Runs on every check;
        # erased at runtime, no codegen change.
        from .assurance import AssuranceAnalysis
        assurance = AssuranceAnalysis(
            self.program, analysis, effects).run()
        if self.dump_assurance:
            import sys
            for line in assurance.dump_lines():
                sys.stderr.write(line + "\n")
        return self.program

    def _prepare_declarations(self):
        """Collect type/impl/trait declarations and desugar generators."""
        from .needs import resolve_needs
        resolve_needs(self.program)
        self.collect_aliases()
        # Refinement types v1: enforce predicates on constant
        # values at let/assign/call/return/cast/default sites
        # before expand_aliases erases the refined spellings.
        from .refine import check_refinement_sites
        check_refinement_sites(self.program, self.aliases)
        self.collect_newtypes()
        self.collect_impls()
        self.expand_aliases()
        self.check_structs()
        self.check_enums()
        self.validate_alias_targets()
        self.validate_newtype_targets()
        self.check_traits()
        self._reject_parallel_in_generators()
        self._reject_contracts_on_generators()
        from .generators import resolve_generators
        resolve_generators(self.program, self.structs, self.struct_params,
                           self.target, self.freestanding)

    def _register_funcs_multi(self, original_funcs, require_main, errors):
        """Register functions into self.funcs while collecting declaration errors."""
        try:
            self._collect_overload_groups(original_funcs)
        except ForgeError as e:
            errors.append(e)
        if require_main and "main" not in self.funcs:
            errors.append(ForgeError("a Forge program must define fn main()"))
        if "main" in self.funcs:
            main = self.funcs["main"]
            if main.params:
                errors.append(ForgeError("fn main() must take no arguments", main.line, main.col))
            if main.ret not in ("int", "void"):
                errors.append(ForgeError("fn main() must return int or nothing", main.line, main.col))

    def _append_instantiations(self):
        """Append generic instantiations discovered during checking."""
        for inst in self.func_instantiations.values():
            if inst not in self.program.funcs:
                self.program.funcs.append(inst)
        for ctype, fields in self.struct_instantiations.items():
            from . import ast_nodes as _A
            self.program.structs.append(
                _A.StructDef(mangle_type(ctype), list(fields.items()), 0, 0))

    def _run_post_passes(self):
        """Run error-set, tail-call, contract, effect, and assurance analyses."""
        self._infer_error_sets()
        self._analyze_tail_calls()
        from .contracts import ContractAnalysis
        analysis = ContractAnalysis(self.program).run()
        from .effects import CAPABILITIES as _CAPS
        from .effects import EffectAnalysis
        effects = EffectAnalysis(
            self.program, self.structs, self.method_types,
            self.enum_variants, self.enum_payloads).run()
        self.effect_levels = effects.summaries
        self.capability_sets = {
            key: [c for c in _CAPS if c in effects.cap_summaries[key]]
            for key in effects.cap_summaries}
        from .assurance import AssuranceAnalysis
        AssuranceAnalysis(self.program, analysis, effects).run()

    def check_multi(self, require_main=True, max_errors=20):
        """Non-fatal check collecting up to max_errors ForgeError diagnostics.

        Returns (effect_levels, capability_sets, errors).
        """
        errors = []
        try:
            self._prepare_declarations()
        except ForgeError as e:
            return {}, {}, [e]
        original_funcs = list(self.program.funcs)
        self._register_funcs_multi(original_funcs, require_main, errors)
        try:
            self._reject_contracts_on_backend()
            self._reject_opaques_on_backend()
            self._reject_readonly_on_backend()
            self._reject_sized_on_backend()
        except ForgeError as e:
            errors.append(e)
        for fn in original_funcs:
            if len(errors) >= max_errors:
                break
            try:
                self.check_func(fn)
            except ForgeError as e:
                errors.append(e)
        if not errors:
            self._append_instantiations()
            try:
                self._run_post_passes()
            except ForgeError as e:
                errors.append(e)
        return dict(self.effect_levels), dict(self.capability_sets), errors[:max_errors]

    # ------------------------------------------------------------------
    # Top-500 #50: inferred error sets (option A, ES-C1–ES-C9).
    #
    # A set is (enum, members) where members is a frozenset of variant
    # names, or None for TOP ("any variant of the enum"). The empty
    # frozenset is a real set (ES-C7: a function that only ever fail()s
    # has an EMPTY error-set), distinct from TOP. Sets are compile-time
    # only and erased at runtime (ES-C9): no codegen change.
    #
    # The walker returns a 4-tuple (typ, kind, enum, members) for every
    # expression: kind is "result" (a Result value whose error set is
    # members over enum), "enum" (a bare enum value), or "other". It
    # never re-implements check_expr: types come only from the
    # enclosing return type, let annotations, callee signatures (the
    # function table built after phase 1, which includes generic
    # instantiations — phase 1 rewrites generic call.name to the
    # mangled name), StructLit.concrete_type, and the locals table.
    # Anything it cannot type is ("?", "other", "", None); a
    # return/store of such a value in a set-bearing position falls
    # back to TOP of the enclosing/declared enum, which is sound.
    # ------------------------------------------------------------------

    def _es_union(self, a, b):
        """Union two (enum, members|None) sets; None members = TOP."""
        enum = a[0] or b[0]
        if a[1] is None or b[1] is None:
            return (enum, None)
        return (enum, a[1] | b[1])

    def _es_enum_base(self, t):
        """Base enum name for a (possibly instantiated) enum type, else None."""
        if t in self.enums and not self.enum_params.get(t):
            return t
        g = parse_generic(t)
        if g is not None and g[0] in self.enums:
            return g[0]
        return None

    def _es_result_parts(self, t):
        """(T, E) for a Result<T, E> type string, else None."""
        g = parse_generic(t)
        if g is not None and g[0] == "Result" and len(g[1]) == 2:
            return g[1][0], g[1][1]
        return None

    def _es_kind_of_type(self, t):
        """("result", E) / ("enum", E) / ("other", "") for a type string."""
        rp = self._es_result_parts(t)
        if rp is not None:
            _T, E = rp
            if self._es_enum_base(E) is not None:
                return ("result", E)
            return ("other", "")
        eb = self._es_enum_base(t)
        if eb is not None:
            return ("enum", eb)
        return ("other", "")

    def _es_summary_members(self, name, kind):
        """Members (frozenset|None) for a callee's summary; None = TOP.
        A walkable callee with no stored summary yet contributes empty
        (the fixpoint grows it); an extern/template/unknown callee is
        TOP (ES-C4)."""
        table = self.error_sets if kind == "error" else self.value_sets
        if name in table:
            return table[name][1]
        fn = self._es_fn_table.get(name)
        if fn is None or fn.is_extern or fn.body is None or getattr(fn, "type_params", None):
            return None
        return frozenset()

    def _es_local_for_ann(self, ann, t):
        """The locals-table entry for a `let`: the annotation (when
        present) fixes the kind/enum; the set comes from the
        initializer, coerced to that enum (unknown -> TOP). Without an
        annotation the initializer's tuple is used as-is."""
        if ann is None:
            return t
        kind, enum = self._es_kind_of_type(ann)
        if kind == "other":
            return (ann, "other", "", None)
        _t2, k2, e2, m2 = t
        if k2 == kind and e2 == enum:
            return (ann, kind, enum, m2)
        return (ann, kind, enum, None)

    def _es_lookup(self, name):
        """Locals-table entry for a name, or None."""
        for scope in reversed(self._es_scopes):
            if name in scope:
                return scope[name]
        return None

    def _es_acc_add_error(self, s):
        """Add a `?`-propagated error set to the enclosing accumulator
        (ES-C2b)."""
        if self._es_acc_err is None:
            return
        E = self._es_acc_err[0]
        enum, members = s
        if enum == E:
            self._es_acc_err = self._es_union(self._es_acc_err, (E, members))
        else:
            # A `?` whose E differs from the enclosing ret's E: phase 1
            # rejects this, so it cannot occur; TOP defensively.
            self._es_acc_err = (E, None)

    def _es_acc_add_return(self, t):
        """Contribute a returned expression's set to the enclosing
        function's accumulator (ES-C2a/c/d). Anything the walker
        cannot prove about the returned value widens to TOP of the
        enclosing enum (sound: phase 1 already proved the value HAS
        the return type)."""
        _typ, kind, enum, members = t
        if self._es_acc_err is not None:
            E = self._es_acc_err[0]
            if kind == "result" and enum == E:
                self._es_acc_err = self._es_union(self._es_acc_err, (E, members))
            else:
                self._es_acc_err = (E, None)
        if self._es_acc_val is not None:
            E = self._es_acc_val[0]
            if kind == "enum" and enum == E:
                self._es_acc_val = self._es_union(self._es_acc_val, (E, members))
            else:
                self._es_acc_val = (E, None)

    def _es_assign_union(self, name, t):
        """Reassignment unions the new value's set into the local
        (ES-C3: sets only grow). A value the walker cannot track
        widens the local to TOP of its enum."""
        for scope in reversed(self._es_scopes):
            if name in scope:
                _typ, kind, enum, members = scope[name]
                if kind in ("result", "enum"):
                    _t2, k2, e2, m2 = t
                    if k2 == kind and e2 == enum:
                        new_members = (members | m2) if (members is not None and m2 is not None) else None
                        scope[name] = (_typ, kind, enum, new_members)
                    else:
                        scope[name] = (_typ, kind, enum, None)
                return

    def _es_expr(self, expr):
        """(typ, kind, enum, members) for an expression. `?`
        contributions are added to the enclosing accumulator as a side
        effect (ES-C2b)."""
        if isinstance(expr, A.Var):
            v = self._es_lookup(expr.name)
            if v is not None:
                return v
            if expr.name in self.enum_variants:
                e = self.enum_variants[expr.name]
                return (e, "enum", e, frozenset([expr.name]))
            # A bare function name is a fn value (FN-C1): never an
            # enum/Result value.
            return ("?", "other", "", None)
        if isinstance(expr, A.Call):
            return self._es_call(expr)
        if isinstance(expr, A.NamedArg):
            # Top-500 #105: a named argument contributes its value.
            return self._es_expr(expr.expr)
        if isinstance(expr, A.StructLit):
            return self._es_structlit(expr)
        if isinstance(expr, A.FieldAccess):
            return self._es_fieldaccess(expr)
        if isinstance(expr, A.Try):
            _t, kind, enum, members = self._es_expr(expr.expr)
            if kind == "result" and enum:
                # ES-C2b: `?` propagates the inner Result's error set
                # to the enclosing function.
                self._es_acc_add_error((enum, members))
            return ("?", "other", "", None)
        if isinstance(expr, A.MethodCall):
            return self._es_methodcall(expr)
        if isinstance(expr, A.IndirectCall):
            return self._es_indirectcall(expr)
        if isinstance(expr, A.Lambda):
            # ES-C8: a lambda value flowing into a call contributes
            # TOP; its body summary is unobservable in v1 (a lambda is
            # only ever called indirectly, which is TOP by ES-C4), so
            # the body is not walked for the enclosing function: its
            # `?`s belong to the lambda, not the enclosing function.
            return ("?", "other", "", None)
        if isinstance(expr, (A.BinOp, A.UnaryOp)):
            return self._es_operator(expr)
        if isinstance(expr, A.Cast):
            self._es_expr(expr.expr)
            kind, enum = self._es_kind_of_type(expr.target)
            return (expr.target, kind, enum, None)
        if isinstance(expr, A.Index):
            bt, _bk, _be, _bs = self._es_expr(expr.base)
            self._es_expr(expr.index)
            # Array elements widen to TOP (ES-C4); the element type
            # comes from the array type string when known.
            if bt.startswith("[") and bt.endswith("]"):
                et = bt[1:-1]
                kind, enum = self._es_kind_of_type(et)
                return (et, kind, enum, None)
            return ("?", "other", "", None)
        if isinstance(expr, A.TupleIndex):
            self._es_expr(expr.base)
            return ("?", "other", "", None)
        if isinstance(expr, (A.ArrayLit, A.TupleLit)):
            for e in expr.elems:
                self._es_expr(e)
            return ("?", "other", "", None)
        if isinstance(expr, A.RangeLit):
            self._es_expr(expr.start)
            self._es_expr(expr.end)
            return ("?", "other", "", None)
        # IntLit, FloatLit, StrLit, BoolLit (and anything else): a
        # value, never an enum/Result.
        return ("?", "other", "", None)

    def _es_operator(self, expr):
        # #109: the operator method is a callee.
        if isinstance(expr, A.BinOp):
            self._es_expr(expr.left)
            self._es_expr(expr.right)
        else:
            self._es_expr(expr.expr)
        resolved = getattr(expr, "resolved", None)
        if not resolved:
            return ("?", "other", "", None)
        self._es_callees.add(resolved)
        if isinstance(expr, A.UnaryOp):
            return ("?", "other", "", None)
        fn = self.funcs.get(resolved)
        if fn is None or expr.op in ("==", "!=", "<", "<=", ">", ">="):
            return ("?", "other", "", None)
        kind, enum = self._es_kind_of_type(fn.ret)
        if kind == "result":
            return (fn.ret, "result", enum,
                    self._es_summary_members(resolved, "error"))
        if kind == "enum":
            return (fn.ret, "enum", enum,
                    self._es_summary_members(resolved, "value"))
        return (fn.ret, "other", "", None)

    def _es_fails_of_type(self, t):
        """Error-set members of a callback fn type: the
        declared fails row, TOP (None) when undeclared, or
        the abstract sentinel {row:R} for a row variable."""
        if not t or not is_fn_type(t):
            return None
        row_var = fn_row_var(t)
        if row_var:
            return frozenset([f"row:{row_var}"])
        _needs, fails = fn_row(t)
        if fails is None or fails == ["*"]:
            return None
        return frozenset(fails)

    def _es_callback_fails(self, expr, arg_tuple=None):
        """Fails row of a callback argument expression."""
        if isinstance(expr, A.NamedArg):
            expr = expr.expr
        if arg_tuple is not None and is_fn_type(arg_tuple[0]):
            return self._es_fails_of_type(arg_tuple[0])
        if isinstance(expr, A.Var):
            v = self._es_lookup(expr.name)
            if v is not None:
                return self._es_fails_of_type(v[0])
            fn = self._es_fn_table.get(expr.name)
            if fn is not None:
                declared = getattr(fn, "fails", None)
                return (frozenset(declared)
                        if declared is not None else None)
            return None
        if isinstance(expr, A.Lambda):
            declared = getattr(expr, "fails", None)
            return (frozenset(declared)
                    if declared is not None else None)
        if isinstance(expr, A.FieldAccess) and arg_tuple is not None:
            return None
        return None

    def _es_row_substitute(self, members, fn, call, arg_tuples):
        """Bind a row-polymorphic callee's abstract fails
        sentinel to the callback argument's fails row:
        summary {Io, row:R} called with a fails {Parse}
        callback contributes {Io, Parse}; an abstract
        callback (row S) contributes {row:S}; an
        undeclared callback widens to TOP."""
        row_var = getattr(fn, "row_var", None)
        if not row_var or members is None:
            return members
        sentinel = f"row:{row_var}"
        if sentinel not in members:
            return members
        out = set(members) - {sentinel}
        unwrapped = [a.expr if isinstance(a, A.NamedArg) else a
                     for a in call.args]
        by_id = {id(a): t for a, t in zip(unwrapped, arg_tuples)}
        for carrier in row_carrier_args(
                fn.params, row_var, call.args):
            cb = self._es_callback_fails(
                carrier, by_id.get(id(carrier)))
            if cb is None:
                return None
            out |= cb
        return frozenset(out)

    def _es_call(self, call):
        # Variant construction first (mirrors check_call order).
        if call.name in self.enum_variants:
            for a in call.args:
                self._es_expr(a)
            e = self.enum_variants[call.name]
            return (e, "enum", e, frozenset([call.name]))
        if call.name == "try_call":
            # Result<R, str> — E is str, never set-bearing. Walk only
            # the value args (arg 0 is a bare fn name).
            for a in call.args[1:]:
                self._es_expr(a)
            return ("?", "other", "", None)
        fn = self._es_fn_table.get(call.name)
        if fn is not None:
            # Direct call to a known function (a same-named function
            # wins over a same-named local, as in check_call).
            arg_tuples = [self._es_expr(a) for a in call.args]
            self._es_callees.add(call.name)
            ret = fn.ret
            kind, enum = self._es_kind_of_type(ret)
            if kind == "result":
                members = self._es_summary_members(
                    call.name, "error")
                # A generic template has no summary (TOP);
                # its concrete spec is what call.name names
                # after checking, so this only widens for a
                # genuinely unknown callee.
                members = self._es_row_substitute(
                    members, fn, call, arg_tuples)
                return (ret, "result", enum, members)
            if kind == "enum":
                return (ret, "enum", enum, self._es_summary_members(call.name, "value"))
            return (ret, "other", "", None)
        lv = self._es_lookup(call.name)
        if lv is not None and is_fn_type(lv[0]):
            # Indirect call through a fn-typed variable (FN-C2): the
            # callee is unknown at the call site — TOP (ES-C4).
            for a in call.args:
                self._es_expr(a)
            parts = fn_parts(lv[0])
            ret = parts[1] if parts else "?"
            kind, enum = self._es_kind_of_type(ret)
            # A declared fails row on the callback type is
            # the exact error set; undeclared stays TOP; a
            # row variable contributes its abstract sentinel.
            members = self._es_fails_of_type(lv[0])
            return (ret, kind, enum, members)
        # Builtins (and anything unknown): never enum/Result-typed in
        # a set-bearing way. Walk args for `?`s.
        for a in call.args:
            self._es_expr(a)
        return ("?", "other", "", None)

    def _es_structlit(self, node):
        tuples = {}
        for fname, fexpr in node.fields:
            tuples[fname] = self._es_expr(fexpr)
        ct = node.concrete_type or node.name
        rp = self._es_result_parts(ct)
        if rp is None:
            return ("?", "other", "", None)
        _T, E = rp
        if self._es_enum_base(E) is None:
            return (ct, "other", "", None)
        field_nodes = dict(node.fields)
        ok_node = field_nodes.get("ok")
        if isinstance(ok_node, A.BoolLit) and ok_node.value is True:
            # Definitely an Ok: the dummy error value can never be
            # produced as an error, so this literal contributes nothing.
            return (ct, "result", E, frozenset())
        err_t = tuples.get("error")
        if err_t is None:
            return (ct, "result", E, None)
        _t, kind, enum, members = err_t
        if kind == "enum" and enum == E:
            return (ct, "result", E, members)
        # The error value is not an enum value the walker can track
        # (struct field, computed expr, ...): TOP (ES-C4).
        return (ct, "result", E, None)

    def _es_fieldaccess(self, node):
        bt, bk, be, bs = self._es_expr(node.base)
        if bk == "result" and node.field == "error":
            return (be, "enum", be, bs)
        if bk == "result":
            # .value / .ok: the Ok payload / flag — not a tracked set.
            return ("?", "other", "", None)
        if bk == "other" and bt:
            # A struct field read: look up the field's type. A Result /
            # enum field widens to TOP (ES-C4: values flowing through
            # struct fields are untracked).
            fields = self.struct_fields_for(bt)
            if fields is not None and node.field in fields:
                ft = fields[node.field]
                kind, enum = self._es_kind_of_type(ft)
                if kind != "other":
                    return (ft, kind, enum, None)
        return ("?", "other", "", None)

    def _es_methodcall(self, node):
        from .traits import mangle
        bt, _bk, _be, _bs = self._es_expr(node.base)
        for a in node.args:
            self._es_expr(a)
        # Direct fn-field call: the stamped fn type's
        # fails row is the summary, like an indirect call.
        ft = getattr(node, "fn_type", None)
        if ft:
            parts = fn_parts(ft)
            ret = parts[1] if parts else "?"
            kind, enum = self._es_kind_of_type(ret)
            members = self._es_fails_of_type(ft)
            return (ret, kind, enum, members)
        # Top-500 #108: the checker stamped the resolved
        # callee (real or extension); its summary is the
        # one that flows here.
        resolved = getattr(node, "resolved", None)
        if resolved:
            fn = self.funcs.get(resolved)
            if fn is None:
                return ("?", "other", "", None)
            ret = fn.ret
            mangled = resolved
            self._es_callees.add(mangled)
            kind, enum = self._es_kind_of_type(ret)
            if kind == "result":
                return (ret, "result", enum, self._es_summary_members(mangled, "error"))
            if kind == "enum":
                return (ret, "enum", enum, self._es_summary_members(mangled, "value"))
            return (ret, "other", "", None)
        if not bt or "<" in bt or bt not in self.method_types:
            return ("?", "other", "", None)
        methods = self.method_types[bt]
        if node.method not in methods:
            return ("?", "other", "", None)
        _params, ret = methods[node.method][0][:2]
        mangled = methods[node.method][0][2] or mangle(bt, node.method)
        self._es_callees.add(mangled)
        kind, enum = self._es_kind_of_type(ret)
        if kind == "result":
            return (ret, "result", enum, self._es_summary_members(mangled, "error"))
        if kind == "enum":
            return (ret, "enum", enum, self._es_summary_members(mangled, "value"))
        return (ret, "other", "", None)

    def _es_indirectcall(self, node):
        # The callee is a computed fn value: unknown at the call site
        # — TOP (ES-C4). The return type comes from the checker's
        # stamped fn type when known.
        ft = node.fn_type or "?"
        ct, _ck, _ce, _cs = self._es_expr(node.callee)
        for a in node.args:
            self._es_expr(a)
        if ft == "?":
            ft = ct
        parts = fn_parts(ft) if ft and ft != "?" else None
        ret = parts[1] if parts else "?"
        kind, enum = self._es_kind_of_type(ret)
        members = self._es_fails_of_type(ft) if ft else None
        return (ret, kind, enum, members)

    def _es_walk_block(self, block):
        self._es_scopes.append({})
        for stmt in block.stmts:
            self._es_walk_stmt(stmt)
        self._es_scopes.pop()

    def _es_branch_merge(self, before, afters):
        """Merge locals after a branch: `before` is the snapshot stack
        (list of dicts), `afters` the end-stacks, one per arm. Each name
        present before the branch ends with the union of its set across
        the arms (sets only grow, ES-C3); names declared inside an arm
        disappear."""
        merged = [dict(d) for d in before]
        for i, scope in enumerate(before):
            for name, val in scope.items():
                acc = val
                for after in afters:
                    if i < len(after) and name in after[i]:
                        other = after[i][name]
                        if acc[1] == other[1] and acc[1] in ("result", "enum"):
                            m1, m2 = acc[3], other[3]
                            acc = (acc[0], acc[1], acc[2] or other[2],
                                   (m1 | m2) if (m1 is not None and m2 is not None) else None)
                merged[i][name] = acc
        self._es_scopes = merged

    def _es_match_payload_type(self, enum_base, pat):
        """Payload type of a match arm's binding, with the scrutinee's
        concrete type args substituted when known; None when the
        variant has no payload or the enum is unknown."""
        if not enum_base or enum_base not in self.enum_payloads:
            return None
        pt = self.enum_payloads[enum_base].get(pat)
        if pt is None:
            return None
        return pt

    def _es_walk_stmt(self, stmt):
        if isinstance(stmt, A.Block):
            self._es_walk_block(stmt)
            return
        if isinstance(stmt, A.Let):
            t = self._es_expr(stmt.expr)
            self._es_scopes[-1][stmt.name] = self._es_local_for_ann(stmt.ann, t)
            return
        if isinstance(stmt, A.Assign):
            t = self._es_expr(stmt.expr)
            self._es_assign_union(stmt.name, t)
            return
        if isinstance(stmt, A.IndexAssign):
            self._es_expr(stmt.base)
            self._es_expr(stmt.expr)
            return
        if isinstance(stmt, A.FieldAssign):
            self._es_expr(stmt.target)
            self._es_expr(stmt.expr)
            return
        if isinstance(stmt, A.Return):
            if stmt.expr is not None:
                self._es_acc_add_return(self._es_expr(stmt.expr))
            return
        if isinstance(stmt, A.If):
            self._es_expr(stmt.cond)
            before = [dict(d) for d in self._es_scopes]
            self._es_scopes = [dict(d) for d in before]
            self._es_walk_block(stmt.then)
            then_end = self._es_scopes
            self._es_scopes = [dict(d) for d in before]
            if stmt.els is not None:
                self._es_walk_block(stmt.els)
                else_end = self._es_scopes
            else:
                else_end = [dict(d) for d in before]
            self._es_branch_merge(before, [then_end, else_end])
            return
        if isinstance(stmt, A.While):
            self._es_expr(stmt.cond)
            before = [dict(d) for d in self._es_scopes]
            self._es_scopes = [dict(d) for d in before]
            self._es_walk_block(stmt.body)
            self._es_branch_merge(before, [self._es_scopes])
            return
        if isinstance(stmt, A.For):
            it, _ik, _ie, _im = self._es_expr(stmt.expr)
            if it.startswith("[") and it.endswith("]"):
                et = it[1:-1]
            else:
                et = "?"
            kind, enum = self._es_kind_of_type(et)
            before = [dict(d) for d in self._es_scopes]
            self._es_scopes = [dict(d) for d in before]
            # The loop variable comes from an array element: TOP (ES-C4).
            self._es_scopes.append({stmt.name: (et, kind, enum, None)})
            self._es_walk_block(stmt.body)
            self._es_scopes.pop()
            self._es_branch_merge(before, [self._es_scopes])
            return
        if isinstance(stmt, A.Match):
            st, _sk, se, sm = self._es_expr(stmt.expr)
            rec = self._pending_matches.get(id(stmt))
            if self._es_verdicts and rec is not None:
                _fn_name, base, seen, has_wildcard = rec
                enum = se or base
                if sm is None:
                    variants = set(self.enums.get(enum, []))
                else:
                    variants = set(sm)
                if not has_wildcard:
                    missing = sorted(variants - set(seen))
                    if missing:
                        raise ForgeError(
                            f"match is not exhaustive; missing: {', '.join(missing)}",
                            stmt.line, stmt.col)
            before = [dict(d) for d in self._es_scopes]
            afters = []
            for (pat, body) in stmt.arms:
                self._es_scopes = [dict(d) for d in before]
                if pat.kind == "variant" and pat.binding:
                    # The binding is the payload of the matched variant;
                    # its set is untracked (TOP) — the scrutinee's set
                    # says which VARIANTS occur, not what payloads they
                    # carry. Its type comes from the enum payload table
                    # (generic enums: substitute the scrutinee's type
                    # args when known).
                    pt = self._es_match_payload_type(se or (rec[1] if rec else ""), pat.value)
                    if pt is not None and st:
                        g = parse_generic(st)
                        base = self._es_enum_base(st)
                        if g is not None and base:
                            params = self.enum_params.get(base, [])
                            if len(params) == len(g[1]):
                                pt = substitute_type(pt, dict(zip(params, g[1], strict=True)))
                    kind, enum = self._es_kind_of_type(pt) if pt else ("other", "")
                    self._es_scopes.append({pat.binding: (pt or "?", kind, enum, None)})
                    self._es_walk_block(body)
                    self._es_scopes.pop()
                elif pat.kind == "struct":
                    # Struct-pattern field bindings (#69): in scope
                    # with the fields' (substituted) types.
                    fields = self.struct_fields_for(st) or {}
                    scope = {}
                    for fname, fp in (pat.fields or []):
                        if fp.kind == "binding" and fname in fields:
                            ft = fields[fname]
                            kind, enum = self._es_kind_of_type(ft)
                            scope[fp.value] = (ft, kind, enum, None)
                    if scope:
                        self._es_scopes.append(scope)
                    self._es_walk_block(body)
                    if scope:
                        self._es_scopes.pop()
                else:
                    self._es_walk_block(body)
                afters.append(self._es_scopes)
            self._es_branch_merge(before, afters)
            return
        if isinstance(stmt, A.Spawn):
            # Only the call's arguments are evaluated in the enclosing
            # function; the callee's own `?`s belong to the spawned task.
            for a in stmt.call.args:
                self._es_expr(a)
            return
        if isinstance(stmt, A.Scope):
            self._es_walk_block(stmt.body)
            return
        if isinstance(stmt, A.Defer):
            # The deferred call's result is discarded; its arguments'
            # `?`s are evaluated in the enclosing function.
            self._es_expr(stmt.call)
            return
        if isinstance(stmt, A.ExprStmt):
            self._es_expr(stmt.expr)
            return
        # Break / Continue: nothing to track.
        return

    def _es_walk_fn(self, fn, verdicts):
        """Walk one concrete function body. Returns (err_set, val_set,
        callees): the accumulated summaries (or None when the return
        type is not set-bearing) and the callee names encountered.
        `verdicts` issues deferred match verdicts (final walk only)."""
        ret = fn.ret
        rp = self._es_result_parts(ret)
        if rp is not None and self._es_enum_base(rp[1]) is not None:
            self._es_acc_err = (rp[1], frozenset())
            self._es_acc_val = None
        elif self._es_enum_base(ret) is not None:
            self._es_acc_err = None
            self._es_acc_val = (ret, frozenset())
        else:
            self._es_acc_err = None
            self._es_acc_val = None
        self._es_scopes = [{}]
        self._es_callees = set()
        self._es_verdicts = verdicts
        self._es_fn = fn
        for (pn, pt) in fn.params:
            # Params are untracked sources: TOP of their enum (ES-C3).
            self._es_scopes[0][pn] = self._es_local_for_ann(
                pt, ("?", "other", "", None))
        if fn.body is not None:
            self._es_walk_block(fn.body)
        err = self._es_acc_err
        val = self._es_acc_val
        callees = self._es_callees
        self._es_scopes = [{}]
        self._es_callees = set()
        self._es_verdicts = False
        return err, val, callees

    def _infer_error_sets(self):
        """Second pass (ES-C6): worklist fixpoint over the call graph,
        then the deferred match verdicts (ES-C5) and the dump flag."""
        from collections import deque
        self._es_fn_table = {fn.name: fn for fn in self.program.funcs}
        walkable = []
        for fn in self.program.funcs:
            if fn.body is None or fn.is_extern:
                continue
            if getattr(fn, "type_params", None):
                continue  # generic template: checked only on instantiation
            walkable.append(fn)
        self.error_sets = {}
        self.value_sets = {}
        self._es_callees_by_fn = {}
        callers = {}  # callee name -> set of caller names
        worklist = deque([fn.name for fn in walkable])
        in_worklist = set(worklist)
        steps = 0
        bound_hit = False
        while worklist:
            name = worklist.popleft()
            in_worklist.discard(name)
            steps += 1
            if steps > 10000:
                bound_hit = True
                break
            fn = self._es_fn_table[name]
            err, val, callees = self._es_walk_fn(fn, verdicts=False)
            self._es_callees_by_fn.setdefault(name, set()).update(callees)
            for callee in callees:
                callers.setdefault(callee, set()).add(name)
            grew = False
            if err is not None:
                old = self.error_sets.get(name)
                old_members = old[1] if old is not None else frozenset()
                if err[1] != old_members:
                    grew = True
                self.error_sets[name] = err
            if val is not None:
                old = self.value_sets.get(name)
                old_members = old[1] if old is not None else frozenset()
                if val[1] != old_members:
                    grew = True
                self.value_sets[name] = val
            if grew:
                for caller in callers.get(name, ()):
                    if caller not in in_worklist:
                        worklist.append(caller)
                        in_worklist.add(caller)
        if bound_hit:
            # Widen every not-yet-stable summary to TOP (sound, ES-C4).
            self._es_bound_hit = True
            for fn in walkable:
                if fn.name in self.error_sets:
                    enum, _m = self.error_sets[fn.name]
                    self.error_sets[fn.name] = (enum, None)
                if fn.name in self.value_sets:
                    enum, _m = self.value_sets[fn.name]
                    self.value_sets[fn.name] = (enum, None)
        # Final verdict walk (ES-C5): re-walk every function holding a
        # deferred match, with final summaries, issuing verdicts.
        pending_fns = {rec[0] for rec in self._pending_matches.values() if rec[0]}
        for fn in walkable:
            if fn.name in pending_fns:
                self._es_walk_fn(fn, verdicts=True)
        self._check_fails_clauses(walkable)
        self._check_lambda_fails(walkable)
        if self.dump_error_sets:
            self._es_dump()

    def _fails_witness_chain(self, start, variant):
        """Caller chain from `start` down to a function whose
        own body can produce `variant` (no callee summary
        contains it), following callee summaries that contain
        the variant. Callees are visited in name order so the
        Python and hosted checkers print the same chain."""
        def contains(name):
            entry = self.error_sets.get(name)
            if entry is None:
                # A callee with no error summary (extern /
                # generic / unknown) widens to TOP.
                fn = self._es_fn_table.get(name)
                return fn is None or fn.is_extern or fn.body is None \
                    or bool(getattr(fn, "type_params", None))
            if entry[1] is None or variant in entry[1]:
                return True
            # A row-polymorphic callee's abstract sentinel:
            # the variant may be bound through its callback.
            fn = self._es_fn_table.get(name)
            row_var = getattr(fn, "row_var", None) if fn else None
            return bool(row_var
                        and f"row:{row_var}" in entry[1])
        chain = [start]
        seen = {start}
        cur = start
        while True:
            nxt = None
            for callee in sorted(self._es_callees_by_fn.get(cur, ())):
                if callee not in seen and contains(callee):
                    nxt = callee
                    break
            if nxt is None:
                return chain
            chain.append(nxt)
            seen.add(nxt)
            cur = nxt

    def _check_fails_clauses(self, walkable):
        """Typed fails: a declared `fails { ... }` set must be
        a superset of the inferred error set. Runs after the
        fixpoint, so a new leaf failure flags every transitive
        caller that declared a set not covering it; the error
        names the first undeclared variant (enum order) and a
        witness caller chain to its origin. Erased at runtime.
        Generic templates are not walkable, so their fails
        clause is checked on each concrete instantiation."""
        for fn in walkable:
            declared = getattr(fn, "fails", None)
            row_var = getattr(fn, "row_var", None)
            if declared is None and not row_var:
                continue
            rp = self._es_result_parts(fn.ret)
            if rp is None and declared is None:
                # Row clause only, non-Result return (map):
                # the abstract fails row has no concrete
                # set to check here; it binds at call sites
                # whose return is set-bearing.
                continue
            if rp is None:
                raise ForgeError(
                    f"fails clause on '{fn.name}' needs a "
                    f"Result<T, E> return type (got '{fn.ret}')",
                    fn.line, fn.col)
            _t, err_t = rp
            base = self._es_enum_base(err_t)
            if base is None and declared is None:
                continue
            if base is None:
                raise ForgeError(
                    f"fails clause on '{fn.name}' needs "
                    f"Result<T, E> with E an enum (got '{fn.ret}')",
                    fn.line, fn.col)
            variants = self.enums.get(base, [])
            for v in declared or []:
                if v not in variants:
                    raise ForgeError(
                        f"fails clause on '{fn.name}' names '{v}', "
                        f"which is not a variant of {base}",
                        fn.line, fn.col)
            declared = declared or []
            entry = self.error_sets.get(fn.name)
            members = entry[1] if entry is not None else None
            if row_var and members is None:
                # TOP summary (e.g. reduce returning its
                # init parameter): the concrete part cannot
                # be separated from the abstract row here.
                # Sound to skip the definition check -- the
                # TOP summary still rejects narrow fails
                # clauses at every call site.
                continue
            inferred = set(variants) if members is None else set(members)
            # The function's own abstract row sentinel is
            # covered by its row clause; a foreign sentinel
            # (another function's row leaking here) is not.
            own = f"row:{row_var}" if row_var else None
            missing = [v for v in variants
                       if v in inferred and v not in declared]
            foreign = sorted(
                m for m in inferred
                if m.startswith("row:") and m != own)
            if foreign and not missing:
                missing = [foreign[0].replace("row:", "row ", 1)]
            if missing:
                chain = self._fails_witness_chain(fn.name, missing[0])
                raise ForgeError(
                    f"fails clause on '{fn.name}' does not declare "
                    f"'{missing[0]}' (inferred error set "
                    f"{self._es_format_set(base, members)} is not "
                    f"covered by fails "
                    f"{{{', '.join(declared)}}}; witness: "
                    f"{' -> '.join(chain)})",
                    fn.line, fn.col)

    def _check_lambda_fails(self, walkable):
        """A lambda `fails { ... }` clause must cover the
        error set inferred from its body (same rule as a
        named function's clause), so a lambda passed to a
        fails-row callback parameter cannot smuggle an
        undeclared variant through the row."""
        lambdas = []

        def scan(node, seen):
            if node is None or isinstance(
                    node, (str, int, float, bool)):
                return
            if id(node) in seen:
                return
            seen.add(id(node))
            if isinstance(node, A.Lambda) and getattr(
                    node, "fails", None) is not None:
                lambdas.append(node)
            if isinstance(node, (list, tuple)):
                for x in node:
                    scan(x, seen)
                return
            if type(node).__module__ == A.__name__:
                for v in vars(node).values():
                    scan(v, seen)

        for fn in walkable:
            scan(fn.body, set())
        for lam in lambdas:
            declared = lam.fails
            rp = self._es_result_parts(lam.ret)
            if rp is None:
                raise ForgeError(
                    "fails clause on lambda needs a "
                    f"Result<T, E> return type (got "
                    f"'{lam.ret}')", lam.line, lam.col)
            _t, err_t = rp
            base = self._es_enum_base(err_t)
            if base is None:
                raise ForgeError(
                    "fails clause on lambda needs "
                    "Result<T, E> with E an enum (got "
                    f"'{lam.ret}')", lam.line, lam.col)
            variants = self.enums.get(base, [])
            for v in declared or []:
                if v not in variants:
                    raise ForgeError(
                        f"fails clause on lambda names '{v}', "
                        f"which is not a variant of {base}",
                        lam.line, lam.col)
            self._es_scopes = [{}]
            for (pn, pt) in lam.params:
                self._es_scopes[0][pn] = \
                    self._es_local_for_ann(
                        pt, ("?", "other", "", None))
            self._es_acc_err = (err_t, frozenset())
            self._es_acc_val = None
            self._es_callees = set()
            self._es_verdicts = False
            self._es_walk_block(lam.body)
            entry = self._es_acc_err
            members = entry[1] if entry is not None else \
                frozenset()
            inferred = (set(variants) if members is None
                        else set(members))
            missing = [v for v in variants
                       if v in inferred
                       and v not in declared]
            self._es_scopes = [{}]
            if missing:
                raise ForgeError(
                    "fails clause on lambda does not "
                    f"declare '{missing[0]}' (inferred error "
                    f"set {self._es_format_set(base, members)}"
                    f" is not covered by fails "
                    f"{{{', '.join(declared)}}})",
                    lam.line, lam.col)

    def _es_format_set(self, enum, members):
        if members is None:
            return "TOP"
        if not members:
            return "{}"
        order = self.enums.get(enum, [])
        names = [v for v in order if v in members]
        names += sorted(
            m.replace("row:", "row ", 1)
            if m.startswith("row:") else m
            for m in members if m not in order)
        return "{" + ", ".join(names) + "}"

    def _es_dump(self):
        """Print inferred sets to stderr (qasida check --dump-error-sets):
        one line per function with a set-bearing return, in program
        order: `fn <name> -> Result<_, E>: {A, B}` or `TOP` or `{}`."""
        import sys
        for fn in self.program.funcs:
            if fn.name in self.error_sets:
                enum, members = self.error_sets[fn.name]
                _T, E = self._es_result_parts(fn.ret)
                sys.stderr.write(
                    f"fn {fn.name} -> Result<_, {E}>: "
                    f"{self._es_format_set(enum, members)}\n")
            elif fn.name in self.value_sets:
                enum, members = self.value_sets[fn.name]
                sys.stderr.write(
                    f"fn {fn.name} -> {fn.ret}: "
                    f"{self._es_format_set(enum, members)}\n")

    # ------------------------------------------------------------------
    # Top-500 #78: tail-call classification (TC-C1–TC-C7).
    #
    # A call is in tail position when it is the last thing its
    # function does before returning (or, for a void fn, before
    # falling off the end). The classifier walks already-checked
    # bodies — after _infer_error_sets, so generic instantiations
    # and method specs are in program.funcs — and records every
    # user call in tail position. It classifies only: it never
    # rewrites anything, and the native codegen shape (DESIGN §3.2)
    # is pinned by the own test's objdump assertion.
    #
    # Tail position (TC-C1): the whole return expression; a void
    # fn's last statement; either branch of an if/else in tail
    # position; a block whose last statement is in tail position;
    # a match arm whose body ends in tail position; a lambda body
    # is its own tail context (its returns are tail calls of the
    # lambda). Loop bodies are NEVER tail position (TC-C2: the
    # loop repeats, so a call there is not the last thing the fn
    # does). Defer bodies are skipped (TC-C3: the defer runs after
    # the call). Calls under `?` (TC-C4), in let/assign/argument/
    # condition/scrutinee position, or inside an operator are NOT
    # tail calls. Builtins and enum-variant constructions are NOT
    # classified (TC-C5: leaf operations, not the recursive step).
    # MethodCall positions are classified (TC-C6) but the v1
    # guarantee does not cover them (the Q-14 copy wrap runs
    # after the call). Dump format (TC-C7): one line per tail
    # call, in program order: `tail call: fn <fn> <line>:<col>
    # <callee>` — no file (avoids the Python-absolute vs
    # hosted-relative path-spelling divergence). IndirectCall
    # prints `<indirect>`.
    def _tc_is_user_call(self, expr):
        return (expr.name not in BUILTINS
                and expr.name not in self.enum_variants)

    def _tc_walk_expr(self, expr, tail, fn_name):
        if isinstance(expr, A.Call):
            if tail and self._tc_is_user_call(expr):
                self.tail_calls.append(
                    (fn_name, expr.line, expr.col, expr.name))
            for arg in expr.args:
                self._tc_walk_expr(arg, False, fn_name)
        elif isinstance(expr, A.IndirectCall):
            if tail:
                self.tail_calls.append(
                    (fn_name, expr.line, expr.col, "<indirect>"))
            self._tc_walk_expr(expr.callee, False, fn_name)
            for arg in expr.args:
                self._tc_walk_expr(arg, False, fn_name)
        elif isinstance(expr, A.MethodCall):
            if tail:
                self.tail_calls.append(
                    (fn_name, expr.line, expr.col, expr.method))
            self._tc_walk_expr(expr.base, False, fn_name)
            for arg in expr.args:
                self._tc_walk_expr(arg, False, fn_name)
        elif isinstance(expr, A.Lambda):
            self._tc_walk_stmts(expr.body.stmts, True, fn_name)
        elif isinstance(expr, A.Try):
            self._tc_walk_expr(expr.expr, False, fn_name)
        elif isinstance(expr, (A.BinOp, A.UnaryOp)):
            self._tc_walk_operator(expr, tail, fn_name)
        elif isinstance(expr, A.Index):
            self._tc_walk_expr(expr.base, False, fn_name)
            self._tc_walk_expr(expr.index, False, fn_name)
        elif isinstance(expr, (A.TupleIndex, A.FieldAccess)):
            self._tc_walk_expr(expr.base, False, fn_name)
        elif isinstance(expr, A.Cast):
            self._tc_walk_expr(expr.expr, False, fn_name)
        elif isinstance(expr, A.StructLit):
            for _field, value in expr.fields:
                self._tc_walk_expr(value, False, fn_name)
        elif isinstance(expr, (A.ArrayLit, A.TupleLit)):
            for item in expr.elems:
                self._tc_walk_expr(item, False, fn_name)
        elif isinstance(expr, A.RangeLit):
            self._tc_walk_expr(expr.start, False, fn_name)
            self._tc_walk_expr(expr.end, False, fn_name)
        # Var / literals / enum-variant names: leaves, nothing to walk.

    def _tc_walk_operator(self, expr, tail, fn_name):
        # Top-500 #109: a resolved operator in tail position
        # is a tail call to its method.
        if tail and getattr(expr, "resolved", None):
            self.tail_calls.append(
                (fn_name, expr.line, expr.col, expr.resolved))
        if isinstance(expr, A.BinOp):
            self._tc_walk_expr(expr.left, False, fn_name)
            self._tc_walk_expr(expr.right, False, fn_name)
        else:
            self._tc_walk_expr(expr.expr, False, fn_name)

    def _tc_walk_stmts(self, stmts, tail_ctx, fn_name):
        for i, stmt in enumerate(stmts):
            last = (i == len(stmts) - 1)
            if isinstance(stmt, A.Return):
                if stmt.expr is not None:
                    self._tc_walk_expr(stmt.expr, True, fn_name)
            elif isinstance(stmt, A.ExprStmt):
                self._tc_walk_expr(stmt.expr, tail_ctx and last, fn_name)
            elif isinstance(stmt, A.If):
                self._tc_walk_expr(stmt.cond, False, fn_name)
                self._tc_walk_stmts(stmt.then.stmts, tail_ctx and last,
                                    fn_name)
                if stmt.els is not None:
                    self._tc_walk_stmts(stmt.els.stmts, tail_ctx and last,
                                        fn_name)
            elif isinstance(stmt, A.While):
                self._tc_walk_expr(stmt.cond, False, fn_name)
                self._tc_walk_stmts(stmt.body.stmts, False, fn_name)
            elif isinstance(stmt, A.For):
                self._tc_walk_expr(stmt.expr, False, fn_name)
                self._tc_walk_stmts(stmt.body.stmts, False, fn_name)
            elif isinstance(stmt, A.Match):
                self._tc_walk_expr(stmt.expr, False, fn_name)
                for _pat, arm_body in stmt.arms:
                    self._tc_walk_stmts(arm_body.stmts, tail_ctx and last,
                                        fn_name)
            elif isinstance(stmt, A.Block):
                self._tc_walk_stmts(stmt.stmts, tail_ctx and last, fn_name)
            elif isinstance(stmt, A.Scope):
                self._tc_walk_stmts(stmt.body.stmts, False, fn_name)
            elif isinstance(stmt, (A.Let, A.Assign)):
                self._tc_walk_expr(stmt.expr, False, fn_name)
            elif isinstance(stmt, A.IndexAssign):
                self._tc_walk_expr(stmt.base, False, fn_name)
                self._tc_walk_expr(stmt.expr, False, fn_name)
            elif isinstance(stmt, A.FieldAssign):
                self._tc_walk_expr(stmt.target, False, fn_name)
                self._tc_walk_expr(stmt.expr, False, fn_name)
            elif isinstance(stmt, (A.Spawn, A.Defer)):
                self._tc_walk_expr(stmt.call, False, fn_name)
            # Break / Continue: nothing to walk. NestedFn / ComptimeIf /
            # Yield / NamedExpr are resolved during checking and are
            # gone by the time this pass runs.

    def _analyze_tail_calls(self):
        """Walk every walkable function (the _infer_error_sets
        filter: body present, not extern, not a generic template)
        and record its tail calls in program order; print them to
        stderr when the dump flag is set."""
        self.tail_calls = []
        for fn in self.program.funcs:
            if fn.body is None or fn.is_extern:
                continue
            if getattr(fn, "type_params", None):
                continue  # generic template: checked only on instantiation
            self._tc_walk_stmts(fn.body.stmts, True, fn.name)
        if self.dump_tail_calls:
            import sys
            for fn_name, line, col, callee in self.tail_calls:
                sys.stderr.write(
                    f"tail call: fn {fn_name} {line}:{col} {callee}\n")

    def instantiate_func(self, fn, bindings, call_line, call_col):
        """Check a concrete copy of a generic function; return it."""
        key = (fn.name, tuple(bindings[p] for p in (fn.type_params or [])))
        if key in self.func_instantiations:
            return self.func_instantiations[key]
        if key in self._instantiating:
            # Recursive call with the same instantiation: the copy is
            # being checked; its return type is already known.
            return None
        joiner = "__inst__" if fn.name.startswith((OVL_PREFIX, EXT_PREFIX)) else "_"
        mangled = fn.name + joiner + "_".join(mangle_type(bindings[p]) for p in (fn.type_params or []))
        spec = copy.deepcopy(fn)
        # The generic body was checked abstractly, where a
        # plain [T]/struct param binds readonly and direct
        # writes reject. The concrete copy binds params
        # plain: re-deepening would reject sound generic
        # bodies (copy_arr<T> pushing T elements) whose
        # call-site unify already keeps a readonly argument
        # readonly in the result type.
        spec._generic_instantiation = True
        spec._deepen_params = {
            n for n, t in fn.params
            if not contains_type_param(t, fn.type_params or [])}
        spec.name = mangled
        spec.overload_name = None
        spec.contract_origin = fn.name
        spec.type_params = []
        spec.params = [(n, substitute_type(t, bindings)) for n, t in fn.params]
        spec.ret = substitute_type(fn.ret, bindings)
        self._substitute_let_ann(spec.body, bindings)
        self.func_instantiations[key] = spec
        self._instantiating.add(key)
        try:
            self.check_func(spec)
        finally:
            self._instantiating.discard(key)
        return spec

    def _substitute_let_ann(self, block, bindings):
        for stmt in block.stmts:
            if isinstance(stmt, A.Let) and stmt.ann:
                stmt.ann = substitute_type(stmt.ann, bindings)
            elif isinstance(stmt, A.Block):
                self._substitute_let_ann(stmt, bindings)
            elif isinstance(stmt, A.Scope):
                self._substitute_let_ann(stmt.body, bindings)
            elif isinstance(stmt, A.If):
                self._substitute_let_ann(stmt.then, bindings)
                if stmt.els is not None:
                    self._substitute_let_ann(stmt.els, bindings)
            elif isinstance(stmt, (A.While, A.For)):
                self._substitute_let_ann(stmt.body, bindings)
            elif isinstance(stmt, A.Match):
                for _pat, body in stmt.arms:
                    self._substitute_let_ann(body, bindings)
        # Lambda param/return types (Top-500 #101, CL-C7): a lambda
        # inside a generic function may mention type parameters;
        # substitute them before the body is checked (the generic
        # walk reaches lambdas nested in any expression).
        def walk(node):
            if isinstance(node, A.Lambda):
                node.params = [(n, substitute_type(t, bindings))
                               for n, t in node.params]
                node.ret = substitute_type(node.ret, bindings)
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
        walk(block)

    # ------------------------------------------------------------------
    # Contracts v1.
    # ------------------------------------------------------------------

    def _reject_contracts_on_generators(self):
        """Named error for contracts on a generator function: the
        desugar would have to decide whether the clause binds the
        constructor or each step, so v1 rejects it outright."""
        for fn in self.program.funcs:
            if (fn.ret or "").startswith("Generator<"):
                if getattr(fn, "requires", None) is not None or \
                        getattr(fn, "ensures", None) is not None:
                    raise ForgeError(
                        "contracts are not supported on generator "
                        "functions in v1",
                        fn.line, fn.col)
                if getattr(fn, "effect", None) is not None:
                    raise ForgeError(
                        "effect clauses are not supported on "
                        "generator functions in v1",
                        fn.line, fn.col)
                if getattr(fn, "assurance", None) is not None:
                    raise ForgeError(
                        "assurance clauses are not supported on "
                        "generator functions in v1",
                        fn.line, fn.col)
                if getattr(fn, "capabilities", None) is not None:
                    raise ForgeError(
                        "capabilities clauses are not supported "
                        "on generator functions in v1",
                        fn.line, fn.col)

    def _reject_opaques_on_backend(self):
        """big32 and WASM do not support opaque types in v1; reject them
        before freestanding body checks can mask the named error."""
        if self.target.target not in ("big32", "wasm"):
            return
        from .opaques import find_opaques
        opaques = find_opaques(self.program)
        if opaques:
            raise ForgeError(
                f"{self.target.target}: opaque types are not supported in v1 "
                f"(found {opaques[0]})")

    def _reject_readonly_on_backend(self):
        """big32 and WASM do not support readonly views in v1;
        reject them before freestanding body checks can mask
        the named error (the heap gate would otherwise report
        the array literal first)."""
        if self.target.target not in ("big32", "wasm"):
            return
        from .readonly import find_readonly
        readonly = find_readonly(self.program)
        if readonly:
            raise ForgeError(
                f"{self.target.target}: readonly views are not "
                f"supported in v1 (found {readonly[0]})")

    def _reject_sized_on_backend(self):
        """big32 and WASM do not support sized arrays in v1;
        reject them before freestanding body checks can mask
        the named error (the heap gate would otherwise report
        the array literal first, since a sized literal is
        heap-backed on native). Same message as the codegen
        gates, which stay as the backstop."""
        if self.target.target not in ("big32", "wasm"):
            return
        from .sizedarrays import find_sized
        sized = find_sized(self.program)
        if sized:
            raise ForgeError(
                f"{self.target.target}: sized arrays are not "
                f"supported in v1 (found {sized[0]})")

    def _reject_contracts_on_backend(self):
        """big32/WASM/CUDA have no contract runtime in v1: a
        contracted function reachable from main is a named
        rejection, never a silently dropped clause. An unused
        contracted stdlib function does not break the backend.
        Invariants v1: same rule for an invariant struct
        referenced (literal or type mention, closed over struct
        field types) from a reachable function."""
        if self.target.target not in ("big32", "wasm", "cuda"):
            return
        contracted = {fn.name for fn in self.program.funcs
                      if getattr(fn, "requires", None) is not None
                      or getattr(fn, "ensures", None) is not None}
        inv_structs = [sd for sd in
                       (getattr(self.program, "structs", None) or [])
                       if getattr(sd, "invariant", None) is not None]
        if not contracted and not inv_structs:
            return
        # Reachability from main over direct calls, spawn,
        # try_call callees and bare fn-value names. A method
        # call reaches every same-named method (over-approx:
        # the receiver type is not tracked here).
        seen = set()
        work = ["main"] if "main" in self.funcs else list(self.funcs)
        while work:
            name = work.pop()
            if name in seen:
                continue
            seen.add(name)
            fn = self.funcs.get(name)
            if fn is None or fn.body is None:
                continue
            stack = [fn.body]
            while stack:
                node = stack.pop()
                if isinstance(node, A.Call):
                    if node.name == "try_call" and node.args and \
                            isinstance(node.args[0], A.Var):
                        work.append(node.args[0].name)
                    else:
                        work.append(node.name)
                elif isinstance(node, A.Var) and node.name in self.funcs:
                    work.append(node.name)
                elif isinstance(node, A.MethodCall):
                    suffix = "__" + node.method
                    for fname in self.funcs:
                        if fname.endswith(suffix):
                            work.append(fname)
                if isinstance(node, (list, tuple)):
                    stack.extend(node)
                elif hasattr(node, "__dict__"):
                    for v in vars(node).values():
                        if isinstance(v, (list, tuple)) \
                                or hasattr(v, "__dict__"):
                            stack.append(v)
        for fn in self.program.funcs:
            if fn.name in contracted and fn.name in seen:
                raise ForgeError(
                    f"contracts are not supported on the "
                    f"{self.target.target} backend in v1 "
                    f"(function '{fn.name}' has a contract); "
                    f"use the native backend",
                    fn.line, fn.col)
        if inv_structs:
            referenced = set()
            for fn in self.program.funcs:
                if fn.name not in seen:
                    continue
                for _pn, pt in fn.params:
                    referenced |= _type_tokens(pt)
                referenced |= _type_tokens(fn.ret)
                stack = [fn.body]
                while stack:
                    node = stack.pop()
                    if isinstance(node, A.StructLit):
                        referenced.add(node.name)
                    elif isinstance(node, A.Let) and node.ann:
                        referenced |= _type_tokens(node.ann)
                    elif isinstance(node, A.Lambda):
                        for _pn, pt in node.params:
                            referenced |= _type_tokens(pt)
                        referenced |= _type_tokens(node.ret)
                    if isinstance(node, (list, tuple)):
                        stack.extend(node)
                    elif hasattr(node, "__dict__"):
                        for v in vars(node).values():
                            if isinstance(v, (list, tuple)) \
                                    or hasattr(v, "__dict__"):
                                stack.append(v)
            # Close over struct field types: referencing Outer
            # references the invariant Inner it contains.
            changed = True
            while changed:
                changed = False
                for sname in list(referenced):
                    for ftype in self.structs.get(sname, {}).values():
                        for tok in _type_tokens(ftype):
                            if tok not in referenced:
                                referenced.add(tok)
                                changed = True
            for sd in inv_structs:
                if sd.name in referenced:
                    raise ForgeError(
                        f"invariants are not supported on the "
                        f"{self.target.target} backend in v1 "
                        f"(struct '{sd.name}' has an invariant); "
                        f"use the native backend",
                        sd.line, sd.col)

    def _snapshot_safe(self, t, seen=None):
        """Old/new v1: a type whose value copy is a sound entry
        snapshot — scalars, and structs/tuples/enums built only
        from snapshot-safe parts. Arrays, str and anything
        containing them alias mutable/owned state under a
        shallow copy (element mutation through an alias is
        visible), so old() of those is a named rejection."""
        if t in ("int", "float", "bool", "i8", "i16", "i32",
                 "u8", "u16", "u32", "u64"):
            return True
        if seen is None:
            seen = set()
        if t in seen:
            return False
        seen = seen | {t}
        if is_tuple_type(t):
            return all(self._snapshot_safe(e, seen)
                       for e in tuple_elems(t))
        fields = self.struct_fields_for(t)
        if fields is not None:
            return all(self._snapshot_safe(ft, seen)
                       for ft in fields.values())
        info = self.enum_info_for(t)
        if info is not None:
            _base, variants = info
            return all(pt is None or self._snapshot_safe(pt, seen)
                       for _tag, pt in variants.values())
        return False

    def _check_contracts(self, fn):
        """Validate a function's contract clauses: reserved
        names, default-vs-requires, clause types (params and
        result in scope, type parameters allowed so a generic
        template's clauses are checked before instantiation),
        and result misuse in the body. Runs before the generic
        early-return so both compilers reject identically."""
        requires = getattr(fn, "requires", None)
        ensures = getattr(fn, "ensures", None)
        if requires is None and ensures is None:
            return
        if fn.name == "crash_handler":
            raise ForgeError(
                "contracts are not supported on crash_handler "
                "in v1 (the hook signature is fixed)",
                fn.line, fn.col)
        if getattr(fn, "is_extern", False):
            raise ForgeError(
                "contracts are not supported in extern functions in v1",
                fn.line, fn.col)
        for pn, _pt in fn.params:
            if pn == "result":
                raise ForgeError(
                    "'result' cannot be a parameter name in a "
                    "contracted function (it names the return "
                    "value in ensures)",
                    fn.line, fn.col)
            if pn == "__forge_contract_site" and requires is not None:
                raise ForgeError(
                    "'__forge_contract_site' is a reserved "
                    "parameter name in a function with requires",
                    fn.line, fn.col)
        from .contracts import (
            build_subst,
            clause_text,
            counterexample_suffix,
            provably_false,
            result_in_body_error,
        )
        if requires is not None:
            defaults = getattr(fn, "defaults", None)
            if defaults and any(d is not None for d in defaults):
                subst, subst_bool = build_subst(fn.params, defaults)
                if provably_false(requires, subst, subst_bool):
                    raise ForgeError(
                        f"default argument violates requires of "
                        f"'{fn.name}' ({clause_text(requires)})"
                        + counterexample_suffix(
                            requires, [], subst, subst_bool),
                        fn.line, fn.col)
        saved = (self.scopes, self.current_ret, self.current_fn,
                 self.current_file, self.moved, self.moved_fields,
                 self.pinned, self.unresolved)
        try:
            scope = self._param_scope(fn.params,
                                      getattr(fn, "variadic", -1))
            if ensures is not None:
                scope["result"] = (fn.ret, False)
            self.scopes = [scope]
            self.current_ret = fn.ret
            self.current_fn = fn
            self.current_file = getattr(fn, "file", "")
            self.moved = set()
            self.moved_fields = set()
            self.pinned = set()
            self.unresolved = {}
            for clause, kind in ((requires, "requires"),
                                 (ensures, "ensures")):
                if clause is None:
                    continue
                # Old/new v1: check_call reads this to allow
                # old(...) only inside ensures.
                self._contract_clause = kind
                try:
                    t = self.check_expr(clause)
                finally:
                    self._contract_clause = None
                if t != "bool":
                    raise ForgeError(
                        f"{kind} clause of '{fn.name}' must be "
                        f"bool, got {t}",
                        clause.line, clause.col)
        finally:
            (self.scopes, self.current_ret, self.current_fn,
             self.current_file, self.moved, self.moved_fields,
             self.pinned, self.unresolved) = saved
        err = result_in_body_error(fn)
        if err is not None:
            raise ForgeError(err[0], err[1], err[2])

    def _check_param_defaults(self, fn, defaults):
        for (pn, pt), d in zip(fn.params, defaults, strict=True):
            if d is None:
                continue
            # A negative literal parses as unary minus over
            # a literal (`-5` is UnaryOp("-", IntLit(5)));
            # unwrap one minus for the literal check.
            lit = d
            if (isinstance(lit, A.UnaryOp) and lit.op == "-"
                    and isinstance(lit.expr, (A.IntLit, A.FloatLit))):
                lit = lit.expr
            if not isinstance(lit, (A.IntLit, A.FloatLit, A.StrLit, A.BoolLit)):
                raise ForgeError(
                    f"default argument for parameter '{pn}' of "
                    f"'{fn.name}' must be a literal in v1",
                    d.line, d.col)
            lit_type = ("int" if isinstance(lit, A.IntLit) else
                        "float" if isinstance(lit, A.FloatLit) else
                        "str" if isinstance(lit, A.StrLit) else "bool")
            if lit_type != pt and not (lit_type == "int" and pt == "float"):
                raise ForgeError(
                    f"default argument for parameter '{pn}' of "
                    f"'{fn.name}' must be {pt}, got {lit_type}",
                    d.line, d.col)

    def _check_crash_handler(self, fn):
        # Top-500 #60 (stage B): the freestanding crash
        # hook. A top-level fn with this name IS the hook,
        # so its shape is enforced here, in both compilers:
        # exactly (code: int, pc: int) -> void, not generic,
        # not extern, freestanding only (hosted fail()
        # already prints and exits; there is nothing to hook).
        if getattr(fn, "type_params", None):
            raise ForgeError("crash_handler() cannot be generic "
                             "(the hook signature is (int, int) -> void)",
                             fn.line, fn.col)
        if getattr(fn, "is_extern", False):
            raise ForgeError("crash_handler() must be defined in Qasida "
                             "(an extern declaration is not a hook)",
                             fn.line, fn.col)
        if not self.freestanding:
            raise ForgeError("crash_handler() is a freestanding-only hook "
                             "(not in hosted mode)",
                             fn.line, fn.col)
        if (len(fn.params) != 2 or fn.params[0][1] != "int"
                or fn.params[1][1] != "int" or fn.ret != "void"):
            raise ForgeError("crash_handler() must take exactly "
                             "(code: int, pc: int) and return nothing",
                             fn.line, fn.col)

    def _check_row_decl(self, fn):
        """Row-polymorphism declaration shape (v1): at most
        one row parameter, named by the trailing `row R`
        clause, carried by at least one direct callback
        parameter, with no default on a carrier. The
        concrete capabilities/needs/fails clauses union
        with R; each pass checks its concrete part plus
        the abstract row."""
        row_params = list(getattr(fn, "row_params", None) or [])
        row_var = getattr(fn, "row_var", None)
        if len(row_params) > 1:
            raise ForgeError(
                "only one row parameter is supported in v1 "
                "(join callbacks under one row variable)",
                fn.line, fn.col)
        if row_params and row_params[0] in (
                getattr(fn, "type_params", None) or []):
            raise ForgeError(
                f"row parameter '{row_params[0]}' clashes with "
                f"the type parameter of the same name on "
                f"'{fn.name}'",
                fn.line, fn.col)
        if row_var is not None and row_var not in row_params:
            raise ForgeError(
                f"row clause on '{fn.name}' names '{row_var}' "
                f"but the function declares no row parameter "
                f"'{row_var}' (write fn {fn.name}<row "
                f"{row_var}>(...))",
                fn.line, fn.col)
        if row_params and row_var is None:
            raise ForgeError(
                f"row parameter '{row_params[0]}' on "
                f"'{fn.name}' needs a trailing "
                f"`row {row_params[0]}` clause declaring the "
                f"function's row",
                fn.line, fn.col)
        if row_params:
            defaults = getattr(fn, "defaults", None) or []
            carriers = [
                i for i, (_pn, pt) in enumerate(fn.params)
                if fn_row_var(pt) == row_params[0]]
            if not carriers:
                raise ForgeError(
                    f"row parameter '{row_params[0]}' on "
                    f"'{fn.name}' must appear as "
                    f"`row {row_params[0]}` on a callback "
                    f"parameter type (fn(...) -> ... row "
                    f"{row_params[0]})",
                    fn.line, fn.col)
            for i in carriers:
                if i < len(defaults) and defaults[i] is not None:
                    raise ForgeError(
                        f"callback parameter "
                        f"'{fn.params[i][0]}' carrying row "
                        f"{row_params[0]} cannot have a "
                        f"default argument in v1 (the row "
                        f"binds at the call site)",
                        fn.line, fn.col)

    def check_func(self, fn):
        # Save outer state: checking a generic instantiation can happen
        # in the middle of checking another function (a call site), and
        # must not wipe that function's scopes/return type.
        saved = (self.scopes, self.current_ret, self.current_fn, self.current_file, self.current_type_params,
                 getattr(self, "current_row_params", []),
                 self.loop_depth, self.branch_depth, self.moved, self.unresolved,
                 self.moved_fields, self.loop_vars, self.pinned,
                 self._for_iterables, self._lambda_frames, self.label_stack,
                 self._loop_var_entries, self._loop_info,
                 getattr(self, "_in_generic_instantiation", False),
                 getattr(self, "_instantiation_deepen_params", None))
        try:
            if fn.name == "old":
                raise ForgeError("'old' is reserved for ensures "
                                 "snapshots and cannot be a "
                                 "function name in v1",
                                 fn.line, fn.col)
            if fn.name in C_KEYWORDS:
                raise ForgeError(f"'{fn.name}' is a C keyword and cannot be used as a "
                                 f"function name; rename it", fn.line, fn.col)
            self.current_type_params = list(getattr(fn, "type_params", None) or [])
            self.current_row_params = list(
                getattr(fn, "row_params", None) or [])
            self._check_row_decl(fn)
            self._in_generic_instantiation = bool(
                getattr(fn, "_generic_instantiation", False))
            self._instantiation_deepen_params = getattr(
                fn, "_deepen_params", None)
            self.loop_depth = 0
            self.branch_depth = 0
            self.label_stack = []
            self._loop_info = []
            self.moved = set()
            self.moved_fields = set()
            self.pinned = set()
            self.loop_vars = []
            self._loop_var_entries = set()
            self._for_iterables = []
            self._lambda_frames = []
            for pn, pt in fn.params:
                if pn in C_KEYWORDS:
                    raise ForgeError(f"'{pn}' is a C keyword and cannot be used as a "
                                     f"parameter name; rename it", fn.line, fn.col)
                if not self.valid_type(pt, allow_row_var=True) or pt == "void":
                    if fn_row_var(pt) is not None:
                        raise ForgeError(
                            f"row variable '{fn_row_var(pt)}' "
                            f"in parameter type '{pt}' is not "
                            f"declared by '{fn.name}' (write "
                            f"fn {fn.name}<row "
                            f"{fn_row_var(pt)}>(...) with a "
                            f"trailing row {fn_row_var(pt)} "
                            f"clause)", fn.line, fn.col)
                    raise ForgeError(f"parameter type '{pt}' is not a value type", fn.line, fn.col)
            # Top-500 #104: default arguments are literals in v1,
            # and their type must match the parameter (an int
            # literal fits a float parameter, as for call args).
            # Runs before the generic early-return below, so a
            # defaulted param of a type parameter is rejected here
            # too (no literal can match it).
            defaults = getattr(fn, "defaults", None)
            if defaults:
                self._check_param_defaults(fn, defaults)
            # Top-500 #106: a variadic parameter must be the
            # last parameter and may not carry a default. The
            # parser enforces "only one" and both of these at
            # parse time; this is the backstop for
            # programmatically built FuncDefs.
            variadic = getattr(fn, "variadic", -1)
            if variadic >= 0:
                if variadic != len(fn.params) - 1:
                    raise ForgeError(
                        "variadic parameter must be the last parameter",
                        fn.line, fn.col)
                if defaults and defaults[variadic] is not None:
                    raise ForgeError(
                        f"variadic parameter '{fn.params[variadic][0]}' "
                        "cannot have a default argument",
                        fn.line, fn.col)
            if fn.ret != "void" and not self.valid_type(fn.ret):
                raise ForgeError(f"unknown return type '{fn.ret}'"
                                 f"{suggest(fn.ret, list(SCALARS) + list(self.structs) + list(self.enums))}",
                                 fn.line, fn.col)
            self._check_contracts(fn)
            if fn.name == "crash_handler":
                self._check_crash_handler(fn)
            if getattr(fn, "is_extern", False) and any(
                    is_mut_param(pt) for _pn, pt in fn.params):
                raise ForgeError(
                    f"mut parameter is not supported on extern "
                    f"function '{fn.name}' in v1 (the C ABI passes "
                    f"by value; wrap it in a Qasida function)",
                    fn.line, fn.col)
            if getattr(fn, "is_extern", False):
                # No body to check; the C function must exist at link time.
                if self.freestanding:
                    raise ForgeError(f"extern fn '{fn.name}' needs link-time C symbols "
                                     f"(not in freestanding v1)",
                                     fn.line, fn.col)
                return
            if self.current_type_params:
                # Generic template: body is checked only on instantiation,
                # when every type parameter is concrete. Top-500 #107:
                # abstract-arg overload calls are a named v1 limit.
                self._ovl_scan_generic_body(fn)
                return
            self.current_ret = fn.ret
            self.current_fn = fn
            self.current_file = getattr(fn, "file", "")
            self.scopes = [self._param_scope(
                fn.params, getattr(fn, "variadic", -1))]
            self.unresolved = {}
            self.check_block(fn.body)
            if fn.name == "main" and getattr(fn, "ensures", None) is not None:
                # Contracts v1: main's fall-off-the-end return 0
                # has no return site to check ensures at, so a
                # contracted main must return explicitly.
                if not fn.body.stmts or not isinstance(
                        fn.body.stmts[-1], A.Return):
                    raise ForgeError(
                        "main with an ensures clause must end with "
                        "an explicit return in v1",
                        fn.line, fn.col)
            if self.unresolved:
                # An empty array literal no use in this function
                # constrained: inference found no element type.
                let = next(iter(self.unresolved.values()))
                raise ForgeError("cannot infer the element type of an empty array "
                                 "literal; add an annotation, e.g. "
                                 "let x: [int] = []",
                                 let.line, let.col)
            if fn.ret == "never":
                if self._has_return(fn.body):
                    raise ForgeError(f"never function '{fn.name}' cannot return; "
                                     f"its body must diverge instead",
                                     fn.line, fn.col)
                if not self._body_diverges(fn.body):
                    raise ForgeError(f"never function '{fn.name}' must end with a "
                                     f"diverging statement (fail or a call to a never "
                                     f"function); its body can fall off the end",
                                     fn.line, fn.col)
            elif fn.ret != "void":
                if not fn.body.stmts or not isinstance(fn.body.stmts[-1], A.Return):
                    if not self._body_diverges(fn.body):
                        raise ForgeError(f"function '{fn.name}' returns {fn.ret} but its body "
                                         f"does not end with a return; add a return statement "
                                         f"of type {fn.ret} at the end of the function",
                                         fn.line, fn.col)
        finally:
            self.scopes, self.current_ret, self.current_fn, self.current_file, self.current_type_params, \
                self.current_row_params, \
                self.loop_depth, self.branch_depth, self.moved, self.unresolved, \
                self.moved_fields, self.loop_vars, self.pinned, \
                self._for_iterables, self._lambda_frames, self.label_stack, \
                self._loop_var_entries, self._loop_info, \
                self._in_generic_instantiation, \
                self._instantiation_deepen_params = saved

    def lookup(self, name, line, col):
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        if name in self.enum_variants:
            return (self.enum_variants[name], False)
        candidates = [n for scope in self.scopes for n in scope]
        candidates += list(self.enum_variants)
        raise ForgeError(f"undefined variable '{name}'{suggest(name, candidates)}",
                         line, col)

    def _fn_value_type(self, name, line, col):
        """Fn type of a named function used as a value (FN-C1).

        A bare function name in value position has the type of its
        signature. Generic functions cannot be values (no
        instantiation from a bare name in v1); extern functions
        cannot be values (their C ABI type differs from the Qasida
        fn type, so the typedef would be the wrong signature).
        """
        fn = self.funcs[name]
        if getattr(fn, "row_params", None):
            raise ForgeError(
                f"row-polymorphic function '{name}' cannot be "
                f"used as a value in v1; call it (the call "
                f"binds the row)", line, col)
        if getattr(fn, "type_params", None):
            raise ForgeError(f"generic function '{name}' cannot be used as a value; "
                             f"call it (the call instantiates it)",
                             line, col)
        if any(is_mut_param(pt) for _pn, pt in fn.params):
            raise ForgeError(f"function '{name}' with a mut parameter "
                             f"cannot be used as a value in v1 (a fn "
                             f"type cannot spell mut; call it directly "
                             f"so the inout write-back reaches a place)",
                             line, col)
        if getattr(fn, "is_extern", False):
            raise ForgeError(f"extern function '{name}' cannot be used as a value "
                             f"(its C ABI type differs from the Qasida type)",
                             line, col)
        return fn_type_string(
            fn.params, fn.ret,
            needs=getattr(fn, "needs", None),
            fails=(list(fn.fails)
                   if getattr(fn, "fails", None) is not None
                   else ["*"]),
            caps=declared_cap_row(fn))

    def _eval_pred(self, pred):
        """Evaluate a comptime-if predicate against this check's
        Target (Top-500 #70). The parser admits only the fixed
        set, so every kind here is known; an undecidable condition
        is impossible by construction (F6)."""
        k = pred.kind
        if k == "and":
            return self._eval_pred(pred.kids[0]) and self._eval_pred(pred.kids[1])
        if k == "or":
            return self._eval_pred(pred.kids[0]) or self._eval_pred(pred.kids[1])
        if k == "not":
            return not self._eval_pred(pred.kids[0])
        if k == "debug":
            return self.target.debug
        if k == "freestanding":
            return self.target.freestanding
        actual = {"target": self.target.target, "arch": self.target.arch,
                  "os": self.target.os, "mode": self.target.mode}[k]
        if pred.op == "==":
            return actual == pred.value
        return actual != pred.value

    def _resolve_comptime_if(self, stmt):
        """The taken branch's statements for a ComptimeIf (Top-500
        #70): the `else comptime if` chain is a one-statement Block
        wrapping a nested ComptimeIf, so it resolves recursively.
        The discarded branch is never returned — it is parsed only,
        never checked or compiled (F1)."""
        if self._eval_pred(stmt.pred):
            return list(stmt.then.stmts)
        if stmt.els is None:
            return []
        if (len(stmt.els.stmts) == 1
                and isinstance(stmt.els.stmts[0], A.ComptimeIf)):
            return self._resolve_comptime_if(stmt.els.stmts[0])
        return list(stmt.els.stmts)

    # -- Top-500 #72: walrus (`name := expr`) desugar --------
    # The parser builds NamedExpr nodes; this checker-side
    # desugar (the #70 precedent) removes every legal one
    # before check_expr, infer, or any codegen ever sees it:
    # each walrus in an if/while condition becomes a binding
    # statement spliced before the statement (Let for a fresh
    # name, Assign for an existing one), the condition is
    # rewritten with Var(name), and a while gets its re-read
    # appended to the body end. No infer/codegen change.
    def _walrus_kids(self, expr):
        """Child expressions of `expr` in source order (for the
        walrus scan/substitution). Lambda bodies are NOT
        descended into: a walrus inside a lambda binds in the
        lambda's own scope and is desugared by the lambda's own
        statement lists."""
        if isinstance(expr, A.Lambda):
            return []
        kids = []

        def add(v):
            if type(v).__module__ == "forge_lang.ast_nodes":
                kids.append(v)
            elif isinstance(v, (list, tuple)):
                for x in v:
                    add(x)

        for v in vars(expr).values():
            add(v)
        return kids

    def _collect_walruses(self, expr, ctx):
        """Walrus nodes in `expr` in left-to-right order, raising
        on illegal positions (Top-500 #72 §3.3/§3.5). ctx is "ok"
        (every ancestor is the condition root, `!`, a comparison,
        or the LEFT of `&&`/`||`), "andright" (under the right of
        `&&`/`||`), "other" (under any other node), or "nested"
        (inside another walrus's RHS)."""
        if isinstance(expr, A.NamedExpr):
            if ctx == "nested":
                raise ForgeError("walrus cannot appear inside another walrus in v1",
                                 expr.line, expr.col)
            if ctx == "andright":
                raise ForgeError("walrus cannot appear on the right of '&&' or '||' in v1 "
                                 "(hoisting it would change when the assignment runs; "
                                 "write the assignment before the if instead)",
                                 expr.line, expr.col)
            if ctx != "ok":
                raise ForgeError("walrus ':=' is only allowed in if/while conditions in v1",
                                 expr.line, expr.col)
            # Legal here — but a walrus inside the RHS is nested.
            self._collect_walruses(expr.expr, "nested")
            return [expr]
        if isinstance(expr, A.BinOp):
            if expr.op in ("&&", "||"):
                out = self._collect_walruses(expr.left, ctx)
                out += self._collect_walruses(
                    expr.right, "andright" if ctx == "ok" else ctx)
                return out
            if expr.op in ("==", "!=", "<", "<=", ">", ">="):
                return (self._collect_walruses(expr.left, ctx)
                        + self._collect_walruses(expr.right, ctx))
            nxt = "other" if ctx == "ok" else ctx
            return (self._collect_walruses(expr.left, nxt)
                    + self._collect_walruses(expr.right, nxt))
        if isinstance(expr, A.UnaryOp):
            if expr.op == "!":
                return self._collect_walruses(expr.expr, ctx)
            return self._collect_walruses(
                expr.expr, "other" if ctx == "ok" else ctx)
        if isinstance(expr, A.Lambda):
            return []
        out = []
        nxt = "other" if ctx == "ok" else ctx
        for kid in self._walrus_kids(expr):
            out += self._collect_walruses(kid, nxt)
        return out

    def _subst_walrus_value(self, value):
        if type(value).__module__ == "forge_lang.ast_nodes":
            return self._subst_walrus_vars(value)
        if isinstance(value, list):
            return [self._subst_walrus_value(x) for x in value]
        if isinstance(value, tuple):
            return tuple(self._subst_walrus_value(x) for x in value)
        return value

    def _subst_walrus_vars(self, expr):
        """Replace every NamedExpr in `expr` with Var(name), in
        place (the walrus scan already validated positions)."""
        if isinstance(expr, A.NamedExpr):
            return A.Var(expr.name, expr.line, expr.col)
        if isinstance(expr, A.Lambda):
            return expr
        for field, value in vars(expr).items():
            setattr(expr, field, self._subst_walrus_value(value))
        return expr

    def _rewrite_walrus(self, stmt):
        """Desugar the walruses in an If/While condition into
        binding statements spliced before the statement.
        Returns the replacement statement list: [bindings...,
        stmt], or [stmt] unchanged when the condition holds no
        walrus. The condition is rewritten in place (each
        NamedExpr becomes a Var); a While also gets a re-read of
        each bound value appended to the body end and
        has_walrus=True. Idempotent: a second call finds no
        NamedExpr and returns [stmt] without touching the body.
        The Let-vs-Assign decision is by outward scope lookup
        at rewrite time: a name found in any enclosing scope
        becomes an Assign (whose own validation — immutable,
        wrong type — fires when it is checked); a fresh name
        becomes a `let mut`. A second walrus binding the same
        fresh name in the same condition falls through to the
        #494 same-scope rebind at check time (same type only)."""
        if not isinstance(stmt, (A.If, A.While)):
            return [stmt]
        walruses = self._collect_walruses(stmt.cond, "ok")
        if not walruses:
            return [stmt]
        out = []
        for w in walruses:
            if self._scope_index_for(w.name) is None:
                out.append(A.Let(w.name, True, None, w.expr, w.line, w.col))
            else:
                out.append(A.Assign(w.name, w.expr, w.line, w.col))
        stmt.cond = self._subst_walrus_vars(stmt.cond)
        if isinstance(stmt, A.While):
            stmt.has_walrus = True
            # The re-read uses a COPY of each RHS: the initial
            # binding and the re-read must not share one AST
            # node (a shared node would be checked twice, once
            # per statement — a lambda in the RHS would be
            # checked twice, and call-concrete-type stamps
            # would land twice).
            for w in walruses:
                stmt.body.stmts.append(
                    A.Assign(w.name, copy.deepcopy(w.expr), w.line, w.col))
        out.append(stmt)
        return out

    # -- Top-500 #77: nested function definitions --------
    # The parser builds NestedFn statement nodes; this
    # checker-side desugar (the #70/#72/#74 precedent) rewrites
    # each one in place to `let name = fn(params) -> Ret {
    # body };` in _check_stmts, before the statement is
    # checked — infer and all three codegens see an ordinary
    # Lambda binding and need no change.
    def _check_nestedfn_decl(self, stmt):
        """Validate a nested-fn declaration before it is
        desugared (Top-500 #77, DESIGN §3.5): generic (F5A),
        shadowing a top-level fn or a parameter (F3A), and
        self-reference (F2A, via the scope-tracking scan)."""
        if stmt.type_params:
            raise ForgeError("generic nested functions are not supported in v1",
                             stmt.line, stmt.col)
        if stmt.name in self.funcs:
            raise ForgeError(f"nested function '{stmt.name}' shadows top-level function '{stmt.name}'",
                             stmt.line, stmt.col)
        # Enclosing parameters: the outermost function's param
        # scope (scopes[0]) plus every enclosing lambda frame's
        # param scope (at the frame's boundary index).
        params = set(self.scopes[0].keys()) if self.scopes else set()
        for frame in self._lambda_frames:
            b = frame["boundary"]
            if b < len(self.scopes):
                params |= set(self.scopes[b].keys())
        if stmt.name in params:
            raise ForgeError(f"nested function '{stmt.name}' shadows parameter '{stmt.name}'",
                             stmt.line, stmt.col)
        self._nestedfn_scan(stmt.body, stmt.name, [set()])

    def _nestedfn_scan(self, node, name, scopes):
        """Self-reference scan for one nested fn (Top-500 #77,
        F2A): raise the named v1 error when `name` is referenced
        (call, value use, or assignment target) inside its own
        body. `scopes` is a stack of name sets for the body
        itself: a reference counts only when no enclosing scope
        in the body rebinds the name (an inner `let fact`
        shadows it). Lambda and nested-fn bodies are descended
        into with their parameter scopes — a nested lambda
        calling the outer fn is indirect recursion, also v1.
        Enum variants and builtins of the same name are not
        references to the binding."""
        if node is None:
            return
        if isinstance(node, (list, tuple)):
            for x in node:
                self._nestedfn_scan(x, name, scopes)
            return
        if not hasattr(node, "__dataclass_fields__"):
            return
        if isinstance(node, A.Block):
            scopes.append(set())
            try:
                for s in node.stmts:
                    self._nestedfn_scan(s, name, scopes)
            finally:
                scopes.pop()
            return
        if isinstance(node, A.Let):
            self._nestedfn_scan(node.expr, name, scopes)
            scopes[-1].add(node.name)
            return
        if isinstance(node, A.Assign):
            if (node.name == name and not any(name in s for s in scopes)
                    and name not in self.enum_variants
                    and name not in BUILTINS):
                raise ForgeError(
                    f"nested function '{name}' cannot call itself in v1 "
                    f"(use a top-level function or a loop)",
                    node.line, node.col)
            self._nestedfn_scan(node.expr, name, scopes)
            return
        if isinstance(node, A.Call):
            if (node.name == name and not any(name in s for s in scopes)
                    and name not in self.enum_variants
                    and name not in BUILTINS):
                raise ForgeError(
                    f"nested function '{name}' cannot call itself in v1 "
                    f"(use a top-level function or a loop)",
                    node.line, node.col)
            for a in node.args:
                self._nestedfn_scan(a, name, scopes)
            return
        if isinstance(node, A.Var):
            if (node.name == name and not any(name in s for s in scopes)
                    and name not in self.enum_variants
                    and name not in BUILTINS):
                raise ForgeError(
                    f"nested function '{name}' cannot call itself in v1 "
                    f"(use a top-level function or a loop)",
                    node.line, node.col)
            return
        if isinstance(node, A.Lambda):
            scopes.append({pn for pn, _pt in node.params})
            try:
                self._nestedfn_scan(node.body, name, scopes)
            finally:
                scopes.pop()
            return
        if isinstance(node, A.NestedFn):
            # A nested fn inside the body: its own desugar scans
            # it for ITS name; a reference to the OUTER name here
            # is an outer self-reference (the inner binding is
            # not in scope yet when the inner body is checked),
            # so descend with only the inner params in scope.
            scopes.append({pn for pn, _pt in node.params})
            try:
                self._nestedfn_scan(node.body, name, scopes)
            finally:
                scopes.pop()
            return
        if isinstance(node, A.For):
            self._nestedfn_scan(node.expr, name, scopes)
            scopes.append({node.name})
            try:
                self._nestedfn_scan(node.body, name, scopes)
            finally:
                scopes.pop()
            return
        if isinstance(node, A.Match):
            self._nestedfn_scan(node.expr, name, scopes)
            for pat, body in node.arms:
                scopes.append(set())
                try:
                    if pat.binding:
                        scopes[-1].add(pat.binding)
                    for _fname, fp in (pat.fields or []):
                        if fp.kind == "binding":
                            scopes[-1].add(fp.value)
                    self._nestedfn_scan(body, name, scopes)
                finally:
                    scopes.pop()
            return
        # Generic: recurse into every dataclass/list/tuple field
        # (If/While/ComptimeIf branches, Return/ExprStmt/Defer/
        # Spawn/Scope, IndexAssign/FieldAssign targets, and all
        # expression children — a NestedFn cannot appear inside
        # an expression except in a Lambda body, handled above).
        for f in node.__dataclass_fields__:
            self._nestedfn_scan(getattr(node, f), name, scopes)

    def _nestedfn_forbidden_scan(self, stmts, where):
        """Raise when a NestedFn statement appears in a forbidden
        context (Top-500 #77, F4A): match arms or comptime-if
        branches. Walks statement lists only — a NestedFn inside
        a lambda body is a new function context and is checked by
        the lambda's own statement lists, so Lambda bodies are
        not descended into."""
        for stmt in stmts:
            if isinstance(stmt, A.NestedFn):
                raise ForgeError(
                    f"nested functions are not allowed in {where} in v1",
                    stmt.line, stmt.col)
            if isinstance(stmt, A.Block):
                self._nestedfn_forbidden_scan(stmt.stmts, where)
            elif isinstance(stmt, A.If):
                self._nestedfn_forbidden_scan(stmt.then.stmts, where)
                if stmt.els is not None:
                    self._nestedfn_forbidden_scan(stmt.els.stmts, where)
            elif isinstance(stmt, (A.While, A.For)):
                self._nestedfn_forbidden_scan(stmt.body.stmts, where)
            elif isinstance(stmt, A.Match):
                for _pat, body in stmt.arms:
                    self._nestedfn_forbidden_scan(body.stmts, where)
            elif isinstance(stmt, A.ComptimeIf):
                self._nestedfn_forbidden_scan(stmt.then.stmts, where)
                if stmt.els is not None:
                    self._nestedfn_forbidden_scan(stmt.els.stmts, where)
            elif isinstance(stmt, A.Scope):
                self._nestedfn_forbidden_scan(stmt.body.stmts, where)

    # ------------------------------------------------------------------
    # GPU backend (Phase 1): `parallel for` body validation.
    #
    # The body runs one iteration per GPU thread. Anything that
    # couples iterations is a race on the GPU while being perfectly
    # fine serially, so the checker rejects it on EVERY target —
    # the construct's semantics are parallel wherever it runs.
    # Arrays are the communication channel: element writes
    # (out[idx] = ...) are allowed; scalar writes to a variable
    # declared outside the body are not (one thread's write would
    # race the others). Type-level kernel rules (no array-typed
    # locals, no str/struct locals) are enforced again in
    # codegen_cuda.py; this pass covers the syntactic rules.
    # ------------------------------------------------------------------
    def _validate_parallel_for(self, stmt):
        # Pass 1: names declared anywhere inside the body (the loop
        # variable plus every `let`), and labels of serial loops
        # nested inside the body (the only legal break/continue
        # targets from within).
        inside = {stmt.name}
        nested_labels = set()

        def collect(node):
            if isinstance(node, A.Let):
                inside.add(node.name)
            if isinstance(node, (A.While, A.For)) and not isinstance(node, A.ParallelFor):
                if getattr(node, "label", None) is not None:
                    nested_labels.add(node.label)
            for v in vars(node).values():
                if isinstance(v, list):
                    for item in v:
                        if hasattr(item, "__dict__"):
                            collect(item)
                elif hasattr(v, "__dict__"):
                    collect(v)

        collect(stmt.body)

        # Pass 2: walk the body with the serial-loop depth (0 at the
        # body top level; +1 inside a nested serial loop).
        def walk(node, depth):
            if isinstance(node, A.ParallelFor):
                raise ForgeError(
                    "nested 'parallel for' is not supported in v1 "
                    "(one parallel level per kernel; use a serial for "
                    "for the inner loop)",
                    node.line, node.col)
            if isinstance(node, A.Call) and node.name in (
                    "sqrt", "exp", "log", "sin", "cos", "tan",
                    "pow", "abs"):
                # Top-500 #439: pure math builtins are per-thread
                # safe and lower to device math in CUDA kernels.
                pass
            elif isinstance(node, (A.Call, A.MethodCall, A.IndirectCall)):
                name = getattr(node, "name", None) or getattr(node, "method", None) or "?"
                raise ForgeError(
                    "function calls are not supported inside 'parallel "
                    f"for' in v1 (call to '{name}'); move the call "
                    "outside the loop or inline the arithmetic",
                    node.line, node.col)
            if isinstance(node, A.StrLit):
                raise ForgeError(
                    "string literals are not supported inside 'parallel "
                    "for' in v1",
                    node.line, node.col)
            if isinstance(node, (A.StructLit, A.TupleLit, A.TupleIndex)):
                raise ForgeError(
                    "structs and tuples are not supported inside "
                    "'parallel for' in v1",
                    node.line, node.col)
            if isinstance(node, A.FieldAccess):
                raise ForgeError(
                    "struct field access is not supported inside "
                    "'parallel for' in v1",
                    node.line, node.col)
            if isinstance(node, A.Lambda):
                raise ForgeError(
                    "closures are not supported inside 'parallel for' "
                    "in v1",
                    node.line, node.col)
            if isinstance(node, A.Match):
                raise ForgeError(
                    "match is not supported inside 'parallel for' in v1",
                    node.line, node.col)
            if isinstance(node, A.Spawn):
                raise ForgeError(
                    "spawn is not supported inside 'parallel for' in v1",
                    node.line, node.col)
            if isinstance(node, A.Return):
                raise ForgeError(
                    "return is not supported inside 'parallel for' in v1 "
                    "(the body runs once per thread; return from the "
                    "enclosing function instead)",
                    node.line, node.col)
            if isinstance(node, A.Defer):
                raise ForgeError(
                    "defer is not supported inside 'parallel for' in v1",
                    node.line, node.col)
            if isinstance(node, A.Yield):
                raise ForgeError(
                    "yield is not supported inside 'parallel for' in v1",
                    node.line, node.col)
            if isinstance(node, A.ComptimeIf):
                raise ForgeError(
                    "comptime if is not supported inside 'parallel for' "
                    "in v1",
                    node.line, node.col)
            if isinstance(node, A.ArrayLit):
                raise ForgeError(
                    "array literals (heap allocation) are not supported "
                    "inside 'parallel for' in v1",
                    node.line, node.col)
            if isinstance(node, A.Assign) and node.name not in inside:
                raise ForgeError(
                    "parallel for body must not write to "
                    f"'{node.name}' (a variable from outside the "
                    "loop; one thread's write would race the others "
                    "— write to an array element instead)",
                    node.line, node.col)
            if isinstance(node, (A.Break, A.Continue)):
                kind = "break" if isinstance(node, A.Break) else "continue"
                label = getattr(node, "label", None)
                if label is not None:
                    if label not in nested_labels:
                        raise ForgeError(
                            f"{kind} cannot target a 'parallel for' loop "
                            "in v1 (a labeled break/continue may only "
                            "target a serial loop nested inside the body)",
                            node.line, node.col)
                elif depth == 0:
                    raise ForgeError(
                        f"{kind} cannot target a 'parallel for' loop in v1 "
                        "(break/continue inside the body may only target "
                        "a nested serial loop)",
                        node.line, node.col)
            # Descend: a serial loop adds one depth level for its
            # body (its condition stays at the current depth);
            # everything else keeps the current depth.
            if isinstance(node, A.While):
                walk(node.cond, depth)
                walk(node.body, depth + 1)
                return
            if isinstance(node, A.For):
                walk(node.expr, depth)
                walk(node.body, depth + 1)
                return
            for v in vars(node).values():
                if isinstance(v, list):
                    for item in v:
                        if hasattr(item, "__dict__"):
                            walk(item, depth)
                elif hasattr(v, "__dict__"):
                    walk(v, depth)

        walk(stmt.body, 0)

    def _check_stmts(self, stmts):
        """Check a statement list, splicing each ComptimeIf in place
        (Top-500 #70): the statement is replaced by the taken
        branch's statements, which are then checked in the SAME
        enclosing context — the same scope, the same label stack,
        the same defer frames — so a `let` in the taken branch is
        visible after the if and a spliced-in `return`/`break`
        satisfies the enclosing checks. The splice mutates the
        list object, so infer/codegen (which walk the same
        program) see resolved code and never meet a ComptimeIf."""
        # Top-500 #77: nested-fn names already declared in THIS
        # statement list — a second nested fn of the same name
        # in one block is a named error (each block gets its own
        # set: nested blocks call _check_stmts recursively).
        nestedfn_names = set()
        i = 0
        while i < len(stmts):
            stmt = stmts[i]
            if isinstance(stmt, A.ComptimeIf):
                # Top-500 #77 (F4A): a nested fn in a comptime-if
                # branch is a named error — scan BOTH branches
                # here, before resolving: the discarded branch
                # is parsed only, so scanning only the taken
                # branch (in _resolve_comptime_if) would miss
                # it, and the hosted resolve pass (which runs
                # before comptime resolution) flags both.
                self._nestedfn_forbidden_scan(stmt.then.stmts, "comptime-if branches")
                if stmt.els is not None:
                    self._nestedfn_forbidden_scan(stmt.els.stmts, "comptime-if branches")
                stmts[i:i + 1] = self._resolve_comptime_if(stmt)
                continue
            if isinstance(stmt, A.NestedFn):
                # Top-500 #77: checker-side desugar (the
                # #70/#72/#74 precedent) — rewrite in place to
                # `let name = fn(params) -> Ret { body };` and
                # check the Let. The validations raise before
                # the rewrite, so no invalid nested fn is ever
                # desugared.
                if stmt.name in nestedfn_names:
                    raise ForgeError(
                        f"nested function '{stmt.name}' is already defined in this block",
                        stmt.line, stmt.col)
                nestedfn_names.add(stmt.name)
                self._check_nestedfn_decl(stmt)
                stmt = A.Let(stmt.name, False, None,
                             A.Lambda(stmt.params, stmt.ret, stmt.body,
                                      stmt.line, stmt.col),
                             stmt.line, stmt.col)
                stmts[i] = stmt
            if isinstance(stmt, (A.If, A.While)):
                # Top-500 #72: desugar walruses in the condition
                # into binding statements spliced before it. Only
                # splice + re-process when bindings were added;
                # a second pass finds no NamedExpr and falls
                # through to check_stmt.
                rewritten = self._rewrite_walrus(stmt)
                if len(rewritten) > 1:
                    stmts[i:i + 1] = rewritten
                    continue
            self.check_stmt(stmt)
            i += 1

    def check_block(self, block):
        self.scopes.append({})
        self._check_stmts(block.stmts)
        self.scopes.pop()

    def _field_path(self, expr):
        """Dotted path for a field access rooted at a variable
        ('s.vals', 's.inner.arr'), or None for any other base."""
        parts = []
        node = expr
        while isinstance(node, A.FieldAccess):
            parts.append(node.field)
            node = node.base
        if not isinstance(node, A.Var):
            return None
        parts.append(node.name)
        return ".".join(reversed(parts))

    def _join_moved(self, before_moved, before_fields, before_pinned, results):
        """Path-sensitive join for branches and loops (move v2):
        a variable is moved after the join when it is moved on
        ANY path (a use after a conditional move is unsafe on
        the path that moved it, so the checker rejects it).
        Pinning joins the same way (pin v1): a binding pinned
        on ANY path counts as pinned after the join, so a
        later move or copy is rejected on every path.
        Names declared only inside a branch are filtered out:
        they are out of scope after the join, and must not
        poison a later redeclaration of the same name."""
        visible = set()
        for scope in self.scopes:
            visible.update(scope.keys())
        moved = set(before_moved)
        fields = set(before_fields)
        pinned = set(before_pinned)
        for mset, fset, pset in results:
            for name in mset:
                if name in visible:
                    moved.add(name)
            for path in fset:
                if path.split(".")[0] in visible:
                    fields.add(path)
            for name in pset:
                if name in visible:
                    pinned.add(name)
        return moved, fields, pinned

    def _access_root(self, expr):
        """Root variable name of a Var/FieldAccess/Index/
        TupleIndex access chain, or None for any other base
        (a call result, a literal)."""
        node = expr
        while isinstance(node, (A.FieldAccess, A.Index, A.TupleIndex)):
            node = node.base
        return node.name if isinstance(node, A.Var) else None

    def _scope_id_for(self, name):
        """id() of the scope dict that binds `name`, or None —
        the same name in an inner scope is a different binding."""
        if name is None:
            return None
        for scope in reversed(self.scopes):
            if name in scope:
                return id(scope)
        return None

    def _scope_index_for(self, name):
        """Index into self.scopes of the innermost scope binding
        `name`, or None (Top-500 #101: capture detection compares
        this index against the lambda frames' boundaries)."""
        if name is None:
            return None
        for i in range(len(self.scopes) - 1, -1, -1):
            if name in self.scopes[i]:
                return i
        return None

    def _record_capture(self, name):
        """Record `name` as a capture of every enclosing lambda
        frame whose boundary is above the name's binding scope
        (Top-500 #101, CL-C2): the transitive chain nested lambdas
        need — an inner lambda reads the value through the outer
        env. Shared by the Var branch and check_call's indirect
        path (a call callee is a name, not a Var node, so the Var
        branch never sees it — without this, `f(x)` inside a lambda
        where `f` is an outer variable would have no env slot)."""
        scope_idx = self._scope_index_for(name)
        if scope_idx is not None:
            for frame in self._lambda_frames:
                if scope_idx < frame["boundary"]:
                    if name not in frame["captures"]:
                        frame["captures"][name] = \
                            self.scopes[scope_idx][name][0]

    def _for_iterable_conflict(self, arg):
        """True when moving `arg` would break an enclosing for
        loop that is iterating over it (Top-500 #40): the loop
        reads the iterable's buffer again on the next iteration,
        after the moved-to binding's scope-end free. The move
        target overlaps the iterable when it is the same path,
        or one contains the other (moving a struct moves its
        fields with it)."""
        if isinstance(arg, A.Var):
            root, path = arg.name, arg.name
        elif isinstance(arg, A.FieldAccess):
            path = self._field_path(arg)
            root = path.split(".")[0] if path else None
        else:
            return False
        if root is None or path is None:
            return False
        scope_id = self._scope_id_for(root)
        for iscope, name, ipath in self._for_iterables:
            if name != root or iscope != scope_id:
                continue
            if ipath is None or ipath == path \
                    or ipath.startswith(path + ".") \
                    or path.startswith(ipath + "."):
                return True
        return False

    def _is_owned_type(self, t):
        """The move predicate (Top-500 #27): the types whose
        values carry a hold — arrays, str, structs, tuples.
        Fn types join it under closures (Top-500 #101, CL-C4):
        a closure value holds its env, so it moves like an
        array and is freed when its last holder dies."""
        return (elem_type(t) is not None or t == "str" or is_tuple_type(t)
                or is_fn_type(t)
                or t in self.structs or t in self.struct_instantiations)

    def _check_observed(self, expr):
        """check_expr for a read-only observation of a value
        (len, refcount, for-iteration over a pinned array):
        a direct access path on a pinned binding is allowed
        here — observing it moves or copies nothing — while
        any other use still goes through the pinned check.
        A call or literal argument is checked normally, so a
        pinned value hidden inside it is still rejected."""
        if isinstance(expr, (A.Var, A.FieldAccess, A.Index, A.TupleIndex)):
            self._pinned_observe += 1
            try:
                return self.check_expr(expr)
            finally:
                self._pinned_observe -= 1
        return self.check_expr(expr)

    def _heap_backed(self, t, _seen=None):
        """True when a value of type t needs the heap (Top-500 #39).

        str and every array (dynamic, sized, readonly view) are
        heap-backed — sized literals malloc in codegen — as is any
        struct, enum, tuple, union or newtype that carries one,
        transitively. A bare "?" hole or a type parameter is not
        known to be heap-backed, so it passes here; the concrete
        value is caught when it is built.
        """
        if not t or t in ("?", "void", "range"):
            return False
        if _seen is None:
            _seen = set()
        if t in _seen:
            return False
        _seen = _seen | {t}
        if t == "str":
            return True
        if is_readonly(t):
            return self._heap_backed(readonly_inner(t), _seen)
        if is_sized_array(t):
            return True
        if t.startswith("[") and t.endswith("]"):
            return True
        if is_union_type(t):
            return any(self._heap_backed(m, _seen)
                       for m in union_members(t))
        if is_tuple_type(t):
            return any(self._heap_backed(e, _seen)
                       for e in tuple_elems(t))
        if t in self.newtype_targets:
            return self._heap_backed(self.newtype_targets[t], _seen)
        fields = self.struct_fields_for(t)
        if fields is not None:
            return any(self._heap_backed(ft, _seen)
                       for ft in fields.values())
        g = parse_generic(t)
        if g is not None:
            base, args = g
            if base in self.enums:
                params = self.enum_params.get(base, [])
                if len(args) == len(params):
                    payloads = self.enum_payloads.get(base, {})
                    bindings = dict(zip(params, args, strict=True))
                    return any(
                        pt is not None
                        and self._heap_backed(
                            substitute_type(pt, bindings), _seen)
                        for pt in payloads.values())
            return False
        if t in self.enums:
            return any(pt is not None
                       and self._heap_backed(pt, _seen)
                       for pt in self.enum_payloads.get(t, {}).values())
        return False

    def _heap_error(self, expr, t):
        """Named freestanding error for a heap-backed expression."""
        hint = ("(not in freestanding v1; freestanding code has no "
                "heap allocator)")
        if isinstance(expr, A.StrLit):
            return f"string literal allocates on the heap {hint}"
        if isinstance(expr, A.ArrayLit):
            return f"array literal allocates on the heap {hint}"
        if isinstance(expr, A.BinOp) and expr.op == "+" and t == "str":
            return f"string concatenation allocates on the heap {hint}"
        if isinstance(expr, A.Call):
            return (f"call to '{expr.name}' returns heap-backed type "
                    f"'{t}' {hint}")
        if isinstance(expr, A.Var):
            return (f"variable '{expr.name}' has heap-backed type "
                    f"'{t}' {hint}")
        if isinstance(expr, A.StructLit):
            return (f"struct value '{expr.name}' carries heap-backed "
                    f"fields (type '{t}') {hint}")
        return (f"expression of heap-backed type '{t}' allocates on "
                f"the heap {hint}")

    def check_expr(self, expr):
        """Check an expression and return its type.

        In freestanding mode (Top-500 #39) any expression whose type
        is heap-backed is rejected here with a named error — the rule
        is enforced at compile time, at the first heap value,
        instead of dying later in codegen or at the C compiler.
        """
        t = self._check_expr_inner(expr)
        if self.freestanding and self._heap_backed(t):
            raise ForgeError(self._heap_error(expr, t),
                             expr.line, expr.col)
        return t

    def _func_display_names(self):
        names = [n for n in self.funcs if not n.startswith(OVL_PREFIX)]
        return names + list(self.overload_groups)

    def _ovl_sized_match(self, expr, t, pt):
        """Pure (no re-check) sized-literal match for candidate
        filtering; element types come from the prechecked
        literal type, literal elements adapt as usual."""
        from .sizedarrays import contains_sized, is_sized_array, sized_elem
        if not isinstance(expr, A.ArrayLit):
            return False
        if is_sized_array(pt):
            if len(expr.elems) != sized_len(pt):
                return False
            elem = sized_elem(pt)
        elif pt.startswith("[") and pt.endswith("]") \
                and contains_sized(pt[1:-1]):
            elem = pt[1:-1]
        else:
            return False
        elem_t = t[1:-1] if t.startswith("[") and t.endswith("]") else "?"
        return all(self._ovl_arg_matches(e, elem_t, elem)
                   for e in expr.elems)

    def _ovl_arg_matches(self, expr, t, pt):
        """Would the singleton argument loop accept t for pt?
        (Exact, or an existing coercion: union wrap, readonly
        view, never, int-literal adaptation, empty-array hole,
        placeholder fill, sized literal.)"""
        if t == pt:
            return True
        if isinstance(expr, A.ArrayLit) and not expr.elems \
                and pt.startswith("[") \
                and not (is_sized_array(pt) and sized_len(pt) > 0):
            return True
        if self.fill_placeholder(t, pt) == pt:
            return True
        if self.accepts_param(t, pt, expr):
            return True
        return self._ovl_sized_match(expr, t, pt)

    def _ovl_shape(self, fn, call):
        """Resolve the call shape against one candidate.
        Returns (supplied, pack) where supplied maps param
        index -> call-arg index and pack is the list of
        call-arg indices forming the variadic pack, or None
        when the shape cannot match this candidate (unknown
        named arg, missing required, over-arity, ...)."""
        params = fn.params
        n = len(params)
        variadic = getattr(fn, "variadic", -1)
        defaults = getattr(fn, "defaults", None) or [None] * n
        pos = []
        named = {}
        for i, a in enumerate(call.args):
            if isinstance(a, A.NamedArg):
                named[a.name] = i
            else:
                pos.append(i)
        supplied = {}
        pack = []
        if variadic >= 0:
            for j, ai in enumerate(pos):
                if j < variadic:
                    supplied[j] = ai
                else:
                    pack.append(ai)
        else:
            if len(pos) > n:
                return None
            for j, ai in enumerate(pos):
                supplied[j] = ai
        for pname, ai in named.items():
            idx = None
            for j, (pn, _pt) in enumerate(params):
                if pn == pname:
                    idx = j
                    break
            if idx is None or idx == variadic or idx in supplied:
                return None
            supplied[idx] = ai
        for j in range(n):
            if j == variadic or j in supplied:
                continue
            if defaults[j] is None:
                return None
        return supplied, pack

    def _ovl_candidate(self, fn, call, types):
        """(bindings or None) when fn matches the call exactly,
        else None. Generic candidates match by unification
        with every type parameter bound (the singleton generic
        rule); concrete candidates by _ovl_arg_matches."""
        shape = self._ovl_shape(fn, call)
        if shape is None:
            return None
        supplied, pack = shape
        variadic = getattr(fn, "variadic", -1)
        tparams = list(getattr(fn, "type_params", None) or [])
        elem = None
        if variadic >= 0:
            elem = fn.params[variadic][1]
            elem = elem[1:-1] if elem.startswith("[") \
                and elem.endswith("]") else elem
        if tparams:
            bindings = {}
            for j, ai in supplied.items():
                if not unify(fn.params[j][1], types[ai], bindings, tparams):
                    return None
            for ai in pack:
                t = types[ai]
                # An array argument never matches a pack (F3).
                if elem in tparams and t.startswith("["):
                    return None
                if t == "[" + elem + "]" and not elem.startswith("["):
                    return None
                if not unify(elem, t, bindings, tparams):
                    return None
            if any(tp not in bindings for tp in tparams):
                return None
            return bindings
        for j, ai in supplied.items():
            a = call.args[ai]
            expr = a.expr if isinstance(a, A.NamedArg) else a
            if not self._ovl_arg_matches(expr, types[ai], fn.params[j][1]):
                return None
        for ai in pack:
            a = call.args[ai]
            t = types[ai]
            if t == "[" + elem + "]" and not elem.startswith("["):
                return None
            if not self._ovl_arg_matches(a, t, elem):
                return None
        return {}

    def _collect_overload_groups(self, original_funcs):
        # Top-500 #107: group definitions by original name.
        # A name with 2+ definitions is an overload set when
        # every identity (arity/parameter types, return type
        # excluded) differs; same identity, a second main, or
        # any extern in the set keeps the existing duplicate
        # error. Members are renamed to their mangled names
        # so every downstream name table stays unique.
        for sd in (getattr(self.program, "structs", None) or []):
            base = sd.name.split("<")[0]
            if "qasida_ovl" in base or "qasida_ext" in base:
                marker = "qasida_ovl" if "qasida_ovl" in base else "qasida_ext"
                kind = "overload" if marker == "qasida_ovl" else "extension-method"
                raise ForgeError(
                    f"'{base}' contains '{marker}', which is reserved "
                    f"for {kind} mangling in v1; rename it",
                    sd.line, sd.col)
        groups = {}
        group_order = []
        for fn in original_funcs:
            orig = getattr(fn, "overload_name", None) or fn.name
            if ("qasida_ovl" in orig or "qasida_ext" in orig) \
                    and not getattr(fn, "overload_name", None) \
                    and not getattr(fn, "ext_name", None) \
                    and not getattr(fn, "op_name", None):
                marker = "qasida_ovl" if "qasida_ovl" in orig else "qasida_ext"
                kind = "overload" if marker == "qasida_ovl" else "extension-method"
                raise ForgeError(
                    f"'{orig}' contains '{marker}', which is reserved "
                    f"for {kind} mangling in v1; rename it",
                    fn.line, fn.col)
            if orig in BUILTINS:
                raise ForgeError(f"'{orig}' is a builtin and cannot be redefined", fn.line, fn.col)
            if orig not in groups:
                groups[orig] = []
                group_order.append(orig)
            groups[orig].append(fn)
        for orig in group_order:
            group = groups[orig]
            if len(group) == 1:
                self.funcs[group[0].name] = group[0]
                continue
            if orig == "main" or any(getattr(fn, "is_extern", False)
                                     for fn in group):
                raise ForgeError(f"duplicate function '{orig}'",
                                 group[1].line, group[1].col)
            seen = {}
            for fn in group:
                ident = _ovl_identity(fn)
                if ident in seen:
                    raise ForgeError(f"duplicate function '{orig}'",
                                     fn.line, fn.col)
                seen[ident] = fn
                if getattr(fn, "row_params", None):
                    raise ForgeError(
                        f"row parameters are not supported on "
                        f"overloaded function '{orig}' in v1",
                        fn.line, fn.col)
                if getattr(fn, "requires", None) is not None \
                        or getattr(fn, "ensures", None) is not None:
                    raise ForgeError(
                        f"contracts are not supported on overloaded "
                        f"function '{orig}' in v1 (the contract prover "
                        "resolves callees by name); move the clause to "
                        "a non-overloaded helper",
                        fn.line, fn.col)
            self.overload_groups[orig] = group
            for fn in group:
                fn.overload_name = orig
                fn.name = _ovl_mangle(orig, fn)
                self.funcs[fn.name] = fn

    def _check_spawn_overload(self, stmt, call):
        if call.name not in self.overload_groups:
            return False
        # Top-500 #107: spawn resolves the overload set
        # by the spawn shape (void, 0 or 1 int argument).
        if any(isinstance(a, A.NamedArg) for a in call.args):
            raise ForgeError("named arguments are not supported in "
                             "spawn in v1",
                             stmt.line, stmt.col)
        if len(call.args) > 1:
            raise ForgeError("spawn: function must take 0 or 1 int argument",
                             stmt.line, stmt.col)
        if call.args and self.check_expr(call.args[0]) != "int":
            raise ForgeError("spawn: argument must be int", stmt.line, stmt.col)
        group = self.overload_groups[call.name]
        matches = []
        for cand in group:
            if len(cand.params) != len(call.args):
                continue
            tparams = list(getattr(cand, "type_params", None) or [])
            if tparams:
                bindings = {}
                ok = True
                if call.args:
                    ok = unify(cand.params[0][1], "int",
                               bindings, tparams)
                if not ok or any(tp not in bindings
                                 for tp in tparams):
                    continue
                if substitute_type(cand.ret, bindings) != "void":
                    continue
                matches.append((cand, bindings))
            elif cand.ret == "void" and (not call.args
                    or cand.params[0][1] == "int"):
                matches.append((cand, {}))
        if not matches:
            raise ForgeError(
                f"no overload of '{call.name}' matches spawn; "
                f"candidates: {_ovl_candidates(call.name, group)}",
                stmt.line, stmt.col)
        if len(matches) > 1:
            matched = "; ".join(_ovl_sig(call.name, c)
                                 for c, _b in matches)
            raise ForgeError(
                f"spawn of '{call.name}' is ambiguous; matching "
                f"overloads: {matched}; candidates: "
                f"{_ovl_candidates(call.name, group)}",
                stmt.line, stmt.col)
        cand, bindings = matches[0]
        if bindings:
            spec = self.instantiate_func(cand, bindings,
                                         stmt.line, stmt.col)
            call.name = spec.name if spec is not None else cand.name
        else:
            call.name = cand.name
        return True

    def _ovl_reject_fn_value(self, expr):
        if (expr.name not in self.enum_variants
                and not any(expr.name in scope for scope in self.scopes)
                and expr.name in self.overload_groups):
            raise ForgeError(
                f"overloaded function '{expr.name}' cannot be used "
                "as a value in v1 (there is no overload-selection "
                f"syntax); call it directly; candidates: "
                f"{_ovl_candidates(expr.name, self.overload_groups[expr.name])}",
                expr.line, expr.col)

    def _ovl_reject_try_call(self, call, callee):
        if isinstance(callee, A.Var) \
                and callee.name in self.overload_groups \
                and not any(callee.name in scope for scope in self.scopes):
            raise ForgeError(
                f"overloaded function '{callee.name}' cannot be "
                "used as a value in v1 (there is no "
                "overload-selection syntax); candidates: "
                f"{_ovl_candidates(callee.name, self.overload_groups[callee.name])}",
                call.line, call.col)

    def _ovl_scan_generic_body(self, fn):
        """Reject overloaded calls with abstract arguments in a
        generic template body (mirror of hosted
        ovl_check_generic_body). Param-derived variables only:
        a Var whose declared parameter type mentions a type
        parameter, anywhere inside a supplied argument."""
        if not self.overload_groups:
            return
        tparams = set(self.current_type_params)
        abstract_vars = {pn for pn, pt in fn.params
                         if _type_tokens(pt) & tparams}
        if not abstract_vars:
            return

        def expr_abstract(e):
            if isinstance(e, A.Var):
                return e.name in abstract_vars
            for v in vars(e).values():
                if isinstance(v, list):
                    if any(hasattr(x, "__dict__") and expr_abstract(x)
                           for x in v):
                        return True
                elif hasattr(v, "__dict__") and expr_abstract(v):
                    return True
            return False

        def walk(node):
            if isinstance(node, A.Call) \
                    and node.name in self.overload_groups:
                for a in node.args:
                    expr = a.expr if isinstance(a, A.NamedArg) else a
                    if expr_abstract(expr):
                        raise ForgeError(
                            f"overloaded call to '{node.name}' with an "
                            "abstract type argument is not supported "
                            "inside a generic function in v1; "
                            f"candidates: {_ovl_candidates(node.name, self.overload_groups[node.name])}",
                            node.line, node.col)
            for v in vars(node).values():
                if isinstance(v, list):
                    for x in v:
                        if hasattr(x, "__dict__"):
                            walk(x)
                elif hasattr(v, "__dict__"):
                    walk(v)

        walk(fn.body)

    def _check_overload_exclusivity(self, call, name, fn, bindings,
                                    supplied, pack):
        variadic = getattr(fn, "variadic", -1)
        elem = None
        if variadic >= 0:
            elem = fn.params[variadic][1]
            elem = elem[1:-1] if elem.startswith("[") \
                and elem.endswith("]") else elem
        slots = [(ai, fn.params[j][1]) for j, ai in supplied.items()]
        slots += [(ai, elem) for ai in pack]
        excl_params = [(f"parameter '{pn}'", substitute_type(pt, bindings)
                        if bindings else pt)
                       for pn, pt in fn.params]
        excl_args = [None] * len(fn.params)
        for j, ai in supplied.items():
            excl_args[j] = call.args[ai]
        if pack:
            excl_params += [("a variadic argument", elem)] * len(pack)
            excl_args += [call.args[ai] for ai in pack]
        self._check_mut_exclusivity(
            excl_params, excl_args, call.line, call.col,
            what=f"call to '{name}'")
        return slots

    def _check_overload_call(self, call):
        name = call.name
        group = self.overload_groups[name]
        # Candidate-independent structural errors keep their
        # #105 messages.
        seen_named = False
        seen_names = set()
        for a in call.args:
            if isinstance(a, A.NamedArg):
                if a.name in seen_names:
                    raise ForgeError(f"parameter '{a.name}' supplied twice",
                                     a.line, a.col)
                seen_names.add(a.name)
                seen_named = True
            elif seen_named:
                raise ForgeError("positional argument after named arguments",
                                 a.line, a.col)
        types = []
        for a in call.args:
            expr = a.expr if isinstance(a, A.NamedArg) else a
            types.append(self.check_expr(expr))
        if self.current_type_params:
            abstract = [t for t in types
                        if any(tok in self.current_type_params
                               for tok in _type_tokens(t))]
            if abstract:
                raise ForgeError(
                    f"overloaded call to '{name}' with an abstract "
                    "type argument is not supported inside a generic "
                    f"function in v1; candidates: "
                    f"{_ovl_candidates(name, group)}",
                    call.line, call.col)
        matches = []
        for fn in group:
            bindings = self._ovl_candidate(fn, call, types)
            if bindings is not None:
                matches.append((fn, bindings))
        if not matches:
            shown = ", ".join(types) if types else ""
            raise ForgeError(
                f"no overload of '{name}' matches ({shown}); "
                f"candidates: {_ovl_candidates(name, group)}",
                call.line, call.col)
        if len(matches) > 1:
            matched = "; ".join(_ovl_sig(name, fn) for fn, _b in matches)
            raise ForgeError(
                f"call to '{name}' is ambiguous; matching overloads: "
                f"{matched}; candidates: {_ovl_candidates(name, group)}",
                call.line, call.col)
        fn, bindings = matches[0]
        # Chosen: apply the singleton loop's side effects
        # (empty-array resolution, placeholder stamp) once.
        supplied, pack = self._ovl_shape(fn, call)
        slots = self._check_overload_exclusivity(
            call, name, fn, bindings, supplied, pack)
        for ai, pt in slots:
            a = call.args[ai]
            expr = a.expr if isinstance(a, A.NamedArg) else a
            want = substitute_type(pt, bindings) if bindings else pt
            if isinstance(expr, A.Var):
                self._resolve_empty(expr.name, want)
            if self.fill_placeholder(types[ai], want) != types[ai] \
                    and isinstance(expr, A.Call):
                expr.concrete_type = want
        if bindings:
            spec = self.instantiate_func(fn, bindings, call.line, call.col)
            if spec is not None:
                call.name = spec.name
                return spec.ret
            call.name = fn.name
            return substitute_type(fn.ret, bindings)
        call.name = fn.name
        return fn.ret

    def _check_expr_inner(self, expr):
        handler = _EXPR_CHECKERS.get(type(expr))
        if handler is not None:
            return handler(self, expr)
        raise ForgeError(f"unsupported expression {type(expr).__name__}", expr.line, expr.col)

    def _check_expr_named_expr(self, expr):
        # Top-500 #72: a walrus reaching check_expr was not in
        # a legal if/while condition position — the desugar
        # removes every legal one before check_expr sees it.
        raise ForgeError("walrus ':=' is only allowed in if/while conditions in v1",
                         expr.line, expr.col)


    def _check_expr_int_lit(self, expr):
        return "int"


    def _check_expr_float_lit(self, expr):
        return "float"


    def _check_expr_str_lit(self, expr):
        return "str"


    def _check_expr_bool_lit(self, expr):
        return "bool"


    def _check_expr_var(self, expr):
        if expr.name in self.moved:
            raise ForgeError(f"use of moved value '{expr.name}'", expr.line, expr.col)
        if (expr.name in self.pinned and self._in_pinned_base == 0
                and self._pinned_write_root != expr.name
                and self._pinned_observe == 0):
            # A whole-value use of a pinned binding would move
            # or copy it. Uses inside a field/index access are
            # decided by the outermost access (a scalar leaf
            # is a plain read; an owned leaf is a copy), and
            # in-place writes and read-only observations
            # (len, refcount, for-iteration) are exempt.
            raise ForgeError(f"use of pinned value '{expr.name}' "
                             f"(pin forbids moving or copying it; "
                             f"change it in place through its fields "
                             f"or indexes)", expr.line, expr.col)
        if self._in_field_base == 0:
            # A whole-value use after a field move is unsafe
            # (a copy would re-own the moved field); field
            # accesses themselves go through the FieldAccess
            # branch, which skips this check while it walks
            # the base (move v2).
            moved_field = sorted(p for p in self.moved_fields
                                 if p.startswith(expr.name + "."))
            if moved_field:
                raise ForgeError(f"use of value '{expr.name}' with moved field "
                                 f"'{moved_field[0]}'", expr.line, expr.col)
        self._ovl_reject_fn_value(expr)
        if (expr.name not in self.enum_variants
                and not any(expr.name in scope for scope in self.scopes)
                and expr.name in self.funcs):
            # A bare function name in value position is a fn
            # value (Top-500 #103, FN-C1).
            expr.is_fn_value = True
            return self._fn_value_type(expr.name, expr.line, expr.col)
        # Capture recording (Top-500 #101, CL-C2): a name
        # resolving to a scope outside an enclosing lambda's
        # boundary is a capture of that lambda — and of every
        # lambda frame between it and the binding (the
        # transitive chain nested lambdas need: the inner
        # lambda reads the value through the outer env).
        self._record_capture(expr.name)
        return self.lookup(expr.name, expr.line, expr.col)[0]


    def _check_expr_array_lit(self, expr):
        if not expr.elems:
            return "[?]"
        t0 = self.check_expr(expr.elems[0])
        for e in expr.elems[1:]:
            te = self.check_expr(e)
            if te == t0:
                continue
            # Empty-literal holes unify with a concrete
            # sibling type (either direction); anything else
            # is still a genuine element-type mismatch.
            if matches_up_to_unknown(te, t0):
                continue
            if matches_up_to_unknown(t0, te):
                t0 = te
                continue
            joined = self._join_elem_types(t0, te)
            if joined is not None:
                t0 = joined
                continue
            raise ForgeError("array literal elements must all have the same type",
                             e.line, e.col)
        return f"[{t0}]"

    def _join_elem_types(self, a, b):
        """Least element type both array-literal elements
        fit, or None: fn-row join, recursing into nested
        arrays so `[[bare_fn], [pure_fn]]` unifies too."""
        if a == b:
            return a
        joined = join_fn_type(a, b)
        if joined is not None:
            return joined
        if (a.startswith("[") and a.endswith("]")
                and b.startswith("[") and b.endswith("]")
                and not is_sized_array(a)
                and not is_sized_array(b)):
            inner = self._join_elem_types(a[1:-1], b[1:-1])
            if inner is not None:
                return f"[{inner}]"
        return None


    def _check_expr_tuple_lit(self, expr):
        # Heterogeneous by design: each element keeps its own
        # type, and the literal's type joins them in order.
        types = [self.check_expr(e) for e in expr.elems]
        return f"({', '.join(types)})"


    def _check_expr_tuple_index(self, expr):
        outermost = self._in_pinned_base == 0
        self._in_pinned_base += 1
        try:
            bt = self.check_expr(expr.base)
        finally:
            self._in_pinned_base -= 1
        if is_readonly(bt) and is_tuple_type(readonly_inner(bt)):
            # Extraction from a readonly tuple deepens.
            bt = self._deepen_type(bt)
        if not is_tuple_type(bt):
            raise ForgeError(f"tuple index .{expr.index} needs a tuple value, "
                             f"got {bt}", expr.line, expr.col)
        elems = tuple_elems(bt)
        if expr.index >= len(elems):
            raise ForgeError(f"tuple index .{expr.index} out of range for "
                             f"{bt} ({len(elems)} elements)",
                             expr.line, expr.col)
        root = self._access_root(expr)
        if (outermost and self._pinned_observe == 0
                and self._pinned_write_root != root
                and root in self.pinned
                and self._is_owned_type(elems[expr.index])):
            raise ForgeError(f"use of pinned value '{root}' "
                             f"(pin forbids moving or copying it; "
                             f"change it in place through its fields "
                             f"or indexes)", expr.line, expr.col)
        return elems[expr.index]


    def _check_expr_range_lit(self, expr):
        st = self.check_expr(expr.start)
        et = self.check_expr(expr.end)
        if st != "int" or et != "int":
            raise ForgeError(f"range endpoints must be int, got {st} and {et}",
                             expr.line, expr.col)
        return "range"


    def _check_expr_struct_lit(self, expr):
        if expr.name not in self.structs:
            raise ForgeError(f"undefined struct '{expr.name}'", expr.line, expr.col)
        template_fields = self.structs[expr.name]
        params = self.struct_params.get(expr.name, [])
        provided = {}
        for fname, fexpr in expr.fields:
            if fname not in template_fields:
                raise ForgeError(f"struct '{expr.name}' has no field '{fname}'",
                                 expr.line, expr.col)
            if fname in provided:
                raise ForgeError(f"duplicate field '{fname}' in struct literal",
                                 expr.line, expr.col)
            provided[fname] = self.check_expr(fexpr)
            if (not params and isinstance(fexpr, A.Var)
                    and self._is_concrete_array(template_fields[fname])):
                # An unresolved array stored into a concretely
                # typed field resolves to the field's type.
                if self._resolve_empty(fexpr.name, template_fields[fname]):
                    provided[fname] = template_fields[fname]
        missing = [f for f in template_fields if f not in provided]
        if missing:
            raise ForgeError(f"struct literal '{expr.name}' is missing field(s): "
                             f"{', '.join(missing)}", expr.line, expr.col)
        if params:
            # Infer the concrete type from the field values.
            bindings = {}
            for fname, ftype in template_fields.items():
                if not unify(ftype, provided[fname], bindings, params):
                    raise ForgeError(f"field '{fname}' of '{expr.name}' must match {ftype}, "
                                     f"got {provided[fname]}", expr.line, expr.col)
            # A phantom parameter (no field mentions it, e.g.
            # Worker<T>/TChan<T> handle structs) cannot be
            # inferred from the fields: leave a "?" placeholder
            # the expected type fills (annotated let / return),
            # matching the self-hosted checker. Unfilled, it is
            # rejected wherever a concrete payload is required.
            for p in params:
                bindings.setdefault(p, "?")
            concrete = expr.name + "<" + ", ".join(bindings[p] for p in params) + ">"
            fields = {f: substitute_type(ft, bindings) for f, ft in template_fields.items()}
            if "?" not in bindings.values():
                self.struct_instantiations[concrete] = fields
            expr.concrete_type = concrete
            # Re-check field types against the concrete fields
            # (unify already ensured the type-param fields match;
            # concrete fields must match exactly, except empty arrays).
            self._check_struct_field_types(expr, fields, provided)
            return concrete
        self._check_struct_field_types(expr, template_fields, provided)
        expr.concrete_type = expr.name
        return expr.name

    def _check_struct_field_types(self, expr, fields, provided):
        for fname, ftype in fields.items():
            if provided[fname] != ftype:
                # Empty array literal, like in let, takes the field type.
                fexpr = dict(expr.fields)[fname]
                if not (isinstance(fexpr, A.ArrayLit) and not fexpr.elems
                        and ftype.startswith("[") and not (is_sized_array(ftype) and sized_len(ftype) > 0)) \
                        and not self.accepts(provided[fname], ftype, fexpr) \
                        and not self._sized_literal_ok(fexpr, ftype):
                    raise ForgeError(f"field '{fname}' of '{expr.name}' must be {ftype}, "
                                     f"got {provided[fname]}", expr.line, expr.col)


    def _promote_field(self, expr, bt):
        """Top-500 #111: resolve a promoted field access.

        expr.field is not a field of bt; if an embedded struct
        promotes it, rewrite expr in place to the explicit
        path (a.name -> a.User.name) so infer/codegen/move
        analysis see an ordinary field access, and return the
        field type. Ambiguity is a checker error; no
        promotion returns None for the legacy error.
        """
        base_name = bt.split("<", 1)[0]
        if base_name not in self.struct_embeds:
            return None
        paths = promoted_paths(
            self.struct_embeds,
            lambda s, f: f in self.structs.get(s, {}),
            base_name, expr.field)
        if not paths or paths == [()]:
            return None
        if len(paths) > 1:
            self._embed_ambiguity(base_name, expr.field, paths,
                                  expr.line, expr.col, "field")
        path = paths[0]
        was_target = self._field_path(expr) == \
            self._moved_field_target
        for embedded in path:
            expr.base = A.FieldAccess(expr.base, embedded,
                                      expr.line, expr.col)
        resolved = self._field_path(expr)
        if (resolved is not None and not was_target
                and resolved in self.moved_fields):
            raise ForgeError(f"use of moved value '{resolved}'",
                             expr.line, expr.col)
        if (resolved is not None and not was_target
                and self._in_field_base == 0):
            moved_field = sorted(
                p for p in self.moved_fields
                if p.startswith(resolved + "."))
            if moved_field:
                raise ForgeError(
                    f"use of value '{resolved}' with moved "
                    f"field '{moved_field[0]}'",
                    expr.line, expr.col)
        return self.structs[path[-1]][expr.field]

    def _check_expr_field_access(self, expr):
        path = self._field_path(expr)
        if (path is not None and path in self.moved_fields
                and path != self._moved_field_target):
            raise ForgeError(f"use of moved value '{path}'", expr.line, expr.col)
        if (path is not None and self._in_field_base == 0
                and path != self._moved_field_target):
            # A whole-value use of a struct one of whose
            # fields moved away (Top-500 #40): copying the
            # struct would re-own the moved field, so the
            # intermediate path is dead too. Only the
            # outermost access is a whole-value use — a
            # deeper access is a sibling-field read, decided
            # by its own exact check above.
            moved_field = sorted(p for p in self.moved_fields
                                 if p.startswith(path + "."))
            if moved_field:
                raise ForgeError(f"use of value '{path}' with moved field "
                                 f"'{moved_field[0]}'", expr.line, expr.col)
        outermost = self._in_pinned_base == 0
        self._in_field_base += 1
        self._in_pinned_base += 1
        try:
            bt = self.check_expr(expr.base)
        finally:
            self._in_field_base -= 1
            self._in_pinned_base -= 1
        fields = self.struct_fields_for(bt)
        if fields is None:
            raise ForgeError(f"cannot access a field on a non-struct value of type {bt}",
                             expr.line, expr.col)
        if expr.field not in fields:
            promoted = self._promote_field(expr, bt)
            if promoted is None:
                raise ForgeError(
                    f"struct '{bt}' has no field '{expr.field}'",
                    expr.line, expr.col)
            fields = {expr.field: promoted}
        root = self._access_root(expr)
        if (outermost and self._pinned_observe == 0
                and self._pinned_write_root != root
                and root in self.pinned
                and self._is_owned_type(fields[expr.field])):
            # Reading an owned field out of a pinned struct
            # would copy the hold; a scalar field is a plain
            # read and stays allowed.
            raise ForgeError(f"use of pinned value '{root}' "
                             f"(pin forbids moving or copying it; "
                             f"change it in place through its fields "
                             f"or indexes)", expr.line, expr.col)
        if is_readonly(bt):
            # Deep readonly: an array or struct field read
            # through a readonly struct is itself readonly,
            # so b.xs[0] = v / push(b.xs, v) / b.inner.xs[0]
            # cannot write through a plain parameter.
            return deep_readonly(fields[expr.field],
                                 deepen=self._deepen_type)
        return fields[expr.field]


    def _check_expr_index(self, expr):
        outermost = self._in_pinned_base == 0
        self._in_pinned_base += 1
        try:
            bt = self.check_expr(expr.base)
        finally:
            self._in_pinned_base -= 1
        if bt == "str":
            if self.check_expr(expr.index) != "int":
                raise ForgeError("string index must be int", expr.line, expr.col)
            root = self._access_root(expr)
            if (outermost and self._pinned_observe == 0
                    and self._pinned_write_root != root
                    and root in self.pinned):
                # Indexing a pinned string materializes a new
                # str (one char); read it before pinning.
                raise ForgeError(f"use of pinned value '{root}' "
                                 f"(pin forbids moving or copying it; "
                                 f"change it in place through its fields "
                                 f"or indexes)", expr.line, expr.col)
            return "str"
        et = elem_type(bt, deepen=self._deepen_type)
        if et is None:
            raise ForgeError(f"cannot index a non-array value of type {bt}",
                             expr.line, expr.col)
        if self.check_expr(expr.index) != "int":
            raise ForgeError("array index must be int", expr.line, expr.col)
        root = self._access_root(expr)
        if (outermost and self._pinned_observe == 0
                and self._pinned_write_root != root
                and root in self.pinned
                and self._is_owned_type(et)):
            # Reading an owned element out of a pinned array
            # would copy the hold; a scalar element is a
            # plain read and stays allowed.
            raise ForgeError(f"use of pinned value '{root}' "
                             f"(pin forbids moving or copying it; "
                             f"change it in place through its fields "
                             f"or indexes)", expr.line, expr.col)
        return et


    def _check_expr_cast(self, expr):
        t = self.check_expr(expr.expr)
        if not self.valid_type(expr.target) or expr.target == "void":
            raise ForgeError(f"unknown cast target '{expr.target}'", expr.line, expr.col)
        if (t, expr.target) in (("int", "float"), ("float", "int")):
            return expr.target
        # Casts between int types (int counts as i64): widening
        # is free, narrowing is range-checked at runtime.
        # Identity casts stay rejected (t != target).
        if is_int_type(t) and is_int_type(expr.target) and t != expr.target:
            return expr.target
        # Fixed-width integers convert to and from float like
        # int does (a truncating C cast from float).
        if is_int_type(t) and expr.target == "float":
            return expr.target
        if t == "float" and is_int_type(expr.target):
            return expr.target
        # A member value casts into its union: `5 as int | str`.
        # The reverse (union to member) is unsafe and rejected:
        # narrow with match instead.
        if is_union_type(expr.target) and t in union_members(expr.target):
            return expr.target
        # Newtype crossings, both directions, to the newtype's
        # own underlying type only (chains resolve: B = A = int
        # allows B <-> int and A <-> int; B <-> A needs two
        # casts, via int).
        targets = getattr(self, "newtype_targets", {})
        if t in targets and self.underlying_newtype(t) == expr.target:
            return expr.target
        if expr.target in targets and self.underlying_newtype(expr.target) == t:
            return expr.target
        raise ForgeError(f"cannot cast {t} to {expr.target}", expr.line, expr.col)


    def _check_expr_try(self, expr):
        t = self.check_expr(expr.expr)
        ret = self.current_ret
        if ret == "\x00infer":
            raise ForgeError(
                "? needs a declared return type to match "
                "against; it cannot be used inside a lambda "
                "or block expression whose return type is "
                "inferred in v1", expr.line, expr.col)
        g = parse_generic(t)
        rg = parse_generic(ret)
        if g is not None and g[0] == "Option" and rg is not None and rg[0] == "Option":
            fields = self.struct_fields_for(t)
            if not fields or fields.get("present") != "bool" or "value" not in fields:
                raise ForgeError("? for Option needs a struct with present: bool and value fields",
                                 expr.line, expr.col)
            expr.kind = "Option"
            expr.value_type = g[1][0]
            expr.ret_type = ret
            return g[1][0]
        if g is not None and g[0] == "Result" and rg is not None and rg[0] == "Result":
            if g[1][1] != rg[1][1]:
                raise ForgeError(f"? error type mismatch: expression is Result<_, {g[1][1]}> "
                                 f"but function returns Result<_, {rg[1][1]}>",
                                 expr.line, expr.col)
            fields = self.struct_fields_for(t)
            if not fields or fields.get("ok") != "bool" or "value" not in fields or "error" not in fields:
                raise ForgeError("? for Result needs a struct with ok: bool, value, error fields",
                                 expr.line, expr.col)
            expr.kind = "Result"
            expr.value_type = g[1][0]
            expr.ret_type = ret
            expr.error_type = g[1][1]
            return g[1][0]
        raise ForgeError(f"? needs an Option or Result value whose type matches "
                         f"the function's return type {ret}, got {t}",
                         expr.line, expr.col)


    def _check_expr_unary_op(self, expr):
        t = self.check_expr(expr.expr)
        if expr.op == "-" and (t in ("int", "float") or is_fixed_int(t)):
            return t
        if expr.op == "!" and t == "bool":
            return "bool"
        if expr.op == "~" and (t == "int" or is_fixed_int(t)):
            return t
        # Top-500 #109: unary "-" on a struct desugars to the
        # neg method; other non-scalar receivers are named
        # v1 rejections, not a silent built-in meaning.
        if expr.op == "-":
            if self._op_is_struct(t):
                return self._check_operator(expr, t, None)
            kind = self._op_reject_kind(t)
            if kind:
                raise ForgeError(
                    f"operator '-' is not supported on {kind} "
                    f"type '{t}' in v1 (operator overloading is "
                    f"for structs only)", expr.line, expr.col)
        raise ForgeError(f"operator '{expr.op}' does not apply to {t}", expr.line, expr.col)


    def _check_expr_bin_op(self, expr):
        return self.check_binop(expr)


    def _check_expr_method_call(self, expr):
        return self.check_method_call(expr)


    def _check_expr_indirect_call(self, expr):
        return self.check_indirect_call(expr)


    def _check_expr_lambda(self, expr):
        return self.check_lambda(expr)


    def _check_expr_call(self, expr):
        return self.check_call(expr)

    def _check_expr_spread(self, expr):
        # Top-500 #485: a Spread node is only consumed by
        # the variadic call path; anywhere else (method or
        # indirect call, builtin, fixed-arity function,
        # named argument) it is this named error.
        raise ForgeError(
            "spread (...expr) is only supported as the "
            "last argument of a variadic function in v1",
            expr.line, expr.col)


    def _infer_lambda_ret(self, expr, frame):
        """Syntax-sugar batch: infer an omitted lambda return
        type from its return statements. All value returns
        must agree (exact type, with the usual literal/empty-
        array adaptation); mixing bare and value returns, or
        disagreeing types, is a named error asking for an
        explicit `-> R`. No returns means void."""
        candidate = None
        candidate_expr = None
        for t, rexpr in frame:
            if t == "void":
                if candidate is not None:
                    raise ForgeError(
                        "lambda mixes bare return with return "
                        f"of {candidate}; add an explicit "
                        "return type (-> R)",
                        rexpr.line, rexpr.col)
                candidate = "void"
                continue
            if candidate == "void":
                raise ForgeError(
                    "lambda mixes bare return with return "
                    f"of {t}; add an explicit return type "
                    "(-> R)", rexpr.line, rexpr.col)
            if candidate is None or t == "never":
                if candidate is None:
                    candidate, candidate_expr = t, rexpr
                continue
            if t == candidate:
                continue
            if t == "[?]" and candidate.startswith("["):
                continue
            if candidate == "[?]" and t.startswith("["):
                candidate, candidate_expr = t, rexpr
                continue
            if self.accepts(t, candidate, rexpr):
                continue
            if self.accepts(candidate, t, candidate_expr):
                candidate, candidate_expr = t, rexpr
                continue
            raise ForgeError(
                f"lambda return type cannot be inferred: "
                f"returns {candidate} and {t}; add an "
                f"explicit return type (-> R)",
                rexpr.line, rexpr.col)
        ret = candidate if candidate is not None else "void"
        if ret == "[?]":
            raise ForgeError(
                "lambda return type cannot be inferred from "
                "an empty array literal; add an explicit "
                "return type (-> R)", expr.line, expr.col)
        if ret != "void" and ret != "never":
            if not expr.body.stmts or not isinstance(
                    expr.body.stmts[-1], A.Return):
                if not self._body_diverges(expr.body):
                    raise ForgeError(
                        f"lambda returns {ret} but its body "
                        f"does not end with a return; add a "
                        f"return statement of type {ret} at "
                        f"the end of the lambda",
                        expr.line, expr.col)
        return ret

    def _check_lambda_params(self, expr):
        seen = set()
        for pn, pt in expr.params:
            if pn in C_KEYWORDS:
                raise ForgeError(f"'{pn}' is a C keyword and cannot be used as a "
                                 f"parameter name; rename it", expr.line, expr.col)
            if pn in seen:
                raise ForgeError(f"duplicate parameter '{pn}' in lambda",
                                 expr.line, expr.col)
            seen.add(pn)
            if is_mut_param(pt):
                raise ForgeError(
                    "mut parameter is not supported on a lambda "
                    "in v1 (a fn type cannot spell mut; use a "
                    "named function and call it directly)",
                    expr.line, expr.col)
            if not self.valid_type(pt) or pt == "void":
                raise ForgeError(f"lambda parameter type '{pt}' is not a value type",
                                 expr.line, expr.col)

    def check_lambda(self, expr):
        """Check a lambda expression (Top-500 #101, CL-C1).

        Params must be annotated (like fn declarations); the
        return type defaults to void. The body is checked in a
        fresh function context (loop depth reset — a `break`
        inside a lambda must not break the enclosing loop),
        starting from a COPY of the enclosing move/pin state
        (a variable moved before the lambda was created stays
        unusable inside it; a move inside the lambda moves
        only the lambda's own copy). Captures are collected by
        the Var branch (CL-C2) into the frame pushed here.
        """
        self._check_lambda_params(expr)
        if expr.ret != "void" and not self.valid_type(expr.ret):
            raise ForgeError(f"unknown lambda return type '{expr.ret}'"
                             f"{suggest(expr.ret, list(SCALARS) + list(self.structs) + list(self.enums))}",
                             expr.line, expr.col)
        if self.freestanding:
            raise ForgeError("lambda expressions need the heap allocator "
                             "(not in freestanding v1; use a named function instead)",
                             expr.line, expr.col)
        saved = (self.current_ret, self.current_fn, self.loop_depth,
                 self.branch_depth, self.moved, self.moved_fields,
                 self.pinned, self.loop_vars, self._for_iterables,
                 self.unresolved, self.label_stack, self._loop_info)
        infer_frame = None
        if getattr(expr, "ret_omitted", False):
            infer_frame = []
            self._ret_infer_stack.append(infer_frame)
        try:
            self.current_ret = ("\x00infer" if infer_frame is not None
                                else expr.ret)
            self.current_fn = None
            self.loop_depth = 0
            self.branch_depth = 0
            self.label_stack = []
            self._loop_info = []
            self.moved = set(self.moved)
            self.moved_fields = set(self.moved_fields)
            self.pinned = set(self.pinned)
            self.loop_vars = []
            self._for_iterables = []
            self.unresolved = {}
            frame = {"boundary": len(self.scopes), "captures": {}}
            self._lambda_frames.append(frame)
            try:
                if getattr(expr, "ascribe", False):
                    # Ascription identity lambda: bind the
                    # parameter at the written type, not
                    # the readonly view a plain heap
                    # parameter binds, so returning it
                    # yields exactly the ascribed type
                    # (`([1, 2, 3]: [int])`). The operand
                    # is checked strictly at the call
                    # site (_check_indirect_args), so a
                    # readonly operand cannot launder
                    # into a mutable ascription.
                    self.scopes.append(
                        {n: (t, False) for n, t in expr.params})
                else:
                    self.scopes.append(
                        self._param_scope(expr.params))
                try:
                    self.check_block(expr.body)
                finally:
                    self.scopes.pop()
            finally:
                self._lambda_frames.pop()
            if self.unresolved:
                let = next(iter(self.unresolved.values()))
                raise ForgeError("cannot infer the element type of an empty array "
                                 "literal; add an annotation, e.g. "
                                 "let x: [int] = []",
                                 let.line, let.col)
            if infer_frame is not None:
                expr.ret = self._infer_lambda_ret(expr,
                                                  infer_frame)
            if expr.ret == "never":
                if self._has_return(expr.body):
                    raise ForgeError("never lambda cannot return; "
                                     "its body must diverge instead",
                                     expr.line, expr.col)
                if not self._body_diverges(expr.body):
                    raise ForgeError("never lambda must end with a "
                                     "diverging statement (fail or a call to a never "
                                     "function); its body can fall off the end",
                                     expr.line, expr.col)
            elif expr.ret != "void":
                if not expr.body.stmts or not isinstance(expr.body.stmts[-1], A.Return):
                    if not self._body_diverges(expr.body):
                        raise ForgeError(f"lambda returns {expr.ret} but its body "
                                         f"does not end with a return; add a return statement "
                                         f"of type {expr.ret} at the end of the lambda",
                                         expr.line, expr.col)
            expr.captures = list(frame["captures"].items())
            expr.fn_type = fn_type_string(
                expr.params, expr.ret,
                needs=getattr(expr, "needs", None),
                fails=(list(expr.fails)
                       if getattr(expr, "fails", None)
                       is not None else ["*"]),
                caps=lambda_cap_row(expr))
            return expr.fn_type
        finally:
            if infer_frame is not None:
                self._ret_infer_stack.pop()
            (self.current_ret, self.current_fn, self.loop_depth,
             self.branch_depth, self.moved, self.moved_fields,
             self.pinned, self.loop_vars, self._for_iterables,
             self.unresolved, self.label_stack, self._loop_info) = saved

    def _check_indirect_args(self, call, fn_type, what):
        """Check a call's args against a fn type (FN-C2).

        Mirrors the direct-call argument loop exactly (empty-array
        resolution, placeholder filling, accepts, sized-literal
        rule). Stamps the fn type on the node for codegen's
        ownership loop and returns the fn type's return type.
        """
        # Top-500 #105: no parameter names exist on a fn type, so
        # a named argument here cannot be resolved.
        if any(isinstance(a, A.NamedArg) for a in call.args):
            raise ForgeError("cannot use named arguments on a function "
                             "value in v1",
                             call.line, call.col)
        params, ret = fn_parts(fn_type)
        if len(call.args) != len(params):
            raise ForgeError(f"{what} takes {len(params)} argument(s), "
                             f"got {len(call.args)}", call.line, call.col)
        for i, (arg, pt) in enumerate(zip(call.args, params, strict=True)):
            t = self.check_expr(arg)
            if (isinstance(arg, A.Var)
                    and self._resolve_empty(arg.name, pt)):
                # A concretely typed parameter constrains an
                # unresolved array argument to the parameter type.
                t = pt
            filled = self.fill_placeholder(t, pt)
            if filled != t:
                if isinstance(arg, A.Call):
                    arg.concrete_type = filled
                t = filled
            if t != pt:
                # Ascription operand: strict accepts(),
                # not accepts_param -- a readonly view
                # ascribed to the mutable type would
                # launder back to mutable through the
                # identity lambda's plain binding.
                callee = getattr(call, "callee", None)
                ascribe = (isinstance(callee, A.Lambda)
                           and getattr(callee, "ascribe",
                                       False))
                arg_ok = (self.accepts(t, pt, arg) if ascribe
                          else self.accepts_param(t, pt, arg))
                if not (isinstance(arg, A.ArrayLit) and not arg.elems and pt.startswith("[") and not (is_sized_array(pt) and sized_len(pt) > 0)) \
                        and not arg_ok \
                        and not self._sized_literal_ok(arg, pt):
                    raise ForgeError(self._literal_fit_msg(arg, pt)
                                     or f"argument {i} of {what} must be {pt}, got {t}"
                                     f"{cast_hint(t, pt)}",
                                     call.line, call.col)
        self._check_mut_exclusivity(
            [(f"argument {i + 1}", pt) for i, pt in enumerate(params)],
            list(call.args), call.line, call.col,
            what=f"call to {what}")
        call.fn_type = fn_type
        return ret

    def check_indirect_call(self, call):
        """handlers[i](x): the callee must be a fn value (FN-C2)."""
        callee_type = self.check_expr(call.callee)
        if not is_fn_type(callee_type):
            raise ForgeError(f"calling a value of type {callee_type} — "
                             f"only a function value can be called",
                             call.line, call.col)
        return self._check_indirect_args(call, callee_type, "indirect call")

    def _resolve_call_args(self, call, fn, defaults, n_required, variadic=-1):
        """Top-500 #105: resolve a call's named arguments against
        the callee's declared parameter names and return the full
        positional list in declared order: positional args fill
        from the left, named args fill their positions, #104
        defaults fill any remaining defaulted position. Raises
        the named errors (positional-after-named, unknown name,
        supplied twice, too many args in the #104 message shape,
        missing required argument naming the parameter). Only
        called when the call carries at least one NamedArg — a
        purely positional call keeps the pre-#105 arity path
        byte-identical.
        Top-500 #106: when `variadic` >= 0 the last parameter
        is a `...T` pack. Positional args beyond the fixed
        params become the pack (bundled into one ArrayLit at
        the pack slot, stamped with the declared element type);
        there is no upper bound, so the over-arity check does
        not apply — a named arg duplicating a positional fixed
        slot, or naming an unknown parameter, still raises its
        own error. A named arg for the variadic parameter
        itself raises "cannot supply variadic parameter 'X' by
        name in v1". Also used for purely positional variadic
        calls (the caller checks the "at least R" arity first,
        so a missing required fixed param is unreachable here).
        """
        params = fn.params
        n = len(params)
        pos = []
        named = {}
        seen_named = False
        for a in call.args:
            if isinstance(a, A.NamedArg):
                seen_named = True
                if a.name in named:
                    raise ForgeError(f"parameter '{a.name}' supplied twice",
                                     a.line, a.col)
                named[a.name] = a
            else:
                if seen_named:
                    raise ForgeError("positional argument after named arguments",
                                     a.line, a.col)
                pos.append(a)
        if variadic >= 0:
            n_fixed = variadic
            elem = params[variadic][1]
            elem = elem[1:-1] if elem.startswith("[") and elem.endswith("]") else elem
            if params[variadic][0] in named:
                raise ForgeError(
                    f"cannot supply variadic parameter '{params[variadic][0]}' "
                    "by name in v1",
                    named[params[variadic][0]].line,
                    named[params[variadic][0]].col)
            supplied = [None] * n_fixed
            for i, a in enumerate(pos[:n_fixed]):
                supplied[i] = a
            for name, a in named.items():
                idx = None
                for i in range(n_fixed):
                    if params[i][0] == name:
                        idx = i
                        break
                if idx is None:
                    raise ForgeError(f"no parameter named '{name}' in '{call.name}'",
                                     a.line, a.col)
                if supplied[idx] is not None:
                    raise ForgeError(f"parameter '{name}' supplied twice",
                                     a.line, a.col)
                supplied[idx] = a.expr
            resolved = []
            for i in range(n_fixed):
                if supplied[i] is not None:
                    resolved.append(supplied[i])
                elif defaults[i] is not None:
                    resolved.append(defaults[i])
                else:
                    raise ForgeError(f"missing required argument '{params[i][0]}' of '{call.name}'",
                                     call.line, call.col)
            pack = pos[n_fixed:]
            if len(pack) == 1 and isinstance(pack[0], A.Spread):
                # Top-500 #485: `f(...xs)` -- the spread
                # array is the pack value itself.
                resolved.append(pack[0].expr)
                return resolved
            if pack:
                pline, pcol = pack[0].line, pack[0].col
            else:
                pline, pcol = call.line, call.col
            resolved.append(A.ArrayLit(pack, pline, pcol, elem_type=elem))
            return resolved
        supplied = [None] * n
        for i, a in enumerate(pos):
            if i < n:
                supplied[i] = a
        # Arity first (before name resolution): with named args
        # present, an over-arity call is otherwise always a
        # duplicate or an unknown name, so the #104 arity message
        # would be unreachable — and F8 pins the arity case.
        n_supplied = len(pos) + len(named)
        if n_supplied > n:
            if n_required == n:
                raise ForgeError(f"'{call.name}' takes {n} argument(s), "
                                 f"got {n_supplied}", call.line, call.col)
            raise ForgeError(f"'{call.name}' takes at least {n_required} and at most "
                             f"{n} argument(s), got {n_supplied}",
                             call.line, call.col)
        for name, a in named.items():
            idx = None
            for i, (pn, _pt) in enumerate(params):
                if pn == name:
                    idx = i
                    break
            if idx is None:
                raise ForgeError(f"no parameter named '{name}' in '{call.name}'",
                                 a.line, a.col)
            if supplied[idx] is not None:
                raise ForgeError(f"parameter '{name}' supplied twice",
                                 a.line, a.col)
            supplied[idx] = a.expr
        resolved = []
        for i, (pn, _pt) in enumerate(params):
            if supplied[i] is not None:
                resolved.append(supplied[i])
            elif defaults[i] is not None:
                resolved.append(defaults[i])
            else:
                raise ForgeError(f"missing required argument '{pn}' of '{call.name}'",
                                 call.line, call.col)
        return resolved

    def _check_pack_elements(self, call, elem, pack_elems, variadic):
        """Top-500 #106: check each pack element of a NON-generic
        variadic call against the declared element type, in call
        order. A wrong element type names its 1-based call
        position ("argument 3 of 'sum' has type str, expected
        int"); passing one array where the pack is expected
        names the v1 rule. Mirrors the fixed-arg loop below
        (empty-literal hole, _resolve_empty, fill_placeholder,
        accepts, sized-literal, literal-fit message)."""
        for j, e in enumerate(pack_elems):
            pos = variadic + j + 1
            t = self.check_expr(e)
            if (isinstance(e, A.Var)
                    and self._resolve_empty(e.name, elem)):
                t = elem
            filled = self.fill_placeholder(t, elem)
            if filled != t:
                if isinstance(e, A.Call):
                    e.concrete_type = filled
                t = filled
            if t != elem:
                if (isinstance(e, A.ArrayLit) and not e.elems and elem.startswith("[")
                        and not (is_sized_array(elem) and sized_len(elem) > 0)):
                    continue
                if t == "[" + elem + "]" and not elem.startswith("["):
                    raise ForgeError("cannot pass an array as a variadic pack in v1 "
                                     "— pass the elements, or use a [T] parameter",
                                     e.line, e.col)
                if not self.accepts(t, elem, e) \
                        and not self._sized_literal_ok(e, elem):
                    raise ForgeError(self._literal_fit_msg(e, elem)
                                     or f"argument {pos} of '{call.name}' has type {t}, "
                                     f"expected {elem}"
                                     f"{cast_hint(t, elem)}",
                                     e.line, e.col)

    def _check_pack_elem_generic(self, call, elem, e, pos, bindings,
                                 type_params, soft=False):
        """Top-500 #106: check one pack element of a GENERIC
        variadic call and unify its type against the pack
        element pattern (fixed args already bound the shared
        bindings). Returns True when the element unifies; when
        soft, a unify failure returns False instead of raising
        (the caller-itself-generic branch reports the generic
        message). The array-as-pack error always raises."""
        t = self.check_expr(e)
        if contains_type_param(t, self.current_type_params):
            raise ForgeError("generic function cannot be called with an abstract type",
                             e.line, e.col)
        if elem in type_params and t.startswith("["):
            raise ForgeError("cannot pass an array as a variadic pack in v1 "
                             "— pass the elements, or use a [T] parameter",
                             e.line, e.col)
        if t == "[" + elem + "]" and not elem.startswith("["):
            raise ForgeError("cannot pass an array as a variadic pack in v1 "
                             "— pass the elements, or use a [T] parameter",
                             e.line, e.col)
        if not unify(elem, t, bindings, type_params):
            if soft:
                return False
            raise ForgeError(f"argument {pos} of '{call.name}' has type {t}, "
                             f"expected {substitute_type(elem, bindings)}",
                             e.line, e.col)
        return True

    def underlying_newtype(self, t):
        """Resolve a newtype chain to its ultimate underlying type."""
        targets = getattr(self, "newtype_targets", {})
        seen = set()
        while t in targets and t not in seen:
            seen.add(t)
            t = targets[t]
        return t

    def _op_is_struct(self, t):
        """#109: a struct receiver (plain or generic
        instantiation) may define operator methods."""
        return t.split("<")[0] in self.structs

    def _op_reject_kind(self, t):
        """#109 named v1 receiver kinds, or "" if none."""
        if is_opaque_type(t):
            return "opaque"
        if t.split("<")[0] in self.enums:
            return "enum"
        if is_union_type(t):
            return "union"
        if is_tuple_type(t):
            return "tuple"
        if t.startswith("["):
            return "array"
        return ""

    def _check_operator(self, node, lt, rt):
        """Resolve a struct operator to its method (#109).

        node is a BinOp (rt is the right type) or a unary
        UnaryOp "-" (rt None, method neg). Resolution is the
        ordinary method resolution -- real operator-method
        overload group plus visible extension impls, exact
        match, ambiguity an error naming both -- over a
        synthetic MethodCall sharing the already-checked
        operand nodes. The mangled callee is stamped on the
        operator node for infer/codegen/effects, exactly
        like MethodCall.resolved (#108).
        """
        if getattr(self, "_contract_clause", None):
            raise ForgeError(
                "operator methods are not supported in "
                "contract clauses in v1 (clauses must be pure; "
                "compare the fields instead)",
                node.line, node.col)
        if rt is None:
            method = "neg"
            synth = A.MethodCall(node.expr, method, [],
                                 node.line, node.col)
            arg_types = []
            shown = f"operator '-' on '{lt}'"
        else:
            method = OPERATOR_METHODS[node.op]
            synth = A.MethodCall(node.left, method,
                                 [node.right],
                                 node.line, node.col)
            arg_types = [rt]
            shown = f"operator '{node.op}' on '{lt}' and '{rt}'"
        try:
            ret = self._check_method_call_resolved(
                synth, lt, arg_types=arg_types)
        except ForgeError as e:
            if "has no method" in e.message or \
                    "no methods on type" in e.message:
                if method == "cmp":
                    raise ForgeError(
                        f"{shown} needs a cmp method returning "
                        f"int on '{lt}' (ordering desugars "
                        f"through cmp in v1; define "
                        f"fn cmp(self, other: {rt}) -> int in "
                        f"impl {lt.split('<')[0]}): {e.message}",
                        node.line, node.col) from None
                raise ForgeError(
                    f"{shown} is not defined in v1 (define "
                    f"fn {method}(self"
                    f"{'' if rt is None else ', other: ' + rt}) "
                    f"in impl {lt.split('<')[0]}): {e.message}",
                    node.line, node.col) from None
            raise ForgeError(f"{shown}: {e.message}",
                             node.line, node.col) from None
        node.resolved = synth.resolved
        # #111: a promoted operator method rewrote the
        # synthetic receiver to the explicit embedded path;
        # the operator node must carry that operand so
        # infer/codegen pass the embedded value, not the
        # whole outer struct.
        if rt is None:
            node.expr = synth.base
        else:
            node.left = synth.base
        if method == "eq":
            if ret != "bool":
                raise ForgeError(
                    f"{shown} needs the eq method on '{lt}' to "
                    f"return bool, got {ret}",
                    node.line, node.col)
            return "bool"
        if method == "cmp":
            if ret != "int":
                raise ForgeError(
                    f"{shown} needs the cmp method on '{lt}' "
                    f"to return int, got {ret}",
                    node.line, node.col)
            return "bool"
        if ret == "void":
            raise ForgeError(
                f"{shown} needs the {method} method on '{lt}' "
                f"to return a value, got void",
                node.line, node.col)
        return ret

    def _binop_operator(self, node, lt, rt):
        # Top-500 #109: struct operator overloading. A struct
        # left operand resolves through its operator method;
        # a struct right operand with a non-struct left is
        # the named no-commuted-form limit; enum/opaque/
        # union/tuple/array receivers are named v1
        # rejections (built-in meanings are fixed). && / ||
        # are never overloadable. Returns the result type,
        # or None for a built-in operator meaning.
        op = node.op
        if op in OPERATOR_METHODS:
            if self._op_is_struct(lt):
                return self._check_operator(node, lt, rt)
            if self._op_is_struct(rt):
                raise ForgeError(
                    f"operator '{op}' on '{lt}' and '{rt}' is "
                    f"not defined in v1: there is no automatic "
                    f"commuted form (define the operator method "
                    f"on '{rt.split('<')[0]}' and put the struct "
                    f"on the left)",
                    node.line, node.col)
            kind = self._op_reject_kind(lt)
            if kind and not (kind == "enum" and op in ("==", "!=")
                             and lt == rt):
                raise ForgeError(
                    f"operator '{op}' is not supported on "
                    f"{kind} type '{lt}' in v1 (operator "
                    f"overloading is for structs only)",
                    node.line, node.col)
        if op in ("&&", "||") and self._op_is_struct(lt):
            raise ForgeError(
                f"operator '{op}' is not overloadable in v1 "
                f"(short-circuit operators keep their built-in "
                f"bool meaning; got '{lt}')",
                node.line, node.col)
        return None

    def _binop_fixed_adapt(self, node, lt, rt):
        op = node.op
        # An integer literal adapts to the other operand's fixed
        # type when it fits (the same adaptation as let/argument
        # sites). Shifts are excluded: a shift count is a plain
        # int, so it never needs to fit the left type, and its
        # range is checked at runtime instead.
        if lt != rt and op not in ("<<", ">>"):
            for fixed_t, lit_expr in ((lt, node.right), (rt, node.left)):
                if is_fixed_int(fixed_t):
                    v = literal_value(lit_expr)
                    if v is not None:
                        lo, hi = fixed_range(fixed_t)
                        if lo <= v <= hi:
                            if op in ("+", "-", "*", "/", "%", "&", "|", "^"):
                                return fixed_t
                            if op in ("<", "<=", ">", ">=", "==", "!="):
                                return "bool"
                        raise ForgeError(f"integer literal {v} does not fit in {fixed_t}",
                                         node.line, node.col)
        return None

    def check_binop(self, node):
        lt = self.check_expr(node.left)
        rt = self.check_expr(node.right)
        op = node.op
        adapted = self._binop_fixed_adapt(node, lt, rt)
        if adapted is not None:
            return adapted
        dispatched = self._binop_operator(node, lt, rt)
        if dispatched is not None:
            return dispatched
        if op in ("+", "-", "*", "/", "%"):
            if op == "+" and lt == "str" and rt == "str":
                return "str"
            if op == "%" and lt == "int" and rt == "int":
                return "int"
            if op == "%" and lt == rt and is_fixed_int(lt):
                return lt
            if op in ("+", "-", "*", "/") and lt == rt and (lt in ("int", "float")
                                                             or is_fixed_int(lt)):
                return lt
            raise ForgeError(f"operator '{op}' needs matching int or float operands "
                             f"(or str + str), got {lt} and {rt}", node.line, node.col)
        if op in ("<", "<=", ">", ">="):
            if lt == rt and (lt in ("int", "float", "str") or is_fixed_int(lt)):
                return "bool"
            raise ForgeError(f"operator '{op}' needs matching int, float, or str operands, "
                             f"got {lt} and {rt}", node.line, node.col)
        if op in ("==", "!="):
            if lt == rt and (lt in ("int", "float", "bool", "str")
                             or is_fixed_int(lt) or lt in self.enums):
                return "bool"
            if lt == rt and is_fn_type(lt):
                # Fn values compare as C pointers (Top-500 #103,
                # FN-C3): same fn type only, no subtyping.
                return "bool"
            # Same-newtype equality, when the underlying type is
            # itself comparable. Ordering and arithmetic still need
            # an explicit cast out: distinctness is about mixing
            # types, not about comparing identical ones.
            if lt == rt and lt in getattr(self, "newtypes", set()):
                under = self.underlying_newtype(lt)
                if under in ("int", "float", "bool", "str") or under in self.enums:
                    return "bool"
            raise ForgeError(f"operator '{op}' needs matching int, float, bool, str or enum "
                             f"operands, got {lt} and {rt}", node.line, node.col)
        if op in ("&&", "||"):
            if lt == "bool" and rt == "bool":
                return "bool"
            raise ForgeError(f"operator '{op}' needs bool operands, got {lt} and {rt}",
                             node.line, node.col)
        if op in ("&", "|", "^", "<<", ">>"):
            if lt == "int" and rt == "int":
                return "int"
            if op in ("&", "|", "^") and lt == rt and is_fixed_int(lt):
                return lt
            if op in ("<<", ">>") and is_fixed_int(lt) and (rt == "int" or rt == lt):
                # Shifts take a plain int count or the same width.
                return lt
            raise ForgeError(f"operator '{op}' needs int operands, got {lt} and {rt}",
                             node.line, node.col)
        raise ForgeError(f"unknown operator '{op}'", node.line, node.col)


def check(program, require_main=True, freestanding=False, dump_error_sets=False,
          target=None, dump_tail_calls=False, dump_contracts=False,
          dump_effects=False, dump_assurance=False,
          dump_capabilities=False):
    Checker(program, freestanding,
            dump_error_sets=dump_error_sets,
            target=target,
            dump_tail_calls=dump_tail_calls,
            dump_contracts=dump_contracts,
            dump_effects=dump_effects,
            dump_assurance=dump_assurance,
            dump_capabilities=dump_capabilities).check(
                require_main=require_main)


def check_multi(program, require_main=True, freestanding=False,
                target="native", mode="safe", max_errors=20):
    """Non-fatal checker entry point returning (effect_levels, capability_sets, errors)."""
    tgt = (make_target(target, mode=mode, freestanding=freestanding)
           if isinstance(target, str) else target)
    return Checker(program, freestanding, target=tgt).check_multi(
        require_main=require_main, max_errors=max_errors)


_EXPR_CHECKERS = {
    A.NamedExpr: Checker._check_expr_named_expr,
    A.IntLit: Checker._check_expr_int_lit,
    A.FloatLit: Checker._check_expr_float_lit,
    A.StrLit: Checker._check_expr_str_lit,
    A.BoolLit: Checker._check_expr_bool_lit,
    A.Var: Checker._check_expr_var,
    A.ArrayLit: Checker._check_expr_array_lit,
    A.TupleLit: Checker._check_expr_tuple_lit,
    A.TupleIndex: Checker._check_expr_tuple_index,
    A.RangeLit: Checker._check_expr_range_lit,
    A.StructLit: Checker._check_expr_struct_lit,
    A.FieldAccess: Checker._check_expr_field_access,
    A.Index: Checker._check_expr_index,
    A.Cast: Checker._check_expr_cast,
    A.Try: Checker._check_expr_try,
    A.UnaryOp: Checker._check_expr_unary_op,
    A.BinOp: Checker._check_expr_bin_op,
    A.MethodCall: Checker._check_expr_method_call,
    A.IndirectCall: Checker._check_expr_indirect_call,
    A.Lambda: Checker._check_expr_lambda,
    A.Call: Checker._check_expr_call,
    A.Spread: Checker._check_expr_spread,
}
