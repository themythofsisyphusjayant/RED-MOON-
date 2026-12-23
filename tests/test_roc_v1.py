"""Roadmap #92 (sklearn-lite): ROC curve and AUC v1 (tests/test_roc_v1.py).
Pure Qasida in forge_lang/stdlib/roc.fg: thresholds are the distinct scores
in descending order, the curve starts at (0, 0) and ends at (1, 1), AUC by
the trapezoidal rule. v1 limits: binary labels only, no partial AUC;
fails when only one class is present.
All expected values were hand-computed before the first Qasida run; the demo
output was cross-checked against the independent Python replica in
~/workspace/blackmoon-iso/daily-20261204/replica_libs04.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "roc.fg";\n'

DEMO_EXPECTED = '0.666667\n7\n0\n0.333333\n0.333333\n0.666667\n1\n1\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('perfect ranking has AUC 1', 'import "roc.fg";\nfn main() {\n  let r = roc_curve([0.9, 0.8, 0.1, 0.2], [1, 1, 0, 0]);\n  println(r.auc);\n  println(len(r.fpr));\n}\n', '1\n5\n'), ('worst ranking has AUC 0', 'import "roc.fg";\nfn main() {\n  let r = roc_curve([0.1, 0.2, 0.8, 0.9], [1, 1, 0, 0]);\n  println(r.auc);\n}\n', '0\n'), ('ties collapse to one threshold, AUC 0.5', 'import "roc.fg";\nfn main() {\n  let r = roc_curve([0.5, 0.5, 0.5], [1, 0, 1]);\n  println(r.auc);\n  println(len(r.fpr));\n}\n', '0.5\n2\n')]

# The roc API reports some errors by fail().
FAIL_CASES = [('single class fails', 'import "roc.fg";\nfn main() {\n  let r = roc_curve([0.9, 0.8], [1, 1]);\n  println(r.auc);\n}\n'), ('length mismatch fails', 'import "roc.fg";\nfn main() {\n  let r = roc_curve([0.9, 0.8], [1]);\n  println(r.auc);\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "roc_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"roc demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"roc demo ({mode})")
    if not check("roc demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("roc demo parity")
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
    for rel in ("forge_lang/stdlib/roc.fg", "examples/roc_demo.fg"):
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
        c_path = os.path.join(td, "roc.c")
        bin_path = os.path.join(td, "roc_asan")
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
    total = 18
    print(f"ALL PASS ({total} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
