"""Opt-in Z3 SMT contract verifier for Qasida (`qasida verify --smt`).

Supports:
  - Straight-line / branching `int` and `bool` functions
  - Dual domains (`--smt-domain`): `mathematical_int` (`z3.Int`) and
    `bv64` (64-bit signed two's-complement `z3.BitVec(64)`)
  - Explicit division/modulo-by-zero counterexample checking
  - Interprocedural contract summaries for `A.Call` / `A.MethodCall`
    (proves callee `requires` at call site, assumes callee `ensures`)
  - Struct fields, `StructLit`, `FieldAssign`, `impl` methods, and
    `struct` invariant entry-assumption / exit-checking
  - Inductive `while` loop verification when the loop body starts with
    `assert(inv)` (proves base case, inductive preservation, and exit)

Soundness rule: any unsupported construct (unannotated loops, `break`,
`continue`, arrays, floats, extern calls, recursive summaries) widens
to `unknown`, never `proved_smt`.
"""

import importlib.util

from . import ast_nodes as A


class _Unsupported(Exception):
    pass


class _SmtCtx:
    def __init__(self, z3, program, domain):
        self.z3 = z3
        self.domain = domain
        self.counter = 0
        self.funcs = {}
        self.structs = {}
        self.current_fn = None
        for sd in (program.structs or []):
            if not getattr(sd, "type_params", None):
                self.structs[sd.name] = sd
        for fn in program.funcs:
            if not getattr(fn, "type_params", None):
                self.funcs[fn.name] = fn
        for imp in (program.impls or []):
            if imp.trait is not None:
                continue
            for m in imp.methods:
                if not getattr(m, "type_params", None):
                    self.funcs[f"{imp.struct}__{m.name}"] = m

    def fresh(self, prefix, typ):
        self.counter += 1
        name = f"__smt_{prefix}_{self.counter}"
        if typ == "int":
            return self.z3.BitVec(name, 64) if self.domain == "bv64" else self.z3.Int(name)
        if typ == "bool":
            return self.z3.Bool(name)
        raise _Unsupported(f"unsupported symbolic type '{typ}'")

    def zero(self):
        return self.z3.BitVecVal(0, 64) if self.domain == "bv64" else self.z3.IntVal(0)

    def int_val(self, v):
        return self.z3.BitVecVal(v, 64) if self.domain == "bv64" else self.z3.IntVal(v)

    def is_struct(self, typ):
        return typ in self.structs


def _is_scalar(typ):
    return typ in ("int", "bool")


def _all_scalar_struct(ctx, sname):
    sd = ctx.structs.get(sname)
    if sd is None:
        return False
    return all(_is_scalar(ft) for _, ft in sd.fields)


def _struct_sym_map(ctx, prefix, sname):
    if not _all_scalar_struct(ctx, sname):
        raise _Unsupported(f"struct '{sname}' has non-scalar fields")
    sd = ctx.structs[sname]
    out = {}
    for fname, ftype in sd.fields:
        sym_name = f"{prefix}.{fname}"
        if ftype == "int":
            out[fname] = ctx.z3.BitVec(sym_name, 64) if ctx.domain == "bv64" else ctx.z3.Int(sym_name)
        else:
            out[fname] = ctx.z3.Bool(sym_name)
    return {"__struct__": sname, "fields": out}


def _is_struct_val(val):
    return isinstance(val, dict) and "__struct__" in val


def _merge_val(z3, cond, t_val, e_val):
    if _is_struct_val(t_val) and _is_struct_val(e_val):
        if t_val["__struct__"] != e_val["__struct__"]:
            raise _Unsupported("mismatched struct merge")
        merged = {
            k: z3.If(cond, t_val["fields"][k], e_val["fields"][k])
            for k in t_val["fields"]
        }
        return {"__struct__": t_val["__struct__"], "fields": merged}
    if _is_struct_val(t_val) or _is_struct_val(e_val):
        raise _Unsupported("mixed struct/scalar merge")
    return z3.If(cond, t_val, e_val)


