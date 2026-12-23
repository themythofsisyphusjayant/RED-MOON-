"""Roadmap #92 (sklearn-lite): k-means clustering v1
(tests/test_kmeans_v1.py). Pure Qasida in
forge_lang/stdlib/kmeans.fg: deterministic init (first k
points), assign/update iterations, inertia. v1 limits: 2-D
points only, fixed iteration count (no convergence stop),
empty clusters keep their previous centroid.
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

IMP = 'import "kmeans.fg";\n'

DEMO_EXPECTED = '1.33333\n1.33333\n8.33333\n8.33333\n0\n0\n0\n1\n1\n1\n2.66667\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('one cluster is the mean', 'import "kmeans.fg";\nfn main() {\n  let pts: [Pt] = [Pt { x: 0.0, y: 0.0 }, Pt { x: 2.0, y: 0.0 }, Pt { x: 0.0, y: 2.0 }];\n  let m = kmeans(pts, 1, 5);\n  println(m.centroids[0].x);\n  println(m.centroids[0].y);\n  println(m.labels[0]);\n  println(m.labels[1]);\n  println(m.labels[2]);\n  println(m.inertia);\n}\n', '0.666667\n0.666667\n0\n0\n0\n5.33333\n'), ('two clusters after one iteration', 'import "kmeans.fg";\nfn main() {\n  let pts: [Pt] = [Pt { x: 1.0, y: 1.0 }, Pt { x: 1.0, y: 2.0 }, Pt { x: 2.0, y: 1.0 }, Pt { x: 8.0, y: 8.0 }, Pt { x: 8.0, y: 9.0 }, Pt { x: 9.0, y: 8.0 }];\n  let m = kmeans(pts, 2, 1);\n  println(m.centroids[0].x);\n  println(m.centroids[0].y);\n  println(m.centroids[1].x);\n  println(m.centroids[1].y);\n  println(m.labels[0]);\n  println(m.labels[1]);\n  println(m.labels[2]);\n  println(m.labels[3]);\n  println(m.labels[4]);\n  println(m.labels[5]);\n  println(m.inertia);\n}\n', '1.5\n1\n6.5\n6.75\n0\n1\n0\n1\n1\n1\n72.25\n')]

# The kmeans API reports some errors by fail().
FAIL_CASES = [('k of 0 fails', 'import "kmeans.fg";\nfn main() {\n  let pts: [Pt] = [Pt { x: 0.0, y: 0.0 }];\n  let m = kmeans(pts, 0, 1);\n  println(m.inertia);\n}\n'), ('more clusters than points fails', 'import "kmeans.fg";\nfn main() {\n  let pts: [Pt] = [Pt { x: 0.0, y: 0.0 }];\n  let m = kmeans(pts, 2, 1);\n  println(m.inertia);\n}\n'), ('0 iterations fails', 'import "kmeans.fg";\nfn main() {\n  let pts: [Pt] = [Pt { x: 0.0, y: 0.0 }];\n  let m = kmeans(pts, 1, 0);\n  println(m.inertia);\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "kmeans_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"kmeans demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"kmeans demo ({mode})")
    if not check("kmeans demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("kmeans demo parity")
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
    for rel in ("forge_lang/stdlib/kmeans.fg", "examples/kmeans_demo.fg"):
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
        c_path = os.path.join(td, "kmeans.c")
        bin_path = os.path.join(td, "kmeans_asan")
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
