"""Roadmap #92 (sklearn-lite): logistic regression v1 (tests/test_logreg_v1.py).
Pure Qasida in forge_lang/stdlib/logreg.fg: binary logistic regression via
SGD (fixed learning rate + epochs, weights start at 0), sigmoid clamped to
[-30, 30], loss is mean binary cross-entropy with p clamped to [1e-12,
1-1e-12]. v1 limits: binary labels only, no regularisation, no minibatches.
All expected values were hand-computed before the first Qasida run; the demo
output was cross-checked against the independent Python replica in
~/workspace/blackmoon-iso/daily-20261204/replica_libs04.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "logreg.fg";\n'

DEMO_EXPECTED = '4.59815\n-6.53277\n0.0511214\n0.0142916\n0\n0.993054\n1\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('10 epochs on the demo data', 'import "logreg.fg";\nfn main() {\n  let m = logreg_fit([0.0, 1.0, 2.0, 3.0], [0, 0, 1, 1], 4, 1, 0.5, 10);\n  println(m.weights[0]);\n  println(m.bias);\n  println(m.loss);\n  println(logreg_prob(m, [1.5]));\n}\n', '1.90092\n-2.03513\n0.23352\n0.693438\n'), ('two points, 20 epochs', 'import "logreg.fg";\nfn main() {\n  let m = logreg_fit([0.0, 1.0], [0, 1], 2, 1, 0.5, 20);\n  println(m.weights[0]);\n  println(m.bias);\n  println(m.loss);\n}\n', '2.83355\n-1.07057\n0.22654\n'), ('predict follows the 0.5 threshold', 'import "logreg.fg";\nfn main() {\n  let m = logreg_fit([0.0, 1.0, 2.0, 3.0], [0, 0, 1, 1], 4, 1, 0.5, 100);\n  println(logreg_predict(m, [0.0]));\n  println(logreg_predict(m, [3.0]));\n}\n', '0\n1\n')]

# The logreg API reports some errors by fail().
FAIL_CASES = [('fit with mismatched lengths fails', 'import "logreg.fg";\nfn main() {\n  let m = logreg_fit([0.0, 1.0], [0], 2, 1, 0.5, 10);\n  println(m.loss);\n}\n'), ('fit with 0 epochs fails', 'import "logreg.fg";\nfn main() {\n  let m = logreg_fit([0.0, 1.0], [0, 1], 2, 1, 0.5, 0);\n  println(m.loss);\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "logreg_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"logreg demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"logreg demo ({mode})")
    if not check("logreg demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("logreg demo parity")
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
    for rel in ("forge_lang/stdlib/logreg.fg", "examples/logreg_demo.fg"):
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
        c_path = os.path.join(td, "logreg.c")
        bin_path = os.path.join(td, "logreg_asan")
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
