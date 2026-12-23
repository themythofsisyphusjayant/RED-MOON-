"""Binary search on sorted arrays v1 (tests/test_bisect_v1.py). Pure
Qasida in forge_lang/stdlib/bisect.fg: bisect_left/right and
insort for [int] and [str]. Qasida has no < on strings, so the str
variants compare with a printable-ASCII rank table (bi_rank /
bi_cmp_str). v1 limits: ASCII strings only, caller keeps the
array sorted, insort inserts after equal elements.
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

IMP = 'import "bisect.fg";\n'

DEMO_EXPECTED = '2\n3\n3\n0\n5\n6\n6\n1\n2\n1\n4\nblueberry\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('empty array: both ends are 0, insort builds one element', 'import "bisect.fg";\nfn main() {\n  let xs: [int] = [];\n  println(bi_left_int(xs, 5));\n  println(bi_right_int(xs, 5));\n  let ins: [int] = bi_insort_int(xs, 5);\n  println(len(ins));\n  println(ins[0]);\n}\n', '0\n0\n1\n5\n'), ('duplicates: left is 0, right is past all of them', 'import "bisect.fg";\nfn main() {\n  let xs: [int] = [2, 2, 2];\n  println(bi_left_int(xs, 2));\n  println(bi_right_int(xs, 2));\n  let ins: [int] = bi_insort_int(xs, 2);\n  println(len(ins));\n  println(ins[3]);\n}\n', '0\n3\n4\n2\n'), ('str: before, after, and between', 'import "bisect.fg";\nfn main() {\n  let ws: [str] = ["b", "d"];\n  println(bi_left_str(ws, "a"));\n  println(bi_right_str(ws, "z"));\n  println(bi_left_str(ws, "c"));\n  let ins: [str] = bi_insort_str(ws, "c");\n  println(ins[1]);\n}\n', '0\n2\n1\nc\n')]

# The bisect API reports some errors by fail() (or the compiler
# rejects the program); the check is only that the run fails.
FAIL_CASES = [('int search over a str array is a type error', 'import "bisect.fg";\nfn main() {\n  println(bi_left_int(["a"], 1));\n}\n'), ('str insort into an int array is a type error', 'import "bisect.fg";\nfn main() {\n  let ins: [str] = bi_insort_str([1], "x");\n  println(len(ins));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "bisect_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"bisect demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"bisect demo ({mode})")
    if not check("bisect demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("bisect demo parity")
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
    for rel in ("forge_lang/stdlib/bisect.fg", "examples/bisect_demo.fg"):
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
        c_path = os.path.join(td, "bisect.c")
        bin_path = os.path.join(td, "bisect_asan")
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
