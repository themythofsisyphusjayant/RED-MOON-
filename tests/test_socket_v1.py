"""Top-500 #201: TCP and UDP sockets v1 (tests/test_socket_v1.py).
Pure Qasida in forge_lang/stdlib/socket.fg: a BSD-socket
model — create, bind, listen, connect, send, receive and
close over a socket table, with a loopback byte buffer
standing in for the network. All expected values were
hand-computed before the first Qasida run; the demo output
was cross-checked against the independent Python replica
in ~/workspace/blackmoon-iso/daily-20261202/replica_libs.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "socket.fg";\n'

DEMO_EXPECTED = '3\n-1\n4\n1\ncreated\nfalse\ntrue\nbound\ntrue\ntrue\n-1\n2\n2\n72\n105\n0\ntrue\nclosed\n2\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("socket ids grow from 3",
     IMP + "fn main() {\n"
     "  let mut t: Sockets = skt_new();\n"
     "  let a = skt_socket(t, 2, 1);\n"
     "  println(a.0);\n"
     "  t = a.1;\n"
     "  let b = skt_socket(t, 10, 2);\n"
     "  println(b.0);\n"
     "  t = b.1;\n"
     "  println(skt_socket(t, 1, 1).0);\n"
     "  println(skt_socket(t, 2, 3).0);\n}\n",
     "3\n4\n-1\n-1\n"),
    ("bind then listen then close walk the states",
     IMP + "fn main() {\n"
     "  let mut t: Sockets = skt_new();\n"
     "  let a = skt_socket(t, 2, 1);\n"
     "  t = a.1;\n"
     "  let b = skt_bind(t, 3, 9000);\n"
     "  println(b.0);\n"
     "  t = b.1;\n"
     "  println(skt_state_name(skt_state(t, 3)));\n"
     "  let l = skt_listen(t, 3, 5);\n"
     "  println(l.0);\n"
     "  t = l.1;\n"
     "  println(skt_state_name(skt_state(t, 3)));\n"
     "  let c = skt_close(t, 3);\n"
     "  println(c.0);\n"
     "  t = c.1;\n"
     "  println(skt_state_name(skt_state(t, 3)));\n}\n",
     "true\nbound\ntrue\nlistening\ntrue\nclosed\n"),
    ("listen before bind fails",
     IMP + "fn main() {\n"
     "  let mut t: Sockets = skt_new();\n"
     "  let a = skt_socket(t, 2, 1);\n"
     "  t = a.1;\n"
     "  let l = skt_listen(t, 3, 5);\n"
     "  println(l.0);\n"
     "  println(skt_state(t, 3));\n}\n",
     "false\n1\n"),
    ("a bound stream cannot connect, a fresh one can",
     IMP + "fn main() {\n"
     "  let mut t: Sockets = skt_new();\n"
     "  let a = skt_socket(t, 2, 1);\n"
     "  t = a.1;\n"
     "  let b = skt_bind(t, 3, 9000);\n"
     "  t = b.1;\n"
     "  let c = skt_connect(t, 3, 9000);\n"
     "  println(c.0);\n"
     "  let d = skt_socket(t, 2, 1);\n"
     "  println(d.0);\n"
     "  t = d.1;\n"
     "  let e = skt_connect(t, 4, 9000);\n"
     "  println(e.0);\n"
     "  t = e.1;\n"
     "  println(skt_state_name(skt_state(t, 4)));\n}\n",
     "false\n4\ntrue\nconnected\n"),
    ("a datagram sends once bound and receives in order",
     IMP + "fn main() {\n"
     "  let mut t: Sockets = skt_new();\n"
     "  let a = skt_socket(t, 2, 2);\n"
     "  t = a.1;\n"
     "  println(skt_send(t, 3, [1, 2, 3]).0);\n"
     "  let b = skt_bind(t, 3, 9000);\n"
     "  t = b.1;\n"
     "  let s = skt_send(t, 3, [1, 2, 3]);\n"
     "  println(s.0);\n"
     "  t = s.1;\n"
     "  let r = skt_recv(t, 3, 10);\n"
     "  println(len(r.0));\n"
     "  println(r.0[0]);\n"
     "  println(r.0[2]);\n"
     "  t = r.1;\n"
     "  println(len(skt_recv(t, 3, 10).0));\n}\n",
     "-1\n3\n3\n1\n3\n0\n"),
    ("recv from an empty loopback is empty",
     IMP + "fn main() {\n"
     "  let mut t: Sockets = skt_new();\n"
     "  let a = skt_socket(t, 2, 2);\n"
     "  t = a.1;\n"
     "  let b = skt_bind(t, 3, 9000);\n"
     "  t = b.1;\n"
     "  let r = skt_recv(t, 3, 5);\n"
     "  println(len(r.0));\n}\n",
     "0\n"),
    ("close and state of an unknown fd",
     IMP + "fn main() {\n"
     "  let t: Sockets = skt_new();\n"
     "  println(skt_close(t, 99).0);\n"
     "  println(skt_state(t, 99));\n"
     "  println(skt_count(t));\n}\n",
     "false\n-1\n0\n"),
    ("state names",
     IMP + "fn main() {\n"
     "  println(skt_state_name(0));\n"
     "  println(skt_state_name(1));\n"
     "  println(skt_state_name(2));\n"
     "  println(skt_state_name(3));\n"
     "  println(skt_state_name(4));\n"
     "  println(skt_state_name(9));\n}\n",
     "closed\ncreated\nbound\nlistening\nconnected\nunknown\n"),
]

# The socket API reports some errors by fail().
FAIL_CASES = [
    ("bind with port 65536 fails",
     IMP + "fn main() {\n"
     "  let mut t: Sockets = skt_new();\n"
     "  let a = skt_socket(t, 2, 1);\n"
     "  t = a.1;\n"
     "  let b = skt_bind(t, 3, 65536);\n"
     "  println(b.0);\n}\n"),
    ("connect with a negative port fails",
     IMP + "fn main() {\n"
     "  let mut t: Sockets = skt_new();\n"
     "  let a = skt_socket(t, 2, 1);\n"
     "  t = a.1;\n"
     "  let b = skt_connect(t, 3, 0 - 1);\n"
     "  println(b.0);\n}\n"),
    ("recv with n 0 fails",
     IMP + "fn main() {\n"
     "  let mut t: Sockets = skt_new();\n"
     "  let a = skt_socket(t, 2, 2);\n"
     "  t = a.1;\n"
     "  let r = skt_recv(t, 3, 0);\n"
     "  println(len(r.0));\n}\n"),
]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "socket_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"socket demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"socket demo ({mode})")
    if not check("socket demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("socket demo parity")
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
    for rel in ("forge_lang/stdlib/socket.fg", "examples/socket_demo.fg"):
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
        c_path = os.path.join(td, "socket.c")
        bin_path = os.path.join(td, "socket_asan")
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
