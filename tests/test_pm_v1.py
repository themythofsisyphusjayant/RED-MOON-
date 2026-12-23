"""Top-500 #98: power management hooks v1 (tests/test_pm_v1.py).
Pure Qasida in forge_lang/stdlib/pm.fg: per-device power
states with a legal-transition table, bulk suspend/resume,
and a transition counter. All expected values were
hand-computed before the first Qasida run; the demo output
was cross-checked against the independent Python replica in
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

IMP = 'import "pm.fg";\n'

DEMO_EXPECTED = ("true\ntrue\ntrue\ntrue\ntrue\ntrue\n3\n3\n0\n3\n3\ntrue\n" 
                 "true\ntrue\nfalse\ntrue\nfalse\n1\n3\n0\n-1\nsuspend\nunknown\n13\n")

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("pm_can spells the transition table",
     IMP + "fn main() {\n"
     "  println(pm_can(0, 1));\n"
     "  println(pm_can(1, 0));\n"
     "  println(pm_can(1, 2));\n"
     "  println(pm_can(1, 3));\n"
     "  println(pm_can(2, 1));\n"
     "  println(pm_can(3, 1));\n"
     "  println(pm_can(0, 2));\n"
     "  println(pm_can(2, 0));\n"
     "  println(pm_can(1, 1));\n"
     "  println(pm_can(0, 0));\n"
     "  println(pm_can(3, 2));\n"
     "  println(pm_can(2, 3));\n}\n",
     "true\ntrue\ntrue\ntrue\ntrue\ntrue\nfalse\nfalse\nfalse\nfalse\nfalse\nfalse\n"),
    ("set with a bad state fails and changes nothing",
     IMP + "fn main() {\n"
     "  let mut t: PmTable = pm_new();\n"
     "  let a = pm_add(t, \"cpu\");\n"
     "  t = a.1;\n"
     "  let s1 = pm_set(t, \"cpu\", 4);\n"
     "  println(s1.0);\n"
     "  let s2 = pm_set(t, \"cpu\", 0 - 1);\n"
     "  println(s2.0);\n"
     "  println(pm_state(t, \"cpu\"));\n"
     "  println(pm_transitions(t));\n}\n",
     "false\nfalse\n0\n0\n"),
    ("add rejects duplicates and empty names",
     IMP + "fn main() {\n"
     "  let mut t: PmTable = pm_new();\n"
     "  let a = pm_add(t, \"a\");\n"
     "  println(a.0);\n"
     "  t = a.1;\n"
     "  let b = pm_add(t, \"a\");\n"
     "  println(b.0);\n"
     "  let c = pm_add(t, \"\");\n"
     "  println(c.0);\n}\n",
     "true\nfalse\nfalse\n"),
    ("suspend_all skips sleeping devices, resume_all too",
     IMP + "fn main() {\n"
     "  let mut t: PmTable = pm_new();\n"
     "  let a1 = pm_add(t, \"a\");\n"
     "  t = a1.1;\n"
     "  let a2 = pm_add(t, \"b\");\n"
     "  t = a2.1;\n"
     "  let s1 = pm_set(t, \"a\", 1);\n"
     "  t = s1.1;\n"
     "  let s2 = pm_set(t, \"b\", 1);\n"
     "  t = s2.1;\n"
     "  let s3 = pm_set(t, \"b\", 3);\n"
     "  t = s3.1;\n"
     "  let sp = pm_suspend_all(t);\n"
     "  println(sp.0);\n"
     "  t = sp.1;\n"
     "  println(pm_state(t, \"a\"));\n"
     "  println(pm_state(t, \"b\"));\n"
     "  let rs = pm_resume_all(t);\n"
     "  println(rs.0);\n"
     "  t = rs.1;\n"
     "  println(pm_on_count(t));\n}\n",
     "1\n2\n3\n1\n1\n"),
    ("transitions count only successful moves",
     IMP + "fn main() {\n"
     "  let mut t: PmTable = pm_new();\n"
     "  let a = pm_add(t, \"x\");\n"
     "  t = a.1;\n"
     "  let s1 = pm_set(t, \"x\", 1);\n"
     "  println(s1.0);\n"
     "  t = s1.1;\n"
     "  let s2 = pm_set(t, \"x\", 1);\n"
     "  println(s2.0);\n"
     "  let s3 = pm_set(t, \"x\", 2);\n"
     "  println(s3.0);\n"
     "  t = s3.1;\n"
     "  println(pm_transitions(t));\n}\n",
     "true\nfalse\ntrue\n2\n"),
]

# The pm API reports errors as values (bool),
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
    demo = os.path.join(ROOT, "examples", "pm_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"pm demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"pm demo ({mode})")
    if not check("pm demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("pm demo parity")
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
    for rel in ("forge_lang/stdlib/pm.fg", "examples/pm_demo.fg"):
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
        c_path = os.path.join(td, "pm.c")
        bin_path = os.path.join(td, "pm_asan")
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
