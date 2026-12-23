"""Opt-in Z3 SMT contract verifier for Qasida (`qasida verify --smt`).

Translates straight-line / branching integer and boolean Qasida functions
into Z3 formulas and checks:

    requires(params)  ==>  ensures(params, result)

Supported domains (`--smt-domain`):
  - `mathematical_int` (default): unbounded `z3.Int` (fast; matches safe-mode
    no-wrap semantics when overflow cannot occur).
  - `bv64`: 64-bit signed two's-complement `z3.BitVec(64)` (catches wraparound
    bugs such as `x + 1 > x` at `INT64_MAX`).

Division/modulo by zero is tracked explicitly as a potential counterexample.
Any unsupported construct widens to `unknown`, never `proved_smt`.
If `z3-solver` is not installed, `verify_smt()` returns `available: False`.
"""

import importlib.util

from . import ast_nodes as A


class _Unsupported(Exception):
    pass


def _translate_binop(z3, op, lhs, rhs, domain, div_checks):
    if op in ("/", "%"):
        zero = z3.BitVecVal(0, 64) if domain == "bv64" else z3.IntVal(0)
        div_checks.append(rhs == zero)
        if domain == "bv64":
            return lhs / rhs if op == "/" else z3.SRem(lhs, rhs)
        return lhs / rhs if op == "/" else lhs % rhs
    table = {
        "+": lambda a, b: a + b,
        "-": lambda a, b: a - b,
        "*": lambda a, b: a * b,
        "==": lambda a, b: a == b,
        "!=": lambda a, b: a != b,
        "<": lambda a, b: a < b,
        "<=": lambda a, b: a <= b,
        ">": lambda a, b: a > b,
        ">=": lambda a, b: a >= b,
        "&&": z3.And,
        "||": z3.Or,
    }
    fn = table.get(op)
    if fn is None:
        raise _Unsupported(f"unsupported operator '{op}'")
    return fn(lhs, rhs)


def _translate_expr(z3, expr, env, domain, div_checks, result_var=None):
    if isinstance(expr, A.IntLit):
        return z3.BitVecVal(expr.value, 64) if domain == "bv64" else z3.IntVal(expr.value)
    if isinstance(expr, A.BoolLit):
        return z3.BoolVal(expr.value)
    if isinstance(expr, A.Var):
        if expr.name == "result" and result_var is not None:
            return result_var
        if expr.name in env:
            return env[expr.name]
        raise _Unsupported(f"unknown variable '{expr.name}'")
    if isinstance(expr, A.UnaryOp):
        inner = _translate_expr(z3, expr.expr, env, domain, div_checks, result_var)
        if expr.op == "-":
            return -inner
        if expr.op == "!":
            return z3.Not(inner)
        raise _Unsupported(f"unsupported unary op '{expr.op}'")
    if isinstance(expr, A.BinOp):
        lhs = _translate_expr(z3, expr.left, env, domain, div_checks, result_var)
        rhs = _translate_expr(z3, expr.right, env, domain, div_checks, result_var)
        return _translate_binop(z3, expr.op, lhs, rhs, domain, div_checks)
    raise _Unsupported(f"unsupported expression {type(expr).__name__}")


