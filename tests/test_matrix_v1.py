"""Roadmap #8: dense matrix linalg v1 (tests/test_matrix_v1.py). Pure Qasida in
forge_lang/stdlib/matrix.fg, built on tensor.fg (flat row-major Tensor):
add, mul and transpose delegate to tensor.fg; det 2x2/3x3 and inverse 2x2
are implemented here. v1 limits: 2x2 inverse only, no LU/QR; the demo
imports the stdlib file by relative path because the legacy
examples/matrix.fg program shadows a bare import from examples/.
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

IMP = 'import "matrix.fg";\n'

DEMO_EXPECTED = '6\n12\n19\n50\n3\n-2\n1\n-2\n1\n1.5\n-0.5\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('identity times A is A', 'import "matrix.fg";\nfn main() {\n  let i = matrix_new(2, 2, [1.0, 0.0, 0.0, 1.0]);\n  let a = matrix_new(2, 2, [2.0, 3.0, 4.0, 5.0]);\n  let m = matrix_mul(i, a);\n  println(m.data[0]);\n  println(m.data[1]);\n  println(m.data[2]);\n  println(m.data[3]);\n  println(matrix_det2(i));\n}\n', '2\n3\n4\n5\n1\n'), ('singular 3x3 has det 0', 'import "matrix.fg";\nfn main() {\n  let a = matrix_new(3, 3, [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0]);\n  println(matrix_det3(a));\n}\n', '0\n'), ('transpose twice is the identity', 'import "matrix.fg";\nfn main() {\n  let a = matrix_new(2, 2, [1.0, 2.0, 3.0, 4.0]);\n  let t = matrix_transpose(matrix_transpose(a));\n  println(t.data[1]);\n}\n', '2\n')]

# The matrix API reports some errors by fail().
FAIL_CASES = [('det2 on a 3x3 fails', 'import "matrix.fg";\nfn main() {\n  let a = matrix_new(3, 3, [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0]);\n  println(matrix_det2(a));\n}\n'), ('inverse of a singular matrix fails', 'import "matrix.fg";\nfn main() {\n  let a = matrix_new(2, 2, [1.0, 2.0, 2.0, 4.0]);\n  let inv = matrix_inv2(a);\n  println(inv.data[0]);\n}\n'), ('add with mismatched shapes fails', 'import "matrix.fg";\nfn main() {\n  let a = matrix_new(2, 2, [1.0, 2.0, 3.0, 4.0]);\n  let b = matrix_new(3, 3, [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0]);\n  let c = matrix_add(a, b);\n  println(c.data[0]);\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "matrix_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"matrix demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"matrix demo ({mode})")
    if not check("matrix demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("matrix demo parity")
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
    for rel in ("forge_lang/stdlib/matrix.fg", "examples/matrix_demo.fg"):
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
        c_path = os.path.join(td, "matrix.c")
        bin_path = os.path.join(td, "matrix_asan")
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
