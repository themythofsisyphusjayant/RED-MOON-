"""Library daily-ten 23 Dec 2026: isbn13 v1 (tests/test_isbn13_v1.py).
Pure Qasida in forge_lang/stdlib/isbn13.fg: ISBN-13 check digit compute/complete/validate plus 978/979 prefix.
All expected values are known vectors / hand-computed
before the first Qasida run. Every case runs under BOTH
compilers (hosted + python), mirroring test_flock_v1.py.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "isbn13.fg";\n'

DEMO_EXPECTED = '7\n9780306406157\ntrue\nfalse\ntrue\n9791090636071\ntrue\nfalse\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('known code', 'import "isbn13.fg";\nfn main() {\n  println(isbn13_check_digit("978030640615"));\n  println(isbn13_valid("9780306406157"));\n  println(isbn13_complete("978030640615"));\n}\n', '7\ntrue\n9780306406157\n'), ('wrong check digit', 'import "isbn13.fg";\nfn main() {\n  println(isbn13_valid("9780306406158"));\n}\n', 'false\n'), ('979 prefix code', 'import "isbn13.fg";\nfn main() {\n  println(isbn13_complete("979109063607"));\n  println(isbn13_valid("9791090636071"));\n  println(isbn13_prefix_valid("9791090636071"));\n}\n', '9791090636071\ntrue\ntrue\n'), ('zero check digit and bad prefix', 'import "isbn13.fg";\nfn main() {\n  println(isbn13_check_digit("978316148410"));\n  println(isbn13_prefix_valid("9770306406157"));\n  println(isbn13_valid("978030640615"));\n}\n', '0\nfalse\nfalse\n')]

# The isbn13 API reports these errors by fail().
FAIL_CASES = [('short input to check_digit fails', 'import "isbn13.fg";\nfn main() {\n  println(isbn13_check_digit("97803064061"));\n}\n'), ('non-digit to complete fails', 'import "isbn13.fg";\nfn main() {\n  println(isbn13_complete("97803064061x"));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, check=False, cwd=cwd, capture_output=True, text=True)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "isbn13_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"isbn13 demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"isbn13 demo ({mode})")
    if not check("isbn13 demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("isbn13 demo parity")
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
    for rel in ("forge_lang/stdlib/isbn13.fg", "examples/isbn13_demo.fg"):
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
        c_path = os.path.join(td, "isbn13.c")
        bin_path = os.path.join(td, "isbn13_asan")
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
