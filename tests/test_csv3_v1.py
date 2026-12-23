"""csv3: whole-document CSV v1 (tests/test_csv3_v1.py).
Multi-line CSV in forge_lang/stdlib/csv3.fg on top of csv2.fg:
quoted fields may span newlines, doubled "" is one literal quote,
CRLF is one row break, a trailing newline adds no row, an empty
document yields zero rows. c3_write_doc round-trips (fields with a
newline are quoted even though cv_quote_field alone would not).
Every expected value was hand-computed before the first Qasida run.
Each case runs under BOTH compilers (hosted default and
QASIDA_COMPILER=python); the demo must be byte-identical under both.
fmt is run on TEMP COPIES only, never in place on the real files,
and the real files are verified byte-identical afterwards.
"""

import hashlib
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

ENV_HOSTED = {k: v for k, v in os.environ.items()
              if k != "QASIDA_COMPILER"}
ENV_PYTHON = dict(os.environ, QASIDA_COMPILER="python")

IMP = 'import "csv3.fg";\n'

DEMO_EXPECTED = ("4\n3\nNew York, NY\nLine one\nLine two\n17\n"
                 "Cy, \"Q\"\nNew York, NY\nCy, \"Q\"\n[]\n[]\n[]\n"
                 "name,age,city\nAda,36,\"New York, NY\"\nBob,19,\"Line one\n"
                 "Line two\"\n\"Cy, \"\"Q\"\"\",28,Paris\ntrue\n4\n2\n2\n0\n")

# (name, program, expected stdout) — must run clean under both compilers.
OK_CASES = [
    ("quoted comma + basic shape",
     IMP + "fn main() {\n"
     "  let d: [[str]] = c3_parse_doc(\"a,b\\n\\\"x,y\\\",2\\n\");\n"
     "  println(c3_row_count(d));\n"
     "  println(c3_col_count(d, 1));\n"
     "  println(c3_get(d, 1, 0));\n"
     "  println(c3_get(d, 1, 1));\n}\n",
     "2\n2\nx,y\n2\n"),
    ("embedded newline field",
     IMP + "fn main() {\n"
     "  let d: [[str]] = c3_parse_doc(\"h\\n\\\"one\\ntwo\\\"\\n\");\n"
     "  println(c3_row_count(d));\n"
     "  println(c3_get(d, 1, 0));\n"
     "  println(len(c3_get(d, 1, 0)));\n}\n",
     "2\none\ntwo\n7\n"),
    ("doubled quotes",
     IMP + "fn main() {\n"
     "  let d: [[str]] = c3_parse_doc(\"\\\"a\\\"\\\"b\\\",c\\n\");\n"
     "  println(c3_get(d, 0, 0));\n"
     "  println(c3_get(d, 0, 1));\n}\n",
     "a\"b\nc\n"),
    ("CRLF + bare CR row breaks",
     IMP + "fn main() {\n"
     "  let d: [[str]] = c3_parse_doc(\"a,b\\r\\n1,2\\r3,4\\n\");\n"
     "  println(c3_row_count(d));\n"
     "  println(c3_get(d, 2, 0));\n"
     "  println(c3_get(d, 1, 1));\n}\n",
     "3\n3\n2\n"),
    ("empty doc and lone quoted empty field",
     IMP + "fn main() {\n"
     "  println(c3_row_count(c3_parse_doc(\"\")));\n"
     "  let d: [[str]] = c3_parse_doc(\"\\\"\\\"\");\n"
     "  println(\"[\" + c3_get(d, 0, 0) + \"]\");\n"
     "  println(c3_row_count(c3_parse_doc(\"a\\n\")));\n}\n",
     "0\n[]\n1\n"),
    ("trailing newline adds no row; blank line is one empty row",
     IMP + "fn main() {\n"
     "  println(c3_row_count(c3_parse_doc(\"x,y\\n1,2\")));\n"
     "  println(c3_row_count(c3_parse_doc(\"x,y\\n1,2\\n\")));\n"
     "  let d: [[str]] = c3_parse_doc(\"x,y\\n1,2\\n\\n\");\n"
     "  println(c3_row_count(d));\n"
     "  println(c3_col_count(d, 2));\n"
     "  println(\"[\" + c3_get(d, 2, 0) + \"]\");\n}\n",
     "2\n2\n3\n1\n[]\n"),
    ("header lookup incl. missing header / row",
     IMP + "fn main() {\n"
     "  let d: [[str]] = c3_parse_doc(\"name,age,city\\nAda,36,paris\\n"
     "Bob,19,rome\\n\");\n"
     "  println(c3_col_by_header(d, \"age\", 2));\n"
     "  println(\"[\" + c3_col_by_header(d, \"zz\", 1) + \"]\");\n"
     "  println(\"[\" + c3_col_by_header(d, \"city\", 9) + \"]\");\n}\n",
     "19\n[]\n[]\n"),
    ("write_doc round-trip incl. quoted comma/quote fields",
     IMP + "fn main() {\n"
     "  let d: [[str]] = c3_parse_doc(\"a,b\\n\\\"x,y\\\",\\\"q\\\"\\\"z\\\"\\n\");\n"
     "  let back: str = c3_write_doc(d);\n"
     "  println(back);\n"
     "  println(c3_write_doc(c3_parse_doc(back)) == back);\n"
     "  println(c3_row_count(c3_parse_doc(back)));\n}\n",
     "a,b\n\"x,y\",\"q\"\"z\"\ntrue\n2\n"),
    ("write_doc quotes newline fields so the round-trip holds",
     IMP + "fn main() {\n"
     "  let d: [[str]] = c3_parse_doc(\"k\\n\\\"a\\nb\\\"\\n\");\n"
     "  let back: str = c3_write_doc(d);\n"
     "  println(back);\n"
     "  println(c3_row_count(c3_parse_doc(back)));\n"
     "  println(len(c3_get(c3_parse_doc(back), 1, 0)));\n}\n",
     "k\n\"a\nb\"\n2\n3\n"),
    ("out-of-range get / col_count",
     IMP + "fn main() {\n"
     "  let d: [[str]] = c3_parse_doc(\"a,b\\n1,2\\n\");\n"
     "  println(\"[\" + c3_get(d, -1, 0) + \"]\");\n"
     "  println(\"[\" + c3_get(d, 0, -1) + \"]\");\n"
     "  println(\"[\" + c3_get(d, 5, 5) + \"]\");\n"
     "  println(c3_col_count(d, -1));\n"
     "  println(c3_col_count(d, 7));\n}\n",
     "[]\n[]\n[]\n0\n0\n"),
    ("ragged rows keep their own widths",
     IMP + "fn main() {\n"
     "  let d: [[str]] = c3_parse_doc(\"a,b,c\\n1,2\\nx\\n\");\n"
     "  println(c3_row_count(d));\n"
     "  println(c3_col_count(d, 0));\n"
     "  println(c3_col_count(d, 1));\n"
     "  println(c3_col_count(d, 2));\n"
     "  println(\"[\" + c3_get(d, 1, 2) + \"]\");\n}\n",
     "3\n3\n2\n1\n[]\n"),
    ("empty fields and empty quoted field mid-row",
     IMP + "fn main() {\n"
     "  let d: [[str]] = c3_parse_doc(\"a,,\\\"\\\",b\\n\");\n"
     "  println(\"[\" + c3_get(d, 0, 0) + \"]\");\n"
     "  println(\"[\" + c3_get(d, 0, 1) + \"]\");\n"
     "  println(\"[\" + c3_get(d, 0, 2) + \"]\");\n"
     "  println(\"[\" + c3_get(d, 0, 3) + \"]\");\n}\n",
     "[a]\n[]\n[]\n[b]\n"),
]


