"""Finite model checking (`qasida modelcheck`, Blood steal).

Blood's verify.spec explores every reachable state and prints the
shortest counterexample path. Qasida's loom.fg only enumerates
two-thread counter interleavings; this is the general checker.

Spec (JSON):
  {"vars": {"inner": false, "outer": false},
   "actions": [{"name": "open_inner",
                "guard": "not inner",
                "set": {"inner": true}}],
   "invariant": "not (inner and outer)",
   "max_states": 100000}

Expressions are Python-like over the vars, evaluated through an
AST whitelist (no calls/attributes/subscripts). BFS from the
initial state, so a reported counterexample is a shortest path.
"""

import ast
import json
from collections import deque

_ALLOWED = (ast.Expression, ast.BoolOp, ast.UnaryOp, ast.BinOp,
            ast.Compare, ast.Name, ast.Load, ast.Constant,
            ast.And, ast.Or, ast.Not, ast.USub, ast.Add, ast.Sub,
            ast.Mult, ast.Mod, ast.Eq, ast.NotEq, ast.Lt, ast.LtE,
            ast.Gt, ast.GtE)


def _eval(expr, state):
    tree = ast.parse(expr, mode="eval")
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED):
            raise ValueError(f"disallowed expression element: "  # noqa: TRY004
                             f"{type(node).__name__} in {expr!r}")
        if isinstance(node, ast.Name) and node.id not in state:
            raise ValueError(f"unknown variable {node.id!r} in {expr!r}")
    return eval(compile(tree, "<modelcheck>", "eval"),
                {"__builtins__": {}}, dict(state))


def modelcheck(spec):
    """Return dict: ok, states explored, counterexample path or None."""
    initial = dict(spec["vars"])
    actions = spec.get("actions", [])
    invariant = spec["invariant"]
    max_states = int(spec.get("max_states", 100000))

    def key(state):
        return tuple(sorted(state.items()))

    if not _eval(invariant, initial):
        return {"ok": False, "states": 1,
                "counterexample": [{"action": None, "state": initial}]}
    seen = {key(initial)}
    queue = deque([(initial, [{"action": None, "state": initial}])])
    while queue:
        state, path = queue.popleft()
        for action in actions:
            guard = action.get("guard", "True")
            if not _eval(guard, state):
                continue
            nxt = dict(state)
            for var, value in action.get("set", {}).items():
                nxt[var] = (_eval(value, state)
                            if isinstance(value, str) else value)
            if key(nxt) in seen:
                continue
            seen.add(key(nxt))
            if len(seen) > max_states:
                return {"ok": None, "states": len(seen),
                        "counterexample": None,
                        "note": f"state limit {max_states} reached; "
                                "inconclusive, not verified"}
            npath = path + [{"action": action["name"], "state": nxt}]
            if not _eval(invariant, nxt):
                return {"ok": False, "states": len(seen),
                        "counterexample": npath}
            queue.append((nxt, npath))
    return {"ok": True, "states": len(seen), "counterexample": None}


def format_report(result):
    if result["ok"] is True:
        return (f"modelcheck: OK, invariant holds in all "
                f"{result['states']} reachable states\n")
    if result["ok"] is None:
        return f"modelcheck: INCONCLUSIVE, {result['note']}\n"
    lines = [(f"modelcheck: FAIL, invariant violated "
              f"({result['states']} states explored), "
              f"shortest counterexample:")]
    for step in result["counterexample"]:
        action = step["action"] or "init"
        state = json.dumps(step["state"], sort_keys=True)
        lines.append(f"  {action}: {state}")
    return "\n".join(lines) + "\n"
