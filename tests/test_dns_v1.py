"""Top-500 #205: DNS resolution v1 (tests/test_dns_v1.py).
Pure Qasida in forge_lang/stdlib/dns.fg: DNS messages
(RFC 1035) over [int] byte arrays — the 12-byte header,
label-encoded names, and record-type names. All expected
values were hand-computed before the first Qasida run;
the demo output was cross-checked against the independent
Python replica in
~/workspace/blackmoon-iso/daily-20261202/replica_libs.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "dns.fg";\n'

DEMO_EXPECTED = '12\n18\n52\n1\n0\n0\ntrue\n4660\nfalse\ntrue\n1\n0\nNOERROR\n13\n7\n3\n99\n0\n13\n11\n101\n46\n99\nA\nAAAA\nunknown\n93\n34\n258\n-1\nfalse\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("a response header round-trips",
     IMP + "fn main() {\n"
     "  let h = dns_header(1234, true, 0, true, 1, 2);\n"
     "  let p = dns_parse_header(h);\n"
     "  println(p.ok);\n"
     "  println(p.id);\n"
     "  println(p.qr);\n"
     "  println(p.rd);\n"
     "  println(p.qd);\n"
     "  println(p.an);\n"
     "  println(p.rcode);\n}\n",
     "true\n1234\ntrue\ntrue\n1\n2\n0\n"),
    ("rcode names",
     IMP + "fn main() {\n"
     "  println(dns_rcode_name(0));\n"
     "  println(dns_rcode_name(3));\n"
     "  println(dns_rcode_name(5));\n"
     "  println(dns_rcode_name(9));\n}\n",
     "NOERROR\nNXDOMAIN\nREFUSED\nunknown\n"),
    ("a short name encodes and decodes",
     IMP + "fn main() {\n"
     "  let enc = dns_encode_name([97, 46, 98]);\n"
     "  println(enc[0]);\n"
     "  println(enc[1]);\n"
     "  println(enc[2]);\n"
     "  println(enc[3]);\n"
     "  println(enc[4]);\n"
     "  let dec = dns_decode_name(enc, 0);\n"
     "  println(dec.0);\n"
     "  println(len(dec.1));\n"
     "  println(dec.1[0]);\n"
     "  println(dec.1[1]);\n"
     "  println(dec.1[2]);\n}\n",
     "1\n97\n1\n98\n0\n5\n3\n97\n46\n98\n"),
    ("decode rejects a compressed name",
     IMP + "fn main() {\n"
     "  let dec = dns_decode_name([3, 119, 119, 119, 192, 12], 0);\n"
     "  println(dec.0);\n"
     "  println(len(dec.1));\n}\n",
     "-1\n0\n"),
    ("u16 reads big-endian",
     IMP + "fn main() {\n"
     "  println(dns_u16([255, 255], 0));\n"
     "  println(dns_u16([0, 0], 0));\n"
     "  println(dns_u16([1], 0));\n}\n",
     "65535\n0\n-1\n"),
    ("qtype names",
     IMP + "fn main() {\n"
     "  println(dns_qtype_name(2));\n"
     "  println(dns_qtype_name(5));\n"
     "  println(dns_qtype_name(6));\n"
     "  println(dns_qtype_name(15));\n"
     "  println(dns_qtype_name(28));\n"
     "  println(dns_qtype_name(99));\n}\n",
     "NS\nCNAME\nSOA\nMX\nAAAA\nunknown\n"),
]

# The dns API reports some errors by fail().
FAIL_CASES = [
    ("encode_name with an empty name fails",
     IMP + "fn main() {\n"
     "  let enc = dns_encode_name([]);\n"
     "  println(len(enc));\n}\n"),
    ("a_record with 3 bytes fails",
     IMP + "fn main() {\n"
     "  let ip = dns_a_record([1, 2, 3]);\n"
     "  println(len(ip));\n}\n"),
    ("header with id 65536 fails",
     IMP + "fn main() {\n"
     "  let h = dns_header(65536, false, 0, true, 1, 0);\n"
     "  println(len(h));\n}\n"),
]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "dns_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"dns demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"dns demo ({mode})")
    if not check("dns demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("dns demo parity")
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
    for rel in ("forge_lang/stdlib/dns.fg", "examples/dns_demo.fg"):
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
        c_path = os.path.join(td, "dns.c")
        bin_path = os.path.join(td, "dns_asan")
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
