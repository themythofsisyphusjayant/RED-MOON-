#!/usr/bin/env python3
"""Deep recursion fails readably (external review, 28 Dec 2026).

Was: silent SIGSEGV (exit 139). Now: SIGSEGV handler on an
alternate stack prints 'stack overflow (recursion too deep)'
and exits 1. Ordinary recursion must keep working.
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
        _, r = build_run(td, "fn f(n: int) -> int { if n == 0 "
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
