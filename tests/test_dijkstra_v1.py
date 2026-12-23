"""Shortest paths over graph.fg v1 (tests/test_dijkstra_v1.py). Pure
Qasida in forge_lang/stdlib/dijkstra.fg: O(V^2) Dijkstra (no heap in
v1); WEIGHT CONVENTION: weights is a [int] parallel to the graph's
edge list in insertion order (weights[i] is the weight of the i-th
graph_add_edge call), the same weight both directions; unreachable
nodes get dist -1 and an empty path; errors are fail() (negative
weight, weight/edge count mismatch, bad start/target).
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

IMP = 'import "dijkstra.fg";\n'

DEMO_EXPECTED = '0\n3\n1\n4\n7\n0\n2\n1\n3\n4\n-1\n0\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('demo graph from 0: dist 0 3 1 4 7, path to 4 is 0 2 1 3 4', 'import "dijkstra.fg";\nfn main() {\n  let mut g: Graph = graph_new();\n  g = graph_add_edge(g, 0, 1);\n  g = graph_add_edge(g, 0, 2);\n  g = graph_add_edge(g, 2, 1);\n  g = graph_add_edge(g, 1, 3);\n  g = graph_add_edge(g, 2, 3);\n  g = graph_add_edge(g, 3, 4);\n  let d: Dijk = dijkstra(g, [4, 1, 2, 1, 5, 3], 0, 5);\n  println(d.dist[1]);\n  println(d.dist[4]);\n  let p: [int] = dijkstra_path(d, 4);\n  println(len(p));\n  println(p[1]);\n  println(p[4]);\n}\n', '3\n7\n5\n2\n4\n'), ('indirect beats the direct edge: 0-2-1 costs 2, not 10', 'import "dijkstra.fg";\nfn main() {\n  let mut g: Graph = graph_new();\n  g = graph_add_edge(g, 0, 1);\n  g = graph_add_edge(g, 0, 2);\n  g = graph_add_edge(g, 2, 1);\n  let d: Dijk = dijkstra(g, [10, 1, 1], 0, 3);\n  println(d.dist[1]);\n  let p: [int] = dijkstra_path(d, 1);\n  println(len(p));\n  println(p[1]);\n}\n', '2\n3\n2\n'), ('unreachable node: dist -1, empty path', 'import "dijkstra.fg";\nfn main() {\n  let mut g: Graph = graph_new();\n  g = graph_add_edge(g, 0, 1);\n  let d: Dijk = dijkstra(g, [5], 0, 3);\n  println(d.dist[2]);\n  let p: [int] = dijkstra_path(d, 2);\n  println(len(p));\n}\n', '-1\n0\n')]

# The dijkstra API reports some errors by fail().
FAIL_CASES = [('weights not matching the edge count fails', 'import "dijkstra.fg";\nfn main() {\n  let mut g: Graph = graph_new();\n  g = graph_add_edge(g, 0, 1);\n  let d: Dijk = dijkstra(g, [5, 6], 0, 2);\n  println(d.dist[1]);\n}\n'), ('negative weight fails', 'import "dijkstra.fg";\nfn main() {\n  let mut g: Graph = graph_new();\n  g = graph_add_edge(g, 0, 1);\n  let d: Dijk = dijkstra(g, [-1], 0, 2);\n  println(d.dist[1]);\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "dijkstra_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"dijkstra demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"dijkstra demo ({mode})")
    if not check("dijkstra demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("dijkstra demo parity")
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
    for rel in ("forge_lang/stdlib/dijkstra.fg", "examples/dijkstra_demo.fg"):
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
        c_path = os.path.join(td, "dijkstra.c")
        bin_path = os.path.join(td, "dijkstra_asan")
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
