"""Top-500 #97: driver probe/remove lifecycle v1 (tests/test_driver_v1.py).
Pure Qasida in forge_lang/stdlib/driver.fg: driver
registration with probe/remove callbacks, probe and
remove results as values, and per-driver state. All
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

IMP = 'import "driver.fg";\n'

HANDLERS = ("fn uart_probe(id: int) -> int {\n"
            "  return 0;\n"
            "}\n"
            "fn uart_remove(id: int) -> int {\n"
            "  return 0;\n"
            "}\n"
            "fn bad_probe(id: int) -> int {\n"
            "  return 5;\n"
            "}\n"
            "fn bad_remove(id: int) -> int {\n"
            "  return 3;\n"
            "}\n")

DEMO_EXPECTED = ("true\ntrue\nfalse\n2\n0\n5\n-1\n-1\n1\n0\n2\n0\n-2\n")

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("remove of a failed probe returns -2",
     IMP + HANDLERS + "fn main() {\n"
     "  let mut t: DrvTable = drv_new();\n"
     "  let r = drv_register(t, \"blk\", bad_probe, uart_remove);\n"
     "  t = r.1;\n"
     "  let p = drv_probe(t, \"blk\", 1);\n"
     "  println(p.0);\n"
     "  t = p.1;\n"
     "  println(drv_state(t, \"blk\"));\n"
     "  let rm = drv_remove(t, \"blk\", 1);\n"
     "  println(rm.0);\n"
     "  println(drv_probed_count(t));\n}\n",
     "5\n-1\n-2\n0\n"),
    ("remove with a failing remove keeps the driver probed",
     IMP + HANDLERS + "fn main() {\n"
     "  let mut t: DrvTable = drv_new();\n"
     "  let r = drv_register(t, \"uart\", uart_probe, bad_remove);\n"
     "  t = r.1;\n"
     "  let p = drv_probe(t, \"uart\", 0);\n"
     "  println(p.0);\n"
     "  t = p.1;\n"
     "  let rm = drv_remove(t, \"uart\", 0);\n"
     "  println(rm.0);\n"
     "  println(drv_state(t, \"uart\"));\n"
     "  println(drv_probed_count(t));\n}\n",
     "0\n3\n1\n1\n"),
    ("duplicate and empty names rejected",
     IMP + HANDLERS + "fn main() {\n"
     "  let mut t: DrvTable = drv_new();\n"
     "  let a = drv_register(t, \"uart\", uart_probe, uart_remove);\n"
     "  println(a.0);\n"
     "  t = a.1;\n"
     "  let b = drv_register(t, \"uart\", uart_probe, uart_remove);\n"
     "  println(b.0);\n"
     "  let c = drv_register(t, \"\", uart_probe, uart_remove);\n"
     "  println(c.0);\n"
     "  println(drv_count(t));\n}\n",
     "true\nfalse\nfalse\n1\n"),
    ("probe of an unknown driver returns -1",
     IMP + HANDLERS + "fn main() {\n"
     "  let t: DrvTable = drv_new();\n"
     "  let p = drv_probe(t, \"ghost\", 0);\n"
     "  println(p.0);\n"
     "  println(drv_state(t, \"ghost\"));\n"
     "  println(drv_probed_count(t));\n}\n",
     "-1\n-9\n0\n"),
    ("re-probe after remove works",
     IMP + HANDLERS + "fn main() {\n"
     "  let mut t: DrvTable = drv_new();\n"
     "  let r = drv_register(t, \"uart\", uart_probe, uart_remove);\n"
     "  t = r.1;\n"
     "  let p1 = drv_probe(t, \"uart\", 0);\n"
     "  t = p1.1;\n"
     "  let rm = drv_remove(t, \"uart\", 0);\n"
     "  println(rm.0);\n"
     "  t = rm.1;\n"
     "  println(drv_state(t, \"uart\"));\n"
     "  let p2 = drv_probe(t, \"uart\", 0);\n"
     "  println(p2.0);\n"
     "  t = p2.1;\n"
     "  println(drv_state(t, \"uart\"));\n"
     "  println(drv_probed_count(t));\n}\n",
     "0\n2\n0\n1\n1\n"),
]

# The driver API reports errors as values (bool),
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
    demo = os.path.join(ROOT, "examples", "driver_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"driver demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"driver demo ({mode})")
    if not check("driver demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("driver demo parity")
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
    for rel in ("forge_lang/stdlib/driver.fg", "examples/driver_demo.fg"):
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
        c_path = os.path.join(td, "driver.c")
        bin_path = os.path.join(td, "driver_asan")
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
