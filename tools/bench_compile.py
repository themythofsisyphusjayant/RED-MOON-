#!/usr/bin/env python3
"""Compile-time benchmark for the Qasida compilers
(check/emit/build, cold/warm cache, median + min).

Launcher only (the named Python exception): the
implementation is Qasida,
``forge_lang/tools_qasida/bench_compile.fg``
(cell scheduling, timing, statistics,
machine-info assembly, and reporting live there). This module
builds/caches that program via the shared bootstrap launcher and forwards
the values Qasida cannot read itself (repo root, cwd, the
Python interpreter, a scratch file, platform,
Python version, cpu count, load average, cc
path, home) plus argv; it holds no tool logic.

Usage: python3 tools/bench_compile.py [--reps N]
       [--json OUT] [--programs a.fg,b.fg]
       [--modes check,emit,build]
"""

import os
import platform
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from forge_lang.bootstrap_launcher import cached_binary, raise_stack


def _loadavg():
    try:
        return os.getloadavg()
    except OSError:
        return ()


def main():
    try:
        binary = cached_binary("bench_compile")
    except OSError as e:
        print(f"bench_compile: {e}", file=sys.stderr)
        return 1
    fd, tmp = tempfile.mkstemp(prefix="qasida-bench_compile-")
    os.close(fd)
    cmd = [binary, "--root", ROOT, "--cwd", os.getcwd(),
           "--python", sys.executable,
           "--tmp", tmp,
           "--platform", platform.platform(),
           "--pyversion", platform.python_version(),
           "--nproc", str(os.cpu_count() or 0),
           "--loadavg", ",".join(
               repr(v) for v in _loadavg()),
           "--ccpath", shutil.which("cc") or "",
           "--home", os.path.expanduser("~"),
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
