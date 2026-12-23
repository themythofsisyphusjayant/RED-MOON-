"""Top-500 #99: watchdog timers v1 (tests/test_watchdog_v1.py).
Pure Qasida in forge_lang/stdlib/watchdog.fg: arm / pet /
expiry / remaining over explicit microsecond timestamps,
with check-and-re-arm counting one expiry per period. All
expected values were hand-computed before the first Qasida
run; the demo output was cross-checked against the
independent Python replica in
~/workspace/blackmoon-iso/daily-20261201/replica_sys_drv_pm_wd.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "watchdog.fg";\n'

DEMO_EXPECTED = ("false\ntrue\nfalse\n300\ntrue\ntrue\n1\nfalse\n500\nfalse\n" 
                 "false\n-1\n")

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("expiry is exact at the boundary",
     IMP + "fn main() {\n"
     "  let w: Watchdog = wd_arm(wd_new(1000), 0);\n"
     "  println(wd_expired(w, 999));\n"
     "  println(wd_expired(w, 1000));\n"
     "  println(wd_remaining(w, 999));\n"
     "  println(wd_remaining(w, 1000));\n}\n",
     "false\ntrue\n1\n0\n"),
    ("pet extends the deadline",
     IMP + "fn main() {\n"
     "  let mut w: Watchdog = wd_arm(wd_new(1000), 0);\n"
     "  w = wd_pet(w, 900);\n"
     "  println(wd_expired(w, 1500));\n"
     "  println(wd_expired(w, 1900));\n"
     "  println(wd_remaining(w, 1500));\n}\n",
     "false\ntrue\n400\n"),
    ("check counts one expiry per period",
     IMP + "fn main() {\n"
     "  let mut w: Watchdog = wd_arm(wd_new(1000), 0);\n"
     "  let c1 = wd_check(w, 1500);\n"
     "  println(c1.0);\n"
     "  w = c1.1;\n"
     "  println(wd_expiries(w));\n"
     "  let c2 = wd_check(w, 1600);\n"
     "  println(c2.0);\n"
     "  w = c2.1;\n"
     "  let c3 = wd_check(w, 2500);\n"
     "  println(c3.0);\n"
     "  w = c3.1;\n"
     "  println(wd_expiries(w));\n}\n",
     "true\n1\nfalse\ntrue\n2\n"),
    ("pet on a disarmed watchdog is a no-op",
     IMP + "fn main() {\n"
     "  let mut w: Watchdog = wd_new(1000);\n"
     "  w = wd_pet(w, 500);\n"
     "  println(wd_armed(w));\n"
     "  println(wd_remaining(w, 500));\n"
     "  println(wd_expired(w, 99999));\n}\n",
     "false\n-1\nfalse\n"),
    ("disarm stops expiry",
     IMP + "fn main() {\n"
     "  let mut w: Watchdog = wd_arm(wd_new(1000), 0);\n"
     "  w = wd_disarm(w);\n"
     "  println(wd_armed(w));\n"
     "  println(wd_expired(w, 5000));\n"
     "  println(wd_remaining(w, 5000));\n}\n",
     "false\nfalse\n-1\n"),
]

# The watchdog API reports some errors by fail().
FAIL_CASES = [
    ("wd_new with timeout 0 fails",
     IMP + "fn main() {\n"
     "  let w: Watchdog = wd_new(0);\n"
     "  println(wd_armed(w));\n}\n"),
    ("wd_new with a negative timeout fails",
     IMP + "fn main() {\n"
     "  let w: Watchdog = wd_new(0 - 5);\n"
     "  println(wd_armed(w));\n}\n"),
]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "watchdog_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"watchdog demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"watchdog demo ({mode})")
    if not check("watchdog demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("watchdog demo parity")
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
    for rel in ("forge_lang/stdlib/watchdog.fg", "examples/watchdog_demo.fg"):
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
        c_path = os.path.join(td, "watchdog.c")
        bin_path = os.path.join(td, "watchdog_asan")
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
