"""Top-500 #150 extension: template engine v3 (tests/test_template3_v1.py).
{{#if}}...{{else}}...{{/if}}, nested {{#if}} blocks, and dotted
paths {{user.name}} in forge_lang/stdlib/template3.fg, pure .fg on
top of template2.fg. Every expected value was hand-traced from
the matching/branching logic before the first Qasida run.
Missing keys stay literal (template.fg behaviour); an unclosed
{{#if}} is left literal; {{#each}} is NOT handled by t3_render.
Each case runs under BOTH compilers (hosted default and
QASIDA_COMPILER=python) and must match exactly under both.
"""

import hashlib
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

ENV_PY = dict(os.environ, QASIDA_COMPILER="python")
ENV_HOST = dict(os.environ)
ENV_HOST.pop("QASIDA_COMPILER", None)

IMP = 'import "template3.fg";\n'

DEMO_EXPECTED = ("Hello Ada!\nVisible\nYes\nNo\nNo\nAbC\n\nAda is 36\n"
                 "on\noff\nHi {{missing}}!\nN\n"
                 "&lt;a &amp; &quot;b&quot;&gt;\nABC\n")

# (name, program, expected stdout) — must run clean under both compilers.
OK_CASES = [
    ("plain + dotted substitution",
     IMP + "fn main() {\n"
     "  println(t3_render(\"{{user.name}} is {{user.age}}\", "
     "[\"user.name\", \"user.age\"], [\"Ada\", \"36\"]));\n"
     "  println(t3_render(\"Hi {{name}}!\", [\"name\"], [\"Bo\"]));\n}\n",
     "Ada is 36\nHi Bo!\n"),
    ("if/else true, false, missing key",
     IMP + "fn main() {\n"
     "  println(t3_render(\"{{#if show}}Yes{{else}}No{{/if}}\", "
     "[\"show\"], [\"true\"]));\n"
     "  println(t3_render(\"{{#if show}}Yes{{else}}No{{/if}}\", "
     "[\"show\"], [\"false\"]));\n"
     "  println(t3_render(\"{{#if show}}Yes{{else}}No{{/if}}\", [], []));\n}\n",
     "Yes\nNo\nNo\n"),
    ("empty and false values take the else branch",
     IMP + "fn main() {\n"
     "  println(t3_render(\"{{#if x}}Y{{else}}N{{/if}}\", [\"x\"], [\"\"]));\n"
     "  println(t3_render(\"{{#if x}}Y{{else}}N{{/if}}\", [\"x\"], [\"false\"]));\n"
     "  println(t3_render(\"{{#if x}}Y{{else}}N{{/if}}\", [\"x\"], [\"0\"]));\n}\n",
     "N\nN\nY\n"),
    ("nested if: outer true, inner true and inner false",
     IMP + "fn main() {\n"
     "  println(t3_render(\"{{#if a}}A{{#if b}}B{{else}}b{{/if}}C{{/if}}\", "
     "[\"a\", \"b\"], [\"true\", \"true\"]));\n"
     "  println(t3_render(\"{{#if a}}A{{#if b}}B{{else}}b{{/if}}C{{/if}}\", "
     "[\"a\", \"b\"], [\"true\", \"false\"]));\n"
     "  println(t3_render(\"{{#if a}}A{{#if b}}B{{/if}}C{{/if}}\", "
     "[\"a\", \"b\"], [\"true\", \"true\"]));\n}\n",
     "ABC\nAbC\nABC\n"),
    ("nested if: outer false skips the whole block",
     IMP + "fn main() {\n"
     "  println(\"[\" + t3_render(\"{{#if a}}A{{#if b}}B{{else}}b{{/if}}C{{/if}}\", "
     "[\"a\", \"b\"], [\"false\", \"true\"]) + \"]\");\n"
     "  println(\"[\" + t3_render(\"{{#if a}}A{{#if b}}B{{/if}}C{{/if}}\", "
     "[\"a\", \"b\"], [\"false\", \"false\"]) + \"]\");\n}\n",
     "[]\n[]\n"),
    ("dotted-path if condition",
     IMP + "fn main() {\n"
     "  println(t3_render(\"{{#if user.active}}on{{else}}off{{/if}}\", "
     "[\"user.active\"], [\"yes\"]));\n"
     "  println(t3_render(\"{{#if user.active}}on{{else}}off{{/if}}\", "
     "[\"user.active\"], [\"false\"]));\n"
     "  println(t3_render(\"{{#if user.active}}on{{else}}off{{/if}}\", [], []));\n}\n",
     "on\noff\noff\n"),
    ("missing key stays literal (template.fg behaviour)",
     IMP + "fn main() {\n"
     "  println(t3_render(\"Hi {{missing}}!\", [], []));\n"
     "  println(t3_render(\"{{a}} and {{b}}\", [\"a\"], [\"1\"]));\n}\n",
     "Hi {{missing}}!\n1 and {{b}}\n"),
    ("if without else, false renders nothing",
     IMP + "fn main() {\n"
     "  println(\"[\" + t3_render(\"{{#if show}}Visible{{/if}}\", "
     "[\"show\"], [\"false\"]) + \"]\");\n"
     "  println(\"[\" + t3_render(\"pre {{#if show}}mid{{/if}} post\", "
     "[\"show\"], [\"false\"]) + \"]\");\n}\n",
     "[]\n[pre  post]\n"),
    ("nested if inside the else branch",
     IMP + "fn main() {\n"
     "  println(t3_render(\"{{#if a}}X{{else}}Y{{#if b}}Z{{/if}}W{{/if}}\", "
     "[\"a\", \"b\"], [\"false\", \"true\"]));\n"
     "  println(t3_render(\"{{#if a}}X{{else}}Y{{#if b}}Z{{/if}}W{{/if}}\", "
     "[\"a\", \"b\"], [\"false\", \"false\"]));\n"
     "  println(t3_render(\"{{#if a}}X{{else}}Y{{#if b}}Z{{/if}}W{{/if}}\", "
     "[\"a\", \"b\"], [\"true\", \"true\"]));\n}\n",
     "YZW\nYW\nX\n"),
    ("multiple sequential ifs with surrounding text",
     IMP + "fn main() {\n"
     "  println(t3_render(\"A{{#if p}}1{{else}}0{{/if}}B{{#if q}}2{{else}}3{{/if}}C\", "
     "[\"p\", \"q\"], [\"true\", \"false\"]));\n"
     "  println(t3_render(\"A{{#if p}}1{{else}}0{{/if}}B{{#if q}}2{{else}}3{{/if}}C\", "
     "[\"p\", \"q\"], [\"false\", \"true\"]));\n}\n",
     "A1B3C\nA0B2C\n"),
    ("unclosed if is left literal",
     IMP + "fn main() {\n"
     "  println(t3_render(\"{{#if a}}X\", [\"a\"], [\"true\"]));\n}\n",
     "{{#if a}}X\n"),
    ("t2_escape still available via template3 import",
     IMP + "fn main() {\n"
     "  println(t2_escape(\"<a & \\\"b\\\">\"));\n"
     "  println(t2_escape(\"plain\"));\n}\n",
     "&lt;a &amp; &quot;b&quot;&gt;\nplain\n"),
]


