"""Threaded refcount smoke test (audit item A): array refcount
inc/dec and weak-table ops must be race-free under spawn/scope
multithreading. Builds a Qasida program that shares one [int] array
across 4 spawned workers (each upgrading a weak ref to it 300
times — every upgrade incs the shared refcount) and runs it 5
times, asserting the output is correct every time.
(spawn takes 0 or 1 int argument, so the weak id — an int — is how
the array reaches the workers; the array itself stays in main.)

NOTE: ThreadSanitizer does NOT run in this VM (even a minimal
TSan C program aborts with "unexpected memory mapping"), and
valgrind is not installed, so no race detector is available here.
The rigorous check is the C-level churn test in
tests/test_runtime_c_v1.py (8 threads x 20k inc/dec pairs on one
refcount, asserting the final count is exactly 1 — with non-atomic
inc/dec, lost updates make that fail); this test is the Qasida-level
concurrency smoke test on top of it.

Builds with the PYTHON compiler (compile_file): the shipped hosted
binary predates the fix and gets the new runtime only when it is
rebuilt, so the hosted path is covered by the rebuild, not here.

Run: python3 tests/test_threads_refcount_v1.py
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from forge_lang.compiler import compile_file

PROG = """fn weak_worker(w: int) {
    let mut i = 0;
    let mut s = 0;
    while i < 300 {
        let up = weak_upgrade(w);
        if up.0 {
            s = s + up.1[0];
        }
        i = i + 1;
    }
    println(s);
}

fn main() -> int {
    let mut a = [1, 2, 3, 4];
    let w = weak_new(a);
    scope {
        spawn weak_worker(w);
        spawn weak_worker(w);
        spawn weak_worker(w);
        spawn weak_worker(w);
    }
    println(a[0]);
    println(len(a));
    let up = weak_upgrade(w);
    println(up.0);
    return 0;
}
"""

# Each worker upgrades 300 times while main holds the array, so each
# prints 300; the main thread prints 1, 4, true after the join.
# Worker order is nondeterministic, so compare as a multiset.
EXPECTED = sorted(["300"] * 4 + ["1", "4", "true"])


def build(c_src, td, name):
    c_path = os.path.join(td, name + ".c")
    exe = os.path.join(td, name)
    with open(c_path, "w", encoding="utf-8") as f:
        f.write(c_src)
    flags = ["cc", "-g", "-O1", "-std=gnu11", "-pthread",
             "-Wno-unused-function", "-o", exe, c_path,
             "-lm", "-lssl", "-lcrypto"]
    r = subprocess.run(flags, capture_output=True, text=True, check=False)
    if r.returncode != 0:
        print(f"FAIL: {name} did not compile:\n{r.stderr}")
        return None
    return exe


def main():
    with tempfile.TemporaryDirectory() as td:
        prog = os.path.join(td, "t.fg")
        with open(prog, "w", encoding="utf-8") as f:
            f.write(PROG)
        c_src, _ = compile_file(prog)
        exe = build(c_src, td, "plain")
        if exe is None:
            return 1
        for i in range(5):
            r = subprocess.run([exe], capture_output=True, text=True,
                               timeout=120, check=False)
            if r.returncode != 0 or sorted(r.stdout.split()) != EXPECTED:
                print(f"FAIL: run {i + 1}: rc={r.returncode} "
                      f"out={r.stdout!r} err={r.stderr.strip()}")
                return 1
        print("  5 runs: output correct every time")
    print("PASS: threaded weak-upgrade smoke test (see test_runtime_c_v1.py "
          "for the rigorous refcount-churn check)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