def run(args, cwd, env):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=env, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def md5_of(path):
    with open(path, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "csv3_demo.fg")
    outs = {}
    for label, env in (("hosted", ENV_HOSTED), ("python", ENV_PYTHON)):
        r = run([sys.executable, os.path.join(ROOT, "forge.py"), "run",
                 demo], ROOT, env)
        outs[label] = r.stdout
        if not check(f"csv3 demo ({label})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"csv3 demo ({label})")
    h_md5 = hashlib.md5(outs["hosted"].encode()).hexdigest()
    p_md5 = hashlib.md5(outs["python"].encode()).hexdigest()
    if not check("demo byte-identical both compilers",
                 h_md5 == p_md5, f"(md5={h_md5})"):
        failures.append("demo byte-identical")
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
                ok = r.returncode == 0 and r.stdout == expected
                if not check(f"{name} ({label})", ok,
                             f"(rc={r.returncode} out={r.stdout!r} "
                             f"err={r.stderr[:200]!r})"):
                    failures.append(f"{name} ({label})")
        finally:
            os.unlink(path)
    # fmt idempotent on TEMP COPIES only; real files must stay identical.
    for rel in ("forge_lang/stdlib/csv3.fg", "examples/csv3_demo.fg"):
        p = os.path.join(ROOT, rel)
        before = md5_of(p)
        with tempfile.TemporaryDirectory() as td:
            copy = os.path.join(td, os.path.basename(p))
            with open(p, "rb") as f_in, open(copy, "wb") as f_out:
                f_out.write(f_in.read())
            rf = run([sys.executable, os.path.join(ROOT, "forge.py"),
                      "fmt", copy], ROOT, ENV_HOSTED)
            if not check(f"fmt runs on temp copy ({rel})",
                         rf.returncode == 0, rf.stderr.strip()):
                failures.append(f"fmt runs ({rel})")
                continue
            rf2 = run([sys.executable, os.path.join(ROOT, "forge.py"),
                       "fmt", "--check", copy], ROOT, ENV_HOSTED)
            if not check(f"fmt idempotent ({rel})", rf2.returncode == 0,
                         rf2.stderr.strip()):
                failures.append(f"fmt idempotent ({rel})")
        if not check(f"real file untouched ({rel})",
                     md5_of(p) == before, ""):
            failures.append(f"real file untouched ({rel})")
    # ASan: the demo runs clean (hosted emit).
    with tempfile.TemporaryDirectory() as td:
        c_path = os.path.join(td, "csv3.c")
        bin_path = os.path.join(td, "csv3_asan")
        r = run([sys.executable, os.path.join(ROOT, "forge.py"), "emit",
                 demo], ROOT, ENV_HOSTED)
        with open(c_path, "w") as f:
            f.write(r.stdout)
        cc = run(["cc", "-g", "-fsanitize=address", "-o", bin_path, c_path,
                  "-lssl", "-lcrypto", "-lm"], ROOT, ENV_HOSTED)
        if cc.returncode != 0:
            check("ASan build", False, f"(cc err={cc.stderr[:300]!r})")
            failures.append("ASan build")
        else:
            r = run([bin_path], ROOT, ENV_HOSTED)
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
    total = 3 + 2 * len(OK_CASES) + 4 + 2
    print(f"ALL PASS ({total} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
