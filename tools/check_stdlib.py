#!/usr/bin/env python3
"""Check every module in forge_lang/stdlib/*.fg standalone (require_main=False)."""
import glob
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from forge_lang.checker import check
from forge_lang.compiler import load_program
from forge_lang.errors import ForgeError


def main():
    files = sorted(glob.glob(os.path.join(ROOT, "forge_lang", "stdlib", "*.fg")))
    failures = []
    for path in files:
        name = os.path.basename(path)
        try:
            prog = load_program(path)
            check(prog, require_main=False)
        except (ForgeError, OSError) as exc:
            failures.append((name, str(exc)))
    print(f"stdlib check: {len(files) - len(failures)}/{len(files)} passed")
    if failures:
        for name, msg in failures[:20]:
            print(f"  FAIL {name}: {msg}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
