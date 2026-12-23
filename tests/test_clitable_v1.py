"""Roadmap #116: aligned tables for terminals v1 (tests/test_clitable_v1.py).
Pure Qasida in forge_lang/stdlib/clitable.fg: auto-sized column widths
(max cell/header length per column) plus a full-table render returning
the lines; the row/separator drawing delegates to cli-table.fg
(table_row / table_sep), which keeps caller-owned widths only.
v1 limits: no per-column alignment choice (left only), no wrapping.
All expected values were hand-computed before the first Qasida run; the demo
output was cross-checked against the independent Python replica in
~/workspace/blackmoon-iso/daily-20261205/replica_libs05.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "clitable.fg";\n'

DEMO_EXPECTED = '+-----------+-----+\n| name      | age |\n+-----------+-----+\n| amy       | 31  |\n| bob       | 4   |\n| charlotte | 102 |\n+-----------+-----+\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('demo table widths are 9 and 3, 7 lines', 'import "clitable.fg";\nfn main() {\n  let w: [int] = ct_widths(["name", "age"], ["amy", "31", "bob", "4", "charlotte", "102"], 3, 2);\n  println(w[0]);\n  println(w[1]);\n  let lines: [str] = ct_render(["name", "age"], ["amy", "31", "bob", "4", "charlotte", "102"], 3, 2);\n  println(len(lines));\n  println(lines[0]);\n  println(lines[1]);\n}\n', '9\n3\n7\n+-----------+-----+\n| name      | age |\n'), ('one column, one row', 'import "clitable.fg";\nfn main() {\n  let lines: [str] = ct_render(["x"], ["hello"], 1, 1);\n  println(lines[0]);\n  println(lines[1]);\n  println(lines[3]);\n}\n', '+-------+\n| x     |\n| hello |\n'), ('a long header sets the width', 'import "clitable.fg";\nfn main() {\n  let w: [int] = ct_widths(["longheader", "b"], ["x", "yy"], 1, 2);\n  println(w[0]);\n  println(w[1]);\n}\n', '10\n2\n')]

# The clitable API reports some errors by fail().
FAIL_CASES = [('headers not matching ncols fails', 'import "clitable.fg";\nfn main() {\n  let lines: [str] = ct_render(["a", "b"], ["x"], 1, 1);\n  println(len(lines));\n}\n'), ('rows not nrows * ncols fails', 'import "clitable.fg";\nfn main() {\n  let lines: [str] = ct_render(["a"], ["x", "y"], 1, 1);\n  println(len(lines));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "clitable_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"clitable demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"clitable demo ({mode})")
    if not check("clitable demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("clitable demo parity")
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
    for rel in ("forge_lang/stdlib/clitable.fg", "examples/clitable_demo.fg"):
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
        c_path = os.path.join(td, "clitable.c")
        bin_path = os.path.join(td, "clitable_asan")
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
    total = 18
    print(f"ALL PASS ({total} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
