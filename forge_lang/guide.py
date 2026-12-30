"""`qasida guide` launcher (the named Python exception).

The implementation is Qasida: ``tools_qasida/guide.fg`` holds
the one-screen guide text and the live stdlib module count.
This module has no guide logic or text; it builds/caches that
program via the shared bootstrap launcher, forwards the
stdlib path, and returns its stdout for the CLI to print.
"""

import subprocess

from .bootstrap_launcher import STDLIB, cached_binary, raise_stack


def _cache_bin():  # kept for tests/callers of the old launcher
    return cached_binary("guide")


def guide_text():
    """Return the Qasida guide program's exact stdout."""
    binary = cached_binary("guide")
    raise_stack()
    proc = subprocess.run([binary, "--stdlib", STDLIB],
                          capture_output=True, text=True,
                          check=False)
    if proc.returncode != 0:
        raise OSError("qasida guide program failed: "
                      + (proc.stderr or proc.stdout).strip())
    return proc.stdout
