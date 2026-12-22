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
            # Freestanding v1 has no allocator: strings and arrays
            # have no values, so any program that builds one fails
            # here with a clear error, never with a C or link error.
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
        if isinstance(expr, A.IntLit):
            return f"{expr.value}LL"
        if isinstance(expr, A.FloatLit):
            return repr(float(expr.value))
        if isinstance(expr, A.StrLit):
            return self.c_str_literal(expr.value)
        if isinstance(expr, A.BoolLit):
            return "true" if expr.value else "false"
        if isinstance(expr, A.Var):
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
            return expr.name
        if isinstance(expr, A.Lambda):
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
        if isinstance(expr, A.RangeLit):
            # A range is just its two endpoints; nothing is
            # materialized, so iteration and methods stay O(1).
            return (f"(ForgeRange){{ .start = {self.gen_expr(expr.start)}, "
                    f".end = {self.gen_expr(expr.end)} }}")
        if isinstance(expr, A.TupleLit):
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
                    code = f"forge_copy_str({code})"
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
        if isinstance(expr, A.StructLit):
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
                    code = f"forge_copy_str({code})"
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
        if isinstance(expr, A.TupleIndex):
            base = self.gen_expr(expr.base)
            return f"({base})._{expr.index}"
        if isinstance(expr, A.FieldAccess):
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
                            f"forge_fail(\"array index out of bounds\", FORGE_FAIL_BOUNDS); "
                            f"{tmp_a}.data[{tmp_i}].{expr.field}; }})")
                return f"({arr}).data[{idx}].{expr.field}"
            base = self.gen_expr(expr.base)
            return f"({base}).{expr.field}"
        if isinstance(expr, A.ArrayLit):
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
                    code = f"forge_copy_str({code})"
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
        if isinstance(expr, A.Index):
            if self._is_fresh_base(expr.base):
                # Fresh base: the base would leak — wrap it (§3a),
                # before the str branch, the Fix-1 fast paths and
                # the _check_cache.
                return self._index_fresh_wrap(expr)
            idx_pure = (not self._subtree_has_call(expr.base)
                        and not self._subtree_has_call(expr.index))
            if self.expr_type(expr.base) == "str":
                base = self.gen_expr(expr.base)
                idx = self.gen_expr(expr.index)
                if self._bounds_on_for(expr):
                    key = ("str", base, idx)
                    if idx_pure and key in self._check_cache:
                        return f"forge_str_at_fast({base}, {idx})"
                    if idx_pure:
                        self._check_cache[key] = True
                    return f"forge_str_at({base}, {idx})"
                return f"forge_str_at_fast({base}, {idx})"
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
                    return f"({{ {ig} {fast}; }})"
                return fast
            if self.is_struct_type(et):
                if self._bounds_on_for(expr):
                    key = ("arr", base, idx)
                    if idx_pure and key in self._check_cache:
                        return f"forge_{self.struct_type_name(et)}_get_fast({base}, {idx})"
                    if idx_pure:
                        self._check_cache[key] = True
                    return f"forge_{self.struct_type_name(et)}_get({base}, {idx})"
                return f"forge_{self.struct_type_name(et)}_get_fast({base}, {idx})"
            if self.is_array_type(et):
                # Array element: a shared refcounted value. Safe mode
                # bounds-checks via temps (single evaluation); the
                # caller gains a reference when storing it.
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
                            f"forge_fail(\"array index out of bounds\", FORGE_FAIL_BOUNDS); "
                            f"{tmp_a}.data[{tmp_i}]; }})")
                return f"({base}).data[{idx}]"
            from .fntypes import is_fn_type
            if is_fn_type(et):
                # A closure value is a struct {fn, env}: direct data
                # access with the same bounds check as the array
                # branch (Top-500 #101). GET_FN has no entry for fn
                # types; the caller gains an env reference when
                # storing it.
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
                            f"forge_fail(\"array index out of bounds\", FORGE_FAIL_BOUNDS); "
                            f"{tmp_a}.data[{tmp_i}]; }})")
                return f"({base}).data[{idx}]"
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
                return f"{GET_FN[et]}({base}, {idx})"
            return f"({base}).data[{idx}]"
        if isinstance(expr, A.Cast):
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
        if isinstance(expr, A.Try):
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
        if isinstance(expr, A.UnaryOp):
            if expr.op == "-" and self.expr_type(expr.expr) == "int" and self._overflow_on:
                code = self.gen_expr(expr.expr)
                # Fix 1 B3: a loop-proof plain unary minus (O1)
                # emits plain C.
                if id(expr) in self._fix1_plain:
                    return f"(-{code})"
                iv = self._int_interval(expr.expr)
                if iv is not None and iv[0] > self.INT_MIN:
                    return f"(-{code})"
                return f"forge_neg({code})"
            if expr.op == "-" and is_fixed_int(self.expr_type(expr.expr)) and self.mode == "safe":
                t = self.expr_type(expr.expr)
                code = self.gen_expr(expr.expr)
                ct = FIXED_C_TYPES[t]
                if t in ("i8", "i16", "i32"):
                    tmp = self._fx_temp()
                    lo, hi = fixed_range(t)
                    return (f"({{long long {tmp} = -(long long)({code}); "
                            f"if ({tmp} < {lo} || {tmp} > {hi}) "
                            f"forge_fail(\"integer overflow\", FORGE_FAIL_OVERFLOW); ({ct})({tmp});}})")
                tmp = self._fx_temp()
                return (f"({{unsigned long long {tmp} = "
                        f"(unsigned long long)({code}); "
                        f"if ({tmp} != 0) forge_fail(\"integer overflow\", FORGE_FAIL_OVERFLOW); "
                        f"({ct})(0);}})")
            return f"({expr.op}{self.gen_expr(expr.expr)})"
        if isinstance(expr, A.BinOp):
            from .fntypes import is_fn_type
            if expr.op in ("==", "!=") and self.expr_type(expr.left) == "str":
                spec = self._str_index_cmp(expr)
                if spec is not None:
                    return spec
            if expr.op in ("==", "!=") and is_fn_type(self.expr_type(expr.left)):
                # Closure equality (Top-500 #101): same code pointer
                # and same env pointer. Each side is bound to a temp
                # unless both are simple lvalues, so a call result is
                # not evaluated twice by the two field reads. Note !=
                # is the OR of the field inequalities, not the AND.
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
            left = self.gen_expr(expr.left)
            right = self.gen_expr(expr.right)
            if expr.op == "+" and self.expr_type(expr.left) == "str":
                # §13.8 nested BinOp temp: a fresh str operand (an
                # inner BinOp, a call result) is owned once by the
                # concat — bind/free it via _builtin_call, exactly
                # as for builtin args. No fresh operand → plain
                # forge_concat, byte-identical.
                return self._builtin_call(expr, ["forge_concat(", ", ", ")"],
                                          [left, right], [expr.left, expr.right])
            if expr.op in ("==", "!=", "<", "<=", ">", ">=") and self.expr_type(expr.left) == "str":
                return self._builtin_call(expr, ["(strcmp(", ", ", f") {expr.op} 0)"],
                                          [left, right], [expr.left, expr.right])
            if self.expr_type(expr.left) == "int" and self.expr_type(expr.right) == "int":
                if self.mode == "safe":
                    # Fix 1 B2: a loop-proof plain BinOp (R2 '%',
                    # R3 '*' and '+') emits plain C.
                    if id(expr) in self._fix1_plain:
                        return f"({left} {expr.op} {right})"
                    # Fix 1 B0: with --no-overflow-checks, +,-,*
                    # emit plain C; /,% keep forge_div/forge_mod
                    # (div-by-zero + INT_MIN/-1 live in the helper).
                    if expr.op in ("+", "-", "*") and self.no_overflow_checks:
                        return f"({left} {expr.op} {right})"
                    checked = {"+": "forge_add", "-": "forge_sub", "*": "forge_mul",
                               "/": "forge_div", "%": "forge_mod"}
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
                        return f"{checked[expr.op]}({left}, {right})"
                # Bitwise shifts have defined two's-complement semantics:
                # << wraps through uint64, >> is arithmetic, and the
                # count is masked to 0..63 so all backends agree
                # (WASM masks to 64, big32 masks to 32 — see the
                # freestanding docs for the cross-backend note).
                if expr.op == "<<":
                    return f"((int64_t)((uint64_t)({left}) << ((uint64_t)({right}) & 63)))"
                if expr.op == ">>":
                    return f"(({left}) >> (({right}) & 63))"
            lt_t = self.expr_type(expr.left)
            rt_t = self.expr_type(expr.right)
            ft = lt_t if is_fixed_int(lt_t) else (rt_t if is_fixed_int(rt_t) else None)
            if ft is not None:
                if self.mode == "safe" and expr.op in ("+", "-", "*", "/", "%", "<<", ">>"):
                    return self.fixed_checked_binop(expr.op, left, right, ft)
                if expr.op in ("<<", ">>"):
                    # Fast mode: shifts mask the count to the width,
                    # like int shifts mask to 0..63.
                    width = FIXED_WIDTHS[ft]
                    mask = width - 1
                    if expr.op == "<<":
                        uct = {"i8": "uint8_t", "i16": "uint16_t", "i32": "uint32_t",
                               "u8": "uint8_t", "u16": "uint16_t", "u32": "uint32_t",
                               "u64": "uint64_t"}[ft]
                        return f"(({FIXED_C_TYPES[ft]})(({uct})({left}) << (({right}) & {mask})))"
                    return f"(({left}) >> (({right}) & {mask}))"
            return f"({left} {expr.op} {right})"
        if isinstance(expr, A.MethodCall):
            # Opaque receiver: dispatch on the tag. The receiver is
            # evaluated once into a temp; each case calls the
            # implementing struct's mangled method with the payload.
            # Arguments are converted once, as for ordinary calls
            # (string arguments copied, shared arrays referenced,
            # shared structs owned), and used by every case.
            from .traits import mangle
            struct_t = self.expr_type(expr.base)
            if struct_t == "range":
                # Built-in range methods. The receiver is evaluated
                # once into a temp; len and sum use unsigned
                # arithmetic so the full int64 span cannot overflow
                # the difference, and fail in safe mode when the
                # result itself does not fit in int.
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
                                f"if (__forge_d{n} > 9223372036854775807ULL) forge_fail(\"integer overflow\", FORGE_FAIL_OVERFLOW); "
                                f"__forge_l{n} = (long long)__forge_d{n}; }} __forge_l{n}; }})")
                    return (f"({{ ForgeRange {recv} = {recv_code}; "
                            f"({recv}.end > {recv}.start ? (long long)((unsigned long long){recv}.end - (unsigned long long){recv}.start) : 0); }})")
                if expr.method == "sum":
                    # Arithmetic series: n * (first + last) / 2, in
                    # __int128 so the intermediate is exact for
                    # every int64 span; the result is checked
                    # against int64 in safe mode.
                    if self.mode == "safe":
                        return (f"({{ ForgeRange {recv} = {recv_code}; __int128 __forge_s{n} = 0; "
                                f"if ({recv}.end > {recv}.start) {{ "
                                f"__int128 __forge_n{n} = (__int128)((unsigned long long){recv}.end - (unsigned long long){recv}.start); "
                                f"__forge_s{n} = __forge_n{n} * ((__int128){recv}.start + (__int128){recv}.end - 1) / 2; "
                                f"if (__forge_s{n} > 9223372036854775807 || __forge_s{n} < (-9223372036854775807 - 1)) forge_fail(\"integer overflow\", FORGE_FAIL_OVERFLOW); }} "
                                f"(long long)__forge_s{n}; }})")
                    return (f"({{ ForgeRange {recv} = {recv_code}; "
                            f"({recv}.end > {recv}.start ? (long long)(((__int128)((unsigned long long){recv}.end - (unsigned long long){recv}.start)) * ((__int128){recv}.start + (__int128){recv}.end - 1) / 2) : 0); }})")
                raise ForgeError(f"range has no method '{expr.method}'",
                                 expr.line, expr.col)
            if is_opaque_type(struct_t):
                trait = opaque_trait(struct_t)
                impls = impls_for_trait(self.program, trait)
                sigs = {}
                for td in (getattr(self.program, "traits", None) or []):
                    if td.name == trait:
                        sigs = {m: (params, ret)
                                for (m, params, ret, _l, _c) in td.methods}
                params, ret = sigs[expr.method]
                arg_codes = []
                for a, (_pn, pt) in zip(expr.args, params, strict=True):
                    code = self.gen_expr(a)
                    if pt == "str" and not self.is_fresh_str(a):
                        code = f"forge_copy_str({code})"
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
                parts = [f"({{{cname} {recv} = {self.gen_expr(expr.base)};"]
                if ret != "void":
                    parts.append(f"{self._c_type(ret)} __forge_mret{n};")
                parts.append(f"switch ({recv}.tag) {{")
                for i, st in enumerate(impls):
                    mangled = mangle(st, expr.method)
                    # The callee frees its receiver parameter on
                    # return, so it must get an independently owned
                    # copy of the payload, never the caller's own.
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
            # Static dispatch: receiver type -> mangled function,
            # receiver passed as the first argument. Delegating to
            # the ordinary Call path keeps struct ownership handling.
            from .traits import mangle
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
        if isinstance(expr, A.IndirectCall):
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
            args = ", ".join(arg_codes)
            if self._is_simple_lvalue(expr.callee):
                callee_code = self.gen_expr(expr.callee)
                return f"{callee_code}.fn({callee_code}.env{', ' if args else ''}{args})"
            self.assign_counter += 1
            n = self.assign_counter
            ct = self._c_type(self.expr_type(expr.callee))
            return (f"({{ {ct} __forge_fn{n} = {self.gen_expr(expr.callee)}; "
                    f"__forge_fn{n}.fn(__forge_fn{n}.env{', ' if args else ''}{args}); }})")
        if isinstance(expr, A.Call):
            # A call may mutate shared state (an array passed to it
            # can be written through its parameter), so it ends any
            # duplicate-check run inside this expression.
            self._check_cache = {}
            if expr.name == "old" and self._in_ensures:
                # Old/new v1: read the entry snapshot temp.
                from .contracts import clause_text
                return self._old_temps[clause_text(expr.args[0])]
            if expr.name == "len":
                arg = expr.args[0]
                code = self.gen_expr(arg)
                if self.expr_type(arg) == "str":
                    if self.is_fresh_str(arg):
                        return self._builtin_call(expr, ["(long long)strlen(", ")"],
                                                  [code])
                    return f"strlen({code})"
                if self.is_fresh_array(arg):
                    return self._builtin_call(expr, ["", ".len"], [code])
                return f"({code}).len"
            if expr.name == "range":
                return f"forge_range({self.gen_expr(expr.args[0])})"
            if expr.name == "clock_micros":
                return "forge_clock_micros()"
            if expr.name == "panicked_tasks":
                # Top-500 #44: total tasks that have panicked so far
                # (atomic read; the counter only grows).
                return "__atomic_load_n(&forge_panicked_total, __ATOMIC_SEQ_CST)"
            if expr.name == "last_errno":
                # Top-500 #46: errno of the most recent failed write
                # (atomic read; 0 if no write has failed).
                return "__atomic_load_n(&forge_last_errno, __ATOMIC_SEQ_CST)"
            if expr.name in ("sqrt", "exp", "log", "sin", "cos", "tan"):
                return f"{expr.name}({self.gen_expr(expr.args[0])})"
            if expr.name == "pow":
                return f"pow({self.gen_expr(expr.args[0])}, {self.gen_expr(expr.args[1])})"
            if expr.name == "abs":
                return f"llabs({self.gen_expr(expr.args[0])})"
            if expr.name in ("wrapping_add", "wrapping_sub", "wrapping_mul"):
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
            if expr.name == "wrapping_neg":
                a = self.gen_expr(expr.args[0])
                return f"((long long)(0ULL - (unsigned long long)({a})))"
            if expr.name == "file_exists":
                return self._builtin_call(expr, ["forge_file_exists(", ")"],
                                          [self.gen_expr(expr.args[0])])
            if expr.name == "read_file":
                return self._builtin_call(expr, ["forge_read_file(", ")"],
                                          [self.gen_expr(expr.args[0])])
            if expr.name == "read_line":
                return "forge_read_line()"
            if expr.name == "peek32":
                return f"forge_peek32({self.gen_expr(expr.args[0])})"
            if expr.name == "poke32":
                return (f"forge_poke32({self.gen_expr(expr.args[0])}, "
                        f"{self.gen_expr(expr.args[1])})")
            if expr.name == "asm":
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
            if expr.name == "fence":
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
            if expr.name in ("csr_read", "csr_write", "csr_set", "csr_clear", "ecall", "ecall3"):
                raise ForgeError(f"{expr.name}() needs RISC-V CSRs/ecall "
                                 f"(big32 target only)",
                                 expr.line, expr.col)
            if expr.name == "write_file":
                a = self.gen_expr(expr.args[0])
                b = self.gen_expr(expr.args[1])
                return self._builtin_call(expr, ["forge_write_file(", ", ", ")"],
                                          [a, b])
            if expr.name == "read_bytes":
                return self._builtin_call(expr, ["forge_read_bytes(", ")"],
                                          [self.gen_expr(expr.args[0])])
            if expr.name == "try_alloc":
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
            if expr.name == "try_read_file":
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
                    f"char *__forge_buf{n} = (char *)malloc((size_t)__forge_sz{n} + 1); "
                    f"if (!__forge_buf{n}) {{ fclose(__forge_f{n}); forge_fail(\"out of memory\", FORGE_FAIL_OOM); }} "
                    f"size_t __forge_got{n} = fread(__forge_buf{n}, 1, (size_t)__forge_sz{n}, __forge_f{n}); "
                    f"__forge_buf{n}[__forge_got{n}] = 0; "
                    f"fclose(__forge_f{n}); "
                    f"__forge_tryread{n} = ({rt}){{ .ok = true, .value = __forge_buf{n}, .error = 0 }}; }} }} "
                    f"{pfree}__forge_tryread{n}; }})"
                )
            if expr.name == "try_read_bytes":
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
            if expr.name == "try_call":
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
            if expr.name == "mkdir":
                # Top-500 #181 (filesystem slice): mkdir(path, 0755).
                return self._builtin_call(expr, ["forge_mkdir(", ")"],
                                          [self.gen_expr(expr.args[0])])
            if expr.name == "readdir":
                # Top-500 #181 (filesystem slice): entry names,
                # excluding "." and "..", raw readdir order.
                return self._builtin_call(expr, ["forge_readdir(", ")"],
                                          [self.gen_expr(expr.args[0])])
            if expr.name == "try_readdir":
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
            if expr.name == "rename":
                # Top-500 #187 (filesystem slice): rename(2).
                a = self.gen_expr(expr.args[0])
                b = self.gen_expr(expr.args[1])
                return self._builtin_call(expr, ["forge_rename(", ", ", ")"],
                                          [a, b])
            if expr.name == "symlink":
                # Top-500 #188 (filesystem slice): symlink(2).
                a = self.gen_expr(expr.args[0])
                b = self.gen_expr(expr.args[1])
                return self._builtin_call(expr, ["forge_symlink(", ", ", ")"],
                                          [a, b])
            if expr.name == "readlink":
                # Top-500 #188 (filesystem slice): target of a
                # symlink (fatal on failure, like read_file).
                return self._builtin_call(expr, ["forge_readlink(", ")"],
                                          [self.gen_expr(expr.args[0])])
            if expr.name == "try_readlink":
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
                    f"char *__forge_buf{n} = (char *)malloc((size_t)__forge_cap{n}); "
                    f"if (!__forge_buf{n}) {{ forge_fail(\"out of memory\", FORGE_FAIL_OOM); }} "
                    f"long long __forge_n{n} = (long long)readlink(__forge_p{n}, __forge_buf{n}, (size_t)__forge_cap{n} - 1); "
                    f"if (__forge_n{n} < 0) {{ int __forge_e{n} = errno; free(__forge_buf{n}); "
                    f"__forge_tryrl{n} = ({rt}){{ .ok = false, .value = forge_copy_str(\"\"), .error = __forge_e{n} }}; }} "
                    f"else {{ __forge_buf{n}[__forge_n{n}] = 0; "
                    f"__forge_tryrl{n} = ({rt}){{ .ok = true, .value = __forge_buf{n}, .error = 0 }}; }} }} "
                    f"{pfree}__forge_tryrl{n}; }})"
                )
            if expr.name == "chmod":
                # Top-500 #189 (filesystem slice): chmod(2).
                a = self.gen_expr(expr.args[0])
                b = self.gen_expr(expr.args[1])
                return self._builtin_call(expr, ["forge_chmod(", ", ", ")"],
                                          [a, b])
            if expr.name == "chown":
                # Top-500 #189 (filesystem slice): chown(2).
                a = self.gen_expr(expr.args[0])
                b = self.gen_expr(expr.args[1])
                c = self.gen_expr(expr.args[2])
                return self._builtin_call(expr, ["forge_chown(", ", ", ", ", ")"],
                                          [a, b, c])
            if expr.name == "stat_mode":
                # Top-500 #189 (filesystem slice): st_mode, -1 on
                # failure (errno via last_errno()).
                return self._builtin_call(expr, ["forge_stat_mode(", ")"],
                                          [self.gen_expr(expr.args[0])])
            if expr.name == "stat_uid":
                # Top-500 #189 (filesystem slice): st_uid, -1 on
                # failure (errno via last_errno()).
                return self._builtin_call(expr, ["forge_stat_uid(", ")"],
                                          [self.gen_expr(expr.args[0])])
            if expr.name == "stat_gid":
                # Top-500 #189 (filesystem slice): st_gid, -1 on
                # failure (errno via last_errno()).
                return self._builtin_call(expr, ["forge_stat_gid(", ")"],
                                          [self.gen_expr(expr.args[0])])
            if expr.name == "is_dir":
                # Top-500 #190 (filesystem slice): stat + S_ISDIR.
                return self._builtin_call(expr, ["forge_is_dir(", ")"],
                                          [self.gen_expr(expr.args[0])])
            if expr.name == "str_compare":
                # Filesystem slice FS-X1: strcmp — the
                # string-ordering primitive. Cast to long long:
                # Qasida int is long long, strcmp returns int.
                a = self.gen_expr(expr.args[0])
                b = self.gen_expr(expr.args[1])
                return self._builtin_call(expr, ["(long long)strcmp(", ", ", ")"],
                                          [a, b])
            if expr.name == "write_bytes":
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
            if expr.name == "args":
                return "forge_args_global"
            if expr.name == "parse_float":
                return self._builtin_call(expr, ["forge_parse_float(", ")"],
                                          [self.gen_expr(expr.args[0])])
            if expr.name == "parse_int":
                return self._builtin_call(expr, ["forge_parse_int(", ")"],
                                          [self.gen_expr(expr.args[0])])
            if expr.name == "run_command":
                return self._builtin_call(expr, ["forge_run_command(", ")"],
                                          [self.gen_expr(expr.args[0])])
            if expr.name == "split":
                a = self.gen_expr(expr.args[0])
                b = self.gen_expr(expr.args[1])
                return self._builtin_call(expr, ["forge_split(", ", ", ")"],
                                          [a, b])
            if expr.name == "join":
                a = self.gen_expr(expr.args[0])
                b = self.gen_expr(expr.args[1])
                return self._builtin_call(expr, ["forge_join(", ", ", ")"],
                                          [a, b])
            if expr.name == "substr":
                a = self.gen_expr(expr.args[0])
                b = self.gen_expr(expr.args[1])
                c = self.gen_expr(expr.args[2])
                return self._builtin_call(expr, ["forge_substr(", ", ", ", ", ")"],
                                          [a, b, c])
            if expr.name == "trim":
                return self._builtin_call(expr, ["forge_trim(", ")"],
                                          [self.gen_expr(expr.args[0])])
            if expr.name == "starts_with":
                a = self.gen_expr(expr.args[0])
                b = self.gen_expr(expr.args[1])
                return self._builtin_call(expr, ["forge_starts_with(", ", ", ")"],
                                          [a, b])
            if expr.name == "ends_with":
                a = self.gen_expr(expr.args[0])
                b = self.gen_expr(expr.args[1])
                return self._builtin_call(expr, ["forge_ends_with(", ", ", ")"],
                                          [a, b])
            if expr.name == "http_get":
                return self._builtin_call(expr, ["forge_http_get(", ")"],
                                          [self.gen_expr(expr.args[0])])
            if expr.name == "http_listen":
                return f"forge_http_listen({self.gen_expr(expr.args[0])})"
            if expr.name == "http_accept":
                return f"forge_http_accept({self.gen_expr(expr.args[0])})"
            if expr.name == "http_read_request":
                return f"forge_http_read_request({self.gen_expr(expr.args[0])})"
            if expr.name == "http_respond":
                a = self.gen_expr(expr.args[0])
                b = self.gen_expr(expr.args[1])
                return self._builtin_call(expr, ["forge_http_respond(", ", ", ")"],
                                          [a, b])
            if expr.name == "http_respond_status":
                a = self.gen_expr(expr.args[0])
                b = self.gen_expr(expr.args[1])
                c = self.gen_expr(expr.args[2])
                return self._builtin_call(expr, ["forge_http_respond_status(", ", ", ", ", ")"],
                                          [a, b, c])
            if expr.name == "http_close":
                return f"forge_http_close({self.gen_expr(expr.args[0])})"
            if expr.name in ("alloc_count", "free_count"):
                return "forge_str_allocs" if expr.name == "alloc_count" else "forge_str_frees"
            if expr.name in ("arr_alloc_count", "arr_free_count"):
                return "forge_arr_allocs" if expr.name == "arr_alloc_count" else "forge_arr_frees"
            if expr.name == "refcount":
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
            if expr.name == "move":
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
            if expr.name == "mmap_open":
                return self._builtin_call(expr, ["forge_mmap_open(", ")"],
                                          [self.gen_expr(expr.args[0])])
            if expr.name == "mmap_get":
                return f"forge_mmap_get({self.gen_expr(expr.args[0])}, {self.gen_expr(expr.args[1])})"
            if expr.name == "mmap_set":
                return f"forge_mmap_set({self.gen_expr(expr.args[0])}, {self.gen_expr(expr.args[1])}, {self.gen_expr(expr.args[2])})"
            if expr.name == "mmap_close":
                return f"forge_mmap_close({self.gen_expr(expr.args[0])})"
            if expr.name == "mmap_grow":
                return f"forge_mmap_grow({self.gen_expr(expr.args[0])}, {self.gen_expr(expr.args[1])})"
            if expr.name == "mmap_get32":
                return f"forge_mmap_get32({self.gen_expr(expr.args[0])}, {self.gen_expr(expr.args[1])})"
            if expr.name == "mmap_set32":
                return f"forge_mmap_set32({self.gen_expr(expr.args[0])}, {self.gen_expr(expr.args[1])}, {self.gen_expr(expr.args[2])})"
            if expr.name == "weak_new":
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
            if expr.name == "weak_upgrade":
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
            if expr.name == "parallel_dot":
                a = self.gen_expr(expr.args[0])
                b = self.gen_expr(expr.args[1])
                return self._builtin_call(expr, ["forge_parallel_dot(", ", ", ")"],
                                          [a, b])
            if expr.name == "parallel_matmul":
                a = self.gen_expr(expr.args[0])
                b = self.gen_expr(expr.args[1])
                c = self.gen_expr(expr.args[2])
                return self._builtin_call(expr, ["forge_parallel_matmul(", ", ", ", ", ")"],
                                          [a, b, c])
            # Enum variant construction: Some(42), None(), Circle(3.0).
            if expr.name in self._enum_variant_map():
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
            # User-function call: string arguments are copied, so the
            # callee owns its parameter and can free it on return.
            # Fresh string arguments are passed as-is (already owned).
            # An indirect call through a fn-typed variable takes its
            # params from the fn type stamped by the checker (FN-C2)
            # and goes through the closure struct: .fn with .env
            # first (Top-500 #101). The callee here is always a bare
            # variable (computed callees are IndirectCall), so the
            # two field reads cannot re-evaluate anything — but the
            # variable may be a capture of the enclosing lambda, in
            # which case it reads through the env (#101).
            params = self.func_params.get(expr.name)
            if params is None:
                from .fntypes import fn_parts
                stamped = getattr(expr, "fn_type", None)
                params = ([("", pt) for pt in fn_parts(stamped)[0]]
                          if stamped is not None else [])
                arg_codes = self._call_arg_codes(expr, params)
                args = ", ".join(arg_codes)
                callee = self._capture_code(expr.name) or expr.name
                return f"{callee}.fn({callee}.env{', ' if args else ''}{args})"
            arg_codes = self._call_arg_codes(
                self._default_filled_call(expr, params), params)
            site = self._contract_site_arg(expr)
            if site is not None:
                arg_codes = arg_codes + [site]
            return f"{expr.name}({', '.join(arg_codes)})"
        raise ForgeError(f"unsupported expression {type(expr).__name__}")

