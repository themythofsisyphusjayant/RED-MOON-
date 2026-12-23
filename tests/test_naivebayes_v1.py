"""Roadmap #92 (sklearn-lite): naive Bayes classifier v1
(tests/test_naivebayes_v1.py). Pure Qasida in
forge_lang/stdlib/naivebayes.fg: multinomial naive Bayes
with Laplace smoothing in log space, flat feature arrays.
v1 limits: integer word ids only, no text tokenising, no
per-class priors other than the training frequencies.
All expected values were hand-computed before the first Qasida run; the demo
output was cross-checked against the independent Python replica in
~/workspace/blackmoon-iso/daily-20261203/replica_libs.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "naivebayes.fg";\n'

DEMO_EXPECTED = '1\n0\n0\n1\n-2.60269\n-5.0876\n-2.60269\n-5.0876\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('spam words predict spam', 'import "naivebayes.fg";\nfn main() {\n  let m = nb_train([0, 1, 0, 1, 1, 2, 3, 2, 3, 3], [2, 3, 2, 3], [1, 1, 0, 0], 4, 2);\n  println(nb_predict(m, [0, 1]));\n}\n', '1\n'), ('ham words predict ham', 'import "naivebayes.fg";\nfn main() {\n  let m = nb_train([0, 1, 0, 1, 1, 2, 3, 2, 3, 3], [2, 3, 2, 3], [1, 1, 0, 0], 4, 2);\n  println(nb_predict(m, [2, 3]));\n}\n', '0\n'), ('a single unseen word still classifies', 'import "naivebayes.fg";\nfn main() {\n  let m = nb_train([0, 1, 0, 1, 1, 2, 3, 2, 3, 3], [2, 3, 2, 3], [1, 1, 0, 0], 4, 2);\n  println(nb_predict(m, [3]));\n}\n', '0\n'), ('log-probs match hand computation', 'import "naivebayes.fg";\nfn main() {\n  let m = nb_train([0, 1, 0, 1, 1, 2, 3, 2, 3, 3], [2, 3, 2, 3], [1, 1, 0, 0], 4, 2);\n  println(nb_class_logprob(m, [0, 1], 1));\n  println(nb_class_logprob(m, [0, 1], 0));\n}\n', '-2.60269\n-5.0876\n'), ('three-class model', 'import "naivebayes.fg";\nfn main() {\n  let m = nb_train([0, 1, 2], [1, 1, 1], [0, 1, 2], 3, 3);\n  println(nb_predict(m, [0]));\n  println(nb_predict(m, [1]));\n  println(nb_predict(m, [2]));\n}\n', '0\n1\n2\n')]

# The naivebayes API reports some errors by fail().
FAIL_CASES = [('train with a label out of range fails', 'import "naivebayes.fg";\nfn main() {\n  let m = nb_train([0], [1], [2], 4, 2);\n  println(nb_predict(m, [0]));\n}\n'), ('train with a word out of range fails', 'import "naivebayes.fg";\nfn main() {\n  let m = nb_train([4], [1], [0], 4, 2);\n  println(nb_predict(m, [0]));\n}\n'), ('logprob with a class out of range fails', 'import "naivebayes.fg";\nfn main() {\n  let m = nb_train([0, 1, 0, 1, 1, 2, 3, 2, 3, 3], [2, 3, 2, 3], [1, 1, 0, 0], 4, 2);\n  println(nb_class_logprob(m, [0], 5));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "naivebayes_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"naivebayes demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"naivebayes demo ({mode})")
    if not check("naivebayes demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("naivebayes demo parity")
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
    for rel in ("forge_lang/stdlib/naivebayes.fg", "examples/naivebayes_demo.fg"):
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
        c_path = os.path.join(td, "naivebayes.c")
        bin_path = os.path.join(td, "naivebayes_asan")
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
    total = 24
    print(f"ALL PASS ({total} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
