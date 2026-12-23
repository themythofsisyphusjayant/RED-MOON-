"""B-tree v1 (tests/test_btree_v1.py). Pure Qasida in
forge_lang/stdlib/btree.fg: min degree t=2 (at most 3 keys and 4
children per node), array-backed nodes (flat keys / child slots),
insert with split-child, lookup, inorder key list, height and node
count; inserting a duplicate key is a no-op. v1 limits: int keys
only, no deletion, fixed order t=2.
All expected values were hand-computed before the first Qasida run; the demo
output was cross-checked against the independent Python replica in
~/workspace/blackmoon-iso/daily-20261205/replica_libs05.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "btree.fg";\n'

DEMO_EXPECTED = '5\n6\n7\n10\n12\n17\n20\n30\n1\n0\n8\n2\n4\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('three keys stay in one root node', 'import "btree.fg";\nfn main() {\n  let mut t: Bt = bt_new();\n  t = bt_insert(t, 3);\n  t = bt_insert(t, 1);\n  t = bt_insert(t, 2);\n  let k: [int] = bt_keys(t);\n  println(k[0]);\n  println(k[1]);\n  println(k[2]);\n  println(bt_height(t));\n  println(bt_nodes(t));\n}\n', '1\n2\n3\n1\n1\n'), ('1..10 in order: 10 keys, height 3, 8 nodes', 'import "btree.fg";\nfn main() {\n  let mut t: Bt = bt_new();\n  t = bt_insert(t, 1);\n  t = bt_insert(t, 2);\n  t = bt_insert(t, 3);\n  t = bt_insert(t, 4);\n  t = bt_insert(t, 5);\n  t = bt_insert(t, 6);\n  t = bt_insert(t, 7);\n  t = bt_insert(t, 8);\n  t = bt_insert(t, 9);\n  t = bt_insert(t, 10);\n  let k: [int] = bt_keys(t);\n  println(len(k));\n  println(k[0]);\n  println(k[9]);\n  println(bt_height(t));\n  println(bt_nodes(t));\n}\n', '10\n1\n10\n3\n8\n'), ('descending insert still sorts, lookup works', 'import "btree.fg";\nfn main() {\n  let mut t: Bt = bt_new();\n  t = bt_insert(t, 50);\n  t = bt_insert(t, 40);\n  t = bt_insert(t, 30);\n  t = bt_insert(t, 20);\n  t = bt_insert(t, 10);\n  let k: [int] = bt_keys(t);\n  println(k[0]);\n  println(k[4]);\n  if bt_has(t, 30) { println(1); } else { println(0); }\n  if bt_has(t, 25) { println(1); } else { println(0); }\n}\n', '10\n50\n1\n0\n'), ('duplicate insert is a no-op', 'import "btree.fg";\nfn main() {\n  let mut t: Bt = bt_new();\n  t = bt_insert(t, 5);\n  t = bt_insert(t, 5);\n  t = bt_insert(t, 5);\n  let k: [int] = bt_keys(t);\n  println(len(k));\n  println(k[0]);\n}\n', '1\n5\n')]

# The btree API reports some errors by fail().
FAIL_CASES = []

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "btree_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"btree demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"btree demo ({mode})")
    if not check("btree demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("btree demo parity")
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
    for rel in ("forge_lang/stdlib/btree.fg", "examples/btree_demo.fg"):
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
        c_path = os.path.join(td, "btree.c")
        bin_path = os.path.join(td, "btree_asan")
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
    total = 16
    print(f"ALL PASS ({total} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
