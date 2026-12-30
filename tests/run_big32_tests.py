#!/usr/bin/env python3
"""Forge-on-big32 verification. Run from the repo root:
    python3 tests/run_big32_tests.py [--big32-dir ../big32]
Requires a big32 checkout (default: ../big32) and iverilog.

Launcher only (the named Python exception): the
implementation is Qasida,
``forge_lang/tools_qasida/run_big32_tests.fg``
(program selection, the generated testbench,
comparison, and PASS/FAIL reporting live there).
This module keeps the argparse surface, builds and
caches that program via the shared bootstrap
launcher, and forwards the values Qasida cannot
read itself (repo root, the Python interpreter, a
scratch file, the resolved big32 dir, and the
iverilog/vvp paths, or the literal names when
absent so the shell reports them); it holds no
test logic."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from forge_lang.bootstrap_launcher import cached_binary, raise_stack


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--big32-dir",
        default=os.path.join(os.path.dirname(ROOT),
                             "big32"))
    args = ap.parse_args()
    big32 = os.path.abspath(args.big32_dir)
    try:
        binary = cached_binary("run_big32_tests")
    except OSError as e:
        print(f"run_big32_tests: {e}", file=sys.stderr)
        return 1
    fd, tmp = tempfile.mkstemp(prefix="qasida-run_big32_tests-")
    os.close(fd)
    cmd = [binary, "--root", ROOT,
           "--python", sys.executable,
           "--tmp", tmp,
           "--big32-dir", big32,
           "--iverilog",
           shutil.which("iverilog") or "iverilog",
           "--vvp", shutil.which("vvp") or "vvp",
           "--", *sys.argv[1:]]
    raise_stack()
    try:
        return subprocess.run(cmd, check=False).returncode
    finally:
        for suffix in ("", ".out", ".err"):
            try:
                os.unlink(tmp + suffix)
            except OSError:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
