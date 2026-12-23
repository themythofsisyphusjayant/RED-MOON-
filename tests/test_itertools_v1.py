"""Iterator helpers over arrays v1 (tests/test_itertools_v1.py). Pure
Qasida in forge_lang/stdlib/itertools.fg: take / drop / chain /
zip (interleaved flat, up to the shorter input) / enumerate (flat
[index, value, ...]) for [int], plus take / drop / chain for [str];
every helper returns a new array and never mutates its input. v1
limits: no lazy iterators (eager arrays), no float/str zip.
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

IMP = 'import "itertools.fg";\n'

DEMO_EXPECTED = '1\n2\n3\n3\n4\n5\n1\n2\n3\n4\n1\n10\n2\n20\n3\n30\n0\n7\n1\n8\na\nb\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('take clamps past the end, drop past the end is empty', 'import "itertools.fg";\nfn main() {\n  let t: [int] = it_take_int([1, 2, 3], 5);\n  let d: [int] = it_drop_int([1, 2, 3], 5);\n  let c: [int] = it_chain_int([], [9]);\n  println(len(t));\n  println(t[2]);\n  println(len(d));\n  println(len(c));\n  println(c[0]);\n}\n', '3\n3\n0\n1\n9\n'), ('zip stops at the shorter input, enumerate of empty is empty', 'import "itertools.fg";\nfn main() {\n  let z: [int] = it_zip_int([1, 2], [10, 20, 30]);\n  let e: [int] = it_enumerate_int([]);\n  println(len(z));\n  println(z[0]);\n  println(z[1]);\n  println(z[2]);\n  println(z[3]);\n  println(len(e));\n}\n', '4\n1\n10\n2\n20\n0\n'), ('str take / drop / chain', 'import "itertools.fg";\nfn main() {\n  let t: [str] = it_take_str(["x", "y"], 1);\n  let d: [str] = it_drop_str(["x", "y"], 1);\n  let c: [str] = it_chain_str(["a"], ["b", "c"]);\n  println(t[0]);\n  println(d[0]);\n  println(len(c));\n  println(c[2]);\n}\n', 'x\ny\n3\nc\n')]

# The itertools API reports some errors by fail().
FAIL_CASES = [('negative take fails', 'import "itertools.fg";\nfn main() {\n  let t: [int] = it_take_int([1, 2, 3], -1);\n  println(len(t));\n}\n'), ('negative drop fails', 'import "itertools.fg";\nfn main() {\n  let t: [int] = it_drop_int([1, 2, 3], -1);\n  println(len(t));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "itertools_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"itertools demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"itertools demo ({mode})")
    if not check("itertools demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("itertools demo parity")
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
    for rel in ("forge_lang/stdlib/itertools.fg", "examples/itertools_demo.fg"):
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
        c_path = os.path.join(td, "itertools.c")
        bin_path = os.path.join(td, "itertools_asan")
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
