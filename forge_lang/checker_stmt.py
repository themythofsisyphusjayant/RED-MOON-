"""Statement checking mixin for Qasida Checker (extracted from checker.py)."""

from . import ast_nodes as A
from .checker_common import (
    C_KEYWORDS,
    EXPR_BUILTINS,
    SCALARS,
    STMT_BUILTINS,
    cast_hint,
    elem_type,
    suggest,
)
from .errors import ForgeError
from .fntypes import is_fn_type
from .generics import parse_generic
from .readonly import deep_readonly, is_readonly
from .sizedarrays import is_sized_array, sized_len
from .unions import is_union_type, union_members


class CheckerStmtMixin:
    """Statement checking (check_stmt, check_stmt_builtin), inherited by Checker."""

    def check_stmt(self, stmt):
        handler = _STMT_HANDLERS.get(type(stmt))
        if handler is None:
            raise ForgeError(f"unsupported statement {type(stmt).__name__}", stmt.line, stmt.col)
        handler(self, stmt)

    def check_stmt_builtin(self, call):
        # Top-500 #105: named arguments are only supported for user
        # functions in v1 — the checker has no parameter names to
        # resolve against for a builtin.
        if any(isinstance(a, A.NamedArg) for a in call.args):
            raise ForgeError("named arguments are only supported for "
                             "user functions in v1",
                             call.line, call.col)
        handler = _STMT_BUILTIN_HANDLERS.get(call.name)
        if handler is not None:
            handler(self, call)

    def _check_yield(self, stmt):
        # Top-500 #74: unreachable — resolve_generators in
        # check() desugars every Yield before check_stmt sees
        # one. A Yield here means a new statement-list walker
        # was added without going through the transform.
        raise ForgeError("internal error: unresolved yield",
                         stmt.line, stmt.col)


    def _check_nested_fn(self, stmt):
        # Top-500 #77: unreachable — _check_stmts desugars
        # every NestedFn before check_stmt sees one. A
        # NestedFn here means a new statement-list walker
        # was added without going through _check_stmts.
        raise ForgeError("internal error: unresolved nested function",
                         stmt.line, stmt.col)


    def _check_comptime_if(self, stmt):
        # Top-500 #70: unreachable — _check_stmts splices
        # every ComptimeIf before check_stmt sees it. A
        # ComptimeIf here means a new statement-list walker
        # was added without going through _check_stmts.
        raise ForgeError("internal error: unresolved comptime if",
                         stmt.line, stmt.col)


    def _check_block(self, stmt):
        self.check_block(stmt)


    def _check_let(self, stmt):
        if stmt.name in C_KEYWORDS:
            raise ForgeError(f"'{stmt.name}' is a C keyword and cannot be used as a "
                             f"variable name; rename it", stmt.line, stmt.col)
        # Top-500 #494: a name already in this scope is a
        # rebind, not a duplicate — decided after the RHS is
        # checked (it still reads the OLD binding). EXCEPT a
        # loop variable: the For handler checks the body in
        # the loop-var scope, and `let i = i + 1` inside a
        # `for i` body would miscompile in C (the initializer
        # reads the new variable, not the loop var — the same
        # pre-existing trap as nested-block shadows that read
        # the shadowed name). Loop-var shadowing keeps the
        # old duplicate error; the hosted checker still
        # accepts it (pre-existing divergence, documented
        # in the #494 entry).
        old_entry = self.scopes[-1].get(stmt.name)
        if (old_entry is not None
                and (id(self.scopes[-1]), stmt.name) in self._loop_var_entries):
            raise ForgeError(f"variable '{stmt.name}' is already defined in this scope",
                             stmt.line, stmt.col)
        t = self.check_expr(stmt.expr)
        if stmt.ann is None:
            self._check_let_inferred_void(stmt, t)
        else:
            t = self._check_let_annotated(stmt, t)
        if old_entry is not None:
            self._check_let_rebind(stmt, old_entry, t)
            stmt.rebind = True
        self.scopes[-1][stmt.name] = (t, stmt.mutable)
        # A fresh binding is never moved, even when it shadows
        # an outer variable that was moved (move v2).
        self.moved.discard(stmt.name)
        # A fresh binding is never pinned either (pin v1):
        # shadowing a pinned outer variable pins nothing.
        self.pinned.discard(stmt.name)
        self.moved_fields = {p for p in self.moved_fields
                             if not p.startswith(stmt.name + ".")}
        if (isinstance(stmt.expr, A.ArrayLit) and not stmt.expr.elems
                and stmt.ann is None and not stmt.rebind):
            # Empty literal, no annotation: its element type is
            # unresolved until a constraining use resolves it
            # (or check_func reports it at the end of the body).
            self.unresolved[(id(self.scopes[-1]), stmt.name)] = stmt

    def _check_let_inferred_void(self, stmt, t):
        # void is no value: it is allowed only as a function or method
        # return type. Binding it (or a composite containing it) would
        # compile to invalid C downstream, so fail here instead.
        if t == "void":
            if isinstance(stmt.expr, A.Call):
                raise ForgeError(f"function '{stmt.expr.name}' returns void and has "
                                 f"no value to bind; call it as a statement instead",
                                 stmt.line, stmt.col)
            if isinstance(stmt.expr, A.MethodCall):
                raise ForgeError(f"method '{stmt.expr.method}' returns void and has "
                                 f"no value to bind; call it as a statement instead",
                                 stmt.line, stmt.col)
            raise ForgeError("void has no value to bind",
                             stmt.line, stmt.col)
        if "?" not in t and not self.valid_type(t):
            raise ForgeError(f"type '{t}' contains void, which has no value",
                             stmt.line, stmt.col)

    def _check_let_annotated(self, stmt, t):
        if (isinstance(stmt.expr, A.Var)
                and self._resolve_empty(stmt.expr.name, stmt.ann)):
            # An annotated let constrains an unresolved array value.
            t = stmt.ann
        if not self.valid_type(stmt.ann) or stmt.ann == "void":
            raise ForgeError(f"unknown type '{stmt.ann}'"
                             f"{suggest(stmt.ann, list(SCALARS) + list(self.structs) + list(self.enums))}",
                             stmt.line, stmt.col)
        # Fill a generic-enum placeholder from the annotation.
        filled = self.fill_placeholder(t, stmt.ann)
        if filled != t:
            if isinstance(stmt.expr, (A.Call, A.StructLit)):
                stmt.expr.concrete_type = filled
            t = filled
        elif isinstance(stmt.expr, A.Var) and stmt.expr.name in self.enum_variants:
            enum_name = self.enum_variants[stmt.expr.name]
            if parse_generic(stmt.ann) and parse_generic(stmt.ann)[0] == enum_name:
                t = stmt.ann
        if t != stmt.ann:
            if (not (isinstance(stmt.expr, A.ArrayLit) and not stmt.expr.elems
                     and stmt.ann.startswith("[") and not (is_sized_array(stmt.ann) and sized_len(stmt.ann) > 0))
                    and not self.accepts(t, stmt.ann, stmt.expr)
                    and not self._sized_literal_ok(stmt.expr, stmt.ann)):
                raise ForgeError(self._literal_fit_msg(stmt.expr, stmt.ann)
                                 or f"variable '{stmt.name}' is declared {stmt.ann} "
                                 f"but initialised with {t}{cast_hint(t, stmt.ann)}",
                                 stmt.line, stmt.col)
            t = stmt.ann
        return t

    def _check_let_rebind(self, stmt, old_entry, t):
        # Top-500 #494: same-scope shadowing. Same type only in v1.
        if stmt.name in self.pinned:
            raise ForgeError(f"cannot shadow pinned variable '{stmt.name}' "
                             f"(pin forbids replacing the value; change it "
                             f"in place through its fields or indexes)",
                             stmt.line, stmt.col)
        if (isinstance(stmt.expr, A.ArrayLit) and not stmt.expr.elems
                and stmt.ann is None):
            raise ForgeError("cannot infer the element type of an empty array "
                             "literal; add an annotation, e.g. let x: [int] = []",
                             stmt.line, stmt.col)
        if t != old_entry[0]:
            raise ForgeError(f"cannot shadow '{stmt.name}' with a different type "
                             f"in v1 (was {old_entry[0]}, now {t}); declare it in "
                             f"a nested block or use a new name",
                             stmt.line, stmt.col)


    def _check_assign(self, stmt):
        vt, mutable = self.lookup(stmt.name, stmt.line, stmt.col)
        if not mutable:
            raise ForgeError(f"cannot assign to immutable variable '{stmt.name}' "
                             f"(declare it with 'let mut')", stmt.line, stmt.col)
        if self._lambda_frames:
            # Assignment to a captured binding (Top-500 #101,
            # CL-C3): closures capture by value and the binding
            # is read-only inside the lambda in v1. A name
            # resolving outside the innermost frame's boundary
            # is a capture of that lambda.
            scope_idx = self._scope_index_for(stmt.name)
            if (scope_idx is not None
                    and scope_idx < self._lambda_frames[-1]["boundary"]):
                raise ForgeError(f"cannot assign to captured variable '{stmt.name}' "
                                 f"(closures capture by value; captured variables "
                                 f"are read-only in v1)",
                                 stmt.line, stmt.col)
        if stmt.name in self.pinned:
            raise ForgeError(f"cannot reassign pinned variable '{stmt.name}' "
                             f"(pin forbids replacing the value; change it "
                             f"in place through its fields or indexes)",
                             stmt.line, stmt.col)
        et = self.check_expr(stmt.expr)
        if self._resolve_empty(stmt.name, et):
            vt, _m = self.lookup(stmt.name, stmt.line, stmt.col)
        if not self.accepts(et, vt, stmt.expr) and not self._sized_literal_ok(stmt.expr, vt):
            if not (isinstance(stmt.expr, A.ArrayLit) and not stmt.expr.elems
                    and vt.startswith("[") and not (is_sized_array(vt) and sized_len(vt) > 0)):
                raise ForgeError(self._literal_fit_msg(stmt.expr, vt)
                                 or f"cannot assign {et} to {vt} variable '{stmt.name}'"
                                 f"{cast_hint(et, vt)}",
                                 stmt.line, stmt.col)
        # Reassignment revives a moved variable: the new value
        # is fresh, so later uses (and scope-end frees) see it
        # as live again (move v2; codegen resets the flag too).
        self.moved.discard(stmt.name)
        self.moved_fields = {p for p in self.moved_fields
                             if not p.startswith(stmt.name + ".")}


    def _check_field_assign(self, stmt):
        # Outermost variable must be mutable; field type comes from
        # checking the target FieldAccess expression itself.
        node = stmt.target
        while isinstance(node, A.FieldAccess):
            node = node.base
        if not isinstance(node, A.Var):
            raise ForgeError("field assignment target must start from a variable",
                             stmt.line, stmt.col)
        _vt, mutable = self.lookup(node.name, stmt.line, stmt.col)
        # Deep readonly: assigning a field of (or through) a
        # readonly struct view rejects with the readonly
        # message, not the immutable-variable one -- the fix
        # is a mut parameter, not 'let mut'. Walk the chain
        # types without checking expressions (the target check
        # below does that); a promoted field stops the walk
        # and only the root verdict stands.
        chain = []
        walk = stmt.target
        while isinstance(walk, A.FieldAccess):
            chain.append(walk.field)
            walk = walk.base
        chain.reverse()
        cur = _vt
        for fname in chain[:-1]:
            fields = self.struct_fields_for(cur)
            if fields is None or fname not in fields:
                cur = None
                break
            ft = fields[fname]
            if is_readonly(cur):
                ft = deep_readonly(ft, deepen=self._deepen_type)
            cur = ft
        if cur is not None and is_readonly(cur):
            raise ForgeError(f"cannot assign through a readonly view {cur} "
                             f"(declare the parameter mut to write through it)",
                             stmt.line, stmt.col)
        if not mutable:
            raise ForgeError(f"cannot assign to a field of immutable variable "
                             f"'{node.name}' (declare it with 'let mut')",
                             stmt.line, stmt.col)
        # Assigning a field revives it after a field move, so
        # the target check alone must not reject a moved field;
        # the value check below still rejects a moved field
        # used as the new value (move v2).
        target_path = self._field_path(stmt.target)
        self._moved_field_target = target_path
        # An in-place field write is not a use of the pinned
        # value: the struct stays put, only the field changes
        # (pin v1).
        self._pinned_write_root = node.name
        try:
            ft = self.check_expr(stmt.target)
        finally:
            self._moved_field_target = None
            self._pinned_write_root = None
        # #111: a promoted target rewrites to its explicit
        # path during checking; revive that path.
        target_path = self._field_path(stmt.target) or target_path
        vt2 = self.check_expr(stmt.expr)
        if (isinstance(stmt.expr, A.Var)
                and self._resolve_empty(stmt.expr.name, ft)):
            # Storing an unresolved array into a concretely typed
            # field resolves it to the field's type.
            vt2 = ft
        if vt2 != ft and not self._sized_literal_ok(stmt.expr, ft):
            raise ForgeError(f"cannot assign {vt2} to field of type {ft}"
                             f"{cast_hint(vt2, ft)}",
                             stmt.line, stmt.col)
        if target_path is not None:
            # Assigning a whole intermediate struct revives
            # its fields too (Top-500 #40): replacing o.inner
            # replaces o.inner.vals, so a moved field under
            # the target is live again, not just the target.
            self.moved_fields = {p for p in self.moved_fields
                                 if p != target_path
                                 and not p.startswith(target_path + ".")}


    def _check_index_assign(self, stmt):
        base = stmt.base.base
        if isinstance(base, A.Var):
            # Writing through a moved array's stale pointer
            # is a use-after-move (Top-500 #40): the buffer
            # now belongs to the moved-to binding.
            if base.name in self.moved:
                raise ForgeError(f"use of moved value '{base.name}'",
                                 stmt.line, stmt.col)
            vt, _mutable = self.lookup(base.name, stmt.line, stmt.col)
            # Top-500 #77 (p6 fix): a write-only captured
            # array element never runs through the Var
            # branch of check_expr, so record the capture
            # here — otherwise the lambda's env has no slot
            # for the array and the C compile fails with
            # `'buf' undeclared` in the lambda.
            self._record_capture(base.name)
            et = elem_type(vt, deepen=self._deepen_type)
        elif isinstance(base, A.FieldAccess):
            # e.g. m.vals[i] = v — array contents, not a rebinding,
            # so mutability of the struct variable is not required.
            # An in-place index write into a pinned struct's
            # array field is not a use of the pinned value.
            self._pinned_write_root = self._access_root(base)
            try:
                vt = self.check_expr(base)
            finally:
                self._pinned_write_root = None
            et = elem_type(vt, deepen=self._deepen_type)
        elif isinstance(base, A.Index):
            # Chained index assignment (m[i][j] = v): the inner
            # index yields the array being assigned into.
            self._pinned_write_root = self._access_root(base)
            try:
                vt = self.check_expr(base)
            finally:
                self._pinned_write_root = None
            et = elem_type(vt, deepen=self._deepen_type)
        else:
            raise ForgeError("index assignment target must be a variable or a field",
                             stmt.line, stmt.col)
        if is_readonly(vt):
            raise ForgeError(f"cannot assign through a readonly view {vt} "
                             f"(declare the parameter mut to write through it)",
                             stmt.line, stmt.col)
        if vt == "str":
            raise ForgeError("cannot assign to a string index; strings are immutable",
                             stmt.line, stmt.col)
        if et is None:
            raise ForgeError(f"cannot index a non-array value of type {vt}",
                             stmt.line, stmt.col)
        it = self.check_expr(stmt.base.index)
        if it != "int":
            raise ForgeError("array index must be int", stmt.line, stmt.col)
        vt2 = self.check_expr(stmt.expr)
        if (isinstance(base, A.Var) and "?" not in vt2
                and self._resolve_empty(base.name, f"[{vt2}]")):
            # Storing a concrete element through an unresolved
            # array resolves it to an array of that element type.
            et = vt2
        if vt2 != et and not self.accepts(vt2, et, stmt.expr):
            # Element write, like push(): fn-row subtyping
            # into the declared element type is sound.
            raise ForgeError(f"cannot assign {vt2} to element of type {et}"
                             f"{cast_hint(vt2, et)}",
                             stmt.line, stmt.col)


    def _check_match_arm(self, body, before_moved, before_fields, before_pinned, scope=None):
        self.moved = set(before_moved)
        self.moved_fields = set(before_fields)
        self.pinned = set(before_pinned)
        if scope is not None:
            self.scopes.append(scope)
        try:
            self.branch_depth += 1
            try:
                self.check_block(body)
            finally:
                self.branch_depth -= 1
        finally:
            if scope is not None:
                self.scopes.pop()
        return (set(self.moved), set(self.moved_fields), set(self.pinned))

    def _check_match(self, stmt):
        # Top-500 #77 (F4A): a nested fn in a match arm is a
        # named error, not silently desugared when the arm
        # body is checked below.
        for _pat, _body in stmt.arms:
            self._nestedfn_forbidden_scan(_body.stmts, "match arms")
        et = self.check_expr(stmt.expr)
        before = (set(self.moved), set(self.moved_fields), set(self.pinned))
        if is_union_type(et):
            self._check_match_union(stmt, et, before)
        elif et in ("int", "bool", "str") or self.struct_fields_for(et) is not None:
            self._check_match_value(stmt, et, before)
        else:
            self._check_match_enum(stmt, et, before)

    def _check_match_union(self, stmt, et, before):
        members = union_members(et)
        member_set = set(members)
        seen = set()
        has_wildcard = False
        match_results = []
        for idx, (pat, body) in enumerate(stmt.arms):
            if pat.kind == "wildcard":
                has_wildcard = True
                if idx != len(stmt.arms) - 1:
                    raise ForgeError("match wildcard '_' must be the last arm",
                                     stmt.line, stmt.col)
                match_results.append(self._check_match_arm(body, *before))
                continue
            if pat.kind != "variant" or pat.value not in member_set:
                raise ForgeError(f"'{A.pattern_text(pat)}' is not a member of union '{et}'",
                                 stmt.line, stmt.col)
            if pat.value in seen:
                raise ForgeError(f"duplicate match arm '{pat.value}'",
                                 stmt.line, stmt.col)
            seen.add(pat.value)
            if pat.binding is None:
                raise ForgeError(f"member '{pat.value}' has a value; "
                                 f"write {pat.value}(name) => ...",
                                 stmt.line, stmt.col)
            match_results.append(
                self._check_match_arm(body, *before, scope={pat.binding: (pat.value, False)}))
        if not has_wildcard and seen != member_set:
            missing = sorted(member_set - seen)
            raise ForgeError(f"match is not exhaustive; missing: {', '.join(missing)}",
                             stmt.line, stmt.col)
        self.moved, self.moved_fields, self.pinned = self._join_moved(*before, match_results)

    def _check_match_value(self, stmt, et, before):
        # Top-500 #69: value patterns — int/bool/str literals and struct patterns.
        fields = self.struct_fields_for(et) or {}
        seen = set()
        has_wildcard = False
        match_results = []
        for idx, (pat, body) in enumerate(stmt.arms):
            if pat.kind == "wildcard":
                has_wildcard = True
                if idx != len(stmt.arms) - 1:
                    raise ForgeError("match wildcard '_' must be the last arm",
                                     stmt.line, stmt.col)
                match_results.append(self._check_match_arm(body, *before))
                continue
            key = self._value_pattern_key(pat, et, fields)
            if key in seen:
                raise ForgeError(f"duplicate match arm '{A.pattern_text(pat)}'",
                                 pat.line, pat.col)
            seen.add(key)
            scope = ({fp.value: (
                          deep_readonly(fields[fname],
                                        deepen=self._deepen_type)
                          if is_readonly(et) else fields[fname],
                          False)
                      for fname, fp in (pat.fields or [])
                      if fp.kind == "binding"}
                     if pat.kind == "struct" else None)
            match_results.append(self._check_match_arm(body, *before, scope=scope))
        if not has_wildcard and not (et == "bool"
                and seen == {("lit_bool", True), ("lit_bool", False)}):
            raise ForgeError(
                f"match on {et} is not exhaustive; a '_' arm is required",
                stmt.line, stmt.col)
        self.moved, self.moved_fields, self.pinned = self._join_moved(*before, match_results)

    def _check_match_enum(self, stmt, et, before):
        info = self.enum_info_for(et)
        if info is None:
            raise ForgeError(f"match needs an enum, union, int, bool, str, "
                             f"or struct value, got {et}",
                             stmt.line, stmt.col)
        _base, variant_info = info
        variants = set(variant_info.keys())
        seen = set()
        has_wildcard = False
        match_results = []
        for idx, (pat, body) in enumerate(stmt.arms):
            if pat.kind == "wildcard":
                has_wildcard = True
                if idx != len(stmt.arms) - 1:
                    raise ForgeError("match wildcard '_' must be the last arm",
                                     stmt.line, stmt.col)
                match_results.append(self._check_match_arm(body, *before))
                continue
            if pat.kind != "variant" or pat.value not in variants:
                raise ForgeError(f"'{A.pattern_text(pat)}' is not a variant of enum '{et}'"
                                 f"{suggest(A.pattern_text(pat), variants)}",
                                 stmt.line, stmt.col)
            if pat.value in seen:
                raise ForgeError(f"duplicate match arm '{pat.value}'", stmt.line, stmt.col)
            seen.add(pat.value)
            _tag, payload_type = variant_info[pat.value]
            if payload_type is None and pat.binding is not None:
                raise ForgeError(f"variant '{pat.value}' has no payload to bind",
                                 stmt.line, stmt.col)
            if payload_type is not None and pat.binding is None:
                raise ForgeError(f"variant '{pat.value}' has a payload; write {pat.value}(name) => ...",
                                 stmt.line, stmt.col)
            # Extraction from a readonly enum deepens the
            # payload, like a field read from a readonly
            # struct: V(xs) binds xs as readonly [int].
            bound = (self._deepen_type(payload_type)
                     if is_readonly(et) and payload_type is not None
                     else payload_type)
            scope = {pat.binding: (bound, False)} if pat.binding is not None else None
            match_results.append(self._check_match_arm(body, *before, scope=scope))
        # Top-500 #50: exhaustiveness verdict deferred to post-fixpoint pass.
        self._pending_matches[id(stmt)] = (
            self.current_fn.name if self.current_fn is not None else "",
            _base, frozenset(seen), has_wildcard)
        self.moved, self.moved_fields, self.pinned = self._join_moved(*before, match_results)


    def _check_spawn(self, stmt):
        if self.freestanding:
            raise ForgeError("spawn needs the hosted thread runtime "
                             "(not in freestanding v1)",
                             stmt.line, stmt.col)
        call = stmt.call
        if self._check_spawn_overload(stmt, call):
            return
        fn = self.funcs.get(call.name)
        if fn is None:
            raise ForgeError(f"spawn: undefined function '{call.name}'"
                             f"{suggest(call.name, self._func_display_names())}",
                             stmt.line, stmt.col)
        if fn.ret != "void":
            raise ForgeError("spawn: function must return void", stmt.line, stmt.col)
        # Top-500 #105: spawn's own arity path takes no named
        # arguments in v1.
        if any(isinstance(a, A.NamedArg) for a in call.args):
            raise ForgeError("named arguments are not supported in "
                             "spawn in v1",
                             stmt.line, stmt.col)
        if len(call.args) > 1:
            raise ForgeError("spawn: function must take 0 or 1 int argument",
                             stmt.line, stmt.col)
        if call.args and self.check_expr(call.args[0]) != "int":
            raise ForgeError("spawn: argument must be int", stmt.line, stmt.col)
        if len(fn.params) != len(call.args):
            raise ForgeError("spawn: argument count does not match function",
                             stmt.line, stmt.col)


    def _check_scope(self, stmt):
        if self.freestanding:
            raise ForgeError("scope needs the hosted thread runtime "
                             "(not in freestanding v1)",
                             stmt.line, stmt.col)
        # The block's lets are scoped to it, like any block.
        self.check_block(stmt.body)


    def _check_if(self, stmt):
        if self.check_expr(stmt.cond) != "bool":
            raise ForgeError("if condition must be bool", stmt.line, stmt.col)
        before_moved, before_fields = set(self.moved), set(self.moved_fields)
        before_pinned = set(self.pinned)
        self.branch_depth += 1
        try:
            self.check_block(stmt.then)
            then_moved, then_fields = set(self.moved), set(self.moved_fields)
            then_pinned = set(self.pinned)
            self.moved, self.moved_fields, self.pinned = before_moved, before_fields, before_pinned
            if stmt.els is not None:
                self.check_block(stmt.els)
                else_moved, else_fields = set(self.moved), set(self.moved_fields)
                else_pinned = set(self.pinned)
            else:
                else_moved, else_fields = before_moved, before_fields
                else_pinned = before_pinned
        finally:
            self.branch_depth -= 1
        self.moved, self.moved_fields, self.pinned = self._join_moved(
            before_moved, before_fields, before_pinned,
            [(then_moved, then_fields, then_pinned),
             (else_moved, else_fields, else_pinned)])


    def _check_while(self, stmt):
        if self.check_expr(stmt.cond) != "bool":
            raise ForgeError("while condition must be bool", stmt.line, stmt.col)
        before_moved, before_fields = set(self.moved), set(self.moved_fields)
        before_pinned = set(self.pinned)
        # Top-500 #62: labels shadow (choice 3) — an inner loop
        # may reuse an outer label name; innermost wins while
        # in scope (the stack holds only enclosing labels —
        # popped at loop end). No duplicate-label error.
        pushed_label = False
        if getattr(stmt, "label", None) is not None:
            self.label_stack.append(stmt.label)
            pushed_label = True
        self.loop_depth += 1
        # Top-500 #72: record this loop for the `continue`
        # ban (a walrus-while's re-read must not be skipped).
        self._loop_info.append((getattr(stmt, "label", None),
                                getattr(stmt, "has_walrus", False)))
        try:
            self.check_block(stmt.body)
            body_moved, body_fields = set(self.moved), set(self.moved_fields)
            body_pinned = set(self.pinned)
        finally:
            self.loop_depth -= 1
            self._loop_info.pop()
            if pushed_label:
                self.label_stack.pop()
        # Loop-back edge (Top-500 #40): the condition is
        # evaluated again after the body runs, so a value
        # the body moved is dead on the second evaluation —
        # re-check the condition against the post-body moved
        # set. Reassignment in the body revives the value,
        # so body_moved (post-body state) is exactly the set
        # that is dead at the next evaluation.
        saved_moved, saved_fields = self.moved, self.moved_fields
        self.moved, self.moved_fields = set(body_moved), set(body_fields)
        try:
            self.check_expr(stmt.cond)
        finally:
            self.moved, self.moved_fields = saved_moved, saved_fields
        # The body may run zero times, so after the loop a
        # variable is moved only if it was already moved
        # before, or moved in the body (maybe-moved counts
        # as moved: a later use is unsafe on the path that
        # moved it). A second execution of a move in the
        # body is caught at runtime by the moved flag.
        # Pinning joins the same way: pinned in the body
        # counts as pinned after the loop.
        self.moved, self.moved_fields, self.pinned = self._join_moved(
            before_moved, before_fields, before_pinned,
            [(body_moved, body_fields, body_pinned)])


    def _check_for(self, stmt):
        # Freestanding: `for v in range(n)` is a counted loop on
        # every backend (big32 codegen and the native freestanding
        # codegen both lower it without materialising the [int]
        # range() would return), so it must not trip the heap
        # gate. Only the bound is checked; a range() value used
        # anywhere else is still heap-backed and rejected.
        if (self.freestanding and isinstance(stmt.expr, A.Call)
                and stmt.expr.name == "range"
                and "range" not in self.funcs):
            if (len(stmt.expr.args) != 1
                    or self.check_expr(stmt.expr.args[0]) != "int"):
                raise ForgeError(
                    "range() takes exactly one int argument",
                    stmt.expr.line, stmt.expr.col)
            at = "range"
        else:
            # Iterating a pinned array reads its elements without
            # moving the array itself (pin v1: a read-only
            # observation, like len).
            at = self._check_observed(stmt.expr)
        if at == "range":
            et = "int"
        else:
            et = elem_type(at, deepen=self._deepen_type)
        if et is None:
            raise ForgeError(f"for loop needs an array or range, got {at}", stmt.line, stmt.col)
        # GPU backend (Phase 1): a `parallel for` body runs one
        # iteration per GPU thread, so a cross-iteration
        # dependency is a race, not just style. Reject the
        # race-y shapes here, on EVERY target, so a program
        # that runs correctly serially cannot silently change
        # meaning in parallel. The loop must iterate a range;
        # the kernel mapping is thread-index based.
        if isinstance(stmt, A.ParallelFor):
            if at != "range":
                raise ForgeError(
                    "parallel for needs a range (0..n) in v1; "
                    f"got {at} (iterate an array with a serial for "
                    "instead, or use a range)",
                    stmt.line, stmt.col)
            self._validate_parallel_for(stmt)
        before_moved, before_fields = set(self.moved), set(self.moved_fields)
        before_pinned = set(self.pinned)
        self.scopes.append({stmt.name: (et, False)})
        # Top-500 #494: mark this scope entry as a loop variable
        # (by scope-dict id + name), so a `let` with the loop
        # var's name in the body keeps the old duplicate error
        # instead of becoming a rebind (which would miscompile:
        # the C initializer would read the new variable).
        self._loop_var_entries.add((id(self.scopes[-1]), stmt.name))
        # Top-500 #62: label stack alongside loop_depth (see
        # While above — labels shadow, no duplicate error).
        pushed_label = False
        if getattr(stmt, "label", None) is not None:
            self.label_stack.append(stmt.label)
            pushed_label = True
        self.loop_depth += 1
        self.loop_vars.append(stmt.name)
        # Top-500 #72: a for loop is never a walrus-while
        # (recorded so an unlabeled `continue` inside it
        # does not wrongly hit an outer walrus-while).
        self._loop_info.append((getattr(stmt, "label", None), False))
        # The iterable's buffer is read again on every
        # iteration (Top-500 #40): record it so a move of
        # it inside the body is rejected in check_call —
        # the moved-to binding's scope-end free would leave
        # the next iteration reading freed memory, even if
        # the body reassigns the variable afterwards (the
        # loop still holds the old buffer). The scope id
        # keeps a shadowing inner binding of the same name
        # from tripping the rule.
        iter_root = self._access_root(stmt.expr)
        iter_path = self._field_path(stmt.expr)
        iter_scope = self._scope_id_for(iter_root) if iter_root is not None else None
        if iter_root is not None:
            self._for_iterables.append((iter_scope, iter_root, iter_path))
        try:
            # Top-500 #70: splice ComptimeIfs in the body in
            # place (the for-var scope above is already pushed,
            # so a spliced-in `let` lands in it, as in
            # check_block).
            self._check_stmts(stmt.body.stmts)
            body_moved, body_fields = set(self.moved), set(self.moved_fields)
            body_pinned = set(self.pinned)
        finally:
            self.loop_depth -= 1
            if pushed_label:
                self.label_stack.pop()
            self.loop_vars.pop()
            self._loop_info.pop()
            if iter_root is not None:
                self._for_iterables.pop()
        self._loop_var_entries.discard((id(self.scopes[-1]), stmt.name))
        self.scopes.pop()
        self.moved, self.moved_fields, self.pinned = self._join_moved(
            before_moved, before_fields, before_pinned,
            [(body_moved, body_fields, body_pinned)])


    def _check_break(self, stmt):
        # Top-500 #62: a labeled break must name an enclosing
        # labeled loop; the label stack is function-scoped (reset
        # on fn/lambda entry), so a label from an outer function
        # is invisible here by construction.
        if getattr(stmt, "label", None) is not None:
            if stmt.label not in self.label_stack:
                raise ForgeError(f"break label '{stmt.label}' does not "
                                 f"name an enclosing loop", stmt.line, stmt.col)
        elif self.loop_depth == 0:
            raise ForgeError("break outside a loop; move it inside a "
                             "'while' or 'for' loop", stmt.line, stmt.col)


    def _check_continue(self, stmt):
        if getattr(stmt, "label", None) is not None:
            if stmt.label not in self.label_stack:
                raise ForgeError(f"continue label '{stmt.label}' does not "
                                 f"name an enclosing loop", stmt.line, stmt.col)
            # Top-500 #72: a labeled `continue` targeting a
            # walrus-while would skip the body-end re-read
            # (v1 bans it; the innermost loop with that
            # label wins, like #62 shadowing).
            for lab, hw in reversed(self._loop_info):
                if lab == stmt.label:
                    if hw:
                        raise ForgeError("continue cannot target a while loop whose "
                                         "condition binds a walrus in v1 (it would skip "
                                         "the re-read of the bound value; restructure "
                                         "the loop or use break)",
                                         stmt.line, stmt.col)
                    break
        elif self.loop_depth == 0:
            raise ForgeError("continue outside a loop; move it inside "
                             "a 'while' or 'for' loop", stmt.line, stmt.col)
        elif self._loop_info and self._loop_info[-1][1]:
            # Top-500 #72: an unlabeled `continue` targets
            # the innermost loop — banned when it is a
            # walrus-while (it would skip the re-read).
            raise ForgeError("continue cannot target a while loop whose "
                             "condition binds a walrus in v1 (it would skip "
                             "the re-read of the bound value; restructure "
                             "the loop or use break)",
                             stmt.line, stmt.col)


    def _check_defer(self, stmt):
        # The deferred call is checked like an expression
        # statement; its value (if any) is discarded at exit.
        if not isinstance(stmt.call, (A.Call, A.MethodCall)):
            raise ForgeError("defer needs a call", stmt.line, stmt.col)
        self.check_expr(stmt.call)


    def _check_return(self, stmt):
        if self.current_ret == "\x00infer":
            # Syntax-sugar batch: record the return type for
            # lambda return inference (see check_lambda).
            if stmt.expr is None:
                self._ret_infer_stack[-1].append(("void", stmt))
            else:
                t = self.check_expr(stmt.expr)
                self._ret_infer_stack[-1].append((t, stmt.expr))
            return
        if self.current_ret == "void":
            if stmt.expr is not None:
                raise ForgeError("void function cannot return a value; "
                                 "remove the value after 'return'",
                                 stmt.line, stmt.col)
        else:
            if stmt.expr is None:
                raise ForgeError(f"function must return {self.current_ret}; "
                                 f"add a return statement of type "
                                 f"{self.current_ret} at the end of the "
                                 f"function", stmt.line, stmt.col)
            t = self.check_expr(stmt.expr)
            if (isinstance(stmt.expr, A.Var)
                    and self._resolve_empty(stmt.expr.name, self.current_ret)):
                # Returning an unresolved array from a concretely
                # typed function resolves it to the return type.
                t = self.current_ret
            filled = self.fill_placeholder(t, self.current_ret)
            if filled != t:
                if isinstance(stmt.expr, (A.Call, A.StructLit)):
                    stmt.expr.concrete_type = filled
                t = filled
            elif isinstance(stmt.expr, A.Var) and stmt.expr.name in self.enum_variants:
                enum_name = self.enum_variants[stmt.expr.name]
                if parse_generic(self.current_ret) and parse_generic(self.current_ret)[0] == enum_name:
                    t = self.current_ret
            if t != self.current_ret:
                if not (isinstance(stmt.expr, A.ArrayLit) and not stmt.expr.elems
                        and self.current_ret.startswith("[") and not (is_sized_array(self.current_ret) and sized_len(self.current_ret) > 0)) \
                        and not self.accepts(t, self.current_ret, stmt.expr) \
                        and not self._sized_literal_ok(stmt.expr, self.current_ret):
                    raise ForgeError(self._literal_fit_msg(stmt.expr, self.current_ret)
                                     or f"return type is {t}, function returns "
                                     f"{self.current_ret}{cast_hint(t, self.current_ret)}",
                                     stmt.line, stmt.col)


    def _check_expr_stmt(self, stmt):
        if isinstance(stmt.expr, A.NamedExpr):
            # Top-500 #72: a bare-statement walrus names the
            # fix (distinct from the position error — the
            # statement position is not a condition at all).
            raise ForgeError("walrus cannot be used as a bare statement in v1 "
                             "(use 'let mut <name> = ...;' instead)",
                             stmt.line, stmt.col)
        if not isinstance(stmt.expr, (A.Call, A.IndirectCall)):
            raise ForgeError("an expression statement must be a function call",
                             stmt.line, stmt.col)
        call = stmt.expr
        if isinstance(call, A.IndirectCall):
            # handlers[i](x); — an indirect call is not a named
            # builtin, so it goes straight to expression
            # checking (Top-500 #103).
            self.check_expr(call)
            return
        if call.name in STMT_BUILTINS:
            self.check_stmt_builtin(call)
            return
        if call.name in EXPR_BUILTINS:
            raise ForgeError(f"'{call.name}' is an expression, not a statement; "
                             f"use its value", stmt.line, stmt.col)
        self.check_expr(call)
        return


    def _check_builtin_assert(self, call):
        if len(call.args) != 2:
            raise ForgeError("assert() takes a bool condition and a str message",
                             call.line, call.col)
        if self.check_expr(call.args[0]) != "bool":
            raise ForgeError("assert() condition must be bool", call.line, call.col)
        # Top-500 #60 (D1): a string literal as the assert()
        # message is exempt from the freestanding heap
        # rejection — it lowers to a static C string (native)
        # or static data (big32), never a heap value. Any
        # other str expression is still rejected freestanding.
        if isinstance(call.args[1], A.StrLit):
            mt = self._check_expr_inner(call.args[1])
        else:
            mt = self.check_expr(call.args[1])
        if mt != "str":
            raise ForgeError("assert() message must be str", call.line, call.col)
        if self.current_fn is not None and self.current_fn.name == "crash_handler":
            raise ForgeError("assert() inside crash_handler() would recurse "
                             "(a failing hook re-enters the hook); "
                             "the hook must not fail",
                             call.line, call.col)


    def _check_builtin_print(self, call):
        if self.freestanding:
            raise ForgeError("print/println need the hosted I/O library "
                             "(not in freestanding v1); use poke32 for MMIO output",
                             call.line, call.col)
        for a in call.args:
            t = self.check_expr(a)
            if is_fn_type(t):
                # A function value has no printed form (FN-C6).
                raise ForgeError("cannot print a function value "
                                 f"(type {t})", call.line, call.col)


    def _check_builtin_fail(self, call):
        # Top-500 #60 (D1): a string literal as the fail()
        # message is exempt from the freestanding heap
        # rejection — it lowers to a static C string (native)
        # or static data (big32), never a heap value. Any
        # other str expression is still rejected freestanding.
        if len(call.args) != 1:
            raise ForgeError("fail() takes exactly one str argument", call.line, call.col)
        if isinstance(call.args[0], A.StrLit):
            mt = self._check_expr_inner(call.args[0])
        else:
            mt = self.check_expr(call.args[0])
        if mt != "str":
            raise ForgeError("fail() takes exactly one str argument", call.line, call.col)
        if self.current_fn is not None and self.current_fn.name == "crash_handler":
            raise ForgeError("fail() inside crash_handler() would recurse "
                             "(a failing hook re-enters the hook); "
                             "the hook must not fail",
                             call.line, call.col)


    def _check_builtin_fail_compile(self, call):
        # Slice 5 driver builtin: a compile-time error. Prints
        # "qasida: error: <msg>" to stderr and exits 1 (the CLI's
        # error prefix, which fail() cannot produce). The hosted
        # lexer/parser/checker report their errors through it.
        if self.freestanding:
            raise ForgeError("fail_compile() writes to stderr "
                             "(not in freestanding v1)",
                             call.line, call.col)
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError("fail_compile() takes exactly one str argument", call.line, call.col)


    def _check_builtin_eprintln(self, call):
        if self.freestanding:
            raise ForgeError("eprintln needs the hosted I/O library "
                             "(not in freestanding v1); use poke32 for MMIO output",
                             call.line, call.col)
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "str":
            raise ForgeError("eprintln() takes exactly one str argument", call.line, call.col)


    def _check_builtin_mmap_set(self, call):
        if self.freestanding:
            raise ForgeError("mmap needs the hosted runtime (not in freestanding v1)",
                             call.line, call.col)
        if len(call.args) != 3:
            raise ForgeError("mmap_set() takes a mapping id, an index, and a byte value",
                             call.line, call.col)
        for a in call.args:
            if self.check_expr(a) != "int":
                raise ForgeError("mmap_set() arguments must be int", call.line, call.col)


    def _check_builtin_mmap_set32(self, call):
        if self.freestanding:
            raise ForgeError("mmap needs the hosted runtime (not in freestanding v1)",
                             call.line, call.col)
        if len(call.args) != 3:
            raise ForgeError("mmap_set32() takes a mapping id, a byte offset, and a word value",
                             call.line, call.col)
        for a in call.args:
            if self.check_expr(a) != "int":
                raise ForgeError("mmap_set32() arguments must be int", call.line, call.col)


    def _check_builtin_mmap_close(self, call):
        if self.freestanding:
            raise ForgeError("mmap needs the hosted runtime (not in freestanding v1)",
                             call.line, call.col)
        if len(call.args) != 1 or self.check_expr(call.args[0]) != "int":
            raise ForgeError("mmap_close() takes a mapping id (int)", call.line, call.col)


    def _check_builtin_push(self, call):
        if self.freestanding:
            raise ForgeError("push() reallocates the heap buffer "
                             "(not in freestanding v1; freestanding "
                             "code has no heap allocator)",
                             call.line, call.col)
        if len(call.args) != 2 or not isinstance(call.args[0], (A.Var, A.FieldAccess)):
            raise ForgeError("push() takes a variable or field and a value", call.line, call.col)
        if isinstance(call.args[0], A.Var) and call.args[0].name in self.pinned:
            raise ForgeError(f"cannot push to pinned value '{call.args[0].name}' "
                             f"(push can reallocate the buffer; grow it "
                             f"before pinning, then write in place)",
                             call.line, call.col)
        if isinstance(call.args[0], A.FieldAccess):
            _proot = self._access_root(call.args[0])
            if _proot in self.pinned:
                raise ForgeError(f"cannot push to a field of pinned value '{_proot}' "
                                 f"(push can reallocate the buffer; grow it "
                                 f"before pinning, then write in place)",
                                 call.line, call.col)
        if isinstance(call.args[0], A.Var):
            # Pushing reallocates the buffer: through a moved
            # array's stale pointer that frees the moved-to
            # binding's buffer (Top-500 #40).
            if call.args[0].name in self.moved:
                raise ForgeError(f"use of moved value '{call.args[0].name}'",
                                 call.line, call.col)
            vt, _m = self.lookup(call.args[0].name, call.line, call.col)
        else:
            vt = self.check_expr(call.args[0])
        et = elem_type(vt, deepen=self._deepen_type)
        if et is None:
            raise ForgeError(f"push() needs an array, got {vt}", call.line, call.col)
        from .sizedarrays import is_sized_array
        if is_sized_array(vt):
            raise ForgeError(f"cannot push to a sized array {vt} "
                             f"(its length is fixed)", call.line, call.col)
        if is_readonly(vt):
            raise ForgeError(f"cannot push to a readonly view {vt} "
                             f"(declare the parameter mut to write through it)",
                             call.line, call.col)
        vt2 = self.check_expr(call.args[1])
        if (isinstance(call.args[0], A.Var) and "?" not in vt2
                and self._resolve_empty(call.args[0].name, f"[{vt2}]")):
            # Pushing a concrete value into an unresolved array
            # resolves it to an array of the value's type.
            et = vt2
        if vt2 != et and not self.accepts(vt2, et, call.args[1]):
            # Element write: a fn value whose row fits the
            # declared element type may be pushed (a bare
            # function carries the top row and fits a plain
            # [fn() -> int] element); reading it back gives
            # exactly the element type, so this is sound
            # where container subtyping in accepts() is not.
            raise ForgeError(f"push() value must be {et}, got {vt2}", call.line, call.col)


    def _check_builtin_reserve(self, call):
        # reserve(xs, n): capacity at least n, len unchanged --
        # the pre-size half of push, so a known-size build loop
        # pays no geometric realloc copying. Same guards as push
        # (pinned/readonly/moved/sized/freestanding); v1 covers
        # the scalar and str arrays with runtime helpers.
        if self.freestanding:
            raise ForgeError("reserve() reallocates the heap buffer "
                             "(not in freestanding v1; freestanding "
                             "code has no heap allocator)",
                             call.line, call.col)
        if len(call.args) != 2 or not isinstance(call.args[0], (A.Var, A.FieldAccess)):
            raise ForgeError("reserve() takes a variable or field and a capacity",
                             call.line, call.col)
        if isinstance(call.args[0], A.Var) and call.args[0].name in self.pinned:
            raise ForgeError(f"cannot reserve on pinned value '{call.args[0].name}' "
                             f"(reserve can reallocate the buffer)",
                             call.line, call.col)
        if isinstance(call.args[0], A.FieldAccess):
            _proot = self._access_root(call.args[0])
            if _proot in self.pinned:
                raise ForgeError(f"cannot reserve on a field of pinned value '{_proot}' "
                                 f"(reserve can reallocate the buffer)",
                                 call.line, call.col)
        if isinstance(call.args[0], A.Var):
            if call.args[0].name in self.moved:
                raise ForgeError(f"use of moved value '{call.args[0].name}'",
                                 call.line, call.col)
            vt, _m = self.lookup(call.args[0].name, call.line, call.col)
        else:
            vt = self.check_expr(call.args[0])
        et = elem_type(vt, self._deepenable_struct)
        if et is None:
            raise ForgeError(f"reserve() needs an array, got {vt}", call.line, call.col)
        if is_sized_array(vt):
            raise ForgeError(f"cannot reserve on a sized array {vt} "
                             f"(its length is fixed)",
                             call.line, call.col)
        if is_readonly(vt):
            raise ForgeError(f"cannot reserve on a readonly view {vt} "
                             f"(declare the parameter mut to write through it)",
                             call.line, call.col)
        if et not in ("int", "float", "bool", "str"):
            raise ForgeError(f"reserve() covers [int], [float], [bool] and [str] in v1, got {vt}",
                             call.line, call.col)
        if self.check_expr(call.args[1]) != "int":
            raise ForgeError("reserve() capacity must be int", call.line, call.col)


    def _check_builtin_pin(self, call):
        # Pinning (Top-500 #34): `pin(x);` marks an owned
        # binding immovable for the rest of its scope — no
        # move or copy after it, only in-place field/index
        # writes and scalar reads. Compile-time only: the
        # native codegen emits nothing for the statement.
        if len(call.args) != 1:
            raise ForgeError("pin() takes exactly one argument", call.line, call.col)
        arg = call.args[0]
        if not isinstance(arg, A.Var):
            raise ForgeError("pin needs a variable in v1; pin the whole binding, "
                             "not a field", call.line, call.col)
        if arg.name in self.loop_vars:
            raise ForgeError("pin of a for-loop variable is not supported in v1; "
                             "copy it into a let first, then pin that",
                             call.line, call.col)
        if arg.name in self.moved:
            raise ForgeError(f"cannot pin moved value '{arg.name}'",
                             call.line, call.col)
        if arg.name in self.pinned:
            raise ForgeError(f"'{arg.name}' is already pinned",
                             call.line, call.col)
        t, _m = self.lookup(arg.name, call.line, call.col)
        if not self._is_owned_type(t):
            raise ForgeError(f"pin needs an owned value (array, str, struct, tuple, function value), "
                             f"got {t}", call.line, call.col)
        if t in self.method_types and "drop" in self.method_types[t]:
            raise ForgeError(f"cannot pin a value of struct '{t}' with a drop "
                             f"method in v1 (the scope-end drop hook copies "
                             f"the value)", call.line, call.col)
        self.pinned.add(arg.name)


    def _check_builtin_poke32(self, call):
        if len(call.args) != 2:
            raise ForgeError("poke32() takes exactly two arguments",
                             call.line, call.col)
        for a in call.args:
            if self.check_expr(a) != "int":
                raise ForgeError("poke32() takes int arguments",
                                 call.line, call.col)


    def _check_builtin_csr_write(self, call):
        if len(call.args) != 2 or not isinstance(call.args[0], A.IntLit):
            raise ForgeError(f"{call.name}() takes a literal CSR number "
                             f"and an int value",
                             call.line, call.col)
        if not 0 <= call.args[0].value <= 4095:
            raise ForgeError("CSR number must be in 0..4095",
                             call.line, call.col)
        if self.check_expr(call.args[1]) != "int":
            raise ForgeError(f"{call.name}() value must be int",
                             call.line, call.col)


    def _check_builtin_asm(self, call):
        # Top-500 #81 (v1): freestanding-only inline assembly.
        # String literal only — no Qasida variables in or out
        # (operands/constraints are the named v2); values move
        # through the existing peek32/poke32/csr_* builtins.
        # The literal is read directly, never check_expr'd:
        # like csr_write's IntLit, it is an operand, not a
        # heap value, so the freestanding str rejection does
        # not apply to it.
        if not self.freestanding:
            raise ForgeError("asm() is a freestanding-only builtin "
                             "(not in hosted mode)",
                             call.line, call.col)
        if len(call.args) != 1 or not isinstance(call.args[0], A.StrLit):
            raise ForgeError("asm() takes exactly one string literal "
                             "(v1: no operands)",
                             call.line, call.col)


    def _check_builtin_fence(self, call):
        # Top-500 #83 (v1): single full memory barrier, allowed
        # EVERYWHERE (hosted + freestanding). A fence only
        # restricts reordering — it cannot fabricate a value,
        # touch memory it should not, or drop out of the safety
        # model — so the freestanding gate that applies to asm()
        # does not apply here. Zero arguments; acquire/release
        # variants and operand forms are the named v2.
        if len(call.args) != 0:
            raise ForgeError("fence() takes no arguments "
                             "(v1: single full barrier)",
                             call.line, call.col)