def _translate_binop(ctx, op, lhs, rhs, obligations):
    z3 = ctx.z3
    if op in ("/", "%"):
        obligations.append(rhs != ctx.zero())
        if ctx.domain == "bv64":
            return lhs / rhs if op == "/" else z3.SRem(lhs, rhs)
        return lhs / rhs if op == "/" else lhs % rhs
    if op == "+":
        return lhs + rhs
    if op == "-":
        return lhs - rhs
    if op == "*":
        return lhs * rhs
    if op == "==":
        return lhs == rhs
    if op == "!=":
        return lhs != rhs
    if op == "<":
        return lhs < rhs
    if op == "<=":
        return lhs <= rhs
    if op == ">":
        return lhs > rhs
    if op == ">=":
        return lhs >= rhs
    if op == "&&":
        return z3.And(lhs, rhs)
    if op == "||":
        return z3.Or(lhs, rhs)
    raise _Unsupported(f"unsupported operator '{op}'")


def _struct_inv_expr(ctx, sval, obligations, assumptions):
    sd = ctx.structs.get(sval["__struct__"])
    if sd is None or sd.invariant is None:
        return None
    fenv = dict(sval["fields"])
    return _translate_expr(ctx, sd.invariant, fenv, obligations, assumptions)


def _call_summary(ctx, callee, arg_vals, obligations, assumptions, alive):
    if callee is None or getattr(callee, "is_extern", False):
        raise _Unsupported("extern or unresolved callee")
    if callee.name == ctx.current_fn:
        raise _Unsupported(f"recursive call to '{callee.name}'")
    if getattr(callee, "ensures", None) is None:
        raise _Unsupported(f"callee '{callee.name}' has no ensures summary")
    if len(arg_vals) != len(callee.params):
        raise _Unsupported(f"arity mismatch calling '{callee.name}'")
    cenv = {}
    for (pn, pt), aval in zip(callee.params, arg_vals):
        if _is_struct_val(aval) and aval["__struct__"] != pt:
            raise _Unsupported(f"struct arg mismatch calling '{callee.name}'")
        cenv[pn] = aval
    if getattr(callee, "requires", None) is not None:
        req = _translate_expr(ctx, callee.requires, cenv, obligations, assumptions, alive=alive)
        obligations.append(ctx.z3.Implies(alive, req))
    if _is_scalar(callee.ret):
        ret_sym = ctx.fresh("ret", callee.ret)
    elif _all_scalar_struct(ctx, callee.ret):
        ret_sym = _struct_sym_map(ctx, f"__smt_ret_{ctx.counter + 1}", callee.ret)
        ctx.counter += 1
        inv = _struct_inv_expr(ctx, ret_sym, obligations, assumptions)
        if inv is not None:
            assumptions.append(ctx.z3.Implies(alive, inv))
    else:
        raise _Unsupported(f"unsupported callee return type '{callee.ret}'")
    ens = _translate_expr(
        ctx, callee.ensures, cenv, obligations, assumptions,
        result_var=ret_sym, alive=alive,
    )
    assumptions.append(ctx.z3.Implies(alive, ens))
    return ret_sym


def _translate_call(ctx, expr, env, obligations, assumptions, alive):
    callee = ctx.funcs.get(expr.name)
    args = [_translate_expr(ctx, a, env, obligations, assumptions, alive=alive) for a in expr.args]
    return _call_summary(ctx, callee, args, obligations, assumptions, alive)


def _translate_method_call(ctx, expr, env, obligations, assumptions, alive):
    base_val = _translate_expr(ctx, expr.base, env, obligations, assumptions, alive=alive)
    if not _is_struct_val(base_val):
        raise _Unsupported(f"method call '{expr.method}' on non-struct")
    mname = f"{base_val['__struct__']}__{expr.method}"
    callee = ctx.funcs.get(expr.resolved) if getattr(expr, "resolved", None) else ctx.funcs.get(mname)
    if callee is None:
        callee = ctx.funcs.get(mname)
    args = [base_val] + [
        _translate_expr(ctx, a, env, obligations, assumptions, alive=alive)
        for a in expr.args
    ]
    return _call_summary(ctx, callee, args, obligations, assumptions, alive)


