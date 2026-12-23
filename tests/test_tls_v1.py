"""Top-500 #202: TLS record-layer framing v1 (tests/test_tls_v1.py).
Pure Qasida in forge_lang/stdlib/tls.fg: TLS record framing ONLY
(content type, version, length, records; handshake type bytes)
— NO crypto, NO handshake state machine, NO certs. Framing-only
by design; crypto stays explicitly deferred (needs a design
word before any cipher or handshake work).
All expected values were hand-computed before the first Qasida run; the demo
output was cross-checked against the independent Python replica in
~/workspace/blackmoon-iso/daily-20261203/replica_libs.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "tls.fg";\n'

DEMO_EXPECTED = '13\n22\n0\n8\n22\n771\n8\ntrue\n1\nhandshake\nalert\napplication_data\nchange_cipher_spec\nunknown\nTLS 1.0\nTLS 1.1\nTLS 1.2\nTLS 1.3\nunknown\n8\n1\n4\n1\n4\ntrue\n4\nclient_hello\nserver_hello\nfinished\nunknown\n7\n21\n2\n40\nfalse\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('record round-trip', 'import "tls.fg";\nfn main() {\n  let d = tls_record_decode(tls_record_encode(23, 771, [72, 105]));\n  println(d.ok);\n  println(d.ctype);\n  println(d.version);\n  println(d.len);\n  println(d.payload[0]);\n  println(d.payload[1]);\n}\n', 'true\n23\n771\n2\n72\n105\n'), ('handshake round-trip', 'import "tls.fg";\nfn main() {\n  let d = tls_handshake_decode(tls_handshake_encode(2, [9, 9, 9]));\n  println(d.htype);\n  println(d.len);\n  println(d.ok);\n  println(d.body[2]);\n}\n', '2\n3\ntrue\n9\n'), ('alert is a 7-byte record', 'import "tls.fg";\nfn main() {\n  let a = tls_alert(1, 0);\n  println(len(a));\n  println(a[0]);\n  println(a[1]);\n  println(a[2]);\n  println(a[3]);\n  println(a[4]);\n  println(a[5]);\n  println(a[6]);\n}\n', '7\n21\n3\n3\n0\n2\n1\n0\n'), ('type and version names', 'import "tls.fg";\nfn main() {\n  println(tls_type_name(20));\n  println(tls_type_name(21));\n  println(tls_type_name(22));\n  println(tls_type_name(23));\n  println(tls_type_name(99));\n  println(tls_version_name(769));\n  println(tls_version_name(770));\n  println(tls_version_name(771));\n  println(tls_version_name(772));\n  println(tls_version_name(999));\n}\n', 'change_cipher_spec\nalert\nhandshake\napplication_data\nunknown\nTLS 1.0\nTLS 1.1\nTLS 1.2\nTLS 1.3\nunknown\n'), ('decode rejects a short record', 'import "tls.fg";\nfn main() {\n  println(tls_record_decode([22, 3, 3]).ok);\n}\n', 'false\n'), ('decode rejects a length mismatch', 'import "tls.fg";\nfn main() {\n  println(tls_record_decode([22, 3, 3, 0, 5, 1, 2]).ok);\n}\n', 'false\n'), ('handshake type names', 'import "tls.fg";\nfn main() {\n  println(tls_handshake_type_name(1));\n  println(tls_handshake_type_name(2));\n  println(tls_handshake_type_name(11));\n  println(tls_handshake_type_name(14));\n  println(tls_handshake_type_name(20));\n  println(tls_handshake_type_name(99));\n}\n', 'client_hello\nserver_hello\ncertificate\nserver_hello_done\nfinished\nunknown\n')]

# The tls API reports some errors by fail().
FAIL_CASES = [('record_encode with type 19 fails', 'import "tls.fg";\nfn main() {\n  let r = tls_record_encode(19, 771, [1]);\n  println(len(r));\n}\n'), ('record_encode with type 24 fails', 'import "tls.fg";\nfn main() {\n  let r = tls_record_encode(24, 771, [1]);\n  println(len(r));\n}\n'), ('alert with level 3 fails', 'import "tls.fg";\nfn main() {\n  let a = tls_alert(3, 0);\n  println(len(a));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "tls_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"tls demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"tls demo ({mode})")
    if not check("tls demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("tls demo parity")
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
    for rel in ("forge_lang/stdlib/tls.fg", "examples/tls_demo.fg"):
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
        c_path = os.path.join(td, "tls.c")
        bin_path = os.path.join(td, "tls_asan")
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
    total = 28
    print(f"ALL PASS ({total} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
