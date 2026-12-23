"""Top-500 #203: HTTP/2 and HTTP/3 framing v1 (tests/test_http2_v1.py).
Pure Qasida in forge_lang/stdlib/http2.fg: HTTP/2 frame
encoding over [int] byte arrays — the 9-byte header
(24-bit length, type, flags, 31-bit stream id) plus
SETTINGS entries. All expected values were hand-computed
before the first Qasida run; the demo output was
cross-checked against the independent Python replica in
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

IMP = 'import "http2.fg";\n'

DEMO_EXPECTED = '9\n0\n0\ntrue\nSETTINGS\n0\n12\ntrue\nHEADERS\n5\n3\n10\n30\ntrue\nfalse\nunknown\nfalse\n100\n65535\n-1\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("encode/decode round-trips a DATA frame",
     IMP + "fn main() {\n"
     "  let f = h2_encode(0, 1, 7, [65, 66]);\n"
     "  let d = h2_decode(f);\n"
     "  println(d.ok);\n"
     "  println(d.len);\n"
     "  println(d.typ);\n"
     "  println(d.flags);\n"
     "  println(d.sid);\n"
     "  println(d.payload[0]);\n"
     "  println(d.payload[1]);\n}\n",
     "true\n2\n0\n1\n7\n65\n66\n"),
    ("the stream id is 31-bit",
     IMP + "fn main() {\n"
     "  let f = h2_encode(4, 0, 2147483647, []);\n"
     "  println(h2_decode(f).sid);\n}\n",
     "2147483647\n"),
    ("u24 and u32 read big-endian",
     IMP + "fn main() {\n"
     "  println(h2_u24([1, 2, 3], 0));\n"
     "  println(h2_u32([1, 2, 3, 4], 0));\n"
     "  println(h2_u24([1, 2], 0));\n"
     "  println(h2_u32([1, 2, 3], 0));\n}\n",
     "66051\n16909060\n-1\n-1\n"),
    ("settings entries round-trip",
     IMP + "fn main() {\n"
     "  let e1 = h2_settings_entry(1, 4096);\n"
     "  let e2 = h2_settings_entry(6, 100);\n"
     "  let mut p: [int] = [];\n"
     "  push(p, e1[0]);\n"
     "  push(p, e1[1]);\n"
     "  push(p, e1[2]);\n"
     "  push(p, e1[3]);\n"
     "  push(p, e1[4]);\n"
     "  push(p, e1[5]);\n"
     "  push(p, e2[0]);\n"
     "  push(p, e2[1]);\n"
     "  push(p, e2[2]);\n"
     "  push(p, e2[3]);\n"
     "  push(p, e2[4]);\n"
     "  push(p, e2[5]);\n"
     "  println(h2_settings_get(p, 1));\n"
     "  println(h2_settings_get(p, 6));\n"
     "  println(h2_settings_get(p, 2));\n}\n",
     "4096\n100\n-1\n"),
    ("decode rejects short and length-mismatched frames",
     IMP + "fn main() {\n"
     "  println(h2_decode([0, 0, 0]).ok);\n"
     "  println(h2_decode([0, 0, 2, 0, 0, 0, 0, 0, 0, 65]).ok);\n"
     "  println(h2_decode([0, 0, 0, 0, 0, 0, 0, 0, 0]).ok);\n}\n",
     "false\nfalse\ntrue\n"),
    ("control frames and type names",
     IMP + "fn main() {\n"
     "  println(h2_is_control(6));\n"
     "  println(h2_is_control(0));\n"
     "  println(h2_type_name(0));\n"
     "  println(h2_type_name(3));\n"
     "  println(h2_type_name(7));\n"
     "  println(h2_type_name(9));\n"
     "  println(h2_type_name(5));\n}\n",
     "true\nfalse\nDATA\nRST_STREAM\nGOAWAY\nCONTINUATION\nPUSH_PROMISE\n"),
]

# The http2 API reports some errors by fail().
FAIL_CASES = [
    ("encode with type 10 fails",
     IMP + "fn main() {\n"
     "  let f = h2_encode(10, 0, 0, []);\n"
     "  println(len(f));\n}\n"),
    ("encode with a negative stream id fails",
     IMP + "fn main() {\n"
     "  let f = h2_encode(0, 0, 0 - 1, []);\n"
     "  println(len(f));\n}\n"),
    ("encode with flags 256 fails",
     IMP + "fn main() {\n"
     "  let f = h2_encode(0, 256, 0, []);\n"
     "  println(len(f));\n}\n"),
]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "http2_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"http2 demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"http2 demo ({mode})")
    if not check("http2 demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("http2 demo parity")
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
    for rel in ("forge_lang/stdlib/http2.fg", "examples/http2_demo.fg"):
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
        c_path = os.path.join(td, "http2.c")
        bin_path = os.path.join(td, "http2_asan")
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
