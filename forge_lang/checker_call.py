"""Call checking mixin for Qasida Checker (extracted from checker.py)."""

from typing import ClassVar

from . import ast_nodes as A
from .checker_common import (
    BUILTINS,
    STMT_BUILTINS,
    cast_hint,
    elem_type,
    suggest,
)
from .errors import ForgeError
from .fntypes import fn_parts, is_fn_type
from .generics import contains_type_param, substitute_type, unify
from .opaques import is_opaque_type
from .readonly import is_mut_param, is_readonly, strip_mut
from .sizedarrays import is_sized_array, sized_len


class CheckerCallMixin:
    """Call resolution & checking (check_call), inherited by Checker."""

    def check_call(self, call):
        pre = self._check_call_preamble(call)
        if pre is not None:
            return pre
        if call.name in self.enum_variants:
            return self._check_call_enum_variant(call)
        handler = _CALL_BUILTIN_HANDLERS.get(call.name)
        if handler is not None:
            return handler(self, call)
        return self._check_call_user_fn(call)

    def _check_call_preamble(self, call):
        if call.name == "old":
            # Old/new v1: old(expr) snapshots expr's entry
            # value; ensures only (purity already rejected it
            # in requires/invariant at parse time; this catches
            # the function body and any other context).
            if getattr(self, "_contract_clause", None) != "ensures":
                raise ForgeError(
                    "'old()' is only available in an ensures "
                    "clause (it snapshots a parameter's entry "
                    "value)", call.line, call.col)
            if len(call.args) != 1:
                raise ForgeError("old() takes exactly one argument",
                                 call.line, call.col)
            t = self.check_expr(call.args[0])
            if not self._snapshot_safe(t):
                raise ForgeError(
                    f"old() cannot snapshot a value of type {t} "
                    f"in v1 (a shallow copy would alias mutable "
                    f"state; snapshot a scalar instead, e.g. "
                    f"old(len(xs)), old(xs[i]) or old(s.field))",
                    call.line, call.col)
            call.concrete_type = t
            return t
        if call.name in STMT_BUILTINS:
            raise ForgeError(f"'{call.name}' can only be used as a statement, not as a value",
                             call.line, call.col)
        # Top-500 #105: named arguments are only supported for user
        # functions in v1 — the checker has no parameter names to
        # resolve against for a builtin.
        if (call.name in BUILTINS
                and any(isinstance(a, A.NamedArg) for a in call.args)):
            raise ForgeError("named arguments are only supported for "
                             "user functions in v1",
                             call.line, call.col)
        if self.freestanding and call.name in (
                "read_file", "write_file", "read_bytes", "write_bytes",
                "file_exists", "read_line", "getenv", "try_alloc", "try_call",
                "mmap_open", "mmap_get", "mmap_grow", "mmap_get32",
                "http_get", "http_listen", "http_accept", "http_read_request",
                "http_respond", "http_respond_status", "http_close",
                "clock_micros", "panicked_tasks", "last_errno", "try_read_file", "try_read_bytes", "args", "parallel_dot", "parallel_matmul",
                "mkdir", "readdir", "try_readdir", "rename", "symlink", "readlink", "try_readlink", "chmod", "chown", "stat_mode", "stat_uid", "stat_gid", "is_dir", "str_compare",
                "sqrt", "exp", "log", "sin", "cos", "tan", "pow", "abs", "run_command",
                "atomic_new", "atomic_load", "atomic_store", "atomic_fetch_add", "atomic_cas", "atomic_free", "chan_new", "chan_send", "chan_try_send", "chan_recv", "chan_try_recv", "chan_close", "chan_len", "chan_free", "det_gate_begin", "det_yield", "det_gate_end",
                "spawn_task", "join_task", "task_done", "schan_new", "schan_send", "schan_try_send", "schan_recv", "schan_try_recv", "schan_close", "schan_len", "schan_free", "tchan_new", "tchan_send", "tchan_try_send", "tchan_recv", "tchan_try_recv", "tchan_close", "tchan_len", "tchan_free"):
            raise ForgeError(f"'{call.name}' needs the hosted runtime "
                             f"(not in freestanding v1)",
                             call.line, call.col)

        return None

    def _check_call_enum_variant(self, call):
        enum_name = self.enum_variants[call.name]
        payload = self.enum_payloads[enum_name][call.name]
        params = self.enum_params.get(enum_name, [])
        # Top-500 #105: a named argument is not a payload — the
        # named form is rejected, not re-spelled.
        if any(isinstance(a, A.NamedArg) for a in call.args):
            raise ForgeError(f"named arguments are not supported for "
                             f"enum variant '{call.name}' in v1",
                             call.line, call.col)
        if payload is None:
            if call.args:
                raise ForgeError(f"variant '{call.name}' takes no payload", call.line, call.col)
            if params:
                call.concrete_type = enum_name + "<" + ", ".join("?" for _ in params) + ">"
            else:
                call.concrete_type = enum_name
            return call.concrete_type
        if len(call.args) != 1:
            raise ForgeError(f"variant '{call.name}' takes exactly one payload argument",
                             call.line, call.col)
        at = self.check_expr(call.args[0])
        if not params:
            if at != payload:
                raise ForgeError(f"variant '{call.name}' payload must be {payload}, got {at}",
                                 call.line, call.col)
            call.concrete_type = enum_name
            return enum_name
        bindings = {}
        if not unify(payload, at, bindings, params):
            raise ForgeError(f"variant '{call.name}' payload must match {payload}, got {at}",
                             call.line, call.col)
        concrete_args = [bindings.get(p, "?") for p in params]
        call.concrete_type = enum_name + "<" + ", ".join(concrete_args) + ">"
        return call.concrete_type


    def _check_call_len(self, call):
        if len(call.args) != 1:
            raise ForgeError("len() takes exactly one argument", call.line, call.col)
        t = self._check_observed(call.args[0])
        if t != "str" and elem_type(t) is None:
            raise ForgeError(f"len() needs a str or array, got {t}", call.line, call.col)
        return "int"


    def _check_call_refcount(self, call):
        if len(call.args) != 1:
            raise ForgeError("refcount() takes exactly one argument", call.line, call.col)
        t = self._check_observed(call.args[0])
        if elem_type(t) is None:
            raise ForgeError(f"refcount() needs an array, got {t}", call.line, call.col)
        return "int"


    def _check_call_weak_new(self, call):
        if len(call.args) != 1:
            raise ForgeError("weak_new() takes exactly one argument", call.line, call.col)
        t = self.check_expr(call.args[0])
        if t != "[int]":
            raise ForgeError(f"weak_new() needs an [int] array in v1, got {t}", call.line, call.col)
        return "int"


    def _check_call_weak_upgrade(self, call):
        if len(call.args) != 1:
            raise ForgeError("weak_upgrade() takes exactly one argument", call.line, call.col)
        if self.check_expr(call.args[0]) != "int":
            raise ForgeError("weak_upgrade() takes a weak id (int)", call.line, call.col)
        return "(bool, [int])"


    def _check_field_move(self, call, arg, in_conditional):
        # Field moves are straight-line only in v2: a field
        # move in a branch or loop would need a per-field
        # runtime flag, which is a named follow-up, not
        # silently approximated (see TOP_500_PROGRESS).
        if in_conditional:
            raise ForgeError("move of a field inside a branch or loop is not "
                             "supported in v2; move the field in straight-line "
                             "code", call.line, call.col)
        path = self._field_path(arg)
        if path is None:
            raise ForgeError("move needs a variable or field", call.line, call.col)
        if path.split(".")[0] in self.pinned:
            raise ForgeError(f"cannot move a field of pinned value "
                             f"'{path.split('.')[0]}' (pin forbids "
                             f"moving it)", call.line, call.col)
        t = self.check_expr(arg)
        # #111: a promoted field access rewrites to its
        # explicit path during checking; record that path.
        path = self._field_path(arg) or path
        if self._for_iterable_conflict(arg):
            raise ForgeError(f"cannot move '{path}' (it is the iterable of an "
                             f"enclosing for loop; moving it frees the buffer "
                             f"the loop is reading)", call.line, call.col)
        if not self._is_owned_type(t):
            raise ForgeError(f"move needs an owned value (array, str, struct, tuple, function value), "
                             f"got {t}", call.line, call.col)
        self.moved_fields.add(path)
        call.in_conditional = False
        return t

    def _check_call_move(self, call):
        if len(call.args) != 1:
            raise ForgeError("move() takes exactly one argument", call.line, call.col)
        arg = call.args[0]
        if not isinstance(arg, (A.Var, A.FieldAccess)):
            raise ForgeError("move needs a variable or field", call.line, call.col)
        # A mut parameter is a borrowed inout place, not an
        # owned value: moving it (or a field of it) would
        # leave the caller's place holding a moved-from
        # header. Copy it into a let first, then move that.
        _root = arg
        while isinstance(_root, A.FieldAccess):
            _root = _root.base
        _fn = getattr(self, "current_fn", None)
        if isinstance(_root, A.Var) and _fn is not None and any(
                pn == _root.name and is_mut_param(pt)
                for pn, pt in getattr(_fn, "params", [])):
            raise ForgeError(
                f"cannot move mut parameter '{_root.name}' "
                f"(it is a borrowed inout place; copy it into "
                f"a let first, then move that)",
                call.line, call.col)
        in_conditional = self.loop_depth > 0 or self.branch_depth > 0
        if isinstance(arg, A.Var) and arg.name in self.loop_vars:
            raise ForgeError("move of a for-loop variable is not supported in v2; "
                             "copy it into a let first, then move that",
                             call.line, call.col)
        if isinstance(arg, A.Var) and arg.name in self.pinned:
            raise ForgeError(f"cannot move pinned value '{arg.name}' "
                             f"(pin forbids moving it)",
                             call.line, call.col)
        if isinstance(arg, A.FieldAccess):
            return self._check_field_move(call, arg, in_conditional)
        t = self.check_expr(arg)
        if self._for_iterable_conflict(arg):
            raise ForgeError(f"cannot move '{arg.name}' (it is the iterable of an "
                             f"enclosing for loop; moving it frees the buffer "
                             f"the loop is reading)", call.line, call.col)
        if not self._is_owned_type(t):
            raise ForgeError(f"move needs an owned value (array, str, struct, tuple, function value), "
                             f"got {t}", call.line, call.col)
        self.moved.add(arg.name)
        # Codegen reads this: a conditional move must not
        # forget the source at compile time (the branch or
        # loop may not run); it sets a runtime moved flag
        # instead, and scope-end frees check that flag.
        call.in_conditional = in_conditional
        return t


    def _check_call_mmap_open(self, call):
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError("mmap_open() takes a file path (str)", call.line, call.col)
        return "int"


    def _check_call_mmap_get(self, call):
        if len(call.args) != 2:
            raise ForgeError("mmap_get() takes a mapping id and an index", call.line, call.col)
        for a in call.args:
            if self.check_expr(a) != "int":
                raise ForgeError("mmap_get() arguments must be int", call.line, call.col)
        return "int"


    def _check_call_mmap_grow(self, call):
        if len(call.args) != 2:
            raise ForgeError("mmap_grow() takes a mapping id and a new size", call.line, call.col)
        for a in call.args:
            if self.check_expr(a) != "int":
                raise ForgeError("mmap_grow() arguments must be int", call.line, call.col)
        return "int"


    def _check_call_mmap_get32(self, call):
        if len(call.args) != 2:
            raise ForgeError("mmap_get32() takes a mapping id and a byte offset", call.line, call.col)
        for a in call.args:
            if self.check_expr(a) != "int":
                raise ForgeError("mmap_get32() arguments must be int", call.line, call.col)
        return "int"


    def _check_call_range(self, call):
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "int":
            raise ForgeError("range() takes exactly one int argument", call.line, call.col)
        return "[int]"


    def _check_call_fill(self, call):
        # fill(n, v) -> [T]: one allocation, every element v.
        # v1 element types are the scalar array types with a
        # runtime fill helper (int/float/bool); str/struct/nested
        # fills would need per-element ownership copies and are a
        # named limit, not a silent shallow alias.
        if self.freestanding:
            raise ForgeError("fill() allocates a heap array "
                             "(not in freestanding v1; freestanding "
                             "code has no heap allocator)",
                             call.line, call.col)
        if len(call.args) != 2:
            raise ForgeError("fill() takes a size and a value", call.line, call.col)
        if self.check_expr(call.args[0]) != "int":
            raise ForgeError("fill() size must be int", call.line, call.col)
        vt = self.check_expr(call.args[1])
        if vt not in ("int", "float", "bool"):
            raise ForgeError(f"fill() value must be int, float or bool in v1, got {vt}",
                             call.line, call.col)
        call.concrete_type = f"[{vt}]"
        return call.concrete_type


    def _check_call_char_at(self, call):
        # char_at(s, i) -> int: the byte at i (0-255), zero
        # allocation. Bounds trap in safe mode, unchecked in
        # fast mode, exactly like s[i].
        if len(call.args) != 2:
            raise ForgeError("char_at() takes a str and an index", call.line, call.col)
        st = self._check_observed(call.args[0])
        if st != "str":
            raise ForgeError(f"char_at() needs a str, got {st}", call.line, call.col)
        if self.check_expr(call.args[1]) != "int":
            raise ForgeError("char_at() index must be int", call.line, call.col)
        return "int"


    def _check_call_clock_micros(self, call):
        if call.args:
            raise ForgeError("clock_micros() takes no arguments", call.line, call.col)
        return "int"


    def _check_call_panicked_tasks(self, call):
        # Top-500 #44: total tasks that have panicked so far.
        if call.args:
            raise ForgeError("panicked_tasks() takes no arguments", call.line, call.col)
        return "int"


    def _check_call_last_errno(self, call):
        # Top-500 #46: errno of the most recent failed write
        # (0 if no write has failed).
        if call.args:
            raise ForgeError("last_errno() takes no arguments", call.line, call.col)
        return "int"


    def _check_call_alloc_count(self, call):
        if call.args:
            raise ForgeError(f"{call.name}() takes no arguments", call.line, call.col)
        return "int"



    # Shared atomic cells / bounded channels / deterministic gate:
    # int handles, int arguments, scalar returns (chan_try_recv
    # returns [int]: [value] or []). Arity/return per builtin.
    _CONC_SIG: ClassVar[dict[str, tuple[int, str]]] = {
        "atomic_new": (1, "int"),
        "atomic_load": (1, "int"),
        "atomic_store": (2, "int"),
        "atomic_fetch_add": (2, "int"),
        "atomic_cas": (3, "bool"),
        "atomic_free": (1, "bool"),
        "chan_new": (1, "int"),
        "chan_send": (2, "bool"),
        "chan_try_send": (2, "bool"),
        "chan_recv": (1, "int"),
        "chan_try_recv": (1, "[int]"),
        "chan_close": (1, "bool"),
        "chan_len": (1, "int"),
        "chan_free": (1, "bool"),
        "det_gate_begin": (2, "bool"),
        "det_yield": (1, "int"),
        "det_gate_end": (0, "bool"),
    }

    def _check_call_concurrency(self, call):
        arity, ret = self._CONC_SIG[call.name]
        if len(call.args) != arity or any(
                self.check_expr(a) != "int" for a in call.args):
            raise ForgeError(
                f"{call.name}() takes {arity} int argument(s)",
                call.line, call.col)
        return ret

