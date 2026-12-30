#!/usr/bin/env python3
"""Bootstrap parity check: the Python compiler and
the hosted compiler must emit byte-identical C
for the 7-program corpus.

Launcher only (the named Python exception): the
implementation is Qasida,
``forge_lang/tools_qasida/bootstrap_check.fg``
(corpus, emit comparison, split-TU rebuild,
and reporting live there). This module
builds/caches that program via the shared bootstrap launcher and forwards
the values Qasida cannot read itself (repo root, cwd, the
Python interpreter, a scratch file, cpu count,
$QASIDA_REBUILD_JOBS, the system temp dir) plus
argv; it holds no tool logic.

Usage: python3 tools/bootstrap_check.py [--rebuild]
       [--keep-c DIR]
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
        binary = cached_binary("bootstrap_check")
    except OSError as e:
        print(f"bootstrap_check: {e}", file=sys.stderr)
        return 1
    fd, tmp = tempfile.mkstemp(prefix="qasida-bootstrap_check-")
    os.close(fd)
    cmd = [binary, "--root", ROOT, "--cwd", os.getcwd(),
           "--python", sys.executable,
           "--tmp", tmp,
           "--nproc", str(os.cpu_count() or 1),
           "--jobs-env",
           os.environ.get("QASIDA_REBUILD_JOBS", "4"),
           "--tempdir", tempfile.gettempdir(),
           "--", *sys.argv[1:]]
    raise_stack()
    try:
        return subprocess.run(cmd, check=False).returncode
    finally:
        for suffix in ("", ".out", ".err", ".rc"):
            try:
                os.unlink(tmp + suffix)
            except OSError:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
