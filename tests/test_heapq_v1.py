"""Priority queue over heap.fg v1 (tests/test_heapq_v1.py). Pure
Qasida in forge_lang/stdlib/heapq.fg: heappush/heappop/heapify/
nlargest/nsmallest. heap.fg owns the MinHeap storage and the
sift; heapq wraps it and adds the pop-value return, heapify and
the n-largest/smallest selection (insertion sort of a copy). v1
limits: int keys only, no decrease-key.
All expected values were hand-computed before the first Qasida run; the demo
output was cross-checked against the independent Python replica in
~/workspace/blackmoon-iso/daily-20261206/replica_libs06.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "heapq.fg";\n'

DEMO_EXPECTED = '1\n5\n1\n2\n4\n2\n3\n3\n4\n5\n4\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('empty heap: heapify, nsmallest, nlargest are all empty', 'import "heapq.fg";\nfn main() {\n  let h: MinHeap = hq_heapify([]);\n  println(hq_len(h));\n  println(len(hq_nsmallest(h, 3)));\n  println(len(hq_nlargest(h, 1)));\n}\n', '0\n0\n0\n'), ('duplicates pop in order', 'import "heapq.fg";\nfn main() {\n  let mut h: MinHeap = hq_heapify([3, 1, 3, 2]);\n  let p1: HqPop = hq_pop(h);\n  println(p1.value);\n  let p2: HqPop = hq_pop(p1.heap);\n  println(p2.value);\n  println(hq_peek(p2.heap));\n  println(hq_len(p2.heap));\n}\n', '1\n2\n3\n2\n'), ('nsmallest clamps, nlargest 0 is empty', 'import "heapq.fg";\nfn main() {\n  let h: MinHeap = hq_heapify([9, 7, 8]);\n  let s: [int] = hq_nsmallest(h, 5);\n  println(len(s));\n  println(s[0]);\n  println(s[1]);\n  println(s[2]);\n  println(len(hq_nlargest(h, 0)));\n}\n', '3\n7\n8\n9\n0\n')]

# The heapq API reports some errors by fail() (or the compiler
# rejects the program); the check is only that the run fails.
FAIL_CASES = [('pop of an empty heap fails', 'import "heapq.fg";\nfn main() {\n  let h: MinHeap = hq_heapify([]);\n  let p: HqPop = hq_pop(h);\n  println(p.value);\n}\n'), ('negative nsmallest fails', 'import "heapq.fg";\nfn main() {\n  let h: MinHeap = hq_heapify([1]);\n  println(len(hq_nsmallest(h, 0 - 1)));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "heapq_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"heapq demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"heapq demo ({mode})")
    if not check("heapq demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("heapq demo parity")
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
    for rel in ("forge_lang/stdlib/heapq.fg", "examples/heapq_demo.fg"):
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
        c_path = os.path.join(td, "heapq.c")
        bin_path = os.path.join(td, "heapq_asan")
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
