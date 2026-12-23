"""Top-500 #84: named interrupt handlers v1 (tests/test_irq_v1.py).
Pure Qasida in forge_lang/stdlib/irq.fg: per-source IRQ
registration over the trap_handler hook, mcause decode,
dispatch with enable bits and dispatched/unhandled counts.
All expected values were hand-computed from the mcause
encoding (interrupt = top bit set, code = low bits) before
the first Qasida run; the demo output was cross-checked
against the independent Python replica in
~/workspace/blackmoon-iso/daily-20261201/replica_irq_dma.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "irq.fg";\n'
HANDLERS = ("fn timer_h(c: int) -> int {\n"
            "  return 500 + c;\n"
            "}\n"
            "fn ext_h(c: int) -> int {\n"
            "  return 900 + c;\n"
            "}\n")
CAUSE_TIMER = "((0 - 9223372036854775807) - 1) + 5"
CAUSE_EXT = "((0 - 9223372036854775807) - 1) + 9"

DEMO_EXPECTED = "505\n909\n-1\n-2\n2\n2\n"

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("decode: interrupt vs exception causes",
     IMP + HANDLERS + "fn main() {\n"
     "  let d = irq_decode(" + CAUSE_TIMER + ");\n"
     "  println(d.0);\n"
     "  println(d.1);\n"
     "  let e = irq_decode(11);\n"
     "  println(e.0);\n"
     "  println(e.1);\n"
     "  let z = irq_decode(" + "((0 - 9223372036854775807) - 1)" + ");\n"
     "  println(z.0);\n"
     "  println(z.1);\n"
     "  let m = irq_decode(0);\n"
     "  println(m.0);\n"
     "  println(m.1);\n}\n",
     "true\n5\nfalse\n11\ntrue\n0\nfalse\n0\n"),
    ("register replaces the handler for the same source",
     IMP + HANDLERS + "fn main() {\n"
     "  let mut t: IrqTable = irq_new();\n"
     "  t = irq_register(t, 5, timer_h);\n"
     "  t = irq_register(t, 5, ext_h);\n"
     "  let r = irq_dispatch(t, " + CAUSE_TIMER + ");\n"
     "  println(r.0);\n"
     "  println(irq_registered(t, 5));\n"
     "  println(irq_registered(t, 3));\n}\n",
     "905\ntrue\nfalse\n"),
    ("enable/disable round trip",
     IMP + HANDLERS + "fn main() {\n"
     "  let mut t: IrqTable = irq_new();\n"
     "  t = irq_register(t, 9, ext_h);\n"
     "  println(irq_is_enabled(t, 9));\n"
     "  t = irq_enable(t, 9, false);\n"
     "  println(irq_is_enabled(t, 9));\n"
     "  let r = irq_dispatch(t, " + CAUSE_EXT + ");\n"
     "  println(r.0);\n"
     "  t = irq_enable(r.1, 9, true);\n"
     "  let r2 = irq_dispatch(t, " + CAUSE_EXT + ");\n"
     "  println(r2.0);\n"
     "  println(irq_is_enabled(t, 3));\n}\n",
     "true\nfalse\n-1\n909\nfalse\n"),
    ("unregistered source returns -1 and counts unhandled",
     IMP + HANDLERS + "fn main() {\n"
     "  let t: IrqTable = irq_new();\n"
     "  let r = irq_dispatch(t, " + "((0 - 9223372036854775807) - 1) + 3" + ");\n"
     "  println(r.0);\n"
     "  println(irq_unhandled(r.1));\n"
     "  println(irq_dispatched(r.1));\n}\n",
     "-1\n1\n0\n"),
    ("exception cause returns -2",
     IMP + HANDLERS + "fn main() {\n"
     "  let t: IrqTable = irq_new();\n"
     "  let r = irq_dispatch(t, 7);\n"
     "  println(r.0);\n"
     "  println(irq_unhandled(r.1));\n}\n",
     "-2\n1\n"),
    ("counters accumulate over mixed dispatches",
     IMP + HANDLERS + "fn main() {\n"
     "  let mut t: IrqTable = irq_new();\n"
     "  t = irq_register(t, 5, timer_h);\n"
     "  let a = irq_dispatch(t, " + CAUSE_TIMER + ");\n"
     "  t = a.1;\n"
     "  let b = irq_dispatch(t, " + CAUSE_TIMER + ");\n"
     "  t = b.1;\n"
     "  let c = irq_dispatch(t, 2);\n"
     "  t = c.1;\n"
     "  println(a.0);\n"
     "  println(b.0);\n"
     "  println(c.0);\n"
     "  println(irq_dispatched(t));\n"
     "  println(irq_unhandled(t));\n}\n",
     "505\n505\n-2\n2\n1\n"),
    ("register/enable leave the old table unchanged (value semantics)",
     IMP + HANDLERS + "fn main() {\n"
     "  let t0: IrqTable = irq_new();\n"
     "  let t1: IrqTable = irq_register(t0, 5, timer_h);\n"
     "  let r = irq_dispatch(t0, " + CAUSE_TIMER + ");\n"
     "  println(r.0);\n"
     "  let r2 = irq_dispatch(t1, " + CAUSE_TIMER + ");\n"
     "  println(r2.0);\n"
     "  let t2: IrqTable = irq_enable(t1, 5, false);\n"
     "  println(irq_is_enabled(t1, 5));\n"
     "  println(irq_is_enabled(t2, 5));\n}\n",
     "-1\n505\ntrue\nfalse\n"),
]

# (name, program) — must fail with a nonzero exit, both modes.
FAIL_CASES = [
    ("register source 16 fails",
     IMP + HANDLERS + "fn main() {\n"
     "  let t: IrqTable = irq_new();\n"
     "  let t2: IrqTable = irq_register(t, 16, timer_h);\n"
     "  println(irq_registered(t2, 16));\n}\n"),
    ("register source -1 fails",
     IMP + HANDLERS + "fn main() {\n"
     "  let t: IrqTable = irq_new();\n"
     "  let t2: IrqTable = irq_register(t, 0 - 1, timer_h);\n"
     "  println(irq_registered(t2, 0));\n}\n"),
]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "irq_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"irq demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"irq demo ({mode})")
    if not check("irq demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("irq demo parity")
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
    for rel in ("forge_lang/stdlib/irq.fg", "examples/irq_demo.fg"):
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
        c_path = os.path.join(td, "irq.c")
        bin_path = os.path.join(td, "irq_asan")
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
