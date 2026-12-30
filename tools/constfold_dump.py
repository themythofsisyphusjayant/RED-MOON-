#!/usr/bin/env python3
"""Constant-folding dump (Top-500 #410).

Launcher only (the named Python exception): the
implementation is Qasida,
``forge_lang/tools_qasida/constfold_dump.fg``
(the fold-counting pass over the expand view live there). This module builds/caches that
program via the shared bootstrap launcher and forwards
the values Qasida cannot read itself (repo root, cwd,
the Python interpreter for the reference compiler, a
scratch file) plus argv; it holds no tool logic.

Usage: python3 tools/constfold_dump.py <program.fg>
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
        binary = cached_binary("constfold_dump")
    except OSError as e:
        print(f"constfold_dump: {e}", file=sys.stderr)
        return 1
    fd, tmp = tempfile.mkstemp(prefix="qasida-constfold_dump-")
    os.close(fd)
    cmd = [binary, "--root", ROOT, "--cwd", os.getcwd(),
           "--python", sys.executable,
           "--tmp", tmp, "--", *sys.argv[1:]]
    raise_stack()
    try:
        return subprocess.run(cmd, check=False).returncode
    finally:
        for suffix in ("", ".out", ".err", ".expand"):
            try:
                os.unlink(tmp + suffix)
            except OSError:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
