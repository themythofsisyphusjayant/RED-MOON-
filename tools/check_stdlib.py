#!/usr/bin/env python3
"""Check every module in forge_lang/stdlib/*.fg standalone
(require_main=False).

Launcher only (the named Python exception): the
implementation is Qasida,
``forge_lang/tools_qasida/check_stdlib.fg``
(listing, wrapping, counting, and reporting live
there). This module builds/caches that program via the
shared bootstrap launcher and forwards the values
Qasida cannot read itself (repo root, the Python
interpreter for the reference compiler, a scratch
file) plus argv; it holds no tool logic.

Usage: python3 tools/check_stdlib.py [--stdlib-dir DIR]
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
        binary = cached_binary("check_stdlib")
    except OSError as e:
        print(f"check_stdlib: {e}", file=sys.stderr)
        return 1
    fd, tmp = tempfile.mkstemp(prefix="qasida-check_stdlib-")
    os.close(fd)
    cmd = [binary, "--root", ROOT, "--cwd", os.getcwd(),
           "--python", sys.executable,
           "--tmp", tmp, "--", *sys.argv[1:]]
    raise_stack()
    try:
        return subprocess.run(cmd, check=False).returncode
    finally:
        for suffix in ("", ".out", ".err", ".wrap.fg"):
            try:
                os.unlink(tmp + suffix)
            except OSError:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
