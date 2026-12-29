#!/usr/bin/env python3
"""Verify hosted qasida-hosted resolves stdlib imports from any CWD on Linux."""

import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOSTED = os.path.join(ROOT, "bin", "qasida-hosted")


def main() -> None:
    if sys.platform != "linux":
        print("hosted_stdlib_cwd_v1: skipped (linux /proc/self/exe test)")
        return
    with tempfile.TemporaryDirectory() as td:
        prog = os.path.join(td, "outside.fg")
        with open(prog, "w", encoding="utf-8") as f:
            f.write(
                'import "map.fg";\n'
                "fn main() -> int {\n"
                "    let mut m: MapStrInt = map_new();\n"
                '    m = map_put(m, "ok", 42);\n'
                '    println(map_get(m, "ok", 0));\n'
                "    return 0;\n"
                "}\n"
            )
        r = subprocess.run(
            [HOSTED, "run", prog],
            cwd=td,
            capture_output=True,
            text=True,
            check=False,
        )
        assert r.returncode == 0, f"rc={r.returncode} stderr={r.stderr}"
        assert r.stdout.strip() == "42", repr(r.stdout)
    print("hosted_stdlib_cwd_v1: PASS (stdlib import resolved from outside CWD)")


if __name__ == "__main__":
    main()
