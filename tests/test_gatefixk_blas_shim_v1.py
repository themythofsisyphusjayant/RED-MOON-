#!/usr/bin/env python3
"""Own test: the --blas shim must survive runtime body edits.

Regression (1 Jan 2027): the shim replaced the runtime's
forge_parallel_matmul by exact whole-body text match. The
perf slice added one line to that body
(`forge_ever_spawned = 1;`), the match silently stopped
applying, and --blas became a no-op that still linked BLAS
but dropped the undersized-matrix bounds check
(test_blas_v1 failed in CI: undersized input printed a
result instead of aborting).

Pinned here:
- the shim applies to the current runtime header text and
  installs the CBLAS call plus the bounds check;
- the shim still applies when the runtime body gains extra
  lines (body drift must not disable it again);
- a missing definition raises ForgeError instead of
  silently keeping the threaded implementation.

Run: python3 tests/test_gatefixk_blas_shim_v1.py
Exit 0 iff every case passes.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from forge_lang.compiler import _BLAS_MATMUL_SIG, _apply_blas_shim
from forge_lang.errors import ForgeError

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"PASS {name}")
    else:
        print(f"FAIL {name} {detail}")
        FAILURES.append(name)


def main():
    with open(os.path.join(ROOT, "forge_lang", "runtime", "native.h"),
              encoding="utf-8") as fh:
        header = fh.read()
    check("runtime defines forge_parallel_matmul once",
          header.count(_BLAS_MATMUL_SIG) == 1,
          f"count={header.count(_BLAS_MATMUL_SIG)}")

    out = _apply_blas_shim(header)
    check("shim installs cblas_dgemm call",
          "cblas_dgemm(101, 111, 111" in out)
    check("shim installs undersized bounds check",
          "matrix smaller than n*n" in out)
    check("shim removes threaded matmul body",
          "forge_mat_worker" in out
          and out.count(_BLAS_MATMUL_SIG) == 1
          and "pthread_create(&th[i], NULL, forge_mat_worker"
          not in out)

    drifted = header.replace(
        _BLAS_MATMUL_SIG,
        _BLAS_MATMUL_SIG
        + "    /* future runtime line */\n"
        + "    forge_ever_spawned = 1;\n",
        1)
    out2 = _apply_blas_shim(drifted)
    check("shim survives runtime body drift",
          "cblas_dgemm(101, 111, 111" in out2
          and "future runtime line" not in out2)

    try:
        _apply_blas_shim("int main(void) { return 0; }\n")
        check("missing definition raises", False, "no exception")
    except ForgeError as exc:
        check("missing definition raises",
              "forge_parallel_matmul" in str(exc), str(exc))

    if FAILURES:
        print(f"FAIL: {len(FAILURES)} case(s) failed")
        return 1
    print("PASS: --blas shim applies by signature, fails loudly")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
