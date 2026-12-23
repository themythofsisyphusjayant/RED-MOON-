"""RGB/HSV/HSL conversion v1 (tests/test_colorsys_v1.py). Pure Qasida
in forge_lang/stdlib/colorsys.fg: rgb_to_hsv, hsv_to_rgb and
hsl_to_rgb; hue is in degrees 0..360, s/v/l in 0..1, rgb ints are
rounded half-up (x*255+0.5, truncated) and clamped to 0..255.
Split with color.fg, which owns hex conversion and rgb_to_hsl;
colorsys owns the HSV pair and the HSL inverse. v1 limits: no
out-of-range inputs (they fail), h=360 reads as 0.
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

IMP = 'import "colorsys.fg";\n'

DEMO_EXPECTED = '0\n1\n1\n120\n1\n1\n0\n0\n0.501961\n0\n255\n0\n128\n128\n128\n255\n0\n0\n0\n128\n0\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('blue and yellow hsv', 'import "colorsys.fg";\nfn main() {\n  let b: Hsv = cs_rgb_to_hsv(0, 0, 255);\n  println(b.h);\n  println(b.s);\n  println(b.v);\n  let y: Hsv = cs_rgb_to_hsv(255, 255, 0);\n  println(y.h);\n  println(y.s);\n  println(y.v);\n}\n', '240\n1\n1\n60\n1\n1\n'), ('hsv and hsl back to rgb', 'import "colorsys.fg";\nfn main() {\n  let c1: Rgb = cs_hsv_to_rgb(240.0, 1.0, 1.0);\n  println(c1.r);\n  println(c1.g);\n  println(c1.b);\n  let c2: Rgb = cs_hsv_to_rgb(60.0, 1.0, 1.0);\n  println(c2.r);\n  println(c2.g);\n  println(c2.b);\n  let c3: Rgb = cs_hsl_to_rgb(240.0, 1.0, 0.5);\n  println(c3.r);\n  println(c3.g);\n  println(c3.b);\n}\n', '0\n0\n255\n255\n255\n0\n0\n0\n255\n'), ('half-value red and light grey', 'import "colorsys.fg";\nfn main() {\n  let c1: Rgb = cs_hsv_to_rgb(0.0, 1.0, 0.5);\n  println(c1.r);\n  println(c1.g);\n  println(c1.b);\n  let c2: Rgb = cs_hsl_to_rgb(0.0, 0.0, 0.75);\n  println(c2.r);\n  println(c2.g);\n  println(c2.b);\n}\n', '128\n0\n0\n191\n191\n191\n')]

# The colorsys API reports some errors by fail() (or the compiler
# rejects the program); the check is only that the run fails.
FAIL_CASES = [('saturation above 1 fails', 'import "colorsys.fg";\nfn main() {\n  let c: Rgb = cs_hsv_to_rgb(0.0, 2.0, 1.0);\n  println(c.r);\n}\n'), ('hue above 360 fails', 'import "colorsys.fg";\nfn main() {\n  let c: Rgb = cs_hsl_to_rgb(400.0, 1.0, 0.5);\n  println(c.r);\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "colorsys_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"colorsys demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"colorsys demo ({mode})")
    if not check("colorsys demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("colorsys demo parity")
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
    for rel in ("forge_lang/stdlib/colorsys.fg", "examples/colorsys_demo.fg"):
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
        c_path = os.path.join(td, "colorsys.c")
        bin_path = os.path.join(td, "colorsys_asan")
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
