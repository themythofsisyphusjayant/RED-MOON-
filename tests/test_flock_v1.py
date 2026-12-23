"""Top-500 #185: file locking v1 (tests/test_flock_v1.py).
Pure Qasida in forge_lang/stdlib/flock.fg: a flock-style
advisory lock table over (fd, kind, owner) triples —
shared locks coexist, an exclusive lock needs the fd
completely free. All expected values were hand-computed
before the first Qasida run; the demo output was
cross-checked against the independent Python replica in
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

IMP = 'import "flock.fg";\n'

DEMO_EXPECTED = 'true\ntrue\nfalse\ntrue\nfalse\n3\n1\nshared\n2\nexclusive\n0\ntrue\nfalse\nfalse\n2\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("shared locks coexist, exclusive needs a free fd",
     IMP + "fn main() {\n"
     "  let mut t: Flock = flock_new();\n"
     "  let a = flock_lock(t, 5, 1, 1);\n"
     "  println(a.0);\n"
     "  t = a.1;\n"
     "  let b = flock_lock(t, 5, 1, 2);\n"
     "  println(b.0);\n"
     "  t = b.1;\n"
     "  let c = flock_lock(t, 5, 2, 3);\n"
     "  println(c.0);\n"
     "  let d = flock_lock(t, 6, 2, 3);\n"
     "  println(d.0);\n"
     "  t = d.1;\n"
     "  let e = flock_lock(t, 6, 1, 4);\n"
     "  println(e.0);\n}\n",
     "true\ntrue\nfalse\ntrue\nfalse\n"),
    ("re-locking the same triple is a no-op success",
     IMP + "fn main() {\n"
     "  let mut t: Flock = flock_new();\n"
     "  let a = flock_lock(t, 5, 1, 1);\n"
     "  println(a.0);\n"
     "  t = a.1;\n"
     "  let b = flock_lock(t, 5, 1, 1);\n"
     "  println(b.0);\n"
     "  println(flock_count(t));\n}\n",
     "true\ntrue\n1\n"),
    ("upgrade fails while a shared lock is held",
     IMP + "fn main() {\n"
     "  let mut t: Flock = flock_new();\n"
     "  let a = flock_lock(t, 5, 1, 1);\n"
     "  t = a.1;\n"
     "  let b = flock_lock(t, 5, 2, 1);\n"
     "  println(b.0);\n"
     "  let u = flock_unlock(t, 5, 1);\n"
     "  println(u.0);\n"
     "  t = u.1;\n"
     "  let c = flock_lock(t, 5, 2, 1);\n"
     "  println(c.0);\n}\n",
     "false\ntrue\ntrue\n"),
    ("unlock removes only the owner's lock",
     IMP + "fn main() {\n"
     "  let mut t: Flock = flock_new();\n"
     "  let a = flock_lock(t, 5, 1, 1);\n"
     "  t = a.1;\n"
     "  let b = flock_lock(t, 5, 1, 2);\n"
     "  t = b.1;\n"
     "  let u = flock_unlock(t, 5, 1);\n"
     "  println(u.0);\n"
     "  t = u.1;\n"
     "  println(flock_holds(t, 5, 1));\n"
     "  println(flock_holds(t, 5, 2));\n"
     "  println(flock_count(t));\n}\n",
     "true\n0\n1\n1\n"),
    ("unlock of nothing returns false",
     IMP + "fn main() {\n"
     "  let t: Flock = flock_new();\n"
     "  let u = flock_unlock(t, 9, 1);\n"
     "  println(u.0);\n"
     "  println(flock_count(t));\n}\n",
     "false\n0\n"),
    ("kind names",
     IMP + "fn main() {\n"
     "  println(flock_kind_name(0));\n"
     "  println(flock_kind_name(1));\n"
     "  println(flock_kind_name(2));\n"
     "  println(flock_kind_name(3));\n}\n",
     "none\nshared\nexclusive\nnone\n"),
]

# The flock API reports some errors by fail().
FAIL_CASES = [
    ("lock with kind 3 fails",
     IMP + "fn main() {\n"
     "  let t: Flock = flock_new();\n"
     "  let a = flock_lock(t, 5, 3, 1);\n"
     "  println(a.0);\n}\n"),
    ("lock with a negative fd fails",
     IMP + "fn main() {\n"
     "  let t: Flock = flock_new();\n"
     "  let a = flock_lock(t, 0 - 1, 1, 1);\n"
     "  println(a.0);\n}\n"),
]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "flock_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"flock demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"flock demo ({mode})")
    if not check("flock demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("flock demo parity")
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
    for rel in ("forge_lang/stdlib/flock.fg", "examples/flock_demo.fg"):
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
        c_path = os.path.join(td, "flock.c")
        bin_path = os.path.join(td, "flock_asan")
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