def _exec_block(z3, stmts, env, domain, div_checks):
    """Symbolically execute statements, returning (env, [(guard, value), ...], alive)."""
    cur_env = dict(env)
    returns = []
    alive = z3.BoolVal(True)
    for st in stmts:
        if isinstance(st, (A.Let, A.Assign)):
            cur_env[st.name] = _translate_expr(z3, st.expr, cur_env, domain, div_checks)
        elif isinstance(st, A.Return):
            if st.expr is None:
                raise _Unsupported("void return in ensures function")
            returns.append((alive, _translate_expr(z3, st.expr, cur_env, domain, div_checks)))
            alive = z3.BoolVal(False)
            break
        elif isinstance(st, A.If):
            cond = _translate_expr(z3, st.cond, cur_env, domain, div_checks)
            t_env, t_rets, t_alive = _exec_block(z3, st.then.stmts, cur_env, domain, div_checks)
            e_stmts = st.els.stmts if st.els is not None else []
            e_env, e_rets, e_alive = _exec_block(z3, e_stmts, cur_env, domain, div_checks)
            for g, v in t_rets:
                returns.append((z3.And(alive, cond, g), v))
            for g, v in e_rets:
                returns.append((z3.And(alive, z3.Not(cond), g), v))
            merged = {}
            for k in set(t_env) | set(e_env):
                if k in t_env and k in e_env:
                    merged[k] = z3.If(cond, t_env[k], e_env[k])
                else:
                    merged[k] = t_env.get(k, e_env.get(k))
            cur_env = merged
            alive = z3.And(alive, z3.Or(z3.And(cond, t_alive), z3.And(z3.Not(cond), e_alive)))
        else:
            raise _Unsupported(f"unsupported statement {type(st).__name__}")
    return cur_env, returns, alive


def _build_param_env(z3, fn, domain):
    env = {}
    for pn, pt in fn.params:
        if pt == "int":
            env[pn] = z3.BitVec(pn, 64) if domain == "bv64" else z3.Int(pn)
        elif pt == "bool":
            env[pn] = z3.Bool(pn)
        else:
            raise _Unsupported(f"non-int/bool parameter '{pn}: {pt}'")
    if fn.ret not in ("int", "bool"):
        raise _Unsupported(f"non-int/bool return type '{fn.ret}'")
    return env


def _format_model(z3, model, param_env):
    out = {}
    for name, sym in param_env.items():
        val = model.eval(sym, model_completion=True)
        if z3.is_bv_value(val):
            out[name] = val.as_signed_long()
        elif z3.is_int_value(val):
            out[name] = val.as_long()
        elif z3.is_bool(val):
            out[name] = bool(z3.is_true(val))
        else:
            out[name] = str(val)
    return out


def _verify_one(z3, fn, domain="mathematical_int", timeout_ms=2000):
    try:
        param_env = _build_param_env(z3, fn, domain)
        req_divs = []
        req_expr = (
            _translate_expr(z3, fn.requires, param_env, domain, req_divs)
            if getattr(fn, "requires", None) is not None
            else z3.BoolVal(True)
        )
        body_divs = []
        _final_env, returns, _alive = _exec_block(z3, fn.body.stmts, param_env, domain, body_divs)
        if not returns:
            raise _Unsupported("function has no return expression")
        checks = []
        for guard, ret_val in returns:
            post_divs = []
            post = _translate_expr(z3, fn.ensures, param_env, domain, post_divs, result_var=ret_val)
            checks.append(z3.And(guard, z3.Not(post)))
            checks.extend(z3.And(guard, dz) for dz in post_divs)
        checks.extend(req_divs)
        checks.extend(body_divs)
        solver = z3.Solver()
        solver.set("timeout", timeout_ms)
        solver.add(req_expr)
        solver.add(z3.Or(*checks))
        res = solver.check()
        if res == z3.unsat:
            return {"function": fn.name, "status": "proved_smt", "domain": domain}
        if res == z3.sat:
            return {
                "function": fn.name,
                "status": "counterexample",
                "domain": domain,
                "inputs": _format_model(z3, solver.model(), param_env),
            }
        return {"function": fn.name, "status": "unknown", "reason": "solver returned unknown"}
    except _Unsupported as e:
        return {"function": fn.name, "status": "unknown", "reason": str(e)}


def verify_smt(program, domain="mathematical_int", timeout_ms=2000):
    """Run opt-in Z3 SMT discharge on contracted functions in `program`."""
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
    results = []
    for fn in program.funcs:
        if getattr(fn, "type_params", None) or getattr(fn, "is_extern", False):
            continue
        if fn.name == "main" or getattr(fn, "ensures", None) is None:
            continue
        results.append(_verify_one(z3, fn, domain=domain, timeout_ms=timeout_ms))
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
