#!/usr/bin/env python3
"""Library daily-ten 29 Dec 2026: base64url v1 (tests/test_base64url_v1.py).
Pure Qasida in forge_lang/stdlib/base64url.fg: Base64url (RFC 4648, unpadded) encode/decode/valid.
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

IMP = 'import "base64url.fg";\n'

DEMO_EXPECTED = 'Zm9vYmFy\nfoobar\n-_8\ntrue\nfalse\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('rfc vectors', 'import "base64url.fg";\nfn main() {\n  println(base64url_encode_str("f"));\n  println(base64url_encode_str("fo"));\n  println(base64url_encode_str("foo"));\n}\n', 'Zg\nZm8\nZm9v\n'), ('round trip', 'import "base64url.fg";\nfn main() {\n  println(base64url_decode_str(base64url_encode_str("Qasida")));\n}\n', 'Qasida\n'), ('url alphabet bytes', 'import "base64url.fg";\nfn main() {\n  println(base64url_encode_bytes([255, 255, 255]));\n  println(len(base64url_decode_bytes("-_8")));\n}\n', '____\n2\n')]

# The base64url API reports these errors by fail().
FAIL_CASES = [('length one fails', 'import "base64url.fg";\nfn main() {\n  println(base64url_decode_str("Z"));\n}\n'), ('bad char fails', 'import "base64url.fg";\nfn main() {\n  println(base64url_decode_str("Zm9v!"));\n}\n'), ('byte too large fails', 'import "base64url.fg";\nfn main() {\n  println(base64url_encode_bytes([256]));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, check=False, cwd=cwd, capture_output=True, text=True)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "base64url_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"base64url demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"base64url demo ({mode})")
    if not check("base64url demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("base64url demo parity")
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
    for rel in ("forge_lang/stdlib/base64url.fg", "examples/base64url_demo.fg"):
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
        c_path = os.path.join(td, "base64url.c")
        bin_path = os.path.join(td, "base64url_asan")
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
