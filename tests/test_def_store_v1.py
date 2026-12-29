#!/usr/bin/env python3
"""Tests for definition-addressed incremental checking (`forge_lang/def_store.py`).

Verifies:
  1. Cold check checks every function (0 cached).
  2. Unchanged re-check hits 100% cache (0 rechecked).
  3. Inserting blank lines / comments invalidates ZERO functions.
  4. Editing ONE function body re-checks ONLY that function (callers stay cached).
  5. Editing a function's SIGNATURE re-checks that function AND its callers,
     leaving unrelated functions cached.
  6. Cached errors are still reported on subsequent runs until fixed.
  7. Live CLI `--def-incremental` JSON output + timing on a real multi-function file.
"""

import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from forge_lang.def_store import check_file_def_incremental

BASE = """fn alpha(x: int) -> int {
    return x + 1;
}

fn beta(y: int) -> int {
    return alpha(y) * 2;
}

fn gamma(z: int) -> int {
    return z - 3;
}

fn main() -> int {
    println(beta(5) + gamma(10));
    return 0;
}
"""


def main():
    with tempfile.TemporaryDirectory(prefix="qasida_defstore_") as td:
        store_dir = os.path.join(td, "store")
        os.environ["QASIDA_DEF_STORE"] = store_dir
        path = os.path.join(td, "prog.fg")
        with open(path, "w", encoding="utf-8") as f:
            f.write(BASE)

        # 1. Cold check: 4/4 rechecked, 0 cached.
        r1 = check_file_def_incremental(path)
        assert r1["ok"] and r1["rechecked"] == 4 and r1["cached"] == 0, r1

        # 2. Warm check: 0/4 rechecked, 4 cached.
        r2 = check_file_def_incremental(path)
        assert r2["ok"] and r2["rechecked"] == 0 and r2["cached"] == 4, r2

        # 3. Line shift + comment: 0/4 rechecked, 4 cached!
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n// shifted header comment\n\n" + BASE)
        r3 = check_file_def_incremental(path)
        assert r3["ok"] and r3["rechecked"] == 0 and r3["cached"] == 4, r3

        # 4. Body-only edit in gamma: ONLY 1/4 rechecked!
        gamma_edited = BASE.replace("return z - 3;", "return z - 4;")
        with open(path, "w", encoding="utf-8") as f:
            f.write(gamma_edited)
        r4 = check_file_def_incremental(path)
        assert r4["ok"] and r4["rechecked"] == 1 and r4["cached"] == 3, r4

        # 5. Signature edit in alpha: alpha + beta (caller) rechecked, gamma + main cached!
        with open(path, "w", encoding="utf-8") as f:
            f.write(gamma_edited.replace("fn alpha(x: int) -> int", "fn alpha(x: int, k: int) -> int"))
        r5 = check_file_def_incremental(path)
        assert not r5["ok"] and r5["rechecked"] == 2 and r5["cached"] == 2, r5

        # 6. Cached error still fails on unchanged re-run.
        r6 = check_file_def_incremental(path)
        assert not r6["ok"] and r6["rechecked"] == 0 and r6["cached"] == 4, r6

        # 7. CLI JSON flag works end-to-end.
        with open(path, "w", encoding="utf-8") as f:
            f.write(BASE)
        env = dict(os.environ, QASIDA_DEF_STORE=store_dir)
        rc = subprocess.run(
            [sys.executable, os.path.join(ROOT, "forge.py"), "--python",
             "check", "--def-incremental", "--error-format", "json", path],
            cwd=ROOT, capture_output=True, text=True, env=env, check=False,
        )
        assert rc.returncode == 0, rc.stderr
        payload = json.loads(rc.stdout)
        assert payload["ok"] and payload["total"] == 4, payload
        assert "def-store:" in rc.stderr, rc.stderr

    print("def_store_v1: all checks passed")


if __name__ == "__main__":
    main()