# Typed workers / typed channels / string channels.
    # spawn_task(f, arg) -> Worker<R>, join_task(w) -> R,
    # tchan_new(cap, proto) -> TChan<T> and friends; the
    # Worker/TChan structs come from stdlib/workers.fg, so the
    # program must import it (the try_call/Result precedent).
    # The payload type is stamped on call.concrete_type for
    # codegen (element size, wrapper return type).
    def _payload_ok(self, t, _seen=()):
        if is_readonly(t) or t in _seen:
            return False
        if t in ("int", "float", "bool", "str"):
            return True
        if t.startswith("[") and t.endswith("]") \
                and not is_sized_array(t):
            return self._payload_ok(t[1:-1], _seen)
        from .tuples import is_tuple_type, tuple_elems
        if is_tuple_type(t):
            return all(self._payload_ok(e, _seen)
                       for e in tuple_elems(t))
        if self._is_enum_type(t):
            info = self.enum_info_for(t)
            if info is None:
                return False
            return all(
                pt is None
                or self._payload_ok(pt, _seen + (t,))
                for _tag, pt in info[1].values())
        return self.struct_fields_for(t) is not None

    def _register_handle_struct(self, call, base, payload):
        t = f"{base}<{payload}>"
        fields = self.struct_fields_for(t)
        if fields is None or fields.get("handle") != "int" \
                or len(fields) != 1:
            raise ForgeError(
                f"{call.name}() needs {base}<T> with an int handle "
                f"field (import \"workers.fg\")",
                call.line, call.col)
        self.struct_instantiations[t] = fields
        return t

    def _handle_payload(self, call, t, base):
        prefix = base + "<"
        if not (t.startswith(prefix) and t.endswith(">")):
            raise ForgeError(
                f"{call.name}() takes a {base}<T> value, got {t}",
                call.line, call.col)
        payload = t[len(prefix):-1]
        if not self._payload_ok(payload):
            raise ForgeError(
                f"{call.name}() payload type {payload} is not "
                f"supported (int, float, bool, str, struct, enum, "
                f"tuple, or array of those)",
                call.line, call.col)
        self._register_handle_struct(call, base, payload)
        return payload

    def _check_call_spawn_task(self, call):
        if len(call.args) < 1:
            raise ForgeError(
                "spawn_task() takes a bare function name and its "
                "typed arguments", call.line, call.col)
        callee = call.args[0]
        if not isinstance(callee, A.Var) \
                or any(callee.name in scope for scope in self.scopes) \
                or callee.name not in self.funcs:
            raise ForgeError(
                "spawn_task() takes a bare function name (not a "
                "closure, fn-typed variable, or method)",
                call.line, call.col)
        if callee.name in self.overload_groups:
            raise ForgeError(
                f"spawn_task() callee '{callee.name}' is overloaded; "
                f"spawn_task of an overloaded function is not "
                f"supported in v1", call.line, call.col)
        fn = self.funcs[callee.name]
        if getattr(fn, "is_extern", False) \
                or getattr(fn, "type_params", None) \
                or getattr(fn, "variadic", -1) >= 0:
            raise ForgeError(
                f"spawn_task() callee '{callee.name}' must be a "
                f"plain Qasida function (not extern, generic, or "
                f"variadic)", call.line, call.col)
        if len(fn.params) != len(call.args) - 1:
            raise ForgeError(
                f"spawn_task() callee '{callee.name}' takes "
                f"{len(fn.params)} argument(s), got "
                f"{len(call.args) - 1}", call.line, call.col)
        mut_names = {pn for pn, _pt in
                     (getattr(fn, "mut_params", None) or [])}
        for (pname, ptype), arg in zip(
                fn.params, call.args[1:], strict=True):
            if pname in mut_names or strip_mut(ptype) != ptype \
                    or not self._payload_ok(ptype):
                raise ForgeError(
                    f"spawn_task() callee '{callee.name}' "
                    f"parameter '{pname}' must be a payload type "
                    f"(int, float, bool, str, struct, enum, "
                    f"tuple, or array of those; not mut), got "
                    f"{ptype}", call.line, call.col)
            at = self.check_expr(arg)
            if at != ptype:
                raise ForgeError(
                    f"spawn_task() argument for '{pname}' must "
                    f"be {ptype}, got {at}",
                    call.line, call.col)
        if not self._payload_ok(fn.ret):
            raise ForgeError(
                f"spawn_task() callee '{callee.name}' returns "
                f"{fn.ret}; a typed worker must return int, float, "
                f"bool, str, a struct, an enum, a tuple, or an "
                f"array of those", call.line, call.col)
        # Stamp the bare fn name as a fn value so codegen and
        # reachability see the callee, like try_call.
        self.check_expr(callee)
        call.concrete_type = self._register_handle_struct(
            call, "Worker", fn.ret)
        return call.concrete_type

    def _check_call_join_task(self, call):
        if len(call.args) != 1:
            raise ForgeError(
                f"{call.name}() takes exactly one Worker<T> "
                f"argument", call.line, call.col)
        t = self.check_expr(call.args[0])
        payload = self._handle_payload(call, t, "Worker")
        call.concrete_type = payload \
            if call.name == "join_task" else "bool"
        return call.concrete_type

    _SCHAN_SIG: ClassVar[dict[str, tuple[list[str], str]]] = {
        "schan_new": (["int"], "int"),
        "schan_send": (["int", "str"], "bool"),
        "schan_try_send": (["int", "str"], "bool"),
        "schan_recv": (["int"], "str"),
        "schan_try_recv": (["int"], "[str]"),
        "schan_close": (["int"], "bool"),
        "schan_len": (["int"], "int"),
        "schan_free": (["int"], "bool"),
    }

    def _check_call_schan(self, call):
        params, ret = self._SCHAN_SIG[call.name]
        if len(call.args) != len(params) or any(
                self.check_expr(a) != p
                for a, p in zip(call.args, params, strict=True)):
            raise ForgeError(
                f"{call.name}() takes ({', '.join(params)})",
                call.line, call.col)
        return ret

    def _check_call_tchan_new(self, call):
        if len(call.args) != 2 \
                or self.check_expr(call.args[0]) != "int":
            raise ForgeError(
                "tchan_new() takes (cap: int, proto: T); proto is "
                "a type witness and is never queued",
                call.line, call.col)
        payload = self.check_expr(call.args[1])
        if not self._payload_ok(payload):
            raise ForgeError(
                f"tchan_new() payload type {payload} is not "
                f"supported (int, float, bool, str, struct, enum, "
                f"tuple, or array of those)",
                call.line, call.col)
        call.concrete_type = self._register_handle_struct(
            call, "TChan", payload)
        return call.concrete_type

    def _check_call_tchan_send(self, call):
        if len(call.args) != 2:
            raise ForgeError(
                f"{call.name}() takes (channel: TChan<T>, value: T)",
                call.line, call.col)
        payload = self._handle_payload(
            call, self.check_expr(call.args[0]), "TChan")
        vt = self.check_expr(call.args[1])
        if vt != payload:
            raise ForgeError(
                f"{call.name}() value must be {payload}, got {vt}",
                call.line, call.col)
        call.concrete_type = "bool"
        return "bool"

    def _check_call_tchan_recv(self, call):
        if len(call.args) != 1:
            raise ForgeError(
                f"{call.name}() takes exactly one TChan<T> argument",
                call.line, call.col)
        payload = self._handle_payload(
            call, self.check_expr(call.args[0]), "TChan")
        call.concrete_type = payload \
            if call.name == "tchan_recv" else f"[{payload}]"
        return call.concrete_type

    def _check_call_tchan_misc(self, call):
        if len(call.args) != 1:
            raise ForgeError(
                f"{call.name}() takes exactly one TChan<T> argument",
                call.line, call.col)
        self._handle_payload(
            call, self.check_expr(call.args[0]), "TChan")
        call.concrete_type = "int" \
            if call.name == "tchan_len" else "bool"
        return call.concrete_type

    def _check_call_parallel_dot(self, call):
        if len(call.args) != 2 or self.check_expr(call.args[0]) != "[float]" or self.check_expr(call.args[1]) != "[float]":
            raise ForgeError("parallel_dot() takes two [float] arguments", call.line, call.col)
        return "float"


    def _check_call_parallel_matmul(self, call):
        if len(call.args) != 3 or self.check_expr(call.args[0]) != "[float]" or self.check_expr(call.args[1]) != "[float]" or self.check_expr(call.args[2]) != "int":
            raise ForgeError("parallel_matmul() takes [float], [float], int", call.line, call.col)
        return "[float]"


    def _check_call_sqrt(self, call):
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "float":
            raise ForgeError(f"{call.name}() takes exactly one float argument",
                             call.line, call.col)
        return "float"


    def _check_call_pow(self, call):
        if len(call.args) != 2:
            raise ForgeError("pow() takes exactly two arguments", call.line, call.col)
        for a in call.args:
            if self.check_expr(a) != "float":
                raise ForgeError("pow() takes float arguments", call.line, call.col)
        return "float"


    def _check_call_abs(self, call):
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "int":
            raise ForgeError("abs() takes exactly one int argument", call.line, call.col)
        return "int"


    def _check_call_wrapping_add(self, call):
        # Defined wraparound beside the checked default: these
        # never fail, on any backend (native wraps via unsigned
        # arithmetic, big32 and WASM wrap by nature).
        if len(call.args) != 2:
            raise ForgeError(f"{call.name}() takes exactly two arguments",
                             call.line, call.col)
        for a in call.args:
            if self.check_expr(a) != "int":
                raise ForgeError(f"{call.name}() takes int arguments",
                                 call.line, call.col)
        return "int"


    def _check_call_wrapping_neg(self, call):
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "int":
            raise ForgeError("wrapping_neg() takes exactly one int argument",
                             call.line, call.col)
        return "int"


    def _check_call_file_exists(self, call):
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError("file_exists() takes exactly one str argument",
                             call.line, call.col)
        return "bool"


    def _check_call_read_file(self, call):
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError("read_file() takes exactly one str argument",
                             call.line, call.col)
        return "str"


    def _check_call_getenv(self, call):
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError("getenv() takes exactly one str argument",
                             call.line, call.col)
        return "str"


    def _check_call_read_line(self, call):
        if len(call.args) != 0:
            raise ForgeError("read_line() takes no arguments",
                             call.line, call.col)
        return "str"


    def _check_call_peek32(self, call):
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "int":
            raise ForgeError("peek32() takes exactly one int argument",
                             call.line, call.col)
        return "int"


    def _check_call_csr_read(self, call):
        # RISC-V CSR instructions take a 12-bit immediate, not a
        # register, so the CSR number must be a literal.
        if len(call.args) != 1 or not isinstance(call.args[0], A.IntLit):
            raise ForgeError("csr_read() takes exactly one literal CSR number",
                             call.line, call.col)
        if not 0 <= call.args[0].value <= 4095:
            raise ForgeError("CSR number must be in 0..4095",
                             call.line, call.col)
        return "int"


    def _check_call_ecall(self, call):
        if len(call.args) != 2:
            raise ForgeError("ecall() takes exactly two arguments "
                             "(extension id, argument)",
                             call.line, call.col)
        for a in call.args:
            if self.check_expr(a) != "int":
                raise ForgeError("ecall() takes int arguments",
                                 call.line, call.col)
        return "int"


    def _check_call_ecall3(self, call):
        if len(call.args) != 3:
            raise ForgeError("ecall3() takes exactly three arguments "
                             "(extension id, argument 0, argument 1)",
                             call.line, call.col)
        for a in call.args:
            if self.check_expr(a) != "int":
                raise ForgeError("ecall3() takes int arguments",
                                 call.line, call.col)
        return "int"


    def _check_call_sbi_call(self, call):
        # Top-500 #94: full SBI call — eid in a7, fid in a6,
        # arguments in a0..a5, sbiret error returned, sbiret
        # value stored for sbi_last_value().
        if len(call.args) != 8:
            raise ForgeError("sbi_call() takes exactly eight arguments "
                             "(extension id, function id, a0..a5)",
                             call.line, call.col)
        for a in call.args:
            if self.check_expr(a) != "int":
                raise ForgeError("sbi_call() takes int arguments",
                                 call.line, call.col)
        return "int"

    def _check_call_sbi_last_value(self, call):
        if len(call.args) != 0:
            raise ForgeError("sbi_last_value() takes no arguments",
                             call.line, call.col)
        return "int"

    def _check_call_write_file(self, call):
        if len(call.args) != 2:
            raise ForgeError("write_file() takes exactly two arguments",
                             call.line, call.col)
        for a in call.args:
            if self.check_expr(a) != "str":
                raise ForgeError("write_file() takes str arguments", call.line, call.col)
        return "bool"


    def _check_call_read_bytes(self, call):
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError("read_bytes() takes exactly one str argument",
                             call.line, call.col)
        return "[int]"


    def _check_call_try_alloc(self, call):
        # Top-500 #36: fallible allocation. Returns Result<[int], str>:
        # Ok with a zero-initialised array, or Err("out of memory") /
        # Err("bad size") instead of the fatal forge_fail. The Result
        # struct comes from forge_lang/stdlib/result.fg, so the program must
        # import it; register the concrete instantiation here so
        # check()'s epilogue appends it to program.structs and
        # codegen emits the C struct body.
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "int":
            raise ForgeError("try_alloc() takes exactly one int argument",
                             call.line, call.col)
        if "Result" not in self.structs:
            raise ForgeError("try_alloc() needs import \"result.fg\" "
                             "(it returns Result<[int], str>)",
                             call.line, call.col)
        fields = self.struct_fields_for("Result<[int], str>")
        if fields is None:
            raise ForgeError("try_alloc() needs Result<T, E> with ok/value/error "
                             "fields (import \"result.fg\")",
                             call.line, call.col)
        self.struct_instantiations["Result<[int], str>"] = fields
        call.concrete_type = "Result<[int], str>"
        return "Result<[int], str>"


    def _check_call_try_read_file(self, call):
        # Top-500 #46: fallible read, returns Result<str, int>:
        # Ok with the file content, or Err(errno) instead of
        # the fatal forge_fail in read_file. The Result struct
        # comes from forge_lang/stdlib/result.fg, so the program must
        # import it; register the concrete instantiation here so
        # check()'s epilogue appends it to program.structs and
        # codegen emits the C struct body.
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError("try_read_file() takes exactly one str argument",
                             call.line, call.col)
        if "Result" not in self.structs:
            raise ForgeError("try_read_file() needs import \"result.fg\" "
                             "(it returns Result<str, int>)",
                             call.line, call.col)
        fields = self.struct_fields_for("Result<str, int>")
        if fields is None:
            raise ForgeError("try_read_file() needs Result<T, E> with ok/value/error "
                             "fields (import \"result.fg\")",
                             call.line, call.col)
        self.struct_instantiations["Result<str, int>"] = fields
        call.concrete_type = "Result<str, int>"
        return "Result<str, int>"


    def _check_call_try_read_bytes(self, call):
        # Top-500 #46: fallible byte read, returns Result<[int], int>:
        # Ok with the file bytes, or Err(errno) instead of
        # the fatal forge_fail in read_bytes. Same Result
        # registration as try_read_file.
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError("try_read_bytes() takes exactly one str argument",
                             call.line, call.col)
        if "Result" not in self.structs:
            raise ForgeError("try_read_bytes() needs import \"result.fg\" "
                             "(it returns Result<[int], int>)",
                             call.line, call.col)
        fields = self.struct_fields_for("Result<[int], int>")
        if fields is None:
            raise ForgeError("try_read_bytes() needs Result<T, E> with ok/value/error "
                             "fields (import \"result.fg\")",
                             call.line, call.col)
        self.struct_instantiations["Result<[int], int>"] = fields
        call.concrete_type = "Result<[int], int>"
        return "Result<[int], int>"


    def _check_call_try_call(self, call):
        # Top-500 #48: guarded call across a module boundary.
        # try_call(f) / try_call(f, x) calls the foreign function
        # f and returns Result<R, str>: Ok with f's return value,
        # or Err(message) when f fail()s. Only fail() is caught
        # in v1 (runtime faults and assert stay fatal via
        # forge_fail). f must be a bare function name defined in
        # a different .fg file from the caller (the module
        # boundary, fn.file comparison); the Result struct comes
        # from forge_lang/stdlib/result.fg, so the program must
        # import it; register the concrete instantiation here so
        # check()'s epilogue appends it to program.structs and
        # codegen emits the C struct body. The callee's fn type
        # is stamped on call.trycall_fn_type (NOT call.fn_type:
        # is_fresh_str/is_fresh_fn read fn_type and would
        # wrongly treat try_call as returning R instead of
        # Result).
        if len(call.args) not in (1, 2):
            raise ForgeError("try_call() takes a bare function name and 0 or 1 "
                             "arguments (v1 arity 0-or-1)", call.line, call.col)
        callee = call.args[0]
        self._ovl_reject_try_call(call, callee)
        if not isinstance(callee, A.Var) \
                or any(callee.name in scope for scope in self.scopes) \
                or callee.name not in self.funcs:
            raise ForgeError("try_call() takes a bare function name defined in "
                             "another file (not a closure, fn-typed variable, or "
                             "method)", call.line, call.col)
        ft = self.check_expr(callee)
        parts = fn_parts(ft)
        if parts is None:
            raise ForgeError("try_call() takes a bare function name defined in "
                             "another file (not a closure, fn-typed variable, or "
                             "method)", call.line, call.col)
        params, ret = parts
        if len(params) != len(call.args) - 1:
            raise ForgeError(f"try_call() callee '{callee.name}' takes "
                             f"{len(params)} argument(s), got {len(call.args) - 1}",
                             call.line, call.col)
        if ret in ("void", "never"):
            raise ForgeError(f"try_call() callee '{callee.name}' returns {ret}; "
                             f"the guarded call needs a value to wrap in Result",
                             call.line, call.col)
        if is_opaque_type(ret):
            raise ForgeError(f"try_call() callee '{callee.name}' returns opaque "
                             f"type '{ret}' (no value can be built for the Err arm)",
                             call.line, call.col)
        if getattr(self.funcs[callee.name], "file", "") == self.current_file:
            raise ForgeError(f"try_call() is for calls across a module boundary; "
                             f"'{callee.name}' is defined in this file",
                             call.line, call.col)
        value_call = A.Call(name=callee.name, args=list(call.args[1:]),
                            line=call.line, col=call.col)
        self._check_indirect_args(value_call, ft,
                                  f"try_call() callee '{callee.name}'")
        if "Result" not in self.structs:
            raise ForgeError("try_call() needs import \"result.fg\" "
                             "(it returns Result<R, str>)",
                             call.line, call.col)
        result_t = f"Result<{ret}, str>"
        fields = self.struct_fields_for(result_t)
        if fields is None:
            raise ForgeError("try_call() needs Result<T, E> with ok/value/error "
                             "fields (import \"result.fg\")",
                             call.line, call.col)
        self.struct_instantiations[result_t] = fields
        call.concrete_type = result_t
        call.trycall_fn_type = ft
        return result_t


    def _check_call_mkdir(self, call):
        # Top-500 #181 (filesystem slice): mkdir(path, 0755).
        # False on failure; the errno is readable with
        # last_errno() (write_file shape).
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError("mkdir() takes exactly one str argument",
                             call.line, call.col)
        return "bool"


    def _check_call_readdir(self, call):
        # Top-500 #181 (filesystem slice): entry names of a
        # directory, excluding "." and "..", in raw readdir(2)
        # order (unspecified — sort in the library). Fatal
        # forge_fail on opendir failure, like read_file.
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError("readdir() takes exactly one str argument",
                             call.line, call.col)
        return "[str]"


    def _check_call_try_readdir(self, call):
        # Top-500 #181 (filesystem slice): fallible readdir,
        # returns Result<[str], int> with Err(errno) instead
        # of the fatal forge_fail in readdir. Same Result
        # registration as try_read_file.
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError("try_readdir() takes exactly one str argument",
                             call.line, call.col)
        if "Result" not in self.structs:
            raise ForgeError("try_readdir() needs import \"result.fg\" "
                             "(it returns Result<[str], int>)",
                             call.line, call.col)
        fields = self.struct_fields_for("Result<[str], int>")
        if fields is None:
            raise ForgeError("try_readdir() needs Result<T, E> with ok/value/error "
                             "fields (import \"result.fg\")",
                             call.line, call.col)
        self.struct_instantiations["Result<[str], int>"] = fields
        call.concrete_type = "Result<[str], int>"
        return "Result<[str], int>"


    def _check_call_rename(self, call):
        # Top-500 #187 (filesystem slice): rename(2). False
        # on failure; the errno is readable with last_errno().
        if len(call.args) != 2:
            raise ForgeError("rename() takes exactly two arguments",
                             call.line, call.col)
        for a in call.args:
            if self.check_expr(a) != "str":
                raise ForgeError("rename() takes str arguments", call.line, call.col)
        return "bool"


    def _check_call_symlink(self, call):
        # Top-500 #188 (filesystem slice): symlink(2). False
        # on failure; the errno is readable with last_errno().
        if len(call.args) != 2:
            raise ForgeError("symlink() takes exactly two arguments",
                             call.line, call.col)
        for a in call.args:
            if self.check_expr(a) != "str":
                raise ForgeError("symlink() takes str arguments", call.line, call.col)
        return "bool"


    def _check_call_readlink(self, call):
        # Top-500 #188 (filesystem slice): the target of a
        # symlink. Fatal forge_fail on failure, like read_file.
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError("readlink() takes exactly one str argument",
                             call.line, call.col)
        return "str"


    def _check_call_try_readlink(self, call):
        # Top-500 #188 (filesystem slice): fallible readlink,
        # returns Result<str, int> with Err(errno) instead of
        # the fatal forge_fail in readlink. Same Result
        # registration as try_read_file.
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError("try_readlink() takes exactly one str argument",
                             call.line, call.col)
        if "Result" not in self.structs:
            raise ForgeError("try_readlink() needs import \"result.fg\" "
                             "(it returns Result<str, int>)",
                             call.line, call.col)
        fields = self.struct_fields_for("Result<str, int>")
        if fields is None:
            raise ForgeError("try_readlink() needs Result<T, E> with ok/value/error "
                             "fields (import \"result.fg\")",
                             call.line, call.col)
        self.struct_instantiations["Result<str, int>"] = fields
        call.concrete_type = "Result<str, int>"
        return "Result<str, int>"


    def _check_call_chmod(self, call):
        # Top-500 #189 (filesystem slice): chmod(2). False
        # on failure; the errno is readable with last_errno().
        if len(call.args) != 2:
            raise ForgeError("chmod() takes exactly two arguments",
                             call.line, call.col)
        if self.check_expr(call.args[0]) != "str":
            raise ForgeError("chmod() takes a str path", call.line, call.col)
        if self.check_expr(call.args[1]) != "int":
            raise ForgeError("chmod() takes an int mode", call.line, call.col)
        return "bool"


    def _check_call_chown(self, call):
        # Top-500 #189 (filesystem slice): chown(2). False
        # on failure; the errno is readable with last_errno().
        if len(call.args) != 3:
            raise ForgeError("chown() takes exactly three arguments",
                             call.line, call.col)
        if self.check_expr(call.args[0]) != "str":
            raise ForgeError("chown() takes a str path", call.line, call.col)
        for a in call.args[1:]:
            if self.check_expr(a) != "int":
                raise ForgeError("chown() takes int uid and gid", call.line, call.col)
        return "bool"


    def _check_call_stat_mode(self, call):
        # Top-500 #189 (filesystem slice): one field of
        # stat(2) — st_mode / st_uid / st_gid. -1 on failure;
        # the errno is readable with last_errno().
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError(f"{call.name}() takes exactly one str argument",
                             call.line, call.col)
        return "int"


    def _check_call_is_dir(self, call):
        # Top-500 #190 (filesystem slice): stat(2) + S_ISDIR.
        # False on any failure, like file_exists.
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError("is_dir() takes exactly one str argument",
                             call.line, call.col)
        return "bool"


    def _check_call_str_compare(self, call):
        # Filesystem slice FS-X1: strcmp — the string-ordering
        # primitive directory listings need (string < does not
        # exist, ord/chr are absent). Negative / 0 / positive.
        if len(call.args) != 2:
            raise ForgeError("str_compare() takes exactly two arguments",
                             call.line, call.col)
        for a in call.args:
            if self.check_expr(a) != "str":
                raise ForgeError("str_compare() takes str arguments", call.line, call.col)
        return "int"


    def _check_call_write_bytes(self, call):
        if len(call.args) != 2:
            raise ForgeError("write_bytes() takes exactly two arguments",
                             call.line, call.col)
        if self.check_expr(call.args[0]) != "str":
            raise ForgeError("write_bytes() takes a str path", call.line, call.col)
        if self.check_expr(call.args[1]) not in ("[int]", "readonly [int]"):
            raise ForgeError("write_bytes() takes [int] data", call.line, call.col)
        return "bool"


    def _check_call_args(self, call):
        if call.args:
            raise ForgeError("args() takes no arguments", call.line, call.col)
        return "[str]"


    def _check_call_parse_int(self, call):
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError("parse_int() takes exactly one str argument",
                             call.line, call.col)
        return "int"


    def _check_call_run_command(self, call):
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError("run_command() takes exactly one str argument",
                             call.line, call.col)
        return "int"


    def _check_call_run_command_argv(self, call):
        if (len(call.args) != 2
                or self.check_expr(call.args[0]) != "str"
                or self.check_expr(call.args[1]) not in ("[str]", "readonly [str]")):
            raise ForgeError("run_command_argv() takes (str, [str])",
                             call.line, call.col)
        return "int"


    def _check_call_parse_float(self, call):
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError("parse_float() takes exactly one str argument",
                             call.line, call.col)
        return "float"


    def _check_call_split(self, call):
        if len(call.args) != 2:
            raise ForgeError("split() takes exactly two arguments", call.line, call.col)
        for a in call.args:
            if self.check_expr(a) != "str":
                raise ForgeError("split() takes str arguments", call.line, call.col)
        return "[str]"


    def _check_call_join(self, call):
        if len(call.args) != 2:
            raise ForgeError("join() takes exactly two arguments", call.line, call.col)
        if self.check_expr(call.args[0]) not in ("[str]", "readonly [str]"):
            raise ForgeError("join() takes a [str] as its first argument",
                             call.line, call.col)
        if self.check_expr(call.args[1]) != "str":
            raise ForgeError("join() takes a str separator", call.line, call.col)
        return "str"


    def _check_call_substr(self, call):
        if len(call.args) != 3:
            raise ForgeError("substr() takes exactly three arguments", call.line, call.col)
        if self.check_expr(call.args[0]) != "str":
            raise ForgeError("substr() takes a str as its first argument",
                             call.line, call.col)
        for a in call.args[1:]:
            if self.check_expr(a) != "int":
                raise ForgeError("substr() takes int start and length",
                                 call.line, call.col)
        return "str"


    def _check_call_trim(self, call):
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError("trim() takes exactly one str argument",
                             call.line, call.col)
        return "str"


    def _check_call_starts_with(self, call):
        if len(call.args) != 2:
            raise ForgeError(f"{call.name}() takes exactly two arguments",
                             call.line, call.col)
        for a in call.args:
            if self.check_expr(a) != "str":
                raise ForgeError(f"{call.name}() takes str arguments",
                                 call.line, call.col)
        return "bool"


    def _check_call_http_get(self, call):
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError("http_get() takes exactly one str URL argument",
                             call.line, call.col)
        return "str"


    def _check_call_http_listen(self, call):
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "int":
            raise ForgeError("http_listen() takes exactly one int port argument",
                             call.line, call.col)
        return "int"


    def _check_call_http_accept(self, call):
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "int":
            raise ForgeError(f"{call.name}() takes exactly one int fd argument",
                             call.line, call.col)
        return "int"


    def _check_call_http_read_request(self, call):
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "int":
            raise ForgeError("http_read_request() takes exactly one int client fd argument",
                             call.line, call.col)
        return "str"


    def _check_call_http_respond(self, call):
        if len(call.args) != 2 or self.check_expr(call.args[0]) != "int" or self.check_expr(call.args[1]) != "str":
            raise ForgeError("http_respond() takes (int client fd, str body)",
                             call.line, call.col)
        return "int"


    def _check_call_http_respond_status(self, call):
        if len(call.args) != 3 or self.check_expr(call.args[0]) != "int" or self.check_expr(call.args[1]) != "int" or self.check_expr(call.args[2]) != "str":
            raise ForgeError("http_respond_status() takes (int client fd, int status, str body)",
                             call.line, call.col)
        return "int"


    def _check_call_user_fn(self, call):
        if call.name in self.overload_groups:
            if any(isinstance(a, A.Spread) for a in call.args):
                raise ForgeError(
                    "spread into an overloaded function is "
                    "not supported in v1", call.line, call.col)
            return self._check_overload_call(call)
        fn = self.funcs.get(call.name)
        if fn is None:
            return self._check_indirect_var_call(call)
        args, variadic, elem, pack_elems = self._resolve_user_fn_args(call, fn)
        if getattr(fn, "type_params", None):
            return self._check_generic_call(call, fn, args, variadic, elem, pack_elems)
        return self._check_concrete_call_args(call, fn, args, variadic, elem, pack_elems)

    def _check_indirect_var_call(self, call):
        # Indirect call through a fn-typed variable (FN-C2):
        # f(x) where f is a local/param of fn type. A same-named
        # function still wins when no fn-typed local shadows it
        # (the funcs.get above); a non-fn local with a function's
        # name also falls through to the function, so existing
        # programs are unaffected.
        var_type = None
        for scope in reversed(self.scopes):
            if call.name in scope:
                var_type = scope[call.name][0]
                break
        if var_type is None:
            raise ForgeError(f"undefined function '{call.name}'"
                             f"{suggest(call.name, self._func_display_names() + list(BUILTINS))}",
                             call.line, call.col)
        if not is_fn_type(var_type):
            raise ForgeError(f"calling '{call.name}' (type {var_type}) — "
                             f"'{call.name}' is not a function",
                             call.line, call.col)
        if call.name in self.moved:
            # Calling a moved closure is a use of the moved
            # value, like any other Var use (Top-500 #101:
            # the callee here is a name, not a Var node, so
            # the Var branch's moved check never sees it).
            raise ForgeError(f"use of moved value '{call.name}'",
                             call.line, call.col)
        # The callee is a name, not a Var node: record the
        # capture here, or a lambda calling an outer fn
        # variable would have no env slot for it (#101).
        self._record_capture(call.name)
        return self._check_indirect_args(call, var_type, f"'{call.name}'")

    def _resolve_user_fn_args(self, call, fn):
        # Top-500 #104: a defaulted fn takes a RANGE of arg counts.
        # Without defaults the exact check (and its message) is
        # unchanged, so existing arity errors stay byte-identical.
        defaults = getattr(fn, "defaults", None) or [None] * len(fn.params)
        # Top-500 #106: the variadic parameter is optional by
        # being empty, so it never counts toward n_required.
        variadic = getattr(fn, "variadic", -1)
        # Top-500 #485: a spread argument is only the sole
        # variadic-pack argument, in last position.
        spreads = [a for a in call.args
                   if isinstance(a, A.Spread)]
        if spreads:
            if variadic < 0 or len(spreads) > 1 \
                    or call.args[-1] is not spreads[0]:
                raise ForgeError(
                    "spread (...expr) is only supported as "
                    "the last argument of a variadic "
                    "function in v1",
                    spreads[0].line, spreads[0].col)
            n_pos = sum(1 for a in call.args
                        if not isinstance(a, A.NamedArg))
            if n_pos - 1 > variadic:
                raise ForgeError(
                    "spread must be the only variadic-pack "
                    "argument in v1 (fixed arguments before "
                    "it are fine; mixing pack elements with "
                    "a spread is not supported)",
                    spreads[0].line, spreads[0].col)
        n_required = sum(1 for i, d in enumerate(defaults)
                         if d is None and i != variadic)
        # Top-500 #105: an extern fn takes no named arguments in v1.
        has_named = any(isinstance(a, A.NamedArg) for a in call.args)
        if has_named and getattr(fn, "is_extern", False):
            raise ForgeError("named arguments are not supported in "
                             "extern functions in v1",
                             call.line, call.col)
        if has_named:
            # Resolve names to declared positions; the arity and
            # type checks below run on the resolved list (declared
            # order, full arity) instead of the call-site order.
            args = self._resolve_call_args(call, fn, defaults, n_required, variadic)
        elif variadic >= 0:
            # No upper bound once a pack exists: too few fixed
            # args is the only arity error ("takes at least R").
            if len(call.args) < n_required:
                raise ForgeError(f"'{call.name}' takes at least {n_required} argument(s), "
                                 f"got {len(call.args)}", call.line, call.col)
            args = self._resolve_call_args(call, fn, defaults, n_required, variadic)
        elif n_required == len(fn.params):
            if len(call.args) != len(fn.params):
                raise ForgeError(f"'{call.name}' takes {len(fn.params)} argument(s), "
                                 f"got {len(call.args)}", call.line, call.col)
            args = list(call.args)
        elif len(call.args) < n_required or len(call.args) > len(fn.params):
            raise ForgeError(f"'{call.name}' takes at least {n_required} and at most "
                             f"{len(fn.params)} argument(s), got {len(call.args)}",
                             call.line, call.col)
        else:
            args = list(call.args)
        elem = None
        pack_elems = []
        if variadic >= 0:
            # The pack slot holds the ArrayLit _resolve_call_args
            # built; its elements are checked individually below
            # (never check_expr the synthetic literal — it would
            # re-check the elements).
            elem = fn.params[variadic][1]
            elem = elem[1:-1] if elem.startswith("[") and elem.endswith("]") else elem
            # None pack_elems marks a spread pack (#485):
            # args[variadic] is the spread array itself.
            pack_elems = (args[variadic].elems
                          if isinstance(args[variadic],
                                        A.ArrayLit) else None)
        return args, variadic, elem, pack_elems

    def _finish_generic_call(self, call, fn, bindings):
        if self.current_type_params:
            return substitute_type(fn.ret, bindings)
        missing = [p for p in fn.type_params if p not in bindings]
        if missing:
            raise ForgeError(f"could not infer type parameter(s) {', '.join(missing)} "
                             f"for '{call.name}'", call.line, call.col)
        spec = self.instantiate_func(fn, bindings, call.line, call.col)
        if spec is not None:
            call.name = spec.name
            return spec.ret
        # Recursive instantiation in progress: return substituted ret.
        return substitute_type(fn.ret, bindings)

    def _check_call_exclusivity(self, call, fn, args, elem, pack_elems):
        excl_params = [(f"parameter '{pn}'", pt) for pn, pt in fn.params]
        excl_args = list(args)
        if pack_elems:
            excl_params += [("a variadic argument", elem)] * len(pack_elems)
            excl_args += list(pack_elems)
        self._check_mut_exclusivity(
            excl_params, excl_args, call.line, call.col,
            what=f"call to '{call.name}'")

    def _check_generic_call(self, call, fn, args, variadic, elem, pack_elems):
        # Generic call: infer bindings from argument types, then
        # check the concrete copy and rewrite this call to it.
        self._check_call_exclusivity(call, fn, args, elem, pack_elems)
        soft = bool(self.current_type_params)
        type_params = fn.type_params
        bindings = {}
        ok = True
        if variadic >= 0:
            # Pack elements unify element-wise against the
            # element pattern (an empty pack binds nothing, so
            # a type parameter bound only by the pack stays
            # unbound and the missing check below fires).
            for i, ((pn, pt), a) in enumerate(zip(fn.params, args, strict=False)):
                if i == variadic:
                    continue
                t = self.check_expr(a)
                if contains_type_param(t, self.current_type_params):
                    raise ForgeError("generic function cannot be called with an abstract type",
                                     call.line, call.col)
                if not unify(pt, t, bindings, type_params):
                    if not soft:
                        raise ForgeError(f"argument '{pn}' of '{call.name}' must match {pt}, got {t}",
                                         call.line, call.col)
                    ok = False
            if pack_elems is None:
                # Spread pack (#485): unify [elem] whole.
                spread_expr = args[variadic]
                t = self.check_expr(spread_expr)
                if contains_type_param(
                        t, self.current_type_params):
                    raise ForgeError(
                        "generic function cannot be called "
                        "with an abstract type",
                        spread_expr.line, spread_expr.col)
                if not unify("[" + elem + "]", t, bindings,
                             type_params):
                    if not soft:
                        raise ForgeError(
                            f"spread argument of '{call.name}' "
                            f"must be [{elem}], got {t}",
                            spread_expr.line, spread_expr.col)
                    ok = False
            else:
                for j, e in enumerate(pack_elems):
                    if not self._check_pack_elem_generic(
                            call, elem, e, variadic + j + 1,
                            bindings, type_params, soft=soft):
                        ok = False
        else:
            arg_types = [self.check_expr(a) for a in args]
            if not soft:
                for t in arg_types:
                    if contains_type_param(t, self.current_type_params):
                        raise ForgeError("generic function cannot be called with an abstract type",
                                         call.line, call.col)
            for (pn, pt), t in zip(fn.params, arg_types, strict=False):
                if not unify(pt, t, bindings, type_params):
                    if not soft:
                        raise ForgeError(f"argument '{pn}' of '{call.name}' must match {pt}, got {t}",
                                         call.line, call.col)
                    ok = False
        if soft and not ok:
            raise ForgeError(f"argument types do not match generic function '{call.name}'",
                             call.line, call.col)
        return self._finish_generic_call(call, fn, bindings)

    def _check_concrete_call_args(self, call, fn, args, variadic, elem, pack_elems):
        self._check_call_exclusivity(call, fn, args, elem, pack_elems)
        for i, (arg, (pn, pt)) in enumerate(zip(args, fn.params, strict=False)):
            if variadic >= 0 and i == variadic:
                # The pack slot is checked element-wise below.
                continue
            t = self.check_expr(arg)
            if (isinstance(arg, A.Var)
                    and self._resolve_empty(arg.name, strip_mut(pt))):
                # A concretely typed parameter constrains an
                # unresolved array argument to the parameter type.
                t = pt
            filled = self.fill_placeholder(t, pt)
            if filled != t:
                if isinstance(arg, A.Call):
                    arg.concrete_type = filled
                t = filled
            if t != pt:
                if not (isinstance(arg, A.ArrayLit) and not arg.elems and pt.startswith("[") and not (is_sized_array(pt) and sized_len(pt) > 0)) \
                        and not self.accepts_param(t, pt, arg) \
                        and not self._sized_literal_ok(arg, pt):
                    raise ForgeError(self._literal_fit_msg(arg, pt)
                                     or f"argument '{pn}' of '{call.name}' must be {pt}, got {t}"
                                     f"{cast_hint(t, pt)}",
                                     call.line, call.col)
        if variadic >= 0:
            if pack_elems is None:
                # Spread pack (#485): the array must be
                # exactly [elem] (usual assignability).
                spread_expr = args[variadic]
                pt = "[" + elem + "]"
                t = self.check_expr(spread_expr)
                if isinstance(spread_expr, A.Var) \
                        and self._resolve_empty(
                            spread_expr.name, pt):
                    t = pt
                filled = self.fill_placeholder(t, pt)
                if filled != t:
                    if isinstance(spread_expr, A.Call):
                        spread_expr.concrete_type = filled
                    t = filled
                if t != pt and not self.accepts_param(
                        t, pt, spread_expr):
                    raise ForgeError(
                        f"spread argument of '{call.name}' "
                        f"must be {pt}, got {t}",
                        spread_expr.line, spread_expr.col)
            else:
                self._check_pack_elements(
                    call, elem, pack_elems, variadic)
        return fn.ret



