"""Roadmap #5: seeded shuffle v1 (tests/test_shuffle_v1.py). Pure Qasida in
forge_lang/stdlib/shuffle.fg: Fisher-Yates with the rand.fg LCG, returns a
new array and leaves the input untouched. v1 limits: [int] and [float]
only, no [str] variant; seed must be non-negative.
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

IMP = 'import "shuffle.fg";\n'

DEMO_EXPECTED = '3\n4\n1\n2\n5\n1\n5\n3.5\n2.5\n1.5\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('empty input shuffles to empty', 'import "shuffle.fg";\nfn main() {\n  let s = shuffle_int([], 7);\n  println(len(s));\n}\n', '0\n'), ('one element stays put', 'import "shuffle.fg";\nfn main() {\n  let s = shuffle_int([9], 7);\n  println(s[0]);\n}\n', '9\n'), ('seed 0 on five ints', 'import "shuffle.fg";\nfn main() {\n  let s = shuffle_int([1, 2, 3, 4, 5], 0);\n  println(s[0]);\n  println(s[1]);\n  println(s[2]);\n  println(s[3]);\n  println(s[4]);\n}\n', '4\n5\n3\n2\n1\n'), ('float shuffle, seed 0', 'import "shuffle.fg";\nfn main() {\n  let s = shuffle_float([1.5, 2.5, 3.5], 0);\n  println(s[0]);\n  println(s[1]);\n  println(s[2]);\n}\n', '3.5\n2.5\n1.5\n'), ('input is untouched', 'import "shuffle.fg";\nfn main() {\n  let orig: [int] = [1, 2, 3];\n  let s = shuffle_int(orig, 7);\n  println(orig[0]);\n  println(orig[1]);\n  println(orig[2]);\n  println(len(s));\n}\n', '1\n2\n3\n3\n')]

# The shuffle API reports some errors by fail().
FAIL_CASES = [('negative seed fails', 'import "shuffle.fg";\nfn main() {\n  let s = shuffle_int([1, 2, 3], -1);\n  println(s[0]);\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "shuffle_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"shuffle demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"shuffle demo ({mode})")
    if not check("shuffle demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("shuffle demo parity")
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
    for rel in ("forge_lang/stdlib/shuffle.fg", "examples/shuffle_demo.fg"):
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
        c_path = os.path.join(td, "shuffle.c")
        bin_path = os.path.join(td, "shuffle_asan")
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
