"""`qasida daemon` launcher (the named Python exception).

The implementation is Qasida: ``tools_qasida/daemon.fg`` holds
the JSON-lines protocol, request validation, the in-memory LRU
cache, hit/miss accounting, and response shaping. This module
has no daemon logic; it builds/caches that program via the
shared bootstrap launcher and forwards stdin/stdout. On a cache
miss the Qasida daemon delegates to one ``check --incremental
--error-format json`` invocation (argv prefix forwarded below).
"""

import os
import subprocess
import sys

from . import __version__ as VERSION
from .bootstrap_launcher import CLI, cache_dir, cached_binary
from .bootstrap_launcher import raise_stack


def _cache_bin():  # kept for tests/callers of the old launcher
    return cached_binary("daemon")


def serve(stdin=None, stdout=None):
    """Run the Qasida daemon; return its exit code."""
    try:
        binary = cached_binary("daemon")
    except OSError as e:
        print(f"qasida daemon: {e}", file=sys.stderr)
        return 1
    tmp = os.path.join(cache_dir(),
                       f"daemon-cold-{os.getpid()}.json")
    cmd = [binary, "--version", VERSION, "--cwd", os.getcwd(),
           "--tmp", tmp, "--stdout", "/dev/stdout", "--",
           *CLI, "check", "--incremental",
           "--error-format", "json"]
    raise_stack()
    try:
        return subprocess.run(cmd, stdin=stdin, stdout=stdout,
                              check=False).returncode
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
