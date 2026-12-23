"""Roadmap #2 remainder: dominant eigenvalue/vector via power iteration v1
(tests/test_eigen_v1.py). Pure Qasida in forge_lang/stdlib/eigen.fg:
deterministic all-ones start normalised by 1/sqrt(n), fixed iteration
count, Rayleigh quotient for the value. v1 limits: dominant pair only,
no full eigendecomposition; fails on a zero matrix; convergence is
the caller's iters, no tolerance stop.
All expected values were hand-computed before the first Qasida run; the demo
output was cross-checked against the independent Python replica in
~/workspace/blackmoon-iso/daily-20261205/replica_libs05.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "eigen.fg";\n'

DEMO_EXPECTED = '3\n0.707107\n0.707107\n4\n0.707107\n0.707107\n4\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('2x2 [[2,1],[1,2]] has value 3', 'import "eigen.fg";\nfn main() {\n  let e = eigen_dominant([2.0, 1.0, 1.0, 2.0], 2, 50);\n  println(e.value);\n  println(e.vector[0]);\n  println(e.vector[1]);\n}\n', '3\n0.707107\n0.707107\n'), ('1x1 [[7]] has value 7, vector [1]', 'import "eigen.fg";\nfn main() {\n  let e = eigen_dominant([7.0], 1, 10);\n  println(e.value);\n  println(e.vector[0]);\n}\n', '7\n1\n'), ('swap matrix has value 1', 'import "eigen.fg";\nfn main() {\n  let e = eigen_dominant([0.0, 1.0, 1.0, 0.0], 2, 50);\n  println(e.value);\n  println(e.vector[0]);\n  println(e.vector[1]);\n}\n', '1\n0.707107\n0.707107\n')]

# The eigen API reports some errors by fail().
FAIL_CASES = [('n=0 fails', 'import "eigen.fg";\nfn main() {\n  let e = eigen_dominant([], 0, 10);\n  println(e.value);\n}\n'), ('data length mismatch fails', 'import "eigen.fg";\nfn main() {\n  let e = eigen_dominant([1.0, 2.0], 2, 10);\n  println(e.value);\n}\n'), ('0 iters fails', 'import "eigen.fg";\nfn main() {\n  let e = eigen_dominant([2.0, 1.0, 1.0, 2.0], 2, 0);\n  println(e.value);\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "eigen_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"eigen demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"eigen demo ({mode})")
    if not check("eigen demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("eigen demo parity")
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
    for rel in ("forge_lang/stdlib/eigen.fg", "examples/eigen_demo.fg"):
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
        c_path = os.path.join(td, "eigen.c")
        bin_path = os.path.join(td, "eigen_asan")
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
    total = 20
    print(f"ALL PASS ({total} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
