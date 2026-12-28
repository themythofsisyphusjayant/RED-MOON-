#!/usr/bin/env python3
"""Qasida external validation kit runner.

Runs every task in validation/tasks/ with the installed `qasida`
command and compares stdout against validation/expected.json.

Usage (from anywhere, after `pip install qasida==3.0.1`):
    python3 validation/run_validation.py            # tasks only
    python3 validation/run_validation.py --all      # tasks + fuzz + bench
    python3 validation/run_validation.py --python-compiler

Exit code 0 only if every task passes. Known failures in
validation/known_failures/ are reported separately and never
counted as passes.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def qasida_cmd(python_compiler):
    exe = os.environ.get("QASIDA") or shutil.which("qasida")
    if not exe:
        print("FAIL: `qasida` not found. Run: pip install qasida==3.0.1")
        sys.exit(2)
    cmd = [exe]
    if python_compiler:
        cmd.append("--python")
    return cmd


def run_tasks(python_compiler):
    with open(os.path.join(HERE, "expected.json"), encoding="utf-8") as fh:
        expected = json.load(fh)
    base = qasida_cmd(python_compiler)
    passed = failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        for name in sorted(expected):
            path = os.path.join(HERE, "tasks", name)
            try:
                proc = subprocess.run(
                    base + ["run", path], cwd=tmp, capture_output=True,
                    text=True, timeout=60, check=False)
                got = proc.stdout.strip()
                ok = proc.returncode == 0 and got == expected[name].strip()
                detail = "" if ok else (
                    f"exit={proc.returncode} stdout={got!r} "
                    f"stderr={proc.stderr.strip()[:200]!r}")
            except subprocess.TimeoutExpired:
                ok, detail = False, "timeout after 60s"
            print(f"{'PASS' if ok else 'FAIL'} {name} {detail}".rstrip())
            passed += ok
            failed += not ok
    print(f"tasks: {passed} passed, {failed} failed, "
          f"{passed + failed} total")
    return failed == 0


def run_known_failures(python_compiler):
    """Report known failures honestly; they do not affect exit code
    of the task suite, but a change in their status is printed."""
    base = qasida_cmd(python_compiler)
    folder = os.path.join(HERE, "known_failures")
    names = sorted(n for n in os.listdir(folder) if n.endswith(".fg"))
    print(f"known failures ({len(names)}, see LIMITATIONS.md):")
    for name in names:
        proc = subprocess.run(
            base + ["run", os.path.join(folder, name)],
            capture_output=True, text=True, timeout=60, check=False)
        state = ("now passes - update LIMITATIONS.md"
                 if proc.returncode == 0
                 else f"still failing, exit={proc.returncode}")
        print(f"  {name}: {state}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true",
                        help="also run differential fuzz and benchmarks")
    parser.add_argument("--python-compiler", action="store_true",
                        help="use the Python compiler instead of hosted")
    args = parser.parse_args()

    version = subprocess.run(qasida_cmd(False) + ["--version"],
                             capture_output=True, text=True, check=False)
    print(version.stdout.strip() or version.stderr.strip())

    ok = run_tasks(args.python_compiler)
    run_known_failures(args.python_compiler)
    if args.all:
        for script in ("fuzz_differential.py", "bench.py"):
            print(f"--- {script} ---")
            proc = subprocess.run(
                [sys.executable, os.path.join(HERE, script)],
                check=False)
            ok = ok and proc.returncode == 0
    print("RESULT:", "ALL PASS" if ok else "FAILURES PRESENT")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
