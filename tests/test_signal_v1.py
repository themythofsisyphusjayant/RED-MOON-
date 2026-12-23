"""Top-500 #92: signals / software interrupts v1 (tests/test_signal_v1.py).
Pure Qasida in forge_lang/stdlib/signal.fg: per-signal
handler registration, a pending FIFO, in-order dispatch,
and an uncatchable KILL. All expected values were
hand-computed before the first Qasida run; the demo output
was cross-checked against the independent Python replica in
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

IMP = 'import "signal.fg";\n'

HANDLERS = ("fn int_h(s: int) -> int {\n"
            "  return 200 + s;\n"
            "}\n"
            "fn term_h(s: int) -> int {\n"
            "  return 1500 + s;\n"
            "}\n")

DEMO_EXPECTED = ("true\ntrue\nfalse\nINT\nKILL\nSIG?\ntrue\n3\ntrue\n202\n" 
                 "1515\n-2\n2\n0\n-1\n")

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("register replaces the handler",
     IMP + HANDLERS + "fn main() {\n"
     "  let mut t: SigTable = sig_new();\n"
     "  let a = sig_register(t, 2, int_h);\n"
     "  t = a.1;\n"
     "  let b = sig_register(t, 2, term_h);\n"
     "  t = b.1;\n"
     "  let q = sig_raise(t, 2);\n"
     "  t = q.1;\n"
     "  let d = sig_dispatch(t);\n"
     "  println(d.0);\n}\n",
     "1502\n"),
    ("raise of an invalid signal fails as a value",
     IMP + HANDLERS + "fn main() {\n"
     "  let t: SigTable = sig_new();\n"
     "  let a = sig_raise(t, 0);\n"
     "  println(a.0);\n"
     "  let b = sig_raise(t, 32);\n"
     "  println(b.0);\n"
     "  println(sig_pending(t));\n}\n",
     "false\nfalse\n0\n"),
    ("dispatch with no handler drops with -3",
     IMP + HANDLERS + "fn main() {\n"
     "  let mut t: SigTable = sig_new();\n"
     "  let q = sig_raise(t, 3);\n"
     "  t = q.1;\n"
     "  let d = sig_dispatch(t);\n"
     "  println(d.0);\n"
     "  println(sig_delivered(d.1));\n"
     "  println(sig_pending(d.1));\n}\n",
     "-3\n0\n0\n"),
    ("raise and dispatch keep FIFO order",
     IMP + HANDLERS + "fn main() {\n"
     "  let mut t: SigTable = sig_new();\n"
     "  let a = sig_register(t, 2, int_h);\n"
     "  t = a.1;\n"
     "  let b = sig_register(t, 15, term_h);\n"
     "  t = b.1;\n"
     "  let q1 = sig_raise(t, 15);\n"
     "  t = q1.1;\n"
     "  let q2 = sig_raise(t, 2);\n"
     "  t = q2.1;\n"
     "  let d1 = sig_dispatch(t);\n"
     "  println(d1.0);\n"
     "  t = d1.1;\n"
     "  let d2 = sig_dispatch(t);\n"
     "  println(d2.0);\n}\n",
     "1515\n202\n"),
    ("KILL raised twice still kills, no handler runs",
     IMP + HANDLERS + "fn main() {\n"
     "  let mut t: SigTable = sig_new();\n"
     "  let q1 = sig_raise(t, 9);\n"
     "  t = q1.1;\n"
     "  let q2 = sig_raise(t, 9);\n"
     "  t = q2.1;\n"
     "  println(sig_pending(t));\n"
     "  println(sig_killed(t));\n"
     "  let d1 = sig_dispatch(t);\n"
     "  println(d1.0);\n"
     "  t = d1.1;\n"
     "  let d2 = sig_dispatch(t);\n"
     "  println(d2.0);\n"
     "  println(sig_delivered(t));\n}\n",
     "2\ntrue\n-2\n-2\n0\n"),
    ("register keeps the old table unchanged",
     IMP + HANDLERS + "fn main() {\n"
     "  let t0: SigTable = sig_new();\n"
     "  let r = sig_register(t0, 2, int_h);\n"
     "  let q = sig_raise(t0, 2);\n"
     "  let d0 = sig_dispatch(q.1);\n"
     "  println(d0.0);\n"
     "  let q2 = sig_raise(r.1, 2);\n"
     "  let d1 = sig_dispatch(q2.1);\n"
     "  println(d1.0);\n}\n",
     "-3\n202\n"),
    ("sig_name covers the known signals",
     IMP + HANDLERS + "fn main() {\n"
     "  println(sig_name(1));\n"
     "  println(sig_name(2));\n"
     "  println(sig_name(9));\n"
     "  println(sig_name(15));\n"
     "  println(sig_name(3));\n}\n",
     "HUP\nINT\nKILL\nTERM\nSIG?\n"),
]

# The signal API reports errors as values (bool),
# never by fail().
FAIL_CASES = []

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "signal_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"signal demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"signal demo ({mode})")
    if not check("signal demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("signal demo parity")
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
    for rel in ("forge_lang/stdlib/signal.fg", "examples/signal_demo.fg"):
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
        c_path = os.path.join(td, "signal.c")
        bin_path = os.path.join(td, "signal_asan")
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
