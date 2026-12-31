#!/usr/bin/env python3
"""Library daily-ten 31 Dec 2026: ulid v1 (tests/test_ulid_v1.py).
Pure Qasida in forge_lang/stdlib/ulid.fg: ULID validation, 48-bit timestamp decode, construction from timestamp.
All expected values computed by an independent Python reference
(~/workspace/blackmoon-iso/lib-20261231/gen.py, reference.txt)
before the first Qasida run. Every case runs under BOTH
compilers (hosted + python), mirroring the 30 Dec batch.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "ulid.fg";\n'

DEMO_EXPECTED = 'true\n1469922850259\n01ARZ3NDEKTSV4RRFFQ69G5FAV\nfalse\n281474976710655\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('boundaries', 'import "ulid.fg";\nfn main() {\n  println(ulid_timestamp("00000000000000000000000000"));\n  println(ulid_valid("7ZZZZZZZZZZZZZZZZZZZZZZZZZ"));\n}\n', '0\ntrue\n'), ('alphabet', 'import "ulid.fg";\nfn main() {\n  println(ulid_valid("01ARZ3NDEKTSV4RRFFQ69G5FAI"));\n  println(ulid_valid("01arz3ndektsv4rrffq69g5fav"));\n}\n', 'false\ntrue\n'), ('construct', 'import "ulid.fg";\nfn main() {\n  println(ulid_from_timestamp(0, "0000000000000000"));\n  println(ulid_from_timestamp(1000, "0123456789ABCDEF"));\n}\n', '00000000000000000000000000\n00000000Z80123456789ABCDEF\n')]

# The ulid API reports these errors by fail().
FAIL_CASES = [('negative fails', 'import "ulid.fg";\nfn main() {\n  println(ulid_from_timestamp(0 - 1, "0000000000000000"));\n}\n'), ('too large fails', 'import "ulid.fg";\nfn main() {\n  println(ulid_from_timestamp(281474976710656, "0000000000000000"));\n}\n'), ('short randomness fails', 'import "ulid.fg";\nfn main() {\n  println(ulid_from_timestamp(0, "ABC"));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, check=False, cwd=cwd, capture_output=True, text=True)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "ulid_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"ulid demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"ulid demo ({mode})")
    if not check("ulid demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("ulid demo parity")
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
    for rel in ("forge_lang/stdlib/ulid.fg", "examples/ulid_demo.fg"):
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
        c_path = os.path.join(td, "ulid.c")
        bin_path = os.path.join(td, "ulid_asan")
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
