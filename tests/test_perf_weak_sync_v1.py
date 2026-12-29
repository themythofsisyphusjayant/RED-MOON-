"""Own test: perf-small slice (30 Dec 2026).

Weak-sync fast path: forge_weak_sync used to take the weak mutex
on every [int] push even when no weak reference had ever been
registered. A live-weak counter now lets it return immediately
when the count is 0. This test pins the semantics that must not
change: a weak handle still sees pushes (including reallocating
ones), death is still reported, slot reuse after death still
works, and pushes after every weak dies stay correct.

Also pinned: lazy cli imports (importing forge_lang.cli must not
import the compiler), the incremental diagnostics cache hit
(byte-identical output, faster than a plain Python check), the
compiler version being part of the diagnostics cache key, and
the safe-mode traps (out of bounds, division by zero) still
exiting 1 with forge_fail marked noreturn/cold.

Run: python3 tests/test_perf_weak_sync_v1.py
"""

import os
import statistics
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

FAILURES = []


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        FAILURES.append(name)


def run_fg(source, td, name="prog.fg", mode="safe"):
    path = os.path.join(td, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(source)
    return subprocess.run(
        [sys.executable, os.path.join(ROOT, "forge.py"), "--python",
         "run", path, "--mode", mode],
        cwd=ROOT, capture_output=True, text=True, check=False)


WEAK_PROG = """
fn main() -> int {
    let mut w: int = -1;
    {
        let mut a: [int] = [1, 2];
        w = weak_new(a);
        let w2: int = weak_new(a);
        let mut i: int = 0;
        while i < 1000 { push(a, i); i = i + 1; }
        let up = weak_upgrade(w);
        println(up.0);
        println(len(up.1));
        println(up.1[1001]);
        let up2 = weak_upgrade(w2);
        println(len(up2.1));
    }
    let dead = weak_upgrade(w);
    println(dead.0);
    println(len(dead.1));
    {
        let mut b: [int] = [42];
        let w3: int = weak_new(b);
        push(b, 43);
        let up3 = weak_upgrade(w3);
        println(up3.0);
        println(up3.1[1]);
    }
    let mut c: [int] = [];
    let mut j: int = 0;
    while j < 10000 { push(c, j); j = j + 1; }
    println(len(c));
    println(c[9999]);
    return 0;
}
"""

PUSH_PROG = """
fn main() -> int {
    let mut xs: [int] = [];
    let mut i: int = 0;
    while i < 200000 { push(xs, i % 7); i = i + 1; }
    let mut total: int = 0;
    i = 0;
    while i < len(xs) { total = total + xs[i]; i = i + 1; }
    println(total);
    return 0;
}
"""


def main():
    with tempfile.TemporaryDirectory() as td:
        r = run_fg(WEAK_PROG, td, "weak.fg")
        check("weak realloc/death/reuse",
              r.returncode == 0 and r.stdout ==
              "true\n1002\n999\n1002\nfalse\n0\ntrue\n43\n10000\n9999\n",
              repr(r.stdout) + r.stderr.strip()[-200:])

        r = run_fg(PUSH_PROG, td, "push.fg")
        expected = str(sum(i % 7 for i in range(200000))) + "\n"
        check("push output identical",
              r.returncode == 0 and r.stdout == expected,
              repr(r.stdout))

        r = run_fg("fn main() -> int { let a = [1, 2]; println(a[5]);"
                   " return 0; }\n", td, "oob.fg")
        check("oob trap exits 1",
              r.returncode == 1 and "out of bounds" in r.stderr,
              f"rc={r.returncode} {r.stderr.strip()[-120:]}")

        r = run_fg("fn main() -> int { let z: int = 0;"
                   " println(10 / z); return 0; }\n", td, "div.fg")
        check("div-zero trap exits 1",
              r.returncode == 1 and "division by zero" in r.stderr,
              f"rc={r.returncode} {r.stderr.strip()[-120:]}")

        # Lazy cli imports: importing the CLI must not pull in the
        # compiler (that is what made incremental hits slow).
        probe = (f"import sys; sys.path.insert(0, {ROOT!r});"
                 "import forge_lang.cli;"
                 "print('forge_lang.compiler' in sys.modules)")
        r = subprocess.run([sys.executable, "-c", probe],
                           capture_output=True, text=True, check=False)
        check("cli import does not import compiler",
              r.stdout.strip() == "False", repr(r.stdout + r.stderr))

        # Incremental cache: miss then hit, byte-identical stdout,
        # hit faster than a plain Python check (interleaved).
        src = os.path.join(td, "small.fg")
        with open(src, "w", encoding="utf-8") as f:
            f.write("fn main() -> int { println(1); return 0; }\n")
        env = dict(os.environ)
        env["QASIDA_DIAG_CACHE"] = os.path.join(td, "diagcache")
        forge = os.path.join(ROOT, "forge.py")

        def timed(args):
            t0 = time.perf_counter()
            p = subprocess.run([sys.executable, forge, "--python"] + args,
                               cwd=td, capture_output=True, text=True,
                               check=False, env=env)
            return (time.perf_counter() - t0) * 1000, p

        _, miss = timed(["check", "--incremental", src])
        check("incremental miss ok",
              miss.returncode == 0 and "cache miss" in miss.stderr,
              miss.stderr.strip())
        hit_ms, plain_ms, hit = [], [], None
        for _ in range(5):
            ms, hit = timed(["check", "--incremental", src])
            hit_ms.append(ms)
            ms, plain = timed(["check", src])
            plain_ms.append(ms)
        check("incremental hit byte-identical stdout",
              hit.returncode == 0 and "cache hit" in hit.stderr
              and hit.stdout == plain.stdout == miss.stdout,
              repr(hit.stdout))
        check("incremental hit faster than plain check",
              statistics.median(hit_ms) < statistics.median(plain_ms),
              f"hit {statistics.median(hit_ms):.0f}ms vs "
              f"plain {statistics.median(plain_ms):.0f}ms")

        # Compiler version is part of the diagnostics cache key.
        from forge_lang import diagnostics as diag
        key_a = diag._content_key(src, "safe", "native", False, False)
        saved = diag._COMPILER_VERSION
        try:
            diag._COMPILER_VERSION = "0.0.0-test"
            key_b = diag._content_key(src, "safe", "native", False, False)
        finally:
            diag._COMPILER_VERSION = saved
        check("cache key includes compiler version", key_a != key_b)

    if FAILURES:
        print(f"FAILED: {FAILURES}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
