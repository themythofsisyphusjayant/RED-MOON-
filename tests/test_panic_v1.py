"""Top-500 #100: panic handler with register dump v1 (tests/test_panic_v1.py).
Pure Qasida in forge_lang/stdlib/panic.fg: a RegDump over
the 32 RISC-V integer registers, the faulting pc and the
trap cause (mcause numbering), with cause names, a fault
split (ecalls are not faults), and a formatted dump. All
expected values were hand-computed before the first Qasida
run; the demo output was cross-checked against the
independent Python replica in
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

IMP = 'import "panic.fg";\n'

DEMO_EXPECTED = 'illegal instruction\ntrue\nenvironment call from S-mode\nfalse\nunknown cause\n0\n-1\n100\n200\n42\n7\n4\nPANIC cause=2 (illegal instruction) pc=4096\nx0=0\nx1=100\nx2=200\nx3=0\nx4=0\nx5=42\nx6=0\nx7=0\nx8=0\nx9=0\nx10=7\nx11=0\nx12=0\nx13=0\nx14=0\nx15=0\nx16=0\nx17=0\nx18=0\nx19=0\nx20=0\nx21=0\nx22=0\nx23=0\nx24=0\nx25=0\nx26=0\nx27=0\nx28=0\nx29=0\nx30=0\nx31=0\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("cause names cover the table",
     IMP + "fn main() {\n"
     "  println(panic_cause_name(0));\n"
     "  println(panic_cause_name(1));\n"
     "  println(panic_cause_name(4));\n"
     "  println(panic_cause_name(7));\n"
     "  println(panic_cause_name(12));\n"
     "  println(panic_cause_name(15));\n"
     "  println(panic_cause_name(10));\n}\n",
     "instruction address misaligned\ninstruction access fault\nload address misaligned\nstore access fault\ninstruction page fault\nstore page fault\nunknown cause\n"),
    ("is_fault splits ecalls from faults",
     IMP + "fn main() {\n"
     "  println(panic_is_fault(8));\n"
     "  println(panic_is_fault(9));\n"
     "  println(panic_is_fault(11));\n"
     "  println(panic_is_fault(2));\n"
     "  println(panic_is_fault(13));\n"
     "  println(panic_is_fault(16));\n}\n",
     "false\nfalse\nfalse\ntrue\ntrue\nfalse\n"),
    ("set_reg copies, the original dump is unchanged",
     IMP + "fn main() {\n"
     "  let d: RegDump = panic_new(2, 100);\n"
     "  let e: RegDump = panic_set_reg(d, 3, 9);\n"
     "  println(panic_reg(d, 3));\n"
     "  println(panic_reg(e, 3));\n"
     "  println(d.pc);\n"
     "  println(e.pc);\n"
     "  println(panic_reg(e, 0));\n}\n",
     "0\n9\n100\n100\n0\n"),
    ("register reads out of range return -1",
     IMP + "fn main() {\n"
     "  let d: RegDump = panic_new(2, 100);\n"
     "  println(panic_reg(d, 0 - 1));\n"
     "  println(panic_reg(d, 32));\n"
     "  println(panic_reg(d, 31));\n}\n",
     "-1\n-1\n0\n"),
    ("nonzero counts the set registers",
     IMP + "fn main() {\n"
     "  let mut d: RegDump = panic_new(2, 100);\n"
     "  d = panic_set_reg(d, 0, 1);\n"
     "  d = panic_set_reg(d, 5, 2);\n"
     "  d = panic_set_reg(d, 31, 3);\n"
     "  println(panic_nonzero(d));\n}\n",
     "3\n"),
    ("int-to-string covers zero, positive and negative",
     IMP + "fn main() {\n"
     "  println(panic_int_str(0));\n"
     "  println(panic_int_str(42));\n"
     "  println(panic_int_str(0 - 7));\n"
     "  println(panic_int_str(1000000));\n}\n",
     "0\n42\n-7\n1000000\n"),
    ("format prints the header and all 32 registers",
     IMP + "fn main() {\n"
     "  println(panic_format(panic_new(3, 512)));\n}\n",
     "PANIC cause=3 (breakpoint) pc=512\nx0=0\nx1=0\nx2=0\nx3=0\nx4=0\nx5=0\nx6=0\nx7=0\nx8=0\nx9=0\nx10=0\nx11=0\nx12=0\nx13=0\nx14=0\nx15=0\nx16=0\nx17=0\nx18=0\nx19=0\nx20=0\nx21=0\nx22=0\nx23=0\nx24=0\nx25=0\nx26=0\nx27=0\nx28=0\nx29=0\nx30=0\nx31=0\n"),
]

# The panic API reports some errors by fail().
FAIL_CASES = [
    ("panic_new with cause 16 fails",
     IMP + "fn main() {\n"
     "  let d: RegDump = panic_new(16, 0);\n"
     "  println(d.pc);\n}\n"),
    ("panic_set_reg with index 32 fails",
     IMP + "fn main() {\n"
     "  let d: RegDump = panic_new(2, 0);\n"
     "  let e: RegDump = panic_set_reg(d, 32, 1);\n"
     "  println(panic_reg(e, 0));\n}\n"),
]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "panic_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"panic demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"panic demo ({mode})")
    if not check("panic demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("panic demo parity")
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
    for rel in ("forge_lang/stdlib/panic.fg", "examples/panic_demo.fg"):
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
        c_path = os.path.join(td, "panic.c")
        bin_path = os.path.join(td, "panic_asan")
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