def _translate_struct_lit(ctx, expr, env, obligations, assumptions, alive):
    sname = expr.concrete_type or expr.name
    if not _all_scalar_struct(ctx, sname):
        raise _Unsupported(f"unsupported struct literal '{sname}'")
    fmap = {}
    for fname, fexpr in expr.fields:
        fmap[fname] = _translate_expr(ctx, fexpr, env, obligations, assumptions, alive=alive)
    sval = {"__struct__": sname, "fields": fmap}
    inv = _struct_inv_expr(ctx, sval, obligations, assumptions)
    if inv is not None:
        obligations.append(ctx.z3.Implies(alive, inv))
    return sval


def _translate_expr(ctx, expr, env, obligations, assumptions, result_var=None, alive=None):
    z3 = ctx.z3
    cur_alive = z3.BoolVal(True) if alive is None else alive
    if isinstance(expr, A.IntLit):
        return ctx.int_val(expr.value)
    if isinstance(expr, A.BoolLit):
        return z3.BoolVal(expr.value)
    if isinstance(expr, A.Var):
        if expr.name == "result" and result_var is not None:
            return result_var
        if expr.name in env:
            return env[expr.name]
        raise _Unsupported(f"unknown variable '{expr.name}'")
    if isinstance(expr, A.FieldAccess):
        bval = _translate_expr(ctx, expr.base, env, obligations, assumptions, result_var, cur_alive)
        if _is_struct_val(bval) and expr.field in bval["fields"]:
            return bval["fields"][expr.field]
        raise _Unsupported(f"unsupported field access '.{expr.field}'")
    if isinstance(expr, A.StructLit):
        return _translate_struct_lit(ctx, expr, env, obligations, assumptions, cur_alive)
    if isinstance(expr, A.UnaryOp):
        inner = _translate_expr(ctx, expr.expr, env, obligations, assumptions, result_var, cur_alive)
        if expr.op == "-":
            return -inner
        if expr.op == "!":
            return z3.Not(inner)
        raise _Unsupported(f"unsupported unary op '{expr.op}'")
    if isinstance(expr, A.BinOp):
        local_obs = []
        lhs = _translate_expr(ctx, expr.left, env, local_obs, assumptions, result_var, cur_alive)
        rhs = _translate_expr(ctx, expr.right, env, local_obs, assumptions, result_var, cur_alive)
        res = _translate_binop(ctx, expr.op, lhs, rhs, local_obs)
        obligations.extend(z3.Implies(cur_alive, o) for o in local_obs)
        return res
    if isinstance(expr, A.Call):
        return _translate_call(ctx, expr, env, obligations, assumptions, cur_alive)
    if isinstance(expr, A.MethodCall):
        return _translate_method_call(ctx, expr, env, obligations, assumptions, cur_alive)
    raise _Unsupported(f"unsupported expression {type(expr).__name__}")


def _extract_loop_inv(stmts):
    """Extract leading `assert(inv);` as a loop invariant."""
    if not stmts:
        return None, stmts
    first = stmts[0]
    if isinstance(first, A.ExprStmt) and isinstance(first.expr, A.Call) and first.expr.name == "assert":
        if first.expr.args:
            return first.expr.args[0], stmts[1:]
    return None, stmts


def _modified_vars(stmts):
    """Collect scalar/struct variables assigned anywhere inside loop body."""
    mods = set()
    for st in stmts:
        if isinstance(st, A.Assign):
            mods.add(st.name)
        elif isinstance(st, A.FieldAssign) and isinstance(st.target, A.FieldAccess) and isinstance(st.target.base, A.Var):
            mods.add(st.target.base.name)
        elif isinstance(st, A.If):
            mods |= _modified_vars(st.then.stmts)
            if st.els is not None:
                mods |= _modified_vars(st.els.stmts)
        elif isinstance(st, A.While):
            mods |= _modified_vars(st.body.stmts)
        elif isinstance(st, (A.Break, A.Continue)):
            raise _Unsupported("break/continue in SMT loop")
    return mods


