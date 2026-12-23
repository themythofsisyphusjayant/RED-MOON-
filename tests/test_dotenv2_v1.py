"""Top-500 #60 extension: dotenv $VAR / ${VAR} expansion v1
(tests/test_dotenv2_v1.py).
dotenv2_expand expands $VAR and ${VAR} against parallel keys/vals
lookup tables; unknown variables expand to "", $$ is a literal "$",
a trailing bare $ and $ before a non-identifier character are left
as-is. dotenv2_parse_line parses one KEY=VALUE line (comments,
blanks and lines without '=' give []); dotenv2_lookup returns ""
for a missing key. Self-contained: does not import dotenv.fg.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

ENV = dict(os.environ, QASIDA_COMPILER="python")

IMP = 'import "dotenv2.fg";\n'
SETUP = (IMP + 'fn main() {\n'
         '  let keys: [str] = ["NAME", "HOME", "PORT"];\n'
         '  let vals: [str] = ["jayant", "/home/jayant", "8080"];\n')

DEMO_EXPECTED = ("hello jayant, home is /home/jayant\n"
                 "port 8080, missing  here\n"
                 "cost $5\n"
                 "GREETING=hi there\n"
                 "8080\n\n")

# (name, program, expected stdout) — must run clean.
# Every expected value was hand-computed with plain Python
# (a reference model of the spec) before the first Qasida run.
OK_CASES = [
    ("$VAR and ${VAR} mixed in one string",
     SETUP +      "  println(dotenv2_expand(\"a $NAME b ${HOME} c $PORT d\", keys, vals));\n}\n",
     "a jayant b /home/jayant c 8080 d\n"),
    ("unknown variables expand to empty",
     SETUP +      "  println(dotenv2_expand(\"x $NOPE y ${ALSO_NO} z\", keys, vals));\n}\n",
     "x  y  z\n"),
    ("$$ is a literal dollar, even before a name",
     SETUP +      "  println(dotenv2_expand(\"$$ and $$$NAME and $$${HOME}\", keys, vals));\n}\n",
     "$ and $jayant and $/home/jayant\n"),
    ("trailing $ and $ before a non-identifier are left as-is",
     SETUP +      "  println(dotenv2_expand(\"end$ and $-dash $.dot $9num $\", keys, vals));\n}\n",
     "end$ and $-dash $.dot $9num $\n"),
    ("expand_file over several lines",
     SETUP +      "  let lines: [str] = [\"hi $NAME\", \"port=${PORT}\", \"plain\", \"$NOPE\"];\n"
     "  let out: [str] = dotenv2_expand_file(lines, keys, vals);\n"
     "  println(out[0]);\n"
     "  println(out[1]);\n"
     "  println(out[2]);\n"
     "  println(out[3]);\n}\n",
     "hi jayant\nport=8080\nplain\n\n"),
    ("parse plain line and '=' kept inside the value",
     IMP + "fn main() {\n"
     "  let a: [str] = dotenv2_parse_line(\"KEY=va=l=ue\");\n"
     "  println(a[0]);\n"
     "  println(a[1]);\n"
     "  let b: [str] = dotenv2_parse_line(\"  SPACED = padded  \");\n"
     "  println(b[0]);\n"
     "  println(b[1]);\n}\n",
     "KEY\nva=l=ue\nSPACED\npadded\n"),
    ("parse strips surrounding single and double quotes",
     IMP + "fn main() {\n"
     "  let a: [str] = dotenv2_parse_line(\"A=\\\"hello world\\\"\");\n"
     "  println(a[0]);\n"
     "  println(a[1]);\n"
     "  let b: [str] = dotenv2_parse_line(\"B='single'\");\n"
     "  println(b[0]);\n"
     "  println(b[1]);\n"
     "  let c: [str] = dotenv2_parse_line(\"C=\\\"a=b\\\"\");\n"
     "  println(c[0]);\n"
     "  println(c[1]);\n}\n",
     "A\nhello world\nB\nsingle\nC\na=b\n"),
    ("parse comment, blank and no-'=' lines give empty",
     IMP + "fn main() {\n"
     "  println(len(dotenv2_parse_line(\"# comment\")));\n"
     "  println(len(dotenv2_parse_line(\"   \")));\n"
     "  println(len(dotenv2_parse_line(\"NOEQUALS\")));\n}\n",
     "0\n0\n0\n"),
    ("lookup hit, miss and empty table",
     SETUP +      "  println(dotenv2_lookup(keys, vals, \"HOME\"));\n"
     "  println(dotenv2_lookup(keys, vals, \"NOPE\"));\n"
     "  let ek: [str] = [];\n"
     "  let ev: [str] = [];\n"
     "  println(dotenv2_lookup(ek, ev, \"X\"));\n}\n",
     "/home/jayant\n\n\n"),
    ("empty text and text without dollars pass through",
     SETUP +      "  println(dotenv2_expand(\"\", keys, vals));\n"
     "  println(dotenv2_expand(\"no vars here\", keys, vals));\n}\n",
     "\nno vars here\n"),
    ("adjacent vars, empty ${} and unclosed ${",
     SETUP +      "  println(dotenv2_expand(\"$NAME$PORT\", keys, vals));\n"
     "  println(dotenv2_expand(\"${NAME}suffix\", keys, vals));\n"
     "  println(dotenv2_expand(\"${}\", keys, vals));\n"
     "  println(dotenv2_expand(\"${UNCLOSED\", keys, vals));\n}\n",
     "jayant8080\njayantsuffix\n\n${UNCLOSED\n"),
]


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=ENV, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "dotenv2_demo.fg")
    r = run([sys.executable, os.path.join(ROOT, "forge.py"), "run", demo],
            ROOT)
    if not check("dotenv2 demo", r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                 f"(rc={r.returncode} out={r.stdout!r} err={r.stderr[:200]!r})"):
        failures.append("dotenv2 demo")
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
    for rel in ("forge_lang/stdlib/dotenv2.fg", "examples/dotenv2_demo.fg"):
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
        c_path = os.path.join(td, "dotenv2.c")
        bin_path = os.path.join(td, "dotenv2_asan")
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
