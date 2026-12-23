"""Top-500 #24: schema-validate v1 (tests/test_schemavalidate_v1.py).
Column/type checks for frames in forge_lang/stdlib/schemavalidate.fg:
a Schema holds parallel [str] arrays of field names and expected
types ("int"/"float"/"str"/"bool"/"enum"). schema_validate returns a
list of error strings (empty = valid); schema_validate_enum also
checks enum fields against an allowed list; schema_check_range and
schema_check_len return "" when the named field is in bounds.
Int/float spellings are checked character by character (optional
sign, digits, at most one dot for floats, at least one digit), so a
bad value is an error string, never a fail(). Runs under the Python
compiler only (QASIDA_COMPILER=python); the coordinator verifies
the hosted binary separately.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "schemavalidate.fg";\n'

SCHEMA = ('  let s: Schema = schema_new(["id", "age", "score", "active", "color"], '
          '["int", "int", "float", "bool", "enum"]);\n')

DEMO_EXPECTED = ("valid row errors:\n0\nbad int row errors:\n1\n"
                 "field 'age': 'thirty' is not an int\n"
                 "bad enum row errors:\n1\n"
                 "field 'color': 'purple' is not an allowed value\n"
                 "range check:\n"
                 "field 'score': '150' is out of range\n")

# (name, program, expected stdout) — must run clean.
# Every expected value was hand-computed from the error-string
# formats in schemavalidate.fg before the first Qasida run.
OK_CASES = [
    ("valid row passes schema_validate and schema_validate_enum",
     IMP + "fn main() {\n"
     + SCHEMA +
     '  let row: [str] = ["7", "30", "9.5", "true", "red"];\n'
     "  println(len(schema_validate(s, row)));\n"
     '  println(len(schema_validate_enum(s, row, ["red", "green", "blue"])));\n'
     "}\n",
     "0\n0\n"),
    ("one error per bad field kind",
     IMP + "fn main() {\n"
     + SCHEMA +
     '  let row: [str] = ["x", "abc", "1.2.3", "yes", "red"];\n'
     "  let e: [str] = schema_validate(s, row);\n"
     "  println(len(e));\n"
     "  println(e[0]);\n"
     "  println(e[1]);\n"
     "  println(e[2]);\n"
     "  println(e[3]);\n"
     "}\n",
     ("4\n"
     "field 'id': 'x' is not an int\n"
     "field 'age': 'abc' is not an int\n"
     "field 'score': '1.2.3' is not a float\n"
     "field 'active': 'yes' is not a bool\n")),
    ("wrong column count, short and long",
     IMP + "fn main() {\n"
     + SCHEMA +
     '  let few: [str] = ["1", "2"];\n'
     "  let e1: [str] = schema_validate(s, few);\n"
     "  println(e1[0]);\n"
     '  let many: [str] = ["1", "2", "3", "true", "red", "extra"];\n'
     "  let e2: [str] = schema_validate(s, many);\n"
     "  println(e2[0]);\n"
     "}\n",
     ("column count: got 2, expected 5\n"
     "column count: got 6, expected 5\n")),
    ("int and float edge spellings",
     IMP + "fn main() {\n"
     + SCHEMA +
     '  let a: [str] = ["007", "0", ".5", "true", "blue"];\n'
     '  let c: [str] = ["1", "2", "3.", "true", "red"];\n'
     '  let b: [str] = ["", "1", "2.5", "true", "red"];\n'
     "  println(len(schema_validate(s, a)));\n"
     "  println(len(schema_validate(s, c)));\n"
     "  let eb: [str] = schema_validate(s, b);\n"
     "  println(len(eb));\n"
     "  println(eb[0]);\n"
     "}\n",
     "0\n0\n1\nfield 'id': '' is not an int\n"),
    ("enum allowed values pass, other spellings fail",
     IMP + "fn main() {\n"
     + SCHEMA +
     '  let a: [str] = ["1", "2", "3.5", "true", "green"];\n'
     '  let b: [str] = ["1", "2", "3.5", "true", "Purple"];\n'
     '  println(len(schema_validate_enum(s, a, ["red", "green", "blue"])));\n'
     '  let eb: [str] = schema_validate_enum(s, b, ["red", "green", "blue"]);\n'
     "  println(len(eb));\n"
     "  println(eb[0]);\n"
     "}\n",
     "0\n1\nfield 'color': 'Purple' is not an allowed value\n"),
    ("range boundaries are inclusive",
     IMP + "fn main() {\n"
     + SCHEMA +
     '  println(schema_check_range(s, ["1", "2", "0", "true", "red"], "score", 0.0, 100.0));\n'
     '  println(schema_check_range(s, ["1", "2", "100", "true", "red"], "score", 0.0, 100.0));\n'
     '  println(schema_check_range(s, ["1", "2", "100.01", "true", "red"], "score", 0.0, 100.0));\n'
     '  println(schema_check_range(s, ["1", "2", "-0.5", "true", "red"], "score", 0.0, 100.0));\n'
     "}\n",
     ("\n\nfield 'score': '100.01' is out of range\n"
     "field 'score': '-0.5' is out of range\n")),
    ("range on non-numeric value and unknown field",
     IMP + "fn main() {\n"
     + SCHEMA +
     '  println(schema_check_range(s, ["1", "2", "abc", "true", "red"], "score", 0.0, 100.0));\n'
     '  println(schema_check_range(s, ["1", "2", "3", "true", "red"], "nope", 0.0, 100.0));\n'
     "}\n",
     ("field 'score': 'abc' is not a number\n"
     "field 'nope' is not in the schema\n")),
    ("len boundaries are inclusive",
     IMP + "fn main() {\n"
     '  let s2: Schema = schema_new(["name"], ["str"]);\n'
     '  println(schema_check_len(s2, ["abc"], "name", 1, 5));\n'
     '  println(schema_check_len(s2, ["abcdef"], "name", 1, 5));\n'
     '  println(schema_check_len(s2, [""], "name", 1, 5));\n'
     '  println(schema_check_len(s2, ["abcde"], "name", 1, 5));\n'
     "}\n",
     ("\nfield 'name': length 6 is out of range [1, 5]\n"
     "field 'name': length 0 is out of range [1, 5]\n\n")),
    ("len on unknown field and short row",
     IMP + "fn main() {\n"
     '  let s2: Schema = schema_new(["name"], ["str"]);\n'
     '  println(schema_check_len(s2, ["abc"], "nope", 1, 5));\n'
     "  let empty: [str] = [];\n"
     '  println(schema_check_len(s2, empty, "name", 1, 5));\n'
     "}\n",
     ("field 'nope' is not in the schema\n"
     "field 'name' is missing from the row\n")),
    ("unknown type errors, str fields always pass",
     IMP + "fn main() {\n"
     '  let sa: Schema = schema_new(["when"], ["date"]);\n'
     '  let ea: [str] = schema_validate(sa, ["2026-01-01"]);\n'
     "  println(len(ea));\n"
     "  println(ea[0]);\n"
     '  let sb: Schema = schema_new(["note"], ["str"]);\n'
     '  println(len(schema_validate(sb, ["anything at all!"])));\n'
     '  println(len(schema_validate(sb, [""])));\n'
     "}\n",
     "1\nfield 'when': unknown type 'date'\n0\n0\n"),
    ("bool accepts only true and false",
     IMP + "fn main() {\n"
     + SCHEMA +
     '  let a: [str] = ["1", "2", "3.0", "True", "red"];\n'
     '  let b: [str] = ["1", "2", "3.0", "1", "red"];\n'
     "  let ea: [str] = schema_validate(s, a);\n"
     "  let eb: [str] = schema_validate(s, b);\n"
     "  println(ea[0]);\n"
     "  println(eb[0]);\n"
     "}\n",
     ("field 'active': 'True' is not a bool\n"
     "field 'active': '1' is not a bool\n")),
]

# (name, program) — must fail with a nonzero exit.
FAIL_CASES = [
    ("schema_new with mismatched names/types fails",
     IMP + "fn main() {\n"
     '  let s: Schema = schema_new(["a"], ["int", "str"]);\n'
     "  println(len(s.names));\n"
     "}\n"),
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
    demo = os.path.join(ROOT, "examples", "schemavalidate_demo.fg")
    r = run([sys.executable, os.path.join(ROOT, "forge.py"), "run", demo],
            ROOT)
    if not check("schemavalidate demo",
                 r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                 f"(rc={r.returncode} out={r.stdout!r} err={r.stderr[:200]!r})"):
        failures.append("schemavalidate demo")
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
    for name, prog in FAIL_CASES:
        with tempfile.NamedTemporaryFile("w", suffix=".fg", delete=False,
                                        dir=ROOT) as f:
            f.write(prog)
            path = f.name
        try:
            r = run([sys.executable, os.path.join(ROOT, "forge.py"),
                     "run", path], ROOT)
            ok = r.returncode != 0
            if not check(name, ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:200]!r})"):
                failures.append(name)
        finally:
            os.unlink(path)
    # fmt idempotent on both new files.
    for rel in ("forge_lang/stdlib/schemavalidate.fg",
                "examples/schemavalidate_demo.fg"):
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
        c_path = os.path.join(td, "schemavalidate.c")
        bin_path = os.path.join(td, "schemavalidate_asan")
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
    print(f"ALL PASS ({1 + len(OK_CASES) + len(FAIL_CASES) + 4 + 1} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
