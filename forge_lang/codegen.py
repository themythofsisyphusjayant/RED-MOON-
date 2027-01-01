"""Qasida -> C code generator.

Safe mode (default): checked int arithmetic, bounds-checked indexing,
-O2 -march=native in the driver (use --portable to omit -march=native
when shipping the binary to another machine).
Fast mode (--mode fast): unchecked arithmetic/indexing, -O3 -march=native
in the driver, for C++-style microsecond-latency work. Fast mode is an
explicit opt-in: it can wrap, crash on division by zero, and read out
of bounds, exactly like unchecked C/C++.
Arrays are contiguous C arrays (good for cache and auto-vectorisation),
shared by reference on assignment, like Python lists.
"""

import os
import re

from . import ast_nodes as A
from .codegen_expr import CodegenExprMixin
from .codegen_stmt import CodegenStmtMixin
from .errors import ForgeError
from .fixedints import (
    FIXED_C_TYPES,
    FIXED_WIDTHS,
    fixed_range,
    is_fixed_int,
)
from .fntypes import is_fn_type
from .generics import mangle_type, parse_generic
from .opaques import impls_for_trait, is_opaque_type, opaque_c_name, opaque_trait
from .readonly import is_readonly, readonly_inner
from .sizedarrays import is_sized_array, sized_elem, sized_len

# tuple_c_name has exactly one definition (.tuples) and one import
# here; local re-imports that shadowed it were removed 22 Dec 2026.
from .tuples import is_tuple_type, tuple_c_name, tuple_elems
from .unions import is_union_type, union_c_name, union_members, union_str_index

C_SCALAR = {"int": "long long", "float": "double", "bool": "bool", "str": "char *", "void": "void",
            "never": "char", "range": "ForgeRange"}
C_SCALAR.update(FIXED_C_TYPES)
ARRAY_STRUCT = {"int": "ForgeIntArray", "float": "ForgeFloatArray",
                "bool": "ForgeBoolArray", "str": "ForgeStrArray"}
ARRAY_ELEM_C = {"int": "long long", "float": "double", "bool": "bool", "str": "char *"}
PUSH_FN = {"int": "forge_int_push", "float": "forge_float_push",
           "bool": "forge_bool_push", "str": "forge_str_push"}
GET_FN = {"int": "forge_int_get", "float": "forge_float_get",
          "bool": "forge_bool_get", "str": "forge_str_get"}
SET_FN = {"int": "forge_int_set", "float": "forge_float_set",
          "bool": "forge_bool_set", "str": "forge_str_set"}

