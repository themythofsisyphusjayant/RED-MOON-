#!/usr/bin/env python3
"""Deep recursion fails readably (external review, 28 Dec 2026).

Was: silent SIGSEGV (exit 139). Now: SIGSEGV handler on an
alternate stack prints 'stack overflow (recursion too deep)'
and exits 1. Ordinary recursion must keep working.

The entry thread stack is 1 GB (30 Dec 2026, fuzz seed 189),
so depth alone no longer reaches overflow at any practical
recursion count (100M deep returns normally). The overflow
case therefore builds the emitted C with the documented
-DFORGE_MAIN_STACK_BYTES override at 16 MB and recurses 10M
deep into it: same handler, same readable failure.
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAIL = []


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        FAIL.append(name)


def build_run(td, src):
    prog = os.path.join(td, "prog.fg")
    exe = os.path.join(td, "prog")
    with open(prog, "w") as f:
        f.write(src)
    env = dict(os.environ, QASIDA_NO_BIN_CACHE="1")
    b = subprocess.run([sys.executable, os.path.join(ROOT, "forge.py"),
                        "--python", "build", prog, "-o", exe],
                       cwd=ROOT, capture_output=True, text=True,
                       env=env, timeout=180, check=False)
    if b.returncode != 0:
        return b, None
    r = subprocess.run([exe], capture_output=True, text=True,
                       timeout=60, check=False)
    return b, r


def build_run_small_stack(td, src):
    """Emit C, then cc it with a 16 MB entry stack override."""
    prog = os.path.join(td, "prog.fg")
    c_path = os.path.join(td, "prog.c")
    exe = os.path.join(td, "prog")
    with open(prog, "w") as f:
        f.write(src)
    env = dict(os.environ, QASIDA_NO_BIN_CACHE="1")
    e = subprocess.run([sys.executable, os.path.join(ROOT, "forge.py"),
                        "--python", "emit", prog],
                       cwd=ROOT, capture_output=True, text=True,
                       env=env, timeout=180, check=False)
    if e.returncode != 0:
        return e, None
    with open(c_path, "w") as f:
        f.write(e.stdout)
    b = subprocess.run(
        ["cc", "-O2", "-std=gnu11", "-pthread",
         "-DFORGE_NO_OPENSSL",
         "-DFORGE_MAIN_STACK_BYTES=16777216",
         c_path, "-o", exe, "-lm"],
        cwd=ROOT, capture_output=True, text=True,
        timeout=180, check=False)
    if b.returncode != 0:
        return b, None
    r = subprocess.run([exe], capture_output=True, text=True,
                       timeout=60, check=False)
    return b, r


def main():
    with tempfile.TemporaryDirectory() as td:
        _, r = build_run(td, "fn f(n: int) -> int { if n == 0 "
                             "{ return 0; } return f(n - 1) + 1; }\n"
                             "fn main() -> int { println(f(1000)); "
                             "return 0; }\n")
        check("ordinary recursion works",
              r is not None and r.returncode == 0
              and r.stdout.strip() == "1000",
              f"rc={None if r is None else r.returncode}")
        _, r = build_run_small_stack(
            td, "fn f(n: int) -> int { if n == 0 "
                "{ return 0; } return f(n - 1) + 1; }\n"
                "fn main() -> int { "
                "println(f(10000000)); return 0; }\n")
        check("deep recursion readable, not segfault",
              r is not None and r.returncode == 1
              and "stack overflow" in r.stderr,
              f"rc={None if r is None else r.returncode} "
              f"err={'' if r is None else r.stderr.strip()[:100]!r}")
    print("FAIL" if FAIL else "ALL PASS")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
