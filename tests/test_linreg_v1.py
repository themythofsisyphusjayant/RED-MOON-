"""Roadmap #92 (sklearn-lite): simple linear regression v1
(tests/test_linreg_v1.py). Pure Qasida in
forge_lang/stdlib/linreg.fg: least-squares slope/intercept,
predict, R-squared. v1 limits: one feature only, no
regularisation, R-squared is undefined (0/0) on a constant y.
All expected values were hand-computed before the first Qasida run; the demo
output was cross-checked against the independent Python replica in
~/workspace/blackmoon-iso/daily-20261203/replica_libs.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "linreg.fg";\n'

DEMO_EXPECTED = '2\n1\n1\n5\n13\n0.5\n0.666667\n0.75\n2.66667\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('exact fit', 'import "linreg.fg";\nfn main() {\n  let m = linreg_fit([0.0, 1.0, 2.0], [1.0, 3.0, 5.0]);\n  println(m.slope);\n  println(m.intercept);\n  println(m.r2);\n  println(linreg_predict(m, 3.0));\n}\n', '2\n1\n1\n7\n'), ('negative slope', 'import "linreg.fg";\nfn main() {\n  let m = linreg_fit([1.0, 2.0, 3.0], [3.0, 2.0, 1.0]);\n  println(m.slope);\n  println(m.intercept);\n  println(m.r2);\n  println(linreg_predict(m, 0.0));\n}\n', '-1\n4\n1\n4\n'), ('noisy fit R-squared', 'import "linreg.fg";\nfn main() {\n  let m = linreg_fit([1.0, 2.0, 3.0], [1.0, 2.0, 2.0]);\n  println(m.slope);\n  println(m.intercept);\n  println(m.r2);\n}\n', '0.5\n0.666667\n0.75\n')]

# The linreg API reports some errors by fail().
FAIL_CASES = [('fit with 1 point fails', 'import "linreg.fg";\nfn main() {\n  let m = linreg_fit([1.0], [2.0]);\n  println(m.slope);\n}\n'), ('fit with mismatched lengths fails', 'import "linreg.fg";\nfn main() {\n  let m = linreg_fit([1.0, 2.0], [1.0]);\n  println(m.slope);\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "linreg_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"linreg demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"linreg demo ({mode})")
    if not check("linreg demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("linreg demo parity")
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
    for rel in ("forge_lang/stdlib/linreg.fg", "examples/linreg_demo.fg"):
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
        c_path = os.path.join(td, "linreg.c")
        bin_path = os.path.join(td, "linreg_asan")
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
