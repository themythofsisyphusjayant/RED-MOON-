#!/usr/bin/env python3
"""End-to-end LSP smoke test. Run: python3 tests/lsp_smoke.py

Launcher only (the named Python exception): the
implementation is Qasida,
``forge_lang/tools_qasida/lsp_smoke.fg`` (the framed
JSON-RPC conversation, every assertion, and the
PASS/FAIL reporting live there; argv is ignored,
exactly as before). This module builds and caches
that program via the shared bootstrap launcher and
forwards the values Qasida cannot read itself (repo
root, the Python interpreter, a scratch file) plus
argv; it holds no test logic."""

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
        binary = cached_binary("lsp_smoke")
    except OSError as e:
        print(f"lsp_smoke: {e}", file=sys.stderr)
        return 1
    fd, tmp = tempfile.mkstemp(prefix="qasida-lsp_smoke-")
    os.close(fd)
    cmd = [binary, "--root", ROOT,
           "--python", sys.executable,
           "--tmp", tmp,
           "--", *sys.argv[1:]]
    raise_stack()
    try:
        return subprocess.run(cmd, check=False).returncode
    finally:
        for suffix in ("", ".out", ".err", ".in"):
            try:
                os.unlink(tmp + suffix)
            except OSError:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
