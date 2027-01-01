"""Expression lowering mixin for Qasida Codegen (extracted from codegen.py)."""

from . import ast_nodes as A
from .codegen_stmt import elem_of
from .errors import ForgeError
from .fixedints import (
    FIXED_C_TYPES,
    FIXED_WIDTHS,
    fixed_range,
    is_fixed_int,
    is_int_type,
)
from .opaques import impls_for_trait, is_opaque_type, opaque_c_name, opaque_trait
from .tuples import is_tuple_type, tuple_elems
from .unions import is_union_type, union_members

GET_FN = {"int": "forge_int_get", "float": "forge_float_get",
          "bool": "forge_bool_get", "str": "forge_str_get"}


class CodegenExprMixin:
    """Expression emission (gen_expr), inherited by Codegen."""

    def gen_expr(self, expr):
        if self.freestanding:
            self._check_freestanding_expr(expr)
        handler = _EXPR_HANDLERS.get(type(expr))
        if handler is None:
            raise ForgeError(f"unsupported expr {type(expr).__name__}", expr.line, expr.col)
        return handler(self, expr)

    def _check_freestanding_expr(self, expr):
        if isinstance(expr, (A.StrLit, A.ArrayLit)):
            raise ForgeError("freestanding v1 does not support strings/arrays yet",
                             expr.line, expr.col)
        t = self.expr_type(expr)
        if t == "str" or self.is_array_type(t):
            raise ForgeError("freestanding v1 does not support strings/arrays yet",
                             expr.line, expr.col)
        if t in self.structs:
            # A struct value carrying str/array fields would need
            # the hosted copy/free helpers on use; reject it here
            # rather than at link time.
            for ft in self.structs[t].values():
                if ft == "str" or self.is_array_type(ft):
                    raise ForgeError("freestanding v1 does not support strings/arrays yet",
                                     expr.line, expr.col)


    def _gen_int_lit(self, expr):
        return f"{expr.value}LL"


    def _gen_float_lit(self, expr):
        return repr(float(expr.value))


    def _gen_str_lit(self, expr):
        return self.c_str_literal(expr.value)


    def _gen_bool_lit(self, expr):
        return "true" if expr.value else "false"


    def _gen_var(self, expr):
        if expr.name == "result" and self._in_ensures:
            return "__forge_ret"
        if self._inv_base is not None and \
                expr.name in self._inv_fields:
            # Invariants v1: bare field name in the clause
            # reads the field of the value being checked.
            return f"({self._inv_base}).{expr.name}"
        if expr.name in self._enum_variant_map():
            enum_name, tag, payload_type = self._enum_variant_map()[expr.name]
            _params, payloads, _vs = self.enum_templates[enum_name]
            if any(p is not None for p in payloads.values()):
                if payload_type is not None:
                    raise ForgeError(f"variant '{expr.name}' has a payload; write {expr.name}(value)")
                et = self.expr_type(expr)
                return f"({self._c_type(et)}){{ .tag = {tag} }}"
        if getattr(expr, "is_fn_value", False):
            # A bare function name used as a value is the closure
            # literal {wrapper, NULL} (Top-500 #101): the wrapper
            # is the trampoline-compatible entry point, and a
            # NULL env needs no refcount.
            from .fntypes import fn_closure_name, fn_wrap_name
            ft = self.expr_type(expr)
            return f"({fn_closure_name(ft)}){{ {fn_wrap_name(expr.name)}, NULL }}"
        cap = self._capture_code(expr.name)
        if cap is not None:
            return cap
        if self._is_mut_var(expr.name):
            return f"(*__forge_mut_{expr.name})"
        return expr.name


    def _gen_lambda(self, expr):
        # A lambda literal builds a closure value (Top-500 #101):
        # one fresh env per evaluation, holding the captures by
        # value (each gaining its own hold), plus the trampoline
        # pointer. With no captures the value is the plain
        # literal {trampoline, NULL} — no heap allocation at all.
        # The capture reads go through gen_expr(Var), so a
        # capture that is itself an outer lambda's capture reads
        # through the outer env, and a name shadowed at the
        # creation point reads the local.
        from .fntypes import (
            fn_closure_name,
            fn_env_free_name,
            fn_env_name,
            fn_lambda_name,
        )
        lid = self._lambda_ids[id(expr)]
        ft = expr.fn_type
        if not expr.captures:
            return f"({fn_closure_name(ft)}){{ {fn_lambda_name(lid)}, NULL }}"
        env_t = fn_env_name(lid)
        stmts = [f"{env_t} *__forge_env = ({env_t} *)malloc(sizeof({env_t}));",
                 "if (!__forge_env) forge_fail(\"out of memory\", FORGE_FAIL_OOM);",
                 "__forge_env->ref = 1;",
                 f"__forge_env->drop = {fn_env_free_name(lid)};"]
        for name, ct in (expr.captures or []):
            stmts.append(f"__forge_env->{name} = {self.gen_expr(A.Var(name, expr.line, expr.col))};")
            own = self.closure_own_code(f"__forge_env->{name}", ct)
            if own:
                stmts.append(own)
        stmts.append(f"({fn_closure_name(ft)}){{ {fn_lambda_name(lid)}, __forge_env }};")
        return "({ " + " ".join(stmts) + " })"


    def _gen_range_lit(self, expr):
        # A range is just its two endpoints; nothing is
        # materialized, so iteration and methods stay O(1).
        return (f"(ForgeRange){{ .start = {self.gen_expr(expr.start)}, "
                f".end = {self.gen_expr(expr.end)} }}")


    def _gen_tuple_lit(self, expr):
        from .fntypes import is_fn_type
        t = self.expr_type(expr)
        cname = self._c_type(t)
        elems = tuple_elems(t)
        parts = []
        for i, eexpr in enumerate(expr.elems):
            code = self.gen_expr(eexpr)
            et = elems[i]
            if self.expr_type(eexpr) == "never":
                code = self.never_wrap(code, et)
            if et == "str" and not self.is_fresh_str(eexpr):
                code = self.copy_str_code(code, eexpr)
            elif is_union_type(et):
                evt = self.expr_type(eexpr)
                if evt in union_members(et):
                    copy_str = evt == "str" and not self.is_fresh_str(eexpr)
                    code = self.union_wrap(code, evt, et, copy_str=copy_str)
                elif evt == et and not self.is_fresh_union(eexpr):
                    self.assign_counter += 1
                    n = self.assign_counter
                    copy = self.union_copy_stmt(f"__forge_arg{n}", et)
                    code = (f"({{{self._c_type(et)} __forge_arg{n} = {code}; "
                            f"{copy} __forge_arg{n};}})")
            elif self.is_enum_type(et):
                if self.expr_type(eexpr) == et and not self.is_fresh_enum(eexpr):
                    # Shared enum stored in a tuple: tuple gains
                    # an independent payload (leak follow-ups).
                    self.assign_counter += 1
                    n = self.assign_counter
                    copy = self.enum_copy_stmt(f"__forge_arg{n}", et)
                    code = (f"({{{self._c_type(et)} __forge_arg{n} = {code}; "
                            f"{copy} __forge_arg{n};}})")
            elif is_opaque_type(et):
                code = self.opaque_convert(code, self.expr_type(eexpr),
                                           et, eexpr)
            elif self.is_array_type(et) and not self.is_fresh_array(eexpr):
                self.assign_counter += 1
                n = self.assign_counter
                code = (f"({{{self._c_type(et)} __forge_arg{n} = {code}; "
                        f"forge_arr_inc(__forge_arg{n}.ref); __forge_arg{n};}})")
            elif self.is_struct_type(et) and not self.is_fresh_struct(eexpr):
                self.assign_counter += 1
                n = self.assign_counter
                own = self.struct_own_code(f"__forge_arg{n}", et)
                code = (f"({{{self._c_type(et)} __forge_arg{n} = {code}; "
                        f"{own} __forge_arg{n};}})")
            elif is_tuple_type(et) and not self.is_fresh_tuple(eexpr):
                self.assign_counter += 1
                n = self.assign_counter
                own = self.tuple_own_code(f"__forge_arg{n}", et)
                code = (f"({{{self._c_type(et)} __forge_arg{n} = {code}; "
                        f"{own} __forge_arg{n};}})")
            elif is_fn_type(et) and not self.is_fresh_fn(eexpr):
                # Shared closure stored in a tuple: tuple gains
                # an env reference (Top-500 #101).
                self.assign_counter += 1
                n = self.assign_counter
                code = (f"({{{self._c_type(et)} __forge_arg{n} = {code}; "
                        f"forge_closure_inc(__forge_arg{n}.env); __forge_arg{n};}})")
            parts.append(code)
        return f"({cname}){{ {', '.join(parts)} }}"


    def _gen_struct_lit(self, expr):
        from .fntypes import is_fn_type
        concrete = getattr(expr, "concrete_type", None) or expr.name
        cname = self._c_type(concrete)
        fields = self.structs.get(cname, self.structs.get(expr.name, {}))
        parts = []
        for fname, fexpr in expr.fields:
            code = self.gen_expr(fexpr)
            ft = fields.get(fname)
            if self.expr_type(fexpr) == "never" and ft:
                code = self.never_wrap(code, ft)
            if ft == "str" and not self.is_fresh_str(fexpr):
                code = self.copy_str_code(code, fexpr)
            elif ft and is_union_type(ft):
                fvt = self.expr_type(fexpr)
                if fvt in union_members(ft):
                    copy_str = fvt == "str" and not self.is_fresh_str(fexpr)
                    code = self.union_wrap(code, fvt, ft, copy_str=copy_str)
                elif fvt == ft and not self.is_fresh_union(fexpr):
                    # Shared union stored in a struct: struct
                    # gains an independent str payload, if any.
                    self.assign_counter += 1
                    n = self.assign_counter
                    copy = self.union_copy_stmt(f"__forge_arg{n}", ft)
                    code = (f"({{{self._c_type(ft)} __forge_arg{n} = {code}; "
                            f"{copy} __forge_arg{n};}})")
            elif ft and self.is_enum_type(ft):
                if self.expr_type(fexpr) == ft and not self.is_fresh_enum(fexpr):
                    # Shared enum stored in a struct: struct
                    # gains an independent payload (leak
                    # follow-ups).
                    self.assign_counter += 1
                    n = self.assign_counter
                    copy = self.enum_copy_stmt(f"__forge_arg{n}", ft)
                    code = (f"({{{self._c_type(ft)} __forge_arg{n} = {code}; "
                            f"{copy} __forge_arg{n};}})")
            elif ft and self.is_array_type(ft) and not self.is_fresh_array(fexpr):
                # Shared array stored in a struct: struct gains a reference.
                self.assign_counter += 1
                n = self.assign_counter
                code = (f"({{{self._c_type(ft)} __forge_arg{n} = {code}; "
                        f"forge_arr_inc(__forge_arg{n}.ref); __forge_arg{n};}})")
            elif ft and self.is_struct_type(ft) and not self.is_fresh_struct(fexpr):
                # Shared nested struct stored in a struct: gain independent fields.
                self.assign_counter += 1
                n = self.assign_counter
                own = self.struct_own_code(f"__forge_arg{n}", ft)
                code = (f"({{{self._c_type(ft)} __forge_arg{n} = {code}; "
                        f"{own} __forge_arg{n};}})")
            elif ft and is_tuple_type(ft) and not self.is_fresh_tuple(fexpr):
                # Shared tuple stored in a struct: gain independent elements.
                self.assign_counter += 1
                n = self.assign_counter
                own = self.tuple_own_code(f"__forge_arg{n}", ft)
                code = (f"({{{self._c_type(ft)} __forge_arg{n} = {code}; "
                        f"{own} __forge_arg{n};}})")
            elif ft and is_fn_type(ft) and not self.is_fresh_fn(fexpr):
                # Shared closure stored in a struct: struct gains
                # an env reference (Top-500 #101).
                self.assign_counter += 1
                n = self.assign_counter
                code = (f"({{{self._c_type(ft)} __forge_arg{n} = {code}; "
                        f"forge_closure_inc(__forge_arg{n}.env); __forge_arg{n};}})")
            parts.append(f".{fname} = {code}")
        compound = f"({cname}){{ {', '.join(parts)} }}"
        # Invariants v1: construction check. The literal is
        # bound to a temp, the clause evaluated on it with
        # forge_contract_ctx blame, then the temp is the
        # value (ownership transfers exactly as the bare
        # compound literal did). Proved sites and fast mode
        # emit the bare literal.
        sd = self.struct_invariants.get(expr.name)
        if sd is not None and self.mode == "safe" and \
                not getattr(expr, "_inv_proved", False):
            self.assign_counter += 1
            temp = f"__forge_inv{self.assign_counter}"
            from .contracts import invariant_msg
            msg = self.c_str_literal(invariant_msg(
                sd.name, sd.invariant,
                self._invariant_site(expr.line)))
            clause = self.contract_clause_code(
                sd.invariant, inv_base=temp,
                inv_fields={f for f, _t in sd.fields})
            blame = self.blame_value_lines(
                sd.invariant, inv_base=temp,
                inv_fields={f for f, _t in sd.fields},
                blame_types=dict(sd.fields))
            if blame:
                seq = " ".join(
                    [f"forge_blame_reset({msg});"] + blame
                    + ["forge_blame_done();"])
                return (f"({{ {cname} {temp} = {compound}; "
                        f"{seq} "
                        f"forge_contract_ctx = forge_blame_buf; "
                        f"if (!({clause})) {{ "
                        f"forge_fail(forge_blame_buf, "
                        f"FORGE_FAIL_CONTRACT); }} "
                        f"forge_contract_ctx = NULL; {temp}; }})")
            return (f"({{ {cname} {temp} = {compound}; "
                    f"forge_contract_ctx = {msg}; "
                    f"if (!({clause})) {{ forge_fail({msg}, "
                    f"FORGE_FAIL_CONTRACT); }} "
                    f"forge_contract_ctx = NULL; {temp}; }})")
        return compound


    def _gen_tuple_index(self, expr):
        base = self.gen_expr(expr.base)
        return f"({base})._{expr.index}"


    def _gen_field_access(self, expr):
        if self._is_fresh_storage(expr.base):
            # Fresh base storage: the base would leak — wrap
            # it (§3a), before the arr[i].field special case.
            return self._fieldaccess_fresh_wrap(expr)
        if (isinstance(expr.base, A.Index)
                and self.is_array_type(self.expr_type(expr.base.base))
                and self.is_struct_type(self.expr_type(expr.base))):
            # Direct field read from a struct-array element: no
            # full owned copy, so no leaked sibling fields.
            arr_t = self._c_type(self.expr_type(expr.base.base))
            arr = self.gen_expr(expr.base.base)
            idx = self.gen_expr(expr.base.index)
            if self._bounds_on_for(expr.base):
                fa_key = ("fa", arr, idx, expr.field)
                fa_pure = (not self._subtree_has_call(expr.base.base)
                           and not self._subtree_has_call(expr.base.index))
                if fa_pure and fa_key in self._check_cache:
                    return f"({arr}).data[{idx}].{expr.field}"
                tmp_a = f"__forge_fa{self.arr_counter}"
                tmp_i = f"__forge_fi{self.arr_counter}"
                self.arr_counter += 1
                if fa_pure:
                    self._check_cache[fa_key] = True
                return (f"({{ {arr_t} {tmp_a} = {arr}; long long {tmp_i} = {idx}; "
                        f"if ({tmp_i} < 0 || {tmp_i} >= {tmp_a}.len) "
                        f"forge_fail_oob_loc(\"array\", {tmp_i}, {tmp_a}.len{self.trap_loc_args(expr.base)}); "
                        f"{tmp_a}.data[{tmp_i}].{expr.field}; }})")
            return f"({arr}).data[{idx}].{expr.field}"
        base = self.gen_expr(expr.base)
        return f"({base}).{expr.field}"


    def _gen_array_lit(self, expr):
        from .fntypes import is_fn_type
        # Top-500 #106: a synthetic pack literal carries its
        # declared element type (the infer table never saw
        # it); a parsed literal uses the table as before.
        elem_type = getattr(expr, "elem_type", None)
        if elem_type is not None:
            arr_type = f"[{elem_type}]"
        else:
            arr_type = self.expr_type(expr)
        if arr_type in ("[?]", "int"):
            raise ForgeError("array literal needs a known element type "
                             "(annotate the variable or use non-empty literal)",
                             expr.line, expr.col)
        et = elem_of(arr_type)
        struct = self._c_type(arr_type)
        elem_c = self._c_type(et)
        tmp = f"__forge_arr{self.arr_counter}"
        self.arr_counter += 1
        n = len(expr.elems)
        parts = [f"{struct} {tmp}"]
        body = f"{tmp}.len = {n}; {tmp}.cap = {n}; {tmp}.ref = forge_arr_ref_new(); "
        body += f"{tmp}.data = " + (f"( {elem_c} *)malloc(sizeof({elem_c}) * {n})" if n else "NULL") + "; "
        for i, e in enumerate(expr.elems):
            code = self.gen_expr(e)
            if et == "str" and not self.is_fresh_str(e):
                code = self.copy_str_code(code, e)
            body += f"{tmp}.data[{i}] = {code}; "
            if self.is_struct_type(et) and not self.is_fresh_struct(e):
                # Shared struct element: gain independent fields
                # for the array's copy.
                own = self.struct_own_code(f"{tmp}.data[{i}]", et)
                if own:
                    body += f"{own} "
            elif self.is_array_type(et) and not self.is_fresh_array(e):
                # Shared array element: gain a reference for the
                # outer array's copy.
                body += f"forge_arr_inc({tmp}.data[{i}].ref); "
            elif is_fn_type(et) and not self.is_fresh_fn(e):
                # Shared closure element: gain an env reference
                # for the array's copy (Top-500 #101).
                body += f"forge_closure_inc({tmp}.data[{i}].env); "
        body += f"{tmp}"
        return "({" + " ".join(parts) + "; " + body + "; })"


    def _gen_index(self, expr):
        # PERF2: proof-covered scalar access through the hoisted
        # restrict data pointer.
        _ptr = self._hoist_index.get(id(expr))
        if _ptr is not None:
            return f"{_ptr}[{self.gen_expr(expr.index)}]"
        if self._is_fresh_base(expr.base):
            # Fresh base: the base would leak — wrap it (§3a),
            # before the str branch, the Fix-1 fast paths and
            # the _check_cache.
            return self._index_fresh_wrap(expr)
        idx_pure = (not self._subtree_has_call(expr.base)
                    and not self._subtree_has_call(expr.index))
        if self.expr_type(expr.base) == "str":
            return self._gen_index_str(expr, idx_pure)
        et = self.expr_type(expr)
        base = self.gen_expr(expr.base)
        idx = self.gen_expr(expr.index)
        # Fix 1 B1: a loop-proof-covered use takes the existing
        # fast-mode emission (no third emission path).
        if self._bounds_on_for(expr) and id(expr) in self._fix1_covered:
            if self.is_struct_type(et):
                fast = (f"forge_{self.struct_type_name(et)}_get_fast"
                        f"({base}, {idx})")
            else:
                fast = f"({base}).data[{idx}]"
            # Fix 1 B2: a straight-line R5 use carries its guard
            # with it (statement expression — see loopproof.py).
            ig = self._fix1_idx_guards.get(id(expr))
            if ig is not None:
                return f"({{ {self.guard_text(ig)} {fast}; }})"
            return fast
        if self.is_struct_type(et):
            if self._bounds_on_for(expr):
                key = ("arr", base, idx)
                if idx_pure and key in self._check_cache:
                    return f"forge_{self.struct_type_name(et)}_get_fast({base}, {idx})"
                if idx_pure:
                    self._check_cache[key] = True
                return f"forge_{self.struct_type_name(et)}_get_loc({base}, {idx}{self.trap_loc_args(expr)})"
            return f"forge_{self.struct_type_name(et)}_get_fast({base}, {idx})"
        from .fntypes import is_fn_type
        if self.is_array_type(et) or is_fn_type(et):
            # Array element or closure value ({fn, env}): safe mode
            # bounds-checks via temps (single evaluation); the caller
            # gains a reference when storing it.
            return self._gen_index_checked_bounds(expr, base, idx, idx_pure)
        if self._bounds_on and et not in GET_FN and not self.is_enum_type(et):
            # A contract/loop proof elides the bounds check,
            # not this rejection: tuple/enum/union/opaque
            # elements have no checked getter in safe mode.
            raise ForgeError(f"unsupported index element type {et}", expr.line, expr.col)
        if self._bounds_on_for(expr):
            key = ("arr", base, idx)
            if idx_pure and key in self._check_cache:
                return f"({base}).data[{idx}]"
            if idx_pure:
                self._check_cache[key] = True
            if et not in GET_FN:
                # Mirror the hosted Index handler
                # (selfhost_codegen.fg, "unsupported index element
                # type"): tuple/enum/union/opaque array elements
                # have no checked getter — fail cleanly instead
                # of a KeyError. Found by the own test's q2/q5
                # reject cases (23 Nov 2026).
                raise ForgeError(f"unsupported index element type {et}", expr.line, expr.col)
            return f"{GET_FN[et]}_loc({base}, {idx}{self.trap_loc_args(expr)})"
        return f"({base}).data[{idx}]"

    def _gen_index_str(self, expr, idx_pure):
        base = self.gen_expr(expr.base)
        idx = self.gen_expr(expr.index)
        if self._bounds_on_for(expr):
            key = ("str", base, idx)
            if idx_pure and key in self._check_cache:
                return f"forge_str_at_fast({base}, {idx})"
            if idx_pure:
                self._check_cache[key] = True
            if self._str_has_header(expr.base):
                return f"forge_str_at_loc_hdr({base}, {idx}{self.trap_loc_args(expr)})"
            return f"forge_str_at_loc({base}, {idx}{self.trap_loc_args(expr)})"
        return f"forge_str_at_fast({base}, {idx})"

    def _gen_index_checked_bounds(self, expr, base, idx, idx_pure):
        if self._bounds_on_for(expr):
            key = ("arr", base, idx)
            if idx_pure and key in self._check_cache:
                return f"({base}).data[{idx}]"
            arr_t = self._c_type(self.expr_type(expr.base))
            tmp_a = f"__forge_ia{self.arr_counter}"
            tmp_i = f"__forge_ii{self.arr_counter}"
            self.arr_counter += 1
            if idx_pure:
                self._check_cache[key] = True
            return (f"({{ {arr_t} {tmp_a} = {base}; long long {tmp_i} = {idx}; "
                    f"if ({tmp_i} < 0 || {tmp_i} >= {tmp_a}.len) "
                    f"forge_fail_oob_loc(\"array\", {tmp_i}, {tmp_a}.len{self.trap_loc_args(expr)}); "
                    f"{tmp_a}.data[{tmp_i}]; }})")
        return f"({base}).data[{idx}]"


    def _gen_cast(self, expr):
        code = self.gen_expr(expr.expr)
        if is_union_type(expr.target):
            inner_type = self.expr_type(expr.expr)
            copy_str = inner_type == "str" and not self.is_fresh_str(expr.expr)
            return self.union_wrap(code, inner_type, expr.target,
                                   copy_str=copy_str)
        inner_type = self.expr_type(expr.expr)
        if expr.target == "float":
            return f"(double)({code})"
        if is_int_type(inner_type) and is_int_type(expr.target) \
                and inner_type != expr.target:
            return self.int_cast_code(code, inner_type, expr.target)
        if inner_type == "float" and is_int_type(expr.target):
            return self.float_to_int_cast(code, expr.target)
        return f"(long long)({code})"


    def _gen_try(self, expr):
        n = self.try_counter
        self.try_counter += 1
        inner = self.gen_expr(expr.expr)
        inner_type = self.expr_type(expr.expr)
        ret_type = getattr(expr, "ret_type", None) or self.func_ret.get(self.current_fn, "void")
        c_inner = self._c_type(inner_type)
        c_ret = self._c_type(ret_type)
        temp = f"__forge_try{n}"
        if expr.kind == "Option":
            if ret_type == inner_type:
                early = f"return {temp};"
            else:
                y = ret_type[ret_type.find("<") + 1:ret_type.rfind(">")] if "<" in ret_type else "int"
                dummy = {"int": "0", "float": "0.0", "bool": "false", "str": 'forge_copy_str("")'}.get(y)
                if dummy is None:
                    raise ForgeError("? for Option with a non-scalar return value type is not supported yet")
                early = f"return ({c_ret}){{ .present = false, .value = {dummy} }};"
            return (f"({{ {c_inner} {temp} = {inner}; "
                    f"if (!{temp}.present) {{ {early} }} {temp}.value; }})")
        if expr.kind == "Result":
            if ret_type == inner_type:
                early = f"return {temp};"
            else:
                ret_args = ret_type[ret_type.find("<") + 1:ret_type.rfind(">")].split(",")
                y = ret_args[0].strip() if ret_args else "int"
                e = ret_args[1].strip() if len(ret_args) > 1 else "str"
                dummy = {"int": "0", "float": "0.0", "bool": "false", "str": 'forge_copy_str("")'}.get(y)
                if dummy is None:
                    raise ForgeError("? for Result with a non-scalar return value type is not supported yet")
                err_code = f"forge_copy_str({temp}.error)" if e == "str" else f"{temp}.error"
                early = f"return ({c_ret}){{ .ok = false, .value = {dummy}, .error = {err_code} }};"
            return (f"({{ {c_inner} {temp} = {inner}; "
                    f"if (!{temp}.ok) {{ {early} }} {temp}.value; }})")
        raise ForgeError("? expression was not checked as Option/Result")


    def _gen_unary_op(self, expr):
        # #109: struct neg desugars to the method call.
        resolved = getattr(expr, "resolved", None)
        if resolved:
            return self.gen_expr(A.Call(resolved, [expr.expr],
                                        expr.line, expr.col))
        if expr.op == "-" and self.expr_type(expr.expr) == "int" and self._overflow_on:
            code = self.gen_expr(expr.expr)
            # Fix 1 B3: a loop-proof plain unary minus (O1)
            # emits plain C.
            if id(expr) in self._fix1_plain:
                return f"(-{code})"
            iv = self._int_interval(expr.expr)
            if iv is not None and iv[0] > self.INT_MIN:
                return f"(-{code})"
            return f"forge_neg_loc({code}{self.trap_loc_args(expr)})"
        if expr.op == "-" and is_fixed_int(self.expr_type(expr.expr)) and self.mode == "safe":
            t = self.expr_type(expr.expr)
            code = self.gen_expr(expr.expr)
            ct = FIXED_C_TYPES[t]
            if t in ("i8", "i16", "i32"):
                tmp = self._fx_temp()
                lo, hi = fixed_range(t)
                return (f"({{long long {tmp} = -(long long)({code}); "
                        f"if ({tmp} < {lo} || {tmp} > {hi}) "
                        f"forge_fail_loc(\"integer overflow\", FORGE_FAIL_OVERFLOW{self.trap_loc_args(expr)}); ({ct})({tmp});}})")
            tmp = self._fx_temp()
            return (f"({{unsigned long long {tmp} = "
                    f"(unsigned long long)({code}); "
                    f"if ({tmp} != 0) forge_fail_loc(\"integer overflow\", FORGE_FAIL_OVERFLOW{self.trap_loc_args(expr)}); "
                    f"({ct})(0);}})")
        return f"({expr.op}{self.gen_expr(expr.expr)})"


    def _gen_bin_op(self, expr):
        # #109: struct operator desugars to the method call;
        # "!=" negates eq, ordering compares cmp against 0.
        resolved = getattr(expr, "resolved", None)
        if resolved:
            call = self.gen_expr(A.Call(
                resolved, [expr.left, expr.right],
                expr.line, expr.col))
            if expr.op == "!=":
                return f"(!{call})"
            if expr.op in ("<", "<=", ">", ">="):
                return f"({call} {expr.op} 0)"
            return call
        from .fntypes import is_fn_type
        if expr.op in ("==", "!=") and self.expr_type(expr.left) == "str":
            spec = self._str_index_cmp(expr)
            if spec is not None:
                return spec
        if expr.op in ("==", "!=") and is_fn_type(self.expr_type(expr.left)):
            return self._gen_bin_op_fn_eq(expr)
        left = self.gen_expr(expr.left)
        right = self.gen_expr(expr.right)
        str_res = self._gen_bin_op_str(expr, left, right)
        if str_res is not None:
            return str_res
        if self.expr_type(expr.left) == "int" and self.expr_type(expr.right) == "int":
            int_res = self._gen_bin_op_int(expr, left, right)
            if int_res is not None:
                return int_res
        lt_t = self.expr_type(expr.left)
        rt_t = self.expr_type(expr.right)
        ft = lt_t if is_fixed_int(lt_t) else (rt_t if is_fixed_int(rt_t) else None)
        if ft is not None:
            fixed_res = self._gen_bin_op_fixed(expr, left, right, ft)
            if fixed_res is not None:
                return fixed_res
        return f"({left} {expr.op} {right})"

    def _gen_bin_op_str(self, expr, left, right):
        if expr.op == "+" and self.expr_type(expr.left) == "str":
            return self._builtin_call(expr, ["forge_concat(", ", ", ")"],
                                      [left, right], [expr.left, expr.right])
        if expr.op in ("==", "!=") and self.expr_type(expr.left) == "str" \
                and self._str_has_header(expr.left) \
                and self._str_has_header(expr.right):
            # Both operands provably owned: header equality
            # (length, then last/first byte, then memcmp)
            # instead of strcmp's prefix rescan.
            return self._builtin_call(
                expr, ["(forge_str_eq_hdr(", ", ",
                       f") {'!=' if expr.op == '==' else '=='} 0)"],
                [left, right], [expr.left, expr.right])
        if expr.op in ("==", "!=", "<", "<=", ">", ">=") and self.expr_type(expr.left) == "str":
            return self._builtin_call(expr, ["(strcmp(", ", ", f") {expr.op} 0)"],
                                      [left, right], [expr.left, expr.right])
        return None

    def _gen_bin_op_fn_eq(self, expr):
        # Closure equality (Top-500 #101): same code pointer and env pointer.
        if self._is_simple_lvalue(expr.left) and self._is_simple_lvalue(expr.right):
            l = self.gen_expr(expr.left)
            r = self.gen_expr(expr.right)
            if expr.op == "==":
                return f"({l}.fn == {r}.fn && {l}.env == {r}.env)"
            return f"({l}.fn != {r}.fn || {l}.env != {r}.env)"
        self.assign_counter += 1
        n = self.assign_counter
        self.assign_counter += 1
        m = self.assign_counter
        lt = self._c_type(self.expr_type(expr.left))
        rt = self._c_type(self.expr_type(expr.right))
        l = self.gen_expr(expr.left)
        r = self.gen_expr(expr.right)
        if expr.op == "==":
            cmp = f"(__forge_fn{n}.fn == __forge_fn{m}.fn && __forge_fn{n}.env == __forge_fn{m}.env)"
        else:
            cmp = f"(__forge_fn{n}.fn != __forge_fn{m}.fn || __forge_fn{n}.env != __forge_fn{m}.env)"
        return (f"({{ {lt} __forge_fn{n} = {l}; {rt} __forge_fn{m} = {r}; {cmp}; }})")

    def _gen_bin_op_int(self, expr, left, right):
        if self.mode == "safe":
            if id(expr) in self._fix1_plain:
                return f"({left} {expr.op} {right})"
            if expr.op in ("+", "-", "*") and self.no_overflow_checks:
                return f"({left} {expr.op} {right})"
            checked = {"+": "forge_add_loc", "-": "forge_sub_loc",
                       "*": "forge_mul_loc", "/": "forge_div_loc",
                       "%": "forge_mod_loc"}
            if expr.op in checked:
                if getattr(expr, "_contract_proved", False):
                    return f"({left} {expr.op} {right})"
                if self._binop_safe(expr.op, expr.left, expr.right):
                    return f"({left} {expr.op} {right})"
                pure = (not self._subtree_has_call(expr.left)
                        and not self._subtree_has_call(expr.right))
                key = ("bin", expr.op, left, right)
                if pure and key in self._check_cache:
                    return f"({left} {expr.op} {right})"
                if pure:
                    self._check_cache[key] = True
                return f"{checked[expr.op]}({left}, {right}{self.trap_loc_args(expr)})"
        if expr.op == "<<":
            return f"((int64_t)((uint64_t)({left}) << ((uint64_t)({right}) & 63)))"
        if expr.op == ">>":
            return f"(({left}) >> (({right}) & 63))"
        return None

    def _gen_bin_op_fixed(self, expr, left, right, ft):
        if self.mode == "safe" and expr.op in ("+", "-", "*", "/", "%", "<<", ">>"):
            return self.fixed_checked_binop(expr.op, left, right, ft, expr)
        if expr.op in ("<<", ">>"):
            width = FIXED_WIDTHS[ft]
            mask = width - 1
            if expr.op == "<<":
                uct = {"i8": "uint8_t", "i16": "uint16_t", "i32": "uint32_t",
                       "u8": "uint8_t", "u16": "uint16_t", "u32": "uint32_t",
                       "u64": "uint64_t"}[ft]
                return f"(({FIXED_C_TYPES[ft]})(({uct})({left}) << (({right}) & {mask})))"
            return f"(({left}) >> (({right}) & {mask}))"
        return None


    def _gen_method_call(self, expr):
        from .traits import mangle
        # Direct fn-field call: emit as an indirect call
        # through the field access (the closure is read in
        # place for a simple-lvalue base, bound to a temp
        # otherwise, exactly like (b.f)(x) through a let).
        ft = getattr(expr, "fn_type", None)
        if ft:
            from .fntypes import fn_parts
            ind = A.IndirectCall(
                A.FieldAccess(expr.base, expr.method,
                              expr.line, expr.col),
                list(expr.args), expr.line, expr.col,
                fn_type=ft)
            # The synthetic nodes have no infer-map entry;
            # register their types for the indirect path's
            # return/closure-temp reads.
            self._types[id(ind)] = fn_parts(ft)[1]
            self._types[id(ind.callee)] = ft
            return self._gen_indirect_call(ind)
        struct_t = self.expr_type(expr.base)
        if struct_t == "range":
            return self._gen_range_method(expr)
        if is_opaque_type(struct_t):
            return self._gen_opaque_method_call(expr, struct_t)
        # Top-500 #108: the checker stamped the resolved
        # callee (real Struct__method or __qasida_ext__...);
        # extension receivers need not be structs.
        mangled = getattr(expr, "resolved", None)
        if not mangled:
            if struct_t not in self.structs:
                raise ForgeError("trait method call needs a struct "
                                 f"receiver, got {struct_t}",
                                 expr.line, expr.col)
            mangled = mangle(struct_t, expr.method)
        if mangled not in self.func_params:
            raise ForgeError(f"struct '{struct_t}' has no method "
                             f"'{expr.method}'", expr.line, expr.col)
        return self.gen_expr(A.Call(mangled, [expr.base] +
                                    list(expr.args),
                                    expr.line, expr.col))

    def _gen_range_method(self, expr):
        self.loop_counter += 1
        n = self.loop_counter
        recv = f"__forge_rng{n}"
        recv_code = self.gen_expr(expr.base)
        if expr.method == "start":
            return f"({{ ForgeRange {recv} = {recv_code}; {recv}.start; }})"
        if expr.method == "end":
            return f"({{ ForgeRange {recv} = {recv_code}; {recv}.end; }})"
        if expr.method == "contains":
            arg = self.gen_expr(expr.args[0])
            return (f"({{ ForgeRange {recv} = {recv_code}; "
                    f"long long __forge_x{n} = {arg}; "
                    f"({recv}.start <= __forge_x{n} && __forge_x{n} < {recv}.end); }})")
        if expr.method == "len":
            if self.mode == "safe":
                return (f"({{ ForgeRange {recv} = {recv_code}; long long __forge_l{n} = 0; "
                        f"if ({recv}.end > {recv}.start) {{ "
                        f"unsigned long long __forge_d{n} = (unsigned long long){recv}.end - (unsigned long long){recv}.start; "
                        f"if (__forge_d{n} > 9223372036854775807ULL) forge_fail_loc(\"integer overflow\", FORGE_FAIL_OVERFLOW{self.trap_loc_args(expr)}); "
                        f"__forge_l{n} = (long long)__forge_d{n}; }} __forge_l{n}; }})")
            return (f"({{ ForgeRange {recv} = {recv_code}; "
                    f"({recv}.end > {recv}.start ? (long long)((unsigned long long){recv}.end - (unsigned long long){recv}.start) : 0); }})")
        if expr.method == "sum":
            if self.mode == "safe":
                return (f"({{ ForgeRange {recv} = {recv_code}; __int128 __forge_s{n} = 0; "
                        f"if ({recv}.end > {recv}.start) {{ "
                        f"__int128 __forge_n{n} = (__int128)((unsigned long long){recv}.end - (unsigned long long){recv}.start); "
                        f"__forge_s{n} = __forge_n{n} * ((__int128){recv}.start + (__int128){recv}.end - 1) / 2; "
                        f"if (__forge_s{n} > 9223372036854775807 || __forge_s{n} < (-9223372036854775807 - 1)) forge_fail_loc(\"integer overflow\", FORGE_FAIL_OVERFLOW{self.trap_loc_args(expr)}); }} "
                        f"(long long)__forge_s{n}; }})")
            return (f"({{ ForgeRange {recv} = {recv_code}; "
                    f"({recv}.end > {recv}.start ? (long long)(((__int128)((unsigned long long){recv}.end - (unsigned long long){recv}.start)) * ((__int128){recv}.start + (__int128){recv}.end - 1) / 2) : 0); }})")
        raise ForgeError(f"range has no method '{expr.method}'",
                         expr.line, expr.col)

    def _gen_opaque_method_call(self, expr, struct_t):
        trait = opaque_trait(struct_t)
        impls = impls_for_trait(self.program, trait)
        sigs = {}
        for td in (getattr(self.program, "traits", None) or []):
            if td.name == trait:
                sigs = {m: (params, ret)
                        for (m, params, ret, _l, _c, _b, _h)
                        in td.methods}
        params, ret = sigs[expr.method]
        from .readonly import is_mut_param, mut_inner
        mut_idx = {i: mut_inner(pt)
                   for i, (_pn, pt) in enumerate(params)
                   if is_mut_param(pt)}
        return self._wrap_mut_temps(
            expr, params, mut_idx,
            lambda call_expr: self._gen_opaque_dispatch(
                call_expr, struct_t, params, ret, impls, mut_idx),
            ret)

    def _gen_opaque_dispatch(self, expr, struct_t, params, ret,
                             impls, mut_idx):
        from .traits import mangle
        arg_codes = []
        for i, (a, (_pn, pt)) in enumerate(
                zip(expr.args, params, strict=True)):
            if i in mut_idx:
                arg_codes.append(
                    self._mut_arg_code(a, mut_idx[i]))
                continue
            code = self.gen_expr(a)
            if pt == "str" and not self.is_fresh_str(a):
                code = self.copy_str_code(code, a)
            elif self.is_array_type(pt) and not self.is_fresh_array(a):
                self.assign_counter += 1
                n = self.assign_counter
                code = (f"({{{self._c_type(pt)} __forge_arg{n} = {code}; "
                        f"forge_arr_inc(__forge_arg{n}.ref); __forge_arg{n};}})")
            elif self.is_struct_type(pt) and not self.is_fresh_struct(a):
                self.assign_counter += 1
                n = self.assign_counter
                own = self.struct_own_code(f"__forge_arg{n}", pt)
                code = (f"({{{self._c_type(pt)} __forge_arg{n} = {code}; "
                        f"{own} __forge_arg{n};}})")
            arg_codes.append(code)
        self.loop_counter += 1
        n = self.loop_counter
        recv = f"__forge_recv{n}"
        cname = opaque_c_name(struct_t)
        base_code = self.gen_expr(expr.base)
        # Sequence the arguments left-to-right after the
        # receiver bind (see _arg_seq_needed); the receiver
        # itself already evaluates first, as a statement.
        binds, arg_codes = self._sequence_args(
            expr.args, [pt for _pn, pt in params], mut_idx,
            arg_codes)
        parts = [f"({{{cname} {recv} = {base_code};"]
        if ret != "void":
            parts.append(f"{self._c_type(ret)} __forge_mret{n};")
        if binds:
            parts.append(" ".join(binds))
        parts.append(f"switch ({recv}.tag) {{")
        for i, st in enumerate(impls):
            mangled = mangle(st, expr.method)
            own = self.struct_own_code(f"__forge_mrecv{n}_{i}", st)
            if own:
                recv_code = (f"({{{self._c_type(st)} __forge_mrecv{n}_{i} = "
                             f"{recv}.payload._{i}; {own} "
                             f"__forge_mrecv{n}_{i};}})")
            else:
                recv_code = f"{recv}.payload._{i}"
            call = f"{mangled}({recv_code}"
            if arg_codes:
                call += ", " + ", ".join(arg_codes)
            call += self._opaque_contract_suffix(mangled, expr)
            call += ")"
            parts.append(f"case {i}: {{")
            if ret != "void":
                parts.append(f"__forge_mret{n} = {call};")
            else:
                parts.append(f"{call};")
            parts.append("break; }")
        parts.append("}")
        if ret != "void":
            parts.append(f"__forge_mret{n};")
        parts.append("})")
        return " ".join(parts)

    def _opaque_contract_suffix(self, mangled, expr):
        site = self._contract_site_arg(
            A.Call(mangled, [expr.base] + list(expr.args), expr.line, expr.col))
        return f", {site}" if site is not None else ""


    def _gen_indirect_call(self, expr):
        # f(x) through a fn value (Top-500 #103, #101): the value
        # is a closure struct {fn, env}; the call goes through
        # .fn with .env first. The callee is bound to a temp
        # unless it is a plain variable or a field/index rooted
        # at one — any other form (a call result, an array
        # element) would be evaluated twice by the two field
        # reads. The temp is a plain struct copy: no env inc,
        # no free — it dies with the statement expression.
        self._check_cache = {}
        from .fntypes import fn_parts
        stamped = getattr(expr, "fn_type", None)
        params = ([("", pt) for pt in fn_parts(stamped)[0]]
                  if stamped is not None else [])
        arg_codes = self._call_arg_codes(expr, params)
        ret_type = self.expr_type(expr)
        if self._is_simple_lvalue(expr.callee):
            callee_code = self.gen_expr(expr.callee)
            binds, use = self._sequence_args(
                expr.args, [pt for _pn, pt in params], None,
                arg_codes)
            args = ", ".join(use)
            return self._wrap_sequenced_call(
                binds,
                f"{callee_code}.fn({callee_code}.env"
                f"{', ' if args else ''}{args})",
                ret_type)
        self.assign_counter += 1
        n = self.assign_counter
        ct = self._c_type(self.expr_type(expr.callee))
        callee_code = self.gen_expr(expr.callee)
        binds, use = self._sequence_args(
            expr.args, [pt for _pn, pt in params], None,
            arg_codes)
        args = ", ".join(use)
        call = (f"__forge_fn{n}.fn(__forge_fn{n}.env"
                f"{', ' if args else ''}{args})")
        if binds:
            # The callee temp binds first (leftmost), then the
            # sequenced arguments, then the call.
            bind_code = " ".join(binds)
            if ret_type == "void":
                return (f"({{ {ct} __forge_fn{n} = {callee_code}; "
                        f"{bind_code} {call}; }})")
            self.assign_counter += 1
            rn = self.assign_counter
            return (f"({{ {ct} __forge_fn{n} = {callee_code}; "
                    f"{bind_code} {self._c_type(ret_type)} "
                    f"__forge_seqres{rn} = {call}; "
                    f"__forge_seqres{rn}; }})")
        return (f"({{ {ct} __forge_fn{n} = {callee_code}; "
                f"{call}; }})")


    def _gen_call(self, expr):
        # Clear the duplicate-check cache: a user or runtime call may
        # mutate an array through aliasing or global state.
        self._check_cache = {}
        if expr.name == "old" and self._in_ensures:
            return self._gen_call_old(expr)
        handler = _CALL_BUILTIN_HANDLERS.get(expr.name)
        if handler is not None:
            return handler(self, expr)
        if expr.name in self._enum_variant_map():
            return self._gen_call_enum_variant(expr)
        return self._gen_call_user_fn(expr)

    def _gen_call_old(self, expr):
        # Old/new v1: read the entry snapshot temp.
        from .contracts import clause_text
        return self._old_temps[clause_text(expr.args[0])]


    def _gen_call_enum_variant(self, expr):
        enum_name, tag, payload_type = self._enum_variant_map()[expr.name]
        concrete = getattr(expr, "concrete_type", None) or self.expr_type(expr)
        info = self.enum_concrete_info(concrete)
        if info is None:
            raise ForgeError(f"enum construction '{expr.name}' has unknown concrete type {concrete}")
        _base, variant_info = info
        if payload_type is None and not any(p is not None for p in self.enum_templates[enum_name][1].values()):
            # Non-payload enum: bare constant, call syntax is sugar.
            return expr.name
        cname = self._c_type(concrete)
        if not expr.args:
            return f"({cname}){{ .tag = {tag} }}"
        arg_code = self.gen_expr(expr.args[0])
        # The constructed enum OWNS its payload (§2a): use
        # the CONCRETE payload type from variant_info — the
        # template type is a type parameter for generic enums.
        _vtag, cpt = variant_info.get(expr.name, (None, payload_type))
        if cpt is not None:
            arg_code = self._enum_payload_own(arg_code, expr.args[0], cpt)
        return f"({cname}){{ .tag = {tag}, .payload.payload_{expr.name} = {arg_code} }}"


    def _gen_call_user_fn(self, expr):
        params = self.func_params.get(expr.name)
        if params is None:
            from .fntypes import fn_parts
            stamped = getattr(expr, "fn_type", None)
            params = ([("", pt) for pt in fn_parts(stamped)[0]]
                      if stamped is not None else [])
            arg_codes = self._call_arg_codes(expr, params)
            callee = self._capture_code(expr.name) or expr.name
            binds, use = self._sequence_args(
                expr.args, [pt for _pn, pt in params], None,
                arg_codes)
            args = ", ".join(use)
            return self._wrap_sequenced_call(
                binds,
                f"{callee}.fn({callee}.env"
                f"{', ' if args else ''}{args})",
                self.expr_type(expr))
        filled = self._default_filled_call(expr, params)
        mut_idx = self.func_mut_idx.get(expr.name) or {}
        def make_code(call_expr):
            arg_codes = self._call_arg_codes(
                call_expr, params, mut_idx)
            site = self._contract_site_arg(expr)
            binds, use = self._sequence_args(
                call_expr.args, [pt for _pn, pt in params],
                mut_idx, arg_codes)
            if site is not None:
                use = use + [site]
            return self._wrap_sequenced_call(
                binds, f"{expr.name}({', '.join(use)})",
                self.func_ret.get(expr.name, "void"))
        return self._wrap_mut_temps(
            filled, params, mut_idx, make_code,
            self.func_ret.get(expr.name, "void"))


    def _gen_call_len(self, expr):
        _lname = self._hoist_len.get(id(expr))
        if _lname is not None:
            return _lname
        arg = expr.args[0]
        code = self.gen_expr(arg)
        if self.expr_type(arg) == "str":
            # Owned strings carry their length in the header:
            # O(1). Foreign values (literals, extern results)
            # keep strlen -- they have no header to read.
            if self._str_has_header(arg):
                if self.is_fresh_str(arg):
                    return self._builtin_call(expr, ["forge_str_len_hdr(", ")"],
                                              [code])
                return f"forge_str_len_hdr({code})"
            if self.is_fresh_str(arg):
                return self._builtin_call(expr, ["(long long)strlen(", ")"],
                                          [code])
            return f"(long long)strlen({code})"
        if self.is_fresh_array(arg):
            return self._builtin_call(expr, ["", ".len"], [code])
        return f"({code}).len"


    def _gen_call_range(self, expr):
        return f"forge_range({self.gen_expr(expr.args[0])})"


    def _gen_call_fill(self, expr):
        vt = self.expr_type(expr.args[1])
        fn = {"int": "forge_fill_int", "float": "forge_fill_float",
              "bool": "forge_fill_bool"}[vt]
        return f"{fn}({self.gen_expr(expr.args[0])}, {self.gen_expr(expr.args[1])})"


    def _gen_call_char_at(self, expr):
        # Zero allocation: the byte as an int. Safe mode traps
        # with location (header length for owned strings, strlen
        # for foreign ones); fast mode is unchecked, like s[i].
        # A fresh str arg is bound and freed by _builtin_call.
        a = self.gen_expr(expr.args[0])
        b = self.gen_expr(expr.args[1])
        if self._bounds_on_for(expr):
            fn = ("forge_char_at_loc_hdr" if self._str_has_header(expr.args[0])
                  else "forge_char_at_loc")
            return self._builtin_call(
                expr, [f"{fn}(", ", ", f"{self.trap_loc_args(expr)})"],
                [a, b], [expr.args[0], expr.args[1]])
        return self._builtin_call(expr, ["forge_char_at_fast(", ", ", ")"],
                                  [a, b], [expr.args[0], expr.args[1]])


    def _gen_call_clock_micros(self, expr):
        return "forge_clock_micros()"



    def _gen_call_concurrency(self, expr):
        # Runtime names are forge_<builtin> for every concurrency
        # builtin; arguments are plain ints.
        args = ", ".join(self.gen_expr(a) for a in expr.args)
        return f"forge_{expr.name}({args})"

    def _payload_free_code(self, var_code, t):
        """Free statements for an owned payload value (typed
        worker/channel v1 types: scalar, str, struct, array)."""
        if t == "str":
            return f"forge_free_str({var_code});"
        if self.is_array_type(t):
            return self.array_free_code(var_code, t)
        if self.is_struct_type(t):
            return self.struct_free_code(var_code, t)
        if self.is_enum_type(t):
            return self.enum_free_code(var_code, t) or ""
        from .tuples import is_tuple_type
        if is_tuple_type(t):
            return self.tuple_free_code(var_code, t)
        return ""

    def _gen_call_typed_concurrency(self, expr):
        # Typed workers/channels: the payload type is the
        # checker's concrete_type stamp; values cross threads
        # bytewise through runtime slots (ownership of heap
        # fields moves with the bytes). One assign-counter
        # temp per call, mirrored in the hosted codegen.
        name = expr.name
        if name.startswith("schan_"):
            if name in ("schan_send", "schan_try_send") \
                    and self.is_fresh_str(expr.args[1]):
                self.assign_counter += 1
                n = self.assign_counter
                h = self.gen_expr(expr.args[0])
                v = self.gen_expr(expr.args[1])
                return (f"({{ long long __forge_h{n} = {h}; "
                        f"char *__forge_s{n} = {v}; "
                        f"bool __forge_ok{n} = forge_{name}"
                        f"(__forge_h{n}, __forge_s{n}); "
                        f"forge_free_str(__forge_s{n}); "
                        f"__forge_ok{n}; }})")
            args = ", ".join(self.gen_expr(a) for a in expr.args)
            return f"forge_{name}({args})"
        # concrete_type is the call's return type (the infer
        # contract); the payload is its Worker/TChan/array
        # element, or the channel argument's element for the
        # bool/int-returning operations.
        if name in ("spawn_task", "tchan_new"):
            ret_t = getattr(expr, "concrete_type", None) or ""
            t = ret_t[ret_t.index("<") + 1:-1] \
                if "<" in ret_t else None
        elif name in ("join_task", "tchan_recv"):
            t = getattr(expr, "concrete_type", None)
        elif name == "tchan_try_recv":
            ret_t = getattr(expr, "concrete_type", None) or ""
            t = ret_t[1:-1] if ret_t.startswith("[") else None
        else:
            arg_t = self.expr_type(expr.args[0])
            t = arg_t[arg_t.index("<") + 1:-1] \
                if "<" in arg_t else None
        if not t:
            raise ForgeError(f"{name}() was not checked "
                             f"(missing payload type)",
                             expr.line, expr.col)
        ct = self._c_type(t)
        self.assign_counter += 1
        n = self.assign_counter
        if name == "spawn_task":
            callee = expr.args[0].name
            wct = self._c_type(f"Worker<{t}>")
            params = self.func_params.get(callee) or []
            if len(params) == 0 or (
                    len(params) == 1
                    and params[0][1] == "int"):
                arg = self.gen_expr(expr.args[1]) \
                    if len(expr.args) == 2 else "0"
                return (f"(({wct}){{forge_task_start("
                        f"forge_task_new(sizeof({ct})), "
                        f"forge_task_thread_{callee}, {arg})}})")
            # Typed/multi argument blob: owned copies move to
            # the worker, which frees them as its parameters.
            act = f"ForgeTaskArgs_{callee}"
            parts = [(
                f"{act} *__forge_b{n} = ({act} *)malloc"
                f"(sizeof({act})); "
                f"if (!__forge_b{n}) forge_fail"
                f'(\"out of memory\", FORGE_FAIL_OOM); '
                f"__forge_b{n}->handle = "
                f"forge_task_new(sizeof({ct})); ")]
            for i, ((_pn, pt), a) in enumerate(
                    zip(params, expr.args[1:], strict=True)):
                code = self._enum_payload_own(
                    self.gen_expr(a), a, pt)
                parts.append(
                    f"__forge_b{n}->a{i} = {code}; ")
            parts.append(
                f"(({wct}){{forge_task_start_blob("
                f"__forge_b{n}->handle, "
                f"forge_task_thread_{callee}, "
                f"__forge_b{n})}}); ")
            return "({ " + "".join(parts) + "})"

        if name == "join_task":
            h = self.gen_expr(expr.args[0])
            return (f"({{ long long __forge_h{n} = ({h}).handle; "
                    f"{ct} __forge_r{n}; "
                    f"forge_task_join(__forge_h{n}, &__forge_r{n}, "
                    f"sizeof({ct})); __forge_r{n}; }})")
        if name == "task_done":
            h = self.gen_expr(expr.args[0])
            return (f"({{ long long __forge_h{n} = ({h}).handle; "
                    f"forge_task_done(__forge_h{n}); }})")
        if name == "tchan_new":
            cap = self.gen_expr(expr.args[0])
            proto = self._enum_payload_own(
                self.gen_expr(expr.args[1]), expr.args[1], t)
            free = self._payload_free_code(f"__forge_p{n}", t)
            cct = self._c_type(f"TChan<{t}>")
            return (f"({{ long long __forge_cap{n} = {cap}; "
                    f"{ct} __forge_p{n} = {proto}; {free} "
                    f"({cct}){{forge_tchan_new(__forge_cap{n}, "
                    f"sizeof({ct}))}}; }})")
        if name in ("tchan_send", "tchan_try_send"):
            h = self.gen_expr(expr.args[0])
            v = self._enum_payload_own(
                self.gen_expr(expr.args[1]), expr.args[1], t)
            free = self._payload_free_code(f"__forge_v{n}", t)
            return (f"({{ long long __forge_h{n} = ({h}).handle; "
                    f"{ct} __forge_v{n} = {v}; "
                    f"bool __forge_ok{n} = forge_{name}"
                    f"(__forge_h{n}, &__forge_v{n}, sizeof({ct})); "
                    f"if (!__forge_ok{n}) {{ {free} }} "
                    f"__forge_ok{n}; }})")
        if name == "tchan_recv":
            h = self.gen_expr(expr.args[0])
            return (f"({{ long long __forge_h{n} = ({h}).handle; "
                    f"{ct} __forge_r{n}; "
                    f"forge_tchan_recv(__forge_h{n}, &__forge_r{n}, "
                    f"sizeof({ct})); __forge_r{n}; }})")
        if name == "tchan_try_recv":
            h = self.gen_expr(expr.args[0])
            act = self._c_type(f"[{t}]")
            return (f"({{ long long __forge_h{n} = ({h}).handle; "
                    f"{act} __forge_a{n} = {{NULL, 0, 0, "
                    f"forge_arr_ref_new()}}; {ct} __forge_v{n}; "
                    f"if (forge_tchan_try_recv(__forge_h{n}, "
                    f"&__forge_v{n}, sizeof({ct}))) {{ "
                    f"__forge_a{n}.data = ({ct} *)malloc"
                    f"(sizeof({ct})); __forge_a{n}.data[0] = "
                    f"__forge_v{n}; __forge_a{n}.len = 1; "
                    f"__forge_a{n}.cap = 1; }} __forge_a{n}; }})")
        if name in ("tchan_close", "tchan_len"):
            h = self.gen_expr(expr.args[0])
            return (f"({{ long long __forge_h{n} = ({h}).handle; "
                    f"forge_{name}(__forge_h{n}); }})")
        if name == "tchan_free":
            h = self.gen_expr(expr.args[0])
            free = self._payload_free_code(f"__forge_v{n}", t)
            return (f"({{ long long __forge_h{n} = ({h}).handle; "
                    f"bool __forge_ok{n} = "
                    f"forge_tchan_live(__forge_h{n}); "
                    f"if (__forge_ok{n}) {{ {ct} __forge_v{n}; "
                    f"while (forge_tchan_try_recv(__forge_h{n}, "
                    f"&__forge_v{n}, sizeof({ct}))) {{ {free} }} "
                    f"__forge_ok{n} = "
                    f"forge_tchan_free(__forge_h{n}); }} "
                    f"__forge_ok{n}; }})")
        raise ForgeError(f"unknown typed concurrency builtin {name}",
                         expr.line, expr.col)

    def _gen_call_panicked_tasks(self, expr):
        # Top-500 #44: total tasks that have panicked so far
        # (atomic read; the counter only grows).
        return "__atomic_load_n(&forge_panicked_total, __ATOMIC_SEQ_CST)"


    def _gen_call_last_errno(self, expr):
        # Top-500 #46: errno of the most recent failed write
        # (atomic read; 0 if no write has failed).
        return "__atomic_load_n(&forge_last_errno, __ATOMIC_SEQ_CST)"


    def _gen_call_sqrt(self, expr):
        return f"{expr.name}({self.gen_expr(expr.args[0])})"


    def _gen_call_pow(self, expr):
        return f"pow({self.gen_expr(expr.args[0])}, {self.gen_expr(expr.args[1])})"


    def _gen_call_abs(self, expr):
        return f"llabs({self.gen_expr(expr.args[0])})"


    def _gen_call_wrapping_add(self, expr):
        # Unsigned arithmetic wraps by definition; the cast
        # back reinterprets the bits as signed. This bypasses
        # the checked forge_add/sub/mul helpers on purpose:
        # wrapping is defined behaviour in both modes.
        op = {"wrapping_add": "+", "wrapping_sub": "-",
              "wrapping_mul": "*"}[expr.name]
        a = self.gen_expr(expr.args[0])
        b = self.gen_expr(expr.args[1])
        return (f"((long long)((unsigned long long)({a}) {op} "
                f"(unsigned long long)({b})))")


    def _gen_call_wrapping_neg(self, expr):
        a = self.gen_expr(expr.args[0])
        return f"((long long)(0ULL - (unsigned long long)({a})))"


    def _gen_call_file_exists(self, expr):
        return self._builtin_call(expr, ["forge_file_exists(", ")"],
                                  [self.gen_expr(expr.args[0])])


    def _gen_call_read_file(self, expr):
        return self._builtin_call(expr, ["forge_read_file(", ")"],
                                  [self.gen_expr(expr.args[0])])


    def _gen_call_getenv(self, expr):
        return self._builtin_call(expr, ["forge_getenv(", ")"],
                                  [self.gen_expr(expr.args[0])])


    def _gen_call_read_line(self, expr):
        return "forge_read_line()"


    def _gen_call_peek32(self, expr):
        return f"forge_peek32({self.gen_expr(expr.args[0])})"


    def _gen_call_poke32(self, expr):
        return (f"forge_poke32({self.gen_expr(expr.args[0])}, "
                f"{self.gen_expr(expr.args[1])})")


    def _gen_call_asm(self, expr):
        # Top-500 #81 (v1): freestanding-only inline assembly,
        # string literal only. The checker enforces the literal
        # and the freestanding gate; emit the text inside
        # __asm__ volatile — the pattern the syscall wrappers
        # use — with a "memory" clobber so the compiler cannot
        # move memory accesses across it (a fence must order).
        # The freestanding guard is re-checked here because the
        # hosted checker never re-checks generic template bodies
        # (pre-existing gap, same one that lets println through
        # in freestanding generic fns): without it, asm() inside
        # a generic fn would leak __asm__ volatile into hosted
        # output. In Python the checker rejects every path first,
        # so this is defense-in-depth; in hosted it is live.
        if not self.freestanding:
            raise ForgeError(
                "asm() is a freestanding-only builtin (not in hosted mode)",
                expr.line, expr.col)
        if not isinstance(expr.args[0], A.StrLit):
            raise ForgeError("asm() takes a string literal "
                             "(v1: no operands)",
                             expr.line, expr.col)
        return (f"__asm__ volatile ({self.c_str_literal(expr.args[0].value)}"
                f" ::: \"memory\")")


    def _gen_call_fence(self, expr):
        # Top-500 #83 (v1): single full memory barrier, allowed
        # everywhere. C11 atomic fence — gcc lowers it to
        # mfence where needed; same observable effect as the
        # __asm__ volatile "memory" clobber pattern. A compiler
        # builtin, not a libc call, so it works freestanding
        # too. The checker enforces zero arguments; this is
        # defense-in-depth (and live in hosted, which never
        # re-checks generic template bodies).
        if len(expr.args) != 0:
            raise ForgeError("fence() takes no arguments "
                             "(v1: single full barrier)",
                             expr.line, expr.col)
        return "__atomic_thread_fence(__ATOMIC_SEQ_CST)"


    def _gen_call_csr_read(self, expr):
        raise ForgeError(f"{expr.name}() needs RISC-V CSRs/ecall "
                         f"(big32 target only)",
                         expr.line, expr.col)


    def _gen_call_write_file(self, expr):
        a = self.gen_expr(expr.args[0])
        b = self.gen_expr(expr.args[1])
        return self._builtin_call(expr, ["forge_write_file(", ", ", ")"],
                                  [a, b])


    def _gen_call_read_bytes(self, expr):
        return self._builtin_call(expr, ["forge_read_bytes(", ")"],
                                  [self.gen_expr(expr.args[0])])


    def _gen_call_try_alloc(self, expr):
        # Top-500 #36: fallible allocation. A GNU statement
        # expression (the codebase's established pattern for
        # multi-statement builtins): evaluate n once, then
        # calloc for a zero-initialised [int]; NULL (or a bad
        # size) yields an Err Result instead of forge_fail.
        # The empty array in the Err path gets a fresh ref
        # (the forge_arr_ref_new() pattern from weak_upgrade);
        # the error str is a heap copy (forge_copy_str) so the
        # Result owns it and its free is safe. v1 limit: the
        # tiny bookkeeping mallocs (refcount, error copy) can
        # still forge_fail if the system is truly out of
        # memory; only the big calloc is fallible.
        self.assign_counter += 1
        n = self.assign_counter
        n_code = self.gen_expr(expr.args[0])
        rt = self._c_type("Result<[int], str>")
        empty = "(ForgeIntArray){NULL, 0, 0, forge_arr_ref_new()}"
        err = (f"({rt}){{ .ok = false, .value = {empty}, "
               f".error = forge_copy_str(\"%s\") }}")
        return (
            f"({{ {rt} __forge_tryalloc{n}; "
            f"long long __forge_n{n} = {n_code}; "
            f"if (__forge_n{n} < 0) {{ "
            f"__forge_tryalloc{n} = {err % 'bad size'}; }} "
            f"else if (__forge_n{n} == 0) {{ "
            f"__forge_tryalloc{n} = ({rt}){{ .ok = true, .value = {empty}, "
            f".error = forge_copy_str(\"\") }}; }} "
            f"else {{ "
            f"long long *__forge_data{n} = (long long *)calloc("
            f"(size_t)__forge_n{n}, sizeof(long long)); "
            f"if (!__forge_data{n}) {{ "
            f"__forge_tryalloc{n} = {err % 'out of memory'}; }} "
            f"else {{ ForgeIntArray __forge_arr{n}; "
            f"__forge_arr{n}.len = __forge_n{n}; "
            f"__forge_arr{n}.cap = __forge_n{n}; "
            f"__forge_arr{n}.data = __forge_data{n}; "
            f"__forge_arr{n}.ref = forge_arr_ref_new(); "
            f"__forge_tryalloc{n} = ({rt}){{ .ok = true, "
            f".value = __forge_arr{n}, "
            f".error = forge_copy_str(\"\") }}; }} }} "
            f"__forge_tryalloc{n}; }})"
        )


    def _gen_call_try_read_file(self, expr):
        # Top-500 #46: fallible read. Same GNU statement
        # expression shape as try_alloc (#36): fopen failure
        # (or a failed size query) yields Err(errno) instead
        # of the fatal forge_fail in forge_read_file; success
        # yields Ok with the file content as a fresh heap str.
        # errno is captured immediately, before any other
        # call can clobber it. v1 limit: the bookkeeping
        # mallocs can still forge_fail under true OOM (same
        # as try_alloc).
        self.assign_counter += 1
        n = self.assign_counter
        p_code = self.gen_expr(expr.args[0])
        rt = self._c_type("Result<str, int>")
        # Builtin-arg temp leak fix (§13): free a fresh path
        # buffer before yielding — the Result .value is an
        # independent buffer in every arm. A borrowed path
        # (variable / literal) is never freed here.
        pfree = (f"forge_free_str(__forge_p{n}); "
                 if self.is_fresh_str(expr.args[0]) else "")
        return (
            f"({{ {rt} __forge_tryread{n}; "
            f"const char *__forge_p{n} = {p_code}; "
            f"FILE *__forge_f{n} = fopen(__forge_p{n}, \"rb\"); "
            f"if (!__forge_f{n}) {{ "
            f"int __forge_e{n} = errno; "
            f"__forge_tryread{n} = ({rt}){{ .ok = false, .value = forge_copy_str(\"\"), .error = __forge_e{n} }}; }} "
            f"else {{ "
            f"fseek(__forge_f{n}, 0, SEEK_END); "
            f"long __forge_sz{n} = ftell(__forge_f{n}); "
            f"if (__forge_sz{n} < 0) {{ "
            f"int __forge_e{n} = errno; fclose(__forge_f{n}); "
            f"__forge_tryread{n} = ({rt}){{ .ok = false, .value = forge_copy_str(\"\"), .error = __forge_e{n} }}; }} "
            f"else {{ "
            f"fseek(__forge_f{n}, 0, SEEK_SET); "
            f"char *__forge_buf{n} = forge_str_new_cap(0, __forge_sz{n}); "
            f"size_t __forge_got{n} = fread(__forge_buf{n}, 1, (size_t)__forge_sz{n}, __forge_f{n}); "
            f"forge_str_set_len(__forge_buf{n}, (long long)__forge_got{n}); "
            f"fclose(__forge_f{n}); "
            f"__forge_tryread{n} = ({rt}){{ .ok = true, .value = __forge_buf{n}, .error = 0 }}; }} }} "
            f"{pfree}__forge_tryread{n}; }})"
        )


    def _gen_call_try_read_bytes(self, expr):
        # Top-500 #46: fallible byte read, same shape as
        # try_read_file but building a ForgeIntArray like
        # forge_read_bytes. fopen/size failure yields
        # Err(errno); success yields Ok with the bytes.
        # v1 limit: the bookkeeping mallocs can still
        # forge_fail under true OOM (same as try_alloc).
        self.assign_counter += 1
        n = self.assign_counter
        p_code = self.gen_expr(expr.args[0])
        rt = self._c_type("Result<[int], int>")
        # Builtin-arg temp leak fix (§13): free a fresh path
        # buffer before yielding — see try_read_file.
        pfree = (f"forge_free_str(__forge_p{n}); "
                 if self.is_fresh_str(expr.args[0]) else "")
        empty = "(ForgeIntArray){NULL, 0, 0, forge_arr_ref_new()}"
        return (
            f"({{ {rt} __forge_tryreadb{n}; "
            f"const char *__forge_p{n} = {p_code}; "
            f"FILE *__forge_f{n} = fopen(__forge_p{n}, \"rb\"); "
            f"if (!__forge_f{n}) {{ "
            f"int __forge_e{n} = errno; "
            f"__forge_tryreadb{n} = ({rt}){{ .ok = false, .value = {empty}, .error = __forge_e{n} }}; }} "
            f"else {{ "
            f"fseek(__forge_f{n}, 0, SEEK_END); "
            f"long __forge_sz{n} = ftell(__forge_f{n}); "
            f"if (__forge_sz{n} < 0) {{ "
            f"int __forge_e{n} = errno; fclose(__forge_f{n}); "
            f"__forge_tryreadb{n} = ({rt}){{ .ok = false, .value = {empty}, .error = __forge_e{n} }}; }} "
            f"else {{ "
            f"fseek(__forge_f{n}, 0, SEEK_SET); "
            f"ForgeIntArray __forge_arr{n}; "
            f"__forge_arr{n}.len = __forge_sz{n}; __forge_arr{n}.cap = __forge_sz{n}; "
            f"__forge_arr{n}.ref = forge_arr_ref_new(); "
            f"__forge_arr{n}.data = __forge_sz{n} ? (long long *)malloc(sizeof(long long) * (size_t)__forge_sz{n}) : NULL; "
            f"if (__forge_sz{n} && !__forge_arr{n}.data) {{ fclose(__forge_f{n}); forge_fail(\"out of memory\", FORGE_FAIL_OOM); }} "
            f"unsigned char *__forge_raw{n} = __forge_sz{n} ? (unsigned char *)malloc((size_t)__forge_sz{n}) : NULL; "
            f"if (__forge_sz{n} && !__forge_raw{n}) {{ fclose(__forge_f{n}); forge_fail(\"out of memory\", FORGE_FAIL_OOM); }} "
            f"size_t __forge_got{n} = __forge_sz{n} ? fread(__forge_raw{n}, 1, (size_t)__forge_sz{n}, __forge_f{n}) : 0; "
            f"fclose(__forge_f{n}); "
            f"for (long __forge_i{n} = 0; __forge_i{n} < (long)__forge_got{n}; __forge_i{n}++) __forge_arr{n}.data[__forge_i{n}] = __forge_raw{n}[__forge_i{n}]; "
            f"if (__forge_raw{n}) free(__forge_raw{n}); "
            f"__forge_tryreadb{n} = ({rt}){{ .ok = true, .value = __forge_arr{n}, .error = 0 }}; }} }} "
            f"{pfree}__forge_tryreadb{n}; }})"
        )


    def _gen_call_try_call(self, expr):
        # Top-500 #48: guarded call across a module boundary.
        # Same GNU statement expression shape as try_alloc:
        # push a handler, setjmp, call the foreign function,
        # pop the handler, wrap the value in Ok. When the
        # callee fail()s, the fail() lowering copies the
        # message into the handler slot and longjmps here;
        # the Err arm truncates the backtrace stack to the
        # depth recorded at push (so a later failure's trace
        # shows only its own frames) and wraps the message
        # in Err. The callee's fn type comes from the
        # checker's trycall_fn_type stamp; the inner call is
        # a synthetic IndirectCall through the bare fn name
        # (a fn value with a NULL env — the wrapper was
        # generated from the checker's is_fn_value stamp on
        # the original arg node). Arguments are evaluated
        # INSIDE the guarded region (after setjmp), so a
        # fail() during argument evaluation is caught too.
        # v1 limits: on the Err path the callee's owned
        # locals and any fresh argument temps leak (the
        # unwind never runs their frees), and defers in the
        # guarded call do not run — measured, not fixed.
        from .fntypes import fn_parts
        ft = getattr(expr, "trycall_fn_type", None)
        if ft is None:
            raise ForgeError("try_call() was not checked "
                             "(missing callee type)",
                             expr.line, expr.col)
        parts = fn_parts(ft)
        if parts is None:
            raise ForgeError("try_call() was not checked "
                             "(bad callee type)",
                             expr.line, expr.col)
        ret = parts[1]
        rt = self._c_type(getattr(expr, "concrete_type", None)
                    or f"Result<{ret}, str>")
        dummy = self._dummy_value(ret)
        self.assign_counter += 1
        n = self.assign_counter
        ind = A.IndirectCall(expr.args[0], list(expr.args[1:]),
                             expr.line, expr.col)
        ind.fn_type = ft
        call_code = self.gen_expr(ind)
        return (
            f"({{ {rt} __forge_trycall{n}; "
            f"ForgeHandler __forge_h{n}; "
            f"forge_handler_push(&__forge_h{n}); "
            f"if (setjmp(__forge_h{n}.jb) == 0) {{ "
            f"{self._c_type(ret)} __forge_v{n} = {call_code}; "
            f"forge_handler_pop(); "
            f"__forge_trycall{n} = ({rt}){{ .ok = true, .value = __forge_v{n}, .error = forge_copy_str(\"\") }}; }} "
            f"else {{ "
            f"forge_handler_pop(); "
            f"forge_handler_truncate_bt(&__forge_h{n}); "
            f"__forge_trycall{n} = ({rt}){{ .ok = false, .value = {dummy}, .error = __forge_h{n}.msg }}; "
            f"__forge_h{n}.msg = NULL; }} "
            f"__forge_trycall{n}; }})"
        )


    def _gen_call_mkdir(self, expr):
        # Top-500 #181 (filesystem slice): mkdir(path, 0755).
        return self._builtin_call(expr, ["forge_mkdir(", ")"],
                                  [self.gen_expr(expr.args[0])])


    def _gen_call_readdir(self, expr):
        # Top-500 #181 (filesystem slice): entry names,
        # excluding "." and "..", raw readdir order.
        return self._builtin_call(expr, ["forge_readdir(", ")"],
                                  [self.gen_expr(expr.args[0])])


    def _gen_call_try_readdir(self, expr):
        # Top-500 #181 (filesystem slice): fallible
        # readdir. Same GNU statement expression shape as
        # try_read_file (#46): opendir failure yields
        # Err(errno); success yields Ok with the names as
        # a fresh ForgeStrArray. v1 limit: the bookkeeping
        # mallocs can still forge_fail under true OOM.
        self.assign_counter += 1
        n = self.assign_counter
        p_code = self.gen_expr(expr.args[0])
        rt = self._c_type("Result<[str], int>")
        # Builtin-arg temp leak fix (§13): free a fresh path
        # buffer before yielding — see try_read_file.
        pfree = (f"forge_free_str(__forge_p{n}); "
                 if self.is_fresh_str(expr.args[0]) else "")
        empty = "(ForgeStrArray){NULL, 0, 0, forge_arr_ref_new()}"
        return (
            f"({{ {rt} __forge_tryrd{n}; "
            f"const char *__forge_p{n} = {p_code}; "
            f"DIR *__forge_d{n} = opendir(__forge_p{n}); "
            f"if (!__forge_d{n}) {{ "
            f"int __forge_e{n} = errno; "
            f"__forge_tryrd{n} = ({rt}){{ .ok = false, .value = {empty}, .error = __forge_e{n} }}; }} "
            f"else {{ "
            f"ForgeStrArray __forge_arr{n}; "
            f"__forge_arr{n}.len = 0; __forge_arr{n}.cap = 8; "
            f"__forge_arr{n}.ref = forge_arr_ref_new(); "
            f"__forge_arr{n}.data = (char **)malloc(sizeof(char *) * 8); "
            f"if (!__forge_arr{n}.data) {{ closedir(__forge_d{n}); forge_fail(\"out of memory\", FORGE_FAIL_OOM); }} "
            f"struct dirent *__forge_de{n}; "
            f"while ((__forge_de{n} = readdir(__forge_d{n})) != NULL) {{ "
            f"if (strcmp(__forge_de{n}->d_name, \".\") == 0 || strcmp(__forge_de{n}->d_name, \"..\") == 0) continue; "
            f"forge_str_push(&__forge_arr{n}, forge_copy_str(__forge_de{n}->d_name)); }} "
            f"closedir(__forge_d{n}); "
            f"__forge_tryrd{n} = ({rt}){{ .ok = true, .value = __forge_arr{n}, .error = 0 }}; }} "
            f"{pfree}__forge_tryrd{n}; }})"
        )


    def _gen_call_rename(self, expr):
        # Top-500 #187 (filesystem slice): rename(2).
        a = self.gen_expr(expr.args[0])
        b = self.gen_expr(expr.args[1])
        return self._builtin_call(expr, ["forge_rename(", ", ", ")"],
                                  [a, b])


    def _gen_call_symlink(self, expr):
        # Top-500 #188 (filesystem slice): symlink(2).
        a = self.gen_expr(expr.args[0])
        b = self.gen_expr(expr.args[1])
        return self._builtin_call(expr, ["forge_symlink(", ", ", ")"],
                                  [a, b])


    def _gen_call_readlink(self, expr):
        # Top-500 #188 (filesystem slice): target of a
        # symlink (fatal on failure, like read_file).
        return self._builtin_call(expr, ["forge_readlink(", ")"],
                                  [self.gen_expr(expr.args[0])])


    def _gen_call_try_readlink(self, expr):
        # Top-500 #188 (filesystem slice): fallible
        # readlink. Same GNU statement expression shape
        # as try_read_file (#46): lstat/readlink failure
        # yields Err(errno) captured immediately; success
        # yields Ok with the target as a fresh heap str.
        # v1 limit: the bookkeeping mallocs can still
        # forge_fail under true OOM.
        self.assign_counter += 1
        n = self.assign_counter
        p_code = self.gen_expr(expr.args[0])
        rt = self._c_type("Result<str, int>")
        # Builtin-arg temp leak fix (§13): free a fresh path
        # buffer before yielding — see try_read_file.
        pfree = (f"forge_free_str(__forge_p{n}); "
                 if self.is_fresh_str(expr.args[0]) else "")
        return (
            f"({{ {rt} __forge_tryrl{n}; "
            f"const char *__forge_p{n} = {p_code}; "
            f"struct stat __forge_st{n}; "
            f"if (lstat(__forge_p{n}, &__forge_st{n}) != 0) {{ "
            f"int __forge_e{n} = errno; "
            f"__forge_tryrl{n} = ({rt}){{ .ok = false, .value = forge_copy_str(\"\"), .error = __forge_e{n} }}; }} "
            f"else {{ "
            f"long long __forge_cap{n} = __forge_st{n}.st_size > 0 ? (long long)__forge_st{n}.st_size + 1 : 4096; "
            f"char *__forge_buf{n} = forge_str_new_cap(0, __forge_cap{n} - 1); "
            f"long long __forge_n{n} = (long long)readlink(__forge_p{n}, __forge_buf{n}, (size_t)__forge_cap{n} - 1); "
            f"if (__forge_n{n} < 0) {{ int __forge_e{n} = errno; forge_free_str(__forge_buf{n}); "
            f"__forge_tryrl{n} = ({rt}){{ .ok = false, .value = forge_copy_str(\"\"), .error = __forge_e{n} }}; }} "
            f"else {{ forge_str_set_len(__forge_buf{n}, __forge_n{n}); "
            f"__forge_tryrl{n} = ({rt}){{ .ok = true, .value = __forge_buf{n}, .error = 0 }}; }} }} "
            f"{pfree}__forge_tryrl{n}; }})"
        )


    def _gen_call_chmod(self, expr):
        # Top-500 #189 (filesystem slice): chmod(2).
        a = self.gen_expr(expr.args[0])
        b = self.gen_expr(expr.args[1])
        return self._builtin_call(expr, ["forge_chmod(", ", ", ")"],
                                  [a, b])


    def _gen_call_chown(self, expr):
        # Top-500 #189 (filesystem slice): chown(2).
        a = self.gen_expr(expr.args[0])
        b = self.gen_expr(expr.args[1])
        c = self.gen_expr(expr.args[2])
        return self._builtin_call(expr, ["forge_chown(", ", ", ", ", ")"],
                                  [a, b, c])


    def _gen_call_stat_mode(self, expr):
        # Top-500 #189 (filesystem slice): st_mode, -1 on
        # failure (errno via last_errno()).
        return self._builtin_call(expr, ["forge_stat_mode(", ")"],
                                  [self.gen_expr(expr.args[0])])


    def _gen_call_stat_uid(self, expr):
        # Top-500 #189 (filesystem slice): st_uid, -1 on
        # failure (errno via last_errno()).
        return self._builtin_call(expr, ["forge_stat_uid(", ")"],
                                  [self.gen_expr(expr.args[0])])


    def _gen_call_stat_gid(self, expr):
        # Top-500 #189 (filesystem slice): st_gid, -1 on
        # failure (errno via last_errno()).
        return self._builtin_call(expr, ["forge_stat_gid(", ")"],
                                  [self.gen_expr(expr.args[0])])


    def _gen_call_is_dir(self, expr):
        # Top-500 #190 (filesystem slice): stat + S_ISDIR.
        return self._builtin_call(expr, ["forge_is_dir(", ")"],
                                  [self.gen_expr(expr.args[0])])


    def _gen_call_str_compare(self, expr):
        # Filesystem slice FS-X1: strcmp — the
        # string-ordering primitive. Cast to long long:
        # Qasida int is long long, strcmp returns int.
        # Perf slice (31 Dec 2026): a 1-byte literal on either
        # side lowers to forge_str_cmp_char, whose answer is
        # decided by the first two bytes (byte-difference
        # semantics identical to strcmp, empty string and NUL
        # literal included); the literal-first form negates,
        # which is exact for byte differences. The literal
        # arg slot is skipped in _builtin_call (no code, no
        # fresh-free); the other side keeps its fresh handling.
        def lit1(node):
            return (isinstance(node, A.StrLit)
                    and node.value != "\x00"
                    and len(node.value.encode("utf-8")) == 1)

        if lit1(expr.args[1]):
            a = self.gen_expr(expr.args[0])
            lit = self.c_str_literal(expr.args[1].value)
            return self._builtin_call(
                expr, ["forge_str_cmp_char(", f", {lit}[0])", ""],
                [a, ""], skip=(1,))
        if lit1(expr.args[0]):
            b = self.gen_expr(expr.args[1])
            lit = self.c_str_literal(expr.args[0].value)
            return self._builtin_call(
                expr, ["(-forge_str_cmp_char(", "", f", {lit}[0]))"],
                ["", b], skip=(0,))
        a = self.gen_expr(expr.args[0])
        b = self.gen_expr(expr.args[1])
        return self._builtin_call(expr, ["(long long)strcmp(", ", ", ")"],
                                  [a, b])


    def _gen_call_write_bytes(self, expr):
        # Ownership (audit fix): forge_write_bytes FREES
        # its array parameter (batch 25), but builtin
        # callers transfer nothing — so a variable
        # argument lost its hold (UAF, audit probes P1/P2).
        # Follow the ordinary function-parameter rule:
        # non-fresh array arguments arrive with an extra
        # hold the helper frees; fresh arguments arrive
        # as-is and are freed. The path stays borrowed,
        # like every other str parameter — except a FRESH
        # path is bound and freed by _builtin_call (§13);
        # the array data is consumed by the helper and
        # must NOT go through it.
        path_code = self.gen_expr(expr.args[0])
        data = expr.args[1]
        data_code = self.gen_expr(data)
        if not self.is_fresh_array(data):
            self.assign_counter += 1
            n = self.assign_counter
            data_code = (f"({{{self._c_type(self.expr_type(data))} __forge_arg{n} = {data_code}; "
                         f"forge_arr_inc(__forge_arg{n}.ref); __forge_arg{n};}})")
        return self._builtin_call(expr, ["forge_write_bytes(", ", ", ")"],
                                  [path_code, data_code], skip=(1,))


    def _gen_call_args(self, expr):
        return "forge_args_global"


    def _gen_call_parse_float(self, expr):
        return self._builtin_call(
            expr, ["forge_parse_float_loc(", f"{self.trap_loc_args(expr)})"],
                                  [self.gen_expr(expr.args[0])])


    def _gen_call_parse_int(self, expr):
        return self._builtin_call(
            expr, ["forge_parse_int_loc(", f"{self.trap_loc_args(expr)})"],
                                  [self.gen_expr(expr.args[0])])


    def _gen_call_run_command(self, expr):
        return self._builtin_call(expr, ["forge_run_command(", ")"],
                                  [self.gen_expr(expr.args[0])])


    def _gen_call_run_command_argv(self, expr):
        a = self.gen_expr(expr.args[0])
        b = self.gen_expr(expr.args[1])
        return self._builtin_call(expr, ["forge_run_command_argv(", ", ", ")"],
                                  [a, b])


    def _gen_call_split(self, expr):
        a = self.gen_expr(expr.args[0])
        b = self.gen_expr(expr.args[1])
        return self._builtin_call(expr, ["forge_split(", ", ", ")"],
                                  [a, b])


    def _gen_call_join(self, expr):
        a = self.gen_expr(expr.args[0])
        b = self.gen_expr(expr.args[1])
        return self._builtin_call(expr, ["forge_join(", ", ", ")"],
                                  [a, b])


    def _gen_call_substr(self, expr):
        a = self.gen_expr(expr.args[0])
        b = self.gen_expr(expr.args[1])
        c = self.gen_expr(expr.args[2])
        return self._builtin_call(expr, ["forge_substr(", ", ", ", ", ")"],
                                  [a, b, c])


    def _gen_call_trim(self, expr):
        return self._builtin_call(expr, ["forge_trim(", ")"],
                                  [self.gen_expr(expr.args[0])])


    def _gen_call_starts_with(self, expr):
        a = self.gen_expr(expr.args[0])
        b = self.gen_expr(expr.args[1])
        return self._builtin_call(expr, ["forge_starts_with(", ", ", ")"],
                                  [a, b])


    def _gen_call_ends_with(self, expr):
        a = self.gen_expr(expr.args[0])
        b = self.gen_expr(expr.args[1])
        return self._builtin_call(expr, ["forge_ends_with(", ", ", ")"],
                                  [a, b])


    def _gen_call_http_get(self, expr):
        return self._builtin_call(expr, ["forge_http_get(", ")"],
                                  [self.gen_expr(expr.args[0])])


    def _gen_call_http_listen(self, expr):
        return f"forge_http_listen({self.gen_expr(expr.args[0])})"


    def _gen_call_http_accept(self, expr):
        return f"forge_http_accept({self.gen_expr(expr.args[0])})"


    def _gen_call_http_read_request(self, expr):
        return f"forge_http_read_request({self.gen_expr(expr.args[0])})"


    def _gen_call_http_respond(self, expr):
        a = self.gen_expr(expr.args[0])
        b = self.gen_expr(expr.args[1])
        return self._builtin_call(expr, ["forge_http_respond(", ", ", ")"],
                                  [a, b])


    def _gen_call_http_respond_status(self, expr):
        a = self.gen_expr(expr.args[0])
        b = self.gen_expr(expr.args[1])
        c = self.gen_expr(expr.args[2])
        return self._builtin_call(expr, ["forge_http_respond_status(", ", ", ", ", ")"],
                                  [a, b, c])


    def _gen_call_http_close(self, expr):
        return f"forge_http_close({self.gen_expr(expr.args[0])})"


    def _gen_call_alloc_count(self, expr):
        return ("__atomic_load_n(&forge_str_allocs, __ATOMIC_RELAXED)"
                if expr.name == "alloc_count"
                else "__atomic_load_n(&forge_str_frees, __ATOMIC_RELAXED)")


    def _gen_call_arr_alloc_count(self, expr):
        return ("__atomic_load_n(&forge_arr_allocs, __ATOMIC_RELAXED)"
                if expr.name == "arr_alloc_count"
                else "__atomic_load_n(&forge_arr_frees, __ATOMIC_RELAXED)")


    def _gen_call_refcount(self, expr):
        # Read the array's holder count WITHOUT gaining a
        # holder: the temp is a plain copy of the array
        # struct, never inc'd, so the observed count is
        # exactly the program's own. A FRESH array temp is
        # the sole hold, so it is freed after the read
        # (§13); a shared temp is a borrowed view and is
        # never freed.
        self.assign_counter += 1
        n = self.assign_counter
        at = self.expr_type(expr.args[0])
        code = self.gen_expr(expr.args[0])
        if self.is_fresh_array(expr.args[0]):
            self.assign_counter += 1
            m = self.assign_counter
            return (f"({{ {self._c_type(at)} __forge_arg{n} = {code}; "
                    f"long long __forge_res{m} = __forge_arg{n}.ref ? *__forge_arg{n}.ref : 0; "
                    f"{self.array_free_code(f'__forge_arg{n}', at)} __forge_res{m}; }})")
        return (f"({{{self._c_type(at)} __forge_arg{n} = {code}; "
                f"__forge_arg{n}.ref ? *__forge_arg{n}.ref : 0;}})")


    def _gen_call_move(self, expr):
        # Transfer, not copy: the freshness helpers make
        # the receiving Let/Assign/Call-arg/Return sites
        # skip their inc too, so the hold arrives exactly
        # once. A straight-line move forgets the source
        # at compile time; a conditional move (checker
        # annotation) sets a runtime flag instead — the
        # branch or loop may not run, so only the flag
        # can tell scope-end frees whether the hold
        # already left. A second conditional move fails
        # at runtime instead of transferring a freed
        # buffer a second time. A field move records
        # its path so struct frees skip that field.
        arg = expr.args[0]
        if isinstance(arg, A.FieldAccess):
            path = self._field_path(arg)
            if path is not None:
                self.moved_fields.add(path)
            return self.gen_expr(arg)
        if getattr(expr, "in_conditional", False):
            flag = self.moved_flag(arg.name)
            return (f"({{ if ({flag}) forge_fail(\"use of moved value "
                    f"'{arg.name}'\", FORGE_FAIL_OTHER); {flag} = 1; "
                    f"{self.gen_expr(arg)}; }})")
        self.owned_forget(arg.name)
        return self.gen_expr(arg)


    def _gen_call_mmap_open(self, expr):
        return self._builtin_call(expr, ["forge_mmap_open(", ")"],
                                  [self.gen_expr(expr.args[0])])


    def _gen_call_mmap_get(self, expr):
        return f"forge_mmap_get({self.gen_expr(expr.args[0])}, {self.gen_expr(expr.args[1])})"


    def _gen_call_mmap_set(self, expr):
        return f"forge_mmap_set({self.gen_expr(expr.args[0])}, {self.gen_expr(expr.args[1])}, {self.gen_expr(expr.args[2])})"


    def _gen_call_mmap_close(self, expr):
        return f"forge_mmap_close({self.gen_expr(expr.args[0])})"


    def _gen_call_mmap_grow(self, expr):
        return f"forge_mmap_grow({self.gen_expr(expr.args[0])}, {self.gen_expr(expr.args[1])})"


    def _gen_call_mmap_get32(self, expr):
        return f"forge_mmap_get32({self.gen_expr(expr.args[0])}, {self.gen_expr(expr.args[1])})"


    def _gen_call_mmap_set32(self, expr):
        return f"forge_mmap_set32({self.gen_expr(expr.args[0])}, {self.gen_expr(expr.args[1])}, {self.gen_expr(expr.args[2])})"


    def _gen_call_weak_new(self, expr):
        # Register without gaining a holder: the weak
        # must not keep the array alive. A FRESH array
        # temp is the sole hold, so it is freed after
        # registering (§13) — forge_int_array_free marks
        # the weak dead first, so the weak is correctly
        # dead rather than spuriously alive. A shared
        # temp is a borrowed view and is never freed.
        self.assign_counter += 1
        n = self.assign_counter
        code = self.gen_expr(expr.args[0])
        if self.is_fresh_array(expr.args[0]):
            self.assign_counter += 1
            m = self.assign_counter
            return (f"({{ ForgeIntArray __forge_arg{n} = {code}; "
                    f"long long __forge_res{m} = forge_weak_register(__forge_arg{n}); "
                    f"forge_int_array_free(__forge_arg{n}); __forge_res{m}; }})")
        return (f"({{ForgeIntArray __forge_arg{n} = {code}; "
                f"forge_weak_register(__forge_arg{n});}})")


    def _gen_call_weak_upgrade(self, expr):
        # (alive, array): alive fills the array with an
        # inc (a genuine strong hold for the caller);
        # dead fills an empty array the caller ignores.
        self.assign_counter += 1
        n = self.assign_counter
        self.assign_counter += 1
        m = self.assign_counter
        id_code = self.gen_expr(expr.args[0])
        return (f"({{long long __forge_arg{n} = {id_code}; "
                f"ForgeTuple_bool_Arr_int __forge_arg{m}; "
                f"__forge_arg{m}._0 = forge_weak_get(__forge_arg{n}, &__forge_arg{m}._1); "
                f"if (!__forge_arg{m}._0) {{ __forge_arg{m}._1 = (ForgeIntArray){{NULL, 0, 0, forge_arr_ref_new()}}; }} "
                f"__forge_arg{m};}})")


    def _gen_call_parallel_dot(self, expr):
        a = self.gen_expr(expr.args[0])
        b = self.gen_expr(expr.args[1])
        return self._builtin_call(expr, ["forge_parallel_dot(", ", ", ")"],
                                  [a, b])


    def _gen_call_parallel_matmul(self, expr):
        a = self.gen_expr(expr.args[0])
        b = self.gen_expr(expr.args[1])
        c = self.gen_expr(expr.args[2])
        return self._builtin_call(expr, ["forge_parallel_matmul(", ", ", ", ", ")"],
                                  [a, b, c])



