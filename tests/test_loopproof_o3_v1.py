#!/usr/bin/env python3
"""Tests for O3 array-element magnitude tracking & bounded-loop additive
accumulator overflow elision in forge_lang/loopproof.py.

Checks both:
  - Positive elision (forge_add / forge_mul dropped in safe mode when proven)
  - Soundness negatives (checks MUST remain when overflow, aliasing,
    IndexAssign mutation, or unproven % dividends exist)
"""

import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORGE = os.path.join(ROOT, "forge.py")


def _emit(src, td):
    path = os.path.join(td, "prog.fg")
    with open(path, "w", encoding="utf-8") as f:
        f.write(src)
    r = subprocess.run(
        [sys.executable, FORGE, "--python", "emit", path],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert r.returncode == 0, f"emit failed: {r.stderr}"
    return r.stdout


def _run(src, td):
    path = os.path.join(td, "prog.fg")
    with open(path, "w", encoding="utf-8") as f:
        f.write(src)
    return subprocess.run(
        [sys.executable, FORGE, "--python", "run", path],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )


def _main_c(emitted):
    return emitted[emitted.index("int main("):]


def main():
    with tempfile.TemporaryDirectory(prefix="qasida_o3_") as td:
        # 1. Positive: bounded push(% 2147483647) + bounded while sum accumulator.
        pos_src = (
            "fn main() -> int {\n"
            "    let mut xs: [int] = [];\n"
            "    let mut x: int = 42;\n"
            "    let mut i: int = 0;\n"
            "    while i < 100 {\n"
            "        x = (x * 1103515245 + 12345) % 2147483647;\n"
            "        push(xs, x);\n"
            "        i = i + 1;\n"
            "    }\n"
            "    let mut total: int = 0;\n"
            "    i = 0;\n"
            "    while i < 100 {\n"
            "        total = total + xs[i] * 3 + xs[i] % 7;\n"
            "        i = i + 1;\n"
            "    }\n"
            "    println(total);\n"
            "    return 0;\n"
            "}\n"
        )
        c = _emit(pos_src, td)
        assert "total = ((total + (__lp_data_0[i] * 3LL)) + (__lp_data_0[i] % 7LL));" in c, c[-800:]

        # 2. Negative: accumulator CAN overflow int64 -> forge_add MUST stay.
        ovf_src = (
            "fn main() -> int {\n"
            "    let mut xs: [int] = [];\n"
            "    let mut i: int = 0;\n"
            "    while i < 10 {\n"
            "        push(xs, 900000000000000000);\n"
            "        i = i + 1;\n"
            "    }\n"
            "    let mut total: int = 0;\n"
            "    i = 0;\n"
            "    while i < 11 {\n"
            "        total = total + xs[i];\n"
            "        i = i + 1;\n"
            "    }\n"
            "    println(total);\n"
            "    return 0;\n"
            "}\n"
        )
        c_ovf = _emit(ovf_src, td)
        assert "forge_add_loc(total" in c_ovf, c_ovf[-600:]

        # 3. Negative: IndexAssign mutates xs -> element bound invalidated, trap fires.
        idx_mut_src = (
            "fn main() -> int {\n"
            "    let mut xs: [int] = [];\n"
            "    let mut i: int = 0;\n"
            "    while i < 4 {\n"
            "        push(xs, 1);\n"
            "        i = i + 1;\n"
            "    }\n"
            "    xs[0] = 9000000000000000000;\n"
            "    let mut total: int = 0;\n"
            "    i = 0;\n"
            "    while i < 4 {\n"
            "        total = total + xs[i] * 10;\n"
            "        i = i + 1;\n"
            "    }\n"
            "    println(total);\n"
            "    return 0;\n"
            "}\n"
        )
        c_mut = _emit(idx_mut_src, td)
        assert "forge_mul_loc(" in c_mut and "forge_add_loc(total" in c_mut, c_mut[-700:]
        r_mut = _run(idx_mut_src, td)
        assert r_mut.returncode != 0 and "overflow" in r_mut.stderr.lower(), (
            r_mut.returncode, r_mut.stdout, r_mut.stderr,
        )

        # 4. Negative: aliased array passed to helper -> element bound invalidated.
        alias_src = (
            "fn bump(a: [int]) -> int { return len(a); }\n"
            "fn main() -> int {\n"
            "    let mut xs: [int] = [];\n"
            "    let mut i: int = 0;\n"
            "    while i < 4 {\n"
            "        push(xs, 5);\n"
            "        i = i + 1;\n"
            "    }\n"
            "    let _n: int = bump(xs);\n"
            "    let mut total: int = 0;\n"
            "    i = 0;\n"
            "    while i < 4 {\n"
            "        total = total + xs[i];\n"
            "        i = i + 1;\n"
            "    }\n"
            "    println(total);\n"
            "    return 0;\n"
            "}\n"
        )
        c_alias = _emit(alias_src, td)
        assert "forge_add_loc(total" in c_alias, c_alias[-600:]

        # 5. Negative: unproven dividend inside % must keep its own check!
        pct_src = (
            "fn main() -> int {\n"
            "    let mut xs: [int] = [];\n"
            "    let mut i: int = 0;\n"
            "    while i < 4 {\n"
            "        push(xs, 11);\n"
            "        i = i + 1;\n"
            "    }\n"
            "    let mut total: int = 0;\n"
            "    i = 0;\n"
            "    while i < 4 {\n"
            "        total = total + (xs[i] * 900000000000000000) % 7;\n"
            "        i = i + 1;\n"
            "    }\n"
            "    println(total);\n"
            "    return 0;\n"
            "}\n"
        )
        c_pct = _emit(pct_src, td)
        body_pct = _main_c(c_pct)
        seg = body_pct[body_pct.rindex("total = "):body_pct.rindex("total = ") + 200]
        assert "forge_mul_loc(" in seg, seg
        r_pct = _run(pct_src, td)
        assert r_pct.returncode != 0 and "overflow" in r_pct.stderr.lower(), (
            r_pct.returncode, r_pct.stdout, r_pct.stderr,
        )

        # 6. Hosted O3 parity: same plain loop emitted by the hosted compiler.
        pos_path = os.path.join(td, "pos_hosted.fg")
        with open(pos_path, "w", encoding="utf-8") as f:
            f.write(pos_src)
        rh = subprocess.run(
            [sys.executable, FORGE, "emit", pos_path],
            cwd=ROOT, capture_output=True, text=True, check=False,
        )
        assert rh.returncode == 0, rh.stderr
        assert "total = ((total + (__lp_data_0[i] * 3LL)) + (__lp_data_0[i] % 7LL));" in rh.stdout, (
            rh.stdout[-800:]
        )

        # 7. Soundness regression: INT64_MIN / -1 MUST trap on BOTH compilers
        #    (previously hosted DBM capped 0 -> INT_MIN to INT_MAX and emitted raw a / b).
        min_div_src = (
            "fn main() -> int {\n"
            "    let a: int = -9223372036854775807 - 1;\n"
            "    let b: int = -1;\n"
            "    println(a / b);\n"
            "    return 0;\n"
            "}\n"
        )
        min_path = os.path.join(td, "min_div.fg")
        with open(min_path, "w", encoding="utf-8") as f:
            f.write(min_div_src)
        for label, extra in (("hosted", ()), ("python", ("--python",))):
            rm = subprocess.run(
                [sys.executable, FORGE, *extra, "run", min_path],
                cwd=ROOT, capture_output=True, text=True, check=False,
            )
            assert rm.returncode != 0 and "overflow" in rm.stderr.lower(), (
                label, rm.returncode, rm.stdout, rm.stderr,
            )

    print("loopproof_o3_v1: all checks passed")


if __name__ == "__main__":
    main()
