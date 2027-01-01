"""Statement lowering mixin for Qasida Codegen (extracted from codegen.py)."""

from . import ast_nodes as A
from .errors import ForgeError
from .opaques import is_opaque_type, opaque_c_name
from .sizedarrays import array_elem
from .tuples import is_tuple_type
from .unions import is_union_type, union_members

PUSH_FN = {"int": "forge_int_push", "float": "forge_float_push",
           "bool": "forge_bool_push", "str": "forge_str_push"}
SET_FN = {"int": "forge_int_set", "float": "forge_float_set",
          "bool": "forge_bool_set", "str": "forge_str_set"}


def elem_of(arr_type):
    return array_elem(arr_type) if arr_type.startswith("[") else "int"


class CodegenStmtMixin:
    """Statement emission (gen_stmt), inherited by Codegen."""

    def gen_stmt(self, stmt, ret_type):
        # Duplicate checks live within one statement only: every
        # statement starts with an empty cache (a later statement may
        # reassign the array or the index, and calls clear it too).
        self._check_cache = {}
        handler = _STMT_HANDLERS.get(type(stmt))
        if handler is None:
            raise ForgeError(f"unsupported statement {type(stmt).__name__}", stmt.line, stmt.col)
        handler(self, stmt, ret_type)

    def _gen_block(self, stmt, ret_type):
        saved_facts = dict(self._facts)
        self.emit("{")
        self.indent += 1
        self.owned_stack.append({})
        self.defer_stack.append([])
        self.gen_block(stmt, ret_type)
        self._facts = saved_facts
        self._emit_defer_frame(self.defer_stack[-1], ret_type)
        self.defer_stack.pop()
        self.emit_free_frame()
        self.owned_stack.pop()
        self.indent -= 1
        self.emit("}")


    def _gen_let(self, stmt, ret_type):
        if getattr(stmt, "rebind", False):
            # Top-500 #494: same-scope shadowing — the checker
            # proved the name is already declared in this block
            # with the same type, so lower to the Assign path
            # (temp-first, free the old value, take the new
            # one) instead of emitting a second C declaration.
            self.gen_stmt(A.Assign(stmt.name, stmt.expr, stmt.line, stmt.col),
                          ret_type)
            return
        from .fntypes import is_fn_type
        t = stmt.ann if (stmt.ann and (is_opaque_type(stmt.ann)
                         or is_union_type(stmt.ann)
                         or self.expr_type(stmt.expr) == "never"
                         or (isinstance(stmt.expr, A.ArrayLit)
                             and not stmt.expr.elems))) else self.expr_type(stmt.expr)
        expr = self.gen_expr(stmt.expr)
        if self.expr_type(stmt.expr) == "never":
            expr = self.never_wrap(expr, t)
        # The new binding shadows a capture of the same name
        # from here on (the RHS above still read the capture,
        # because the binding did not exist yet) — Top-500 #101.
        if self._shadow_stack:
            self._shadow_stack[-1].add(stmt.name)
        self.local_types[stmt.name] = t
        self._facts_update_from_rhs(stmt.name, stmt.expr, True)
        if t == "str":
            if not self.is_fresh_str(stmt.expr):
                expr = self.copy_str_code(expr, stmt.expr)
            self.owned_add(stmt.name, "str")
            # Runtime moved flag (move v2), declared with
            # the variable so it shares its block scope.
            self.emit(f"int {self.moved_flag(stmt.name)} = 0;")
        elif is_opaque_type(t):
            # A concrete implementation wraps into the opaque
            # value; a shared opaque value gains a copy.
            expr = self.opaque_convert(expr, self.expr_type(stmt.expr),
                                       t, stmt.expr)
            self.owned_add(stmt.name, t)
            self.emit(f"{self._c_type(t)} {stmt.name} = {expr};")
            self.emit(f"int {self.moved_flag(stmt.name)} = 0;")
            return
        elif is_union_type(t):
            # A member value wraps into the union (fresh); a
            # shared union value gains an independent str
            # payload, if any, before this owner takes it.
            et = self.expr_type(stmt.expr)
            if et in union_members(t):
                copy_str = et == "str" and not self.is_fresh_str(stmt.expr)
                expr = self.union_wrap(expr, et, t, copy_str=copy_str)
            elif et == t and not self.is_fresh_union(stmt.expr):
                self.assign_counter += 1
                n = self.assign_counter
                copy = self.union_copy_stmt(f"__forge_let{n}", t)
                expr = (f"({{{self._c_type(t)} __forge_let{n} = {expr}; "
                        f"{copy} __forge_let{n};}})")
            self.owned_add(stmt.name, t)
            self.emit(f"{self._c_type(t)} {stmt.name} = {expr};")
            self.emit(f"int {self.moved_flag(stmt.name)} = 0;")
            return
        elif self.is_enum_type(t):
            # A fresh enum value is taken as-is; a shared enum
            # value gains an independent payload before this
            # owner takes it (leak follow-ups — without the
            # copy, the scope-end free would double-free).
            if self.expr_type(stmt.expr) == t and not self.is_fresh_enum(stmt.expr):
                self.assign_counter += 1
                n = self.assign_counter
                copy = self.enum_copy_stmt(f"__forge_let{n}", t)
                expr = (f"({{{self._c_type(t)} __forge_let{n} = {expr}; "
                        f"{copy} __forge_let{n};}})")
            self.owned_add(stmt.name, t)
            self.emit(f"{self._c_type(t)} {stmt.name} = {expr};")
            self.emit(f"int {self.moved_flag(stmt.name)} = 0;")
            return
        elif self.is_array_type(t):
            # Fresh arrays are taken as-is (ref=1); shared arrays
            # gain a reference for this new owner.
            self.owned_add(stmt.name, t)
            self.emit(f"{self._c_type(t)} {stmt.name} = {expr};")
            self.emit(f"int {self.moved_flag(stmt.name)} = 0;")
            if not self.is_fresh_array(stmt.expr):
                self.emit(f"forge_arr_inc({stmt.name}.ref);")
            return
        elif self.is_struct_type(t):
            # Fresh structs (literal/call) are already owned;
            # shared structs gain independent fields for this owner.
            self.owned_add(stmt.name, t)
            self.emit(f"{self._c_type(t)} {stmt.name} = {expr};")
            self.emit(f"int {self.moved_flag(stmt.name)} = 0;")
            if not self.is_fresh_struct(stmt.expr):
                self.emit_struct_own(stmt.name, t)
            return
        elif is_tuple_type(t):
            # Fresh tuples (literal/call) are already owned;
            # shared tuples gain independent elements for this owner.
            self.owned_add(stmt.name, t)
            self.emit(f"{self._c_type(t)} {stmt.name} = {expr};")
            self.emit(f"int {self.moved_flag(stmt.name)} = 0;")
            if not self.is_fresh_tuple(stmt.expr):
                self.emit_tuple_own(stmt.name, t)
            return
        elif is_fn_type(t):
            # Fresh closures (lambda literal, bare fn name, call
            # return, move) are taken as-is; a shared closure
            # gains an env reference for this new owner (#101).
            self.owned_add(stmt.name, t)
            self.emit(f"{self._c_type(t)} {stmt.name} = {expr};")
            self.emit(f"int {self.moved_flag(stmt.name)} = 0;")
            if not self.is_fresh_fn(stmt.expr):
                self.emit(f"forge_closure_inc({stmt.name}.env);")
            return
        self.emit(f"{self._c_type(t)} {stmt.name} = {expr};")
        return


    def _try_self_append(self, stmt):
        # Self-append peephole (25 Dec 2026): s = s + x / s += x on an
        # owned str lowers to realloc-in-place instead of
        # malloc+copy+free per iteration (the string-builder loop
        # was O(n^2) copying plus allocator churn). Moved-from s
        # falls back to the ordinary concat path at runtime.
        _e = stmt.expr
        if (isinstance(_e, A.BinOp) and _e.op == "+"
                and isinstance(_e.left, A.Var) and _e.left.name == stmt.name
                and self.expr_type(_e) == "str"
                and self.owned_contains(stmt.name)
                and getattr(_e, "resolved", None) is None):
            rhs = self.gen_expr(_e.right)
            self._facts_update_from_rhs(stmt.name, stmt.expr, False)
            n = self.assign_counter
            self.assign_counter += 1
            self.emit(f"if (!{self.moved_flag(stmt.name)}) {{")
            self.indent += 1
            self.emit(f"const char *__forge_append{n} = {rhs};")
            self.emit(f"forge_str_append_inplace(&{stmt.name}, __forge_append{n});")
            if self.is_fresh_str(_e.right):
                self.emit(f"forge_free_str((char *)__forge_append{n});")
            self.indent -= 1
            self.emit("} else {")
            self.indent += 1
            self.emit(f"{stmt.name} = forge_concat({stmt.name}, {rhs});")
            self.indent -= 1
            self.emit("}")
            self.owned_add(stmt.name, "str")
            self.emit(f"{self.moved_flag(stmt.name)} = 0;")
            return True
        return False

    def _gen_assign(self, stmt, ret_type):
        if self._is_mut_var(stmt.name):
            # Rebinding a mut parameter writes through to
            # the caller's place: temp-first, own the new
            # value, free the caller's old value, store
            # through the pointer. No owned registration:
            # the caller still owns the place.
            expr = self.gen_expr(stmt.expr)
            self._facts_update_from_rhs(stmt.name, stmt.expr,
                                        False)
            et = self.expr_type(stmt.expr)
            target = f"(*__forge_mut_{stmt.name})"
            n = self.assign_counter
            self.assign_counter += 1
            self.emit(f"{self._c_type(et)} __forge_assign{n} "
                      f"= {expr};")
            if self.is_array_type(et):
                if not self.is_fresh_array(stmt.expr):
                    self.emit(f"forge_arr_inc("
                              f"__forge_assign{n}.ref);")
                self.emit(self.array_free_code(target, et))
            elif self.is_struct_type(et):
                if not self.is_fresh_struct(stmt.expr):
                    self.emit_struct_own(
                        f"__forge_assign{n}", et)
                self.emit_struct_free(target, et)
            self.emit(f"{target} = __forge_assign{n};")
            self.moved_fields = {
                p for p in self.moved_fields
                if not p.startswith(stmt.name + ".")}
            return
        if self._try_self_append(stmt):
            return
        expr = self.gen_expr(stmt.expr)
        self._facts_update_from_rhs(stmt.name, stmt.expr, False)
        et = self.expr_type(stmt.expr)
        vt = self.owned_type(stmt.name)
        if et == "never":
            expected = self.local_types.get(stmt.name) or vt
            if expected:
                expr = self.never_wrap(expr, expected)
        self._gen_assign_dispatch(stmt, expr, et, vt)

    def _gen_assign_dispatch(self, stmt, expr, et, vt):
        from .fntypes import is_fn_type
        if vt is not None and is_opaque_type(vt):
            self._gen_assign_opaque(stmt, expr, et, vt)
        elif vt is not None and is_union_type(vt):
            self._gen_assign_union(stmt, expr, et, vt)
        elif vt is not None and self.is_enum_type(vt):
            self._gen_assign_enum(stmt, expr, et, vt)
        elif et == "str":
            if not self.is_fresh_str(stmt.expr):
                expr = self.copy_str_code(expr, stmt.expr)
            self._emit_assign_take(stmt.name, "char *", expr, "str",
                                   f"forge_free_str({stmt.name});")
        elif self.is_array_type(et):
            self._emit_assign_array(stmt, expr, et)
        elif self.is_struct_type(et):
            self._emit_assign_struct(stmt, expr, et)
        elif is_tuple_type(et):
            self._emit_assign_tuple(stmt, expr, et)
        elif is_fn_type(et):
            self._emit_assign_fn(stmt, expr, et)
        else:
            self.emit(f"{stmt.name} = {expr};")

    def _emit_assign_take(self, name, c_type, expr, owned_t, free_code):
        n = self.assign_counter
        self.assign_counter += 1
        self.emit(f"{c_type} __forge_assign{n} = {expr};")
        if self.owned_contains(name):
            self.emit_guarded(name, free_code)
        self.emit(f"{name} = __forge_assign{n};")
        self.owned_add(name, owned_t)
        self.emit(f"{self.moved_flag(name)} = 0;")

    def _gen_assign_opaque(self, stmt, expr, et, vt):
        # Evaluate into a temp first (the new value may reference
        # the old one), then free the old value and take the temp.
        self.assign_counter += 1
        n = self.assign_counter
        temp = f"__forge_assign{n}"
        converted = self.opaque_convert(expr, et, vt, stmt.expr)
        self.emit(f"{self._c_type(vt)} {temp} = {converted};")
        if self.owned_contains(stmt.name):
            self.emit_guarded(stmt.name, f"forge_free_{opaque_c_name(vt)}({stmt.name});")
        self.emit(f"{stmt.name} = {temp};")
        self.owned_add(stmt.name, vt)
        self.emit(f"{self.moved_flag(stmt.name)} = 0;")

    def _gen_assign_union(self, stmt, expr, et, vt):
        self.assign_counter += 1
        n = self.assign_counter
        temp = f"__forge_assign{n}"
        if et in union_members(vt):
            copy_str = et == "str" and not self.is_fresh_str(stmt.expr)
            expr = self.union_wrap(expr, et, vt, copy_str=copy_str)
        self.emit(f"{self._c_type(vt)} {temp} = {expr};")
        if et == vt and not self.is_fresh_union(stmt.expr):
            copy = self.union_copy_stmt(temp, vt)
            if copy:
                self.emit(copy)
        if self.owned_contains(stmt.name):
            self.emit_guarded(stmt.name, self.union_free_code(stmt.name, vt))
        self.emit(f"{stmt.name} = {temp};")
        self.owned_add(stmt.name, vt)
        self.emit(f"{self.moved_flag(stmt.name)} = 0;")

    def _gen_assign_enum(self, stmt, expr, et, vt):
        self.assign_counter += 1
        n = self.assign_counter
        temp = f"__forge_assign{n}"
        self.emit(f"{self._c_type(vt)} {temp} = {expr};")
        if et == vt and not self.is_fresh_enum(stmt.expr):
            copy = self.enum_copy_stmt(temp, vt)
            if copy:
                self.emit(copy)
        if self.owned_contains(stmt.name):
            self.emit_guarded(stmt.name, self.enum_free_code(stmt.name, vt))
        self.emit(f"{stmt.name} = {temp};")
        self.owned_add(stmt.name, vt)
        self.emit(f"{self.moved_flag(stmt.name)} = 0;")

    def _emit_assign_array(self, stmt, expr, et):
        self._emit_assign_take(stmt.name, self._c_type(et), expr, et,
                               self.array_free_code(stmt.name, et))
        if not self.is_fresh_array(stmt.expr):
            self.emit(f"forge_arr_inc({stmt.name}.ref);")

    def _emit_assign_struct(self, stmt, expr, et):
        n = self.assign_counter
        self.assign_counter += 1
        self.emit(f"{self._c_type(et)} __forge_assign{n} = {expr};")
        if not self.is_fresh_struct(stmt.expr):
            self.emit_struct_own(f"__forge_assign{n}", et)
        if self.owned_contains(stmt.name):
            self.emit_guarded(stmt.name, self.struct_free_code(stmt.name, et, path=stmt.name))
        self.emit(f"{stmt.name} = __forge_assign{n};")
        self.owned_add(stmt.name, et)
        self.emit(f"{self.moved_flag(stmt.name)} = 0;")
        self.moved_fields = {p for p in self.moved_fields
                             if not p.startswith(stmt.name + ".")}

    def _emit_assign_tuple(self, stmt, expr, et):
        n = self.assign_counter
        self.assign_counter += 1
        self.emit(f"{self._c_type(et)} __forge_assign{n} = {expr};")
        if not self.is_fresh_tuple(stmt.expr):
            self.emit_tuple_own(f"__forge_assign{n}", et)
        if self.owned_contains(stmt.name):
            self.emit_guarded(stmt.name, self.tuple_free_code(stmt.name, et))
        self.emit(f"{stmt.name} = __forge_assign{n};")
        self.owned_add(stmt.name, et)
        self.emit(f"{self.moved_flag(stmt.name)} = 0;")

    def _emit_assign_fn(self, stmt, expr, et):
        n = self.assign_counter
        self.assign_counter += 1
        self.emit(f"{self._c_type(et)} __forge_assign{n} = {expr};")
        if not self.is_fresh_fn(stmt.expr):
            self.emit(f"forge_closure_inc(__forge_assign{n}.env);")
        if self.owned_contains(stmt.name):
            self.emit_guarded(stmt.name, f"forge_closure_release({stmt.name}.env);")
        self.emit(f"{stmt.name} = __forge_assign{n};")
        self.owned_add(stmt.name, et)
        self.emit(f"{self.moved_flag(stmt.name)} = 0;")


    def _gen_field_assign(self, stmt, ret_type):
        from .fntypes import is_fn_type
        # A field that moved away (move v2) holds no value
        # to free: assigning it revives it, so its old free
        # is skipped and the path leaves moved_fields below.
        field_path = self._field_path(stmt.target)
        field_moved = field_path is not None and field_path in self.moved_fields
        target_code = self.gen_expr(stmt.target)
        ft = self.expr_type(stmt.target)
        val = self.gen_expr(stmt.expr)
        if self.expr_type(stmt.expr) == "never":
            val = self.never_wrap(val, ft)
        # Mirror Assign's temp-first ownership: evaluate the
        # new value, make it independently owned, free the
        # old field value, then take the new one. Field
        # assignment previously skipped the own and free
        # steps for arrays and structs entirely, so a field
        # written from a shared value undercounted its
        # reference and freed it while still in use (found
        # by the arena module: push to a shared array, then
        # write it back into its struct field).
        if ft == "str":
            self._gen_fa_str(stmt, target_code, val, field_moved)
        elif is_union_type(ft):
            self._gen_fa_union(stmt, target_code, ft, val, field_moved)
        elif self.is_enum_type(ft):
            self._gen_fa_enum(stmt, target_code, ft, val, field_moved)
        elif self.is_array_type(ft):
            self._gen_fa_array(stmt, target_code, ft, val, field_moved)
        elif self.is_struct_type(ft):
            self._gen_fa_struct(stmt, target_code, ft, val, field_moved, field_path)
        elif is_tuple_type(ft):
            self._gen_fa_tuple(stmt, target_code, ft, val, field_moved)
        elif is_fn_type(ft):
            self._gen_fa_fn(stmt, target_code, ft, val, field_moved)
        else:
            self.emit(f"{target_code} = {val};")
        if field_path is not None:
            self.moved_fields.discard(field_path)
        # Invariants v1: re-check container prefixes.
        prefixes = self._chain_prefixes(stmt.target)
        if prefixes is not None:
            self.emit_invariant_checks(
                stmt, stmt.target, prefixes[:-1])

    def _gen_fa_str(self, stmt, target_code, val, field_moved):
        if not self.is_fresh_str(stmt.expr):
            val = self.copy_str_code(val, stmt.expr)
        self.assign_counter += 1
        n = self.assign_counter
        self.emit(f"char * __forge_fa{n} = {val};")
        if not field_moved:
            self.emit(f"forge_free_str({target_code});")
        self.emit(f"{target_code} = __forge_fa{n};")

    def _gen_fa_union(self, stmt, target_code, ft, val, field_moved):
        vt = self.expr_type(stmt.expr)
        if vt in union_members(ft):
            copy_str = vt == "str" and not self.is_fresh_str(stmt.expr)
            val = self.union_wrap(val, vt, ft, copy_str=copy_str)
        self.assign_counter += 1
        n = self.assign_counter
        self.emit(f"{self._c_type(ft)} __forge_fa{n} = {val};")
        if vt == ft and not self.is_fresh_union(stmt.expr):
            copy = self.union_copy_stmt(f"__forge_fa{n}", ft)
            if copy:
                self.emit(copy)
        ufree = self.union_free_code(target_code, ft)
        if ufree and not field_moved:
            self.emit(ufree)
        self.emit(f"{target_code} = __forge_fa{n};")

    def _gen_fa_enum(self, stmt, target_code, ft, val, field_moved):
        self.assign_counter += 1
        n = self.assign_counter
        self.emit(f"{self._c_type(ft)} __forge_fa{n} = {val};")
        if self.expr_type(stmt.expr) == ft and not self.is_fresh_enum(stmt.expr):
            copy = self.enum_copy_stmt(f"__forge_fa{n}", ft)
            if copy:
                self.emit(copy)
        efree = self.enum_free_code(target_code, ft)
        if efree and not field_moved:
            self.emit(efree)
        self.emit(f"{target_code} = __forge_fa{n};")

    def _gen_fa_array(self, stmt, target_code, ft, val, field_moved):
        self.assign_counter += 1
        n = self.assign_counter
        self.emit(f"{self._c_type(ft)} __forge_fa{n} = {val};")
        if not self.is_fresh_array(stmt.expr):
            self.emit(f"forge_arr_inc(__forge_fa{n}.ref);")
        if not field_moved:
            self.emit(self.array_free_code(target_code, ft))
        self.emit(f"{target_code} = __forge_fa{n};")

    def _gen_fa_struct(self, stmt, target_code, ft, val, field_moved, field_path):
        self.assign_counter += 1
        n = self.assign_counter
        self.emit(f"{self._c_type(ft)} __forge_fa{n} = {val};")
        if not self.is_fresh_struct(stmt.expr):
            self.emit_struct_own(f"__forge_fa{n}", ft)
        if not field_moved:
            self.emit_struct_free(target_code, ft, path=field_path)
        self.emit(f"{target_code} = __forge_fa{n};")

    def _gen_fa_tuple(self, stmt, target_code, ft, val, field_moved):
        self.assign_counter += 1
        n = self.assign_counter
        self.emit(f"{self._c_type(ft)} __forge_fa{n} = {val};")
        if not self.is_fresh_tuple(stmt.expr):
            self.emit_tuple_own(f"__forge_fa{n}", ft)
        if not field_moved:
            self.emit_tuple_free(target_code, ft)
        self.emit(f"{target_code} = __forge_fa{n};")

    def _gen_fa_fn(self, stmt, target_code, ft, val, field_moved):
        self.assign_counter += 1
        n = self.assign_counter
        self.emit(f"{self._c_type(ft)} __forge_fa{n} = {val};")
        if not self.is_fresh_fn(stmt.expr):
            self.emit(f"forge_closure_inc(__forge_fa{n}.env);")
        if not field_moved:
            self.emit(f"forge_closure_release({target_code}.env);")
        self.emit(f"{target_code} = __forge_fa{n};")


    def _index_assign_base(self, stmt):
        base = stmt.base.base
        if isinstance(base, A.Index) and self.is_array_type(self.expr_type(base)):
            # Chained index assignment (m[i][j] = v): the inner
            # array is a shared reference, so storing through a
            # temp still mutates the shared buffer.
            inner_code = self.gen_expr(base)
            inner_t = self._c_type(self.expr_type(base))
            tmp = f"__forge_base{self.assign_counter}"
            self.assign_counter += 1
            self.emit(f"{inner_t} {tmp} = {inner_code};")
            base_code = tmp
            base_is_temp = True
        elif isinstance(base, (A.Var, A.FieldAccess)):
            base_code = self.gen_expr(base)
            base_is_temp = False
            if isinstance(base, A.FieldAccess):
                # bs[0].xs[0] = v: the field access on an
                # indexed struct generates a statement
                # expression (a value, not an lvalue), so
                # &base_code would not compile. The array
                # handle is shared, so binding it to a temp
                # and writing through the temp mutates the
                # same buffer. Pure Var-rooted field chains
                # keep their existing emission.
                node = base
                while isinstance(node, A.FieldAccess):
                    node = node.base
                if isinstance(node, (A.Index, A.TupleIndex)):
                    tmp = f"__forge_base{self.assign_counter}"
                    self.assign_counter += 1
                    self.emit(f"{self._c_type(self.expr_type(base))} {tmp} = {base_code};")
                    base_code = tmp
                    base_is_temp = True
        else:
            raise ForgeError("index assignment target must be a variable or a field")
        return base, base_code, base_is_temp

    def _gen_index_assign(self, stmt, ret_type):
        # Fix 1 B2: a straight-line R5 write carries its guard
        # as a statement line immediately before the store
        # (loop R5 writes use the hoisted loop guard instead).
        if self._bounds_on:
            _ig = self._fix1_idx_guards.get(id(stmt.base))
            if _ig is not None:
                self.emit(self.guard_text(_ig))
        base, base_code, base_is_temp = self._index_assign_base(stmt)
        et = self.expr_type(stmt.base)
        idx = self.gen_expr(stmt.base.index)
        val = self.gen_expr(stmt.expr)
        if et == "str" and not self.is_fresh_str(stmt.expr):
            # §13.8: a fresh str value is passed to the set
            # as-is (the slot owns it); copying it would
            # orphan the fresh temp, as push/literals did.
            val = self.copy_str_code(val, stmt.expr)
        from .fntypes import is_fn_type
        if self.is_struct_type(et):
            if not self.is_fresh_struct(stmt.expr):
                tmp = f"__forge_setv{self.assign_counter}"
                self.assign_counter += 1
                self.emit(f"{self._c_type(et)} {tmp} = {val};")
                self.emit_struct_own(tmp, et)
                val = tmp
            # Fix 1 B1: a loop-proof-covered write uses the fast
            # form, like --no-bounds-checks does.
            suffix = "_loc" if (self._bounds_on_for(stmt.base)
                            and id(stmt.base) not in self._fix1_covered) \
                else "_fast"
            loc = self.trap_loc_args(stmt.base) if suffix == "_loc" else ""
            self.emit(f"forge_{self.struct_type_name(et)}_set{suffix}(&{base_code}, {idx}, {val}{loc});")
        elif self.is_array_type(et):
            # Array element assignment: gain a reference for the
            # slot (unless fresh), free the old element, store.
            # Bind base and index to temps first: they are used
            # more than once below.
            if not isinstance(base, A.Var) and not base_is_temp:
                btmp = f"__forge_sb{self.assign_counter}"
                self.assign_counter += 1
                self.emit(f"{self._c_type(self.expr_type(stmt.base.base))} {btmp} = {base_code};")
                base_code = btmp
            if not self.is_fresh_array(stmt.expr):
                tmp = f"__forge_seta{self.assign_counter}"
                self.assign_counter += 1
                self.emit(f"{self._c_type(et)} {tmp} = {val};")
                self.emit(f"forge_arr_inc({tmp}.ref);")
                val = tmp
            itmp = f"__forge_si{self.assign_counter}"
            self.assign_counter += 1
            self.emit(f"long long {itmp} = {idx};")
            # Fix 1 B1: a loop-proof-covered write skips the
            # inline bounds check (direct store below).
            if self._bounds_on_for(stmt.base) and id(stmt.base) not in self._fix1_covered:
                self.emit(f"if ({itmp} < 0 || {itmp} >= {base_code}.len) "
                          f"forge_fail_oob_loc(\"array\", {itmp}, {base_code}.len{self.trap_loc_args(stmt.base)});")
            self.emit(self.array_free_code(f"{base_code}.data[{itmp}]", et))
            self.emit(f"{base_code}.data[{itmp}] = {val};")
        elif is_fn_type(et):
            # Assign a closure value through an index (Top-500
            # #101): free the old element's env, then store the
            # new value, gaining an env reference unless it is
            # fresh. SET_FN has no entry for fn types.
            if not self.is_fresh_fn(stmt.expr):
                tmp = f"__forge_setf{self.assign_counter}"
                self.assign_counter += 1
                self.emit(f"{self._c_type(et)} {tmp} = {val};")
                self.emit(f"forge_closure_inc({tmp}.env);")
                val = tmp
            itmp = f"__forge_si{self.assign_counter}"
            self.assign_counter += 1
            self.emit(f"long long {itmp} = {idx};")
            if self._bounds_on_for(stmt.base) and id(stmt.base) not in self._fix1_covered:
                self.emit(f"if ({itmp} < 0 || {itmp} >= {base_code}.len) "
                          f"forge_fail_oob_loc(\"array\", {itmp}, {base_code}.len{self.trap_loc_args(stmt.base)});")
            self.emit(f"forge_closure_release(({base_code}).data[{itmp}].env);")
            self.emit(f"({base_code}).data[{itmp}] = {val};")
        else:
            # Scalar element assignment (str/int/bool/float):
            # the macro _set (forge_str_set) and the direct
            # store never free the old element, unlike the
            # array/struct/fn branches above. For str, free
            # it first. ORDER MATTERS: the new value is bound
            # to a temp FIRST — it may read the slot being
            # overwritten (self-assign a[i] = a[i]), so it
            # must be evaluated before the old element is
            # freed (else the set reads freed memory — found
            # by fuzz seed 1, which printed garbage on its
            # second println). Then bind the index to a temp
            # (it is used twice) and bounds-check it exactly
            # as the array branch does. Non-str types emit
            # byte-identical code (no temps, no free). (§13.8)
            if et == "str":
                vtmp = f"__forge_setv{self.assign_counter}"
                self.assign_counter += 1
                self.emit(f"char *{vtmp} = {val};")
                val = vtmp
                itmp = f"__forge_si{self.assign_counter}"
                self.assign_counter += 1
                self.emit(f"long long {itmp} = {idx};")
                if self._bounds_on_for(stmt.base) and id(stmt.base) not in self._fix1_covered:
                    self.emit(f"if ({itmp} < 0 || {itmp} >= {base_code}.len) "
                              f"forge_fail_oob_loc(\"array\", {itmp}, {base_code}.len{self.trap_loc_args(stmt.base)});")
                self.emit(f"forge_free_str(({base_code}).data[{itmp}]);")
                idx = itmp
            _ptr = self._hoist_index.get(id(stmt.base))
            if _ptr is not None:
                self.emit(f"{_ptr}[{idx}] = {val};")
            elif self._bounds_on_for(stmt.base) and id(stmt.base) not in self._fix1_covered:
                self.emit(f"{SET_FN[et]}_loc(&{base_code}, {idx}, {val}{self.trap_loc_args(stmt.base)});")
            else:
                self.emit(f"({base_code}).data[{idx}] = {val};")
        # Invariants v1: index assignment through a field
        # re-checks the container structs.
        chain = stmt.base.base
        if isinstance(chain, (A.Var, A.FieldAccess)):
            prefixes = self._chain_prefixes(chain)
            if prefixes is not None:
                self.emit_invariant_checks(stmt, chain, prefixes)


    def _emit_match_binding(self, name, typ, payload_code):
        if typ == "str":
            payload_code = f"forge_copy_str_hdr({payload_code})"
        self.emit(f"{self._c_type(typ)} {name} = {payload_code};")
        if typ == "str" or self.is_array_type(typ) or self.is_struct_type(typ) \
                or is_tuple_type(typ) or is_union_type(typ) or is_opaque_type(typ):
            self.emit(f"int {self.moved_flag(name)} = 0;")
        if typ == "str":
            # The str binding is an independent copy (forge_copy_str
            # above): register it so the arm frame frees it at arm
            # end. Other payload bindings are borrowed views of the
            # temp — never registered.
            self.owned_add(name, "str")
        # Shadows any outer variable of the same name for this arm.
        self._facts.pop(name, None)

    def _gen_match(self, stmt, ret_type):
        et = self.expr_type(stmt.expr)
        if is_union_type(et):
            self._gen_match_union(stmt, et, ret_type)
            return
        if et in ("int", "bool", "str") or self.is_struct_type(et):
            self._gen_match_value(stmt, et, ret_type)
            return
        info = self.enum_concrete_info(et)
        is_payload = False
        variant_info = {}
        if info is not None:
            _base, variant_info = info
            is_payload = any(pt is not None for _tag, pt in variant_info.values())
        if not is_payload:
            self._gen_match_plain_enum(stmt, et, ret_type)
            return
        self._gen_match_payload_enum(stmt, et, variant_info, ret_type)

    def _gen_match_union(self, stmt, et, ret_type):
        # Union match: evaluate once into a temp, match on .tag,
        # bind the member value into a local (str payloads copied).
        members = union_members(et)
        n = self.loop_counter
        self.loop_counter += 1
        temp = f"__forge_match{n}"
        self.emit("{")
        self.indent += 1
        self.emit(f"{self._c_type(et)} {temp} = {self.gen_expr(stmt.expr)};")
        scrutinee_fresh = self.is_fresh_union(stmt.expr)
        match_pre = dict(self._facts)
        for idx, (pat, body) in enumerate(stmt.arms):
            if pat.kind == "wildcard":
                self.emit("{" if idx == 0 else "} else {")
                self.indent += 1
                self._facts = dict(match_pre)
                self.owned_stack.append({})
                self.gen_arm_block(body, ret_type)
                self.emit_free_frame()
                self.owned_stack.pop()
                self.indent -= 1
                self.emit("}")
            else:
                midx = members.index(pat.value)
                kw = "if" if idx == 0 else "} else if"
                self.emit(f"{kw} ({temp}.tag == {midx}) {{")
                self.indent += 1
                self._facts = dict(match_pre)
                self.owned_stack.append({})
                self._emit_match_binding(pat.binding, pat.value, f"{temp}.payload._{midx}")
                self.gen_arm_block(body, ret_type, shadow_names=(pat.binding,))
                self.emit_free_frame()
                self.owned_stack.pop()
                self.indent -= 1
                if idx == len(stmt.arms) - 1:
                    self.emit("}")
        if scrutinee_fresh:
            ufree = self.union_free_code(temp, et)
            if ufree:
                self.emit(ufree)
        self.indent -= 1
        self.emit("}")
        self._facts = {}

    def _gen_match_value(self, stmt, et, ret_type):
        # Top-500 #69: value patterns — temp-based if/else chain;
        # the scrutinee is evaluated exactly once.
        n = self.loop_counter
        self.loop_counter += 1
        temp = f"__forge_match{n}"
        self.emit("{")
        self.indent += 1
        self.emit(f"{self._c_type(et)} {temp} = {self.gen_expr(stmt.expr)};")
        scrutinee_fresh = (et == "str" and self.is_fresh_str(stmt.expr)) or \
            (self.is_struct_type(et) and self.is_fresh_struct(stmt.expr))
        fields = self.structs.get(self.struct_type_name(et), {}) \
            if self.is_struct_type(et) else {}
        match_pre = dict(self._facts)
        for idx, (pat, body) in enumerate(stmt.arms):
            if pat.kind == "wildcard":
                self.emit("{" if idx == 0 else "} else {")
                self.indent += 1
                self._facts = dict(match_pre)
                self.owned_stack.append({})
                self.gen_arm_block(body, ret_type)
                self.emit_free_frame()
                self.owned_stack.pop()
                self.indent -= 1
                self.emit("}")
            else:
                cond = self._value_pattern_cond(pat, temp, et, fields)
                kw = "if" if idx == 0 else "} else if"
                self.emit(f"{kw} ({cond}) {{")
                self.indent += 1
                self._facts = dict(match_pre)
                self.owned_stack.append({})
                if pat.kind == "struct":
                    shadow = []
                    for fname, fp in (pat.fields or []):
                        if fp.kind == "binding":
                            ft = fields.get(fname, "int")
                            self._emit_match_binding(fp.value, ft, f"{temp}.{fname}")
                            shadow.append(fp.value)
                    self.gen_arm_block(body, ret_type, shadow_names=tuple(shadow))
                else:
                    self.gen_arm_block(body, ret_type)
                self.emit_free_frame()
                self.owned_stack.pop()
                self.indent -= 1
                if idx == len(stmt.arms) - 1:
                    self.emit("}")
        if scrutinee_fresh:
            if et == "str":
                self.emit(f"forge_free_str({temp});")
            else:
                sfree = self.struct_free_code(temp, et)
                if sfree:
                    self.emit(sfree)
        self.indent -= 1
        self.emit("}")
        self._facts = {}

    def _gen_match_plain_enum(self, stmt, et, ret_type):
        # Match arms are alternatives, not sequential code:
        # each arm starts from the pre-match facts, and no
        # arm's facts propagate past the match.
        match_pre = dict(self._facts)
        # Top-500 #69 (p10): a call scrutinee is evaluated once into a temp.
        hoist = self._expr_has_call(stmt.expr)
        if hoist:
            n = self.loop_counter
            self.loop_counter += 1
            temp = f"__forge_match{n}"
            self.emit("{")
            self.indent += 1
            self.emit(f"{self._c_type(et)} {temp} = {self.gen_expr(stmt.expr)};")
            target = temp
        else:
            target = self.gen_expr(stmt.expr)
        for idx, (pat, body) in enumerate(stmt.arms):
            if pat.kind == "wildcard":
                self.emit("{" if idx == 0 else "} else {")
                self.indent += 1
                self._facts = dict(match_pre)
                self.gen_arm_block(body, ret_type)
                self.indent -= 1
                self.emit("}")
            else:
                kw = "if" if idx == 0 else "} else if"
                self.emit(f"{kw} ({target} == {pat.value}) {{")
                self.indent += 1
                self._facts = dict(match_pre)
                self.gen_arm_block(body, ret_type)
                self.indent -= 1
                if idx == len(stmt.arms) - 1:
                    self.emit("}")
        self._facts = {}
        if hoist:
            self.indent -= 1
            self.emit("}")

    def _gen_match_payload_enum(self, stmt, et, variant_info, ret_type):
        # Payload enum: evaluate once into a temp, match on .tag,
        # bind the payload into a local for arms that bind it.
        n = self.loop_counter
        self.loop_counter += 1
        temp = f"__forge_match{n}"
        self.emit("{")
        self.indent += 1
        self.emit(f"{self._c_type(et)} {temp} = {self.gen_expr(stmt.expr)};")
        scrutinee_fresh = self.is_fresh_enum(stmt.expr)
        match_pre = dict(self._facts)
        for idx, (pat, body) in enumerate(stmt.arms):
            if pat.kind == "wildcard":
                self.emit("{" if idx == 0 else "} else {")
                self.indent += 1
                self._facts = dict(match_pre)
                self.owned_stack.append({})
                self.gen_arm_block(body, ret_type)
                self.emit_free_frame()
                self.owned_stack.pop()
                self.indent -= 1
                self.emit("}")
            else:
                tag, pt = variant_info[pat.value]
                kw = "if" if idx == 0 else "} else if"
                self.emit(f"{kw} ({temp}.tag == {tag}) {{")
                self.indent += 1
                self._facts = dict(match_pre)
                self.owned_stack.append({})
                if pat.binding is not None:
                    self._emit_match_binding(pat.binding, pt, f"{temp}.payload.payload_{pat.value}")
                self.gen_arm_block(body, ret_type, shadow_names=(pat.binding,) if pat.binding is not None else ())
                self.emit_free_frame()
                self.owned_stack.pop()
                self.indent -= 1
                if idx == len(stmt.arms) - 1:
                    self.emit("}")
        if scrutinee_fresh:
            efree = self.enum_free_code(temp, et)
            if efree:
                self.emit(efree)
        self.indent -= 1
        self.emit("}")
        self._facts = {}


    def _gen_spawn(self, stmt, ret_type):
        call = stmt.call
        n = self.spawn_counter
        self.spawn_counter += 1
        self.emit("{")
        self.indent += 1
        if call.args:
            self.emit(f"long long *__forge_spawn_arg{n} = (long long *)malloc(sizeof(long long));")
            self.emit(f"*__forge_spawn_arg{n} = {self.gen_expr(call.args[0])};")
            arg = f"__forge_spawn_arg{n}"
        else:
            arg = "NULL"
        self.emit(f"pthread_t __forge_t{n};")
        self.emit(f"pthread_create(&__forge_t{n}, NULL, forge_thread_{call.name}, {arg});")
        self.emit(f"forge_threads[forge_thread_count++] = __forge_t{n};")
        self.indent -= 1
        self.emit("}")


    def _gen_if(self, stmt, ret_type):
        # Facts flow: the condition's facts hold inside each arm
        # (true facts in `then`, false facts in `else`), and the
        # code after the if sees the hull of both arms' facts —
        # or only the surviving arm's facts when the other arm
        # always exits. The emitted C is unchanged; only the
        # check elision inside the arms and after the if differs.
        pre = dict(self._facts)
        cond_code = self.gen_expr(stmt.cond)
        self.emit(f"if ({cond_code}) {{")
        self.indent += 1
        self.owned_stack.append({})
        self._apply_cond_facts(stmt.cond, True)
        then_lets = set()
        self._let_stack.append(then_lets)
        self.defer_stack.append([])
        self.gen_block(stmt.then, ret_type)
        self._let_stack.pop()
        then_facts = {k: v for k, v in self._facts.items()
                      if k not in then_lets}
        then_exits = self._branch_exits(stmt.then)
        self._emit_defer_frame(self.defer_stack[-1], ret_type)
        self.defer_stack.pop()
        self.emit_free_frame()
        self.owned_stack.pop()
        self.indent -= 1
        self._facts = dict(pre)
        self._apply_cond_facts(stmt.cond, False)
        if stmt.els is not None:
            self.emit("} else {")
            self.indent += 1
            self.owned_stack.append({})
            else_lets = set()
            self._let_stack.append(else_lets)
            self.defer_stack.append([])
            self.gen_block(stmt.els, ret_type)
            self._let_stack.pop()
            else_facts = {k: v for k, v in self._facts.items()
                          if k not in else_lets}
            else_exits = self._branch_exits(stmt.els)
            self._emit_defer_frame(self.defer_stack[-1], ret_type)
            self.defer_stack.pop()
            self.emit_free_frame()
            self.owned_stack.pop()
            self.indent -= 1
        else:
            else_facts = dict(self._facts)
            else_exits = False
        if then_exits and else_exits:
            self._facts = {}
        elif then_exits:
            self._facts = else_facts
        elif else_exits:
            self._facts = then_facts
        else:
            self._facts = self._hull_facts(then_facts, else_facts)
        self.emit("}")


    def _gen_break(self, stmt, ret_type):
        if not self.loop_frames:
            raise ForgeError("break outside a loop", stmt.line, stmt.col)
        # Defers first: a deferred call runs while its block's
        # locals are still alive, before joins and frees.
        # Top-500 #62: a labeled break exits the named loop, so
        # the cleanup runs for EVERY crossed frame, then a goto
        # to that loop's end label — a bare C `break;` cannot
        # cross frames. The goto lands on the statement after
        # the loop, on the post-loop for-frame free (§4a).
        if getattr(stmt, "label", None) is not None:
            target = self._loop_target(stmt.label, stmt)
            self._emit_loop_exit(target, ret_type)
            self.emit(f"goto {self.loop_end_labels[target]};")
            return
        # Unlabeled: exit the innermost loop only. A break
        # leaves every scope entered inside the innermost loop's
        # body (those scopes' blocks are abandoned, so their
        # normal-end join never runs). Scopes entered outside
        # that loop survive the break and are not joined.
        self._emit_loop_exit(len(self.loop_frames) - 1, ret_type)
        self.emit("break;")
        return


    def _gen_continue(self, stmt, ret_type):
        if not self.loop_frames:
            raise ForgeError("continue outside a loop", stmt.line, stmt.col)
        # Top-500 #62: a labeled continue jumps to the named
        # loop's continue label (for: the increment step; while:
        # the condition re-check) after the same crossed-frame
        # cleanup as a break. The continue label sits after the
        # loop's own defer-frame and body-frame free, so the
        # goto skips both — they already ran inline above.
        if getattr(stmt, "label", None) is not None:
            target = self._loop_target(stmt.label, stmt)
            self._emit_loop_exit(target, ret_type)
            self.emit(f"goto {self.loop_cont_labels[target]};")
            return
        # Unlabeled: end the current iteration exactly like a
        # break ends the loop — body scopes are abandoned, so
        # the same joins and frame frees apply, then C's
        # continue runs the loop's own increment/condition step.
        # Continue keeps the loop alive, so it frees downto the
        # body frame only (loop_frames), NOT the for-frame —
        # leak follow-ups §4b.
        self._emit_loop_exit(len(self.loop_frames) - 1, ret_type)
        self.emit("continue;")
        return


    def _gen_while(self, stmt, ret_type):
        # Fix 1 B1: hoisted pre-loop guard, if the loop-proof
        # analysis recorded one for this loop. Only when bounds
        # checks are on: in fast mode (or with the measurement
        # toggle) the program must not trap at all.
        if self._bounds_on:
            for _g in self._fix1_guards.get(id(stmt), []):
                self.emit(self.guard_text(_g))
        _hoist_open = self._open_hoist_block(stmt)
        # Fix 2 ivdep: the non-aliasing proof (loopproof.py
        # analyze_ivdep) licenses this pragma. It asserts no
        # loop-carried dependences, so gcc may vectorize the
        # loop. Ungated on mode: the proof is mode-independent.
        if id(stmt) in self._ivdep_loops:
            self.emit('_Pragma("GCC ivdep")')
        # A loop body runs many times: facts proven before the
        # loop may be stale by the second iteration, so no facts
        # cross a loop boundary in either direction.
        self._facts = {}
        end_label, cont_label = self._loop_goto_labels(stmt)
        self.emit(f"while ({self.gen_expr(stmt.cond)}) {{")
        self.indent += 1
        self.owned_stack.append({})
        self.loop_frames.append(len(self.owned_stack) - 1)
        self.loop_labels.append(getattr(stmt, "label", None))
        self.loop_end_labels.append(end_label)
        self.loop_cont_labels.append(cont_label)
        self.defer_loop_stack.append(len(self.defer_stack))
        self.defer_stack.append([])
        self.gen_block(stmt.body, ret_type)
        self.defer_loop_stack.pop()
        self._emit_defer_frame(self.defer_stack[-1], ret_type)
        self.defer_stack.pop()
        self.loop_frames.pop()
        self.loop_labels.pop()
        self.loop_end_labels.pop()
        self.loop_cont_labels.pop()
        self.emit_free_frame()
        self.owned_stack.pop()
        # Top-500 #62: the continue label sits after the body's
        # defer-frame and free, inside the braces — a labeled
        # continue gotos here having already run both inline, so
        # it skips them and falls through to the condition
        # re-check. The end label sits after the loop, where a
        # labeled break lands.
        if cont_label is not None:
            self.emit(f"{cont_label}: ;")
        self.indent -= 1
        self.emit("}")
        if end_label is not None:
            self.emit(f"{end_label}: ;")
        self._close_hoist_block(_hoist_open)
        self._facts = {}


    def _fs_range(self, stmt):
        # Freestanding `for v in range(n)`: counted loop, no
        # heap array (the checker admits exactly this shape).
        return (self.freestanding
                and isinstance(stmt.expr, A.Call)
                and stmt.expr.name == "range"
                and len(stmt.expr.args) == 1)

    def _range_init(self, stmt, fs_range):
        if fs_range:
            return ("{ .start = 0, .end = "
                    f"{self.gen_expr(stmt.expr.args[0])} }}")
        return self.gen_expr(stmt.expr)

    def _gen_for(self, stmt, ret_type):
        _hoist_open = self._open_hoist_block(stmt)
        self._facts = {}
        arr_type = self.expr_type(stmt.expr)
        fs_range = self._fs_range(stmt)
        if arr_type == "range" or fs_range:
            # Lazy iteration: no array is built; the loop runs
            # directly over the endpoints. The increment can
            # never overflow: it fires only while x < end, so
            # x + 1 <= end <= INT64_MAX.
            self.local_types[stmt.name] = "int"
            rng_tmp = f"__forge_rng{self.arr_counter}"
            self.arr_counter += 1
            # Fix 1 B1: hoisted pre-loop guard (see While above).
            if self._bounds_on:
                for _g in self._fix1_guards.get(id(stmt), []):
                    self.emit(self.guard_text(_g))
            end_label, cont_label = self._loop_goto_labels(stmt)
            self.emit("{")
            self.indent += 1
            self.emit(f"ForgeRange {rng_tmp} = "
                      f"{self._range_init(stmt, fs_range)};")
            self.emit(f"for (long long {stmt.name} = {rng_tmp}.start; "
                      f"{stmt.name} < {rng_tmp}.end; {stmt.name}++) {{")
            self.indent += 1
            self.owned_stack.append({})
            self.loop_frames.append(len(self.owned_stack) - 1)
            self.loop_labels.append(getattr(stmt, "label", None))
            self.loop_end_labels.append(end_label)
            self.loop_cont_labels.append(cont_label)
            self.defer_loop_stack.append(len(self.defer_stack))
            self.defer_stack.append([])
            self.gen_block(stmt.body, ret_type, shadow_names=(stmt.name,))
            self.defer_loop_stack.pop()
            self._emit_defer_frame(self.defer_stack[-1], ret_type)
            self.defer_stack.pop()
            self.loop_frames.pop()
            self.loop_labels.pop()
            self.loop_end_labels.pop()
            self.loop_cont_labels.pop()
            self.emit_free_frame()
            self.owned_stack.pop()
            # Top-500 #62: continue label inside the for braces
            # (after the body free — see While); end label after
            # the outer block, where a labeled break lands.
            if cont_label is not None:
                self.emit(f"{cont_label}: ;")
            self.indent -= 1
            self.emit("}")
            self.indent -= 1
            self.emit("}")
            if end_label is not None:
                self.emit(f"{end_label}: ;")
            self._close_hoist_block(_hoist_open)
            self._facts = {}
            return
        et = elem_of(arr_type)
        self.local_types[stmt.name] = et
        arr_tmp = f"__forge_arr{self.arr_counter}"
        self.arr_counter += 1
        idx = f"__forge_i{self.loop_counter}"
        self.loop_counter += 1
        # Fix 1 B2: hoisted pre-loop guard (see While above;
        # R-guards can attach to a for-array loop too).
        if self._bounds_on:
            for _g in self._fix1_guards.get(id(stmt), []):
                self.emit(self.guard_text(_g))
        end_label, cont_label = self._loop_goto_labels(stmt)
        self.emit("{")
        self.indent += 1
        # For-frame (leak follow-ups §4): the iterable temp
        # lives in its own owned frame, pushed BEFORE the temp
        # declaration, so a break or a return inside the body
        # frees it. A fresh iterable's temp is registered here
        # (the sole hold); a shared iterable's temp is a
        # borrowed view and the frame stays empty.
        self.owned_stack.append({})
        self.emit(f"{self._c_type(arr_type)} {arr_tmp} = {self.gen_expr(stmt.expr)};")
        if self.is_fresh_array(stmt.expr):
            self.owned_add(arr_tmp, arr_type)
            self.emit(f"int {self.moved_flag(arr_tmp)} = 0;")
        self.emit(f"for (long long {idx} = 0; {idx} < {arr_tmp}.len; {idx}++) {{")
        self.indent += 1
        # Borrowed element view (like str loop vars): the array
        # owns the fields; uses that need ownership copy on use.
        self.emit(f"{self._c_type(et)} {stmt.name} = {arr_tmp}.data[{idx}];")
        self.owned_stack.append({})
        self.loop_frames.append(len(self.owned_stack) - 1)
        self.loop_labels.append(getattr(stmt, "label", None))
        self.loop_end_labels.append(end_label)
        self.loop_cont_labels.append(cont_label)
        self.defer_loop_stack.append(len(self.defer_stack))
        self.defer_stack.append([])
        self.gen_block(stmt.body, ret_type, shadow_names=(stmt.name,))
        self.defer_loop_stack.pop()
        self._emit_defer_frame(self.defer_stack[-1], ret_type)
        self.defer_stack.pop()
        self.loop_frames.pop()
        self.loop_labels.pop()
        self.loop_end_labels.pop()
        self.loop_cont_labels.pop()
        self.emit_free_frame()
        self.owned_stack.pop()
        # Top-500 #62: continue label inside the for braces
        # (after the body free — see While).
        if cont_label is not None:
            self.emit(f"{cont_label}: ;")
        self.indent -= 1
        self.emit("}")
        # The post-loop array_free_code is REPLACED by the
        # for-frame free: it runs on the normal path AND on
        # break (a break lands right after the loop, on this
        # free); a return frees the for-frame via
        # emit_free_owned instead (it jumps past this free).
        self.emit_free_frame()
        self.owned_stack.pop()
        self.indent -= 1
        self.emit("}")
        # Top-500 #62: end label after the for-frame free — a
        # labeled break out of this loop lands here, on the free.
        if end_label is not None:
            self.emit(f"{end_label}: ;")
        self._close_hoist_block(_hoist_open)
        self._facts = {}
        return


    def _gen_scope(self, stmt, ret_type):
        n = self.scope_counter
        self.scope_counter += 1
        start_var = f"__forge_scope{n}"
        self.emit(f"long long {start_var} = forge_thread_count;")
        self.scope_stack.append((start_var, len(self.loop_frames)))
        scope_pre = dict(self._facts)
        scope_lets = set()
        self._let_stack.append(scope_lets)
        self.emit("{")
        self.indent += 1
        self.owned_stack.append({})
        self.defer_stack.append([])
        self.gen_block(stmt.body, ret_type)
        self._let_stack.pop()
        # Join before freeing the frame: tasks finish before
        # their spawning frame is torn down. Lets bound inside
        # the scope are gone after it, so their facts revert to
        # the pre-scope facts; assignments to outer variables
        # keep their updated facts (the scope always executes).
        for name in scope_lets:
            if name in scope_pre:
                self._facts[name] = scope_pre[name]
            else:
                self._facts.pop(name, None)
        self._emit_defer_frame(self.defer_stack[-1], ret_type)
        self.defer_stack.pop()
        self.emit(f"forge_join_scope({start_var});")
        self.emit_free_frame()
        self.owned_stack.pop()
        self.indent -= 1
        self.emit("}")
        self.scope_stack.pop()


    def _gen_return(self, stmt, ret_type):
        # Defers run before joins and frees: a deferred call
        # runs while its block's locals are still alive, and
        # any task it spawns is still joined below.
        self._emit_all_defers(ret_type)
        # A return leaves every enclosing scope: join innermost
        # first (an outer join would skip the already-joined
        # threads via the flags, but the order documents intent).
        for start_var, _depth in reversed(self.scope_stack):
            self.emit(f"forge_join_scope({start_var});")
        if self.current_fn == "main" and not self.freestanding:
            self.emit("forge_join_threads();")
        if stmt.expr is None:
            self.emit_free_owned()
            # #47 backtraces: pop this frame on return.
            if self.debug:
                self.emit("forge_bt_pop();")
            self.emit("return 0;" if self.current_fn == "main" else "return;")
        else:
            # Top-500 #78: tail-call temp split (TC-S1). When the
            # return expression is a direct call to a non-extern
            # user function and the frame holds owned locals, bind
            # the arguments into temps, free the locals, then call
            # — so gcc can sibling-call the callee instead of
            # keeping this frame alive for the frees. Anything
            # else takes the normal path below.
            if self._tc_can_split_return(stmt, ret_type):
                self._tc_emit_split_return(stmt, ret_type)
                return
            ret_code = self.gen_expr(stmt.expr)
            if self.expr_type(stmt.expr) == "never":
                ret_code = self.never_wrap(ret_code, ret_type)
            if ret_type == "str" and not self.is_fresh_str(stmt.expr):
                ret_code = self.copy_str_code(ret_code, stmt.expr)
            if is_opaque_type(ret_type):
                ret_code = self.opaque_convert(ret_code,
                                               self.expr_type(stmt.expr),
                                               ret_type, stmt.expr)
            if is_union_type(ret_type):
                rt = self.expr_type(stmt.expr)
                if rt in union_members(ret_type):
                    copy_str = rt == "str" and not self.is_fresh_str(stmt.expr)
                    ret_code = self.union_wrap(ret_code, rt, ret_type,
                                               copy_str=copy_str)
            # Top-500 #70: a second Return in this block reuses
            # the declaration above (assigns); the first one
            # declares it. A nested block has its own frame, so
            # its returns still declare (byte-identical emit).
            if self._ret_declared_stack and self._ret_declared_stack[-1]:
                self.emit(f"__forge_ret = {ret_code};")
            else:
                self.emit(f"{self._c_type(ret_type)} __forge_ret = {ret_code};")
                if self._ret_declared_stack:
                    self._ret_declared_stack[-1] = True
            self._emit_return_own(stmt, ret_type)
            self._emit_return_ensures(stmt)
            self.emit_free_owned()
            # #47 backtraces: pop this frame on return.
            if self.debug:
                self.emit("forge_bt_pop();")
            self.emit("return __forge_ret;")

    def _emit_return_own(self, stmt, ret_type):
        from .fntypes import is_fn_type
        if self.is_array_type(ret_type) and not self.is_fresh_array(stmt.expr):
            self.emit("forge_arr_inc(__forge_ret.ref);")
        if self.is_struct_type(ret_type) and not self.is_fresh_struct(stmt.expr):
            self.emit_struct_own("__forge_ret", ret_type)
        if is_tuple_type(ret_type) and not self.is_fresh_tuple(stmt.expr):
            self.emit_tuple_own("__forge_ret", ret_type)
        if is_fn_type(ret_type) and not self.is_fresh_fn(stmt.expr):
            self.emit("forge_closure_inc(__forge_ret.env);")
        if is_union_type(ret_type) and self.expr_type(stmt.expr) == ret_type \
                and not self.is_fresh_union(stmt.expr):
            copy = self.union_copy_stmt("__forge_ret", ret_type)
            if copy:
                self.emit(copy)
        if self.is_enum_type(ret_type) and self.expr_type(stmt.expr) == ret_type \
                and not self.is_fresh_enum(stmt.expr):
            copy = self.enum_copy_stmt("__forge_ret", ret_type)
            if copy:
                self.emit(copy)

    def _emit_return_ensures(self, stmt):
        fn_obj = self._current_contract_fn
        if fn_obj is not None and \
                getattr(fn_obj, "ensures", None) is not None and \
                not getattr(stmt, "_contract_proved", False):
            from .contracts import display_name, ensures_msg
            self.emit_contract_check(
                fn_obj.ensures,
                self.c_str_literal(ensures_msg(
                    display_name(fn_obj), fn_obj.ensures)),
                ensures=True,
                blame_types=dict(
                    list(fn_obj.params)
                    + [("result", fn_obj.ret)]))


    def _gen_defer(self, stmt, ret_type):
        # Record only: the call is emitted at the enclosing
        # block's exit (or at any earlier return, break, or
        # continue that abandons the block), LIFO.
        self.defer_stack[-1].append(stmt.call)


    def _gen_expr_stmt(self, stmt, ret_type):
        call = stmt.expr
        if isinstance(call, A.Call):
            handler = _EXPR_STMT_BUILTIN_HANDLERS.get(call.name)
            if handler is not None:
                handler(self, call)
                return
        self.emit(f"{self.gen_expr(stmt.expr)};")

    def _gen_expr_stmt_assert(self, call):
        if self.freestanding:
            # Top-500 #60 (D1): the message is a string
            # literal (checker-enforced); it lowers to a
            # static C string, never a heap value. Route
            # through forge_fail (code 2) instead of the
            # hosted fprintf/exit, which do not exist here.
            if not isinstance(call.args[1], A.StrLit):
                raise ForgeError("assert() message must be a string literal "
                                 "in freestanding mode",
                                 call.args[1].line, call.args[1].col)
            cond = self.gen_expr(call.args[0])
            self.emit(f"if (!({cond})) {{ forge_fail({self.c_str_literal(call.args[1].value)}, FORGE_FAIL_ASSERT); }}")
            return
        cond = self.gen_expr(call.args[0])
        msg = self.gen_expr(call.args[1])
        if self.is_fresh_str(call.args[1]):
            # Builtin-arg temp leak fix (§13): bind the
            # fresh message INSIDE the failure branch — it
            # must not be evaluated when the assertion
            # passes (it may have side effects).
            self.assign_counter += 1
            n = self.assign_counter
            # #47 backtraces: print the call chain after
            # the message (debug only).
            bt = " forge_bt_print();" if self.debug else ""
            self.emit(f"if (!({cond})) {{ char *__forge_msg{n} = {msg}; fprintf(stderr, \"qasida: assertion failed: %s\\n\", __forge_msg{n});{bt} forge_free_str(__forge_msg{n}); exit(1); }}")
        else:
            bt = " forge_bt_print();" if self.debug else ""
            self.emit(f"if (!({cond})) {{ fprintf(stderr, \"qasida: assertion failed: %s\\n\", {msg});{bt} exit(1); }}")
        return


    def _gen_expr_stmt_print(self, call):
        self.gen_print(call)


    def _gen_expr_stmt_push(self, call):
        from .fntypes import is_fn_type
        var_code = self.gen_expr(call.args[0])
        et = self.expr_type(call.args[1])
        val = self.gen_expr(call.args[1])
        if et == "str" and not self.is_fresh_str(call.args[1]):
            val = self.copy_str_code(val, call.args[1])
        if self.is_struct_type(et):
            if not self.is_fresh_struct(call.args[1]):
                tmp = f"__forge_pushv{self.assign_counter}"
                self.assign_counter += 1
                self.emit(f"{self._c_type(et)} {tmp} = {val};")
                self.emit_struct_own(tmp, et)
                val = tmp
            self.emit(f"forge_{self.struct_type_name(et)}_push(&{var_code}, {val});")
        elif self.is_array_type(et):
            # Nested push: gain a reference for the slot
            # (unless fresh), then grow + append inline
            # through a pointer (single evaluation of the
            # target, which may be a field access).
            if not self.is_fresh_array(call.args[1]):
                tmp = f"__forge_pusha{self.assign_counter}"
                self.assign_counter += 1
                self.emit(f"{self._c_type(et)} {tmp} = {val};")
                self.emit(f"forge_arr_inc({tmp}.ref);")
                val = tmp
            ptr = f"__forge_pp{self.assign_counter}"
            self.assign_counter += 1
            self.emit(f"{self._c_type(self.expr_type(call.args[0]))} *{ptr} = &{var_code};")
            elem_c = self._c_type(et)
            # Copy-on-write (batch-18 gap): the scalar push
            # helpers detach a shared array before growing
            # it, but this inline path used to realloc the
            # shared buffer in place — dangling the other
            # holders and double-freeing at scope exit.
            # Detach first, mirroring FORGE_ARRAY_HELPERS:
            # fresh buffer, copy slots gaining an inner
            # reference each (the free path decrements one
            # per slot, so the inc keeps the counts exact),
            # drop this holder's count on the old buffer
            # without freeing it — the other holders still
            # own it.
            ocap = f"__forge_ocap{self.assign_counter}"
            self.assign_counter += 1
            nbuf = f"__forge_nbuf{self.assign_counter}"
            self.assign_counter += 1
            li = f"__forge_li{self.assign_counter}"
            self.assign_counter += 1
            self.emit(f"if ({ptr}->ref && *{ptr}->ref > 1) {{")
            self.emit(f"    long long {ocap} = {ptr}->cap ? {ptr}->cap : 4;")
            self.emit(f"    {elem_c} *{nbuf} = ({elem_c} *)malloc(sizeof({elem_c}) * (size_t){ocap});")
            self.emit(f"    if (!{nbuf}) forge_fail(\"out of memory\", FORGE_FAIL_OOM);")
            self.emit(f"    for (long long {li} = 0; {li} < {ptr}->len; {li}++) {{ {nbuf}[{li}] = {ptr}->data[{li}]; forge_arr_inc({nbuf}[{li}].ref); }}")
            self.emit(f"    (*{ptr}->ref)--;")
            self.emit(f"    {ptr}->data = {nbuf}; {ptr}->cap = {ocap}; {ptr}->ref = forge_arr_ref_new();")
            self.emit("}")
            ncap = f"__forge_ncap{self.assign_counter}"
            self.assign_counter += 1
            self.emit(f"if ({ptr}->len >= {ptr}->cap) {{")
            self.emit(f"    long long {ncap} = {ptr}->cap ? {ptr}->cap * 2 : 4;")
            self.emit(f"    {elem_c} *nd = ({elem_c} *)realloc({ptr}->data, sizeof({elem_c}) * (size_t){ncap});")
            self.emit('    if (!nd) forge_fail("out of memory", FORGE_FAIL_OOM);')
            self.emit(f"    {ptr}->data = nd; {ptr}->cap = {ncap};")
            self.emit("}")
            self.emit(f"{ptr}->data[{ptr}->len++] = {val};")
        elif is_fn_type(et):
            # Push a closure value (Top-500 #101): gain an env
            # reference for the slot unless the value is fresh,
            # then detach on shared (CoW) like the scalar
            # helpers — the detach loop incs each copied
            # slot's env, matching the array free path —
            # then grow and append.
            if not self.is_fresh_fn(call.args[1]):
                tmp = f"__forge_pushf{self.assign_counter}"
                self.assign_counter += 1
                self.emit(f"{self._c_type(et)} {tmp} = {val};")
                self.emit(f"forge_closure_inc({tmp}.env);")
                val = tmp
            ptr = f"__forge_pf{self.assign_counter}"
            self.assign_counter += 1
            ocap = f"__forge_pfo{self.assign_counter}"
            self.assign_counter += 1
            nbuf = f"__forge_pfn{self.assign_counter}"
            self.assign_counter += 1
            li = f"__forge_pfi{self.assign_counter}"
            self.assign_counter += 1
            ncap = f"__forge_pfc{self.assign_counter}"
            self.assign_counter += 1
            elem_c = self._c_type(et)
            self.emit(f"{self._c_type(self.expr_type(call.args[0]))} *{ptr} = &{var_code};")
            self.emit(f"if ({ptr}->ref && *{ptr}->ref > 1) {{")
            self.emit(f"    long long {ocap} = {ptr}->cap ? {ptr}->cap : 4;")
            self.emit(f"    {elem_c} *{nbuf} = ({elem_c} *)malloc(sizeof({elem_c}) * (size_t){ocap});")
            self.emit(f"    if (!{nbuf}) forge_fail(\"out of memory\", FORGE_FAIL_OOM);")
            self.emit(f"    for (long long {li} = 0; {li} < {ptr}->len; {li}++) {{ {nbuf}[{li}] = {ptr}->data[{li}]; forge_closure_inc({nbuf}[{li}].env); }}")
            self.emit(f"    (*{ptr}->ref)--;")
            self.emit(f"    {ptr}->data = {nbuf}; {ptr}->cap = {ocap}; {ptr}->ref = forge_arr_ref_new();")
            self.emit("}")
            self.emit(f"if ({ptr}->len >= {ptr}->cap) {{")
            self.emit(f"    long long {ncap} = {ptr}->cap ? {ptr}->cap * 2 : 4;")
            self.emit(f"    {elem_c} *nd = ({elem_c} *)realloc({ptr}->data, sizeof({elem_c}) * (size_t){ncap});")
            self.emit('    if (!nd) forge_fail("out of memory", FORGE_FAIL_OOM);')
            self.emit(f"    {ptr}->data = nd; {ptr}->cap = {ncap};")
            self.emit("}")
            self.emit(f"{ptr}->data[{ptr}->len++] = {val};")
        else:
            self.emit(f"{PUSH_FN[et]}(&{var_code}, {val});")


    def _gen_expr_stmt_reserve(self, call):
        # reserve(xs, n): runtime helper per element type; the
        # checker has already limited v1 to int/float/bool/str.
        et = self.expr_type(call.args[0])[1:-1]
        fn = {"int": "forge_int_reserve", "float": "forge_float_reserve",
              "bool": "forge_bool_reserve", "str": "forge_str_reserve"}[et]
        var_code = self.gen_expr(call.args[0])
        cap = self.gen_expr(call.args[1])
        self.emit(f"{fn}(&{var_code}, {cap});")


    def _gen_expr_stmt_fail(self, call):
        if self.freestanding:
            # Top-500 #60 (D1): the message is a string
            # literal (checker-enforced); it lowers to a
            # static C string. No task panic, no try_call
            # handler here — spawn and try_call are both
            # rejected freestanding — just forge_fail
            # (code 1), which halts (stage A) and dumps
            # (stage C).
            if not isinstance(call.args[0], A.StrLit):
                raise ForgeError("fail() message must be a string literal "
                                 "in freestanding mode",
                                 call.args[0].line, call.args[0].col)
            self.emit(f"forge_fail({self.c_str_literal(call.args[0].value)}, FORGE_FAIL_USER);")
            return
        # Top-500 #44: fail() stays fatal on the main thread,
        # but on a spawned task's thread it ends just that
        # task — the panic is printed and counted, the thread
        # exits, and the spawning scope joins normally. The
        # program observes the count with panicked_tasks().
        msg = self.gen_expr(call.args[0])
        if self.is_fresh_str(call.args[0]):
            # Builtin-arg temp leak fix (§13): bind the
            # fresh message before the branch (fail never
            # returns, so eager evaluation changes nothing)
            # and free it in each branch before exiting.
            self.assign_counter += 1
            n = self.assign_counter
            self.emit(f"char *__forge_msg{n} = {msg};")
            msg = f"__forge_msg{n}"
            mfree = f"forge_free_str(__forge_msg{n});"
        else:
            mfree = None
        # Top-500 #48: a live try_call handler catches this
        # fail() first — copy the message into the handler's
        # slot and longjmp back into try_call (no print, no
        # panicked_tasks bump, no exit). Otherwise today's
        # behaviour below, byte-identically. forge_fail is
        # untouched (only fail() is caught in v1).
        self.assign_counter += 1
        hn = self.assign_counter
        self.emit(f"ForgeHandler *__forge_h{hn} = forge_handler_top();")
        self.emit(f"if (__forge_h{hn}) {{")
        self.indent += 1
        # #47 backtraces: a caught failure still prints its
        # call chain in a debug build (debuggability); the
        # catch path then truncates the stack so a later
        # failure's trace shows only its own frames.
        if self.debug:
            self.emit("forge_bt_print();")
        self.emit(f"__forge_h{hn}->msg = forge_copy_str({msg});")
        if mfree:
            self.emit(mfree)
        self.emit(f"longjmp(__forge_h{hn}->jb, 1);")
        self.indent -= 1
        self.emit("}")
        self.emit("if (forge_in_task) {")
        self.indent += 1
        self.emit(f'fprintf(stderr, "qasida: task panicked: %s\\n", {msg});')
        # #47 backtraces: print this task's call chain
        # after the panic message (debug only).
        if self.debug:
            self.emit("forge_bt_print();")
        if mfree:
            self.emit(mfree)
        self.emit("__atomic_add_fetch(&forge_panicked_total, 1, __ATOMIC_SEQ_CST);")
        self.emit("pthread_exit(NULL);")
        self.indent -= 1
        self.emit("} else {")
        self.indent += 1
        self.emit(f'fprintf(stderr, "qasida: %s\\n", {msg});')
        # #47 backtraces: print the call chain after the
        # message (debug only).
        if self.debug:
            self.emit("forge_bt_print();")
        if mfree:
            self.emit(mfree)
        self.emit("exit(1);")
        self.indent -= 1
        self.emit("}")
        return


    def _gen_expr_stmt_fail_compile(self, call):
        # Slice 5 driver builtin: compile-time error, with
        # the CLI's "qasida: error: " prefix.
        code = self.gen_expr(call.args[0])
        if self.is_fresh_str(call.args[0]):
            # Builtin-arg temp leak fix (§13).
            self.assign_counter += 1
            n = self.assign_counter
            self.emit(f"char *__forge_msg{n} = {code};")
            self.emit(f'fprintf(stderr, "qasida: error: %s\\n", __forge_msg{n});')
            self.emit(f"forge_free_str(__forge_msg{n});")
        else:
            self.emit(f'fprintf(stderr, "qasida: error: %s\\n", {code});')
        self.emit("exit(1);")


    def _gen_expr_stmt_eprintln(self, call):
        # Slice 5 driver builtin: stderr line, no exit.
        # Builtin-arg temp leak fix (§13): the print-temp
        # pattern (see gen_print) — a fresh str arg is
        # bound, printed, freed.
        code = self.gen_expr(call.args[0])
        if self.expr_type(call.args[0]) == "str" and self.is_fresh_str(call.args[0]):
            self.assign_counter += 1
            n = self.assign_counter
            self.emit(f'{{ char *__forge_print{n} = {code}; fprintf(stderr, "%s\\n", __forge_print{n}); forge_free_str(__forge_print{n}); }}')
        else:
            self.emit(f'fprintf(stderr, "%s\\n", {code});')


    # Push-loop idiom recognition (perf slice, 1 Jan 2027): the
    # counted loop that builds a fresh scalar array element by
    # element --
    #   let mut xs: [int] = []; let mut i: int = 0;
    #   while i <= n { push(xs, v); i = i + 1; }
    # -- pays per element a capacity compare, a refcount atomic
    # load, a weak-table liveness load and a checked increment
    # (profiled ~14 instructions/element on the frozen sieve),
    # plus geometric realloc copying. The shape is recognised
    # in gen_block (the lets are emitted normally first, so the
    # arrays are fresh, unshared and weak-free by construction)
    # and lowered to one fill() allocation: an invariant value
    # fills directly (memset / doubling memcpy in the runtime),
    # a value mentioning the counter fills with zeros and the
    # loop becomes plain index stores into the pre-sized
    # buffer. Semantics preserved exactly: the final counter
    # value equals the element count in both spellings, a
    # non-positive count leaves the empty array untouched (the
    # invariant value is not evaluated, as in the loop), the
    # inclusive count's +1 is overflow-checked in safe mode,
    # and per-iteration value traps fire in the same order.
    # Anything outside the shape (calls, shared/aliased arrays,
    # [str]/struct elements, labels, loopproof guards) keeps
    # the ordinary push loop. The hosted compiler mirrors this
    # emission byte-for-byte (cg_pushfill_* in
    # examples/selfhost_codegen.fg).
    def _pushfill_scan(self, expr, targets, counter):
        """(pure, uses_counter): pure = literals, vars, arithmetic,
        casts and indexing only -- no calls, no operator-method
        stamps, and no mention of a target array (its length and
        contents change across the original loop)."""
        if isinstance(expr, (A.IntLit, A.FloatLit, A.BoolLit)):
            return (True, False)
        if isinstance(expr, A.Var):
            if expr.name in targets:
                return (False, False)
            return (True, expr.name == counter)
        if isinstance(expr, A.BinOp) and not getattr(expr, "resolved", None):
            lok, lu = self._pushfill_scan(expr.left, targets, counter)
            rok, ru = self._pushfill_scan(expr.right, targets, counter)
            return (lok and rok, lu or ru)
        if isinstance(expr, A.UnaryOp) and not getattr(expr, "resolved", None):
            return self._pushfill_scan(expr.expr, targets, counter)
        if isinstance(expr, A.Cast):
            return self._pushfill_scan(expr.expr, targets, counter)
        if isinstance(expr, A.Index):
            bok, bu = self._pushfill_scan(expr.base, targets, counter)
            iok, iu = self._pushfill_scan(expr.index, targets, counter)
            return (bok and iok, bu or iu)
        return (False, False)

    def _pushfill_match(self, stmts, idx):
        """Match the push-loop idiom ending at stmts[idx] (a While);
        the array/counter lets must immediately precede it.
        Returns (counter, inclusive, bound, pushes) where pushes
        is [(name, elem, value, varying)], or None."""
        stmt = stmts[idx]
        if not isinstance(stmt, A.While) or getattr(stmt, "label", None):
            return None
        if getattr(stmt, "has_walrus", False):
            return None
        if (id(stmt) in self._fix1_guards or id(stmt) in self._hoists
                or id(stmt) in self._ivdep_loops):
            return None
        cond = stmt.cond
        if not (isinstance(cond, A.BinOp) and cond.op in ("<", "<=")
                and isinstance(cond.left, A.Var)
                and not getattr(cond, "resolved", None)):
            return None
        counter = cond.left.name
        body = stmt.body.stmts if isinstance(stmt.body, A.Block) else []
        if len(body) < 2:
            return None
        inc = body[-1]
        if not (isinstance(inc, A.Assign) and inc.name == counter
                and isinstance(inc.expr, A.BinOp) and inc.expr.op == "+"
                and isinstance(inc.expr.left, A.Var)
                and inc.expr.left.name == counter
                and isinstance(inc.expr.right, A.IntLit)
                and inc.expr.right.value == 1):
            return None
        pushes = []
        for s in body[:-1]:
            if not (isinstance(s, A.ExprStmt) and isinstance(s.expr, A.Call)
                    and s.expr.name == "push" and len(s.expr.args) == 2
                    and isinstance(s.expr.args[0], A.Var)):
                return None
            pushes.append([s.expr.args[0].name, None, s.expr.args[1], False])
        names = [p[0] for p in pushes]
        if len(set(names)) != len(names) or counter in names:
            return None
        # Walk back over the immediately preceding lets: each must
        # be a target array (mut, [int]/[float]/[bool], empty
        # literal) or the counter (mut int = 0).
        found = {}
        j = idx - 1
        while j >= 0 and isinstance(stmts[j], A.Let) and not stmts[j].rebind:
            let = stmts[j]
            if let.name in found or not let.mutable:
                break
            if (let.name in names and let.ann in ("[int]", "[float]", "[bool]")
                    and isinstance(let.expr, A.ArrayLit)
                    and not let.expr.elems):
                found[let.name] = let.ann[1:-1]
            elif (let.name == counter and let.ann in (None, "int")
                    and isinstance(let.expr, A.IntLit)
                    and let.expr.value == 0):
                found[let.name] = "int"
            else:
                break
            j -= 1
        if set(found) != set(names) | {counter}:
            return None
        targets = set(names)
        ok, uses = self._pushfill_scan(cond.right, targets, counter)
        if not ok or uses:
            return None
        for p in pushes:
            p[1] = found[p[0]]
            ok, uses = self._pushfill_scan(p[2], targets, counter)
            if not ok:
                return None
            p[3] = uses
        return (counter, cond.op == "<=", cond.right, pushes)

    def _gen_pushfill(self, match, stmt):
        counter, inclusive, bound, pushes = match
        self._check_cache = {}
        self._facts = {}
        n = self.assign_counter
        self.assign_counter += 1
        cnt = f"__forge_pushfill{n}"
        bnd = cnt + "_b"
        self.emit("{")
        self.indent += 1
        self.emit(f"long long {bnd} = {self.gen_expr(bound)};")
        if inclusive:
            if self.mode == "safe" and not self.no_overflow_checks:
                plus = f"forge_add_loc({bnd}, 1LL{self.trap_loc_args(stmt)})"
            else:
                plus = f"({bnd} + 1LL)"
            self.emit(f"long long {cnt} = {bnd} < 0LL ? 0LL : {plus};")
        else:
            self.emit(f"long long {cnt} = {bnd} > 0LL ? {bnd} : 0LL;")
        zero = {"int": "0LL", "float": "0.0", "bool": "false"}
        for name, elem, value, varying in pushes:
            if varying:
                self.emit(f"forge_{elem}_array_free({name});")
                self.emit(f"{name} = forge_fill_{elem}({cnt}, {zero[elem]});")
            else:
                self.emit(f"if ({cnt} > 0LL) {{")
                self.indent += 1
                self.emit(f"forge_{elem}_array_free({name});")
                self.emit(f"{name} = forge_fill_{elem}({cnt}, "
                          f"{self.gen_expr(value)});")
                self.indent -= 1
                self.emit("}")
        if any(p[3] for p in pushes):
            self.emit(f"for ({counter} = 0LL; {counter} < {cnt}; "
                      f"{counter}++) {{")
            self.indent += 1
            for name, elem, value, varying in pushes:
                if varying:
                    self.emit(f"{name}.data[{counter}] = "
                              f"{self.gen_expr(value)};")
            self.indent -= 1
            self.emit("}")
        else:
            self.emit(f"{counter} = {cnt};")
        self.indent -= 1
        self.emit("}")
        self._facts = {}

    def _gen_expr_stmt_pin(self, call):
        # Pinning is compile-time only (Top-500 #34): the
        # checker enforces immovability, so there is no
        # runtime effect and no code to emit.
        return



