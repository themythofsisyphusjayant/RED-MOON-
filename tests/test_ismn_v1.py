#!/usr/bin/env python3
"""Library daily-ten 30 Dec 2026: ismn v1 (tests/test_ismn_v1.py).
Pure Qasida in forge_lang/stdlib/ismn.fg: ISMN-13 check digit, completion and validation (9790 prefix).
All expected values computed by an independent Python reference
(~/workspace/blackmoon-iso/lib-20261230/gen.py, reference.txt)
before the first Qasida run. Every case runs under BOTH
compilers (hosted + python), mirroring test_sedol_v1.py.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "ismn.fg";\n'

DEMO_EXPECTED = '5\n9790123456785\ntrue\nfalse\n9790000000001\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('valid roundtrip', 'import "ismn.fg";\nfn main() {\n  println(ismn_valid("9790123456785"));\n  println(ismn_valid("9790123456786"));\n}\n', 'true\nfalse\n'), ('prefix required', 'import "ismn.fg";\nfn main() {\n  println(ismn_valid("9780123456789"));\n  println(ismn_valid("97901234567"));\n}\n', 'false\nfalse\n'), ('check digit', 'import "ismn.fg";\nfn main() {\n  println(ismn_check_digit("979000000000"));\n}\n', '1\n')]

# The ismn API reports these errors by fail().
FAIL_CASES = [('wrong prefix fails', 'import "ismn.fg";\nfn main() {\n  println(ismn_check_digit("978012345678"));\n}\n'), ('short fails', 'import "ismn.fg";\nfn main() {\n  println(ismn_check_digit("97901234567"));\n}\n'), ('non-digit fails', 'import "ismn.fg";\nfn main() {\n  println(ismn_check_digit("97901234567A"));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, check=False, cwd=cwd, capture_output=True, text=True)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "ismn_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"ismn demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"ismn demo ({mode})")
    if not check("ismn demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("ismn demo parity")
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
    for rel in ("forge_lang/stdlib/ismn.fg", "examples/ismn_demo.fg"):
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
        c_path = os.path.join(td, "ismn.c")
        bin_path = os.path.join(td, "ismn_asan")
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
