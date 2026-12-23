"""Top-500 #219: STUN message framing v1 (tests/test_stun_v1.py).
Pure Qasida in forge_lang/stdlib/stun.fg: STUN messages (RFC 5389)
over [int] byte arrays — the 20-byte header with the magic cookie
0x2112A442, attribute framing with 4-byte padding, and the
XOR-MAPPED-ADDRESS attribute. v1 limits: framing only — no
transport, no auth, no TURN.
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

IMP = 'import "stun.fg";\n'

DEMO_EXPECTED = '20\n0\n1\n1\n0\ntrue\n0\n1\n245\n35\n225\n186\n165\n72\n8\n65\n66\n0\n0\n40\n257\n20\ntrue\n81\n54321\n192\n168\n1\n10\nbinding request\nbinding success response\nbinding error response\nunknown\nfalse\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('binding request has a 20-byte header', 'import "stun.fg";\nfn main() {\n  let req = stun_binding_request([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]);\n  println(len(req));\n  println(req[0]);\n  println(req[1]);\n  println(req[2]);\n  println(req[3]);\n  println(req[4]);\n  println(req[5]);\n  println(req[6]);\n  println(req[7]);\n}\n', '20\n0\n1\n0\n0\n33\n18\n164\n66\n'), ('decode round-trips the request', 'import "stun.fg";\nfn main() {\n  let d = stun_decode(stun_binding_request([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]));\n  println(d.typ);\n  println(d.len);\n  println(d.ok);\n  println(len(d.txid));\n  println(d.txid[0]);\n  println(d.txid[11]);\n}\n', '1\n0\ntrue\n12\n1\n12\n'), ('attribute values pad to a multiple of 4', 'import "stun.fg";\nfn main() {\n  let a = stun_attr(6, [65]);\n  println(len(a));\n  println(a[0]);\n  println(a[1]);\n  println(a[2]);\n  println(a[3]);\n  println(a[4]);\n  println(a[5]);\n  println(a[6]);\n  println(a[7]);\n}\n', '8\n0\n6\n0\n1\n65\n0\n0\n0\n'), ('xor address round-trips', 'import "stun.fg";\nfn main() {\n  let dec = stun_xor_decode(stun_xor_addr(8080, [10, 0, 0, 1]));\n  println(dec.0);\n  println(dec.1[0]);\n  println(dec.1[1]);\n  println(dec.1[2]);\n  println(dec.1[3]);\n}\n', '8080\n10\n0\n0\n1\n'), ('decode rejects a bad magic cookie', 'import "stun.fg";\nfn main() {\n  println(stun_decode([0, 1, 0, 0, 1, 2, 3, 4, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]).ok);\n}\n', 'false\n'), ('decode rejects a truncated message', 'import "stun.fg";\nfn main() {\n  println(stun_decode([0, 1, 0, 0, 33, 18, 164, 66]).ok);\n}\n', 'false\n'), ('type names', 'import "stun.fg";\nfn main() {\n  println(stun_type_name(1));\n  println(stun_type_name(257));\n  println(stun_type_name(273));\n  println(stun_type_name(0));\n}\n', 'binding request\nbinding success response\nbinding error response\nunknown\n'), ('attr_find returns empty when absent', 'import "stun.fg";\nfn main() {\n  let resp = stun_encode(257, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12], stun_attr(32, stun_xor_addr(1, [127, 0, 0, 1])));\n  println(len(stun_attr_find(resp, 6)));\n}\n', '0\n')]

# The stun API reports some errors by fail().
FAIL_CASES = [('encode with an 11-byte transaction id fails', 'import "stun.fg";\nfn main() {\n  let r = stun_encode(1, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11], []);\n  println(len(r));\n}\n'), ('xor_addr with a 3-byte address fails', 'import "stun.fg";\nfn main() {\n  let a = stun_xor_addr(80, [10, 0, 0]);\n  println(len(a));\n}\n'), ('xor_addr with port 65536 fails', 'import "stun.fg";\nfn main() {\n  let a = stun_xor_addr(65536, [10, 0, 0, 1]);\n  println(len(a));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "stun_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"stun demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"stun demo ({mode})")
    if not check("stun demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("stun demo parity")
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
    for rel in ("forge_lang/stdlib/stun.fg", "examples/stun_demo.fg"):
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
        c_path = os.path.join(td, "stun.c")
        bin_path = os.path.join(td, "stun_asan")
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
    total = 30
    print(f"ALL PASS ({total} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
