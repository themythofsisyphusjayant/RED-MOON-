"""Top-500 #96: syscall table definition v1 (tests/test_syscall_v1.py).
Pure Qasida in forge_lang/stdlib/syscall.fg: the riscv64
Linux syscall numbers, names, and argument counts, with
lookup and call-site argument-count validation as values.
All expected values were hand-computed before the first
Qasida run; the demo output was cross-checked against the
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

IMP = 'import "syscall.fg";\n'

DEMO_EXPECTED = ("read\n3\nfalse\ntrue\nfalse\nwrong argument count\nfalse\n" 
                 "unknown syscall\n12\ntrue\nexit\n1\ngetpid\n0\nmmap\n")

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("lookup finds every table entry by number",
     IMP + "fn main() {\n"
     "  println(sc_name(56));\n"
     "  println(sc_nargs(222));\n"
     "  println(sc_name(124));\n"
     "  println(sc_nargs(124));\n"
     "  println(sc_name(101));\n"
     "  println(sc_nargs(169));\n}\n",
     "openat\n6\nsched_yield\n0\nnanosleep\n2\n"),
    ("unknown numbers are values, not traps",
     IMP + "fn main() {\n"
     "  println(sc_name(0));\n"
     "  println(sc_nargs(0));\n"
     "  println(sc_is_valid(0));\n"
     "  println(sc_lookup(0).0);\n"
     "  println(sc_name(9999));\n}\n",
     "unknown\n-1\nfalse\nfalse\nunknown\n"),
    ("check_args accepts exact counts",
     IMP + "fn main() {\n"
     "  println(sc_check_args(172, 0).0);\n"
     "  println(sc_check_args(222, 6).0);\n"
     "  println(sc_check_args(57, 1).0);\n"
     "  println(sc_check_args(57, 1).1);\n}\n",
     "true\ntrue\ntrue\n\n"),
    ("check_args rejects wrong counts with a reason",
     IMP + "fn main() {\n"
     "  let c = sc_check_args(57, 2);\n"
     "  println(c.0);\n"
     "  println(c.1);\n"
     "  let d = sc_check_args(9999, 1);\n"
     "  println(d.0);\n"
     "  println(d.1);\n}\n",
     "false\nwrong argument count\nfalse\nunknown syscall\n"),
    ("numbers lists the table in order",
     IMP + "fn main() {\n"
     "  let ns: [int] = sc_numbers();\n"
     "  println(len(ns));\n"
     "  println(ns[0]);\n"
     "  println(ns[4]);\n"
     "  println(ns[11]);\n"
     "  println(ns[6]);\n}\n",
     "12\n56\n93\n222\n124\n"),
]

# The syscall API reports errors as values (bool),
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
    demo = os.path.join(ROOT, "examples", "syscall_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"syscall demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"syscall demo ({mode})")
    if not check("syscall demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("syscall demo parity")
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
    for rel in ("forge_lang/stdlib/syscall.fg", "examples/syscall_demo.fg"):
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
        c_path = os.path.join(td, "syscall.c")
        bin_path = os.path.join(td, "syscall_asan")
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
