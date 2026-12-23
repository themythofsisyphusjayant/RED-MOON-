"""Top-500 #199: non-blocking file I/O v1 (tests/test_nbio_v1.py).
Pure Qasida in forge_lang/stdlib/nbio.fg: an async I/O
completion model — submit read/write requests, complete
them explicitly with a result byte count, drain finished
completions with nb_poll in completion order. All
expected values were hand-computed before the first
Qasida run; the demo output was cross-checked against
the independent Python replica in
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

IMP = 'import "nbio.fg";\n'

DEMO_EXPECTED = '1\n2\n-1\n-1\n2\n0\nread\nwrite\nunknown\ntrue\nfalse\nfalse\n1\n1\ntrue\n2\n50\nfalse\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("submit ids grow from 1",
     IMP + "fn main() {\n"
     "  let mut t: Nbio = nb_new();\n"
     "  let a = nb_submit(t, 0, 3, 10);\n"
     "  println(a.0);\n"
     "  t = a.1;\n"
     "  let b = nb_submit(t, 1, 3, 20);\n"
     "  println(b.0);\n"
     "  t = b.1;\n"
     "  let c = nb_submit(t, 0, 4, 30);\n"
     "  println(c.0);\n}\n",
     "1\n2\n3\n"),
    ("bad submits return -1",
     IMP + "fn main() {\n"
     "  let t: Nbio = nb_new();\n"
     "  println(nb_submit(t, 3, 3, 10).0);\n"
     "  println(nb_submit(t, 0, 0 - 1, 10).0);\n"
     "  println(nb_submit(t, 0, 3, 0).0);\n"
     "  println(nb_submit(t, 0, 3, 0 - 5).0);\n}\n",
     "-1\n-1\n-1\n-1\n"),
    ("complete then poll returns the cqe",
     IMP + "fn main() {\n"
     "  let mut t: Nbio = nb_new();\n"
     "  let a = nb_submit(t, 0, 3, 100);\n"
     "  t = a.1;\n"
     "  let b = nb_submit(t, 1, 3, 50);\n"
     "  t = b.1;\n"
     "  let c = nb_complete(t, 1, 100);\n"
     "  println(c.0);\n"
     "  t = c.1;\n"
     "  println(nb_done(t));\n"
     "  println(nb_pending(t));\n"
     "  let p = nb_poll(t);\n"
     "  println(p.0);\n"
     "  println(p.1.id);\n"
     "  println(p.1.res);\n"
     "  println(nb_done(p.2));\n}\n",
     "true\n1\n1\ntrue\n1\n100\n0\n"),
    ("poll is FIFO in completion order",
     IMP + "fn main() {\n"
     "  let mut t: Nbio = nb_new();\n"
     "  let a = nb_submit(t, 0, 3, 10);\n"
     "  t = a.1;\n"
     "  let b = nb_submit(t, 0, 3, 10);\n"
     "  t = b.1;\n"
     "  let c = nb_submit(t, 0, 3, 10);\n"
     "  t = c.1;\n"
     "  let x = nb_complete(t, 2, 20);\n"
     "  t = x.1;\n"
     "  let y = nb_complete(t, 1, 10);\n"
     "  t = y.1;\n"
     "  let p1 = nb_poll(t);\n"
     "  println(p1.1.id);\n"
     "  t = p1.2;\n"
     "  let p2 = nb_poll(t);\n"
     "  println(p2.1.id);\n"
     "  t = p2.2;\n"
     "  println(nb_pending(t));\n}\n",
     "2\n1\n1\n"),
    ("pending counts the uncompleted",
     IMP + "fn main() {\n"
     "  let mut t: Nbio = nb_new();\n"
     "  let a = nb_submit(t, 0, 3, 10);\n"
     "  t = a.1;\n"
     "  let b = nb_submit(t, 0, 3, 10);\n"
     "  t = b.1;\n"
     "  let c = nb_complete(t, 1, 10);\n"
     "  t = c.1;\n"
     "  println(nb_pending(t));\n"
     "  println(nb_done(t));\n}\n",
     "1\n1\n"),
    ("kind names",
     IMP + "fn main() {\n"
     "  println(nb_kind_name(0));\n"
     "  println(nb_kind_name(1));\n"
     "  println(nb_kind_name(5));\n}\n",
     "read\nwrite\nunknown\n"),
]

# The nbio API reports errors as values (bool),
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
    demo = os.path.join(ROOT, "examples", "nbio_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"nbio demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"nbio demo ({mode})")
    if not check("nbio demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("nbio demo parity")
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
    for rel in ("forge_lang/stdlib/nbio.fg", "examples/nbio_demo.fg"):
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
        c_path = os.path.join(td, "nbio.c")
        bin_path = os.path.join(td, "nbio_asan")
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
