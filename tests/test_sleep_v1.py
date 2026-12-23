"""Top-500 #89: sleep with deadlines v1 (tests/test_sleep_v1.py).
Pure Qasida in forge_lang/stdlib/sleep.fg: sleep_until /
timeout primitives over explicit microsecond timestamps
(deadline arithmetic in the timeout.fg style), plus the
two clock-reading helpers. All expected values were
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

IMP = 'import "sleep.fg";\n'

DEMO_EXPECTED = ("6000\nfalse\n5000\nfalse\n3000\ntrue\n0\n0\nfalse\n5000\n" 
                 "false\n6000\ntrue\n6000\nwaiting\nexpired\n11000\n5000\ntrue\n")

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("reached is exact at the boundary",
     IMP + "fn main() {\n"
     "  println(sleep_reached(5000, 4999));\n"
     "  println(sleep_reached(5000, 5000));\n"
     "  println(sleep_reached(5000, 5001));\n}\n",
     "false\ntrue\ntrue\n"),
    ("remaining clamps at 0",
     IMP + "fn main() {\n"
     "  println(sleep_remaining(5000, 6000));\n"
     "  println(sleep_remaining(5000, 4000));\n"
     "  println(sleep_remaining(0, 0));\n}\n",
     "0\n1000\n0\n"),
    ("for_ms and deadline_add compose",
     IMP + "fn main() {\n"
     "  println(sleep_for_ms(10, 2000));\n"
     "  println(sleep_deadline_add(12000, 5));\n"
     "  println(sleep_for_ms(0, 7));\n}\n",
     "12000\n17000\n7\n"),
    ("poll steps toward the deadline then reports done",
     IMP + "fn main() {\n"
     "  let a = sleep_poll(10000, 0, 3000);\n"
     "  println(a.0);\n"
     "  println(a.1);\n"
     "  let b = sleep_poll(10000, 9000, 3000);\n"
     "  println(b.0);\n"
     "  println(b.1);\n"
     "  let c = sleep_poll(10000, 10000, 3000);\n"
     "  println(c.0);\n"
     "  println(c.1);\n"
     "  let d = sleep_poll(10000, 11000, 3000);\n"
     "  println(d.0);\n"
     "  println(d.1);\n}\n",
     "false\n3000\nfalse\n10000\ntrue\n10000\ntrue\n10000\n"),
    ("status words",
     IMP + "fn main() {\n"
     "  println(sleep_status(5000, 4999));\n"
     "  println(sleep_status(5000, 5000));\n}\n",
     "waiting\nexpired\n"),
    ("elapsed is now minus start",
     IMP + "fn main() {\n"
     "  println(sleep_elapsed_since(100, 250));\n"
     "  println(sleep_elapsed_since(250, 250));\n}\n",
     "150\n0\n"),
    ("now_deadline is at least a second out",
     IMP + "fn main() {\n"
     "  let d: int = sleep_now_deadline(1000000);\n"
     "  let n: int = clock_micros();\n"
     "  println(d > n);\n}\n",
     "true\n"),
]

# The sleep API reports some errors by fail().
FAIL_CASES = [
    ("for_ms with negative ms fails",
     IMP + "fn main() {\n"
     "  println(sleep_for_ms(0 - 1, 0));\n}\n"),
    ("poll with a zero step fails",
     IMP + "fn main() {\n"
     "  let p = sleep_poll(1000, 0, 0);\n"
     "  println(p.0);\n}\n"),
]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "sleep_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"sleep demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"sleep demo ({mode})")
    if not check("sleep demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("sleep demo parity")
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
    for rel in ("forge_lang/stdlib/sleep.fg", "examples/sleep_demo.fg"):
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
        c_path = os.path.join(td, "sleep.c")
        bin_path = os.path.join(td, "sleep_asan")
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
