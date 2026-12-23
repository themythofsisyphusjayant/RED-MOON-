"""Roadmap #92 (sklearn-lite): standard scaler v1 (tests/test_scaler_v1.py).
Pure Qasida in forge_lang/stdlib/scaler.fg: per-column mean and population
std (divide by n); a zero-variance column gets scale 1 so transform stays
defined; transform and inverse_transform round-trip. v1 limits: no
robust (median/IQR) scaling, no sparse input.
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

IMP = 'import "scaler.fg";\n'

DEMO_EXPECTED = '2\n5\n0.816497\n1\n-1.22474\n0\n1.22474\n1\n3\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('classic eight-value column has mean 5, std 2', 'import "scaler.fg";\nfn main() {\n  let data: [float] = [2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0];\n  let s = scaler_fit(data, 8, 1);\n  let t = scaler_transform(s, data, 8, 1);\n  println(s.mean[0]);\n  println(s.scale[0]);\n  println(t[0]);\n  println(t[7]);\n}\n', '5\n2\n-1.5\n2\n'), ('inverse transform round-trips', 'import "scaler.fg";\nfn main() {\n  let data: [float] = [10.0, 20.0];\n  let s = scaler_fit(data, 2, 1);\n  let t = scaler_transform(s, data, 2, 1);\n  let inv = scaler_inverse_transform(s, t, 2, 1);\n  println(inv[0]);\n  println(inv[1]);\n}\n', '10\n20\n'), ('constant column gets scale 1', 'import "scaler.fg";\nfn main() {\n  let data: [float] = [7.0, 7.0, 7.0];\n  let s = scaler_fit(data, 3, 1);\n  let t = scaler_transform(s, data, 3, 1);\n  println(s.scale[0]);\n  println(t[0]);\n}\n', '1\n0\n')]

# The scaler API reports some errors by fail().
FAIL_CASES = [('fit with a short data array fails', 'import "scaler.fg";\nfn main() {\n  let s = scaler_fit([1.0, 2.0], 3, 1);\n  println(s.mean[0]);\n}\n'), ('fit with 0 columns fails', 'import "scaler.fg";\nfn main() {\n  let s = scaler_fit([1.0, 2.0], 2, 0);\n  println(s.mean[0]);\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "scaler_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"scaler demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"scaler demo ({mode})")
    if not check("scaler demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("scaler demo parity")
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
    for rel in ("forge_lang/stdlib/scaler.fg", "examples/scaler_demo.fg"):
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
        c_path = os.path.join(td, "scaler.c")
        bin_path = os.path.join(td, "scaler_asan")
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
