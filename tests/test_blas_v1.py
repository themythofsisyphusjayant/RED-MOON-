#!/usr/bin/env python3
"""Verify opt-in CBLAS matmul acceleration (--blas / QASIDA_BLAS=1)."""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORGE = os.path.join(ROOT, "forge.py")

SRC = """
fn main() -> int {
    let a: [float] = [1.0, 2.0, 3.0, 4.0];
    let b: [float] = [5.0, 6.0, 7.0, 8.0];
    let c: [float] = parallel_matmul(a, b, 2);
    println(c[0], c[1], c[2], c[3]);
    let mut big_a: [float] = [];
    let mut big_b: [float] = [];
    let n: int = 128;
    let mut i: int = 0;
    while i < n * n {
        push(big_a, ((i % 13) as float) * 0.1);
        push(big_b, ((i % 7) as float) * 0.1);
        i = i + 1;
    }
    let t0: int = clock_micros();
    let d: [float] = parallel_matmul(big_a, big_b, n);
    let t1: int = clock_micros();
    println("d0 =", d[0], "us =", t1 - t0);
    return 0;
}
"""

BAD_SRC = """
fn main() -> int {
    let a: [float] = [1.0, 2.0];
    let b: [float] = [3.0, 4.0];
    let c: [float] = parallel_matmul(a, b, 2);
    println(c[0]);
    return 0;
}
"""


def main():
    sys.path.insert(0, ROOT)
    from forge_lang.dispatch import _decide
    assert _decide(["build", "--blas", "x.fg"])[0] == "python"
    assert _decide(["run", "--blas", "x.fg"])[0] == "python"

    with tempfile.TemporaryDirectory(prefix="qasida_blas_") as td:
        fg = os.path.join(td, "m.fg")
        bad = os.path.join(td, "bad.fg")
        with open(fg, "w", encoding="utf-8") as f:
            f.write(SRC)
        with open(bad, "w", encoding="utf-8") as f:
            f.write(BAD_SRC)
        r_ref = subprocess.run([sys.executable, FORGE, "--python", "run", fg],
                               capture_output=True, text=True, cwd=ROOT, check=False)
        assert r_ref.returncode == 0, r_ref.stderr
        r_blas = subprocess.run([sys.executable, FORGE, "run", "--blas", fg],
                                capture_output=True, text=True, cwd=ROOT, check=False)
        assert r_blas.returncode == 0, r_blas.stderr
        ref_lines = r_ref.stdout.strip().splitlines()
        blas_lines = r_blas.stdout.strip().splitlines()
        assert ref_lines[0] == "19 22 43 50", ref_lines
        assert blas_lines[0] == "19 22 43 50", blas_lines
        # Bounds check: undersized input must abort cleanly under --blas.
        r_bad = subprocess.run([sys.executable, FORGE, "run", "--blas", bad],
                               capture_output=True, text=True, cwd=ROOT, check=False)
        assert r_bad.returncode != 0 and "smaller than n*n" in r_bad.stderr, \
            (r_bad.returncode, r_bad.stdout, r_bad.stderr)
        print("ref :", ref_lines[1])
        print("blas:", blas_lines[1])
    print("PASS: --blas matches reference, enforces bounds check, and dispatches cleanly")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
