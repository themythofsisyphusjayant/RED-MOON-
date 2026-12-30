#!/usr/bin/env python3
"""Random-program fuzzer for Qasida (valid-by-
construction programs, safe/fast/hosted outcome
classification).

Launcher only (the named Python exception): the
implementation is Qasida,
``forge_lang/tools_qasida/fuzz.fg`` (seeded
generation, classification, and reporting live
there; the PRNG is a seeded xorshift, so the
seed-to-program sequence differs from the old
Python-random one while coverage shapes are
preserved). This module builds/caches that program
via the shared bootstrap launcher and forwards the
values Qasida cannot read itself (repo root, cwd,
the Python interpreter, a scratch file) plus argv;
it holds no tool logic.

Usage: python3 tools/fuzz.py [--seeds N] [--start S]
           [--timeout T] [--save-corpus DIR]
           [--keep-programs DIR] [--compare-hosted]
"""

import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from forge_lang.bootstrap_launcher import cached_binary, raise_stack


def main():
    try:
        binary = cached_binary("fuzz")
    except OSError as e:
        print(f"fuzz: {e}", file=sys.stderr)
        return 1
    fd, tmp = tempfile.mkstemp(prefix="qasida-fuzz-")
    os.close(fd)
    cmd = [binary, "--root", ROOT,
           "--cwd", os.getcwd(),
           "--python", sys.executable,
           "--tmp", tmp, "--", *sys.argv[1:]]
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
