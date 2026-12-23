"""Roadmap #92 (sklearn-lite): decision-tree-lite v1
(tests/test_dectree_v1.py). Pure Qasida in
forge_lang/stdlib/dectree.fg: greedy Gini splits over
feature midpoints, flat-array tree (feature/threshold/
left/right/value/is_leaf), max-depth stop, majority leaves.
v1 limits: axis-aligned thresholds only, no pruning, no
missing values, float features only.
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

IMP = 'import "dectree.fg";\n'

DEMO_EXPECTED = '3\n0\n2.5\n0\n1\n1\n1\n0\n1\n1.5\n1\n1\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('depth-1 stump splits on the best feature', 'import "dectree.fg";\nfn main() {\n  let t = dt_train([[1.0, 1.0], [2.0, 1.0], [1.0, 2.0], [2.0, 2.0]], [0, 0, 1, 1], 2, 1);\n  println(len(t.feature));\n  println(t.feature[0]);\n  println(t.threshold[0]);\n  println(dt_predict(t, [1.0, 1.0]));\n  println(dt_predict(t, [2.0, 2.5]));\n}\n', '3\n1\n1.5\n0\n1\n'), ('pure data becomes a single leaf', 'import "dectree.fg";\nfn main() {\n  let t = dt_train([[1.0, 1.0], [2.0, 2.0], [3.0, 3.0]], [1, 1, 1], 2, 3);\n  println(len(t.feature));\n  println(t.is_leaf[0]);\n  println(t.value[0]);\n  println(dt_predict(t, [9.0, 9.0]));\n}\n', '1\ntrue\n1\n1\n'), ('gini of a pure set is zero', 'import "dectree.fg";\nfn main() {\n  println(dt_gini([0, 0, 1, 1], [0, 1], 2));\n  println(dt_gini([0, 0, 1, 1], [0, 1, 2, 3], 2));\n}\n', '0\n0.5\n'), ('majority breaks ties toward the lowest class', 'import "dectree.fg";\nfn main() {\n  println(dt_majority([0, 1], [0, 1], 2));\n}\n', '0\n'), ('sort floats', 'import "dectree.fg";\nfn main() {\n  let s = dt_sort_floats([3.0, 1.0, 2.0]);\n  println(s[0]);\n  println(s[1]);\n  println(s[2]);\n}\n', '1\n2\n3\n')]

# The dectree API reports some errors by fail().
FAIL_CASES = [('train with 0 samples fails', 'import "dectree.fg";\nfn main() {\n  let xs: [[float]] = [];\n  let ys: [int] = [];\n  let t = dt_train(xs, ys, 2, 2);\n  println(len(t.feature));\n}\n'), ('train with max_depth -1 fails', 'import "dectree.fg";\nfn main() {\n  let t = dt_train([[1.0, 1.0], [1.0, 2.0], [2.0, 1.0], [2.0, 2.0], [3.0, 1.0], [3.0, 2.0], [4.0, 1.0], [4.0, 2.0]], [0, 0, 0, 0, 1, 1, 1, 1], 2, 0 - 1);\n  println(len(t.feature));\n}\n'), ('train with 1 class fails', 'import "dectree.fg";\nfn main() {\n  let t = dt_train([[1.0, 1.0], [1.0, 2.0], [2.0, 1.0], [2.0, 2.0], [3.0, 1.0], [3.0, 2.0], [4.0, 1.0], [4.0, 2.0]], [0, 0, 0, 0, 1, 1, 1, 1], 1, 2);\n  println(len(t.feature));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "dectree_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"dectree demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"dectree demo ({mode})")
    if not check("dectree demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("dectree demo parity")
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
    for rel in ("forge_lang/stdlib/dectree.fg", "examples/dectree_demo.fg"):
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
        c_path = os.path.join(td, "dectree.c")
        bin_path = os.path.join(td, "dectree_asan")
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
    total = 24
    print(f"ALL PASS ({total} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
