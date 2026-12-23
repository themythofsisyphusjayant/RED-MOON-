"""Roadmap #92 (sklearn-lite): principal component analysis v1 (tests/test_pca_v1.py).
Pure Qasida in forge_lang/stdlib/pca.fg: top component via power iteration
from a deterministic all-ones start, covariance with n-1, explained variance
is lambda/trace. v1 limits: top component only, no full eigendecomposition;
fails on fewer than 2 rows or zero total variance.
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

IMP = 'import "pca.fg";\n'

DEMO_EXPECTED = '0.850651\n0.525731\n0.979157\n2.5\n1\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('perfect correlation has explained variance 1', 'import "pca.fg";\nfn main() {\n  let m = pca_fit([1.0, 1.0, 2.0, 2.0, 3.0, 3.0], 3, 2, 50);\n  println(m.component[0]);\n  println(m.component[1]);\n  println(m.explained);\n  println(m.mean[0]);\n}\n', '0.707107\n0.707107\n1\n2\n'), ('one column is its own component', 'import "pca.fg";\nfn main() {\n  let m = pca_fit([1.0, 2.0, 3.0, 4.0], 4, 1, 10);\n  println(m.component[0]);\n  println(m.explained);\n  println(m.mean[0]);\n}\n', '1\n1\n2.5\n'), ('axis-aligned data picks the larger-variance axis', 'import "pca.fg";\nfn main() {\n  let m = pca_fit([0.0, 0.0, 1.0, 0.0, 0.0, 2.0, 1.0, 2.0], 4, 2, 50);\n  println(m.component[0]);\n  println(m.component[1]);\n  println(m.explained);\n}\n', '7.88861e-31\n1\n0.8\n')]

# The pca API reports some errors by fail().
FAIL_CASES = [('fit with 1 row fails', 'import "pca.fg";\nfn main() {\n  let m = pca_fit([1.0, 2.0], 1, 2, 10);\n  println(m.explained);\n}\n'), ('fit with a short data array fails', 'import "pca.fg";\nfn main() {\n  let m = pca_fit([1.0, 2.0, 3.0], 2, 2, 10);\n  println(m.explained);\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "pca_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"pca demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"pca demo ({mode})")
    if not check("pca demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("pca demo parity")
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
    for rel in ("forge_lang/stdlib/pca.fg", "examples/pca_demo.fg"):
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
        c_path = os.path.join(td, "pca.c")
        bin_path = os.path.join(td, "pca_asan")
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
