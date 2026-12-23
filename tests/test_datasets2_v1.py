"""Top-500 #23 extension: tiny built-in tabular datasets v1
(tests/test_datasets2_v1.py).
forge_lang/stdlib/datasets2.fg holds TabData (rows of features,
integer labels, feature names) plus iris_lite(): the standard
Iris measurements, first 4 rows of each class (setosa,
versicolor, virginica), 12 rows x 4 features, labels 0/1/2.
Means are checked as printed values (Qasida prints floats with
%.6g), plus one exact float-equality check: the train split's
petal-width mean is exactly 1.0 in float64. Every expected value
was hand-computed with plain Python before the first Qasida run.
Empty TabData: rows 0, cols 0, empty column, mean 0.0, counts
all zero, splits empty.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "datasets2.fg";\n'

DEMO_EXPECTED = ("rows: 12\ncols: 4\nsepal length mean:\n5.88333\n"
                 "label counts: 4 4 4\ntrain rows: 9\nrest rows: 3\n")

# (name, program, expected stdout) — must run clean.
OK_CASES = [
    ("shape, names, first and last rows",
     IMP + "fn main() {\n"
     "  let d: TabData = iris_lite();\n"
     "  println(tab_rows(d));\n"
     "  println(tab_cols(d));\n"
     "  println(len(d.names));\n"
     "  println(d.names[0]);\n"
     "  println(d.names[3]);\n"
     "  println(d.xs[0][0]);\n"
     "  println(d.xs[0][1]);\n"
     "  println(d.xs[0][2]);\n"
     "  println(d.xs[0][3]);\n"
     "  println(d.ys[0]);\n"
     "  println(d.xs[11][0]);\n"
     "  println(d.xs[11][3]);\n"
     "  println(d.ys[11]);\n}\n",
     ("12\n4\n4\nsepal length\npetal width\n5.1\n3.5\n1.4\n0.2\n0\n"
     "6.3\n1.8\n2\n")),
    ("column 0 extraction, all 12 values",
     IMP + "fn main() {\n"
     "  let d: TabData = iris_lite();\n"
     "  for v in tab_col(d, 0) {\n"
     "    println(v);\n"
     "  }\n}\n",
     "5.1\n4.9\n4.7\n4.6\n7\n6.4\n6.9\n5.5\n6.3\n5.8\n7.1\n6.3\n"),
    ("columns 2 and 3 extraction",
     IMP + "fn main() {\n"
     "  let d: TabData = iris_lite();\n"
     "  for v in tab_col(d, 2) {\n"
     "    println(v);\n"
     "  }\n"
     "  for v in tab_col(d, 3) {\n"
     "    println(v);\n"
     "  }\n}\n",
     ("1.4\n1.4\n1.3\n1.5\n4.7\n4.5\n4.9\n4\n6\n5.1\n5.9\n5.6\n"
     "0.2\n0.2\n0.2\n0.2\n1.4\n1.5\n1.5\n1.3\n2.5\n1.9\n2.1\n1.8\n")),
    ("out-of-range column is empty, mean is 0",
     IMP + "fn main() {\n"
     "  let d: TabData = iris_lite();\n"
     "  println(len(tab_col(d, 4)));\n"
     "  println(len(tab_col(d, -1)));\n"
     "  println(len(tab_col(d, 100)));\n"
     "  println(tab_col_mean(d, 4));\n"
     "  println(tab_col_mean(d, -1));\n}\n",
     "0\n0\n0\n0\n0\n"),
    ("column means, all four features",
     IMP + "fn main() {\n"
     "  let d: TabData = iris_lite();\n"
     "  println(tab_col_mean(d, 0));\n"
     "  println(tab_col_mean(d, 1));\n"
     "  println(tab_col_mean(d, 2));\n"
     "  println(tab_col_mean(d, 3));\n}\n",
     "5.88333\n3.04167\n3.85833\n1.23333\n"),
    ("train split means, petal-width mean exactly 1.0",
     IMP + "fn main() {\n"
     "  let d: TabData = iris_lite();\n"
     "  let tr: TabData = tab_split(d, 75);\n"
     "  println(tab_col_mean(tr, 0));\n"
     "  println(tab_col_mean(tr, 1));\n"
     "  println(tab_col_mean(tr, 2));\n"
     "  println(tab_col_mean(tr, 3));\n"
     "  println(tab_col_mean(tr, 3) == 1.0);\n}\n",
     "5.71111\n3.1\n3.3\n1\ntrue\n"),
    ("rest split means",
     IMP + "fn main() {\n"
     "  let d: TabData = iris_lite();\n"
     "  let re: TabData = tab_rest(d, 75);\n"
     "  println(tab_col_mean(re, 0));\n"
     "  println(tab_col_mean(re, 1));\n"
     "  println(tab_col_mean(re, 2));\n"
     "  println(tab_col_mean(re, 3));\n}\n",
     "6.4\n2.86667\n5.53333\n1.93333\n"),
    ("split sizes at 75/50/0/100 percent",
     IMP + "fn main() {\n"
     "  let d: TabData = iris_lite();\n"
     "  println(tab_rows(tab_split(d, 75)));\n"
     "  println(tab_rows(tab_rest(d, 75)));\n"
     "  println(tab_rows(tab_split(d, 50)));\n"
     "  println(tab_rows(tab_rest(d, 50)));\n"
     "  println(tab_rows(tab_split(d, 0)));\n"
     "  println(tab_rows(tab_rest(d, 0)));\n"
     "  println(tab_rows(tab_split(d, 100)));\n"
     "  println(tab_rows(tab_rest(d, 100)));\n}\n",
     "9\n3\n6\n6\n0\n12\n12\n0\n"),
    ("label counts before and after the 75% split",
     IMP + "fn main() {\n"
     "  let d: TabData = iris_lite();\n"
     "  let c: [int] = tab_label_counts(d);\n"
     "  println(c[0]);\n"
     "  println(c[1]);\n"
     "  println(c[2]);\n"
     "  let t: [int] = tab_label_counts(tab_split(d, 75));\n"
     "  println(t[0]);\n"
     "  println(t[1]);\n"
     "  println(t[2]);\n"
     "  let r: [int] = tab_label_counts(tab_rest(d, 75));\n"
     "  println(r[0]);\n"
     "  println(r[1]);\n"
     "  println(r[2]);\n}\n",
     "4\n4\n4\n4\n4\n1\n0\n0\n3\n"),
    ("empty data edge case",
     IMP + "fn main() {\n"
     "  let e: TabData = TabData { xs: [], ys: [], names: [] };\n"
     "  println(tab_rows(e));\n"
     "  println(tab_cols(e));\n"
     "  println(len(tab_col(e, 0)));\n"
     "  println(tab_col_mean(e, 0));\n"
     "  let c: [int] = tab_label_counts(e);\n"
     "  println(c[0]);\n"
     "  println(c[1]);\n"
     "  println(c[2]);\n"
     "  println(tab_rows(tab_split(e, 75)));\n"
     "  println(tab_rows(tab_rest(e, 75)));\n}\n",
     "0\n0\n0\n0\n0\n0\n0\n0\n0\n"),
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
    demo = os.path.join(ROOT, "examples", "datasets2_demo.fg")
    r = run([sys.executable, os.path.join(ROOT, "forge.py"), "run", demo],
            ROOT)
    if not check("datasets2 demo", r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                 f"(rc={r.returncode} out={r.stdout!r} err={r.stderr[:200]!r})"):
        failures.append("datasets2 demo")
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
    for rel in ("forge_lang/stdlib/datasets2.fg", "examples/datasets2_demo.fg"):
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
        c_path = os.path.join(td, "datasets2.c")
        bin_path = os.path.join(td, "datasets2_asan")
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
