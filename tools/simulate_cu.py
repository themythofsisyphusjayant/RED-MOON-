#!/usr/bin/env python3
"""simulate_cu.py — run an emitted .cu on the CPU via
the stub runtime.

Launcher only (the named Python exception): the
implementation is Qasida,
``forge_lang/tools_qasida/simulate_cu.fg``
(launch rewriting, gcc invocation, and reporting live
there). This module builds/caches that program via the
shared bootstrap launcher and forwards the values
Qasida cannot read itself (repo root, a scratch file)
plus argv; it holds no tool logic.

Usage: python3 tools/simulate_cu.py <file.cu>
           [-o <binary>] [--no-run] [--keep-c]
           [--define NAME=VALUE ...]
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
        binary = cached_binary("simulate_cu")
    except OSError as e:
        print(f"simulate_cu: {e}", file=sys.stderr)
        return 1
    fd, tmp = tempfile.mkstemp(
        prefix="qasida-simulate_cu-")
    os.close(fd)
    cmd = [binary, "--root", ROOT,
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