_STMT_HANDLERS = {
    A.Block: CodegenStmtMixin._gen_block,
    A.Let: CodegenStmtMixin._gen_let,
    A.Assign: CodegenStmtMixin._gen_assign,
    A.FieldAssign: CodegenStmtMixin._gen_field_assign,
    A.IndexAssign: CodegenStmtMixin._gen_index_assign,
    A.Match: CodegenStmtMixin._gen_match,
    A.Spawn: CodegenStmtMixin._gen_spawn,
    A.If: CodegenStmtMixin._gen_if,
    A.Break: CodegenStmtMixin._gen_break,
    A.Continue: CodegenStmtMixin._gen_continue,
    A.While: CodegenStmtMixin._gen_while,
    A.For: CodegenStmtMixin._gen_for,
    A.ParallelFor: CodegenStmtMixin._gen_for,
    A.Scope: CodegenStmtMixin._gen_scope,
    A.Return: CodegenStmtMixin._gen_return,
    A.Defer: CodegenStmtMixin._gen_defer,
    A.ExprStmt: CodegenStmtMixin._gen_expr_stmt,
}

_EXPR_STMT_BUILTIN_HANDLERS = {
    "assert": CodegenStmtMixin._gen_expr_stmt_assert,
    "print": CodegenStmtMixin._gen_expr_stmt_print,
    "println": CodegenStmtMixin._gen_expr_stmt_print,
    "push": CodegenStmtMixin._gen_expr_stmt_push,
    "reserve": CodegenStmtMixin._gen_expr_stmt_reserve,
    "fail": CodegenStmtMixin._gen_expr_stmt_fail,
    "fail_compile": CodegenStmtMixin._gen_expr_stmt_fail_compile,
    "eprintln": CodegenStmtMixin._gen_expr_stmt_eprintln,
    "pin": CodegenStmtMixin._gen_expr_stmt_pin,
}
