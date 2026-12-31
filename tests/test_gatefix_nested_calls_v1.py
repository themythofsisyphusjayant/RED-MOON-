"""Gate-fix C: deeply nested calls must not make either
compiler quadratic (fuzz seed 189: 1399 nested calls timed
out the 20 s hosted/python comparison), and the freshness
taint discipline must keep its exact meaning.

The quadratic forms were: loopproof's fresh scan re-walking
every call's argument subtrees to taint Vars (now a single
walk carrying a taint context, mirrored in
selfhost_loopproof.fg), and the contracts walk computing
call-argument roots / has-call per nested subexpression
even with no facts live (now skipped when facts is empty,
mirrored in selfhost_check.fg).

Python harness (named exception, like the other
tests/test_*_v1.py drivers): it drives both compilers and
times the Python fresh scan in-process. Exits 0 only if
every check passes.
"""
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]
FAILURES = []


def check(name, ok, detail=""):
    print(("  PASS " if ok else "  FAIL ") + name
          + ((" " + detail) if detail and not ok else ""))
    if not ok:
        FAILURES.append(name)


def run(args, timeout=20):
    env = dict(os.environ)
    env.pop("QASIDA_COMPILER", None)
    try:
        r = subprocess.run(FORGE + args, check=False, cwd=ROOT, env=env,
                           capture_output=True, text=True,
                           timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired:
        return 124, "", f"timed out after {timeout}s"


def nested_prog(outer, side):
    # Fuzz seed 189 shape: many nested calls at moderate
    # depth (a pure chain this long would exceed the parse
    # depth limit). Value: side chain is side + 1, so main
    # prints 1 + outer * (side + 1).
    def chain(n):
        expr = "1"
        for _ in range(n):
            expr = f"h({expr}, 1)"
        return expr
    expr = "1"
    for _ in range(outer):
        expr = f"h({expr}, {chain(side)})"
    return ("fn h(a: int, b: int) -> int { return a + b; }\n"
            "fn main() -> int {\n"
            f"    println({expr});\n"
            "    return 0;\n}\n")


HOIST_FRESH = (
    "fn main() -> int {\n"
    "    let mut a: [int] = [];\n"
    "    let mut i: int = 0;\n"
    "    while i < 10 { push(a, i); i = i + 1; }\n"
    "    let mut s: int = 0;\n"
    "    let mut k: int = 0;\n"
    "    while k < len(a) { s = s + a[k]; k = k + 1; }\n"
    "    println(s);\n"
    "    return 0;\n}\n")

HOIST_TAINTED = (
    "fn sink(xs: [int]) -> int { return len(xs); }\n"
    "fn main() -> int {\n"
    "    let mut a: [int] = [];\n"
    "    let mut i: int = 0;\n"
    "    while i < 10 { push(a, i); i = i + 1; }\n"
    "    let mut s: int = 0;\n"
    "    let mut k: int = 0;\n"
    "    while k < len(a) { s = s + a[k]; k = k + 1; }\n"
    "    println(s, sink(a));\n"
    "    return 0;\n}\n")


def main():
    with tempfile.TemporaryDirectory() as td:
        # Seed-189 shape: a long chain of nested calls.
        # Emit must finish well inside the fuzz tool's 20 s
        # per-phase timeout on both compilers, byte-identical.
        path = os.path.join(td, "nested.fg")
        with open(path, "w") as f:
            f.write(nested_prog(40, 40))
        emits = {}
        for mode, prefix in (("hosted", []),
                             ("python", ["--python"])):
            t0 = time.time()
            rc, out, err = run(prefix + ["emit", path])
            dt = time.time() - t0
            emits[mode] = out
            check(f"nested-1640 emit ({mode}) within 20s",
                  rc == 0 and bool(out),
                  f"rc={rc} dt={dt:.1f}s err={err[:160]!r}")
        check("nested-1640 emit byte-identical hosted vs python",
              bool(emits["hosted"])
              and emits["hosted"] == emits["python"])
        for mode, prefix in (("hosted", []),
                             ("python", ["--python"])):
            rc, out, err = run(prefix + ["run", path,
                                         "--mode", "safe"])
            check(f"nested-1640 run ({mode})",
                  rc == 0 and out == "1641\n",
                  f"rc={rc} out={out!r} err={err[:160]!r}")

        # Freshness taint meaning is unchanged: push/len do
        # not taint the array (restrict hoist fires), passing
        # it to a user call does (no hoist). Both compilers.
        for name, prog, want_hoist in (
                ("fresh", HOIST_FRESH, True),
                ("call-tainted", HOIST_TAINTED, False)):
            p = os.path.join(td, name + ".fg")
            with open(p, "w") as f:
                f.write(prog)
            for mode, prefix in (("hosted", []),
                                 ("python", ["--python"])):
                rc, out, err = run(prefix + ["emit", p])
                check(f"{name} hoist={want_hoist} ({mode})",
                      rc == 0
                      and (("__lp_data" in out) == want_hoist),
                      f"rc={rc} err={err[:160]!r}")

    # In-process: the Python fresh scan itself is linear.
    # The old per-call subtree re-walk needed seconds on a
    # tree this size; the context walk is milliseconds.
    # Built as an AST directly (source this size would
    # exceed the parse depth limit): 200 outer calls each
    # carrying a fresh 200-deep side chain, 40k calls.
    sys.path.insert(0, ROOT)
    from forge_lang import ast_nodes as A
    from forge_lang import loopproof

    def call(a, b):
        return A.Call("h", [a, b], 1, 1)

    expr = A.IntLit(1, 1, 1)
    for _ in range(200):
        side_expr = A.IntLit(1, 1, 1)
        for _ in range(200):
            side_expr = call(side_expr, A.IntLit(1, 1, 1))
        expr = call(expr, side_expr)
    fn = A.FuncDef("main", [], "int",
                   A.Block([A.ExprStmt(expr, 1, 1)]), 1, 1)
    t0 = time.process_time()
    _lc, _ln, _fc, _w, tainted = loopproof._fresh_scan(fn)
    dt = time.process_time() - t0
    check("fresh scan 40k nested calls linear (<1s)",
          dt < 1.0, f"dt={dt:.2f}s")
    check("fresh scan 40k nested calls taints nothing",
          tainted == set(), f"tainted={tainted!r}")

    if FAILURES:
        print(f"FAIL: {len(FAILURES)} check(s) failed: "
              + ", ".join(FAILURES))
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