_EXPR_HANDLERS = {
    A.IntLit: CodegenExprMixin._gen_int_lit,
    A.FloatLit: CodegenExprMixin._gen_float_lit,
    A.StrLit: CodegenExprMixin._gen_str_lit,
    A.BoolLit: CodegenExprMixin._gen_bool_lit,
    A.Var: CodegenExprMixin._gen_var,
    A.Lambda: CodegenExprMixin._gen_lambda,
    A.RangeLit: CodegenExprMixin._gen_range_lit,
    A.TupleLit: CodegenExprMixin._gen_tuple_lit,
    A.StructLit: CodegenExprMixin._gen_struct_lit,
    A.TupleIndex: CodegenExprMixin._gen_tuple_index,
    A.FieldAccess: CodegenExprMixin._gen_field_access,
    A.ArrayLit: CodegenExprMixin._gen_array_lit,
    A.Index: CodegenExprMixin._gen_index,
    A.Cast: CodegenExprMixin._gen_cast,
    A.Try: CodegenExprMixin._gen_try,
    A.UnaryOp: CodegenExprMixin._gen_unary_op,
    A.BinOp: CodegenExprMixin._gen_bin_op,
    A.MethodCall: CodegenExprMixin._gen_method_call,
    A.IndirectCall: CodegenExprMixin._gen_indirect_call,
    A.Call: CodegenExprMixin._gen_call,
}

