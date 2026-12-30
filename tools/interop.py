#!/usr/bin/env python3
"""Qasida interop toolkit (Top-500 #283-#293, #295,
#296): generated C-ABI shims plus Qasida bindings.

Launcher only (the named Python exception): the
implementation is Qasida,
``forge_lang/tools_qasida/interop.fg`` (every shim
generator, the Itanium/JNI manglers, and the stable
ABI manifest/checker live there; generated shim
bytes are identical to the Python original's). This
module builds/caches that program via the shared
bootstrap launcher and forwards a scratch file plus
argv; it holds no tool logic.

Usage:
  python3 tools/interop.py abi-manifest <lib.so>
      <name> <version>
  python3 tools/interop.py abi-check
      <manifest.json> <lib.so>
  python3 tools/interop.py gen <kind> <outdir>
      [args...]   (see docs/INTEROP.md)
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
        binary = cached_binary("interop")
    except OSError as e:
        print(f"interop: {e}", file=sys.stderr)
        return 1
    fd, tmp = tempfile.mkstemp(prefix="qasida-interop-")
    os.close(fd)
    cmd = [binary, "--tmp", tmp, "--", *sys.argv[1:]]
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
