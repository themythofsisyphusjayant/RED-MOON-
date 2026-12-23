"""Top-500 unicode extension: unicode2 v1 (tests/test_unicode2_v1.py).
ASCII-only whole-string case conversion, title case, swap case,
alpha/alnum predicates (single char and whole string), character-class
counters, and strip-non-alnum, in forge_lang/stdlib/unicode2.fg, built
on unicode.fg's single-char predicates (uni_is_upper / uni_is_lower /
uni_is_digit / uni_to_upper / uni_to_lower).
Every expected value was hand-computed before the first Qasida run:
"Qasida 3.0 Rocks!" upper is "QASIDA 3.0 ROCKS!", lower is
"qasida 3.0 rocks!", swap is "qASIDA 3.0 rOCKS!" (each letter flips,
digits/punctuation/space unchanged), title of "hello WORLD foo" is
"Hello World Foo", alpha count is 11 (Qasida 6 + Rocks 5), digit count
is 2 (3 and 0), strip-non-alnum is "Qasida30Rocks" (spaces, '.' and '!'
removed). Empty string is false for both whole-string predicates.
fmt is NEVER run in place here: it strips // comments, so fmt and
fmt --check run on temp copies only, and the real files are verified
byte-identical afterwards.
"""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

ENV_HOSTED = dict(os.environ)
ENV_PYTHON = dict(os.environ, QASIDA_COMPILER="python")

IMP = 'import "unicode2.fg";\n'

DEMO_EXPECTED = (
    "upper:\nQASIDA 3.0 ROCKS!\nlower:\nqasida 3.0 rocks!\n"
    "title:\nHello World Foo\nswap:\nqASIDA 3.0 rOCKS!\n"
    "is-alpha a:\ntrue\nis-alpha 5:\nfalse\nis-alnum 5:\ntrue\n"
    "is-alnum !:\nfalse\nis-alpha-str empty:\nfalse\n"
    "is-alpha-str Abc:\ntrue\nis-alpha-str Ab1:\nfalse\n"
    "is-alnum-str empty:\nfalse\nis-alnum-str Ab12:\ntrue\n"
    "is-alnum-str Ab 1:\nfalse\ncount-alpha:\n11\ncount-digits:\n2\n"
    "strip:\nQasida30Rocks\n"
)

# (name, program, expected stdout) — must run clean under both compilers.
OK_CASES = [
    ("upper/lower incl. empty and punctuation unchanged",
     IMP + "fn main() {\n"
     "  println(u2_to_upper(\"Qasida 3.0 Rocks!\"));\n"
     "  println(u2_to_lower(\"Qasida 3.0 Rocks!\"));\n"
     "  println(\"[\" + u2_to_upper(\"\") + \"]\");\n"
     "  println(u2_to_lower(\"ABC123!@#\"));\n"
     "  println(u2_to_upper(\"abc123!@#\"));\n}\n",
     "QASIDA 3.0 ROCKS!\nqasida 3.0 rocks!\n[]\nabc123!@#\nABC123!@#\n"),
    ("title case incl. double space, leading space, empty",
     IMP + "fn main() {\n"
     "  println(u2_title_case(\"hello WORLD foo\"));\n"
     "  println(u2_title_case(\"hello  world\"));\n"
     "  println(u2_title_case(\" hello\"));\n"
     "  println(\"[\" + u2_title_case(\"\") + \"]\");\n"
     "  println(u2_title_case(\"a\"));\n}\n",
     "Hello World Foo\nHello  World\n Hello\n[]\nA\n"),
    ("swap case incl. digits unchanged and empty",
     IMP + "fn main() {\n"
     "  println(u2_swap_case(\"Qasida 3.0 Rocks!\"));\n"
     "  println(u2_swap_case(\"ABCxyz123\"));\n"
     "  println(\"[\" + u2_swap_case(\"\") + \"]\");\n}\n",
     "qASIDA 3.0 rOCKS!\nabcXYZ123\n[]\n"),
    ("single-char alpha/alnum predicates",
     IMP + "fn main() {\n"
     "  println(u2_is_alpha(\"a\"));\n"
     "  println(u2_is_alpha(\"Z\"));\n"
     "  println(u2_is_alpha(\"5\"));\n"
     "  println(u2_is_alpha(\"!\"));\n"
     "  println(u2_is_alnum(\"5\"));\n"
     "  println(u2_is_alnum(\"b\"));\n"
     "  println(u2_is_alnum(\"!\"));\n"
     "  println(u2_is_alnum(\" \"));\n}\n",
     "true\ntrue\nfalse\nfalse\ntrue\ntrue\nfalse\nfalse\n"),
    ("whole-string predicates incl. empty is false",
     IMP + "fn main() {\n"
     "  println(u2_is_alpha_str(\"\"));\n"
     "  println(u2_is_alpha_str(\"Abc\"));\n"
     "  println(u2_is_alpha_str(\"Ab1\"));\n"
     "  println(u2_is_alpha_str(\"Ab c\"));\n"
     "  println(u2_is_alnum_str(\"\"));\n"
     "  println(u2_is_alnum_str(\"Ab12\"));\n"
     "  println(u2_is_alnum_str(\"Ab 1\"));\n"
     "  println(u2_is_alnum_str(\"!\"));\n}\n",
     "false\ntrue\nfalse\nfalse\nfalse\ntrue\nfalse\nfalse\n"),
    ("counters incl. empty and mixed",
     IMP + "fn main() {\n"
     "  println(u2_count_alpha(\"Qasida 3.0 Rocks!\"));\n"
     "  println(u2_count_digits(\"Qasida 3.0 Rocks!\"));\n"
     "  println(u2_count_alpha(\"\"));\n"
     "  println(u2_count_digits(\"\"));\n"
     "  println(u2_count_alpha(\"a1b2c3\"));\n"
     "  println(u2_count_digits(\"a1b2c3\"));\n}\n",
     "11\n2\n0\n0\n3\n3\n"),
    ("strip-non-alnum incl. empty and all-punctuation",
     IMP + "fn main() {\n"
     "  println(u2_strip_non_alnum(\"Qasida 3.0 Rocks!\"));\n"
     "  println(u2_strip_non_alnum(\"a-b_c d!\"));\n"
     "  println(\"[\" + u2_strip_non_alnum(\"\") + \"]\");\n"
     "  println(\"[\" + u2_strip_non_alnum(\"!!! \") + \"]\");\n}\n",
     "Qasida30Rocks\nabcd\n[]\n[]\n"),
    ("round-trips: lower(upper(x)) and swap(swap(x))",
     IMP + "fn main() {\n"
     "  println(u2_to_lower(u2_to_upper(\"Mixed Case 9\")));\n"
     "  println(u2_swap_case(u2_swap_case(\"AbC 123\")));\n"
     "  println(u2_title_case(u2_to_lower(\"HELLO world\")));\n}\n",
     "mixed case 9\nAbC 123\nHello World\n"),
]