_CALL_BUILTIN_HANDLERS = {
    "len": CodegenExprMixin._gen_call_len,
    "range": CodegenExprMixin._gen_call_range,
    "fill": CodegenExprMixin._gen_call_fill,
    "char_at": CodegenExprMixin._gen_call_char_at,
    "clock_micros": CodegenExprMixin._gen_call_clock_micros,
    "panicked_tasks": CodegenExprMixin._gen_call_panicked_tasks,
    "atomic_new": CodegenExprMixin._gen_call_concurrency,
    "atomic_load": CodegenExprMixin._gen_call_concurrency,
    "atomic_store": CodegenExprMixin._gen_call_concurrency,
    "atomic_fetch_add": CodegenExprMixin._gen_call_concurrency,
    "atomic_cas": CodegenExprMixin._gen_call_concurrency,
    "atomic_free": CodegenExprMixin._gen_call_concurrency,
    "chan_new": CodegenExprMixin._gen_call_concurrency,
    "chan_send": CodegenExprMixin._gen_call_concurrency,
    "chan_try_send": CodegenExprMixin._gen_call_concurrency,
    "chan_recv": CodegenExprMixin._gen_call_concurrency,
    "chan_try_recv": CodegenExprMixin._gen_call_concurrency,
    "chan_close": CodegenExprMixin._gen_call_concurrency,
    "chan_len": CodegenExprMixin._gen_call_concurrency,
    "chan_free": CodegenExprMixin._gen_call_concurrency,
    "det_gate_begin": CodegenExprMixin._gen_call_concurrency,
    "det_yield": CodegenExprMixin._gen_call_concurrency,
    "det_gate_end": CodegenExprMixin._gen_call_concurrency,
    "tchan_free": CodegenExprMixin._gen_call_typed_concurrency,
    "tchan_len": CodegenExprMixin._gen_call_typed_concurrency,
    "tchan_close": CodegenExprMixin._gen_call_typed_concurrency,
    "tchan_try_recv": CodegenExprMixin._gen_call_typed_concurrency,
    "tchan_recv": CodegenExprMixin._gen_call_typed_concurrency,
    "tchan_try_send": CodegenExprMixin._gen_call_typed_concurrency,
    "tchan_send": CodegenExprMixin._gen_call_typed_concurrency,
    "tchan_new": CodegenExprMixin._gen_call_typed_concurrency,
    "schan_free": CodegenExprMixin._gen_call_typed_concurrency,
    "schan_len": CodegenExprMixin._gen_call_typed_concurrency,
    "schan_close": CodegenExprMixin._gen_call_typed_concurrency,
    "schan_try_recv": CodegenExprMixin._gen_call_typed_concurrency,
    "schan_recv": CodegenExprMixin._gen_call_typed_concurrency,
    "schan_try_send": CodegenExprMixin._gen_call_typed_concurrency,
    "schan_send": CodegenExprMixin._gen_call_typed_concurrency,
    "schan_new": CodegenExprMixin._gen_call_typed_concurrency,
    "task_done": CodegenExprMixin._gen_call_typed_concurrency,
    "join_task": CodegenExprMixin._gen_call_typed_concurrency,
    "spawn_task": CodegenExprMixin._gen_call_typed_concurrency,
    "last_errno": CodegenExprMixin._gen_call_last_errno,
    "sqrt": CodegenExprMixin._gen_call_sqrt,
    "exp": CodegenExprMixin._gen_call_sqrt,
    "log": CodegenExprMixin._gen_call_sqrt,
    "sin": CodegenExprMixin._gen_call_sqrt,
    "cos": CodegenExprMixin._gen_call_sqrt,
    "tan": CodegenExprMixin._gen_call_sqrt,
    "pow": CodegenExprMixin._gen_call_pow,
    "abs": CodegenExprMixin._gen_call_abs,
    "wrapping_add": CodegenExprMixin._gen_call_wrapping_add,
    "wrapping_sub": CodegenExprMixin._gen_call_wrapping_add,
    "wrapping_mul": CodegenExprMixin._gen_call_wrapping_add,
    "wrapping_neg": CodegenExprMixin._gen_call_wrapping_neg,
    "file_exists": CodegenExprMixin._gen_call_file_exists,
    "read_file": CodegenExprMixin._gen_call_read_file,
    "getenv": CodegenExprMixin._gen_call_getenv,
    "read_line": CodegenExprMixin._gen_call_read_line,
    "peek32": CodegenExprMixin._gen_call_peek32,
    "poke32": CodegenExprMixin._gen_call_poke32,
    "asm": CodegenExprMixin._gen_call_asm,
    "fence": CodegenExprMixin._gen_call_fence,
    "csr_read": CodegenExprMixin._gen_call_csr_read,
    "csr_write": CodegenExprMixin._gen_call_csr_read,
    "csr_set": CodegenExprMixin._gen_call_csr_read,
    "csr_clear": CodegenExprMixin._gen_call_csr_read,
    "ecall": CodegenExprMixin._gen_call_csr_read,
    "ecall3": CodegenExprMixin._gen_call_csr_read,
    "sbi_call": CodegenExprMixin._gen_call_csr_read,
    "sbi_last_value": CodegenExprMixin._gen_call_csr_read,
    "write_file": CodegenExprMixin._gen_call_write_file,
    "read_bytes": CodegenExprMixin._gen_call_read_bytes,
    "try_alloc": CodegenExprMixin._gen_call_try_alloc,
    "try_read_file": CodegenExprMixin._gen_call_try_read_file,
    "try_read_bytes": CodegenExprMixin._gen_call_try_read_bytes,
    "try_call": CodegenExprMixin._gen_call_try_call,
    "mkdir": CodegenExprMixin._gen_call_mkdir,
    "readdir": CodegenExprMixin._gen_call_readdir,
    "try_readdir": CodegenExprMixin._gen_call_try_readdir,
    "rename": CodegenExprMixin._gen_call_rename,
    "symlink": CodegenExprMixin._gen_call_symlink,
    "readlink": CodegenExprMixin._gen_call_readlink,
    "try_readlink": CodegenExprMixin._gen_call_try_readlink,
    "chmod": CodegenExprMixin._gen_call_chmod,
    "chown": CodegenExprMixin._gen_call_chown,
    "stat_mode": CodegenExprMixin._gen_call_stat_mode,
    "stat_uid": CodegenExprMixin._gen_call_stat_uid,
    "stat_gid": CodegenExprMixin._gen_call_stat_gid,
    "is_dir": CodegenExprMixin._gen_call_is_dir,
    "str_compare": CodegenExprMixin._gen_call_str_compare,
    "write_bytes": CodegenExprMixin._gen_call_write_bytes,
    "args": CodegenExprMixin._gen_call_args,
    "parse_float": CodegenExprMixin._gen_call_parse_float,
    "parse_int": CodegenExprMixin._gen_call_parse_int,
    "run_command": CodegenExprMixin._gen_call_run_command,
    "run_command_argv": CodegenExprMixin._gen_call_run_command_argv,
    "split": CodegenExprMixin._gen_call_split,
    "join": CodegenExprMixin._gen_call_join,
    "substr": CodegenExprMixin._gen_call_substr,
    "trim": CodegenExprMixin._gen_call_trim,
    "starts_with": CodegenExprMixin._gen_call_starts_with,
    "ends_with": CodegenExprMixin._gen_call_ends_with,
    "http_get": CodegenExprMixin._gen_call_http_get,
    "http_listen": CodegenExprMixin._gen_call_http_listen,
    "http_accept": CodegenExprMixin._gen_call_http_accept,
    "http_read_request": CodegenExprMixin._gen_call_http_read_request,
    "http_respond": CodegenExprMixin._gen_call_http_respond,
    "http_respond_status": CodegenExprMixin._gen_call_http_respond_status,
    "http_close": CodegenExprMixin._gen_call_http_close,
    "alloc_count": CodegenExprMixin._gen_call_alloc_count,
    "free_count": CodegenExprMixin._gen_call_alloc_count,
    "arr_alloc_count": CodegenExprMixin._gen_call_arr_alloc_count,
    "arr_free_count": CodegenExprMixin._gen_call_arr_alloc_count,
    "refcount": CodegenExprMixin._gen_call_refcount,
    "move": CodegenExprMixin._gen_call_move,
    "mmap_open": CodegenExprMixin._gen_call_mmap_open,
    "mmap_get": CodegenExprMixin._gen_call_mmap_get,
    "mmap_set": CodegenExprMixin._gen_call_mmap_set,
    "mmap_close": CodegenExprMixin._gen_call_mmap_close,
    "mmap_grow": CodegenExprMixin._gen_call_mmap_grow,
    "mmap_get32": CodegenExprMixin._gen_call_mmap_get32,
    "mmap_set32": CodegenExprMixin._gen_call_mmap_set32,
    "weak_new": CodegenExprMixin._gen_call_weak_new,
    "weak_upgrade": CodegenExprMixin._gen_call_weak_upgrade,
    "parallel_dot": CodegenExprMixin._gen_call_parallel_dot,
    "parallel_matmul": CodegenExprMixin._gen_call_parallel_matmul,
}