def _havoc_env(ctx, env, mod_names):
    z3 = ctx.z3
    out = dict(env)
    for name in mod_names:
        if name not in out:
            continue
        cur = out[name]
        if _is_struct_val(cur):
            out[name] = _struct_sym_map(ctx, f"__smt_hv_{ctx.counter + 1}_{name}", cur["__struct__"])
            ctx.counter += 1
        elif z3.is_bv(cur) or z3.is_int(cur):
            out[name] = ctx.fresh(f"hv_{name}", "int")
        elif z3.is_bool(cur):
            out[name] = ctx.fresh(f"hv_{name}", "bool")
        else:
            raise _Unsupported(f"cannot havoc variable '{name}'")
    return out


def _exec_while(ctx, st, cur_env, alive, obligations, assumptions):
    z3 = ctx.z3
    inv_expr, rest = _extract_loop_inv(st.body.stmts)
    if inv_expr is None:
        raise _Unsupported("while loop lacks leading assert(invariant)")
    # 1. Base case: invariant holds upon loop entry.
    base_inv = _translate_expr(ctx, inv_expr, cur_env, obligations, assumptions, alive=alive)
    obligations.append(z3.Implies(alive, base_inv))

    # 2. Inductive step: assume inv && cond on havoc'd state, execute body, prove inv.
    mods = _modified_vars(rest)
    hv_env = _havoc_env(ctx, cur_env, mods)
    ind_assumptions = []
    ind_obs = []
    ind_inv = _translate_expr(ctx, inv_expr, hv_env, ind_obs, ind_assumptions)
    ind_cond = _translate_expr(ctx, st.cond, hv_env, ind_obs, ind_assumptions)
    ind_guard = z3.And(ind_inv, ind_cond)
    b_env, b_rets, b_alive = _exec_block(ctx, rest, hv_env, ind_guard, ind_obs, ind_assumptions)
    if b_rets:
        raise _Unsupported("return inside SMT while loop")
    post_inv = _translate_expr(ctx, inv_expr, b_env, ind_obs, ind_assumptions, alive=b_alive)
    step_assump = z3.And(*ind_assumptions) if ind_assumptions else z3.BoolVal(True)
    for o in ind_obs:
        obligations.append(z3.Implies(z3.And(alive, ind_guard, step_assump), o))
    obligations.append(z3.Implies(z3.And(alive, ind_guard, step_assump, b_alive), post_inv))

    # 3. Post-loop state: havoc'd vars satisfying inv && !cond.
    exit_env = _havoc_env(ctx, cur_env, mods)
    exit_inv = _translate_expr(ctx, inv_expr, exit_env, obligations, assumptions, alive=alive)
    exit_cond = _translate_expr(ctx, st.cond, exit_env, obligations, assumptions, alive=alive)
    assumptions.append(z3.Implies(alive, z3.And(exit_inv, z3.Not(exit_cond))))
    return exit_env


def _exec_field_assign(ctx, st, cur_env, alive, obligations, assumptions):
    if not isinstance(st.target, A.FieldAccess) or not isinstance(st.target.base, A.Var):
        raise _Unsupported("complex field assignment")
    vname = st.target.base.name
    if vname not in cur_env or not _is_struct_val(cur_env[vname]):
        raise _Unsupported(f"field assign on unknown struct '{vname}'")
    val = _translate_expr(ctx, st.expr, cur_env, obligations, assumptions, alive=alive)
    sval = cur_env[vname]
    new_fields = dict(sval["fields"])
    new_fields[st.target.field] = val
    cur_env[vname] = {"__struct__": sval["__struct__"], "fields": new_fields}


