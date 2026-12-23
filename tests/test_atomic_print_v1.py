#!/usr/bin/env python3
"""Atomic print v1: one printf per print/println statement.

Regression for CI dad09b8: scope_demo (fast) failed with
'worker doneworker done 2\\n 1\\nafter scope\\n' — per-arg
printf let spawned threads interleave mid-line. gen_print now
emits a single printf with a combined format, which libc
locks, so each line lands whole.

Checks: emitted C for a multi-arg println is one printf;
50 runs of the compiled scope_demo binary produce only
whole lines. Exits 0 only if every check passes.
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]
FAILURES = []


def check(label, cond, detail=""):
    if cond:
        print(f"PASS {label}")
    else:
        FAILURES.append(label)
        print(f"FAIL {label} {detail}")


# Emitted C: multi-arg println is a single printf.
r = subprocess.run(FORGE + ["--python", "emit",
                            "examples/scope_demo.fg"],
                   capture_output=True, text=True, cwd=ROOT, check=False)
check("emit rc", r.returncode == 0, r.stderr[:200])
check("single printf format",
      'printf("%s %lld\\n", "worker done", n);' in r.stdout,
      "combined-format printf not found")
check("no per-arg printf",
      'printf("%s", "worker done")' not in r.stdout
      and 'printf(" ");' not in r.stdout)

# Stress: compiled binary, whole lines only.
with tempfile.TemporaryDirectory() as td:
    binp = os.path.join(td, "scope_demo_bin")
    r = subprocess.run(
        FORGE + ["build", "examples/scope_demo.fg", "-o", binp,
                 "--mode", "fast"],
        capture_output=True, text=True, cwd=ROOT, check=False)
    check("build rc", r.returncode == 0, r.stderr[-200:])
    bad = 0
    for _ in range(50):
        out = subprocess.run([binp], capture_output=True,
                             text=True, check=False).stdout
        if sorted(out.splitlines()) != ["after scope",
                                         "worker done 1",
                                         "worker done 2"]:
            bad += 1
    check("50 runs whole lines", bad == 0, f"{bad} interleaved")

print("ALL PASS" if not FAILURES else f"FAILURES: {FAILURES}")
sys.exit(1 if FAILURES else 0)