def _load_runtime_header(name):
    """Load a C runtime header from forge_lang/runtime/ (audit item 8:
    the runtime used to live as ~1,400 lines of embedded strings in
    this file; it now lives in external .h files so the Python and
    hosted compilers share one copy)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "runtime", name)
    with open(path, encoding="utf-8") as f:
        return f.read()


HEADER = _load_runtime_header("native.h")


# Freestanding prelude (Phase C): NO libc at all. Only <stdint.h>
# and <stdbool.h>, which are freestanding-compatible headers: they
# define types, not linkable symbols. Checked arithmetic via gcc
# builtins (no libm, no libc). forge_fail halts: there is no OS
# to exit to. Array struct types are included so unused array/str
# parameters still declare, but no allocator exists: strings and
# arrays have no values in freestanding v1 (see the gen_expr guard).
FREESTANDING_HEADER = _load_runtime_header("freestanding.h")


def c_type(t, newtype_map=None):
    # Newtypes map to their underlying C type: a newtype value IS
    # its underlying value at runtime; only the checker keeps them
    # apart. Callers pass the compilation's newtype map explicitly
    # (Codegen._c_type supplies self.newtype_targets) so concurrent
    # compilations cannot clobber each other.
    t = _resolve_newtype(t, newtype_map)
    from .fntypes import fn_closure_name, is_fn_type
    if is_fn_type(t):
        # A fn value is a closure struct {fn, env}, named by its
        # typedef (Top-500 #101); the trampoline typedef
        # (fn_c_name) is the fn field's type. generate() emits
        # both typedefs before any use.
        return fn_closure_name(t)
    if is_union_type(t):
        return union_c_name(t)
    if is_opaque_type(t):
        return opaque_c_name(t)
    if t in C_SCALAR:
        return C_SCALAR[t]
    from .readonly import is_mut_param, is_readonly, mut_inner, readonly_inner
    if is_mut_param(t) or is_readonly(t):
        # Mut marker / readonly view share the array C layout.
        inner = mut_inner(t) if is_mut_param(t) else readonly_inner(t)
        return c_type(inner, newtype_map)
    from .tuples import is_tuple_type
    if is_tuple_type(t):
        return tuple_c_name(t)
    if t.startswith("[") and t.endswith("]"):
        from .sizedarrays import is_sized_array, sized_elem
        if is_sized_array(t):
            # v1 representation is the dynamic array of the same
            # element type; the size lives in the type, not the C
            # layout, so every downstream use sees the dynamic form.
            return c_type(f"[{sized_elem(t)}]", newtype_map)
        inner = t[1:-1]
        if inner in ARRAY_STRUCT:
            return ARRAY_STRUCT[inner]
        if inner == "?":
            return t
        if is_fixed_int(inner):
            # Arrays of fixed-width integers are a later slice:
            # their element helpers do not exist yet.
            raise ForgeError(f"arrays of {inner} are not supported in v1")
        if is_fn_type(inner):
            # Array of closure values: the element is the closure
            # struct (Top-500 #101); the array frees each element's
            # env per element (array_free_code's fn branch).
            return f"ForgeArray_{fn_closure_name(inner)}"
        if inner.startswith("["):
            # Nested array: ForgeArray_<inner C array type>.
            return f"ForgeArray_{c_type(inner, newtype_map)}"
        if "<" in inner:
            from .generics import mangle_type
            return f"ForgeArray_{mangle_type(inner)}"
        return f"ForgeArray_{inner}"
    # Generic struct types use their mangled concrete name.
    if "<" in t:
        from .generics import mangle_type
        return mangle_type(t)
    # Struct types use their typedef name directly.
    return t


def elem_of(arr_type):
    from .sizedarrays import array_elem
    return array_elem(arr_type) if arr_type.startswith("[") else "int"


def _resolve_newtype(t, newtype_map=None):
    if newtype_map and t in newtype_map:
        return _resolve_newtype(newtype_map[t], newtype_map)
    from .readonly import is_readonly, readonly_inner
    if is_readonly(t):
        return f"readonly {_resolve_newtype(readonly_inner(t), newtype_map)}"
    if t.startswith("[") and t.endswith("]"):
        from .sizedarrays import is_sized_array, sized_elem, sized_len
        if is_sized_array(t):
            return f"[{_resolve_newtype(sized_elem(t), newtype_map)}; {sized_len(t)}]"
        return "[" + _resolve_newtype(t[1:-1], newtype_map) + "]"
    if "<" in t:
        from .generics import parse_generic
        g = parse_generic(t)
        if g is not None:
            base, args = g
            return base + "<" + ", ".join(_resolve_newtype(a, newtype_map) for a in args) + ">"
    return t


class Codegen(CodegenStmtMixin, CodegenExprMixin):
    def __init__(self, program, mode="safe", debug=False, freestanding=False,
                 no_bounds_checks=False, no_overflow_checks=False):
        self.program = program
        self.mode = mode
        self.freestanding = freestanding
        # Fix 1 B0 (measurement toggles, hidden): safe mode only.
        # In --mode fast both are no-ops (all checks already off).
        self.no_bounds_checks = no_bounds_checks
        self.no_overflow_checks = no_overflow_checks
        # --debug: emit #line directives mapping
        # generated C back to .fg files/lines, so
        # gdb (and readelf's line table) step through
        # Qasida source instead of generated C.
        self.debug = debug
        self.current_file = ""
        self.func_ret = {fn.name: fn.ret for fn in program.funcs}
        self.func_params = {fn.name: list(fn.params) for fn in program.funcs}
        # Top-500 #104: default argument literals, parallel to
        # func_params (None per param without a default).
        self.func_defaults = {
            fn.name: list(getattr(fn, "defaults", None)
                          or [None] * len(fn.params))
            for fn in program.funcs}
        # Top-500 #106: index of the variadic parameter per
        # function (-1 when none). Codegen bundles the pack via
        # resolve_call_args; instantiated specs (deepcopies)
        # carry the field.
        self.func_variadic = {
            fn.name: getattr(fn, "variadic", -1)
            for fn in program.funcs}
        self.func_is_extern = {fn.name: bool(getattr(fn, "is_extern", False))
                               for fn in program.funcs}
        # Mut parameters are true inouts: infer's
        # strip_mut_params recorded fn.mut_params =
        # [(name, inner_type)] and stripped fn.params to the
        # plain types. func_mut_idx maps callee name ->
        # {param index: inner_type} for call lowering;
        # _mut_params is the current function's
        # {name: inner_type} (empty in lambda trampolines,
        # where mut parameters are checker-rejected).
        self.func_mut_idx = {}
        for fn in program.funcs:
            mut = getattr(fn, "mut_params", None) or []
            if mut:
                names = {pn for pn, _pt in fn.params}
                self.func_mut_idx[fn.name] = {
                    i: dict(mut)[pn]
                    for i, (pn, _pt) in enumerate(fn.params)
                    if pn in dict(mut) and pn in names}
        self._mut_params = {}
        # Contracts v1: function objects by name (clauses, origin
        # display name), the function being generated, and whether
        # clause emission is inside ensures (result -> __forge_ret).
        self.func_contracts = {fn.name: fn for fn in program.funcs}
        self._current_contract_fn = None
        self._in_ensures = False
        # Old/new v1: canonical old(expr) text -> snapshot temp
        # name, for the function being generated.
        self._old_temps = {}
        # Invariants v1: invariant struct defs by name, and the
        # clause-generation mapping (bare field name -> field
        # read on _inv_base) while an invariant clause is being
        # generated.
        self.struct_invariants = {
            sd.name: sd for sd in
            (getattr(program, "structs", None) or [])
            if getattr(sd, "invariant", None) is not None}
        self._inv_base = None
        self._inv_fields = set()
        self.try_counter = 0
        self.assign_counter = 0
        self.owned_stack = [{}]
        self.moved_fields = set()
        self.structs = {sd.name: dict(sd.fields)
                        for sd in (getattr(program, "structs", None) or [])}
        self.newtype_targets = {nd.name: nd.target
                                for nd in (getattr(program, "newtypes", None) or [])}
        self.enums = {ed.name: list(ed.variants)
                      for ed in (getattr(program, "enums", None) or [])}
        self.enum_templates = {}
        for ed in (getattr(program, "enums", None) or []):
            payloads = getattr(ed, "variant_payloads", None) or {}
            self.enum_templates[ed.name] = (
                list(getattr(ed, "type_params", None) or []),
                {v: payloads.get(v) for v in ed.variants},
                list(ed.variants))
        self.lines = []
        self.indent = 0
        self.arr_counter = 0
        self.loop_counter = 0
        self.loop_frames = []
        # Top-500 #62: parallel to loop_frames — the Qasida label of
        # each active loop (None when unlabeled), and the C `goto`
        # target names for its end / continue (None when unlabeled).
        # loop_label_counter is program-wide (never reset): the C
        # labels must be unique within each emitted C function, and
        # a monotone counter guarantees that.
        self.loop_labels = []
        self.loop_end_labels = []
        self.loop_cont_labels = []
        self.loop_label_counter = 0
        self.spawn_counter = 0
        self.current_fn = None
        # Closure state (Top-500 #101): `_cap_stack` holds one
        # capture map per lambda body being generated (a map from
        # captured name to its env-field C code, e.g. "__forge_e->x");
        # it is empty while generating plain function bodies.
        # `_shadow_stack` is a stack of sets, one per block scope
        # currently being generated (pushed by gen_block); a name in
        # any frame shadows a capture of the same name. Both are
        # reset by gen_lambda_trampoline for each trampoline.
        # `_lambda_ids` maps a Lambda node to its index in
        # find_lambdas (its id in emitted C names); `_lambda_enclosing`
        # maps it to its enclosing function (for #line file info).
        self._cap_stack = []
        self._shadow_stack = []
        # Top-500 #70: one bool per block scope currently being
        # generated (pushed by gen_block, alongside _shadow_stack):
        # True once this block has declared `__forge_ret` (a
        # Return with a value). A second Return in the SAME block
        # assigns to it instead of redeclaring it — two plain
        # top-level returns otherwise redefine it and cc rejects
        # the program (pre-existing; a spliced-in comptime-if
        # return newly exposes it in a reachable way). A single
        # return per block emits byte-identical C to before.
        self._ret_declared_stack = []
        self._lambda_ids = {}
        self._lambda_enclosing = {}
        self._types = {}
        # Check-elimination state (native codegen only, safe mode only
        # for the checks themselves; the state is reset per statement
        # for the duplicate cache and per function for the facts).
        # _check_cache: identical checked operations already proven
        # in-bounds / non-overflowing within the current statement,
        # so a repeat may use the unchecked (fast-mode) emission.
        # _facts: int variable intervals proven by if-guards, used to
        # skip overflow/div-zero checks that cannot fire.
        # _let_stack: names bound by `let` inside each open branch,
        # so a branch-local binding never leaks into join facts.
        self._check_cache = {}
        self._facts = {}
        self._let_stack = []
        # Fix 1 B1: loop-proof results (loopproof.py), populated
        # by generate(); empty until then (no proof => checks stay).
        self._fix1_covered = set()
        self._fix1_guards = {}
        # Fix 2 ivdep: While loops proven non-aliasing (loopproof.py
        # analyze_ivdep), populated by generate(); empty until then
        # (no proof => no pragma).
        self._ivdep_loops = set()
        # Fix 1 B2: BinOp nodes whose checked helper may drop (R2
        # '%', R3 '*' and '+'), and straight-line R5 guards that
        # ride with their Index node (see loopproof.py).
        self._fix1_plain = set()
        self._fix1_idx_guards = {}
        # PERF2 hoisted restrict data/len pointers (loopproof.py
        # analyze_hoists), populated by generate().
        self._hoists = {}
        self._hoist_index = {}
        self._hoist_len = {}
        # Structured concurrency: open scopes as (start-variable,
        # loop depth at entry). A scope joins every task spawned
        # while it is open (watermark into forge_threads); the
        # joined flags keep nested scopes and the main-exit join
        # from joining any thread twice.
        self.scope_stack = []
        self.scope_counter = 0

    def _c_type(self, t):
        """Lower a Qasida type name to its C type using this instance's newtypes."""
        return c_type(t, self.newtype_targets)

    def _is_mut_var(self, name):
        """True when `name` currently resolves to a mut
        parameter of the function being generated (not a
        shadowing let/for/match binding, not a capture)."""
        if name not in self._mut_params:
            return False
        if self._capture_code(name) is not None:
            return False
        return not any(name in frame
                       for frame in self._shadow_stack)

    def _is_place(self, expr):
        """A place whose address can be taken for a mut
        argument: a variable, or a field/index/tuple slot
        of a place. Anything else (literal, call result,
        cast) binds to a temporary at the call site."""
        if isinstance(expr, A.Var):
            return True
        if isinstance(expr, (A.FieldAccess, A.Index,
                             A.TupleIndex)):
            return self._is_place(expr.base)
        return False

    def _place_addr(self, expr):
        """C pointer to a place, for a mut argument. An
        index place bounds-checks once (safe mode) before
        taking the element address."""
        if isinstance(expr, A.Var):
            return f"&({self.gen_expr(expr)})"
        if isinstance(expr, A.FieldAccess):
            return f"&(({self._place_addr(expr.base)})->{expr.field})"
        if isinstance(expr, A.TupleIndex):
            return f"&(({self._place_addr(expr.base)})->_{expr.index})"
        # Index place.
        base_addr = self._place_addr(expr.base)
        idx_code = self.gen_expr(expr.index)
        self.assign_counter += 1
        n = self.assign_counter
        base_t = self._c_type(self.expr_type(expr.base))
        check = ""
        # Always check in safe mode (no contract-proof elision
        # for a place address; mirrors selfhost cg_place_addr).
        if self._bounds_on:
            check = (f"if (__forge_muti{n} < 0 || "
                     f"__forge_muti{n} >= __forge_mutb{n}->len) "
                     f"forge_fail_oob_loc(\"array\", "
                     f"__forge_muti{n}, __forge_mutb{n}->len"
                     f"{self.trap_loc_args(expr)}); ")
        return (f"({{ {base_t} *__forge_mutb{n} = {base_addr}; "
                f"long long __forge_muti{n} = {idx_code}; "
                f"{check}"
                f"&(__forge_mutb{n}->data[__forge_muti{n}]); }})")

    def _mut_arg_code(self, arg, inner_t):
        """Argument code for a mut parameter: the address
        of the caller's place. Non-place arguments are
        replaced by a temporary variable before this runs
        (see _wrap_mut_temps), so arg is always a place."""
        return self._place_addr(arg)

    def _wrap_mut_temps(self, expr, params, mut_idx, make_code,
                        ret_type):
        """Call lowering with mut arguments. A place
        argument passes its address (write-back reaches
        the caller); a non-place argument binds to an
        owned temporary, passes its address, and frees the
        temporary after the call (write-back discarded).
        make_code(replaced_expr) emits the call itself."""
        if not mut_idx:
            return make_code(expr)
        args = list(expr.args)
        binds = []
        frees = []
        changed = False
        for i, inner_t in sorted(mut_idx.items()):
            if i >= len(args) or self._is_place(args[i]):
                continue
            arg = args[i]
            code = self.gen_expr(arg)
            self.assign_counter += 1
            n = self.assign_counter
            temp = f"__forge_mutarg{n}"
            binds.append(f"{self._c_type(inner_t)} {temp} = {code};")
            if self.is_array_type(inner_t):
                if not self.is_fresh_array(arg):
                    binds.append(f"forge_arr_inc({temp}.ref);")
                frees.append(self.array_free_code(temp, inner_t))
            elif self.is_struct_type(inner_t):
                if not self.is_fresh_struct(arg):
                    own = self.struct_own_code(temp, inner_t)
                    if own:
                        binds.append(own)
                free = self.struct_free_code(temp, inner_t)
                if free:
                    frees.append(free)
            args[i] = A.Var(temp, arg.line, arg.col)
            changed = True
        if not changed:
            return make_code(expr)
        import copy
        replaced = copy.copy(expr)
        replaced.args = args
        call_code = make_code(replaced)
        bind_code = " ".join(binds)
        free_code = " ".join(frees)
        if ret_type == "void":
            return f"({{ {bind_code} {call_code}; {free_code} }})"
        self.assign_counter += 1
        n = self.assign_counter
        return (f"({{ {bind_code} "
                f"{self._c_type(ret_type)} __forge_mutres{n} = "
                f"{call_code}; {free_code} "
                f"__forge_mutres{n}; }})")

    def _subtree_has_index(self, node):
        """True if the AST subtree contains an Index (a possible
        bounds trap whose order against a sibling argument's
        side effects is observable)."""
        if isinstance(node, A.Index):
            return True
        if isinstance(node, (list, tuple)):
            return any(self._subtree_has_index(x) for x in node)
        if isinstance(node, dict):
            return any(self._subtree_has_index(v)
                       for v in node.values())
        if hasattr(node, "__dict__"):
            return any(self._subtree_has_index(v)
                       for v in vars(node).values())
        return False

    def _arg_seq_needed(self, args):
        """True when call arguments must be sequenced into
        temporaries left-to-right. C leaves argument evaluation
        order unspecified (gcc evaluates right-to-left), so a
        call like println(grow(a), len(a), a[2]) read the stale
        length and trapped on a[2] before grow ran. Sequencing
        is only needed with 2+ arguments when one of them can
        have an observable effect (a call) or trap (an index);
        pure argument lists keep the plain C call, byte for
        byte. Mirrors cg_arg_seq_needed in selfhost_codegen.fg."""
        return len(args) >= 2 and any(
            self._expr_has_call(a) or self._subtree_has_index(a)
            for a in args)

    def _sequence_args(self, args, param_types, mut_idx,
                       arg_codes):
        """Bind each argument code to a temporary in source
        order, returning (binds, use_codes). Ownership is
        unchanged: arg_codes already carry the own/copy/inc
        conversion for the callee, and the temporary simply
        forwards that value, so nothing is freed here. A mut
        argument binds its place address. Returns (None,
        arg_codes) when sequencing is not needed or a type is
        unknown. Mirrors cg_sequence_args."""
        if not self._arg_seq_needed(args):
            return None, arg_codes
        if len(param_types) < len(arg_codes):
            return None, arg_codes
        ctypes = []
        for i in range(len(arg_codes)):
            if mut_idx and i in mut_idx:
                ctype = f"{self._c_type(mut_idx[i])} *"
            else:
                ctype = self._c_type(param_types[i])
            if not ctype or ctype == "void":
                return None, arg_codes
            ctypes.append(ctype)
        binds = []
        use = []
        for ctype, code in zip(ctypes, arg_codes, strict=True):
            self.assign_counter += 1
            n = self.assign_counter
            temp = f"__forge_seq{n}"
            binds.append(f"{ctype} {temp} = {code};")
            use.append(temp)
        return binds, use

    def _wrap_sequenced_call(self, binds, call_code, ret_type):
        """Wrap a call whose arguments were sequenced by
        _sequence_args in a statement expression: binds run
        left-to-right, then the call. Mirrors
        cg_wrap_sequenced_call."""
        if not binds:
            return call_code
        bind_code = " ".join(binds)
        if ret_type == "void":
            return f"({{ {bind_code} {call_code}; }})"
        self.assign_counter += 1
        n = self.assign_counter
        return (f"({{ {bind_code} "
                f"{self._c_type(ret_type)} __forge_seqres{n} = "
                f"{call_code}; __forge_seqres{n}; }})")

    @property
    def _bounds_on(self):
        """True when array/string bounds checks are emitted (safe
        mode with the --no-bounds-checks toggle off)."""
        return self.mode == "safe" and not self.no_bounds_checks

    def _bounds_on_for(self, expr):
        """Bounds checks for one Index node: off when the contract
        prover discharged this access (requires/guard facts)."""
        return self._bounds_on and not getattr(
            expr, "_contract_proved", False)

    @property
    def _overflow_on(self):
        """True when int +,-,* / unary - overflow checks are emitted
        (safe mode with the --no-overflow-checks toggle off)."""
        return self.mode == "safe" and not self.no_overflow_checks

    def owned_add(self, name, typ="str"):
        self.owned_stack[-1][name] = typ

    def moved_flag(self, name):
        """C variable holding a variable's runtime moved flag
        (move v2): 1 once a conditional move of it has run."""
        return f"__forge_moved_{name}"

    def _field_path(self, expr):
        """Dotted path for a field access rooted at a variable,
        or None for any other base (mirrors checker)."""
        parts = []
        node = expr
        while isinstance(node, A.FieldAccess):
            parts.append(node.field)
            node = node.base
        if not isinstance(node, A.Var):
            return None
        parts.append(node.name)
        return ".".join(reversed(parts))

    def emit_guarded(self, name, code):
        """Emit a free statement string only when `name`'s moved
        flag is clear (move v2): a variable moved in a branch or
        loop has no value left to free on the path that moved it,
        but still does on the path that did not."""
        if code:
            self.emit(f"if (!{self.moved_flag(name)}) {{ {code} }}")

    def owned_forget(self, name):
        """Drop a variable from ownership tracking: its hold moved
        elsewhere, so scope-end frees must skip it. Only for
        straight-line moves (the checker annotates conditional
        moves, which use the runtime moved flag instead): a
        straight-line forget always executes before any later
        free of that frame — no path can free a hold that
        already moved, or leak one that never did."""
        for s in reversed(self.owned_stack):
            if name in s:
                del s[name]
                return

    def owned_contains(self, name):
        return any(name in s for s in reversed(self.owned_stack))

    def owned_type(self, name):
        """Declared type of an owned variable, or None when untracked."""
        for s in reversed(self.owned_stack):
            if name in s:
                return s[name]
        return None

    # ---- Union values (Top-500 #7, v1) ----
    # A union value is a C struct { long long tag; union { ... } payload }.
    # Construction wraps a member value into that struct; copying a
    # union only deep-copies when the tag says str; freeing only
    # frees when the tag says str. Non-str unions need no runtime
    # calls at all, so they work in freestanding mode too.

    def union_wrap(self, value_code, value_type, union_type, copy_str=False):
        """Wrap a member value into its union struct (fresh value).

        copy_str deep-copies a str payload first: without it the
        union would share the string with its source and both
        owners would free it.
        """
        idx = union_members(union_type).index(value_type)
        cname = union_c_name(union_type)
        if copy_str:
            value_code = f"forge_copy_str({value_code})"
        return (f"(({cname}){{.tag = {idx}, "
                f".payload = {{._{idx} = ({value_code})}}}})")

    def union_copy_stmt(self, temp_code, union_type):
        """Statement deep-copying a union temp's str payload in place.

        Empty when the union has no str member. The temp holds a
        shallow copy already; only the str payload needs its own
        copy, and only when the tag says the value is a str.
        """
        s = union_str_index(union_type)
        if s is None:
            return ""
        return (f"if ({temp_code}.tag == {s}) "
                f"{temp_code}.payload._{s} = forge_copy_str_hdr({temp_code}.payload._{s});")

    def union_free_code(self, var_code, union_type):
        """Statement freeing a union value's str payload, or ''."""
        s = union_str_index(union_type)
        if s is None:
            return ""
        return (f"if ({var_code}.tag == {s}) "
                f"forge_free_str({var_code}.payload._{s});")

    # ---- Enums: ownership (leak follow-ups, 23 Nov 2026) ----
    # An enum value is a plain struct copy, so it changes owners
    # freely; a scope-end free for one owner needs a copy for
    # every other owner, exactly like unions. These three helpers
    # are the enum mirror of union_free_code / union_copy_stmt /
    # is_fresh_union, extended to every payload type (a nested
    # enum payload recurses).

    def is_enum_type(self, t):
        """True when t is a concrete enum type."""
        return self.enum_concrete_info(t) is not None

    def enum_free_code(self, var_code, enum_type):
        """Statement freeing an enum value's owned payload, or ''.

        Tag-switched per variant: a str payload is freed, an
        array/struct/tuple/union/fn payload goes through
        closure_free_code, a nested-enum payload recurses.
        Empty when no variant has an owned payload (unit enums
        and scalar-payload enums: zero behaviour change).
        A zero-initialised enum (tag 0, NULL payload, as
        _dummy_value produces) is safe: forge_free_str
        null-checks, and every other free path tolerates NULL.
        """
        info = self.enum_concrete_info(enum_type)
        if info is None:
            return ""
        _base, variant_info = info
        parts = []
        for variant, (tag, pt) in variant_info.items():
            if pt is None:
                continue
            code = f"{var_code}.payload.payload_{variant}"
            if self.enum_concrete_info(pt) is not None:
                free = self.enum_free_code(code, pt)
            else:
                free = self.closure_free_code(code, pt)
            if free:
                parts.append(f"if ({var_code}.tag == {tag}) {free}")
        return " ".join(parts)

    def enum_copy_stmt(self, temp_code, enum_type):
        """Statement deep-copying an enum temp's payload in place,
        or ''.

        The mirror of enum_free_code for duplication sites: a
        shared enum value gains an independent payload before the
        new owner takes it. Empty when no variant has an owned
        payload.
        """
        info = self.enum_concrete_info(enum_type)
        if info is None:
            return ""
        _base, variant_info = info
        parts = []
        for variant, (tag, pt) in variant_info.items():
            if pt is None:
                continue
            code = f"{temp_code}.payload.payload_{variant}"
            if self.enum_concrete_info(pt) is not None:
                copy = self.enum_copy_stmt(code, pt)
            else:
                copy = self.closure_own_code(code, pt)
            if copy:
                parts.append(f"if ({temp_code}.tag == {tag}) {copy}")
        return " ".join(parts)

    def _enum_payload_own(self, code, arg, pt):
        """C code for an enum-construction payload that the new enum
        OWNS (leak follow-ups §2a): a shared argument must be copied
        or refcounted here, because the enum's scope-end free frees
        the payload. Mirrors the StructLit field branches, driven by
        the CONCRETE payload type — the template type is a type
        parameter for generic enums, so a template-only str check
        missed generic str payloads entirely (generic_enums_demo
        segfaulted freeing a string literal) and never owned
        array/struct/tuple/fn/enum payloads at all (a shared array
        payload double-freed under ASan).
        """
        from .fntypes import is_fn_type
        from .tuples import is_tuple_type
        if pt == "str" and not self.is_fresh_str(arg):
            return self.copy_str_code(code, arg)
        if is_union_type(pt):
            fvt = self.expr_type(arg)
            if fvt in union_members(pt):
                copy_str = fvt == "str" and not self.is_fresh_str(arg)
                return self.union_wrap(code, fvt, pt, copy_str=copy_str)
            if self.expr_type(arg) == pt and not self.is_fresh_union(arg):
                self.assign_counter += 1
                n = self.assign_counter
                copy = self.union_copy_stmt(f"__forge_arg{n}", pt)
                return (f"({{{self._c_type(pt)} __forge_arg{n} = {code}; "
                        f"{copy} __forge_arg{n};}})")
            return code
        if self.is_enum_type(pt):
            if self.expr_type(arg) == pt and not self.is_fresh_enum(arg):
                self.assign_counter += 1
                n = self.assign_counter
                copy = self.enum_copy_stmt(f"__forge_arg{n}", pt)
                return (f"({{{self._c_type(pt)} __forge_arg{n} = {code}; "
                        f"{copy} __forge_arg{n};}})")
            return code
        if self.is_array_type(pt) and not self.is_fresh_array(arg):
            self.assign_counter += 1
            n = self.assign_counter
            return (f"({{{self._c_type(pt)} __forge_arg{n} = {code}; "
                    f"forge_arr_inc(__forge_arg{n}.ref); __forge_arg{n};}})")
        if self.is_struct_type(pt) and not self.is_fresh_struct(arg):
            self.assign_counter += 1
            n = self.assign_counter
            own = self.struct_own_code(f"__forge_arg{n}", pt)
            return (f"({{{self._c_type(pt)} __forge_arg{n} = {code}; "
                    f"{own} __forge_arg{n};}})")
        if is_tuple_type(pt) and not self.is_fresh_tuple(arg):
            self.assign_counter += 1
            n = self.assign_counter
            own = self.tuple_own_code(f"__forge_arg{n}", pt)
            return (f"({{{self._c_type(pt)} __forge_arg{n} = {code}; "
                    f"{own} __forge_arg{n};}})")
        if is_fn_type(pt) and not self.is_fresh_fn(arg):
            self.assign_counter += 1
            n = self.assign_counter
            return (f"({{{self._c_type(pt)} __forge_arg{n} = {code}; "
                    f"forge_closure_inc(__forge_arg{n}.env); __forge_arg{n};}})")
        return code

    def _op_resolved_ret(self, expr):
        """#109: return type of a resolved struct operator
        method, or None for a built-in operator. The result
        is a fresh owned value, like a method call's."""
        if isinstance(expr, (A.BinOp, A.UnaryOp)):
            resolved = getattr(expr, "resolved", None)
            if resolved:
                return self.func_ret.get(resolved)
        return None

    def is_fresh_enum(self, expr):
        _op_ret = self._op_resolved_ret(expr)
        if _op_ret is not None:
            return self.enum_concrete_info(_op_ret) is not None
        """True if the expression creates a fresh enum value (sole
        owner, no copy needed at the receiving site)."""
        if isinstance(expr, A.Call):
            if expr.name in self._enum_variant_map():
                return True
            if expr.name == "move":
                return True
            if expr.name in ("join_task", "tchan_recv"):
                return self.enum_concrete_info(
                    self.expr_type(expr)) is not None
            rt = self.func_ret.get(expr.name)
            return bool(rt and self.enum_concrete_info(rt) is not None)
        if isinstance(expr, A.MethodCall):
            from .traits import mangle
            struct_t = self.expr_type(expr.base)
            mangled = getattr(expr, "resolved", None) or mangle(struct_t, expr.method)
            rt = self.func_ret.get(mangled)
            return bool(rt and self.enum_concrete_info(rt) is not None)
        if isinstance(expr, A.Index):
            # The §3 wrap owns an element out of a fresh base.
            # ([Enum] is checker-rejected, so this never fires
            # in checked code.)
            return self._is_fresh_base(expr.base)
        if isinstance(expr, A.FieldAccess):
            # The §3 wrap owns a field out of a fresh base's
            # storage.
            return self._is_fresh_storage(expr.base)
        return False

    def _is_fresh_base(self, expr):
        """True if expr (an Index/FieldAccess base) is fresh, per
        the base's own type predicate (leak follow-ups §3c). Each
        call goes to a strictly smaller AST node, so the mutual
        recursion with the is_fresh_* predicates terminates."""
        from .fntypes import is_fn_type
        from .tuples import is_tuple_type
        t = self.expr_type(expr)
        if self.is_array_type(t):
            return self.is_fresh_array(expr)
        if self.is_struct_type(t):
            return self.is_fresh_struct(expr)
        if is_tuple_type(t):
            return self.is_fresh_tuple(expr)
        if t == "str":
            return self.is_fresh_str(expr)
        if is_union_type(t):
            return self.is_fresh_union(expr)
        if self.is_enum_type(t):
            return self.is_fresh_enum(expr)
        if is_fn_type(t):
            return self.is_fresh_fn(expr)
        return False

    def _is_fresh_storage(self, expr):
        """True if expr's value is backed by temporary storage
        that a FieldAccess must free (leak follow-ups §3c). Unlike
        _is_fresh_base, an Index into an array is fresh only when
        the ARRAY is fresh: the _get copy is owned, but the
        element's storage lives in the array, so `arr[0].x` on a
        shared array is a borrowed view (the special case) and
        must NOT be treated as fresh — the receiving site would
        free memory the array still owns."""
        if isinstance(expr, A.Index):
            return self._is_fresh_storage(expr.base)
        return self._is_fresh_base(expr)

    # ---- Fixed-width integers (Top-500 #9, v1) ----
    # Checked arithmetic by widening: small widths compute in long
    # long / unsigned long long (where they cannot overflow), then
    # range-check and narrow; u64 uses the overflow builtins
    # directly. Shifts check the count; division checks zero and
    # signed-min / -1. Bitwise and comparison need nothing: C
    # promotion plus narrowing at the use site is exact.

    def _fx_temp(self):
        self.assign_counter += 1
        return f"__forge_fx{self.assign_counter}"

    def fixed_checked_binop(self, op, left_code, right_code, t, node=None):
        """Safe-mode checked BinOp on a fixed-width integer type."""
        ct = FIXED_C_TYPES[t]
        loc = self.trap_loc_args(node) if node is not None else ', "", 0'
        signed = t in ("i8", "i16", "i32")
        if op in ("+", "-", "*"):
            if t == "u64":
                builtin = {"+": "__builtin_add_overflow",
                           "-": "__builtin_sub_overflow",
                           "*": "__builtin_mul_overflow"}[op]
                tmp = self._fx_temp()
                return (f"({{unsigned long long {tmp}; "
                        f"if ({builtin}((unsigned long long)({left_code}), "
                        f"(unsigned long long)({right_code}), &{tmp})) "
                        f"forge_fail_loc(\"integer overflow\", FORGE_FAIL_OVERFLOW{loc}); {tmp};}})")
            w = "long long" if signed else "unsigned long long"
            tmp = self._fx_temp()
            lo, hi = fixed_range(t)
            return (f"({{{w} {tmp} = ({w})({left_code}) {op} ({w})({right_code}); "
                    f"if ({tmp} < {lo} || {tmp} > {hi}) "
                    f"forge_fail_loc(\"integer overflow\", FORGE_FAIL_OVERFLOW{loc}); ({ct})({tmp});}})")
        if op == "/":
            if signed:
                dt = self._fx_temp()
                nt = self._fx_temp()
                lo, _hi = fixed_range(t)
                return (f"({{long long {dt} = (long long)({right_code}); "
                        f"if ({dt} == 0) forge_fail_loc(\"division by zero\", FORGE_FAIL_DIVZERO{loc}); "
                        f"long long {nt} = (long long)({left_code}); "
                        f"if ({nt} == {lo} && {dt} == -1) "
                        f"forge_fail_loc(\"integer overflow\", FORGE_FAIL_OVERFLOW{loc}); "
                        f"({ct})({nt} / {dt});}})")
            dt = self._fx_temp()
            return (f"({{unsigned long long {dt} = "
                    f"(unsigned long long)({right_code}); "
                    f"if ({dt} == 0) forge_fail_loc(\"division by zero\", FORGE_FAIL_DIVZERO{loc}); "
                    f"({ct})((unsigned long long)({left_code}) / {dt});}})")
        if op == "%":
            w = "long long" if signed else "unsigned long long"
            dt = self._fx_temp()
            return (f"({{{w} {dt} = ({w})({right_code}); "
                    f"if ({dt} == 0) forge_fail_loc(\"division by zero\", FORGE_FAIL_DIVZERO{loc}); "
                    f"({left_code} % {right_code});}})")
        if op in ("<<", ">>"):
            width = FIXED_WIDTHS[t]
            at = self._fx_temp()
            if op == "<<":
                uct = {"i8": "uint8_t", "i16": "uint16_t", "i32": "uint32_t",
                       "u8": "uint8_t", "u16": "uint16_t", "u32": "uint32_t",
                       "u64": "uint64_t"}[t]
                return (f"({{long long {at} = (long long)({right_code}); "
                        f"if ({at} < 0 || {at} >= {width}) "
                        f"forge_fail_loc(\"shift count out of range\", FORGE_FAIL_OTHER{loc}); "
                        f"({ct})(({uct})({left_code}) << {at});}})")
            return (f"({{long long {at} = (long long)({right_code}); "
                    f"if ({at} < 0 || {at} >= {width}) "
                    f"forge_fail_loc(\"shift count out of range\", FORGE_FAIL_OTHER{loc}); "
                    f"(({left_code}) >> {at});}})")
        raise ForgeError(f"no checked form for '{op}' on {t}")

    def int_cast_code(self, value_code, from_type, to_type):
        """Cast between int types: free when widening, checked
        when narrowing (a value outside the target range fails)."""
        ct = self._c_type(to_type)
        if to_type == "int":
            tlo, thi = (-9223372036854775808, 9223372036854775807)
        else:
            tlo, thi = fixed_range(to_type)
        if from_type == "int":
            flo, fhi = (-9223372036854775808, 9223372036854775807)
        else:
            flo, fhi = fixed_range(from_type)
        if flo >= tlo and fhi <= thi:
            return f"({ct})({value_code})"
        w = "unsigned long long" if from_type == "u64" else "long long"
        tmp = self._fx_temp()
        if w == "unsigned long long" and tlo <= 0:
            # Unsigned values are never below a non-positive bound;
            # comparing them against a negative bound in C would
            # convert the bound to a huge unsigned value and fail
            # every cast, so only the upper bound is checked.
            cond = f"{tmp} > {thi}"
        else:
            cond = f"{tmp} < {tlo} || {tmp} > {thi}"
        return (f"({{{w} {tmp} = ({w})({value_code}); "
                f"if ({cond}) "
                f"forge_fail(\"integer overflow\", FORGE_FAIL_OVERFLOW); ({ct})({tmp});}})")

    def float_to_int_cast(self, value_code, to_type):
        """Cast from float to an int type: checked in safe mode,
        plain truncating C cast in fast mode. Safe mode fails
        when the float is outside the target range, or NaN or
        infinite (NaN fails both comparisons, so it fails the
        check too). The upper bound is exclusive: max+1 is a
        power of two for every int width, so it is exactly
        representable as a double."""
        ct = self._c_type(to_type)
        if self.mode != "safe":
            return f"({ct})({value_code})"
        if to_type == "int":
            tlo, thi = (-9223372036854775808, 9223372036854775807)
        else:
            tlo, thi = fixed_range(to_type)
        lo = float(tlo)
        hi = float(thi + 1)
        tmp = self._fx_temp()
        return (f"({{ double {tmp} = ({value_code}); "
                f"if (!({tmp} >= {lo!r} && {tmp} < {hi!r})) "
                f"forge_fail(\"float to int cast out of range\", FORGE_FAIL_F2I); "
                f"({ct})({tmp});}})")

    def never_wrap(self, code, expected):
        """Wrap a never-typed value with a dummy of the expected
        C type: the diverging call never returns, so the dummy
        never runs, but C needs a value of the right type here."""
        return f"({{ {code}; ({self._c_type(expected)})0; }})"

    def is_fresh_union(self, expr):
        """A union value fresh from its producer (no copy needed)."""
        if self._op_resolved_ret(expr) is not None:
            return True
        if isinstance(expr, (A.Call, A.MethodCall)):
            return True
        if isinstance(expr, A.Index):
            # The §3 wrap owns an element out of a fresh base.
            return self._is_fresh_base(expr.base)
        if isinstance(expr, A.FieldAccess):
            # The §3 wrap owns a field out of a fresh base's
            # storage (for an Index base, the array must be fresh).
            return self._is_fresh_storage(expr.base)
        return False

    # ---- Opaque values (Top-500 #8, v1) ----
    # An opaque value is a C struct { long long tag; union { ... }
    # payload }, the tag selecting the implementation in
    # impl-block order for the trait, the payload a union over the
    # implementing structs. Method calls, copies, and frees all
    # dispatch on the tag.

    def opaque_wrap(self, value_code, struct_type, opaque_type):
        """Wrap a concrete struct value into its opaque struct."""
        trait = opaque_trait(opaque_type)
        impls = impls_for_trait(self.program, trait)
        idx = impls.index(struct_type)
        cname = opaque_c_name(opaque_type)
        return (f"(({cname}){{.tag = {idx}, "
                f".payload = {{._{idx} = ({value_code})}}}})")

    def opaque_convert(self, code, value_type, opaque_type, expr):
        """Convert a value to an opaque type at a site.

        A concrete struct implementing the trait wraps into the
        tagged struct (gaining independent fields when shared); a
        shared value already of the opaque type gains an
        independent copy through the generated helper.
        """
        if value_type in impls_for_trait(self.program,
                                          opaque_trait(opaque_type)):
            if not self.is_fresh_struct(expr):
                self.assign_counter += 1
                n = self.assign_counter
                own = self.struct_own_code(f"__forge_op{n}", value_type)
                return (f"({{{self._c_type(value_type)} __forge_op{n} = {code}; "
                        f"{own} {self.opaque_wrap(f'__forge_op{n}', value_type, opaque_type)};}})")
            return self.opaque_wrap(code, value_type, opaque_type)
        if value_type == opaque_type and not self.is_fresh_union(expr):
            return f"forge_copy_{opaque_c_name(opaque_type)}({code})"
        return code

    def owned_all(self):
        """Owned variables currently in scope, innermost first, deduped: [(name, type)]."""
        seen = set()
        out = []
        for s in reversed(self.owned_stack):
            for name, typ in s.items():
                if name not in seen:
                    seen.add(name)
                    out.append((name, typ))
        return out

    def drop_hook_name(self, typ):
        """Mangled drop-hook name for a struct type, or None.

        The hook fires only when the struct's whole field tree
        is ownable by struct_own_code (scalars, str, arrays,
        structs, tuples — no union/opaque field anywhere):
        struct_own_code does not own union/opaque payloads
        while struct_free_code DOES free them, so hooking
        such a struct could double-free the caller's payload.
        Generics are skipped in v1. The checker already
        enforces the drop signature (one receiver param,
        void return); codegen re-checks it defensively.
        """
        resolved = self.resolve_newtype(typ)
        if "<" in resolved:
            return None
        fname = f"{resolved}__drop"
        params = self.func_params.get(fname)
        if params is None or len(params) != 1 or params[0][1] != resolved:
            return None
        if self.func_ret.get(fname) != "void":
            return None
        from .tuples import is_tuple_type
        seen = set()

        def ownable(t):
            if t in ("int", "float", "bool", "str"):
                return True
            if is_union_type(t) or is_opaque_type(t):
                return False
            if is_tuple_type(t):
                return all(ownable(e) for e in tuple_elems(t))
            if self.is_array_type(t):
                inner = t[1:-1]
                return ownable(inner)
            if self.is_struct_type(t):
                name = self.struct_type_name(t)
                if name in seen:
                    return True
                seen.add(name)
                return all(ownable(ft)
                           for ft in self.structs.get(name, {}).values())
            return False

        if not ownable(resolved):
            return None
        return fname

    def emit_drop_hook(self, name, typ):
        """Call Struct__drop on an independently owned copy of
        `name` before it is freed (Top-500 #33). The copy
        pattern is the proven call-arg one: str fields are
        deep-copied, array refs inc'd, so the callee's
        param free on return balances the incs here, and
        the original's free afterwards is untouched.
        """
        fname = self.drop_hook_name(typ)
        if fname is None:
            return
        resolved = self.resolve_newtype(typ)
        self.assign_counter += 1
        n = self.assign_counter
        tmp = f"__forge_drop{n}"
        own = self.struct_own_code(tmp, resolved)
        self.emit(f"{{ {self._c_type(resolved)} {tmp} = {name}; {own} "
                  f"{fname}({tmp}); }}")

    def _emit_free_one(self, name, typ):
        # A conditional move leaves the flag as the only record
        # of whether this variable still owns its value: skip
        # the whole free when the flag says it moved (move v2).
        # Every owned variable gets a flag at its declaration
        # (Let, parameter, match binding), so this is always
        # in scope wherever the variable can be freed.
        from .fntypes import is_fn_type
        self.emit(f"if (!{self.moved_flag(name)}) {{")
        self.indent += 1
        if typ == "str":
            self.emit(f"forge_free_str({name});")
        elif is_union_type(typ):
            code = self.union_free_code(name, typ)
            if code:
                self.emit(code)
        elif self.is_enum_type(typ):
            code = self.enum_free_code(name, typ)
            if code:
                self.emit(code)
        elif is_opaque_type(typ):
            self.emit(f"forge_free_{opaque_c_name(typ)}({name});")
        elif is_tuple_type(typ):
            self.emit(self.tuple_free_code(name, typ))
        elif is_fn_type(typ):
            # A closure value drops its env reference (Top-500
            # #101); a NULL env (bare function value) is a no-op.
            self.emit(f"forge_closure_release({name}.env);")
        elif self.is_array_type(typ):
            self.emit(self.array_free_code(name, typ))
        elif self.is_struct_type(typ):
            if any(p.startswith(name + ".") for p in self.moved_fields):
                # A field of this struct moved away: the drop
                # hook must not read it, and the free must skip
                # it (the new owner frees it) — move v2.
                self.emit_struct_free(name, typ, path=name)
            else:
                # Destructor hook first: fields must still be alive
                # when drop reads them (Top-500 #33). Never for the
                # drop method's own receiver parameter — that would
                # recurse forever (see gen_func's drop_receiver).
                if getattr(self, "drop_receiver", None) != name:
                    self.emit_drop_hook(name, typ)
                self.emit_struct_free(name, typ)
        self.indent -= 1
        self.emit("}")

    def emit_free_owned(self):
        if self.freestanding:
            # No owned values can exist: strings/arrays have no
            # values in freestanding v1, so there is nothing to free
            # (unused str/array parameters are dead declarations).
            return
        for name, typ in self.owned_all():
            self._emit_free_one(name, typ)

    # Top-500 #78: tail-call temp split (TC-S1–TC-S4).
    #
    # A `return <call>;` whose call is a direct call to a
    # non-extern user function normally emits the call, then
    # frees the owned locals, then returns — and the frees after
    # the call keep gcc from sibling-calling the callee (the
    # frame must stay alive for them). The split reorders it:
    # bind each argument into a temp first (the arg code already
    # copies non-fresh strings, incs array refs, and owns struct
    # fields, so the temps hold independent values), free the
    # owned locals, then call with the temps and return the
    # result immediately, with no frees after the call — the
    # sibling-call-friendly shape (DESIGN §3.2). The temps are
    # plain C locals (emitted, never registered in owned_stack),
    # so emit_free_owned ignores them and the callee owns the
    # values it receives.
    def _tc_can_split_return(self, stmt, ret_type):
        """True when a `return <call>;` can take the temp split:
        the call is a direct call to a non-extern user function,
        the frame holds owned locals (otherwise the plain path is
        already sibling-call-friendly), the build is not a debug
        build (the frame pop must run after the call), and the
        normal path would emit NO post-call code at all for the
        result (every is_fresh_* fixup is a no-op for a user-fn
        call result, and no wrap fires). Anything else takes the
        normal path — correct, just without the guarantee."""
        expr = stmt.expr
        if not isinstance(expr, A.Call):
            return False
        if expr.name not in self.func_params:
            return False  # builtin / enum variant / indirect (fn_type)
        if self.func_is_extern.get(expr.name):
            return False
        if self.func_mut_idx.get(expr.name):
            # A mut argument is a borrowed place: binding it
            # to a temp and freeing locals before the call
            # would lose the write-back (and dangle).
            return False
        if self.debug:
            return False
        # Contracts v1: the split frees locals before the call
        # and returns directly, leaving no point to check the
        # current function's ensures with params alive.
        if self.mode == "safe" and self._current_contract_fn is not None \
                and getattr(self._current_contract_fn, "ensures",
                            None) is not None:
            return False
        if ret_type == "void":
            return False
        if len(expr.args) != len(self.func_params[expr.name]):
            return False  # arity mismatch: a checker bug, not a split
        if not self.owned_all():
            return False  # nothing to free: plain path already TCOs
        if self.expr_type(expr) == "never":
            return False
        return not self._tc_result_needs_fixup(expr, ret_type)

    def _tc_result_needs_fixup(self, expr, ret_type):
        """True when the normal return path would emit post-call
        code for this result (a wrap/convert, or an own/copy
        fixup for a non-fresh owned value)."""
        from .fntypes import is_fn_type
        if is_opaque_type(ret_type):
            return True  # opaque_convert would run after the call
        if is_union_type(ret_type) and self.expr_type(expr) in union_members(ret_type):
            return True  # union_wrap would run after the call
        if ret_type == "str" and not self.is_fresh_str(expr):
            return True
        if self.is_array_type(ret_type) and not self.is_fresh_array(expr):
            return True
        if self.is_struct_type(ret_type) and not self.is_fresh_struct(expr):
            return True
        if is_tuple_type(ret_type) and not self.is_fresh_tuple(expr):
            return True
        if is_fn_type(ret_type) and not self.is_fresh_fn(expr):
            return True
        if is_union_type(ret_type) and self.expr_type(expr) == ret_type \
                and not self.is_fresh_union(expr):
            return True
        return (self.is_enum_type(ret_type) and self.expr_type(expr) == ret_type and not self.is_fresh_enum(expr))

    def _tc_emit_split_return(self, stmt, ret_type):
        """Emit the temp split for `return <call>;` (see above).
        Defers and scope joins already ran (gen_stmt emits them
        before the return expression), so the only frees left are
        the owned locals, which move before the call here."""
        expr = stmt.expr
        params = self.func_params[expr.name]
        arg_codes = self._call_arg_codes(
            self._default_filled_call(expr, params), params)
        temp_names = []
        for (_pn, pt), code in zip(params, arg_codes, strict=True):
            self.assign_counter += 1
            n = self.assign_counter
            temp = f"__forge_tcarg{n}"
            self.emit(f"{self._c_type(pt)} {temp} = {code};")
            temp_names.append(temp)
        self.emit_free_owned()
        site = self._contract_site_arg(expr)
        if site is not None:
            temp_names = temp_names + [site]
        call_code = f"{expr.name}({', '.join(temp_names)})"
        # Top-500 #70: a second Return in this block reuses the
        # declaration above (assigns); the first one declares it.
        if self._ret_declared_stack and self._ret_declared_stack[-1]:
            self.emit(f"__forge_ret = {call_code};")
        else:
            self.emit(f"{self._c_type(ret_type)} __forge_ret = {call_code};")
            if self._ret_declared_stack:
                self._ret_declared_stack[-1] = True
        self.emit("return __forge_ret;")

    def emit_free_frame(self):
        # Free only the current (innermost) ownership frame: the
        # variables declared inside one block / loop body / if arm.
        # Previously these frames were popped without freeing, so
        # every array or struct created inside a loop body leaked
        # once per iteration — the leak that OOM-killed long
        # training runs (each step's ~221k-node tape). Function
        # exit and Return already free all frames, so a Return
        # inside a body makes this code unreachable, never a
        # double free. Values that escape the frame via Assign
        # or Return already gained their own reference/copy.
        frame = self.owned_stack[-1] if self.owned_stack else {}
        # A variable assigned inside this frame may also sit in an
        # outer frame (Assign re-adds its target to the current
        # frame even when declared outside it). Free only names
        # this frame truly owns: the outer frame frees the rest
        # when it ends, and freeing both would double-free.
        outer = set()
        for f in self.owned_stack[:-1]:
            outer.update(f.keys())
        for name, typ in frame.items():
            if name not in outer:
                self._emit_free_one(name, typ)

    def emit_free_frames_downto(self, idx):
        # Free every ownership frame from the innermost down to frame
        # idx (inclusive), without popping: used by `break`, which must
        # free the loop body's locals (and any nested block's locals)
        # that the normal block-end frees would otherwise handle, since
        # breaking jumps past them. A name is freed by exactly one
        # frame: the frame below it that also holds it wins, matching
        # emit_free_frame — so process innermost-first and skip names
        # held by any frame below the one being freed.
        for i in range(len(self.owned_stack) - 1, idx - 1, -1):
            frame = self.owned_stack[i]
            below = set()
            for f in self.owned_stack[:i]:
                below.update(f.keys())
            for name, typ in frame.items():
                if name not in below:
                    self._emit_free_one(name, typ)

    def is_array_type(self, t):
        t = self.resolve_newtype(t)
        if is_readonly(t):
            return self.is_array_type(readonly_inner(t))
        if is_sized_array(t):
            return self.is_array_type(f"[{sized_elem(t)}]")
        if not (t.startswith("[") and t.endswith("]")):
            return False
        inner = t[1:-1]
        return (inner in ("int", "float", "bool", "str")
                or is_fn_type(inner)
                or self.is_struct_type(inner) or self.is_array_type(inner))

    def array_free_code(self, var_code, typ):
        """C statements freeing the array value var_code of type typ
        (refcounted; nested arrays free element arrays first)."""
        if is_readonly(typ):
            typ = readonly_inner(typ)
        if is_sized_array(typ):
            typ = f"[{sized_elem(typ)}]"
        inner = typ[1:-1]
        if inner in ("int", "float", "bool", "str"):
            fn = {"int": "forge_int_array_free", "float": "forge_float_array_free",
                  "bool": "forge_bool_array_free", "str": "forge_str_array_free"}[inner]
            return f"{fn}({var_code});"
        if self.is_struct_type(inner):
            return f"forge_{self.struct_type_name(inner)}_array_free({var_code});"
        if is_fn_type(inner):
            # Array of closure values: free each element's env
            # (a NULL env is a no-op in forge_closure_release),
            # then drop the refcount and the buffer (Top-500 #101).
            # In #103 v1 there was no per-element free at all —
            # plain pointers needed none, and the buffer leaked
            # because is_array_type returned False for [fn].
            i = f"__forge_fi{self.assign_counter}"
            self.assign_counter += 1
            return (f"if ({var_code}.ref && forge_ref_dec({var_code}.ref) == 0) {{ "
                    f"for (long long {i} = 0; {i} < {var_code}.len; {i}++) {{ forge_closure_release({var_code}.data[{i}].env); }} "
                    f"if ({var_code}.data) memset({var_code}.data, 0, (size_t){var_code}.cap * sizeof(*{var_code}.data)); free({var_code}.data); forge_arr_ref_free({var_code}.ref); forge_counter_inc(FORGE_CTR_ARR_FREES); }}")
        # Nested array: refcount the outer, free each element array,
        # then the outer buffer.
        i = f"__forge_fi{self.assign_counter}"
        self.assign_counter += 1
        inner_code = self.array_free_code(f"{var_code}.data[{i}]", inner)
        return (f"if ({var_code}.ref && forge_ref_dec({var_code}.ref) == 0) {{ "
                f"for (long long {i} = 0; {i} < {var_code}.len; {i}++) {{ {inner_code} }} "
                f"if ({var_code}.data) memset({var_code}.data, 0, (size_t){var_code}.cap * sizeof(*{var_code}.data)); free({var_code}.data); forge_arr_ref_free({var_code}.ref); forge_counter_inc(FORGE_CTR_ARR_FREES); }}")

    def struct_type_name(self, t):
        if is_readonly(t):
            t = readonly_inner(t)
        if "<" in t:
            return mangle_type(t)
        return t

    def resolve_newtype(self, t):
        targets = self.newtype_targets
        if t in targets:
            return self.resolve_newtype(targets[t])
        if is_readonly(t):
            return f"readonly {self.resolve_newtype(readonly_inner(t))}"
        if t.startswith("[") and t.endswith("]"):
            if is_sized_array(t):
                return f"[{self.resolve_newtype(sized_elem(t))}; {sized_len(t)}]"
            return "[" + self.resolve_newtype(t[1:-1]) + "]"
        if "<" in t:
            g = parse_generic(t)
            if g is not None:
                base, args = g
                return base + "<" + ", ".join(self.resolve_newtype(a)
                                              for a in args) + ">"
        return t

    def is_struct_type(self, t):
        t = self.resolve_newtype(t)
        if is_readonly(t):
            t = readonly_inner(t)
        if not t or t in ("int", "float", "bool", "str", "void"):
            return False
        if self.is_array_type(t):
            return False
        return self.struct_type_name(t) in self.structs

    def struct_own_code(self, var_code, t):
        """C statements making a struct value independently owned:
        deep-copy str fields, gain array references, recurse into nested structs."""
        from .fntypes import is_fn_type
        fields = self.structs.get(self.struct_type_name(t), {})
        parts = []
        for fname, ftype in fields.items():
            code = f"{var_code}.{fname}"
            if ftype == "str":
                parts.append(f"{code} = forge_copy_str_hdr({code});")
            elif self.is_array_type(ftype):
                parts.append(f"forge_arr_inc({code}.ref);")
            elif self.is_struct_type(ftype):
                parts.append(self.struct_own_code(code, ftype))
            elif self.is_enum_type(ftype):
                # An enum field gains an independent payload for
                # this owner (leak follow-ups): without it the
                # struct copy shares the payload and the source's
                # scope-end free leaves it dangling.
                ecopy = self.enum_copy_stmt(code, ftype)
                if ecopy:
                    parts.append(ecopy)
            elif is_fn_type(ftype):
                # A fn-typed field gains an env reference for this
                # owner (Top-500 #101).
                parts.append(f"forge_closure_inc({code}.env);")
        return " ".join(parts)

    def emit_struct_own(self, var_code, t):
        code = self.struct_own_code(var_code, t)
        if code:
            self.emit(code)

    def tuple_own_code(self, var_code, t):
        """C statements making a tuple value independently owned:
        copy str elements, gain array references, recurse into
        nested struct/tuple elements (mirrors struct_own_code)."""
        from .fntypes import is_fn_type
        from .tuples import is_tuple_type
        parts = []
        for i, et in enumerate(tuple_elems(t)):
            code = f"{var_code}._{i}"
            if et == "str":
                parts.append(f"{code} = forge_copy_str_hdr({code});")
            elif is_union_type(et):
                ucopy = self.union_copy_stmt(code, et)
                if ucopy:
                    parts.append(ucopy)
            elif self.is_enum_type(et):
                ecopy = self.enum_copy_stmt(code, et)
                if ecopy:
                    parts.append(ecopy)
            elif is_opaque_type(et):
                parts.append(f"{code} = forge_copy_{opaque_c_name(et)}({code});")
            elif self.is_array_type(et):
                parts.append(f"forge_arr_inc({code}.ref);")
            elif self.is_struct_type(et):
                parts.append(self.struct_own_code(code, et))
            elif is_tuple_type(et):
                parts.append(self.tuple_own_code(code, et))
            elif is_fn_type(et):
                parts.append(f"forge_closure_inc({code}.env);")
        return " ".join(parts)

    def emit_tuple_own(self, var_code, t):
        code = self.tuple_own_code(var_code, t)
        if code:
            self.emit(code)

    def tuple_free_code(self, var_code, t):
        """C statements freeing a tuple value's owned elements
        (mirrors struct_free_code)."""
        from .fntypes import is_fn_type
        from .tuples import is_tuple_type
        parts = []
        for i, et in enumerate(tuple_elems(t)):
            code = f"{var_code}._{i}"
            if et == "str":
                parts.append(f"forge_free_str({code});")
            elif is_union_type(et):
                ufree = self.union_free_code(code, et)
                if ufree:
                    parts.append(ufree)
            elif self.is_enum_type(et):
                efree = self.enum_free_code(code, et)
                if efree:
                    parts.append(efree)
            elif is_opaque_type(et):
                parts.append(f"forge_free_{opaque_c_name(et)}({code});")
            elif self.is_array_type(et):
                parts.append(self.array_free_code(code, et))
            elif self.is_struct_type(et):
                parts.append(self.struct_free_code(code, et))
            elif is_tuple_type(et):
                parts.append(self.tuple_free_code(code, et))
            elif is_fn_type(et):
                parts.append(f"forge_closure_release({code}.env);")
        return " ".join(parts)

    def emit_tuple_free(self, var_code, t):
        code = self.tuple_free_code(var_code, t)
        if code:
            self.emit(code)

    def closure_own_code(self, var_code, t):
        """C statements making a value independently owned, for a
        closure env field (Top-500 #101): the same per-type steps
        the struct/tuple own paths use, covering every owned type
        a captured variable can have (a captured value may be a
        union or an opaque, which struct_own_code does not cover).
        `var_code` is the field lvalue (e.g. `e->x`); the code
        runs after the field was assigned the captured value."""
        from .fntypes import is_fn_type
        if t == "str":
            return f"{var_code} = forge_copy_str_hdr({var_code});"
        if is_union_type(t):
            return self.union_copy_stmt(var_code, t) or ""
        if self.is_enum_type(t):
            return self.enum_copy_stmt(var_code, t) or ""
        if is_opaque_type(t):
            return f"{var_code} = forge_copy_{opaque_c_name(t)}({var_code});"
        if self.is_array_type(t):
            return f"forge_arr_inc({var_code}.ref);"
        if self.is_struct_type(t):
            return self.struct_own_code(var_code, t)
        if is_tuple_type(t):
            return self.tuple_own_code(var_code, t)
        if is_fn_type(t):
            return f"forge_closure_inc({var_code}.env);"
        return ""

    def closure_free_code(self, var_code, t):
        """C statements freeing a value, for a closure env field
        (Top-500 #101): mirrors closure_own_code. Called by the
        env-free function with `var_code` = `e->field`."""
        from .fntypes import is_fn_type
        if t == "str":
            return f"forge_free_str({var_code});"
        if is_union_type(t):
            return self.union_free_code(var_code, t) or ""
        if self.is_enum_type(t):
            return self.enum_free_code(var_code, t) or ""
        if is_opaque_type(t):
            return f"forge_free_{opaque_c_name(t)}({var_code});"
        if self.is_array_type(t):
            return self.array_free_code(var_code, t)
        if self.is_struct_type(t):
            return self.struct_free_code(var_code, t)
        if is_tuple_type(t):
            return self.tuple_free_code(var_code, t)
        if is_fn_type(t):
            return f"forge_closure_release({var_code}.env);"
        return ""

    def is_fresh_tuple(self, expr):
        if self._op_resolved_ret(expr) is not None:
            return True
        if isinstance(expr, (A.TupleLit, A.Call, A.MethodCall)):
            return True
        if isinstance(expr, A.Index):
            # The §3 wrap owns an element out of a fresh base.
            return self._is_fresh_base(expr.base)
        if isinstance(expr, A.FieldAccess):
            # The §3 wrap owns a field out of a fresh base's
            # storage (for an Index base, the array must be fresh).
            return self._is_fresh_storage(expr.base)
        return False

    def struct_free_code(self, var_code, t, path=None):
        """Free code for a struct value's owned fields. When
        `path` is the variable's dotted path, fields recorded
        in moved_fields (move v2: straight-line field moves)
        are skipped — their new owner frees them."""
        from .fntypes import is_fn_type
        fields = self.structs.get(self.struct_type_name(t), {})
        parts = []
        for fname, ftype in fields.items():
            full = f"{path}.{fname}" if path is not None else None
            if full is not None and full in self.moved_fields:
                continue
            code = f"{var_code}.{fname}"
            if ftype == "str":
                parts.append(f"forge_free_str({code});")
            elif is_union_type(ftype):
                ufree = self.union_free_code(code, ftype)
                if ufree:
                    parts.append(ufree)
            elif self.is_enum_type(ftype):
                efree = self.enum_free_code(code, ftype)
                if efree:
                    parts.append(efree)
            elif is_opaque_type(ftype):
                # Unreachable in checked code (opaque struct fields
                # are rejected), but free correctly if one appears.
                parts.append(f"forge_free_{opaque_c_name(ftype)}({code});")
            elif self.is_array_type(ftype):
                parts.append(self.array_free_code(code, ftype))
            elif self.is_struct_type(ftype):
                parts.append(self.struct_free_code(code, ftype, path=full))
            elif is_fn_type(ftype):
                # A fn-typed field drops its env reference
                # (Top-500 #101).
                parts.append(f"forge_closure_release({code}.env);")
        return " ".join(parts)

    def emit_struct_free(self, var_code, t, path=None):
        code = self.struct_free_code(var_code, t, path=path)
        if code:
            self.emit(code)

    def is_fresh_struct(self, expr):
        _op_ret = self._op_resolved_ret(expr)
        if _op_ret is not None:
            return self.is_struct_type(_op_ret)
        if isinstance(expr, A.StructLit):
            return True
        if isinstance(expr, A.MethodCall):
            # A method returning a struct is fresh, like a call
            # returning a struct: the result is a new owned value.
            from .traits import mangle
            struct_t = self.expr_type(expr.base)
            mangled = getattr(expr, "resolved", None) or mangle(struct_t, expr.method)
            rt = self.func_ret.get(mangled)
            return bool(rt and self.is_struct_type(rt))
        if isinstance(expr, A.Call):
            if expr.name == "move":
                # A moved value transfers its hold: the receiving
                # site must not inc it (see the move branch in
                # gen_expr, which also forgets the source).
                return True
            if expr.name in ("try_alloc", "try_read_file", "try_read_bytes", "try_readdir", "try_readlink", "try_call", "spawn_task", "join_task", "tchan_new", "tchan_recv"):
                # A try_alloc / try_read_file / try_read_bytes /
                # try_readdir / try_readlink / try_call Result is a
                # new owned value (the statement expression builds it
                # fresh); the receiving site must not copy it. (Without
                # this, the assignment deep-copies the fresh str
                # field and orphans the original buffer — a leak
                # ASan catches.)
                return True
            rt = self.func_ret.get(expr.name)
            return bool(rt and self.is_struct_type(rt))
        if isinstance(expr, A.Index) and self.is_struct_type(self.expr_type(expr)):
            # A struct-array get already returns an owned copy.
            return True
        if isinstance(expr, A.FieldAccess):
            # The §3 wrap owns a field out of a fresh base's
            # storage (for an Index base, the array must be fresh).
            return self._is_fresh_storage(expr.base)
        return False

    def _dummy_value(self, t):
        """C expression for a fresh, freeable dummy value of type t
        (Top-500 #48): the Err arm of try_call's Result needs a
        .value of the callee's return type, and Forge has no null.
        The dummy must be safe for scope-end freeing: a str is a
        heap copy, an array gets a fresh refcount, a struct/enum/
        tuple/union/fn value is zero-initialised (every free path
        tolerates NULL/0 fields). Opaque types have no dummy (an
        incomplete C type cannot be zero-initialised) — the
        checker rejects them before codegen."""
        t = self.resolve_newtype(t)
        if is_opaque_type(t):
            raise ForgeError(f"try_call() of a function returning opaque "
                             f"type '{t}' is not supported in v1")
        if t == "int" or is_fixed_int(t):
            return "0"
        if t == "float":
            return "0.0"
        if t == "bool":
            return "false"
        if t == "str":
            return 'forge_copy_str("")'
        if self.is_array_type(t):
            return f"({self._c_type(t)}){{NULL, 0, 0, forge_arr_ref_new()}}"
        return f"({self._c_type(t)}){{0}}"

    def is_fresh_array(self, expr):
        """True if the expression creates a fresh array (ref=1, sole owner)."""
        _op_ret = self._op_resolved_ret(expr)
        if _op_ret is not None:
            return self.is_array_type(_op_ret)
        if isinstance(expr, A.ArrayLit):
            return True
        if isinstance(expr, A.Call):
            if expr.name in ("range", "split", "parallel_matmul", "args", "move", "read_bytes", "readdir", "fill", "chan_try_recv", "join_task", "tchan_recv", "tchan_try_recv", "schan_try_recv"):
                return True
            return bool(self.func_ret.get(expr.name) and self.is_array_type(self.func_ret[expr.name]))
        if isinstance(expr, A.Index):
            # The §3 wrap owns an element out of a fresh base.
            return self._is_fresh_base(expr.base)
        if isinstance(expr, A.FieldAccess):
            # The §3 wrap owns a field out of a fresh base's
            # storage (for an Index base, the array must be fresh).
            return self._is_fresh_storage(expr.base)
        return False

    def _fresh_str_call(self, expr):
        """Fresh-str verdict for Call/MethodCall/IndirectCall."""
        from .fntypes import fn_parts
        if isinstance(expr, A.Call):
            if expr.name in ("read_file", "read_line", "getenv", "join", "substr", "trim", "http_get", "http_read_request", "move", "readlink", "join_task", "tchan_recv", "schan_recv"):
                return True
            if self.func_ret.get(expr.name) == "str" and not self.func_is_extern.get(expr.name):
                return True
            # Indirect call through a fn value (Top-500 #101/#103):
            # the checker stamps the callee's fn type on the node;
            # a str return is fresh, so print/call-arg/let sites
            # must not copy it (the copy would leak the original).
            stamped = getattr(expr, "fn_type", None)
            if stamped is not None:
                parts = fn_parts(stamped)
                if parts is not None and parts[1] == "str":
                    return True
            return False
        if isinstance(expr, A.MethodCall):
            # Top-500 #108: an extension (or real) method
            # returning str is fresh, like a call.
            return self.expr_type(expr) == "str"
        if isinstance(expr, A.IndirectCall):
            ct = self.expr_type(expr.callee)
            parts = fn_parts(ct)
            return parts is not None and parts[1] == "str"

    def is_fresh_str(self, expr):
        """True if the expression already returns a fresh, owned string
        (a user-function return, a str helper, or string concat),
        so taking it as-is does not leak or double-own."""
        if isinstance(expr, (A.Call, A.MethodCall, A.IndirectCall)):
            return self._fresh_str_call(expr)
        if self._op_resolved_ret(expr) == "str":
            return True
        if isinstance(expr, A.BinOp) and expr.op == "+" and self.expr_type(expr.left) == "str":
            return True
        if isinstance(expr, A.Index) and self.expr_type(expr.base) == "str":
            return True
        if isinstance(expr, A.Index):
            # The §3 wrap owns an element out of a fresh base
            # (e.g. words()[0]).
            return self._is_fresh_base(expr.base)
        if isinstance(expr, A.FieldAccess):
            # The §3 wrap owns a field out of a fresh base's
            # storage (e.g. f().name).
            return self._is_fresh_storage(expr.base)
        return False

    def _str_has_header(self, expr):
        """True if expr's str value is provably an owned,
        header-carrying string (see ForgeStrHdr in native.h):
        a fresh producer result, or a read out of owned storage
        (variable / field / element / tuple slot -- every stored
        str is an owned copy). Literals, branch/match results
        that may be literals, and extern-fn results are foreign:
        they take the strlen variants, never a header read."""
        if self.is_fresh_str(expr):
            return True
        return isinstance(expr, (A.Var, A.FieldAccess, A.TupleIndex,
                                 A.Index, A.Try))

    def copy_str_code(self, code, expr=None):
        """C code copying a str value for a new owner. A provably
        owned source (see _str_has_header) copies through the
        header length instead of rescanning with strlen; a
        foreign source (literal, extern result) keeps the
        strlen form. expr=None means the source is a stored
        field/element/payload, which is owned by invariant."""
        if expr is None or self._str_has_header(expr):
            return f"forge_copy_str_hdr({code})"
        return f"forge_copy_str({code})"

    def _capture_code(self, name):
        """C code for reading a captured variable `name` inside the
        trampoline currently being generated, or None when `name`
        is not a capture of that trampoline — or is shadowed by a
        local binding in an enclosing block of the trampoline body
        (Top-500 #101). Defensive about empty stacks: deferred
        calls emitted at function exit run after gen_block popped
        its shadow frame."""
        if not self._cap_stack:
            return None
        cap = self._cap_stack[-1]
        if name not in cap:
            return None
        for frame in self._shadow_stack:
            if name in frame:
                return None
        return cap[name]

    def is_fresh_fn(self, expr):
        _op_ret = self._op_resolved_ret(expr)
        if _op_ret is not None:
            from .fntypes import is_fn_type as _is_fn
            return _is_fn(_op_ret)
        """True if the expression yields a fresh, solely-owned
        closure (env ref=1) or a NULL-env value, so a receiving
        site must not inc it (Top-500 #101). A lambda literal is
        fresh (its env is allocated ref=1); a bare function name
        is NULL-env; a call returning a fn type is fresh; move()
        transfers its hold."""
        from .fntypes import fn_parts, is_fn_type
        if isinstance(expr, A.Lambda):
            return True
        if isinstance(expr, A.Var):
            return bool(getattr(expr, "is_fn_value", False))
        if isinstance(expr, A.IndirectCall):
            ct = self.expr_type(expr.callee)
            parts = fn_parts(ct)
            return parts is not None and is_fn_type(parts[1])
        if isinstance(expr, A.MethodCall):
            from .traits import mangle
            struct_t = self.expr_type(expr.base)
            mangled = getattr(expr, "resolved", None) or mangle(struct_t, expr.method)
            rt = self.func_ret.get(mangled)
            return bool(rt and is_fn_type(rt))
        if isinstance(expr, A.Call):
            if expr.name == "move":
                return True
            stamped = getattr(expr, "fn_type", None)
            if stamped is not None:
                parts = fn_parts(stamped)
                return parts is not None and is_fn_type(parts[1])
            rt = self.func_ret.get(expr.name)
            return bool(rt and is_fn_type(rt))
        if isinstance(expr, A.Index):
            # The §3 wrap owns an element out of a fresh base.
            return self._is_fresh_base(expr.base)
        if isinstance(expr, A.FieldAccess):
            # The §3 wrap owns a field out of a fresh base's
            # storage (for an Index base, the array must be fresh).
            return self._is_fresh_storage(expr.base)
        return False

    def collect_spawns(self, block, out):
        for stmt in block.stmts:
            if isinstance(stmt, A.Spawn):
                out.append(stmt.call)
            elif isinstance(stmt, A.Block):
                self.collect_spawns(stmt, out)
            elif isinstance(stmt, A.Scope):
                self.collect_spawns(stmt.body, out)
            elif isinstance(stmt, A.If):
                self.collect_spawns(stmt.then, out)
                if stmt.els is not None:
                    self.collect_spawns(stmt.els, out)
            elif isinstance(stmt, (A.While, A.For)):
                self.collect_spawns(stmt.body, out)
            elif isinstance(stmt, A.Match):
                for _pat, body in stmt.arms:
                    self.collect_spawns(body, out)

    def _enum_variant_map(self):
        """variant -> (enum name, tag, template payload type)."""
        if not hasattr(self, "_variant_map_cache"):
            m = {}
            for enum_name, (_params, payloads, variants) in self.enum_templates.items():
                for i, v in enumerate(variants):
                    m[v] = (enum_name, i, payloads[v])
            self._variant_map_cache = m
        return self._variant_map_cache

    def enum_concrete_info(self, t):
        """(base, {variant: (tag, payload type)}) for a concrete enum type."""
        from .generics import parse_generic, substitute_type
        if t in self.enum_templates and not self.enum_templates[t][0]:
            _params, payloads, variants = self.enum_templates[t]
            return t, {v: (i, payloads[v]) for i, v in enumerate(variants)}
        g = parse_generic(t)
        if g is not None and g[0] in self.enum_templates:
            base, args = g
            params, payloads, variants = self.enum_templates[base]
            if len(args) != len(params) or "?" in args:
                return None
            bindings = dict(zip(params, args, strict=True))
            return base, {v: (i, substitute_type(payloads[v], bindings) if payloads[v] is not None else None)
                          for i, v in enumerate(variants)}
        return None

    def collect_enum_types(self):
        """All concrete enum types used, from signatures, fields, and infer types."""
        out = set()
        for fn in self.program.funcs:
            if getattr(fn, "type_params", None):
                continue
            for _n, pt in fn.params:
                if self.enum_concrete_info(pt):
                    out.add(pt)
            if self.enum_concrete_info(fn.ret):
                out.add(fn.ret)
        for sd in (getattr(self.program, "structs", None) or []):
            if getattr(sd, "type_params", None):
                continue
            for _f, ft in sd.fields:
                if self.enum_concrete_info(ft):
                    out.add(ft)
        for t in self._types.values():
            if self.enum_concrete_info(t):
                out.add(t)
        return out

    def collect_nested_array_types(self):
        """All nested array types used (signatures, fields, Let
        annotations, and infer types), innermost first."""
        out = set()

        def add(t):
            # Add t and every nested array prefix it contains.
            # Sized sizes are stripped first: the C layout is the
            # dynamic form, so only dynamic types get typedefs.
            from .fntypes import is_fn_type
            from .sizedarrays import normalize_sized
            t = normalize_sized(t)
            while t.startswith("[") and t.endswith("]"):
                inner = t[1:-1]
                if inner.startswith("["):
                    out.add(t)
                if is_fn_type(inner):
                    # Array of function values: its ForgeArray_
                    # typedef is not in the preamble (Top-500 #103).
                    out.add(t)
                t = inner

        def walk_block(block):
            for s in getattr(block, "stmts", []):
                ann = getattr(s, "ann", None)
                if ann:
                    add(ann)
                if isinstance(s, A.Block):
                    walk_block(s)
                for attr in ("body", "then", "els"):
                    b = getattr(s, attr, None)
                    if b is not None:
                        walk_block(b)
                for _pat, arm_body in getattr(s, "arms", []) or []:
                    walk_block(arm_body)

        for fn in self.program.funcs:
            if getattr(fn, "type_params", None):
                continue
            for _n, pt in fn.params:
                add(pt)
            add(fn.ret)
            if getattr(fn, "body", None) is not None:
                walk_block(fn.body)
        for sd in (getattr(self.program, "structs", None) or []):
            if getattr(sd, "type_params", None):
                continue
            fields = sd.fields
            pairs = fields.items() if isinstance(fields, dict) else fields
            for _fname, ft in pairs:
                add(ft)
        for t in self._types.values():
            add(t)
        # Innermost first: a typedef may only reference types
        # already defined (scalar arrays are in the preamble,
        # struct arrays are emitted just before this section).
        return sorted(out, key=lambda t: t.count("["))

    def generate(self):
        self._run_generate_analyses()
        self.lines.append(f"#define FORGE_DEBUG {1 if self.debug else 0}")
        if self.mode == "safe" and (any(
                getattr(fn, "requires", None) is not None
                or getattr(fn, "ensures", None) is not None
                for fn in self.program.funcs)
                or self.struct_invariants):
            self.lines.append("#define FORGE_CONTRACTS 1")
        self.lines.append(FREESTANDING_HEADER if self.freestanding else HEADER)
        self._run_ivdep_analysis()
        if self.no_bounds_checks:
            self.lines.append("/* qasida: no-bounds-checks */")
        if self.no_overflow_checks:
            self.lines.append("/* qasida: no-overflow-checks */")
        self._emit_fn_typedefs(deferred=False)
        self.structs = {
            sd.name: dict(sd.fields)
            for sd in (getattr(self.program, "structs", None) or [])
            if not getattr(sd, "type_params", None)
        }
        self._emit_enums_and_unions()
        opaque_traits = self._emit_composite_types()
        self._emit_fn_typedefs(deferred=True)
        self._emit_struct_array_helpers()
        self._emit_func_prototypes()
        self._emit_opaque_helpers(opaque_traits)
        self._emit_spawn_wrappers()
        self.emit_lambda_support()
        for fn in self.program.funcs:
            if getattr(fn, "type_params", None) or getattr(fn, "is_extern", False):
                continue
            self.gen_func(fn)
        if self.freestanding and "main" in [f.name for f in self.program.funcs]:
            self.emit("__attribute__((noreturn)) void _start(void) {")
            self.emit("    long long code = qasida_main();")
            self.emit('    __asm__ volatile ("syscall" :: "a" (231L), "D" (code) : "rcx", "r11", "memory");')
            self.emit("    __builtin_unreachable();")
            self.emit("}")
        return "\n".join(self.lines)

    def _run_generate_analyses(self):
        self._fix1_covered = set()
        self._fix1_guards = {}
        self._fix1_plain = set()
        self._fix1_idx_guards = {}
        self._hoists = {}
        self._hoist_index = {}
        self._hoist_len = {}
        try:
            from .loopproof import analyze_program
            cov, guards, plain, idx_guards = analyze_program(self.program)
            self._fix1_covered = cov
            self._fix1_guards = guards
            self._fix1_plain = plain
            self._fix1_idx_guards = idx_guards
            from .loopproof import analyze_hoists
            hoists, index_ptr, len_name = analyze_hoists(
                self.program, cov)
            self._hoists = hoists
            self._hoist_index = index_ptr
            self._hoist_len = len_name
        except Exception as exc:  # noqa: BLE001 - totality delegated to handle_proof_error
            from .loopproof import handle_proof_error
            handle_proof_error("generate:analyze_program", exc)
            self._fix1_covered = set()
            self._fix1_guards = {}
            self._fix1_plain = set()
            self._fix1_idx_guards = {}
            self._hoists = {}
            self._hoist_index = {}
            self._hoist_len = {}

    def _run_ivdep_analysis(self):
        self._ivdep_loops = set()
        try:
            from .loopproof import analyze_ivdep
            self._ivdep_loops = analyze_ivdep(self.program)
        except Exception as exc:  # noqa: BLE001 - totality delegated to handle_proof_error
            from .loopproof import handle_proof_error
            handle_proof_error("generate:analyze_ivdep", exc)
            self._ivdep_loops = set()

    def _fn_typedef_early(self, t):
        """True when type t's C name is already defined right
        after the runtime header (syntax-sugar batch): scalars,
        str, void, arrays of those, and fn types over those.
        A fn typedef mentioning a struct/tuple/enum/union/
        nested-array type must wait until the composite types
        are emitted -- before this split, a lambda returning
        a struct (or Option<T>, or a tuple) emitted its
        closure typedef before the struct definition and the
        C compiler rejected the program."""
        from .fntypes import fn_parts, is_fn_type
        if t in ("int", "float", "bool", "str", "void", "never"):
            return True
        if is_fn_type(t):
            params, ret = fn_parts(t)
            return all(self._fn_typedef_early(x)
                       for x in params + [ret])
        if t.startswith("[") and t.endswith("]") and ";" not in t:
            inner = t[1:-1]
            return inner in ("int", "float", "bool", "str")
        return False

    def _emit_fn_typedefs(self, deferred=False):
        from .fntypes import find_fn_types, fn_c_name, fn_closure_name, fn_parts
        for ft in find_fn_types(self.program, list(self._types.values())):
            params, ret = fn_parts(ft)
            early = all(self._fn_typedef_early(x)
                        for x in params + [ret])
            if early == deferred:
                continue
            sig_params = ", ".join(["void *"] + [self._c_type(p) for p in params])
            self.emit(f"typedef {self._c_type(ret)} (*{fn_c_name(ft)})({sig_params});")
            self.emit(f"typedef struct {{ {fn_c_name(ft)} fn; void *env; }} {fn_closure_name(ft)};")

    def _emit_enums_and_unions(self):
        for name, variants in self.enums.items():
            _params, payloads, _vs = self.enum_templates.get(name, ([], {}, variants))
            if any(p is not None for p in payloads.values()):
                continue
            self.emit(f"typedef enum {{ {', '.join(variants)} }} {name};")
        for t in sorted(self.collect_enum_types()):
            info = self.enum_concrete_info(t)
            if info is None:
                continue
            base, variant_info = info
            _params, payloads, _vs = self.enum_templates[base]
            if not any(p is not None for p in payloads.values()):
                if "<" in t:
                    self.emit(f"typedef {base} {mangle_type(t)};")
                continue
            cname = mangle_type(t)
            self.emit(f"typedef struct {cname} {cname};")
            self.emit(f"struct {cname} {{ int tag;")
            union_fields = [f"{self._c_type(pt)} payload_{v};"
                            for v, (_tag, pt) in variant_info.items() if pt is not None]
            if union_fields:
                self.emit("    union {")
                for uf in union_fields:
                    self.emit(f"        {uf}")
                self.emit("    } payload;")
            self.emit("};")
        if self.enums:
            self.lines.append("")
        for name in self.structs:
            self.emit(f"typedef struct {name} {name};")
        from .unions import find_unions
        union_types = find_unions(self.program)
        if self.freestanding:
            for ut in union_types:
                if union_str_index(ut) is not None:
                    raise ForgeError(
                        f"unions with str members need the hosted runtime "
                        f"(not in freestanding v1); union '{ut}' has one", 0, 0)
        for ut in union_types:
            cname = union_c_name(ut)
            self.emit(f"typedef struct {cname} {cname};")
            self.emit(f"struct {cname} {{ long long tag;")
            self.emit("    union {")
            for i, m in enumerate(union_members(ut)):
                self.emit(f"        {C_SCALAR[m]} _{i};")
            self.emit("    } payload;")
            self.emit("};")
        if union_types:
            self.lines.append("")
        self.emit("typedef struct { long long start; long long end; } ForgeRange;")
        self.lines.append("")

    def _collect_tuple_types(self):
        from .tuples import find_tuples
        from .weaks import uses_weak
        tuple_types = find_tuples(self.program, list(self._types.values()))
        if uses_weak(self.program) and "(bool, [int])" not in tuple_types:
            tuple_types.append("(bool, [int])")
        if self.freestanding:
            for tt in tuple_types:
                for e in tuple_elems(tt):
                    if e == "str" or self.is_array_type(e):
                        raise ForgeError(
                            f"tuples with str/array elements need the hosted runtime "
                            f"(not in freestanding v1); tuple '{tt}' has one", 0, 0)
        return tuple_types

    def _topo_sort_composites(self, nodes):
        body_names = {cname for _kind, cname, _deps in nodes}
        emitted = set()
        order = []
        remaining = list(nodes)
        while remaining:
            picked = None
            for node in remaining:
                _kind, _cname, ftypes = node
                deps = {self._c_type(ft) for ft in ftypes if self._c_type(ft) in body_names}
                if deps <= emitted:
                    picked = node
                    break
            if picked is None:
                cycle = ", ".join(c for _k, c, _d in remaining)
                raise ForgeError(f"cyclic type definition involving {cycle}; "
                                 f"a type cannot contain itself by value", 0, 0)
            remaining.remove(picked)
            emitted.add(picked[1])
            order.append(picked)
        return order

    def _emit_composite_types(self):
        tuple_types = self._collect_tuple_types()
        opaque_traits = []
        for idf in (getattr(self.program, "impls", None) or []):
            if getattr(idf, "trait", None) is not None and idf.trait not in opaque_traits:
                opaque_traits.append(idf.trait)
        for tt in tuple_types:
            self.emit(f"typedef struct {tuple_c_name(tt)} {tuple_c_name(tt)};")
        for trait in opaque_traits:
            self.emit(f"typedef struct Opaque_{trait} Opaque_{trait};")
        for name in self.structs:
            self.emit(f"typedef struct {{ {name} *data; long long len; long long cap; "
                      f"long long *ref; }} ForgeArray_{name};")
        nested_early = self.collect_nested_array_types()
        from .sizedarrays import array_elem as _array_elem
        seen_array_cnames = set()
        for t in nested_early:
            # Row spellings of one array-of-fn type
            # ([fn() -> int], [fn() -> int capabilities {}])
            # share one C typedef name; emit it once.
            if self._c_type(t) in seen_array_cnames:
                continue
            seen_array_cnames.add(self._c_type(t))
            self.emit(f"typedef struct {{ {self._c_type(_array_elem(t))} *data; long long len; "
                      f"long long cap; long long *ref; }} {self._c_type(t)};")
        if self.structs or nested_early:
            self.lines.append("")
        nodes = [("struct", name, list(fields.values())) for name, fields in self.structs.items()]
        nodes += [("tuple", tuple_c_name(tt), tuple_elems(tt)) for tt in tuple_types]
        nodes += [("opaque", f"Opaque_{trait}", impls_for_trait(self.program, trait))
                  for trait in opaque_traits]
        order = self._topo_sort_composites(nodes)
        for kind, cname, ftypes in order:
            self._emit_composite_body(kind, cname, ftypes)
        if order:
            self.lines.append("")
        return opaque_traits

    def _emit_composite_body(self, kind, cname, ftypes):
        if kind == "struct":
            self.emit(f"struct {cname} {{")
            for fname, ftype in self.structs[cname].items():
                self.emit(f"    {self._c_type(ftype)} {fname};")
            self.emit("};")
        elif kind == "tuple":
            self.emit(f"struct {cname} {{")
            for i, e in enumerate(ftypes):
                self.emit(f"    {self._c_type(e)} _{i};")
            self.emit("};")
        else:
            trait = cname[len("Opaque_"):]
            impls = impls_for_trait(self.program, trait)
            self.emit(f"struct {cname} {{ long long tag;")
            self.emit("    union {")
            for i, st in enumerate(impls):
                self.emit(f"        {st} _{i};")
            self.emit("    } payload;")
            self.emit("};")

    def _emit_struct_array_helpers(self):
        for name in (self.structs if not self.freestanding else ()):
            arr_t = f"ForgeArray_{name}"
            self.emit(f"static void forge_{name}_array_free({arr_t} a) {{")
            self.emit("    if (a.ref && forge_ref_dec(a.ref) == 0) {")
            self.emit("        for (long long i = 0; i < a.len; i++) {")
            free_code = self.struct_free_code("a.data[i]", name)
            if free_code:
                self.emit(f"            {free_code}")
            self.emit("        }")
            self.emit("        if (a.data) memset(a.data, 0, (size_t)a.cap * sizeof(*a.data)); free(a.data); forge_arr_ref_free(a.ref); forge_counter_inc(FORGE_CTR_ARR_FREES);")
            self.emit("    }")
            self.emit("}")
            self._emit_struct_get_set(name, arr_t)
            self._emit_struct_push(name, arr_t)
        if self.structs:
            self.lines.append("")

    def _emit_struct_get_set(self, name, arr_t):
        for suffix, check in (("", True), ("_fast", False)):
            self._emit_struct_get_set_one(name, arr_t, suffix, check)
        # Trap locations: _loc variants carry file:line and
        # report index/len, like the scalar array helpers.
        self.emit(f"static {name} forge_{name}_get_loc({arr_t} a, long long i, const char *file, int line) {{")
        self.emit('    if (i < 0 || i >= a.len) forge_fail_oob_loc("array", i, a.len, file, line);')
        self.emit(f"    {name} v = a.data[i];")
        own_code = self.struct_own_code("v", name)
        if own_code:
            self.emit(f"    {own_code}")
        self.emit("    return v;")
        self.emit("}")
        self.emit(f"static void forge_{name}_set_loc({arr_t} *a, long long i, {name} v, const char *file, int line) {{")
        self.emit('    if (i < 0 || i >= a->len) forge_fail_oob_loc("array", i, a->len, file, line);')
        old_free = self.struct_free_code("a->data[i]", name)
        if old_free:
            self.emit(f"    {old_free}")
        self.emit("    a->data[i] = v;")
        self.emit("}")

    def _emit_struct_get_set_one(self, name, arr_t, suffix, check):
        self.emit(f"static {name} forge_{name}_get{suffix}({arr_t} a, long long i) {{")
        if check:
            self.emit('    if (i < 0 || i >= a.len) forge_fail("array index out of bounds", FORGE_FAIL_BOUNDS);')
        self.emit(f"    {name} v = a.data[i];")
        own_code = self.struct_own_code("v", name)
        if own_code:
            self.emit(f"    {own_code}")
        self.emit("    return v;")
        self.emit("}")
        self.emit(f"static void forge_{name}_set{suffix}({arr_t} *a, long long i, {name} v) {{")
        if check:
            self.emit('    if (i < 0 || i >= a->len) forge_fail("array index out of bounds", FORGE_FAIL_BOUNDS);')
        old_free = self.struct_free_code("a->data[i]", name)
        if old_free:
            self.emit(f"    {old_free}")
        self.emit("    a->data[i] = v;")
        self.emit("}")

    def _emit_struct_push(self, name, arr_t):
        # Perf slice (30 Dec 2026): slow path out of line, inline
        # fast-path wrapper below -- mirrors FORGE_ARRAY_HELPERS
        # in runtime/native.h and cg_emit_struct_helpers in
        # examples/selfhost_codegen.fg.
        self.emit(f"static void forge_{name}_push_slow({arr_t} *a, {name} v) {{")
        own = self.struct_own_code("nd[i]", name)
        self.emit("    if (a->ref && *a->ref > 1) {")
        self.emit("        /* Copy-on-write (fix track): this array is")
        self.emit("           shared, so growing it in place would")
        self.emit("           realloc the shared buffer and leave the")
        self.emit("           other holders dangling — the two-sided")
        self.emit("           probe double-freed in realloc. Detach")
        self.emit("           first, mirroring FORGE_ARRAY_HELPERS:")
        self.emit("           fresh buffer, copy slots gaining")
        self.emit("           ownership of their fields each (the")
        self.emit("           struct free path frees one hold per")
        self.emit("           slot, so the inc keeps the counts")
        self.emit("           exact), drop this holder's count on")
        self.emit("           the old buffer without freeing it. */")
        self.emit("        long long oc = a->cap ? a->cap : 4;")
        self.emit(f"        {name} *nd = ({name} *)malloc(sizeof({name}) * (size_t)oc);")
        self.emit('        if (!nd) forge_fail("out of memory", FORGE_FAIL_OOM);')
        self.emit("        for (long long i = 0; i < a->len; i++) {")
        self.emit(f"            nd[i] = a->data[i];{(' ' + own) if own else ''}")
        self.emit("        }")
        self.emit("        (*a->ref)--;")
        self.emit("        a->data = nd; a->cap = oc; a->ref = forge_arr_ref_new();")
        self.emit("    }")
        self.emit("    if (a->len >= a->cap) {")
        self.emit("        long long nc = a->cap ? a->cap * 2 : 4;")
        self.emit(f"        {name} *nd = ({name} *)realloc(a->data, sizeof({name}) * (size_t)nc);")
        self.emit('        if (!nd) forge_fail("out of memory", FORGE_FAIL_OOM);')
        self.emit("        a->data = nd; a->cap = nc;")
        self.emit("    }")
        self.emit("    a->data[a->len++] = v;")
        self.emit("}")
        self.emit(f"static FORGE_ALWAYS_INLINE void forge_{name}_push({arr_t} *a, {name} v) {{")
        self.emit("    if (FORGE_LIKELY(a->len < a->cap && (!a->ref || __atomic_load_n(a->ref, __ATOMIC_ACQUIRE) <= 1))) {")
        self.emit("        a->data[a->len++] = v;")
        self.emit("        return;")
        self.emit("    }")
        self.emit(f"    forge_{name}_push_slow(a, v);")
        self.emit("}")

    def _emit_func_prototypes(self):
        for fn in self.program.funcs:
            if getattr(fn, "type_params", None):
                continue
            if fn.name != "main":
                # accept4/fcntl64: the runtime header already
                # declares these (sys/socket.h under _GNU_SOURCE,
                # fcntl.h) with prototypes the int-mapped extern
                # signature cannot match (sockaddr/socklen_t
                # pointers; variadic), so redeclaring them is a
                # conflicting-types error. The header declaration
                # is the one calls use.
                if getattr(fn, "is_extern", False) and fn.name in (
                        "accept4", "fcntl64"):
                    continue
                sig = self.c_sig_extern(fn) if getattr(fn, "is_extern", False) else self.c_sig(fn)
                self.emit(f"{sig};")
        self.lines.append("")

    def _emit_opaque_helpers(self, opaque_traits):
        for trait in opaque_traits:
            impls = impls_for_trait(self.program, trait)
            cname = f"Opaque_{trait}"
            self.emit(f"static {cname} forge_copy_{cname}({cname} v) {{")
            self.emit("    switch (v.tag) {")
            for i, st in enumerate(impls):
                own = self.struct_own_code(f"v.payload._{i}", st)
                self.emit(f"    case {i}:")
                if own:
                    for line in own.strip().split("\n"):
                        self.emit(f"        {line.strip()}")
                self.emit("        break;")
            self.emit("    }")
            self.emit("    return v;")
            self.emit("}")
            self.emit(f"static void forge_free_{cname}({cname} v) {{")
            self.emit("    switch (v.tag) {")
            for i, st in enumerate(impls):
                free = self.struct_free_code(f"v.payload._{i}", st)
                self.emit(f"    case {i}:")
                if free:
                    self.emit(f"        {free}")
                self.emit("        break;")
            self.emit("    }")
            self.emit("}")
        if opaque_traits:
            self.lines.append("")

    def _emit_spawn_wrappers(self):
        spawns = []
        for fn in self.program.funcs:
            if getattr(fn, "type_params", None) or getattr(fn, "is_extern", False):
                continue
            self.collect_spawns(fn.body, spawns)
        seen_wrappers = set()
        for call in spawns:
            if call.name in seen_wrappers:
                continue
            seen_wrappers.add(call.name)
            site = self._generic_site_arg(call.name, "spawn")
            site_arg = f", {site}" if site is not None else ""
            if call.args:
                self.emit(f"static void *forge_thread_{call.name}(void *arg) {{")
                self.emit(f"    long long v = *(long long *)arg; memset(arg, 0, sizeof(long long)); free(arg); forge_in_task = 1; {call.name}(v{site_arg}); return NULL;")
                self.emit("}")
            else:
                self.emit(f"static void *forge_thread_{call.name}(void *arg) {{")
                self.emit(f"    (void)arg; forge_in_task = 1; {call.name}({site if site is not None else ''}); return NULL;")
                self.emit("}")
        if seen_wrappers:
            self.lines.append("")
        self._emit_task_wrappers()

    def _emit_task_wrappers(self):
        # Typed workers: one thread wrapper per spawn_task
        # callee, in first-use order over the concrete
        # functions. The wrapper runs the callee, copies its
        # typed return value into the result slot, and marks
        # the slot panicked (via the cleanup handler) if the
        # callee fail()s, so join_task traps instead of
        # hanging.
        tasks = []

        def walk(node):
            if isinstance(node, A.Call) and node.name == "spawn_task" \
                    and node.args and isinstance(node.args[0], A.Var):
                tasks.append(node)
            if isinstance(node, (list, tuple)):
                for item in node:
                    walk(item)
                return
            fields = getattr(node, "__dict__", None)
            if fields:
                for value in fields.values():
                    if isinstance(value, (list, tuple)) or \
                            hasattr(value, "__dict__"):
                        walk(value)

        for fn in self.program.funcs:
            if getattr(fn, "type_params", None) or \
                    getattr(fn, "is_extern", False):
                continue
            if fn.body is not None:
                walk(fn.body)
        seen = set()
        for call in tasks:
            callee = call.args[0].name
            if callee in seen:
                continue
            seen.add(callee)
            ret = self.func_ret.get(callee, "int")
            ct = self._c_type(ret)
            site = self._generic_site_arg(callee, "spawn")
            params = self.func_params.get(callee) or []
            blob = not (len(params) == 0 or (
                len(params) == 1 and params[0][1] == "int"))
            if blob:
                fields = "".join(
                    f"{self._c_type(pt)} a{i}; "
                    for i, (_pn, pt) in enumerate(params))
                self.emit(
                    f"typedef struct {{ long long handle; "
                    f"{fields}}} ForgeTaskArgs_{callee};")
                args = ", ".join(
                    f"__forge_a{i}"
                    for i in range(len(params)))
                call_code = f"{callee}({args}" + \
                    (f", {site})" if site is not None else ")")
            elif len(call.args) == 2:
                call_code = f"{callee}(__forge_v" + \
                    (f", {site})" if site is not None else ")")
            else:
                call_code = f"{callee}({site if site is not None else ''})"
            self.emit(f"static void *forge_task_thread_{callee}"
                      f"(void *arg) {{")
            if blob:
                act = f"ForgeTaskArgs_{callee}"
                self.emit(f"    {act} *__forge_ta = "
                          f"({act} *)arg;")
                self.emit("    long long __forge_h = "
                          "__forge_ta->handle;")
                for i, (_pn, pt) in enumerate(params):
                    self.emit(
                        f"    {self._c_type(pt)} __forge_a{i} "
                        f"= __forge_ta->a{i};")
                self.emit(f"    memset(__forge_ta, 0, "
                          f"sizeof({act})); free(__forge_ta);")
            else:
                self.emit("    ForgeTaskArg *__forge_ta = "
                          "(ForgeTaskArg *)arg;")
                self.emit("    long long __forge_h = __forge_ta->handle;")
                if len(call.args) == 2:
                    self.emit("    long long __forge_v = __forge_ta->arg;")
                self.emit("    memset(__forge_ta, 0, "
                          "sizeof(ForgeTaskArg)); free(__forge_ta);")
            self.emit("    forge_in_task = 1;")
            self.emit("    pthread_cleanup_push(forge_task_panicked, "
                      "(void *)(intptr_t)__forge_h);")
            self.emit(f"    {ct} __forge_r = {call_code};")
            self.emit("    forge_task_complete(__forge_h, "
                      "&__forge_r, sizeof(__forge_r));")
            self.emit("    pthread_cleanup_pop(0);")
            self.emit("    return NULL;")
            self.emit("}")
        if seen:
            self.lines.append("")

    def c_sig_extern(self, fn):
        # C ABI types: Forge int is long long internally, but a real
        # C function like puts/system returns int, and its str param
        # is const char * in the standard library.
        def ct(t):
            if t == "int":
                return "int"
            if t == "str":
                return "const char *"
            return self._c_type(t)
        params = ", ".join(f"{ct(pt)} {pn}" for pn, pt in fn.params)
        return f"{ct(fn.ret)} {fn.name}({params if params else 'void'})"

    def emit(self, text=""):
        self.lines.append(("    " * self.indent) + text if text else "")

    def c_sig(self, fn):
        mut_names = {pn for pn, _pt in
                     (getattr(fn, "mut_params", None) or [])}
        params = ", ".join(
            f"{self._c_type(pt)} *__forge_mut_{pn}"
            if pn in mut_names else f"{self._c_type(pt)} {pn}"
            for pn, pt in fn.params)
        # Contracts v1: a requires function takes a hidden blame
        # site (NULL = proved at the call site) in safe mode.
        # Fast mode strips it with the checks. main has no caller
        # to pass one; its requires is checked at entry.
        if self.mode == "safe" and fn.name != "main" and \
                getattr(fn, "requires", None) is not None:
            site = "const char *__forge_contract_site"
            params = params + ", " + site if params else site
        # A never function never returns, so its C signature is
        # void: no value is ever produced to declare.
        ret = "void" if fn.ret == "never" else self._c_type(fn.ret)
        return f"{ret} {fn.name}({params if params else 'void'})"

    @staticmethod
    def c_str_literal(value):
        out = []
        for ch in value:
            mapping = {"\n": "\\n", "\t": "\\t", "\r": "\\r", "\\": "\\\\", '"': '\\"', "\0": "\\0"}
            out.append(mapping.get(ch, ch))
        return '"' + "".join(out) + '"'

    def trap_loc_args(self, node):
        """Trap locations: `, "file", line` arguments for the
        runtime _loc trap variants. The file is the basename
        of the defining file so the Python and hosted
        compilers emit byte-identical C (their path spellings
        differ); "" when the source has no file."""
        base = os.path.basename(self.current_file) if self.current_file else ""
        return f", {self.c_str_literal(base)}, {getattr(node, 'line', 0) or 0}"

    def guard_text(self, guard):
        """Trap locations: fill the loopproof guard's file
        placeholder with this function's defining-file
        basename (see loopproof.TRAP_FILE_PLACEHOLDER).
        Loopproof guard text spells variables bare; a mut
        parameter's C name is (*__forge_mut_<name>) and a
        captured variable's is __forge_e-><name>, so rewrite
        both outside string literals.  A needs lambda
        capturing its provider box (__svc_fs_N) is the case
        that exposed the capture half."""
        rewrites = [(pn, f"(*__forge_mut_{pn})")
                    for pn in self._mut_params
                    if self._is_mut_var(pn)]
        if self._cap_stack:
            rewrites += [(name, code)
                         for name, code in self._cap_stack[-1].items()
                         if self._capture_code(name) is not None]
        if rewrites:
            parts = re.split(r'("[^"]*")', guard)
            for i in range(0, len(parts), 2):
                for pn, code in rewrites:
                    parts[i] = re.sub(
                        r"\b" + re.escape(pn) + r"\b",
                        code.replace("\\", "\\\\"), parts[i])
            guard = "".join(parts)
        base = os.path.basename(self.current_file) if self.current_file else ""
        esc = base.replace("\\", "\\\\").replace('"', '\\"')
        return guard.replace("__FORGE_TRAP_FILE__", esc)

    def _open_hoist_block(self, stmt):
        """PERF2: open a block declaring hoisted restrict
        data/len pointers for `stmt` (a loop). Returns True when
        a block was opened (caller must _close_hoist_block)."""
        hoists = self._hoists.get(id(stmt))
        if not hoists:
            return False
        self.emit("{")
        self.indent += 1
        for arr, elem, ptr, lname in hoists:
            arr_code = (f"(*__forge_mut_{arr})"
                        if self._is_mut_var(arr)
                        else self._capture_code(arr) or arr)
            self.emit(f"{self._c_type(elem)} *restrict {ptr} = "
                      f"{arr_code}.data;")
            self.emit(f"long long {lname} = {arr_code}.len; "
                      f"(void){lname};")
        return True

    def _close_hoist_block(self, opened):
        if opened:
            self.indent -= 1
            self.emit("}")

    def expr_type(self, expr):
        return self._types.get(id(expr), "int")

    def attach_types(self, types):
        self._types = types

    def fn_value_uses(self):
        """Function names used as values (checker-stamped Var nodes
        with is_fn_value), first-use order (Top-500 #101). Walks
        every concrete function body, including lambda bodies
        nested inside them; template bodies are skipped (their
        Var nodes are unstamped)."""
        uses = []
        seen = set()

        def walk(node):
            if isinstance(node, A.Var) and getattr(node, "is_fn_value", False):
                if node.name not in seen:
                    seen.add(node.name)
                    uses.append(node.name)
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

        for fn in self.program.funcs:
            if getattr(fn, "type_params", None):
                continue
            if getattr(fn, "body", None) is not None:
                walk(fn.body)
        return uses

    def gen_lambda_trampoline(self, lam, lid):
        """Generate one lambda's trampoline (Top-500 #101): the C
        function the closure struct points at. Mirrors gen_func:
        fresh codegen state, the env cast first, captures read
        through __forge_e->name, parameters owned like function
        parameters, defers + owned frees at the end for void
        lambdas. The trampoline's own parameters seed the body's
        shadow frame, so a parameter shadows a capture of the
        same name."""
        from .fntypes import fn_env_name, fn_lambda_name, fn_parts, is_fn_type
        _params, ret = fn_parts(lam.fn_type)
        self._mut_params = {}
        self.current_fn = fn_lambda_name(lid)
        self._current_contract_fn = None
        self._in_ensures = False
        self._old_temps = {}
        self.moved_fields = set()
        self.drop_receiver = None
        self._check_cache = {}
        self._facts = {}
        self._let_stack = []
        self.scope_stack = []
        enclosing = self._lambda_enclosing.get(id(lam))
        self.current_file = (getattr(enclosing, "file", "") or ""
                             if enclosing is not None else "")
        self.owned_stack = [{}]
        self.local_types = {}
        self.loop_frames = []
        self.loop_labels = []
        self.loop_end_labels = []
        self.loop_cont_labels = []
        self.defer_stack = [[]]
        self.defer_loop_stack = []
        self._cap_stack = [{name: f"__forge_e->{name}"
                            for name, _ct in (lam.captures or [])}]
        self._shadow_stack = []
        self._ret_declared_stack = []
        for pn, pt in lam.params:
            self.local_types[pn] = pt
            if pt == "str" or self.is_array_type(pt) or self.is_struct_type(pt) \
                    or is_union_type(pt) or is_opaque_type(pt) or is_fn_type(pt) \
                    or self.is_enum_type(pt):
                self.owned_stack[0][pn] = pt
        sig_params = ", ".join(["void *__forge_env"]
                               + [f"{self._c_type(pt)} {pn}" for pn, pt in lam.params])
        self.emit(f"static {self._c_type(ret)} {fn_lambda_name(lid)}({sig_params}) {{")
        self.indent += 1
        # #47 backtraces: push the trampoline's frame on entry
        # (debug only). The frame is named for the trampoline's C
        # name (__forge_lambda_<id>); the file is the enclosing
        # function's file, the line is the lambda's line.
        if self.debug:
            lam_line = getattr(lam, "line", None) or 0
            self.emit(f"forge_bt_push(\"{fn_lambda_name(lid)}\", "
                      f"{self.c_str_literal(self.current_file)}, {lam_line});")
        for pn, pt in lam.params:
            if pt == "str" or self.is_array_type(pt) or self.is_struct_type(pt) \
                    or is_union_type(pt) or is_opaque_type(pt) or is_tuple_type(pt) \
                    or is_fn_type(pt) or self.is_enum_type(pt):
                self.emit(f"int {self.moved_flag(pn)} = 0;")
        if lam.captures:
            self.emit(f"{fn_env_name(lid)} *__forge_e = ({fn_env_name(lid)} *)__forge_env;")
        else:
            self.emit("(void)__forge_env;")
        self.gen_block(lam.body, ret,
                       shadow_names=[pn for pn, _pt in lam.params])
        if ret == "void":
            self._emit_defer_frame(self.defer_stack[0], ret)
            self.emit_free_owned()
            if self.debug:
                self.emit("forge_bt_pop();")
        self.indent -= 1
        self.emit("}")
        self.lines.append("")
        self.current_fn = None
        self.drop_receiver = None
        self.owned_stack = [{}]
        self.loop_frames = []
        self.loop_labels = []
        self.loop_end_labels = []
        self.loop_cont_labels = []
        self.defer_stack = [[]]
        self.defer_loop_stack = []
        self._cap_stack = []
        self._shadow_stack = []
        self._ret_declared_stack = []

    def emit_lambda_support(self):
        """Emit the closure support block (Top-500 #101): one env
        struct + env-free function per lambda, one wrapper per bare
        function used as a value, and one trampoline per lambda.
        Order matters: wrappers come before trampolines (a
        trampoline may reference a wrapper for a bare fn name in
        the lambda body), and the whole block comes after the
        prototypes (trampolines and wrappers call user functions)
        and before the function bodies (which reference the
        trampolines and wrappers)."""
        from .fntypes import (
            find_lambdas,
            fn_env_free_name,
            fn_env_name,
            fn_lambda_name,
            fn_parts,
            fn_wrap_name,
        )
        lambdas = find_lambdas(self.program)
        self._lambda_ids = {id(lam): i for i, lam in enumerate(lambdas)}
        # Enclosing function per lambda (for #line file info), in
        # the same walk order as find_lambdas.
        enclosing = {}

        def walk(node, out):
            if isinstance(node, A.Lambda):
                out.append(node)
            if isinstance(node, (list, tuple)):
                for x in node:
                    walk(x, out)
                return
            if isinstance(node, dict):
                for v in node.values():
                    walk(v, out)
                return
            if hasattr(node, "__dict__"):
                for v in vars(node).values():
                    walk(v, out)

        for fn in self.program.funcs:
            if getattr(fn, "type_params", None):
                continue
            if getattr(fn, "body", None) is not None:
                per_fn = []
                walk(fn.body, per_fn)
                for lam in per_fn:
                    enclosing[id(lam)] = fn
        self._lambda_enclosing = enclosing
        uses = self.fn_value_uses()
        if not lambdas and not uses:
            return
        # Env structs + env-free functions.
        for lid, lam in enumerate(lambdas):
            env_t = fn_env_name(lid)
            members = ["long long ref", "void (*drop)(void *)"]
            members += [f"{self._c_type(ct)} {name}"
                        for name, ct in (lam.captures or [])]
            self.emit(f"typedef struct {{ {'; '.join(members)}; }} {env_t};")
            free_name = fn_env_free_name(lid)
            self.emit(f"static void {free_name}(void *p) {{")
            self.emit(f"    {env_t} *e = ({env_t} *)p;")
            for name, ct in (lam.captures or []):
                code = self.closure_free_code(f"e->{name}", ct)
                if code:
                    self.emit(f"    {code}")
            self.emit("    free(e);")
            self.emit("}")
        # Trampoline prototypes: a trampoline's body may contain a
        # nested lambda literal, so it can reference a trampoline
        # defined later (the inner one) — declare them all up front.
        # Wrappers need none: they are defined before the
        # trampolines and only call user functions (prototyped
        # above this block).
        for lid, lam in enumerate(lambdas):
            params, ret = fn_parts(lam.fn_type)
            sig_params = ", ".join(["void *"] + [self._c_type(pt) for pt in params])
            self.emit(f"static {self._c_type(ret)} {fn_lambda_name(lid)}({sig_params});")
        # Wrappers: a bare function used as a value needs a
        # trampoline-shaped entry point (env first, ignored).
        for name in uses:
            params = self.func_params[name]
            ret = self.func_ret[name]
            wrap = fn_wrap_name(name)
            sig_params = ", ".join(["void *__forge_env"]
                                   + [f"{self._c_type(pt)} {pn}" for pn, pt in params])
            self.emit(f"static {self._c_type(ret)} {wrap}({sig_params}) {{")
            self.emit("    (void)__forge_env;")
            args = ", ".join(pn for pn, _pt in params)
            site = self._generic_site_arg(name, "indirect call")
            if site is not None:
                args = args + ", " + site if args else site
            if ret == "void":
                self.emit(f"    {name}({args});")
            else:
                self.emit(f"    return {name}({args});")
            self.emit("}")
        # Trampolines.
        for lid, lam in enumerate(lambdas):
            self.gen_lambda_trampoline(lam, lid)

    def _contract_site_arg(self, call):
        """Hidden blame-site argument for a direct call to a
        requires function, or None when the callee has no
        requires (or fast mode stripped the residue). NULL when
        the prover discharged this call site."""
        if self.mode != "safe":
            return None
        callee = self.func_contracts.get(call.name)
        if callee is None or getattr(callee, "requires", None) is None \
                or call.name == "main":
            return None
        if getattr(call, "_contract_proved", False):
            return "NULL"
        import os

        from .contracts import display_name, requires_msg
        if self.current_file:
            site = f"{os.path.basename(self.current_file)}:{call.line}"
        else:
            site = f"line {call.line}"
        return self.c_str_literal(requires_msg(
            display_name(callee), callee.requires, site))

    def _generic_site_arg(self, name, site):
        """Blame-site argument for indirect/spawn entry points,
        which cannot carry the original call site in v1."""
        if self.mode != "safe":
            return None
        callee = self.func_contracts.get(name)
        if callee is None or getattr(callee, "requires", None) is None:
            return None
        from .contracts import display_name, requires_msg
        return self.c_str_literal(requires_msg(
            display_name(callee), callee.requires, site))

    def contract_clause_code(self, clause, ensures=False,
                             inv_base=None, inv_fields=None):
        """C code for one clause expression. Facts/cache are
        cleared so no body proof leaks into it, and the
        measurement toggles do not disable clause-internal
        checks. Invariants v1: inv_base/inv_fields map bare
        field names to field reads on the checked value."""
        saved = (self._facts, self._check_cache, self.no_bounds_checks,
                 self.no_overflow_checks, self._in_ensures,
                 self._inv_base, self._inv_fields)
        self._facts = {}
        self._check_cache = {}
        self.no_bounds_checks = False
        self.no_overflow_checks = False
        self._in_ensures = ensures
        self._inv_base = inv_base
        self._inv_fields = inv_fields or set()
        try:
            return self.gen_expr(clause)
        finally:
            (self._facts, self._check_cache, self.no_bounds_checks,
             self.no_overflow_checks, self._in_ensures,
             self._inv_base, self._inv_fields) = saved

    def blame_value_lines(self, clause, ensures=False,
                          inv_base=None, inv_fields=None,
                          blame_types=None):
        """Counterexamples v1: forge_blame_* calls showing the
        clause atoms' actual values (ints/bools/floats in
        full, arrays as len only, strings truncated by the
        runtime helper). Index-read atoms are not shown
        (evaluating one for display could itself fault);
        struct/enum/fn/tuple atoms have no cheap safe
        spelling and are skipped. Atom order and labels match
        the static counterexample constructor."""
        from .contracts import _ce_atoms, is_old_call
        blame_types = blame_types or {}
        lines = []
        seen = set()
        for label, atom, _is_bool in _ce_atoms(clause)[0]:
            if isinstance(atom, A.Index):
                continue
            if isinstance(atom, A.Call) and atom.name == "len":
                typ = "int"
            elif is_old_call(atom):
                inner = atom.args[0]
                typ = blame_types.get(
                    getattr(inner, "name", None),
                    self.expr_type(inner))
            elif isinstance(atom, A.Var):
                typ = blame_types.get(atom.name,
                                      self.expr_type(atom))
            else:
                typ = self.expr_type(atom)
            show_label = label
            if self.is_array_type(typ):
                show_label = f"len({label})"
                typ = "int"
                code = self.contract_clause_code(
                    atom, ensures=ensures, inv_base=inv_base,
                    inv_fields=inv_fields)
                code = f"({code}).len"
            elif typ in ("int", "i8", "i16", "i32", "u8", "u16",
                         "u32", "bool", "float", "str"):
                code = self.contract_clause_code(
                    atom, ensures=ensures, inv_base=inv_base,
                    inv_fields=inv_fields)
            else:
                continue
            if show_label in seen:
                continue
            seen.add(show_label)
            lit = self.c_str_literal(show_label)
            if typ == "bool":
                lines.append(
                    f"forge_blame_bool({lit}, (int)({code}));")
            elif typ == "float":
                lines.append(
                    f"forge_blame_float({lit}, (double)({code}));")
            elif typ == "str":
                lines.append(f"forge_blame_str({lit}, {code});")
            else:
                lines.append(
                    f"forge_blame_int({lit}, (long long)({code}));")
        return lines

    def emit_contract_check(self, clause, msg_code, ensures=False,
                            guard_site=False, inv_base=None,
                            inv_fields=None, blame_types=None):
        """Emit one runtime contract check (safe mode only). The
        clause is evaluated with forge_contract_ctx set, so a
        fault inside it (bounds/div/overflow) reports as this
        contract failure. Counterexamples v1: the blame
        message carries the clause atoms' actual values,
        built before the clause runs so an inner fault
        reports them too."""
        if self.mode != "safe":
            return
        code = self.contract_clause_code(
            clause, ensures=ensures, inv_base=inv_base,
            inv_fields=inv_fields)
        blame = self.blame_value_lines(
            clause, ensures=ensures, inv_base=inv_base,
            inv_fields=inv_fields, blame_types=blame_types)
        if guard_site:
            self.emit("if (__forge_contract_site != NULL) {")
            self.indent += 1
        if blame:
            self.emit(f"forge_blame_reset({msg_code});")
            for line in blame:
                self.emit(line)
            self.emit("forge_blame_done();")
            self.emit("forge_contract_ctx = forge_blame_buf;")
            self.emit(f"if (!({code})) {{ "
                      f"forge_fail(forge_blame_buf, "
                      f"FORGE_FAIL_CONTRACT); }}")
        else:
            self.emit(f"forge_contract_ctx = {msg_code};")
            self.emit(f"if (!({code})) {{ forge_fail({msg_code}, "
                      f"FORGE_FAIL_CONTRACT); }}")
        self.emit("forge_contract_ctx = NULL;")
        if guard_site:
            self.indent -= 1
            self.emit("}")

    def _invariant_site(self, line):
        import os
        if self.current_file:
            return f"{os.path.basename(self.current_file)}:{line}"
        return f"line {line}"

    def emit_invariant_checks(self, stmt, chain_node, containers):
        """Invariants v1: after a field/index assignment, check
        every invariant-typed container prefix of the target
        chain, innermost first. `containers` is the list of
        (depth, prefix node) to check; proved depths (from the
        contract analysis) skip emission. Safe mode only: fast
        mode strips the residue, like contract checks."""
        if self.mode != "safe" or not self.struct_invariants:
            return
        proved = getattr(stmt, "_inv_proved_depths", set())
        for depth, node in reversed(containers):
            if depth in proved:
                continue
            sd = self.struct_invariants.get(self.expr_type(node))
            if sd is None:
                continue
            from .contracts import invariant_msg
            msg = self.c_str_literal(invariant_msg(
                sd.name, sd.invariant,
                self._invariant_site(stmt.line)))
            base_code = self.gen_expr(node)
            self.emit_contract_check(
                sd.invariant, msg, inv_base=base_code,
                inv_fields={f for f, _t in sd.fields},
                blame_types=dict(sd.fields))

    @staticmethod
    def _chain_prefixes(node):
        """[(depth, node)] for a Var-rooted field chain, root
        at depth 0; None when not Var-rooted."""
        chain = []
        cur = node
        while isinstance(cur, A.FieldAccess):
            chain.append(cur)
            cur = cur.base
        if not isinstance(cur, A.Var):
            return None
        chain.reverse()
        return [(0, cur)] + [(d, fa) for d, fa in
                             enumerate(chain, 1)]

    def _func_sig_and_main_shim(self, fn):
        if fn.name == "main" and not self.freestanding:
            self.emit("int forge_qasida_main(int __forge_argc, "
                      "char **__forge_argv);")
            self.emit("int main(int __forge_argc, char **__forge_argv) { "
                      "return forge_run_main(forge_qasida_main, "
                      "__forge_argc, __forge_argv); }")
            self.lines.append("")
        if fn.name == "main":
            return ("long long qasida_main(void)"
                    if self.freestanding
                    else "int forge_qasida_main(int __forge_argc, "
                         "char **__forge_argv)")
        return self.c_sig(fn)

    def _owned_param_type(self, pt, include_tuple=False):
        """Parameter types that own their value after
        copy-on-call. Tuple params get a moved flag but are
        not entered in owned_stack, hence include_tuple."""
        from .fntypes import is_fn_type
        return (pt == "str" or self.is_array_type(pt)
                or self.is_struct_type(pt) or is_union_type(pt)
                or is_opaque_type(pt)
                or (include_tuple and is_tuple_type(pt))
                or is_fn_type(pt) or self.is_enum_type(pt))

    def _gen_entry_contracts(self, fn):
        # Contracts v1: requires at entry. The hidden site is
        # NULL when the call site was proved; main checks with a
        # generic entry blame.
        if getattr(fn, "requires", None) is not None:
            if fn.name == "main":
                from .contracts import display_name, requires_msg
                self.emit_contract_check(
                    fn.requires,
                    self.c_str_literal(requires_msg(
                        display_name(fn), fn.requires, "entry")),
                    blame_types=dict(fn.params))
            else:
                self.emit_contract_check(
                    fn.requires, "__forge_contract_site",
                    guard_site=True,
                    blame_types=dict(fn.params))
        # Old/new v1: entry snapshots for old(expr) in ensures,
        # after the requires check (caller blame first), safe
        # mode only — fast mode strips the residue, snapshots
        # included. A fault while snapshotting is the ensures
        # contract failure (callee blame) via forge_contract_ctx.
        # Snapshot types are value types (checker-enforced), so
        # the temp owns nothing and needs no free.
        if self.mode == "safe" and \
                getattr(fn, "ensures", None) is not None:
            from .contracts import clause_text, display_name, ensures_msg, old_exprs
            msg = self.c_str_literal(ensures_msg(
                display_name(fn), fn.ensures))
            for i, inner in enumerate(old_exprs(fn.ensures)):
                temp = f"__forge_old_{i}"
                self._old_temps[clause_text(inner)] = temp
                code = self.contract_clause_code(inner)
                self.emit(f"forge_contract_ctx = {msg};")
                self.emit(f"{self._c_type(self.expr_type(inner))} "
                          f"{temp} = {code};")
                self.emit("forge_contract_ctx = NULL;")

    def gen_func(self, fn):
        self.current_fn = fn.name
        self._current_contract_fn = fn
        self._in_ensures = False
        self._old_temps = {}
        self.moved_fields = set()
        # Destructor hooks (Top-500 #33): a drop method's own
        # receiver parameter must not hook on its return free,
        # or the hook would call itself forever (the receiver
        # is an owned param, so its death would re-enter drop).
        # The free itself still runs; only the hook is skipped
        # for this one name. Corner, documented: a local inside
        # drop that shadows the receiver name also skips its
        # hook — do not shadow the receiver name inside drop.
        self.drop_receiver = (fn.params[0][0]
                              if fn.name.endswith("__drop") and fn.params
                              else None)
        self._check_cache = {}
        self._facts = {}
        # Contracts v1: requires intervals seed the overflow
        # facts, so a check the clause proves is elided.
        if getattr(fn, "requires", None) is not None:
            from .contracts import requires_interval_facts
            for var, lo, hi in requires_interval_facts(fn.requires):
                self._facts[var] = (
                    lo if lo is not None else self.INT_MIN,
                    hi if hi is not None else self.INT_MAX)
        self._let_stack = []
        self.scope_stack = []
        self.current_file = getattr(fn, "file", "") or ""
        self.owned_stack = [{}]
        self.local_types = {}
        self.loop_frames = []
        self.loop_labels = []
        self.loop_end_labels = []
        self.loop_cont_labels = []
        # Deferred calls, one list per enclosing block (innermost
        # last). A block's defers run at its exit, innermost
        # first within the block (LIFO); returns and loop exits
        # run the frames they abandon. defer_loop_stack holds
        # the defer_stack depth at each loop entry, so break and
        # continue run exactly the frames entered inside the loop.
        self.defer_stack = [[]]
        self.defer_loop_stack = []
        # String parameters own their copy after copy-on-call (see gen_expr Call).
        # Array parameters own a reference after refcount-on-call (see gen_expr Call).
        # Struct parameters own their fields after own-on-call (see gen_expr Call).
        # Union and opaque parameters own their value after copy-on-call (see gen_expr Call).
        # Enum parameters own their payload after copy-on-call (see gen_expr Call, leak follow-ups).
        # Fn parameters own an env reference after inc-on-call (see gen_expr Call, Top-500 #101).
        # Tuple parameters own their elements after own-on-call (see gen_expr Call).
        # Mut parameters borrow the caller's place through
        # __forge_mut_<name>: never owned, never freed here.
        self._mut_params = dict(
            getattr(fn, "mut_params", None) or [])
        for pn, pt in fn.params:
            self.local_types[pn] = pt
            if pn in self._mut_params:
                continue
            if self._owned_param_type(pt):
                self.owned_stack[0][pn] = pt
        # Big-stack main (30 Dec 2026): hosted entry runs on a
        # 1 GB-stack thread via forge_run_main (runtime header);
        # the default 8 MB main-thread stack segfaulted the hosted
        # compiler on nested loops with an inner if. The thin C
        # main is emitted first so tools that locate
        # "int main(int __forge_argc, char **__forge_argv) {" in
        # emitted C (sandbox shim, tests) keep working.
        sig = self._func_sig_and_main_shim(fn)
        self.emit(sig + " {")
        self.indent += 1
        # #47 backtraces: push this frame on entry (debug only).
        # The initial line is the definition line; the per-statement
        # stamp in gen_block overwrites it as the function runs.
        # fn.name is the C name here (mangled Struct__method for
        # methods), which is what the trace should show.
        if self.debug:
            fn_file = getattr(fn, "file", "") or ""
            fn_line = getattr(fn, "line", None) or 0
            self.emit(f"forge_bt_push(\"{fn.name}\", "
                      f"{self.c_str_literal(fn_file)}, {fn_line});")
        # Runtime moved flags for owned parameters (move v2):
        # a conditional move of a parameter must be visible
        # to the function-end free, which checks this flag.
        for pn, pt in fn.params:
            if pn in self._mut_params:
                continue
            if self._owned_param_type(pt, include_tuple=True):
                self.emit(f"int {self.moved_flag(pn)} = 0;")
        if fn.name == "main" and not self.freestanding:
            self.emit("forge_args_global.len = __forge_argc > 0 ? __forge_argc - 1 : 0;")
            self.emit("forge_args_global.cap = forge_args_global.len;")
            self.emit("forge_args_global.data = forge_args_global.len ? "
                      "(char **)malloc(sizeof(char *) * (size_t)forge_args_global.len) : NULL;")
            self.emit("for (long long __forge_arg_i = 0; __forge_arg_i < forge_args_global.len; "
                      "__forge_arg_i++) forge_args_global.data[__forge_arg_i] = "
                      "forge_copy_str(__forge_argv[__forge_arg_i + 1]);")
        self._gen_entry_contracts(fn)
        self.gen_block(fn.body, fn.ret)
        if fn.name == "main":
            self._emit_defer_frame(self.defer_stack[0], fn.ret)
            if not self.freestanding:
                self.emit("forge_join_threads();")
                self.emit_free_owned()
            if self.debug:
                self.emit("forge_bt_pop();")
            self.emit("return 0;")
        elif fn.ret == "void":
            self._emit_defer_frame(self.defer_stack[0], fn.ret)
            self.emit_free_owned()
            if self.debug:
                self.emit("forge_bt_pop();")
        self.indent -= 1
        self.emit("}")
        self.lines.append("")
        self.current_fn = None
        self._current_contract_fn = None
        self.drop_receiver = None
        self.owned_stack = [{}]
        self.loop_frames = []
        self.loop_labels = []
        self.loop_end_labels = []
        self.loop_cont_labels = []
        self.defer_stack = [[]]
        self.defer_loop_stack = []

    # ---- Check elimination: intervals, duplicate checks, comparisons ----
    INT_MIN = -(2 ** 63)
    INT_MAX = 2 ** 63 - 1

    def _subtree_has_call(self, node):
        """True if the AST subtree contains a call (a possible mutation)."""
        if isinstance(node, (A.Call, A.MethodCall)):
            return True
        # Top-500 #109: a resolved struct operator is a call.
        if isinstance(node, (A.BinOp, A.UnaryOp)) and \
                getattr(node, "resolved", None):
            return True
        if isinstance(node, (list, tuple)):
            return any(self._subtree_has_call(x) for x in node)
        if isinstance(node, dict):
            return any(self._subtree_has_call(v) for v in node.values())
        if hasattr(node, "__dict__"):
            return any(self._subtree_has_call(v) for v in vars(node).values())
        return False

    def _int_interval(self, node):
        """Proven (lo, hi) for an int expression, or None if unknown.

        Intervals are always clamped to the int64 range: an int
        variable's true value is always inside it, so a fact like
        n >= 2 is (2, INT_MAX), and n - 1 is then provably safe.
        """
        if isinstance(node, A.IntLit):
            v = node.value
            return (max(v, self.INT_MIN), min(v, self.INT_MAX))
        if isinstance(node, A.Var):
            return self._facts.get(node.name, (self.INT_MIN, self.INT_MAX))
        return None

    def _narrow(self, facts, var, lo, hi):
        """Intersect facts[var] with (lo, hi); drop var if empty.

        None means unbounded on that side. Mutates and returns facts.
        """
        lo = self.INT_MIN if lo is None else max(lo, self.INT_MIN)
        hi = self.INT_MAX if hi is None else min(hi, self.INT_MAX)
        if lo > hi:
            facts.pop(var, None)
            return facts
        old = facts.get(var)
        if old is None:
            facts[var] = (lo, hi)
        else:
            nlo, nhi = max(old[0], lo), min(old[1], hi)
            if nlo > nhi:
                facts.pop(var, None)
            else:
                facts[var] = (nlo, nhi)
        return facts

    def _cond_fact(self, cond, truth):
        """(var, lo, hi) proven by a comparison, or None.

        truth=True: the comparison holds; truth=False: it does not.
        Var-vs-int-literal comparisons are tracked, plus (Fix 1 B2)
        var-vs-var where the other side has a singleton interval;
        anything else (including !=) yields no fact.
        """
        if not isinstance(cond, A.BinOp):
            return None
        if cond.op not in ("<", "<=", ">", ">=", "=="):
            return None
        left, right, op = cond.left, cond.right, cond.op
        if isinstance(left, A.IntLit) and isinstance(right, A.Var):
            left, right = right, left
            op = {"<": ">", "<=": ">=", ">": "<", ">=": "<=", "==": "=="}[op]
        lit = None
        if isinstance(left, A.Var) and isinstance(right, A.IntLit):
            lit = right.value
        elif isinstance(left, A.Var) and isinstance(right, A.Var):
            # Fix 1 B2 (DESIGN.md §4.3): var-vs-var where the other
            # side has a singleton interval in _facts — treat it as
            # var-vs-literal. If both sides are singletons, the
            # right side plays the literal (narrow the left var).
            rf = self._facts.get(right.name)
            if rf is not None and rf[0] == rf[1]:
                lit = rf[0]
            else:
                lf = self._facts.get(left.name)
                if lf is not None and lf[0] == lf[1]:
                    left, right = right, left
                    op = {"<": ">", "<=": ">=", ">": "<", ">=": "<=",
                          "==": "=="}[op]
                    lit = lf[0]
                else:
                    return None
        else:
            return None
        if lit is None or not isinstance(left, A.Var):
            return None
        if self.expr_type(left) != "int":
            return None
        if not truth:
            if op == "==":
                return None
            op = {"<": ">=", "<=": ">", ">": "<=", ">=": "<"}[op]
        table = {"<": (None, lit - 1), "<=": (None, lit),
                 ">": (lit + 1, None), ">=": (lit, None),
                 "==": (lit, lit)}
        lo, hi = table[op]
        return (left.name, lo, hi)

    def _apply_cond_facts(self, cond, truth):
        fact = self._cond_fact(cond, truth)
        if fact is not None:
            var, lo, hi = fact
            self._narrow(self._facts, var, lo, hi)

    def _hull_facts(self, f1, f2):
        """Join across two paths: a var keeps the hull of both
        intervals, and only if both paths know it. Anything known on
        one path only is unknown after the join (the other path may
        hold any value)."""
        out = {}
        for var, (lo1, hi1) in f1.items():
            if var in f2:
                lo2, hi2 = f2[var]
                out[var] = (min(lo1, lo2), max(hi1, hi2))
        return out

    def _binop_safe(self, op, lnode, rnode):
        """True if the checked int op provably cannot fail."""
        li = self._int_interval(lnode)
        ri = self._int_interval(rnode)
        if li is None or ri is None:
            return False
        if op == "+":
            lo, hi = li[0] + ri[0], li[1] + ri[1]
        elif op == "-":
            lo, hi = li[0] - ri[1], li[1] - ri[0]
        elif op == "*":
            prods = [a * b for a in li for b in ri]
            lo, hi = min(prods), max(prods)
        elif op in ("/", "%"):
            # forge_div/forge_mod fail on a zero divisor, and on
            # INT_MIN / -1 (div aborts, mod special-cases it, but
            # plain C % on that pair is still UB, so exclude it).
            if not (ri[1] < 0 or ri[0] > 0):
                return False
            return not (li[0] == self.INT_MIN and ri[0] <= -1 <= ri[1])
        else:
            return False
        return self.INT_MIN <= lo and hi <= self.INT_MAX

    def _branch_exits(self, block):
        """True if a block's last statement always leaves it.

        Return and fail()/fail_compile() exit the function; a bare break exits the
        enclosing loop, so following code in the same iteration is
        skipped. Anything else (including a nested if) may fall
        through, so it does not count."""
        stmts = getattr(block, "stmts", None)
        if not stmts:
            return False
        last = stmts[-1]
        if isinstance(last, (A.Return, A.Break, A.Continue)):
            return True
        return bool(isinstance(last, A.ExprStmt) and isinstance(last.expr, A.Call) and last.expr.name in ("fail", "fail_compile"))

    def _str_index_cmp(self, expr):
        """Specialized `s[i] == "a"` / `s[i] == s[j]` / `!=` variants.

        String indexing allocates a fresh 1-char string per access,
        so a bare `s[i] == "a"` pays a malloc, a bounds check, and a
        strcmp. When one side is a string index and the other is a
        1-byte literal (or another string index), compare the bytes
        directly: the bounds check is still emitted in safe mode
        (out-of-bounds must abort exactly as forge_str_at does), but
        no string is allocated. Returns C code, or None to use the
        generic strcmp path. The literal must be exactly 1 byte
        (not 1 character: a multi-byte character's first byte alone
        would compare unequal to the full literal under strcmp).
        """
        def idx_side(node):
            return (isinstance(node, A.Index)
                    and self.expr_type(node.base) == "str")

        def lit1_side(node):
            return (isinstance(node, A.StrLit)
                    and len(node.value.encode("utf-8")) == 1)

        left, right = expr.left, expr.right
        op = "==" if expr.op == "==" else "!="
        sides = []
        if idx_side(left) and lit1_side(right):
            sides = [("idx", left), ("lit", right)]
        elif lit1_side(left) and idx_side(right):
            sides = [("lit", left), ("idx", right)]
        elif idx_side(left) and idx_side(right):
            sides = [("idx", left), ("idx", right)]
        else:
            return None
        n = self.arr_counter
        self.arr_counter += 1
        decls = []
        cmps = []
        for k, (kind, node) in enumerate(sides):
            if kind == "lit":
                cmps.append(f"{self.c_str_literal(node.value)}[0]")
                continue
            base = self.gen_expr(node.base)
            idx = self.gen_expr(node.index)
            ts = f"__forge_sc{n}s{k}"
            ti = f"__forge_sc{n}i{k}"
            tn = f"__forge_sc{n}n{k}"
            decls.append(f"const char *{ts} = {base}; long long {ti} = {idx}; ")
            if self._bounds_on_for(node):
                decls.append(
                    f"long long {tn} = (long long)strlen({ts}); "
                    f"if ({ti} < 0 || {ti} >= {tn}) "
                    f"forge_fail_oob_loc(\"string\", {ti}, {tn}{self.trap_loc_args(node)}); ")
            cmps.append(f"{ts}[{ti}]")
        return "({ " + "".join(decls) + f"({cmps[0]} {op} {cmps[1]}); }})"

    def _facts_update_from_rhs(self, name, rhs, is_let):
        """After `let name = rhs` / `name = rhs`, refresh name's facts.

        Only a `let` is a new binding: branch joins drop let-bound
        names (the binding is gone after the branch), while an
        assignment to an outer variable keeps its joined facts."""
        if isinstance(rhs, A.IntLit):
            v = max(min(rhs.value, self.INT_MAX), self.INT_MIN)
            self._facts[name] = (v, v)
        elif isinstance(rhs, A.Var) and rhs.name in self._facts:
            self._facts[name] = self._facts[rhs.name]
        else:
            self._facts.pop(name, None)
        if is_let:
            for s in self._let_stack:
                s.add(name)

    def gen_block(self, block, ret_type, shadow_names=()):
        """Generate a block's statements. `shadow_names` seeds the
        block's shadow frame with bindings declared by the enclosing
        construct before the block (a for-loop variable, a match
        binding, a trampoline's parameters) — such a name shadows a
        capture of the same name inside the block (Top-500 #101)."""
        self._shadow_stack.append(set(shadow_names))
        self._ret_declared_stack.append(False)
        try:
            for _pf_idx, stmt in enumerate(block.stmts):
                if self.debug and self.current_file:
                    line = getattr(stmt, "line", None)
                    if line:
                        # Column 0: emit() would indent it,
                        # and a #line directive must not be
                        # indented to be safe with cc.
                        esc = self.current_file.replace("\\", "\\\\").replace('"', '\\"')
                        self.lines.append(f'#line {line} "{esc}"')
                        # #47 backtraces: stamp the top frame's
                        # line with this statement's line, before
                        # the statement runs, so a caller frame
                        # shows the line of the call into the
                        # next frame (and the failing frame shows
                        # the failing statement's line).
                        self.emit(f"forge_bt_setline({line});")
                # Push-loop idiom (codegen_stmt._pushfill_match):
                # the preceding lets were emitted normally; a
                # recognised counted push loop lowers to fill().
                _pf = (self._pushfill_match(block.stmts, _pf_idx)
                       if type(stmt).__name__ == "While" else None)
                if _pf is not None:
                    self._gen_pushfill(_pf, stmt)
                else:
                    self.gen_stmt(stmt, ret_type)
        finally:
            self._shadow_stack.pop()
            self._ret_declared_stack.pop()

    def _emit_defer_frame(self, frame, ret_type):
        """Emit one block's deferred calls, LIFO, as statements
        at the exit point. Arguments evaluate here, at exit
        time, in v1 (documented)."""
        for call in reversed(frame):
            self.gen_stmt(A.ExprStmt(call, call.line, call.col), ret_type)

    def _emit_defers_downto(self, depth, ret_type):
        """Emit the defers of every frame from `depth` upward,
        innermost block first, each block LIFO."""
        for frame in reversed(self.defer_stack[depth:]):
            self._emit_defer_frame(frame, ret_type)

    def _loop_target(self, label, stmt):
        """Index (into loop_frames) of the enclosing loop named
        `label` — innermost match wins, so an inner loop may shadow
        an outer label of the same name. The checker guarantees the
        label names an enclosing labeled loop; this is the
        codegen-side guard for the same invariant."""
        for i in range(len(self.loop_labels) - 1, -1, -1):
            if self.loop_labels[i] == label:
                return i
        raise ForgeError(f"break label '{label}' does not name an "
                         f"enclosing loop", stmt.line, stmt.col)

    def _loop_goto_labels(self, stmt):
        """(end, cont) C label names for a labeled loop, or
        (None, None) when the loop carries no label. Only labeled
        loops get labels — unlabeled loops emit byte-identical C
        to before this slice."""
        if getattr(stmt, "label", None) is None:
            return None, None
        n = self.loop_label_counter
        self.loop_label_counter += 1
        return f"__forge_end{n}", f"__forge_cont{n}"

    def _emit_loop_exit(self, target, ret_type):
        """Crossed-frame cleanup for a break/continue out of the
        loop at loop_frames[target] (Top-500 #62): defers downto
        that loop's defer frame, joins for scopes entered inside it
        (depth > target — scopes entered outside it survive), frees
        downto its body frame. The target loop's own for-frame
        (array for-loops) is NOT freed here: the landing point
        runs its post-loop free. For target == innermost this is
        exactly the old unlabeled behaviour (depth > len-1 is
        depth == len)."""
        self._emit_defers_downto(self.defer_loop_stack[target], ret_type)
        for start_var, depth in reversed(self.scope_stack):
            if depth > target:
                self.emit(f"forge_join_scope({start_var});")
        self.emit_free_frames_downto(self.loop_frames[target])

    def _emit_all_defers(self, ret_type):
        self._emit_defers_downto(0, ret_type)

    def _expr_has_call(self, node):
        """True if the expression subtree contains a call that may
        have side effects (Top-500 #69, p10 hoist): Call,
        MethodCall, IndirectCall, or Try (a `?` propagates a
        call's error, so the inner call runs when evaluated)."""
        if isinstance(node, (A.Call, A.MethodCall, A.IndirectCall, A.Try)):
            return True
        if isinstance(node, (list, tuple)):
            return any(self._expr_has_call(x) for x in node)
        if isinstance(node, dict):
            return any(self._expr_has_call(v) for v in node.values())
        if hasattr(node, "__dict__"):
            return any(self._expr_has_call(v) for v in vars(node).values())
        return False

    def _int_lit_c(self, v):
        """C literal for an int value (Top-500 #69): i64-min needs
        the (-9223372036854775807LL - 1LL) form — the bare
        -9223372036854775808LL literal is murky C."""
        if v == -(2 ** 63):
            return "(-9223372036854775807LL - 1LL)"
        return f"{v}LL"

    def _value_pattern_cond(self, pat, temp, et, fields):
        """C condition for one value pattern against the match temp
        (Top-500 #69). String equality reuses the existing `==`
        path (strcmp); struct patterns are a conjunction of
        per-field comparisons; binding/wildcard fields match
        anything and contribute no condition."""
        if pat.kind == "lit_int":
            return f"({temp} == {self._int_lit_c(pat.value)})"
        if pat.kind == "lit_bool":
            return f"({temp} == {'true' if pat.value else 'false'})"
        if pat.kind == "lit_str":
            return f"(strcmp({temp}, {self.c_str_literal(pat.value)}) == 0)"
        if pat.kind == "struct":
            parts = []
            for fname, fp in (pat.fields or []):
                if fp.kind in ("binding", "wildcard"):
                    continue
                parts.append(self._value_pattern_cond(
                    fp, f"{temp}.{fname}", fields.get(fname, "int"), {}))
            if not parts:
                return "1"
            return "(" + " && ".join(parts) + ")"
        raise ForgeError("unsupported pattern in a value match", pat.line, pat.col)

    def gen_arm_block(self, body, ret_type, shadow_names=()):
        """A match arm's block: its own defer frame, run at arm
        exit (arms have no owned frame of their own). `shadow_names`
        seeds the block's shadow frame with the arm's binding
        (Top-500 #101)."""
        self.defer_stack.append([])
        self.gen_block(body, ret_type, shadow_names=shadow_names)
        self._emit_defer_frame(self.defer_stack[-1], ret_type)
        self.defer_stack.pop()

    def _gen_print_prim_array(self, arg, t, code):
        self.assign_counter += 1
        n = self.assign_counter
        arr_t = {"[int]": "ForgeIntArray", "[float]": "ForgeFloatArray",
                 "[bool]": "ForgeBoolArray", "[str]": "ForgeStrArray"}[t]
        free_fn = {"[int]": "forge_int_array_free", "[float]": "forge_float_array_free",
                   "[bool]": "forge_bool_array_free", "[str]": "forge_str_array_free"}[t]
        elem_stmt = {
            "[int]": f'printf("%lld", __forge_pa{n}.data[__forge_pi{n}]);',
            "[float]": f'printf("%.6g", __forge_pa{n}.data[__forge_pi{n}]);',
            "[bool]": f'printf("%s", __forge_pa{n}.data[__forge_pi{n}] ? "true" : "false");',
            "[str]": f'printf("\\"%s\\"", __forge_pa{n}.data[__forge_pi{n}]);',
        }[t]
        self.emit(f"{arr_t} __forge_pa{n} = {code};")
        self.emit('printf("[");')
        self.emit(f"for (long long __forge_pi{n} = 0; __forge_pi{n} < __forge_pa{n}.len; __forge_pi{n}++) {{")
        self.emit(f'    if (__forge_pi{n} > 0) printf(", ");')
        self.emit(f"    {elem_stmt}")
        self.emit("}")
        self.emit('printf("]");')
        if self.is_fresh_array(arg):
            self.emit(f"{free_fn}(__forge_pa{n});")

    def _gen_print_with_arrays(self, call, newline):
        self.emit("{")
        self.indent += 1
        for i, arg in enumerate(call.args):
            if i > 0:
                self.emit('printf(" ");')
            t = self.expr_type(arg)
            code = self.gen_expr(arg)
            if t in ("[int]", "[float]", "[bool]", "[str]"):
                self._gen_print_prim_array(arg, t, code)
            elif t == "int":
                self.emit(f'printf("%lld", {code});')
            elif is_fixed_int(t):
                if t in ("i8", "i16", "i32"):
                    self.emit(f'printf("%lld", (long long)({code}));')
                else:
                    self.emit(f'printf("%llu", (unsigned long long)({code}));')
            elif t == "float":
                self.emit(f'printf("%.6g", {code});')
            elif t == "bool":
                self.emit(f'printf("%s", {code} ? "true" : "false");')
            elif t == "str":
                if self.is_fresh_str(arg):
                    self.assign_counter += 1
                    n = self.assign_counter
                    self.emit(f"char *__forge_print{n} = {code};")
                    self.emit(f'printf("%s", __forge_print{n});')
                    self.emit(f"forge_free_str(__forge_print{n});")
                else:
                    self.emit(f'printf("%s", {code});')
            else:
                raise ForgeError(f"cannot print a value of type {t}", call.line, call.col)
        if newline:
            self.emit('printf("\\n");')
        self.indent -= 1
        self.emit("}")

    def _print_rows(self, call):
        """[type, code, bind, free] per print argument, with
        fresh-str temps bound and effectful args sequenced."""
        rows = []
        for arg in call.args:
            t = self.expr_type(arg)
            code = self.gen_expr(arg)
            bind = None
            free = None
            if t == "str" and self.is_fresh_str(arg):
                # A fresh str temp (a call/concat result) is
                # owned once by this statement: bind it, print
                # it, free it — printing it inline would leak
                # it (pre-existing; found by the closures
                # program-side ASan check, Top-500 #101).
                self.assign_counter += 1
                n = self.assign_counter
                bind = f"char *__forge_print{n} = {code};"
                code = f"__forge_print{n}"
                free = f"forge_free_str(__forge_print{n});"
            elif t not in ("int", "float", "bool", "str") \
                    and not is_fixed_int(t):
                raise ForgeError(f"cannot print a value of type {t}", call.line, call.col)
            rows.append([t, code, bind, free])
        if self._arg_seq_needed(call.args):
            for row in rows:
                if row[2] is None:
                    self.assign_counter += 1
                    n = self.assign_counter
                    temp = f"__forge_seq{n}"
                    row[2] = f"{self._c_type(row[0])} {temp} = {row[1]};"
                    row[1] = temp
        return rows

    def _print_fmt_rows(self, rows):
        """(fmts, codes, binds, frees) for the atomic printf."""
        fmts = []
        codes = []
        binds = []
        frees = []
        for t, code, bind, free in rows:
            if bind is not None:
                binds.append(bind)
            if free is not None:
                frees.append(free)
            if t == "int":
                fmts.append("%lld")
                codes.append(code)
            elif is_fixed_int(t):
                if t in ("i8", "i16", "i32"):
                    fmts.append("%lld")
                    codes.append(f"(long long)({code})")
                else:
                    fmts.append("%llu")
                    codes.append(f"(unsigned long long)({code})")
            elif t == "float":
                fmts.append("%.6g")
                codes.append(code)
            elif t == "bool":
                fmts.append("%s")
                codes.append(f'{code} ? "true" : "false"')
            else:
                fmts.append("%s")
                codes.append(code)
        return fmts, codes, binds, frees

    def gen_print(self, call):
        newline = call.name == "println"
        if any(self.expr_type(a) in ("[int]", "[float]", "[bool]", "[str]") for a in call.args):
            self._gen_print_with_arrays(call, newline)
            return
        # Atomic print: one printf for the whole statement.
        # Per-arg printf let spawned threads interleave mid-line
        # ("worker doneworker done 2\n 1", CI dad09b8 scope_demo).
        # A single printf call is locked by libc, so the line
        # lands whole; args still evaluate before the call.
        # When an argument can have an effect or trap, every
        # argument is first bound to a temporary in source
        # order (see _arg_seq_needed): C printf argument order
        # is unspecified, and println(grow(a), len(a), a[2])
        # must grow before it reads the length or the element.
        rows = self._print_rows(call)
        fmts, codes, binds, frees = self._print_fmt_rows(rows)
        fmt = " ".join(fmts) + ("\\n" if newline else "")
        args = "".join(f", {c}" for c in codes)
        stmt = f'printf("{fmt}"{args});'
        if binds:
            stmt = "{ " + " ".join(binds) + " " + stmt + " " + " ".join(frees) + " }"
        self.emit(stmt)

    def _is_simple_lvalue(self, expr):
        """True for a Var, or a FieldAccess/TupleIndex/Index rooted
        at a Var with a pure index (Top-500 #101): such an expression
        is a pure lvalue read, safe to emit twice (as .fn and .env
        of a closure call, or as the two sides of a fn ==)."""
        if isinstance(expr, A.Var):
            return True
        if isinstance(expr, (A.FieldAccess, A.TupleIndex)):
            return self._is_simple_lvalue(expr.base)
        if isinstance(expr, A.Index):
            return (self._is_simple_lvalue(expr.base)
                    and isinstance(expr.index, (A.Var, A.IntLit)))
        return False

    def _builtin_call(self, expr, parts, arg_codes, arg_nodes=None, skip=()):
        """Emit a builtin helper call, freeing fresh str/array args.

        Builtin-argument temp leak fix (filesystem slice §13):
        a fresh str/array argument is owned once by this call —
        bind it to a temp, call the helper with the temp, free it
        after the call, yield the call's result in a GNU statement
        expression (the try_* spacing idiom: `({ ` ... `; })`).
        A call with no fresh str/array arg emits the plain call,
        byte-identical to before. `parts` are the literal C
        segments between the args (len == len(args)+1); the result
        type comes from the checker-stamped type of the call.
        `skip` lists arg indices the C helper CONSUMES (it frees
        them itself) — those are never bound or freed here
        (write_bytes' array data is the only such arg).
        Counter order: the caller generates arg codes first, then
        arg temps are taken in arg order, then the result temp.
        Every arg's generated code is used exactly once in the
        emitted C (verified per branch), so binding it to a temp
        cannot change evaluation count.
        `arg_nodes` defaults to the call's own args; the BinOp
        caller (§13.8) passes its operand nodes instead, since a
        BinOp node has no `.args`.
        """
        if arg_nodes is None:
            arg_nodes = expr.args
        fresh = []
        for i, a in enumerate(arg_nodes):
            if i in skip:
                continue
            t = self.expr_type(a)
            if t == "str" and self.is_fresh_str(a):
                fresh.append((i, "str", t))
            elif self.is_array_type(t) and self.is_fresh_array(a):
                fresh.append((i, "array", t))
        if not fresh:
            out = parts[0]
            for i, code in enumerate(arg_codes):
                out += code + parts[i + 1]
            return out
        binds = []
        use = list(arg_codes)
        frees = []
        for (i, kind, t) in fresh:
            self.assign_counter += 1
            n = self.assign_counter
            temp = f"__forge_arg{n}"
            if kind == "str":
                binds.append(f"char *{temp} = {arg_codes[i]};")
                frees.append(f"forge_free_str({temp});")
            else:
                binds.append(f"{self._c_type(t)} {temp} = {arg_codes[i]};")
                frees.append(self.array_free_code(temp, t))
            use[i] = temp
        self.assign_counter += 1
        rn = self.assign_counter
        call = parts[0]
        for i, code in enumerate(use):
            call += code + parts[i + 1]
        return ("({ " + " ".join(binds) + f" {self._c_type(self.expr_type(expr))} __forge_res{rn} = {call}; "
                + " ".join(frees) + f" __forge_res{rn}; }})")

    def _default_filled_call(self, expr, params):
        """Top-500 #104/#105: return expr, or a shallow copy whose
        args are the call's args reordered to declared parameter
        order (#105: named args placed at their positions) and
        extended with the callee's default literals for the
        missing trailing params (#104). Top-500 #106: a variadic
        callee's extra positional args are bundled into one
        ArrayLit for the pack slot (stamped with the declared
        element type). No-op when the call is already full-arity
        positional. The defaults are deep-copied per call site
        so no state is shared between calls (literals carry no
        state, but the copy is free). Unresolvable args (the
        checker rejects those first) leave the call alone."""
        resolved = A.resolve_call_args(
            expr.args, params, self.func_defaults.get(expr.name),
            self.func_variadic.get(expr.name, -1),
            expr.line, expr.col)
        if resolved is None or resolved is expr.args:
            return expr
        import copy
        filled = copy.copy(expr)
        filled.args = resolved
        return filled

    def _convert_call_arg(self, a, pt, code):
        """Opaque/union conversion for one call argument;
        other types take the shared-value copy below."""
        if is_opaque_type(pt):
            return self.opaque_convert(code, self.expr_type(a),
                                       pt, a)
        if is_union_type(pt):
            at = self.expr_type(a)
            if at in union_members(pt):
                copy_str = at == "str" and not self.is_fresh_str(a)
                return self.union_wrap(code, at, pt,
                                       copy_str=copy_str)
            if at == pt and not self.is_fresh_union(a):
                # Shared union argument: callee gains an
                # independent str payload, if any.
                self.assign_counter += 1
                n = self.assign_counter
                copy = self.union_copy_stmt(f"__forge_arg{n}", pt)
                return (f"({{{self._c_type(pt)} __forge_arg{n} = {code}; "
                        f"{copy} __forge_arg{n};}})")
            return code
        return self._shared_arg_copy(a, pt, code)

    def _shared_arg_copy(self, a, pt, code):
        """Copy/inc so the callee owns its parameter when the
        argument is a shared (non-fresh) owned value."""
        from .fntypes import is_fn_type
        if self.is_enum_type(pt):
            if self.expr_type(a) == pt and not self.is_fresh_enum(a):
                # Shared enum argument: callee gains an
                # independent payload (leak follow-ups).
                self.assign_counter += 1
                n = self.assign_counter
                copy = self.enum_copy_stmt(f"__forge_arg{n}", pt)
                code = (f"({{{self._c_type(pt)} __forge_arg{n} = {code}; "
                        f"{copy} __forge_arg{n};}})")
        elif pt == "str" and not self.is_fresh_str(a):
            code = self.copy_str_code(code, a)
        elif self.is_array_type(pt) and not self.is_fresh_array(a):
            # Shared array argument: callee gains a reference.
            self.assign_counter += 1
            n = self.assign_counter
            code = (f"({{{self._c_type(pt)} __forge_arg{n} = {code}; "
                    f"forge_arr_inc(__forge_arg{n}.ref); __forge_arg{n};}})")
        elif self.is_struct_type(pt) and not self.is_fresh_struct(a):
            # Shared struct argument: callee gains independent fields.
            self.assign_counter += 1
            n = self.assign_counter
            own = self.struct_own_code(f"__forge_arg{n}", pt)
            code = (f"({{{self._c_type(pt)} __forge_arg{n} = {code}; "
                    f"{own} __forge_arg{n};}})")
        elif is_tuple_type(pt) and not self.is_fresh_tuple(a):
            # Shared tuple argument: callee gains independent elements.
            self.assign_counter += 1
            n = self.assign_counter
            own = self.tuple_own_code(f"__forge_arg{n}", pt)
            code = (f"({{{self._c_type(pt)} __forge_arg{n} = {code}; "
                    f"{own} __forge_arg{n};}})")
        elif is_fn_type(pt) and not self.is_fresh_fn(a):
            # Shared closure argument: callee gains an env
            # reference (Top-500 #101).
            self.assign_counter += 1
            n = self.assign_counter
            code = (f"({{{self._c_type(pt)} __forge_arg{n} = {code}; "
                    f"forge_closure_inc(__forge_arg{n}.env); __forge_arg{n};}})")
        return code

    def _call_arg_codes(self, expr, params, mut_idx=None):
        """Argument C code for a call with the given param types.

        Shared by direct calls (params from func_params) and
        indirect calls through a fn value (params from the fn type
        stamped by the checker, Top-500 #103): string arguments are
        copied so the callee owns its parameter, shared arrays
        gain a reference, shared structs/tuples gain independent
        fields, shared closures gain an env reference (#101).
        Arguments beyond the known signature (should not
        happen for checked code) pass through unchanged.
        """
        arg_codes = []
        for i, (a, (_pn, pt)) in enumerate(
                zip(expr.args, params, strict=False)):
            if mut_idx and i in mut_idx:
                # Inout: pass the place address, no own/inc.
                arg_codes.append(
                    self._mut_arg_code(a, mut_idx[i]))
                continue
            code = self.gen_expr(a)
            if self.expr_type(a) == "never":
                code = self.never_wrap(code, pt)
            arg_codes.append(self._convert_call_arg(a, pt, code))
        if len(expr.args) > len(params):
            for a in expr.args[len(params):]:
                arg_codes.append(self.gen_expr(a))
        return arg_codes

    def _index_fresh_wrap(self, expr):
        """Index into a fresh base (leak follow-ups §3a): bind the
        base once, read the element, own it, free the base, yield
        the owned result. The base code is evaluated exactly once.
        Safe mode keeps the existing checking getters (forge_str_at
        / forge_<S>_get / GET_FN) or the explicit check for direct
        reads; fast mode reads directly, as today. The wrap comes
        first in the Index branch, so fresh bases bypass the Fix-1
        fast paths and the _check_cache (which would return a bare
        read with no free)."""
        from .fntypes import is_fn_type
        from .tuples import is_tuple_type
        base_t = self.expr_type(expr.base)
        et = self.expr_type(expr)
        base = self.gen_expr(expr.base)
        idx = self.gen_expr(expr.index)
        self.assign_counter += 1
        n = self.assign_counter
        if base_t == "str":
            # Str index yields a fresh 1-char string (forge_str_at
            # allocates): no own step; the receiving site frees it
            # (is_fresh_str(Index on str) is True).
            read = (f"forge_str_at_loc_hdr(__forge_base{n}, __forge_idx{n}{self.trap_loc_args(expr)})"
                    if self._bounds_on_for(expr)
                    else f"forge_str_at_fast(__forge_base{n}, __forge_idx{n})")
            return (f"({{ char * __forge_base{n} = {base}; "
                    f"long long __forge_idx{n} = {idx}; "
                    f"char * __forge_elem{n} = {read}; "
                    f"forge_free_str(__forge_base{n}); __forge_elem{n}; }})")
        arr_t = self._c_type(base_t)
        free_base = self.array_free_code(f"__forge_base{n}", base_t)
        if self.is_struct_type(et):
            # forge_<S>_get bounds-checks (safe) and deep-copies:
            # the element is already owned, no own step.
            read = (f"forge_{self.struct_type_name(et)}_get_loc(__forge_base{n}, __forge_idx{n}{self.trap_loc_args(expr)})"
                    if self._bounds_on_for(expr)
                    else f"forge_{self.struct_type_name(et)}_get_fast(__forge_base{n}, __forge_idx{n})")
            return (f"({{ {arr_t} __forge_base{n} = {base}; "
                    f"long long __forge_idx{n} = {idx}; "
                    f"{self._c_type(et)} __forge_elem{n} = {read}; "
                    f"{free_base} __forge_elem{n}; }})")
        # Direct read (explicit bounds check in safe mode, as in
        # the array/fn branches) + own step for owned element types.
        if self._bounds_on_for(expr):
            check = (f"if (__forge_idx{n} < 0 || __forge_idx{n} >= __forge_base{n}.len) "
                     f"forge_fail_oob_loc(\"array\", __forge_idx{n}, __forge_base{n}.len{self.trap_loc_args(expr)}); ")
        else:
            check = ""
        elem_c = self._c_type(et)
        if et == "str":
            # The element is BORROWED: forge_str_get returns
            # a.data[i] directly (it does NOT copy — the design's
            # first draft said otherwise, wrongly). Copy it so the
            # wrap yields an owned value; the explicit bounds
            # check above (safe mode) covers the direct read.
            read = f"forge_copy_str_hdr(__forge_base{n}.data[__forge_idx{n}])"
            own = ""
        elif self.is_array_type(et):
            read = f"__forge_base{n}.data[__forge_idx{n}]"
            own = f"forge_arr_inc(__forge_elem{n}.ref); "
        elif is_fn_type(et):
            read = f"__forge_base{n}.data[__forge_idx{n}]"
            own = f"forge_closure_inc(__forge_elem{n}.env); "
        elif is_tuple_type(et) or is_union_type(et) or self.is_enum_type(et) or is_opaque_type(et):
            read = f"__forge_base{n}.data[__forge_idx{n}]"
            own = self.closure_own_code(f"__forge_elem{n}", et)
            if own:
                own = own + " "
        elif self._bounds_on_for(expr):
            read = f"{GET_FN[et]}_loc(__forge_base{n}, __forge_idx{n}{self.trap_loc_args(expr)})"
            own = ""
        else:
            read = f"__forge_base{n}.data[__forge_idx{n}]"
            own = ""
        return (f"({{ {arr_t} __forge_base{n} = {base}; "
                f"long long __forge_idx{n} = {idx}; {check}"
                f"{elem_c} __forge_elem{n} = {read}; {own}{free_base} __forge_elem{n}; }})")

    def _fieldaccess_fresh_wrap(self, expr):
        """FieldAccess on a fresh base (leak follow-ups §3a): bind
        the base once, read the field, own it (closure_own_code),
        free the base, yield the owned result. Comes first in the
        FieldAccess branch, before the arr[i].field special case
        (which would inline a fresh array and leak it). Chained
        f()[0].x composes: the inner Index wrap frees the array,
        this wrap frees the (owned) struct."""
        base_t = self.expr_type(expr.base)
        ft = self.expr_type(expr)
        base = self.gen_expr(expr.base)
        self.assign_counter += 1
        n = self.assign_counter
        base_c = self._c_type(base_t)
        field_c = self._c_type(ft)
        own = self.closure_own_code(f"__forge_field{n}", ft)
        if own:
            own = own + " "
        if self.is_struct_type(base_t):
            free_base = self.struct_free_code(f"__forge_base{n}", base_t)
        elif is_tuple_type(base_t):
            free_base = self.tuple_free_code(f"__forge_base{n}", base_t)
        else:
            free_base = ""
        return (f"({{ {base_c} __forge_base{n} = {base}; "
                f"{field_c} __forge_field{n} = __forge_base{n}.{expr.field}; "
                f"{own}{free_base} __forge_field{n}; }})")

def generate(program, types, mode="safe", debug=False, freestanding=False,
             no_bounds_checks=False, no_overflow_checks=False):
    gen = Codegen(program, mode=mode, debug=debug, freestanding=freestanding,
                  no_bounds_checks=no_bounds_checks,
                  no_overflow_checks=no_overflow_checks)
    gen.attach_types(types)
    return gen.generate()
