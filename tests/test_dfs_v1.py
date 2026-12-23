"""Depth-first traversal over graph.fg v1 (tests/test_dfs_v1.py). Pure
Qasida in forge_lang/stdlib/dfs.fg: ITERATIVE with an explicit stack
(no recursion, so deep graphs cannot overflow the call stack);
visited is marked when a node is popped, neighbours are pushed in
reverse edge order so the visit order is deterministic; edges are
followed in both directions like bfs.fg. v1 limits: order only, no
discovery/finish times.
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

IMP = 'import "dfs.fg";\n'

DEMO_EXPECTED = '0\n1\n3\n2\n4\n4\n3\n1\n0\n2\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('demo graph from 0: 0 1 3 2 4', 'import "dfs.fg";\nfn main() {\n  let mut g: Graph = graph_new();\n  g = graph_add_edge(g, 0, 1);\n  g = graph_add_edge(g, 0, 2);\n  g = graph_add_edge(g, 1, 3);\n  g = graph_add_edge(g, 2, 3);\n  g = graph_add_edge(g, 3, 4);\n  let o: [int] = dfs_order(g, 0, 5);\n  println(o[0]);\n  println(o[1]);\n  println(o[2]);\n  println(o[3]);\n  println(o[4]);\n}\n', '0\n1\n3\n2\n4\n'), ('demo graph from 4: 4 3 1 0 2', 'import "dfs.fg";\nfn main() {\n  let mut g: Graph = graph_new();\n  g = graph_add_edge(g, 0, 1);\n  g = graph_add_edge(g, 0, 2);\n  g = graph_add_edge(g, 1, 3);\n  g = graph_add_edge(g, 2, 3);\n  g = graph_add_edge(g, 3, 4);\n  let o: [int] = dfs_order(g, 4, 5);\n  println(o[0]);\n  println(o[1]);\n  println(o[2]);\n  println(o[3]);\n  println(o[4]);\n}\n', '4\n3\n1\n0\n2\n'), ('one node alone', 'import "dfs.fg";\nfn main() {\n  let g: Graph = graph_new();\n  let o: [int] = dfs_order(g, 0, 1);\n  println(len(o));\n  println(o[0]);\n}\n', '1\n0\n')]

# The dfs API reports some errors by fail().
FAIL_CASES = [('start -1 fails', 'import "dfs.fg";\nfn main() {\n  let g: Graph = graph_new();\n  let o: [int] = dfs_order(g, -1, 1);\n  println(len(o));\n}\n'), ('n=0 fails', 'import "dfs.fg";\nfn main() {\n  let g: Graph = graph_new();\n  let o: [int] = dfs_order(g, 0, 0);\n  println(len(o));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "dfs_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"dfs demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"dfs demo ({mode})")
    if not check("dfs demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("dfs demo parity")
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
    for rel in ("forge_lang/stdlib/dfs.fg", "examples/dfs_demo.fg"):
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
        c_path = os.path.join(td, "dfs.c")
        bin_path = os.path.join(td, "dfs_asan")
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
