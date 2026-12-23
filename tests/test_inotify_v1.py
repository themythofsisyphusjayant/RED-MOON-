"""Top-500 #183: file watching v1 (tests/test_inotify_v1.py).
Pure Qasida in forge_lang/stdlib/inotify.fg: an inotify
model — watches over path strings with a mask of event
bits, and an event queue the caller fills with in_emit
and drains with in_poll. All expected values were
hand-computed before the first Qasida run; the demo output
was cross-checked against the independent Python replica
in ~/workspace/blackmoon-iso/daily-20261202/replica_libs.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "inotify.fg";\n'

DEMO_EXPECTED = '1\n2\n1\n2\ntrue\nfalse\ntrue\nfalse\n2\ntrue\n1\ncreate\na.txt\ntrue\nhosts\n0\ntrue\n1\nfalse\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("a duplicate path returns the same wd",
     IMP + "fn main() {\n"
     "  let mut t: Inotify = in_new();\n"
     "  let a = in_add_watch(t, \"/a\", 15);\n"
     "  println(a.0);\n"
     "  t = a.1;\n"
     "  let b = in_add_watch(t, \"/a\", 1);\n"
     "  println(b.0);\n"
     "  println(in_watches(t));\n}\n",
     "1\n1\n1\n"),
    ("the mask filters kinds",
     IMP + "fn main() {\n"
     "  let mut t: Inotify = in_new();\n"
     "  let a = in_add_watch(t, \"/a\", 1);\n"
     "  t = a.1;\n"
     "  let e1 = in_emit(t, 1, 1, \"f\");\n"
     "  println(e1.0);\n"
     "  t = e1.1;\n"
     "  let e2 = in_emit(t, 1, 2, \"f\");\n"
     "  println(e2.0);\n"
     "  println(in_pending(t));\n}\n",
     "true\nfalse\n1\n"),
    ("moved kinds need the moved bit",
     IMP + "fn main() {\n"
     "  let mut t: Inotify = in_new();\n"
     "  let a = in_add_watch(t, \"/a\", 8);\n"
     "  t = a.1;\n"
     "  let e1 = in_emit(t, 1, 4, \"f\");\n"
     "  println(e1.0);\n"
     "  t = e1.1;\n"
     "  let e2 = in_emit(t, 1, 5, \"g\");\n"
     "  println(e2.0);\n"
     "  t = e2.1;\n"
     "  let e3 = in_emit(t, 1, 1, \"f\");\n"
     "  println(e3.0);\n"
     "  println(in_pending(t));\n"
     "  let p1 = in_poll(t);\n"
     "  println(in_kind_name(p1.1.kind));\n"
     "  t = p1.2;\n"
     "  let p2 = in_poll(t);\n"
     "  println(in_kind_name(p2.1.kind));\n}\n",
     "true\ntrue\nfalse\n2\nmoved_from\nmoved_to\n"),
    ("poll on an empty queue returns false",
     IMP + "fn main() {\n"
     "  let t: Inotify = in_new();\n"
     "  let p = in_poll(t);\n"
     "  println(p.0);\n"
     "  println(in_pending(t));\n}\n",
     "false\n0\n"),
    ("removing a watch keeps its queued events",
     IMP + "fn main() {\n"
     "  let mut t: Inotify = in_new();\n"
     "  let a = in_add_watch(t, \"/a\", 15);\n"
     "  t = a.1;\n"
     "  let e = in_emit(t, 1, 1, \"f\");\n"
     "  t = e.1;\n"
     "  let r = in_remove_watch(t, 1);\n"
     "  println(r.0);\n"
     "  t = r.1;\n"
     "  let e2 = in_emit(t, 1, 1, \"g\");\n"
     "  println(e2.0);\n"
     "  println(in_pending(t));\n"
     "  let p = in_poll(t);\n"
     "  println(p.0);\n"
     "  println(p.1.name);\n}\n",
     "true\nfalse\n1\ntrue\nf\n"),
    ("kind names",
     IMP + "fn main() {\n"
     "  println(in_kind_name(1));\n"
     "  println(in_kind_name(2));\n"
     "  println(in_kind_name(3));\n"
     "  println(in_kind_name(4));\n"
     "  println(in_kind_name(5));\n"
     "  println(in_kind_name(9));\n}\n",
     "create\nmodify\ndelete\nmoved_from\nmoved_to\nunknown\n"),
]

# The inotify API reports some errors by fail().
FAIL_CASES = [
    ("add_watch with an empty path fails",
     IMP + "fn main() {\n"
     "  let t: Inotify = in_new();\n"
     "  let a = in_add_watch(t, \"\", 15);\n"
     "  println(a.0);\n}\n"),
    ("add_watch with a zero mask fails",
     IMP + "fn main() {\n"
     "  let t: Inotify = in_new();\n"
     "  let a = in_add_watch(t, \"/a\", 0);\n"
     "  println(a.0);\n}\n"),
    ("emit with an unknown kind fails",
     IMP + "fn main() {\n"
     "  let mut t: Inotify = in_new();\n"
     "  let a = in_add_watch(t, \"/a\", 15);\n"
     "  t = a.1;\n"
     "  let e = in_emit(t, 1, 7, \"f\");\n"
     "  println(e.0);\n}\n"),
]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "inotify_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"inotify demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"inotify demo ({mode})")
    if not check("inotify demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("inotify demo parity")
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
    for rel in ("forge_lang/stdlib/inotify.fg", "examples/inotify_demo.fg"):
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
        c_path = os.path.join(td, "inotify.c")
        bin_path = os.path.join(td, "inotify_asan")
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