def _exec_assert(ctx, st, cur_env, alive, obligations, assumptions):
    if not (isinstance(st.expr, A.Call) and st.expr.name == "assert" and st.expr.args):
        raise _Unsupported("unsupported expression statement")
    cond = _translate_expr(ctx, st.expr.args[0], cur_env, obligations, assumptions, alive=alive)
    obligations.append(ctx.z3.Implies(alive, cond))


def _exec_if(ctx, st, cur_env, alive, obligations, assumptions):
    z3 = ctx.z3
    cond = _translate_expr(ctx, st.cond, cur_env, obligations, assumptions, alive=alive)
    t_env, t_rets, t_alive = _exec_block(ctx, st.then.stmts, cur_env, z3.And(alive, cond), obligations, assumptions)
    e_stmts = st.els.stmts if st.els is not None else []
    e_env, e_rets, e_alive = _exec_block(ctx, e_stmts, cur_env, z3.And(alive, z3.Not(cond)), obligations, assumptions)
    merged = {}
    for k in set(t_env) | set(e_env):
        if k in t_env and k in e_env:
            merged[k] = _merge_val(z3, cond, t_env[k], e_env[k])
        else:
            merged[k] = t_env.get(k, e_env.get(k))
    new_alive = z3.And(alive, z3.Or(z3.And(cond, t_alive), z3.And(z3.Not(cond), e_alive)))
    return merged, t_rets + e_rets, new_alive


def _exec_block(ctx, stmts, env, alive, obligations, assumptions):
    z3 = ctx.z3
    cur_env = dict(env)
    returns = []
    cur_alive = alive
    for st in stmts:
        if isinstance(st, (A.Let, A.Assign)):
            cur_env[st.name] = _translate_expr(ctx, st.expr, cur_env, obligations, assumptions, alive=cur_alive)
        elif isinstance(st, A.FieldAssign):
            _exec_field_assign(ctx, st, cur_env, cur_alive, obligations, assumptions)
        elif isinstance(st, A.ExprStmt):
            _exec_assert(ctx, st, cur_env, cur_alive, obligations, assumptions)
        elif isinstance(st, A.While):
            cur_env = _exec_while(ctx, st, cur_env, cur_alive, obligations, assumptions)
        elif isinstance(st, A.Return):
            if st.expr is None:
                raise _Unsupported("void return in ensures function")
            rval = _translate_expr(ctx, st.expr, cur_env, obligations, assumptions, alive=cur_alive)
            returns.append((cur_alive, rval))
            cur_alive = z3.BoolVal(False)
            break
        elif isinstance(st, A.If):
            cur_env, sub_rets, cur_alive = _exec_if(ctx, st, cur_env, cur_alive, obligations, assumptions)
            returns.extend(sub_rets)
        else:
            raise _Unsupported(f"unsupported statement {type(st).__name__}")
    return cur_env, returns, cur_alive


def _build_param_env(ctx, fn, assumptions, obligations):
    env = {}
    for pn, pt in fn.params:
        if pt == "int":
            env[pn] = ctx.z3.BitVec(pn, 64) if ctx.domain == "bv64" else ctx.z3.Int(pn)
        elif pt == "bool":
            env[pn] = ctx.z3.Bool(pn)
        elif _all_scalar_struct(ctx, pt):
            sval = _struct_sym_map(ctx, pn, pt)
            env[pn] = sval
            inv = _struct_inv_expr(ctx, sval, obligations, assumptions)
            if inv is not None:
                assumptions.append(inv)
        else:
            raise _Unsupported(f"unsupported parameter '{pn}: {pt}'")
    if not _is_scalar(fn.ret) and not _all_scalar_struct(ctx, fn.ret):
        raise _Unsupported(f"unsupported return type '{fn.ret}'")
    return env


def _format_sym(z3, model, sym):
    val = model.eval(sym, model_completion=True)
    if z3.is_bv_value(val):
        return val.as_signed_long()
    if z3.is_int_value(val):
        return val.as_long()
    if z3.is_bool(val):
        return bool(z3.is_true(val))
    return str(val)


