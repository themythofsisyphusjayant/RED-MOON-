#!/usr/bin/env python3
"""Complexity ratchet: cap cyclomatic-complexity growth.

Launcher only (the named Python exception): the
implementation is Qasida,
``forge_lang/tools_qasida/complexity_ratchet.fg``
(ruff resolution, output parsing, baseline handling,
and the verdict live there). This module builds/caches
that program via the shared bootstrap launcher and
forwards the values Qasida cannot read itself (repo
root, $RUFF, $PATH, $HOME, a scratch file) plus argv;
it holds no ratchet logic.

Usage: python3 tools/complexity_ratchet.py [--update]
Exit 0 = no growth, 1 = violation, 2 = ruff unavailable.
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
        binary = cached_binary("complexity_ratchet")
    except OSError as e:
        print(f"complexity_ratchet: {e}", file=sys.stderr)
        return 1
    fd, tmp = tempfile.mkstemp(prefix="qasida-ruff-",
                               suffix=".json")
    os.close(fd)
    cmd = [binary, "--root", ROOT,
           "--ruff-env", os.environ.get("RUFF", ""),
           "--path", os.environ.get("PATH", ""),
           "--home", os.path.expanduser("~"),
           "--tmp", tmp, "--", *sys.argv[1:]]
    raise_stack()
    try:
        return subprocess.run(cmd, check=False).returncode
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
