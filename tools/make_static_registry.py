#!/usr/bin/env python3
"""Build a static registry from a local registry dir.

Launcher only (the named Python exception): the
implementation is Qasida,
``forge_lang/tools_qasida/make_static_registry.fg`` (directory walking, copying, sha256 hashing,
and packages.json rendering
live there). This module builds/caches that program
via the shared bootstrap launcher and forwards argv;
it holds no tool logic.
"""

import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from forge_lang.bootstrap_launcher import cached_binary, raise_stack


def main():
    try:
        binary = cached_binary("make_static_registry")
    except OSError as e:
        print(f"make_static_registry: {e}", file=sys.stderr)
        return 1
    raise_stack()
    return subprocess.run([binary, *sys.argv[1:]],
                          check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
