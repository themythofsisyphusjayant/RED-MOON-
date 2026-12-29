#!/usr/bin/env python3
"""Library daily-ten 28 Dec 2026: macaddr v1 (tests/test_macaddr_v1.py).
Pure Qasida in forge_lang/stdlib/macaddr.fg: MAC address validation, normalization, int conversion, flags.
All expected values are known vectors / hand-computed
before the first Qasida run. Every case runs under BOTH
compilers (hosted + python), mirroring test_crc8_v1.py.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "macaddr.fg";\n'

DEMO_EXPECTED = 'true\n00:1A:2B:3C:4D:5E\n112394521950\n00:1A:2B:3C:4D:5E\ntrue\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('normalize', 'import "macaddr.fg";\nfn main() {\n  println(macaddr_normalize("aa-bb-cc-dd-ee-ff"));\n}\n', 'AA:BB:CC:DD:EE:FF\n'), ('multicast', 'import "macaddr.fg";\nfn main() {\n  println(macaddr_is_multicast("01:00:5E:00:00:01"));\n  println(macaddr_is_multicast("00:1A:2B:3C:4D:5E"));\n}\n', 'true\nfalse\n'), ('invalid checks', 'import "macaddr.fg";\nfn main() {\n  println(macaddr_valid("00:1A:2B:3C:4D"));\n  println(macaddr_valid("00:1A:2B:3C:4D:5G"));\n}\n', 'false\nfalse\n')]

# The macaddr API reports these errors by fail().
FAIL_CASES = [('bad hex fails', 'import "macaddr.fg";\nfn main() {\n  println(macaddr_normalize("00:1A:2B:3C:4D:5G"));\n}\n'), ('short fails', 'import "macaddr.fg";\nfn main() {\n  println(macaddr_to_int("00:1A:2B"));\n}\n'), ('int too large fails', 'import "macaddr.fg";\nfn main() {\n  println(macaddr_from_int(281474976710656));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, check=False, cwd=cwd, capture_output=True, text=True)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "macaddr_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"macaddr demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"macaddr demo ({mode})")
    if not check("macaddr demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("macaddr demo parity")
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
    for rel in ("forge_lang/stdlib/macaddr.fg", "examples/macaddr_demo.fg"):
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
        c_path = os.path.join(td, "macaddr.c")
        bin_path = os.path.join(td, "macaddr_asan")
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
