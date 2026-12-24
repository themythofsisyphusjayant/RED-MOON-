"""Library daily-ten 24 Dec 2026: roman v1 (tests/test_roman_v1.py).
Pure Qasida in forge_lang/stdlib/roman.fg: Roman numerals 1-3999: from int, to int (canonical only), valid.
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

IMP = 'import "roman.fg";\n'

DEMO_EXPECTED = 'MCMXCIV\nMMXXVI\n1994\nXLIX\ntrue\nfalse\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('known values', 'import "roman.fg";\nfn main() {\n  println(roman_from_int(4));\n  println(roman_from_int(9));\n  println(roman_from_int(3999));\n  println(roman_to_int("MMMCMXCIX"));\n}\n', 'IV\nIX\nMMMCMXCIX\n3999\n'), ('round trip', 'import "roman.fg";\nfn main() {\n  println(roman_to_int(roman_from_int(2026)));\n  println(roman_from_int(roman_to_int("CDXLIV")));\n}\n', '2026\nCDXLIV\n'), ('non-canonical invalid', 'import "roman.fg";\nfn main() {\n  println(roman_valid("VX"));\n  println(roman_valid(""));\n  println(roman_valid("IC"));\n}\n', 'false\nfalse\nfalse\n')]

# The roman API reports these errors by fail().
FAIL_CASES = [('zero fails', 'import "roman.fg";\nfn main() {\n  println(roman_from_int(0));\n}\n'), ('too large fails', 'import "roman.fg";\nfn main() {\n  println(roman_from_int(4000));\n}\n'), ('non-canonical fails', 'import "roman.fg";\nfn main() {\n  println(roman_to_int("IIII"));\n}\n'), ('bad char fails', 'import "roman.fg";\nfn main() {\n  println(roman_to_int("ABC"));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, check=False, cwd=cwd, capture_output=True, text=True)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "roman_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"roman demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"roman demo ({mode})")
    if not check("roman demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("roman demo parity")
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
    for rel in ("forge_lang/stdlib/roman.fg", "examples/roman_demo.fg"):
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
        c_path = os.path.join(td, "roman.c")
        bin_path = os.path.join(td, "roman_asan")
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
