"""Roadmap #92 (sklearn-lite): deterministic k-fold splits v1 (tests/test_crossval_v1.py).
Pure Qasida in forge_lang/stdlib/crossval.fg: round-robin fold assignment
(sample i goes to fold i % k), train/test index lists per fold. v1 limits:
no shuffling before folding, no stratification.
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

IMP = 'import "crossval.fg";\n'

DEMO_EXPECTED = '3\n10\n0\n1\n2\n6\n4\n1\n0\n8\n9\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('k equals n gives one test sample per fold', 'import "crossval.fg";\nfn main() {\n  let f = crossval_folds(4, 4);\n  let test = crossval_test_idx(f, 2);\n  let train = crossval_train_idx(f, 2);\n  println(f.fold_of[3]);\n  println(len(test));\n  println(test[0]);\n  println(len(train));\n}\n', '3\n1\n2\n3\n'), ('k=2 splits odd and even', 'import "crossval.fg";\nfn main() {\n  let f = crossval_folds(5, 2);\n  let train = crossval_train_idx(f, 1);\n  let test = crossval_test_idx(f, 1);\n  println(len(train));\n  println(len(test));\n  println(train[2]);\n  println(test[1]);\n}\n', '3\n2\n4\n3\n'), ('fold 1 of the demo split', 'import "crossval.fg";\nfn main() {\n  let f = crossval_folds(10, 3);\n  let train = crossval_train_idx(f, 1);\n  let test = crossval_test_idx(f, 1);\n  println(len(train));\n  println(len(test));\n  println(train[0]);\n  println(test[2]);\n}\n', '7\n3\n0\n7\n')]

# The crossval API reports some errors by fail().
FAIL_CASES = [('k=1 fails', 'import "crossval.fg";\nfn main() {\n  let f = crossval_folds(10, 1);\n  println(f.k);\n}\n'), ('k greater than n fails', 'import "crossval.fg";\nfn main() {\n  let f = crossval_folds(3, 5);\n  println(f.k);\n}\n'), ('fold out of range fails', 'import "crossval.fg";\nfn main() {\n  let f = crossval_folds(10, 3);\n  let train = crossval_train_idx(f, 3);\n  println(len(train));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "crossval_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"crossval demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"crossval demo ({mode})")
    if not check("crossval demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("crossval demo parity")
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
    for rel in ("forge_lang/stdlib/crossval.fg", "examples/crossval_demo.fg"):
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
        c_path = os.path.join(td, "crossval.c")
        bin_path = os.path.join(td, "crossval_asan")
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
