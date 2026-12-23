"""Top-500 roadmap item 11 extension: polyroots (tests/test_polyroots_v1.py).
Bisection + Newton root finding, derivative, sign-change counting and the
closed-form quadratic solver in forge_lang/stdlib/polyroots.fg.
Every expected value was hand-computed with a plain-Python reference
implementation before the first Qasida run (sqrt(2) = 1.41421356...,
x^2-5x+6 roots 2 and 3, x^3-2x sign-change counts 3 for both n=8 and n=5,
bisect with max_iter=1 on [1,2] returns 1.25 (one step: mid 1.5,
f(1.5)=+0.25, bracket becomes [1, 1.5], return (1+1.5)/2).

NOTE on fmt: `forge.py fmt` strips ALL `//` comments, so it must never run
on the real files. The fmt checks below run fmt only on TEMP COPIES and
verify the second fmt is a no-op (idempotent) and the formatted demo still
prints the same stdout.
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
ENV_HOSTED.pop("QASIDA_COMPILER", None)
ENV_PY = dict(os.environ, QASIDA_COMPILER="python")

IMP = 'import "polyroots.fg";\n'

DEMO_EXPECTED = ("bisect sqrt2:\n1.41421\nnewton sqrt2:\n1.41421\n"
                 "quadratic x^2-5x+6:\n2\n2\n3\n"
                 "quadratic x^2+1 roots:\n0\n"
                 "sign changes x^3-2x:\n3\n"
                 "deriv [1,2,3]:\n2\n6\n"
                 "bisect no bracket ok:\nfalse\n"
                 "bisect no bracket value:\n2\n")

# (name, program, expected stdout) — must run clean under BOTH compilers.
OK_CASES = [
    ("bisect sqrt2, bisect_ok, max_iter=1 returns 1.25",
     IMP + "fn main() {\n"
     "  println(pr_bisect([-2.0, 0.0, 1.0], 1.0, 2.0, 0.000000001, 100));\n"
     "  println(pr_bisect_ok([-2.0, 0.0, 1.0], 1.0, 2.0));\n"
     "  println(pr_bisect([-2.0, 0.0, 1.0], 1.0, 2.0, 0.000000001, 1));\n}\n",
     "1.41421\ntrue\n1.25\n"),
    ("newton sqrt2, zero-derivative guard, max_iter=0",
     IMP + "fn main() {\n"
     "  println(pr_newton([-2.0, 0.0, 1.0], 1.0, 0.000000001, 100));\n"
     "  println(pr_newton_ok([-2.0, 0.0, 1.0], pr_newton([-2.0, 0.0, 1.0], 1.0, 0.000000001, 100), 0.000000001));\n"
     "  println(pr_newton([-2.0, 0.0, 1.0], 0.0, 0.000000001, 100));\n"
     "  println(pr_newton_ok([-2.0, 0.0, 1.0], 0.0, 0.000000001));\n"
     "  println(pr_newton([-2.0, 0.0, 1.0], 1.0, 0.000000001, 0));\n}\n",
     "1.41421\ntrue\n0\nfalse\n1\n"),
    ("quadratic: two roots, none, linear fallback, degenerate, double root",
     IMP + "fn main() {\n"
     "  let r1: [float] = pr_solve_quadratic(1.0, -5.0, 6.0);\n"
     "  println(len(r1));\n"
     "  println(r1[0]);\n"
     "  println(r1[1]);\n"
     "  let r2: [float] = pr_solve_quadratic(1.0, 0.0, 1.0);\n"
     "  println(len(r2));\n"
     "  let r3: [float] = pr_solve_quadratic(0.0, 2.0, -4.0);\n"
     "  println(len(r3));\n"
     "  println(r3[0]);\n"
     "  let r4: [float] = pr_solve_quadratic(0.0, 0.0, 5.0);\n"
     "  println(len(r4));\n"
     "  let r5: [float] = pr_solve_quadratic(1.0, -2.0, 1.0);\n"
     "  println(len(r5));\n"
     "  println(r5[0]);\n}\n",
     "2\n2\n3\n0\n1\n2\n0\n1\n1\n"),
    ("deriv: quadratic, constant, x^2",
     IMP + "fn main() {\n"
     "  let d1: [float] = pr_deriv([1.0, 2.0, 3.0]);\n"
     "  println(len(d1));\n"
     "  println(d1[0]);\n"
     "  println(d1[1]);\n"
     "  let d2: [float] = pr_deriv([5.0]);\n"
     "  println(len(d2));\n"
     "  let d3: [float] = pr_deriv([0.0, 0.0, 1.0]);\n"
     "  println(len(d3));\n"
     "  println(d3[0]);\n"
     "  println(d3[1]);\n}\n",
     "2\n2\n6\n0\n2\n0\n2\n"),
    ("sign changes: n=8, n=5 (exact zero), x^2-2, constant, n=1",
     IMP + "fn main() {\n"
     "  println(pr_count_sign_changes([0.0, -2.0, 0.0, 1.0], -2.0, 2.0, 8));\n"
     "  println(pr_count_sign_changes([0.0, -2.0, 0.0, 1.0], -2.0, 2.0, 5));\n"
     "  println(pr_count_sign_changes([-2.0, 0.0, 1.0], 0.0, 2.0, 3));\n"
     "  println(pr_count_sign_changes([1.0], -1.0, 1.0, 5));\n"
     "  println(pr_count_sign_changes([0.0, -2.0, 0.0, 1.0], -2.0, 2.0, 1));\n}\n",
     "3\n3\n1\n0\n0\n"),
    ("bisect_ok: endpoint root, no bracket returns lo",
     IMP + "fn main() {\n"
     "  println(pr_bisect_ok([0.0, 1.0], 0.0, 1.0));\n"
     "  println(pr_bisect([0.0, 1.0], 0.0, 1.0, 0.000000001, 100));\n"
     "  println(pr_bisect_ok([-2.0, 0.0, 1.0], 2.0, 3.0));\n"
     "  println(pr_bisect([-2.0, 0.0, 1.0], 2.0, 3.0, 0.000000001, 100));\n}\n",
     "true\n0\nfalse\n2\n"),
    ("bisect + newton on cubic x^3-2x, newton_ok on result",
     IMP + "fn main() {\n"
     "  println(pr_bisect([0.0, -2.0, 0.0, 1.0], 1.0, 2.0, 0.000000001, 100));\n"
     "  let xn: float = pr_newton([0.0, -2.0, 0.0, 1.0], 2.0, 0.000000001, 100);\n"
     "  println(xn);\n"
     "  println(pr_newton_ok([0.0, -2.0, 0.0, 1.0], xn, 0.000000001));\n}\n",
     "1.41421\n1.41421\ntrue\n"),
    ("quadratic with negative a sorts ascending; 2x^2-8",
     IMP + "fn main() {\n"
     "  let r: [float] = pr_solve_quadratic(-1.0, 5.0, -6.0);\n"
     "  println(len(r));\n"
     "  println(r[0]);\n"
     "  println(r[1]);\n"
     "  let r2: [float] = pr_solve_quadratic(2.0, 0.0, -8.0);\n"
     "  println(len(r2));\n"
     "  println(r2[0]);\n"
     "  println(r2[1]);\n}\n",
     "2\n2\n3\n2\n-2\n2\n"),
]


def run(args, cwd, env):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=env, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "polyroots_demo.fg")
    outs = {}
    for label, env in (("hosted", ENV_HOSTED), ("python", ENV_PY)):
        r = run([sys.executable, os.path.join(ROOT, "forge.py"), "run",
                 demo], ROOT, env)
        outs[label] = r.stdout
        if not check(f"polyroots demo ({label})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"polyroots demo ({label})")
    if not check("demo byte-identical across compilers",
                 outs["hosted"] == outs["python"] and
                 hashlib.md5(outs["hosted"].encode()).hexdigest() ==
                 hashlib.md5(outs["python"].encode()).hexdigest(),
                 f"(hosted md5={hashlib.md5(outs['hosted'].encode()).hexdigest()} "
                 f"python md5={hashlib.md5(outs['python'].encode()).hexdigest()})"):
        failures.append("demo byte-identical across compilers")
    for name, prog, expected in OK_CASES:
        with tempfile.NamedTemporaryFile("w", suffix=".fg", delete=False,
                                        dir=ROOT) as f:
            f.write(prog)
            path = f.name
        try:
            for label, env in (("hosted", ENV_HOSTED),
                               ("python", ENV_PY)):
                r = run([sys.executable, os.path.join(ROOT, "forge.py"),
                         "run", path], ROOT, env)
                ok = r.returncode == 0 and r.stdout == expected
                if not check(f"{name} ({label})", ok,
                             f"(rc={r.returncode} out={r.stdout!r} "
                             f"err={r.stderr[:200]!r})"):
                    failures.append(f"{name} ({label})")
        finally:
            os.unlink(path)
    # fmt idempotent — on TEMP COPIES only; fmt strips // comments, so the
    # real files must never be formatted in place.
    with tempfile.TemporaryDirectory() as td:
        for rel in ("forge_lang/stdlib/polyroots.fg",
                    "examples/polyroots_demo.fg"):
            src = os.path.join(ROOT, rel)
            tmp = os.path.join(td, os.path.basename(rel))
            shutil.copy(src, tmp)
            rf = run([sys.executable, os.path.join(ROOT, "forge.py"),
                      "fmt", tmp], ROOT, ENV_HOSTED)
            if not check(f"fmt runs (copy of {rel})", rf.returncode == 0,
                         rf.stderr.strip()):
                failures.append(f"fmt runs (copy of {rel})")
                continue
            with open(tmp, "rb") as tf:
                h1 = hashlib.md5(tf.read()).hexdigest()
            rf2 = run([sys.executable, os.path.join(ROOT, "forge.py"),
                       "fmt", tmp], ROOT, ENV_HOSTED)
            with open(tmp, "rb") as tf:
                h2 = hashlib.md5(tf.read()).hexdigest()
            if not check(f"fmt idempotent (copy of {rel})",
                         rf2.returncode == 0 and h1 == h2,
                         f"(md5 {h1} -> {h2})"):
                failures.append(f"fmt idempotent (copy of {rel})")
            if rel.endswith("polyroots_demo.fg"):
                r = run([sys.executable, os.path.join(ROOT, "forge.py"),
                         "run", tmp], ROOT, ENV_HOSTED)
                if not check("fmt'd demo prints same stdout",
                             r.returncode == 0 and
                             r.stdout == DEMO_EXPECTED,
                             f"(rc={r.returncode} out={r.stdout!r})"):
                    failures.append("fmt'd demo prints same stdout")
    # ASan: the demo runs clean.
    with tempfile.TemporaryDirectory() as td:
        c_path = os.path.join(td, "polyroots.c")
        bin_path = os.path.join(td, "polyroots_asan")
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
            ok = (r.returncode == 0 and r.stdout == DEMO_EXPECTED and
                  "AddressSanitizer" not in r.stderr)
            if not check("ASan run clean", ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:300]!r})"):
                failures.append("ASan run")
    if failures:
        print(f"FAILURES: {len(failures)}: {failures}")
        return 1
    print(f"ALL PASS ({2 + 1 + 2 * len(OK_CASES) + 5 + 1} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
