"""Top-500 #204: WebSockets v1 (tests/test_websocket_v1.py).
Pure Qasida in forge_lang/stdlib/websocket.fg: WebSocket
framing (RFC 6455) over [int] byte arrays — masking, the
7/16/64-bit length forms, and opcode names. All expected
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

IMP = 'import "websocket.fg";\n'

DEMO_EXPECTED = '4\n129\n2\ntrue\ntrue\ntext\n72\n105\n11\ntrue\ntrue\n10\n50\n11\n22\n29\n44\ntrue\nfalse\nclose\n1000\n-1\nfalse\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("an unmasked text frame round-trips",
     IMP + "fn main() {\n"
     "  let f = ws_encode(true, 1, [72, 105], false, []);\n"
     "  let d = ws_decode(f);\n"
     "  println(d.ok);\n"
     "  println(d.fin);\n"
     "  println(d.opcode);\n"
     "  println(d.masked);\n"
     "  println(d.payload[0]);\n"
     "  println(d.payload[1]);\n}\n",
     "true\ntrue\n1\nfalse\n72\n105\n"),
    ("a masked binary frame round-trips",
     IMP + "fn main() {\n"
     "  let f = ws_encode(true, 2, [1, 2, 3], true, [9, 8, 7, 6]);\n"
     "  let d = ws_decode(f);\n"
     "  println(d.ok);\n"
     "  println(d.masked);\n"
     "  println(d.payload[0]);\n"
     "  println(d.payload[2]);\n}\n",
     "true\ntrue\n1\n3\n"),
    ("masking is its own inverse",
     IMP + "fn main() {\n"
     "  let m = ws_mask_apply([5, 6, 7, 8], [1, 2, 3, 4]);\n"
     "  let u = ws_mask_apply(m, [1, 2, 3, 4]);\n"
     "  println(u[0]);\n"
     "  println(u[1]);\n"
     "  println(u[2]);\n"
     "  println(u[3]);\n}\n",
     "5\n6\n7\n8\n"),
    ("the 16-bit length form carries 200 bytes",
     IMP + "fn main() {\n"
     "  let mut p: [int] = [];\n"
     "  let mut i: int = 0;\n"
     "  while i < 200 {\n"
     "    push(p, 65);\n"
     "    i = i + 1;\n"
     "  }\n"
     "  let f = ws_encode(true, 2, p, false, []);\n"
     "  println(len(f));\n"
     "  println(f[1]);\n"
     "  let d = ws_decode(f);\n"
     "  println(d.ok);\n"
     "  println(len(d.payload));\n"
     "  println(d.payload[199]);\n}\n",
     "204\n126\ntrue\n200\n65\n"),
    ("a fragmented frame has fin false",
     IMP + "fn main() {\n"
     "  let f = ws_encode(false, 0, [65], false, []);\n"
     "  let d = ws_decode(f);\n"
     "  println(d.ok);\n"
     "  println(d.fin);\n"
     "  println(ws_opcode_name(d.opcode));\n}\n",
     "true\nfalse\ncontinuation\n"),
    ("control opcodes and close codes",
     IMP + "fn main() {\n"
     "  println(ws_is_control(8));\n"
     "  println(ws_is_control(2));\n"
     "  println(ws_opcode_name(10));\n"
     "  println(ws_close_code([4, 0]));\n"
     "  println(ws_close_code([]));\n}\n",
     "true\nfalse\npong\n1024\n-1\n"),
]

# The websocket API reports some errors by fail().
FAIL_CASES = [
    ("encode with opcode 3 fails",
     IMP + "fn main() {\n"
     "  let f = ws_encode(true, 3, [65], false, []);\n"
     "  println(len(f));\n}\n"),
    ("encode masked with a 3-byte key fails",
     IMP + "fn main() {\n"
     "  let f = ws_encode(true, 1, [65], true, [1, 2, 3]);\n"
     "  println(len(f));\n}\n"),
    ("mask_apply with a 2-byte key fails",
     IMP + "fn main() {\n"
     "  let m = ws_mask_apply([65], [1, 2]);\n"
     "  println(len(m));\n}\n"),
]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "websocket_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"websocket demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"websocket demo ({mode})")
    if not check("websocket demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("websocket demo parity")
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
    for rel in ("forge_lang/stdlib/websocket.fg", "examples/websocket_demo.fg"):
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
        c_path = os.path.join(td, "websocket.c")
        bin_path = os.path.join(td, "websocket_asan")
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
