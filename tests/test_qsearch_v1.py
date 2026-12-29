#!/usr/bin/env python3
"""Tests for Qasida zero-copy mmap SIMD literal searcher (`qsearch.c`).

Verifies under -Wall -Wextra -Wpedantic -fsanitize=address,undefined:
  - Empty file returns 0
  - Missing file returns -1
  - Single-byte and multi-byte literal matching
  - Last line without trailing newline
  - Multiple matches on one line count the LINE only once
  - Multi-threaded line-aligned chunk partitioning (> 1 MB) agrees with 1T
"""

import os
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QSEARCH_C = os.path.join(ROOT, "forge_lang", "runtime", "qsearch.c")


def main():
    with tempfile.TemporaryDirectory(prefix="qasida_qs_") as td:
        binp = os.path.join(td, "qgrep_asan")
        subprocess.run(
            ["cc", "-O1", "-mavx2", "-pthread", "-DQAS_QSEARCH_MAIN",
             "-Wall", "-Wextra", "-Wpedantic",
             "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
             QSEARCH_C, "-o", binp],
            check=True,
        )
        # Empty file
        empty = os.path.join(td, "empty.log")
        open(empty, "wb").close()
        r = subprocess.run([binp, "foo", empty, "4"], capture_output=True, text=True, check=True)
        assert r.stdout.strip() == "0", r.stdout

        # Missing file returns non-zero cleanly
        rm = subprocess.run([binp, "foo", os.path.join(td, "nope.log"), "4"], capture_output=True, text=True, check=False)
        assert rm.returncode != 0

        # Multiple hits per line + no trailing newline + single-byte needle
        small = os.path.join(td, "small.log")
        with open(small, "wb") as f:
            f.write(b"alpha beta alpha\ngamma\ndelta alpha")
        assert subprocess.run([binp, "alpha", small, "1"], capture_output=True, text=True, check=True).stdout.strip() == "2"
        assert subprocess.run([binp, "g", small, "1"], capture_output=True, text=True, check=True).stdout.strip() == "1"
        assert subprocess.run([binp, "zzz", small, "1"], capture_output=True, text=True, check=True).stdout.strip() == "0"

        # > 1 MB multi-threaded boundary parity (1T vs 4T vs 8T)
        big = os.path.join(td, "big.log")
        block = (b"INFO ok line padding 0123456789abcdef\n" * 20) + b"NEEDLE_HIT_TOKEN end\n"
        reps = 3000
        with open(big, "wb") as f:
            f.writelines(block for _ in range(reps))
        for nt in ("1", "4", "8"):
            out = subprocess.run([binp, "NEEDLE_HIT_TOKEN", big, nt], capture_output=True, text=True, check=True).stdout.strip()
            assert out == str(reps), (nt, out, reps)
    print("qsearch_v1: all checks passed (ASan+UBSan, 1T/4T/8T parity)")


if __name__ == "__main__":
    main()
