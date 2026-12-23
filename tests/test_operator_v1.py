"""Operators as named functions v1 (tests/test_operator_v1.py). Pure
Qasida in forge_lang/stdlib/operator.fg: add/sub/mul/div/mod/neg,
eq/lt/gt, and/or/not, concat, getitem for [int] and [str]. Division
and modulo follow C int semantics (truncation toward zero); div/mod
by zero and out-of-range getitem fail. v1 limits: int/bool/str
only, no float ops.
All expected values were hand-computed before the first Qasida run; the demo
output was cross-checked against the independent Python replica in
~/workspace/blackmoon-iso/daily-20261206/replica_libs06.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "operator.fg";\n'

DEMO_EXPECTED = '7\n6\n15\n3\n2\n-9\ntrue\ntrue\nfalse\nfalse\ntrue\nfalse\nfoobar\n20\na\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('negative division follows C truncation', 'import "operator.fg";\nfn main() {\n  println(op_div(0 - 17, 5));\n  println(op_mod(0 - 17, 5));\n  println(op_neg(0 - 5));\n  println(op_mul(0 - 3, 0 - 4));\n}\n', '-3\n-2\n5\n12\n'), ('comparisons and bool ops', 'import "operator.fg";\nfn main() {\n  println(op_eq(0, 0));\n  println(op_lt(5, 5));\n  println(op_gt(0 - 1, 0 - 2));\n  println(op_and(false, false));\n  println(op_or(false, true));\n  println(op_not(false));\n}\n', 'true\nfalse\ntrue\nfalse\ntrue\ntrue\n'), ('empty concat, single-element getitem', 'import "operator.fg";\nfn main() {\n  println(op_concat("", "x"));\n  println(op_getitem_int([5], 0));\n  println(op_getitem_str(["z"], 0));\n}\n', 'x\n5\nz\n')]

# The operator API reports some errors by fail() (or the compiler
# rejects the program); the check is only that the run fails.
FAIL_CASES = [('div by zero fails', 'import "operator.fg";\nfn main() {\n  println(op_div(1, 0));\n}\n'), ('getitem past the end fails', 'import "operator.fg";\nfn main() {\n  println(op_getitem_int([1], 5));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "operator_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"operator demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"operator demo ({mode})")
    if not check("operator demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("operator demo parity")
    for name, prog, expected in OK_CASES:
        for mode, prefix in MODES:
            with tempfile.NamedTemporaryFile("w", suffix=".fg",
                                            delete=False, dir=ROOT) as f:
                f.write(prog)
                path = f.name
            try:
                r = run([sys.executable, os.path.join(ROOT, "forge.py")] +
                        prefix + ["run", path], ROOT)
                ok = r.returncode == 0 and r.stdout == expected
                if not check(f"{name} ({mode})", ok,
                             f"(rc={r.returncode} out={r.stdout!r} "
                             f"err={r.stderr[:200]!r})"):
                    failures.append(f"{name} ({mode})")
            finally:
                os.unlink(path)
    for name, prog in FAIL_CASES:
        for mode, prefix in MODES:
            with tempfile.NamedTemporaryFile("w", suffix=".fg",
                                            delete=False, dir=ROOT) as f:
                f.write(prog)
                path = f.name
            try:
                r = run([sys.executable, os.path.join(ROOT, "forge.py")] +
                        prefix + ["run", path], ROOT)
                ok = r.returncode != 0
                if not check(f"{name} ({mode})", ok,
                             f"(rc={r.returncode} out={r.stdout!r} "
                             f"err={r.stderr[:200]!r})"):
                    failures.append(f"{name} ({mode})")
            finally:
                os.unlink(path)
    # fmt idempotent on both new files.
    for rel in ("forge_lang/stdlib/operator.fg", "examples/operator_demo.fg"):
        p = os.path.join(ROOT, rel)
        rf = run([sys.executable, os.path.join(ROOT, "forge.py"),
                  "fmt", p], ROOT)
        if not check(f"fmt runs ({rel})", rf.returncode == 0,
                     rf.stderr.strip()):
            failures.append(f"fmt runs ({rel})")
            continue
        rf2 = run([sys.executable, os.path.join(ROOT, "forge.py"),
                   "fmt", "--check", p], ROOT)
        if not check(f"fmt idempotent ({rel})", rf2.returncode == 0,
                     rf2.stderr.strip()):
            failures.append(f"fmt idempotent ({rel})")
    # ASan: the demo runs clean.
    with tempfile.TemporaryDirectory() as td:
        c_path = os.path.join(td, "operator.c")
        bin_path = os.path.join(td, "operator_asan")
        r = run([sys.executable, os.path.join(ROOT, "forge.py"), "emit",
                 demo], ROOT)
        with open(c_path, "w") as f:
            f.write(r.stdout)
        cc = run(["cc", "-g", "-fsanitize=address", "-o", bin_path, c_path,
                  "-lssl", "-lcrypto", "-lm"], ROOT)
        if cc.returncode != 0:
            check("ASan build", False, f"(cc err={cc.stderr[:300]!r})")
            failures.append("ASan build")
        else:
            r = run([bin_path], ROOT)
            ok = (r.returncode == 0 and r.stdout == DEMO_EXPECTED
                  and "ERROR" not in r.stderr)
            if not check("ASan run clean", ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:300]!r})"):
                failures.append("ASan run")
    if failures:
        print(f"FAILURES: {len(failures)}: {failures}")
        return 1
    total = 18
    print(f"ALL PASS ({total} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
