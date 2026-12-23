"""Top-500 #55: shell-utils v1 (tests/test_shellutils_v1.py).
POSIX quoting, joining and splitting plus exit-code text in
forge_lang/stdlib/shellutils.fg, and sh_run over the run_command
builtin (forge_run_command: system(), returns the exit status).
sh_quote wraps in '...' and replaces each embedded ' with '\'',
the standard close-quote-escaped-quote-reopen sequence.
sh_split honours single- and double-quoted segments; an
unmatched quote yields the rest as one token (v1 rule).
No backslash-escape handling in v1.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

ENV = dict(os.environ, QASIDA_COMPILER="python")

IMP = 'import "shellutils.fg";\n'

DEMO_EXPECTED = ("'hello world'\n'it'\\''s'\n''\n'echo' 'a b' 'c'\n\n"
                 "'echo' 'a b' 'c'\nok\nerror\nnot found\nunknown\n0\n")

# (name, program, expected stdout) — must run clean.
# Every expected value was hand-computed with a plain-Python
# reference implementation before the first Qasida run.
OK_CASES = [
    ("quote plain word and empty string",
     IMP + "fn main() {\n"
     "  println(sh_quote(\"noquote\"));\n"
     "  println(sh_quote(\"\"));\n}\n",
     "'noquote'\n''\n"),
    ("quote embedded single quotes",
     IMP + "fn main() {\n"
     "  println(sh_quote(\"it's\"));\n"
     "  println(sh_quote(\"a'b'c\"));\n"
     "  println(sh_quote(\"'\"));\n}\n",
     "'it'\\''s'\n'a'\\''b'\\''c'\n''\\'''\n"),
    ("join one arg, an empty arg, and an empty list",
     IMP + "fn main() {\n"
     "  println(sh_join([\"x\"]));\n"
     "  println(sh_join([\"\", \"a\"]));\n"
     "  let e: [str] = [];\n"
     "  println(sh_join(e));\n}\n",
     "'x'\n'' 'a'\n\n"),
    ("split a double-quoted segment",
     IMP + "fn main() {\n"
     "  println(sh_join(sh_split(\"echo \\\"a b\\\" c\")));\n"
     "  println(len(sh_split(\"echo \\\"a b\\\" c\")));\n}\n",
     "'echo' 'a b' 'c'\n3\n"),
    ("split multiple spaces and a tab",
     IMP + "fn main() {\n"
     "  println(sh_join(sh_split(\"a   b\\tc\")));\n"
     "  println(len(sh_split(\"a   b\\tc\")));\n}\n",
     "'a' 'b' 'c'\n3\n"),
    ("split a single-quoted segment",
     IMP + "fn main() {\n"
     "  println(sh_join(sh_split(\"'x y' z\")));\n"
     "  println(len(sh_split(\"'x y' z\")));\n}\n",
     "'x y' 'z'\n2\n"),
    ("split unmatched quote yields the rest as one token",
     IMP + "fn main() {\n"
     "  println(sh_join(sh_split(\"a \\\"unclosed\")));\n"
     "  println(len(sh_split(\"a \\\"unclosed\")));\n"
     "  println(sh_join(sh_split(\"a 'unclosed\")));\n"
     "  println(len(sh_split(\"a 'unclosed\")));\n}\n",
     "'a' 'unclosed'\n2\n'a' 'unclosed'\n2\n"),
    ("split empty and blank lines give no tokens",
     IMP + "fn main() {\n"
     "  println(len(sh_split(\"\")));\n"
     "  println(len(sh_split(\"   \")));\n"
     "  println(sh_join(sh_split(\"\")));\n}\n",
     "0\n0\n\n"),
    ("split quotes inside a token concatenate",
     IMP + "fn main() {\n"
     "  println(sh_join(sh_split(\"a'b c'd\")));\n"
     "  println(len(sh_split(\"a'b c'd\")));\n"
     "  println(sh_join(sh_split(\"\\\"a\\\"b\")));\n}\n",
     "'ab cd'\n1\n'ab'\n"),
    ("split an empty quoted token gives one empty token",
     IMP + "fn main() {\n"
     "  println(len(sh_split(\"''\")));\n"
     "  println(sh_join(sh_split(\"''\")));\n}\n",
     "1\n''\n"),
    ("exit text mapping",
     IMP + "fn main() {\n"
     "  println(sh_exit_text(0));\n"
     "  println(sh_exit_text(1));\n"
     "  println(sh_exit_text(2));\n"
     "  println(sh_exit_text(127));\n"
     "  println(sh_exit_text(255));\n"
     "  println(sh_exit_text(0 - 1));\n}\n",
     "ok\nerror\nunknown\nnot found\nunknown\nunknown\n"),
    ("sh_run true is 0, false is 1",
     IMP + "fn main() {\n"
     "  println(sh_run(\"true\"));\n"
     "  println(sh_run(\"false\"));\n}\n",
     "0\n1\n"),
]


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=ENV, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "shellutils_demo.fg")
    r = run([sys.executable, os.path.join(ROOT, "forge.py"), "run", demo],
            ROOT)
    if not check("shellutils demo",
                 r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                 f"(rc={r.returncode} out={r.stdout!r} err={r.stderr[:200]!r})"):
        failures.append("shellutils demo")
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
    for rel in ("forge_lang/stdlib/shellutils.fg",
                "examples/shellutils_demo.fg"):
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
        c_path = os.path.join(td, "shellutils.c")
        bin_path = os.path.join(td, "shellutils_asan")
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
