#!/usr/bin/env python3
"""Distributed training demo (Top-500 #438): two
worker processes.

Launcher only (the named Python exception): the
implementation is Qasida,
``forge_lang/tools_qasida/dist_train_demo.fg``
(coordinator, workers, gradients, all-reduce mean,
SGD, and reporting live there). This module
builds/caches that program via the shared bootstrap
launcher and forwards the values Qasida cannot read
itself (its own binary path for spawning workers, a
free port, a per-run token, a scratch prefix) plus
argv; it holds no tool logic.

Usage: python3 tools/dist_train_demo.py [--rounds N]
"""

import os
import secrets
import socket
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from forge_lang.bootstrap_launcher import cached_binary, raise_stack


def main():
    try:
        binary = cached_binary("dist_train_demo")
    except OSError as e:
        print(f"dist_train_demo: {e}", file=sys.stderr)
        return 1
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    fd, tmp = tempfile.mkstemp(
        prefix="qasida-dist_train_demo-")
    os.close(fd)
    cmd = [binary, "--self", binary,
           "--port", str(port),
           "--token", secrets.token_hex(8),
           "--tmp", tmp, "--", *sys.argv[1:]]
    raise_stack()
    try:
        return subprocess.run(cmd, check=False).returncode
    finally:
        for suffix in ("", ".w0.done", ".w1.done"):
            try:
                os.unlink(tmp + suffix)
            except OSError:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
