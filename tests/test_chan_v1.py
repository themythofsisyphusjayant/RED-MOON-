"""Top-500 #91: typed IPC channels v1 (tests/test_chan_v1.py).
Pure Qasida in forge_lang/stdlib/chan.fg over ringbuf.fg:
kind-tagged bounded FIFO channels (int / event / byte)
(chan_model_* / ChanModel: the value model, distinct from
the builtin blocking chan_new/chan_send/chan_recv),
sends and receives as values, drain and peek. All expected
values were hand-computed before the first Qasida run; the
demo output was cross-checked against the independent
Python replica in
~/workspace/blackmoon-iso/daily-20261201/replica_sleep_chan_signal.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "chan.fg";\n'

DEMO_EXPECTED = ("true\ntrue\n3\ntrue\nfalse\ntrue\n10\n20\n30\n2\ntrue\n" 
                 "int\njobs\nfalse\ntrue\n65\nfalse\n")

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("FIFO order is preserved",
     IMP + "fn main() {\n"
     "  let mut c: ChanModel = chan_model_new(0, 3, \"q\");\n"
     "  let a = chan_model_send(c, 1);\n"
     "  c = a.1;\n"
     "  let b = chan_model_send(c, 2);\n"
     "  c = b.1;\n"
     "  let d = chan_model_send(c, 3);\n"
     "  c = d.1;\n"
     "  let r1 = chan_model_recv(c);\n"
     "  println(r1.1);\n"
     "  c = r1.2;\n"
     "  let r2 = chan_model_recv(c);\n"
     "  println(r2.1);\n"
     "  c = r2.2;\n"
     "  let r3 = chan_model_recv(c);\n"
     "  println(r3.1);\n}\n",
     "1\n2\n3\n"),
    ("send to a full channel fails as a value",
     IMP + "fn main() {\n"
     "  let mut c: ChanModel = chan_model_new(0, 1, \"q\");\n"
     "  let a = chan_model_send(c, 5);\n"
     "  println(a.0);\n"
     "  c = a.1;\n"
     "  let b = chan_model_send(c, 6);\n"
     "  println(b.0);\n"
     "  let r = chan_model_recv(c);\n"
     "  println(r.1);\n"
     "  c = r.2;\n"
     "  let d = chan_model_send(c, 7);\n"
     "  println(d.0);\n}\n",
     "true\nfalse\n5\ntrue\n"),
    ("recv from an empty channel fails as a value",
     IMP + "fn main() {\n"
     "  let c: ChanModel = chan_model_new(0, 2, \"q\");\n"
     "  let r = chan_model_recv(c);\n"
     "  println(r.0);\n"
     "  println(r.1);\n"
     "  let p = chan_model_peek(c);\n"
     "  println(p.0);\n"
     "  println(p.1);\n"
     "  println(chan_model_empty(c));\n}\n",
     "false\n0\nfalse\n-1\ntrue\n"),
    ("byte channel rejects out-of-range payloads",
     IMP + "fn main() {\n"
     "  let mut c: ChanModel = chan_model_new(2, 2, \"b\");\n"
     "  let a = chan_model_send(c, 0 - 1);\n"
     "  println(a.0);\n"
     "  let b = chan_model_send(c, 256);\n"
     "  println(b.0);\n"
     "  let d = chan_model_send(c, 0);\n"
     "  println(d.0);\n"
     "  c = d.1;\n"
     "  let e = chan_model_send(c, 255);\n"
     "  println(e.0);\n}\n",
     "false\nfalse\ntrue\ntrue\n"),
    ("drain stops at the end of the queue",
     IMP + "fn main() {\n"
     "  let mut c: ChanModel = chan_model_new(0, 5, \"q\");\n"
     "  let a = chan_model_send(c, 1);\n"
     "  c = a.1;\n"
     "  let b = chan_model_send(c, 2);\n"
     "  c = b.1;\n"
     "  let dr = chan_model_drain(c, 5);\n"
     "  println(dr.0[0]);\n"
     "  println(dr.0[1]);\n"
     "  println(len(dr.0));\n"
     "  println(chan_model_empty(dr.1));\n}\n",
     "1\n2\n2\ntrue\n"),
    ("event kind accepts any int, kind names",
     IMP + "fn main() {\n"
     "  let mut c: ChanModel = chan_model_new(1, 2, \"ev\");\n"
     "  let a = chan_model_send(c, 0 - 5);\n"
     "  println(a.0);\n"
     "  println(chan_model_kind_name(chan_model_kind(c)));\n"
     "  println(chan_model_kind_name(9));\n"
     "  println(chan_model_kind_name(2));\n}\n",
     "true\nevent\nunknown\nbyte\n"),
    ("peek sees the head without removing it",
     IMP + "fn main() {\n"
     "  let mut c: ChanModel = chan_model_new(0, 2, \"q\");\n"
     "  let a = chan_model_send(c, 42);\n"
     "  c = a.1;\n"
     "  let p = chan_model_peek(c);\n"
     "  println(p.0);\n"
     "  println(p.1);\n"
     "  println(chan_model_len(c));\n"
     "  let r = chan_model_recv(c);\n"
     "  println(r.1);\n}\n",
     "true\n42\n1\n42\n"),
]

# The chan API reports some errors by fail().
FAIL_CASES = [
    ("chan_model_new with kind 3 fails",
     IMP + "fn main() {\n"
     "  let c: ChanModel = chan_model_new(3, 2, \"x\");\n"
     "  println(chan_model_kind(c));\n}\n"),
    ("chan_model_new with cap 0 fails",
     IMP + "fn main() {\n"
     "  let c: ChanModel = chan_model_new(0, 0, \"x\");\n"
     "  println(chan_model_len(c));\n}\n"),
]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "chan_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"chan demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"chan demo ({mode})")
    if not check("chan demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("chan demo parity")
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
    for rel in ("forge_lang/stdlib/chan.fg", "examples/chan_demo.fg"):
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
        c_path = os.path.join(td, "chan.c")
        bin_path = os.path.join(td, "chan_asan")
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
