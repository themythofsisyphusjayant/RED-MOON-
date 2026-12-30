#!/usr/bin/env python3
"""WASM backend tests. Run: python3 tests/run_wasm_tests.py

Launcher only (the named Python exception): the
implementation is Qasida,
``forge_lang/tools_qasida/run_wasm_tests.fg`` (case
selection, comparison, and PASS/FAIL reporting live
there; argv is ignored, exactly as before). This
module builds and caches that program via the
shared bootstrap launcher and forwards the values
Qasida cannot read itself (repo root, the invoking
cwd, the Python interpreter, a scratch file, and
the node path, or the literal "node" when node is
absent so the shell reports it) plus argv; it holds
no test logic."""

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
        binary = cached_binary("run_wasm_tests")
    except OSError as e:
        print(f"run_wasm_tests: {e}", file=sys.stderr)
        return 1
    fd, tmp = tempfile.mkstemp(prefix="qasida-run_wasm_tests-")
    os.close(fd)
    cmd = [binary, "--root", ROOT,
           "--python", sys.executable,
           "--tmp", tmp,
           "--cwd", os.getcwd(),
           "--node", shutil.which("node") or "node",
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
