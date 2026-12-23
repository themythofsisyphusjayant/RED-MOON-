"""Roadmap #72 (parallel): parallel-map/reduce/filter v1
(tests/test_pmap_v1.py). Pure Qasida in
forge_lang/stdlib/pmap.fg: chunked map/reduce/filter over
function values, same chunking shape as parallel.fg.
Honest note (same as parallel.fg): Qasida has no true
threads yet, so chunks run one after another in order;
results are identical to the single-pass versions.
v1 limits: [int] only, init must be the identity for the
reduce function, chunks run sequentially.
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

IMP = 'import "pmap.fg";\n'

DEMO_EXPECTED = '2\n4\n6\n8\n10\n12\n14\n16\n36\n2\n4\n6\n8\n4\n4\n2\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('map with more chunks than elements', 'import "pmap.fg";\nfn dbl(x: int) -> int {\n    return x * 2;\n}\n\nfn main() {\n  let m = pmap_map([5], dbl, 4);\n  println(m[0]);\n}\n', '10\n'), ('reduce with multiply', 'import "pmap.fg";\nfn mul(a: int, b: int) -> int {\n    return a * b;\n}\n\nfn main() {\n  println(pmap_reduce([1, 2, 3, 4], mul, 1, 2));\n}\n', '24\n'), ('filter keeps order across chunks', 'import "pmap.fg";\nfn is_even(x: int) -> bool {\n    return x % 2 == 0;\n}\n\nfn main() {\n  let f = pmap_filter([3, 1, 4, 1, 5, 9, 2, 6], is_even, 3);\n  println(f[0]);\n  println(f[1]);\n  println(f[2]);\n}\n', '4\n2\n6\n'), ('chunk sizes', 'import "pmap.fg";\nfn main() {\n  let a = pmap_chunks(7, 3);\n  println(a[0]);\n  println(a[1]);\n  println(a[2]);\n  let b = pmap_chunks(0, 2);\n  println(b[0]);\n  println(b[1]);\n}\n', '3\n3\n1\n0\n0\n'), ('map over empty input', 'import "pmap.fg";\nfn dbl(x: int) -> int {\n    return x * 2;\n}\n\nfn main() {\n  let xs: [int] = [];\n  println(len(pmap_map(xs, dbl, 2)));\n}\n', '0\n')]

# The pmap API reports some errors by fail().
FAIL_CASES = [('map with 0 chunks fails', 'import "pmap.fg";\nfn dbl(x: int) -> int {\n    return x * 2;\n}\n\nfn main() {\n  let m = pmap_map([1], dbl, 0);\n  println(len(m));\n}\n'), ('reduce with 0 chunks fails', 'import "pmap.fg";\nfn add(a: int, b: int) -> int {\n    return a + b;\n}\n\nfn main() {\n  println(pmap_reduce([1], add, 0, 0));\n}\n'), ('chunks with 0 chunks fails', 'import "pmap.fg";\nfn main() {\n  let a = pmap_chunks(4, 0);\n  println(len(a));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "pmap_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"pmap demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"pmap demo ({mode})")
    if not check("pmap demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("pmap demo parity")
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
    for rel in ("forge_lang/stdlib/pmap.fg", "examples/pmap_demo.fg"):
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
        c_path = os.path.join(td, "pmap.c")
        bin_path = os.path.join(td, "pmap_asan")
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
