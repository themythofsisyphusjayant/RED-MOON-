"""Top-500 #17 extension: TOML arrays + inline tables v1 (tests/test_toml2_v1.py).
TOML arrays and inline tables in forge_lang/stdlib/toml2.fg, self-contained
(does not import toml.fg). toml2_parse_array returns element strings with
double quotes stripped; toml2_parse_int_array is strict: any non-int element
makes the whole result []. A nested '[' inside an array element is an error
(result []). Inline tables flatten to parallel key/value strings.
Every expected value was hand-computed with a plain-Python reference
implementation before the first Qasida run.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

ENV = dict(os.environ, QASIDA_COMPILER="python")

IMP = 'import "toml2.fg";\n'

DEMO_EXPECTED = ("ints:\n1\n-2\n3\nstrs:\na\nb\nname: Ada\nage: 36\n"
                 "len:\n4\nis-array [1, 2]:\ntrue\nis-array {a = 1}:\n"
                 "false\n")

# (name, program, expected stdout) — must run clean.
OK_CASES = [
    ("int arrays incl. negatives",
     IMP + "fn main() {\n"
     "  for v in toml2_parse_int_array(\"[-5, 0, 42]\") {\n"
     "    println(v);\n"
     "  }\n"
     "  for v in toml2_parse_int_array(\"[+7, -0]\") {\n"
     "    println(v);\n"
     "  }\n}\n",
     "-5\n0\n42\n7\n0\n"),
    ("int array is strict: float or non-int element gives []",
     IMP + "fn main() {\n"
     "  println(len(toml2_parse_int_array(\"[1, 1.5]\")));\n"
     "  println(len(toml2_parse_int_array(\"[1, x, 3]\")));\n"
     "  println(len(toml2_parse_int_array(\"[1, \\\"2\\\"]\")));\n}\n",
     "0\n0\n0\n"),
    ("string arrays incl. empty strings",
     IMP + "fn main() {\n"
     "  for s in toml2_parse_array(\"[\\\"\\\", \\\"a\\\", \\\"\\\"]\") {\n"
     "    println(\"[\" + s + \"]\");\n"
     "  }\n}\n",
     "[]\n[a]\n[]\n"),
    ("float and bool elements come back as strings",
     IMP + "fn main() {\n"
     "  for s in toml2_parse_array(\"[1.5, -2.25]\") {\n"
     "    println(s);\n"
     "  }\n"
     "  for s in toml2_parse_array(\"[true, false]\") {\n"
     "    println(s);\n"
     "  }\n}\n",
     "1.5\n-2.25\ntrue\nfalse\n"),
    ("empty array gives [] and len 0, but is an array",
     IMP + "fn main() {\n"
     "  println(len(toml2_parse_array(\"[]\")));\n"
     "  println(toml2_array_len(\"[]\"));\n"
     "  println(toml2_is_array(\"[]\"));\n"
     "  println(len(toml2_parse_array(\"[   ]\")));\n}\n",
     "0\n0\ntrue\n0\n"),
    ("inline-table get incl. missing key",
     IMP + "fn main() {\n"
     "  println(toml2_inline_get(\"{a = 1, b = \\\"x\\\"}\", \"b\"));\n"
     "  println(\"[\" + toml2_inline_get(\"{a = 1, b = \\\"x\\\"}\", \"zz\") + \"]\");\n"
     "  println(toml2_inline_get(\"{a = 1}\", \"a\"));\n}\n",
     "x\n[]\n1\n"),
    ("nested array is rejected",
     IMP + "fn main() {\n"
     "  println(len(toml2_parse_array(\"[[1], 2]\")));\n"
     "  println(toml2_array_len(\"[[1], 2]\"));\n"
     "  println(len(toml2_parse_array(\"[1, [2]]\")));\n}\n",
     "0\n0\n0\n"),
    ("is-array true/false incl. malformed input",
     IMP + "fn main() {\n"
     "  println(toml2_is_array(\"[1, 2]\"));\n"
     "  println(toml2_is_array(\"hello\"));\n"
     "  println(toml2_is_array(\"[1, 2\"));\n"
     "  println(toml2_is_array(\"{a = 1}\"));\n"
     "  println(toml2_is_array(\"\"));\n}\n",
     "true\nfalse\nfalse\nfalse\nfalse\n"),
    ("array-len counts",
     IMP + "fn main() {\n"
     "  println(toml2_array_len(\"[1,2,3,4]\"));\n"
     "  println(toml2_array_len(\"[\\\"a\\\"]\"));\n"
     "  println(toml2_array_len(\"[ 7 ]\"));\n"
     "  println(toml2_array_len(\"not an array\"));\n}\n",
     "4\n1\n1\n0\n"),
    ("whitespace tolerance",
     IMP + "fn main() {\n"
     "  for s in toml2_parse_array(\"[ 1 ,  2 ,3 ]\") {\n"
     "    println(s);\n"
     "  }\n"
     "  println(toml2_inline_get(\"{ a = 1 , b = \\\"x\\\" }\", \"b\"));\n"
     "  println(toml2_array_len(\"  [1, 2]  \"));\n}\n",
     "1\n2\n3\nx\n2\n"),
    ("comma inside a quoted string does not split",
     IMP + "fn main() {\n"
     "  for s in toml2_parse_array(\"[\\\"a,b\\\", \\\"c\\\"]\") {\n"
     "    println(s);\n"
     "  }\n}\n",
     "a,b\nc\n"),
    ("inline table flattens to key/value pairs",
     IMP + "fn main() {\n"
     "  for s in toml2_parse_inline(\"{a = 1, b = \\\"x\\\"}\") {\n"
     "    println(s);\n"
     "  }\n"
     "  println(len(toml2_parse_inline(\"{}\")));\n}\n",
     "a\n1\nb\nx\n0\n"),
    ("missing '=' / double comma rejected, trailing comma allowed",
     IMP + "fn main() {\n"
     "  println(len(toml2_parse_inline(\"{a 1}\")));\n"
     "  println(len(toml2_parse_array(\"[1,,2]\")));\n"
     "  for s in toml2_parse_array(\"[1, 2,]\") {\n"
     "    println(s);\n"
     "  }\n"
     "  println(len(toml2_parse_inline(\"{a = 1,}\")));\n}\n",
     "0\n0\n1\n2\n2\n"),
    ("inline-table value may itself be an array (kept raw)",
     IMP + "fn main() {\n"
     "  println(toml2_inline_get(\"{a = [1, 2], b = 3}\", \"a\"));\n"
     "  println(toml2_inline_get(\"{a = [1, 2], b = 3}\", \"b\"));\n}\n",
     "[1, 2]\n3\n"),
]


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=ENV, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "toml2_demo.fg")
    r = run([sys.executable, os.path.join(ROOT, "forge.py"), "run", demo],
            ROOT)
    if not check("toml2 demo", r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                 f"(rc={r.returncode} out={r.stdout!r} err={r.stderr[:200]!r})"):
        failures.append("toml2 demo")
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
    for rel in ("forge_lang/stdlib/toml2.fg", "examples/toml2_demo.fg"):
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
        c_path = os.path.join(td, "toml2.c")
        bin_path = os.path.join(td, "toml2_asan")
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
