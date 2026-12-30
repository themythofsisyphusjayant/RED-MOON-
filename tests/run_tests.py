#!/usr/bin/env python3
"""Forge v2 test suite. Run from ~/workspace/forge-v2: python3 tests/run_tests.py

Launcher only (the named Python exception): the
implementation is Qasida,
``forge_lang/tools_qasida/run_tests.fg`` (selection,
ordering, comparison, and PASS/FAIL reporting live
there; the suite always runs in full and argv is
ignored, exactly as before). This module builds and
caches that program via the shared bootstrap launcher
and forwards the values Qasida cannot read itself
(repo root, the invoking cwd, the Python interpreter,
a scratch file, and the node path or "" when node is
absent) plus argv; it holds no suite logic. The
individual tests/test_*.py files are unchanged.
"""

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
    try:
        binary = cached_binary("run_tests")
    except OSError as e:
        print(f"run_tests: {e}", file=sys.stderr)
        return 1
    fd, tmp = tempfile.mkstemp(prefix="qasida-run_tests-")
    os.close(fd)
    cmd = [binary, "--root", ROOT, "--cwd", os.getcwd(),
           "--python", sys.executable,
           "--tmp", tmp,
           "--node", shutil.which("node") or "",
           "--", *sys.argv[1:]]
    raise_stack()
    try:
        return subprocess.run(cmd, check=False).returncode
    finally:
        for suffix in ("", ".out", ".err", ".fmtlist"):
            try:
                os.unlink(tmp + suffix)
            except OSError:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
