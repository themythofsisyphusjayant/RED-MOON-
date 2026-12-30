#!/usr/bin/env python3
"""Reader for Qasida kernel core dumps (QCD1).

Launcher only (the named Python exception): the
implementation is Qasida,
``forge_lang/tools_qasida/read_coredump.fg`` (checksum verification, parsing, and reporting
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
        binary = cached_binary("read_coredump")
    except OSError as e:
        print(f"read_coredump: {e}", file=sys.stderr)
        return 1
    raise_stack()
    return subprocess.run([binary, *sys.argv[1:]],
                          check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
