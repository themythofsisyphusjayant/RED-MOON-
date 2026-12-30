"""`qasida lint` launcher (the named Python exception).

The implementation is Qasida: ``tools_qasida/lint.fg`` holds
rules W001-W006, ``[lint] allow`` config, ``--fix`` edits,
human/JSON output, and exit codes. This module has no lint
logic; it builds/caches that program via the shared bootstrap
launcher and forwards argv.
"""

import os
import subprocess
import sys

from .bootstrap_launcher import STDLIB, cached_binary, raise_stack


def _cache_bin():  # kept for tests/callers of the old launcher
    return cached_binary("lint")


def run_lint(files, json_output=False, fix=False, allow=(),
             library=False):
    """Run the Qasida lint implementation; return its exit code."""
    try:
        binary = cached_binary("lint")
    except OSError as e:
        print(f"qasida lint: {e}", file=sys.stderr)
        return 1
    cmd = [binary, "--stdlib", STDLIB, "--cwd", os.getcwd()]
    if json_output:
        cmd.append("--json")
    if fix:
        cmd.append("--fix")
    if library:
        cmd.append("--lib")
    for code in allow:
        cmd += ["--allow", code]
    cmd += ["--", *files]
    raise_stack()
    return subprocess.run(cmd, check=False).returncode