def run(args, cwd, env):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=env, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def run_case(prog, env):
    with tempfile.NamedTemporaryFile("w", suffix=".fg", delete=False,
                                    dir=ROOT) as f:
        f.write(prog)
        path = f.name
    try:
        return run([sys.executable, os.path.join(ROOT, "forge.py"),
                    "run", path], ROOT, env)
    finally:
        os.unlink(path)


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "template3_demo.fg")
    outs = {}
    for label, env in (("hosted", ENV_HOST), ("python", ENV_PY)):
        r = run([sys.executable, os.path.join(ROOT, "forge.py"), "run",
                 demo], ROOT, env)
        outs[label] = r.stdout
        if not check(f"template3 demo ({label})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"template3 demo ({label})")
    if not check("demo byte-identical both compilers",
                 outs["hosted"] == outs["python"] and
                 hashlib.md5(outs["hosted"].encode()).hexdigest() ==
                 hashlib.md5(outs["python"].encode()).hexdigest()):
        failures.append("demo byte-identical both compilers")
    for name, prog, expected in OK_CASES:
        ok_all = True
        detail = ""
        for label, env in (("hosted", ENV_HOST), ("python", ENV_PY)):
            r = run_case(prog, env)
            if not (r.returncode == 0 and r.stdout == expected):
                ok_all = False
                detail = (f"({label} rc={r.returncode} out={r.stdout!r} "
                          f"err={r.stderr[:200]!r})")
                break
        if not check(name, ok_all, detail):
            failures.append(name)
    # fmt idempotent on both new files; fmt strips // comments, so
    # back up and restore byte-identical afterwards.
    for rel in ("forge_lang/stdlib/template3.fg",
                "examples/template3_demo.fg"):
        p = os.path.join(ROOT, rel)
        with open(p, "rb") as f:
            before = f.read()
        rf = run([sys.executable, os.path.join(ROOT, "forge.py"),
                  "fmt", p], ROOT, ENV_HOST)
        if not check(f"fmt runs ({rel})", rf.returncode == 0,
                     rf.stderr.strip()):
            failures.append(f"fmt runs ({rel})")
            with open(p, "wb") as f:
                f.write(before)
            continue
        rf2 = run([sys.executable, os.path.join(ROOT, "forge.py"),
                   "fmt", "--check", p], ROOT, ENV_HOST)
        with open(p, "wb") as f:
            f.write(before)
        with open(p, "rb") as f:
            restored = f.read() == before
        if not check(f"fmt idempotent + restore byte-identical ({rel})",
                     rf2.returncode == 0 and restored,
                     rf2.stderr.strip()):
            failures.append(f"fmt idempotent ({rel})")
    # ASan: the demo runs clean.
    with tempfile.TemporaryDirectory() as td:
        c_path = os.path.join(td, "template3.c")
        bin_path = os.path.join(td, "template3_asan")
        r = run([sys.executable, os.path.join(ROOT, "forge.py"), "emit",
                 demo], ROOT, ENV_HOST)
        with open(c_path, "w") as f:
            f.write(r.stdout)
        cc = run(["cc", "-g", "-fsanitize=address", "-o", bin_path, c_path,
                  "-lssl", "-lcrypto", "-lm"], ROOT, ENV_HOST)
        if cc.returncode != 0:
            check("ASan build", False, f"(cc err={cc.stderr[:300]!r})")
            failures.append("ASan build")
        else:
            r = run([bin_path], ROOT, ENV_HOST)
            ok = (r.returncode == 0 and r.stdout == DEMO_EXPECTED and
                  "AddressSanitizer" not in r.stderr)
            if not check("ASan run clean", ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:300]!r})"):
                failures.append("ASan run")
    if failures:
        print(f"FAILURES: {len(failures)}: {failures}")
        return 1
    print(f"ALL PASS ({3 + len(OK_CASES) + 4 + 1} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
