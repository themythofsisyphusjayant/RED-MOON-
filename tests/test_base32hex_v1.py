#!/usr/bin/env python3
"""Library daily-ten 30 Dec 2026: base32hex v1 (tests/test_base32hex_v1.py).
Pure Qasida in forge_lang/stdlib/base32hex.fg: RFC 4648 base32hex encode/decode with padding.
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

IMP = 'import "base32hex.fg";\n'

DEMO_EXPECTED = 'CPNMUOJ1E8======\nCO======\nfoobar\n91KG====\nHi\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('rfc vectors', 'import "base32hex.fg";\nfn main() {\n  println(base32hex_encode_str("fo"));\n  println(base32hex_encode_str("foo"));\n  println(base32hex_encode_str("foob"));\n  println(base32hex_encode_str("fooba"));\n}\n', 'CPNG====\nCPNMU===\nCPNMUOG=\nCPNMUOJ1\n'), ('decode', 'import "base32hex.fg";\nfn main() {\n  println(base32hex_decode_str("CPNMU==="));\n  println(base32hex_decode_str(""));\n}\n', 'foo\n\n'), ('empty encode', 'import "base32hex.fg";\nfn main() {\n  println(base32hex_encode_str(""));\n  println(base32hex_encode_bytes([]));\n}\n', '\n\n')]

# The base32hex API reports these errors by fail().
FAIL_CASES = [('bad char fails', 'import "base32hex.fg";\nfn main() {\n  println(base32hex_decode("CPNMUOJW"));\n}\n'), ('bad length fails', 'import "base32hex.fg";\nfn main() {\n  println(base32hex_decode("CPN"));\n}\n'), ('byte range fails', 'import "base32hex.fg";\nfn main() {\n  println(base32hex_encode_bytes([256]));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, check=False, cwd=cwd, capture_output=True, text=True)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "base32hex_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"base32hex demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"base32hex demo ({mode})")
    if not check("base32hex demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("base32hex demo parity")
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
    for rel in ("forge_lang/stdlib/base32hex.fg", "examples/base32hex_demo.fg"):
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
        c_path = os.path.join(td, "base32hex.c")
        bin_path = os.path.join(td, "base32hex_asan")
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
