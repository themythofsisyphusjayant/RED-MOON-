"""Roadmap #92 (sklearn-lite): seeded train/test split v1 (tests/test_split_v1.py).
Pure Qasida in forge_lang/stdlib/split.fg: Fisher-Yates over the index list
with the rand.fg LCG, train size is floor(n * ratio), first train_n shuffled
indices are the train set. v1 limits: no stratification, seed must be
non-negative.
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

IMP = 'import "split.fg";\n'

DEMO_EXPECTED = '3\n7\n0\n2\n6\n4\n1\n9\n5\n8\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('seed 1, ratio 0.5 on 6 samples', 'import "split.fg";\nfn main() {\n  let s = split_data(6, 0.5, 1);\n  println(s.train_idx[0]);\n  println(s.train_idx[1]);\n  println(s.train_idx[2]);\n  println(s.test_idx[0]);\n  println(s.test_idx[1]);\n  println(s.test_idx[2]);\n}\n', '2\n1\n4\n3\n5\n0\n'), ('ratio 0.8, seed 7 on 10 samples', 'import "split.fg";\nfn main() {\n  let s = split_data(10, 0.8, 7);\n  println(s.train_idx[0]);\n  println(s.train_idx[7]);\n  println(s.test_idx[0]);\n  println(s.test_idx[1]);\n}\n', '5\n2\n7\n9\n'), ('same seed gives the same split', 'import "split.fg";\nfn main() {\n  let a = split_data(10, 0.7, 42);\n  let b = split_data(10, 0.7, 42);\n  println(a.train_idx[0]);\n  println(b.train_idx[0]);\n}\n', '3\n3\n')]

# The split API reports some errors by fail().
FAIL_CASES = [('ratio 0.0 fails', 'import "split.fg";\nfn main() {\n  let s = split_data(10, 0.0, 42);\n  println(len(s.train_idx));\n}\n'), ('ratio 1.0 fails', 'import "split.fg";\nfn main() {\n  let s = split_data(10, 1.0, 42);\n  println(len(s.train_idx));\n}\n'), ('n=1 fails', 'import "split.fg";\nfn main() {\n  let s = split_data(1, 0.5, 42);\n  println(len(s.train_idx));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "split_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"split demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"split demo ({mode})")
    if not check("split demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("split demo parity")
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
    for rel in ("forge_lang/stdlib/split.fg", "examples/split_demo.fg"):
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
        c_path = os.path.join(td, "split.c")
        bin_path = os.path.join(td, "split_asan")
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