_CALL_BUILTIN_HANDLERS = {
    "len": CheckerCallMixin._check_call_len,
    "refcount": CheckerCallMixin._check_call_refcount,
    "weak_new": CheckerCallMixin._check_call_weak_new,
    "weak_upgrade": CheckerCallMixin._check_call_weak_upgrade,
    "move": CheckerCallMixin._check_call_move,
    "mmap_open": CheckerCallMixin._check_call_mmap_open,
    "mmap_get": CheckerCallMixin._check_call_mmap_get,
    "mmap_grow": CheckerCallMixin._check_call_mmap_grow,
    "mmap_get32": CheckerCallMixin._check_call_mmap_get32,
    "range": CheckerCallMixin._check_call_range,
    "fill": CheckerCallMixin._check_call_fill,
    "char_at": CheckerCallMixin._check_call_char_at,
    "clock_micros": CheckerCallMixin._check_call_clock_micros,
    "panicked_tasks": CheckerCallMixin._check_call_panicked_tasks,
    "last_errno": CheckerCallMixin._check_call_last_errno,
    "alloc_count": CheckerCallMixin._check_call_alloc_count,
    "free_count": CheckerCallMixin._check_call_alloc_count,
    "arr_alloc_count": CheckerCallMixin._check_call_alloc_count,
    "arr_free_count": CheckerCallMixin._check_call_alloc_count,
    "parallel_dot": CheckerCallMixin._check_call_parallel_dot,
    "atomic_new": CheckerCallMixin._check_call_concurrency,
    "atomic_load": CheckerCallMixin._check_call_concurrency,
    "atomic_store": CheckerCallMixin._check_call_concurrency,
    "atomic_fetch_add": CheckerCallMixin._check_call_concurrency,
    "atomic_cas": CheckerCallMixin._check_call_concurrency,
    "atomic_free": CheckerCallMixin._check_call_concurrency,
    "chan_new": CheckerCallMixin._check_call_concurrency,
    "chan_send": CheckerCallMixin._check_call_concurrency,
    "chan_try_send": CheckerCallMixin._check_call_concurrency,
    "chan_recv": CheckerCallMixin._check_call_concurrency,
    "chan_try_recv": CheckerCallMixin._check_call_concurrency,
    "chan_close": CheckerCallMixin._check_call_concurrency,
    "chan_len": CheckerCallMixin._check_call_concurrency,
    "chan_free": CheckerCallMixin._check_call_concurrency,
    "det_gate_begin": CheckerCallMixin._check_call_concurrency,
    "det_yield": CheckerCallMixin._check_call_concurrency,
    "det_gate_end": CheckerCallMixin._check_call_concurrency,
    "schan_free": CheckerCallMixin._check_call_schan,
    "schan_len": CheckerCallMixin._check_call_schan,
    "schan_close": CheckerCallMixin._check_call_schan,
    "schan_try_recv": CheckerCallMixin._check_call_schan,
    "schan_recv": CheckerCallMixin._check_call_schan,
    "schan_try_send": CheckerCallMixin._check_call_schan,
    "schan_send": CheckerCallMixin._check_call_schan,
    "schan_new": CheckerCallMixin._check_call_schan,
    "tchan_free": CheckerCallMixin._check_call_tchan_misc,
    "tchan_len": CheckerCallMixin._check_call_tchan_misc,
    "tchan_close": CheckerCallMixin._check_call_tchan_misc,
    "tchan_try_recv": CheckerCallMixin._check_call_tchan_recv,
    "tchan_recv": CheckerCallMixin._check_call_tchan_recv,
    "tchan_try_send": CheckerCallMixin._check_call_tchan_send,
    "tchan_send": CheckerCallMixin._check_call_tchan_send,
    "tchan_new": CheckerCallMixin._check_call_tchan_new,
    "task_done": CheckerCallMixin._check_call_join_task,
    "join_task": CheckerCallMixin._check_call_join_task,
    "spawn_task": CheckerCallMixin._check_call_spawn_task,
    "parallel_matmul": CheckerCallMixin._check_call_parallel_matmul,
    "sqrt": CheckerCallMixin._check_call_sqrt,
    "exp": CheckerCallMixin._check_call_sqrt,
    "log": CheckerCallMixin._check_call_sqrt,
    "sin": CheckerCallMixin._check_call_sqrt,
    "cos": CheckerCallMixin._check_call_sqrt,
    "tan": CheckerCallMixin._check_call_sqrt,
    "pow": CheckerCallMixin._check_call_pow,
    "abs": CheckerCallMixin._check_call_abs,
    "wrapping_add": CheckerCallMixin._check_call_wrapping_add,
    "wrapping_sub": CheckerCallMixin._check_call_wrapping_add,
    "wrapping_mul": CheckerCallMixin._check_call_wrapping_add,
    "wrapping_neg": CheckerCallMixin._check_call_wrapping_neg,
    "file_exists": CheckerCallMixin._check_call_file_exists,
    "read_file": CheckerCallMixin._check_call_read_file,
    "getenv": CheckerCallMixin._check_call_getenv,
    "read_line": CheckerCallMixin._check_call_read_line,
    "peek32": CheckerCallMixin._check_call_peek32,
    "csr_read": CheckerCallMixin._check_call_csr_read,
    "ecall": CheckerCallMixin._check_call_ecall,
    "ecall3": CheckerCallMixin._check_call_ecall3,
    "sbi_call": CheckerCallMixin._check_call_sbi_call,
    "sbi_last_value": CheckerCallMixin._check_call_sbi_last_value,
    "write_file": CheckerCallMixin._check_call_write_file,
    "read_bytes": CheckerCallMixin._check_call_read_bytes,
    "try_alloc": CheckerCallMixin._check_call_try_alloc,
    "try_read_file": CheckerCallMixin._check_call_try_read_file,
    "try_read_bytes": CheckerCallMixin._check_call_try_read_bytes,
    "try_call": CheckerCallMixin._check_call_try_call,
    "mkdir": CheckerCallMixin._check_call_mkdir,
    "readdir": CheckerCallMixin._check_call_readdir,
    "try_readdir": CheckerCallMixin._check_call_try_readdir,
    "rename": CheckerCallMixin._check_call_rename,
    "symlink": CheckerCallMixin._check_call_symlink,
    "readlink": CheckerCallMixin._check_call_readlink,
    "try_readlink": CheckerCallMixin._check_call_try_readlink,
    "chmod": CheckerCallMixin._check_call_chmod,
    "chown": CheckerCallMixin._check_call_chown,
    "stat_mode": CheckerCallMixin._check_call_stat_mode,
    "stat_uid": CheckerCallMixin._check_call_stat_mode,
    "stat_gid": CheckerCallMixin._check_call_stat_mode,
    "is_dir": CheckerCallMixin._check_call_is_dir,
    "str_compare": CheckerCallMixin._check_call_str_compare,
    "write_bytes": CheckerCallMixin._check_call_write_bytes,
    "args": CheckerCallMixin._check_call_args,
    "parse_int": CheckerCallMixin._check_call_parse_int,
    "run_command": CheckerCallMixin._check_call_run_command,
    "run_command_argv": CheckerCallMixin._check_call_run_command_argv,
    "parse_float": CheckerCallMixin._check_call_parse_float,
    "split": CheckerCallMixin._check_call_split,
    "join": CheckerCallMixin._check_call_join,
    "substr": CheckerCallMixin._check_call_substr,
    "trim": CheckerCallMixin._check_call_trim,
    "starts_with": CheckerCallMixin._check_call_starts_with,
    "ends_with": CheckerCallMixin._check_call_starts_with,
    "http_get": CheckerCallMixin._check_call_http_get,
    "http_listen": CheckerCallMixin._check_call_http_listen,
    "http_accept": CheckerCallMixin._check_call_http_accept,
    "http_close": CheckerCallMixin._check_call_http_accept,
    "http_read_request": CheckerCallMixin._check_call_http_read_request,
    "http_respond": CheckerCallMixin._check_call_http_respond,
    "http_respond_status": CheckerCallMixin._check_call_http_respond_status,
}