def run(args, cwd, env):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=env, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    nchecks = 0
    demo = os.path.join(ROOT, "examples", "unicode2_demo.fg")
    outputs = {}
    for label, env in (("hosted", ENV_HOSTED), ("python", ENV_PYTHON)):
        r = run([sys.executable, os.path.join(ROOT, "forge.py"), "run",
                 demo], ROOT, env)
        nchecks += 1
        if not check(f"unicode2 demo ({label})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"unicode2 demo ({label})")
        outputs[label] = r.stdout
    nchecks += 1
    md5_h = hashlib.md5(outputs["hosted"].encode()).hexdigest()
    md5_p = hashlib.md5(outputs["python"].encode()).hexdigest()
    if not check("demo md5 identical (hosted vs python)",
                 md5_h == md5_p, f"({md5_h} vs {md5_p})"):
        failures.append("demo md5 identical")
    print(f"  demo md5 hosted={md5_h} python={md5_p}")
    for name, prog, expected in OK_CASES:
        with tempfile.NamedTemporaryFile("w", suffix=".fg", delete=False,
                                        dir=ROOT) as f:
            f.write(prog)
            path = f.name
        try:
            for label, env in (("hosted", ENV_HOSTED),
                               ("python", ENV_PYTHON)):
                r = run([sys.executable, os.path.join(ROOT, "forge.py"),
                         "run", path], ROOT, env)
                nchecks += 1
                if not check(f"{name} ({label})",
                             r.returncode == 0 and r.stdout == expected,
                             f"(rc={r.returncode} out={r.stdout!r} "
                             f"err={r.stderr[:200]!r})"):
                    failures.append(f"{name} ({label})")
        finally:
            os.unlink(path)
    # fmt idempotent on TEMP COPIES only; real files must stay byte-identical.
    for rel in ("forge_lang/stdlib/unicode2.fg",
                "examples/unicode2_demo.fg"):
        p = os.path.join(ROOT, rel)
        with open(p, "rb") as f:
            before = hashlib.md5(f.read()).hexdigest()
        with tempfile.TemporaryDirectory() as td:
            copy = os.path.join(td, os.path.basename(p))
            shutil.copyfile(p, copy)
            rf = run([sys.executable, os.path.join(ROOT, "forge.py"),
                      "fmt", copy], ROOT, ENV_HOSTED)
            nchecks += 1
            if not check(f"fmt runs ({rel})", rf.returncode == 0,
                         rf.stderr.strip()):
                failures.append(f"fmt runs ({rel})")
                continue
            rf2 = run([sys.executable, os.path.join(ROOT, "forge.py"),
                       "fmt", "--check", copy], ROOT, ENV_HOSTED)
            nchecks += 1
            if not check(f"fmt idempotent on temp copy ({rel})",
                         rf2.returncode == 0, rf2.stderr.strip()):
                failures.append(f"fmt idempotent ({rel})")
        with open(p, "rb") as f:
            after = hashlib.md5(f.read()).hexdigest()
        nchecks += 1
        if not check(f"real file untouched by fmt ({rel})",
                     before == after, f"({before} vs {after})"):
            failures.append(f"real file untouched ({rel})")
    # ASan: the demo runs clean.
    with tempfile.TemporaryDirectory() as td:
        c_path = os.path.join(td, "unicode2.c")
        bin_path = os.path.join(td, "unicode2_asan")
        r = run([sys.executable, os.path.join(ROOT, "forge.py"), "emit",
                 demo], ROOT, ENV_HOSTED)
        with open(c_path, "w") as f:
            f.write(r.stdout)
        cc = run(["cc", "-g", "-fsanitize=address", "-o", bin_path, c_path,
                  "-lssl", "-lcrypto", "-lm"], ROOT, ENV_HOSTED)
        nchecks += 1
        if cc.returncode != 0:
            check("ASan build", False, f"(cc err={cc.stderr[:300]!r})")
            failures.append("ASan build")
        else:
            check("ASan build", True)
            r = run([bin_path], ROOT, ENV_HOSTED)
            nchecks += 1
            ok = (r.returncode == 0 and r.stdout == DEMO_EXPECTED
                  and "AddressSanitizer" not in r.stderr
                  and "ERROR" not in r.stderr)
            if not check("ASan run clean", ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:300]!r})"):
                failures.append("ASan run")
    if failures:
        print(f"FAILURES: {len(failures)}: {failures}")
        return 1
    print(f"ALL PASS ({nchecks} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
