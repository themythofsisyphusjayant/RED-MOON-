"""Library daily-ten 23 Dec 2026: zigzag v1 (tests/test_zigzag_v1.py).
Pure Qasida in forge_lang/stdlib/zigzag.fg: zigzag signed-to-unsigned mapping and inverse.
All expected values are known vectors / hand-computed
before the first Qasida run. Every case runs under BOTH
compilers (hosted + python), mirroring test_flock_v1.py.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "zigzag.fg";\n'

DEMO_EXPECTED = '0\n1\n2\n3\n4\n0\n-1\n1\n-2\n2\n-123456789\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('mapping table', 'import "zigzag.fg";\nfn main() {\n  println(zigzag_encode(0));\n  println(zigzag_encode(0 - 1));\n  println(zigzag_encode(1));\n  println(zigzag_encode(0 - 2));\n  println(zigzag_encode(2));\n}\n', '0\n1\n2\n3\n4\n'), ('inverse table', 'import "zigzag.fg";\nfn main() {\n  println(zigzag_decode(0));\n  println(zigzag_decode(1));\n  println(zigzag_decode(5));\n  println(zigzag_decode(6));\n}\n', '0\n-1\n-3\n3\n'), ('round trips', 'import "zigzag.fg";\nfn main() {\n  println(zigzag_decode(zigzag_encode(123456789)));\n  println(zigzag_decode(zigzag_encode(0 - 987654321)));\n}\n', '123456789\n-987654321\n'), ('range edge', 'import "zigzag.fg";\nfn main() {\n  println(zigzag_encode(4611686018427387903));\n  println(zigzag_decode(9223372036854775806));\n}\n', '9223372036854775806\n4611686018427387903\n')]

# The zigzag API reports these errors by fail().
FAIL_CASES = [('negative decode fails', 'import "zigzag.fg";\nfn main() {\n  println(zigzag_decode(0 - 1));\n}\n'), ('too-large encode fails', 'import "zigzag.fg";\nfn main() {\n  println(zigzag_encode(4611686018427387904));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, check=False, cwd=cwd, capture_output=True, text=True)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "zigzag_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"zigzag demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"zigzag demo ({mode})")
    if not check("zigzag demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("zigzag demo parity")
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
    for rel in ("forge_lang/stdlib/zigzag.fg", "examples/zigzag_demo.fg"):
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
        c_path = os.path.join(td, "zigzag.c")
        bin_path = os.path.join(td, "zigzag_asan")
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
    total = (2 + 1 + len(OK_CASES) * 2 + len(FAIL_CASES) * 2 + 4 + 1)
    print(f"ALL PASS ({total} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
