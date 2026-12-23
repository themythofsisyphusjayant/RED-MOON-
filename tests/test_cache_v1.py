"""General memoization cache v1 (tests/test_cache_v1.py). Pure Qasida
in forge_lang/stdlib/cache.fg: str keys, int values, fixed
capacity, FIFO eviction of the oldest-inserted entry when full,
explicit invalidate and clear. Split with lru.fg, which owns LRU
eviction (least-recently-used); cache.fg never re-implements it.
v1 limits: no LRU touch on get, no TTL.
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

IMP = 'import "cache.fg";\n'

DEMO_EXPECTED = '2\ntrue\n1\n2\nfalse\ntrue\ntrue\n3\n20\n2\n1\nfalse\n0\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('capacity 1 evicts on the second put', 'import "cache.fg";\nfn main() {\n  let mut c: Cache = cache_new(1);\n  c = cache_put(c, "a", 1);\n  c = cache_put(c, "b", 2);\n  println(cache_has(c, "a"));\n  let h: CacheHit = cache_get(c, "b");\n  println(h.value);\n  println(cache_len(c));\n}\n', 'false\n2\n1\n'), ('replacing a key keeps the length', 'import "cache.fg";\nfn main() {\n  let mut c: Cache = cache_new(3);\n  c = cache_put(c, "a", 1);\n  c = cache_put(c, "b", 2);\n  c = cache_put(c, "c", 3);\n  c = cache_put(c, "a", 10);\n  println(cache_len(c));\n  let h: CacheHit = cache_get(c, "a");\n  println(h.value);\n  println(cache_has(c, "c"));\n}\n', '3\n10\ntrue\n'), ('invalidating a missing key is a no-op; missing get is not found', 'import "cache.fg";\nfn main() {\n  let mut c: Cache = cache_new(2);\n  c = cache_put(c, "a", 1);\n  c = cache_invalidate(c, "z");\n  println(cache_len(c));\n  let h: CacheHit = cache_get(c, "z");\n  println(h.found);\n  println(h.value);\n}\n', '1\nfalse\n0\n')]

# The cache API reports some errors by fail() (or the compiler
# rejects the program); the check is only that the run fails.
FAIL_CASES = [('cap 0 fails', 'import "cache.fg";\nfn main() {\n  let c: Cache = cache_new(0);\n  println(cache_len(c));\n}\n'), ('negative cap fails', 'import "cache.fg";\nfn main() {\n  let c: Cache = cache_new(0 - 3);\n  println(cache_len(c));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "cache_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"cache demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"cache demo ({mode})")
    if not check("cache demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("cache demo parity")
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
    for rel in ("forge_lang/stdlib/cache.fg", "examples/cache_demo.fg"):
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
        c_path = os.path.join(td, "cache.c")
        bin_path = os.path.join(td, "cache_asan")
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
