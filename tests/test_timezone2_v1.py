"""Top-500 #114 extension: DST-aware timezone offsets v1 (tests/test_timezone2_v1.py).
DST-aware offsets for a FIXED year 2026 in forge_lang/stdlib/timezone2.fg.
Standard offsets in minutes: Delhi 330, London 0, New York -300,
Tokyo 540, Sydney 600, Dubai 240; unknown city gives 0.
DST offsets: London 60, New York -240, Sydney 660; cities without DST
give their standard offset; unknown city gives 0.
2026 DST windows (boundary dates computed in code by nth/last-Sunday
arithmetic from the 1 Jan 2026 Thursday anchor, never hardcoded):
London last Sunday of March to last Sunday of October (29 Mar-25 Oct),
New York second Sunday of March to first Sunday of November
(8 Mar-1 Nov), Sydney 1 Jan-5 Apr and 4 Oct-31 Dec (southern
hemisphere: first Sunday of April to first Sunday of October).
All expected values below were hand-computed with Python's datetime
before the first Qasida run.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "timezone2.fg";\n'

DEMO_EXPECTED = ("London offset Jan:\n0\nLondon offset Jul:\n60\n"
                 "New York offset Jan:\n-300\nNew York offset Jul:\n-240\n"
                 "Sydney offset Jan:\n660\nSydney offset Jul:\n600\n"
                 "Delhi offset Jan:\n330\nDelhi offset Jul:\n330\n"
                 "12:00 London in July -> New York:\n420\n")

# (name, program, expected stdout) — must run clean.
OK_CASES = [
    ("standard offsets for all six cities, unknown city is 0",
     IMP + "fn main() {\n"
     "  println(tz2_std_offset(\"Delhi\"));\n"
     "  println(tz2_std_offset(\"London\"));\n"
     "  println(tz2_std_offset(\"New York\"));\n"
     "  println(tz2_std_offset(\"Tokyo\"));\n"
     "  println(tz2_std_offset(\"Sydney\"));\n"
     "  println(tz2_std_offset(\"Dubai\"));\n"
     "  println(tz2_std_offset(\"Paris\"));\n}\n",
     "330\n0\n-300\n540\n600\n240\n0\n"),
    ("DST offsets: DST cities shift, others keep standard, unknown is 0",
     IMP + "fn main() {\n"
     "  println(tz2_dst_offset(\"London\"));\n"
     "  println(tz2_dst_offset(\"New York\"));\n"
     "  println(tz2_dst_offset(\"Sydney\"));\n"
     "  println(tz2_dst_offset(\"Delhi\"));\n"
     "  println(tz2_dst_offset(\"Tokyo\"));\n"
     "  println(tz2_dst_offset(\"Dubai\"));\n"
     "  println(tz2_dst_offset(\"Paris\"));\n}\n",
     "60\n-240\n660\n330\n540\n240\n0\n"),
    ("London is_dst at each boundary: 28 Mar no, 29 Mar yes, 25 Oct yes, 26 Oct no",
     IMP + "fn main() {\n"
     "  println(tz2_is_dst(\"London\", 3, 28));\n"
     "  println(tz2_is_dst(\"London\", 3, 29));\n"
     "  println(tz2_is_dst(\"London\", 10, 25));\n"
     "  println(tz2_is_dst(\"London\", 10, 26));\n}\n",
     "false\ntrue\ntrue\nfalse\n"),
    ("New York is_dst at each boundary: 7 Mar no, 8 Mar yes, 1 Nov yes, 2 Nov no",
     IMP + "fn main() {\n"
     "  println(tz2_is_dst(\"New York\", 3, 7));\n"
     "  println(tz2_is_dst(\"New York\", 3, 8));\n"
     "  println(tz2_is_dst(\"New York\", 11, 1));\n"
     "  println(tz2_is_dst(\"New York\", 11, 2));\n}\n",
     "false\ntrue\ntrue\nfalse\n"),
    ("Sydney is_dst at each boundary: 1 Jan yes, 5 Apr yes, 6 Apr no, 3 Oct no, 4 Oct yes, 31 Dec yes",
     IMP + "fn main() {\n"
     "  println(tz2_is_dst(\"Sydney\", 1, 1));\n"
     "  println(tz2_is_dst(\"Sydney\", 4, 5));\n"
     "  println(tz2_is_dst(\"Sydney\", 4, 6));\n"
     "  println(tz2_is_dst(\"Sydney\", 10, 3));\n"
     "  println(tz2_is_dst(\"Sydney\", 10, 4));\n"
     "  println(tz2_is_dst(\"Sydney\", 12, 31));\n}\n",
     "true\ntrue\nfalse\nfalse\ntrue\ntrue\n"),
    ("tz2_offset in and out of DST, Delhi unchanged",
     IMP + "fn main() {\n"
     "  println(tz2_offset(\"London\", 1, 15));\n"
     "  println(tz2_offset(\"London\", 7, 15));\n"
     "  println(tz2_offset(\"New York\", 1, 15));\n"
     "  println(tz2_offset(\"New York\", 7, 15));\n"
     "  println(tz2_offset(\"Sydney\", 1, 15));\n"
     "  println(tz2_offset(\"Sydney\", 7, 15));\n"
     "  println(tz2_offset(\"Delhi\", 1, 15));\n"
     "  println(tz2_offset(\"Delhi\", 7, 15));\n}\n",
     "0\n60\n-300\n-240\n660\n600\n330\n330\n"),
    ("tz2_shift conversions incl midnight wrap both ways",
     IMP + "fn main() {\n"
     "  println(tz2_shift(720, \"London\", \"New York\", 7, 15));\n"
     "  println(tz2_shift(0, \"New York\", \"London\", 1, 15));\n"
     "  println(tz2_shift(60, \"Delhi\", \"New York\", 1, 15));\n"
     "  println(tz2_shift(1380, \"New York\", \"Sydney\", 1, 15));\n"
     "  println(tz2_shift(1380, \"London\", \"New York\", 7, 15));\n}\n",
     "420\n300\n870\n900\n1080\n"),
    ("Delhi never DST, unknown and non-DST cities never DST",
     IMP + "fn main() {\n"
     "  println(tz2_is_dst(\"Delhi\", 1, 15));\n"
     "  println(tz2_is_dst(\"Delhi\", 7, 15));\n"
     "  println(tz2_is_dst(\"Tokyo\", 7, 15));\n"
     "  println(tz2_is_dst(\"Dubai\", 7, 15));\n"
     "  println(tz2_is_dst(\"Paris\", 7, 15));\n}\n",
     "false\nfalse\nfalse\nfalse\nfalse\n"),
]


def run(args, cwd):
    env = dict(os.environ)
    env["QASIDA_COMPILER"] = "python"
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=env, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "timezone2_demo.fg")
    r = run([sys.executable, os.path.join(ROOT, "forge.py"), "run", demo],
            ROOT)
    if not check("timezone2 demo", r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                 f"(rc={r.returncode} out={r.stdout!r} err={r.stderr[:200]!r})"):
        failures.append("timezone2 demo")
    for name, prog, expected in OK_CASES:
        with tempfile.NamedTemporaryFile("w", suffix=".fg", delete=False,
                                        dir=ROOT) as f:
            f.write(prog)
            path = f.name
        try:
            r = run([sys.executable, os.path.join(ROOT, "forge.py"),
                     "run", path], ROOT)
            ok = r.returncode == 0 and r.stdout == expected
            if not check(name, ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:200]!r})"):
                failures.append(name)
        finally:
            os.unlink(path)
    # fmt idempotent on both new files.
    for rel in ("forge_lang/stdlib/timezone2.fg", "examples/timezone2_demo.fg"):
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
        c_path = os.path.join(td, "timezone2.c")
        bin_path = os.path.join(td, "timezone2_asan")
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
            ok = r.returncode == 0 and r.stdout == DEMO_EXPECTED
            if not check("ASan run clean", ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:300]!r})"):
                failures.append("ASan run")
    if failures:
        print(f"FAILURES: {len(failures)}: {failures}")
        return 1
    print(f"ALL PASS ({1 + len(OK_CASES) + 4 + 1} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
