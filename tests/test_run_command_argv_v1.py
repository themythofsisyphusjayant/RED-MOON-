#!/usr/bin/env python3
"""Tests for shell-free `run_command_argv(prog: str, args: [str]) -> int`."""

import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORGE = os.path.join(REPO, "forge.py")


def _run(*cmd):
    return subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, check=False)


def main():
    with tempfile.TemporaryDirectory(prefix="qasida_argv_") as td:
        marker = os.path.join(td, "pwned")
        prog = os.path.join(td, "argv_test.fg")
        with open(prog, "w", encoding="utf-8") as f:
            f.write(
                "fn main() -> int {\n"
                f'    let rc: int = run_command_argv("/bin/echo", ["ok; touch {marker}"]);\n'
                "    println(rc);\n"
                "    let rc2: int = run_command_argv(\"/bin/sh\", [\"-c\", \"exit 7\"]);\n"
                "    println(rc2);\n"
                "    return 0;\n"
                "}\n"
            )
        for label, prefix in (("python", ("--python",)), ("hosted", ())):
            r = _run(sys.executable, FORGE, *prefix, "run", prog)
            assert r.returncode == 0, f"{label} failed: {r.stderr}"
            lines = r.stdout.strip().splitlines()
            assert lines[0] == f"ok; touch {marker}", (label, lines)
            assert lines[1:] == ["0", "7"], (label, lines)
            assert not os.path.exists(marker), f"{label} executed shell metacharacter!"

        bad = os.path.join(td, "bad_argv.fg")
        with open(bad, "w", encoding="utf-8") as f:
            f.write('fn main() -> int { return run_command_argv("/bin/echo", "nope"); }\n')
        for label, prefix in (("python", ("--python",)), ("hosted", ())):
            rb = _run(sys.executable, FORGE, *prefix, "check", bad)
            assert rb.returncode != 0 and "run_command_argv()" in rb.stderr, (label, rb.stderr)
    print("run_command_argv_v1: all checks passed")


if __name__ == "__main__":
    main()
