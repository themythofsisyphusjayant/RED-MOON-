#!/usr/bin/env python3
"""Tests for forge_lang/runtime/qjson.c under ASan+UBSan+-Wpedantic."""

import json
import os
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "forge_lang", "runtime", "qjson.c")


def main() -> None:
    with tempfile.TemporaryDirectory() as td:
        binp = os.path.join(td, "qjson")
        subprocess.run(
            [
                "cc", "-O2", "-fsanitize=address,undefined",
                "-Wall", "-Wextra", "-Wpedantic",
                "-DQAS_QJSON_MAIN", SRC, "-o", binp,
            ],
            check=True,
        )
        # Escaped quotes, nested objects with decoy keys, negatives, false/true flags
        edge = os.path.join(td, "edge.json")
        with open(edge, "w", encoding="utf-8") as f:
            f.write(
                '[{"name": "a\\\"b\\\\", "nested": {"score": 999, "active": true}, '
                '"score": -5, "active": true}, {"active": false, "score": 100}, '
                '{"score": 47, "active": true}]'
            )
        r = subprocess.run([binp, edge, "score", "active"], capture_output=True, text=True, check=True)
        assert r.stdout.strip() == "42", r.stdout

        # Empty file -> 0
        empty = os.path.join(td, "empty.json")
        open(empty, "wb").close()
        r = subprocess.run([binp, empty, "score", "active"], capture_output=True, text=True, check=True)
        assert r.stdout.strip() == "0", r.stdout

        # 10K generated objects match Python sum
        big = os.path.join(td, "big.json")
        items = [{"id": i, "name": f"u_{i}", "score": (i * 37) % 1000, "active": (i % 3 == 0)} for i in range(10000)]
        with open(big, "w", encoding="utf-8") as f:
            json.dump(items, f)
        want = sum(x["score"] for x in items if x["active"])
        r = subprocess.run([binp, big, "score", "active"], capture_output=True, text=True, check=True)
        assert r.stdout.strip() == str(want), (r.stdout, want)

        # Typed QasJsonRow (--decode with 24B SSO QasFStr) matches exact sum
        rd = subprocess.run([binp, "--decode", big], capture_output=True, text=True, check=True)
        assert rd.stdout.strip() == str(want), (rd.stdout, want)
        rde = subprocess.run([binp, "--decode", edge], capture_output=True, text=True, check=True)
        assert rde.stdout.strip() == "42", rde.stdout

        # Missing file returns non-zero
        rm = subprocess.run([binp, os.path.join(td, "missing.json")], capture_output=True, text=True, check=False)
        assert rm.returncode != 0
    print("qjson_v1: all checks passed (ASan+UBSan+Wpedantic)")


if __name__ == "__main__":
    main()