_STMT_HANDLERS = {
    A.Yield: CheckerStmtMixin._check_yield,
    A.NestedFn: CheckerStmtMixin._check_nested_fn,
    A.ComptimeIf: CheckerStmtMixin._check_comptime_if,
    A.Block: CheckerStmtMixin._check_block,
    A.Let: CheckerStmtMixin._check_let,
    A.Assign: CheckerStmtMixin._check_assign,
    A.FieldAssign: CheckerStmtMixin._check_field_assign,
    A.IndexAssign: CheckerStmtMixin._check_index_assign,
    A.Match: CheckerStmtMixin._check_match,
    A.Spawn: CheckerStmtMixin._check_spawn,
    A.Scope: CheckerStmtMixin._check_scope,
    A.If: CheckerStmtMixin._check_if,
    A.While: CheckerStmtMixin._check_while,
    A.For: CheckerStmtMixin._check_for,
    A.ParallelFor: CheckerStmtMixin._check_for,
    A.Break: CheckerStmtMixin._check_break,
    A.Continue: CheckerStmtMixin._check_continue,
    A.Defer: CheckerStmtMixin._check_defer,
    A.Return: CheckerStmtMixin._check_return,
    A.ExprStmt: CheckerStmtMixin._check_expr_stmt,
}

_STMT_BUILTIN_HANDLERS = {
    "assert": CheckerStmtMixin._check_builtin_assert,
    "print": CheckerStmtMixin._check_builtin_print,
    "println": CheckerStmtMixin._check_builtin_print,
    "fail": CheckerStmtMixin._check_builtin_fail,
    "fail_compile": CheckerStmtMixin._check_builtin_fail_compile,
    "eprintln": CheckerStmtMixin._check_builtin_eprintln,
    "mmap_set": CheckerStmtMixin._check_builtin_mmap_set,
    "mmap_set32": CheckerStmtMixin._check_builtin_mmap_set32,
    "mmap_close": CheckerStmtMixin._check_builtin_mmap_close,
    "push": CheckerStmtMixin._check_builtin_push,
    "reserve": CheckerStmtMixin._check_builtin_reserve,
    "pin": CheckerStmtMixin._check_builtin_pin,
    "poke32": CheckerStmtMixin._check_builtin_poke32,
    "csr_write": CheckerStmtMixin._check_builtin_csr_write,
    "csr_set": CheckerStmtMixin._check_builtin_csr_write,
    "csr_clear": CheckerStmtMixin._check_builtin_csr_write,
    "asm": CheckerStmtMixin._check_builtin_asm,
    "fence": CheckerStmtMixin._check_builtin_fence,
}