def _format_model(z3, model, param_env):
    out = {}
    for name, sym in param_env.items():
        if _is_struct_val(sym):
            out[name] = {fk: _format_sym(z3, model, fv) for fk, fv in sym["fields"].items()}
        else:
            out[name] = _format_sym(z3, model, sym)
    return out


def _verify_one(ctx, fn, display_name=None, timeout_ms=2000):
    z3 = ctx.z3
    label = display_name or fn.name
    ctx.current_fn = label
    try:
        assumptions = []
        obligations = []
        param_env = _build_param_env(ctx, fn, assumptions, obligations)
        if getattr(fn, "requires", None) is not None:
            assumptions.append(_translate_expr(ctx, fn.requires, param_env, obligations, assumptions))
        _final_env, returns, _alive = _exec_block(
            ctx, fn.body.stmts, param_env, z3.BoolVal(True), obligations, assumptions,
        )
        if not returns:
            raise _Unsupported("function has no return expression")
        for guard, ret_val in returns:
            if getattr(fn, "ensures", None) is not None:
                post = _translate_expr(
                    ctx, fn.ensures, param_env, obligations, assumptions,
                    result_var=ret_val, alive=guard,
                )
                obligations.append(z3.Implies(guard, post))
            if _is_struct_val(ret_val):
                rinv = _struct_inv_expr(ctx, ret_val, obligations, assumptions)
                if rinv is not None:
                    obligations.append(z3.Implies(guard, rinv))
        solver = z3.Solver()
        solver.set("timeout", timeout_ms)
        if assumptions:
            solver.add(*assumptions)
        solver.add(z3.Not(z3.And(*obligations)) if obligations else z3.BoolVal(False))
        res = solver.check()
        if res == z3.unsat:
            return {"function": label, "status": "proved_smt", "domain": ctx.domain}
        if res == z3.sat:
            return {
                "function": label,
                "status": "counterexample",
                "domain": ctx.domain,
                "inputs": _format_model(z3, solver.model(), param_env),
            }
        return {"function": label, "status": "unknown", "reason": "solver returned unknown"}
    except _Unsupported as e:
        return {"function": label, "status": "unknown", "reason": str(e)}


def _collect_targets(program):
    targets = []
    for fn in program.funcs:
        if getattr(fn, "type_params", None) or getattr(fn, "is_extern", False):
            continue
        if fn.name != "main" and getattr(fn, "ensures", None) is not None:
            targets.append((fn.name, fn))
    for imp in (program.impls or []):
        if imp.trait is not None:
            continue
        for m in imp.methods:
            if getattr(m, "type_params", None):
                continue
            if getattr(m, "ensures", None) is not None:
                targets.append((f"{imp.struct}__{m.name}", m))
    return targets


def verify_smt(program, domain="mathematical_int", timeout_ms=2000):
    """Run opt-in Z3 SMT discharge on contracted functions and impl methods."""
    if domain not in ("mathematical_int", "bv64"):
        raise ValueError(f"unsupported SMT domain: {domain}")
    if importlib.util.find_spec("z3") is None:
        return {
            "available": False,
            "status": "unavailable",
            "note": "install z3-solver to enable SMT discharge",
            "results": [],
        }
    import z3  # type: ignore[import-untyped]
    ctx = _SmtCtx(z3, program, domain)
    results = [_verify_one(ctx, fn, display_name=name, timeout_ms=timeout_ms)
               for name, fn in _collect_targets(program)]
    if any(r["status"] == "counterexample" for r in results):
        overall = "counterexample"
    elif results and all(r["status"] == "proved_smt" for r in results):
        overall = "proved_smt"
    elif results:
        overall = "partial"
    else:
        overall = "no_targets"
    return {
        "available": True,
        "status": overall,
        "note": f"z3 {z3.get_version_string()} (domain: {domain})",
        "results": results,
    }
