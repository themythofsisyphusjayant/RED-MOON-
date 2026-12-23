"""Substitute for parallelmap (pmap.fg already provides pmap_map /
pmap_reduce / pmap_filter and parallel.fg adds affine/reduce/filter,
so the parallel map/reduce/filter surface already exists): 2-D
k-d tree v1 (tests/test_kdtree_v1.py). Pure Qasida in
forge_lang/stdlib/kdtree.fg: array-backed nodes, balanced build by
median split cycling the axis (insertion sort per level), nearest
neighbour by branch-and-bound with strict-less updates. v1 limits:
2-D float points only, no deletion, no k-nearest.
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

IMP = 'import "kdtree.fg";\n'

DEMO_EXPECTED = '1\n1.41421\n0\n2.23607\n3\n1.41421\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('demo points, nearest to (4, 5) is point 1', 'import "kdtree.fg";\nfn main() {\n  let t = kdtree_build([1.0, 3.0, 5.0, 7.0, 2.0], [2.0, 4.0, 1.0, 8.0, 6.0]);\n  println(kdtree_size(t));\n  println(kdtree_nearest(t, 4.0, 5.0));\n  println(kdtree_nearest_dist(t, 4.0, 5.0));\n}\n', '5\n1\n1.41421\n'), ('one point is always nearest', 'import "kdtree.fg";\nfn main() {\n  let t = kdtree_build([9.0], [9.0]);\n  println(kdtree_nearest(t, 0.0, 0.0));\n  println(kdtree_nearest_dist(t, 0.0, 0.0));\n}\n', '0\n12.7279\n'), ('corners: (9, 1) is nearest point 1, (1, 9) is point 2', 'import "kdtree.fg";\nfn main() {\n  let t = kdtree_build([0.0, 10.0, 0.0, 10.0], [0.0, 0.0, 10.0, 10.0]);\n  println(kdtree_nearest(t, 9.0, 1.0));\n  println(kdtree_nearest(t, 1.0, 9.0));\n}\n', '1\n2\n')]

# The kdtree API reports some errors by fail().
FAIL_CASES = [('empty build fails', 'import "kdtree.fg";\nfn main() {\n  let t = kdtree_build([], []);\n  println(kdtree_size(t));\n}\n'), ('mismatched lengths fail', 'import "kdtree.fg";\nfn main() {\n  let t = kdtree_build([1.0], [1.0, 2.0]);\n  println(kdtree_size(t));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "kdtree_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"kdtree demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"kdtree demo ({mode})")
    if not check("kdtree demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("kdtree demo parity")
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
    for rel in ("forge_lang/stdlib/kdtree.fg", "examples/kdtree_demo.fg"):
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
        c_path = os.path.join(td, "kdtree.c")
        bin_path = os.path.join(td, "kdtree_asan")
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
