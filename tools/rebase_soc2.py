#!/usr/bin/env python3
"""Rebase a freestanding big32 kernel to SOC2 RAM.

Launcher only (the named Python exception): the
implementation is Qasida,
``forge_lang/tools_qasida/rebase_soc2.fg`` (literal scanning, shifting, and reporting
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
        binary = cached_binary("rebase_soc2")
    except OSError as e:
        print(f"rebase_soc2: {e}", file=sys.stderr)
        return 1
    raise_stack()
    return subprocess.run([binary, *sys.argv[1:]],
                          check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
