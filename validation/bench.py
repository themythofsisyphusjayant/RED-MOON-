#!/usr/bin/env python3
"""Benchmarks: Qasida (compiled binary) vs CPython.

Methodology: Qasida programs are built once with `qasida build`
(compile time excluded, reported separately), then each program
runs N times; the median wall time is reported. Python runs the
equivalent .py with the current interpreter. Outputs must match
exactly or the benchmark is reported as failed, not timed.

These are three small programs on one machine. They do not show
Qasida beats C, Rust or Go, and no such claim is made.

Usage: python3 validation/bench.py [--runs N]
"""

import argparse
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BENCHES = ["array_sum", "fib", "string_build"]


def timed(cmd, runs):
    times, out = [], None
    for _ in range(runs):
        start = time.perf_counter()
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=120, check=False)
        times.append(time.perf_counter() - start)
        out = proc.stdout.strip()
        if proc.returncode != 0:
            return None, out, proc.stderr.strip()[:200]
    return statistics.median(times), out, ""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    exe = os.environ.get("QASIDA") or shutil.which("qasida")
    if not exe:
        print("FAIL: `qasida` not found. Run: pip install qasida==3.0.1")
        return 2
    print(f"machine: {platform.machine()} {platform.system()} "
          f"{platform.release()}, python {platform.python_version()}, "
          f"runs per program: {args.runs} (median reported)")
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        for name in BENCHES:
            src = os.path.join(HERE, "bench", name + ".fg")
            binary = os.path.join(tmp, name)
            start = time.perf_counter()
            build = subprocess.run([exe, "build", src, "-o", binary],
                                   capture_output=True, text=True,
                                   timeout=180, check=False)
            build_s = time.perf_counter() - start
            if build.returncode != 0:
                print(f"FAIL {name}: build failed: "
                      f"{build.stderr.strip()[:200]}")
                ok = False
                continue
            q_time, q_out, q_err = timed([binary], args.runs)
            p_time, p_out, p_err = timed(
                [sys.executable, os.path.join(HERE, "bench", name + ".py")],
                args.runs)
            if q_time is None or p_time is None or q_out != p_out:
                print(f"FAIL {name}: output mismatch or error "
                      f"qasida={q_out!r} python={p_out!r} "
                      f"{q_err} {p_err}")
                ok = False
                continue
            ratio = p_time / q_time if q_time > 0 else float("inf")
            print(f"{name}: qasida {q_time * 1000:.1f} ms, "
                  f"python {p_time * 1000:.1f} ms, "
                  f"python/qasida = {ratio:.1f}x, "
                  f"build {build_s:.1f} s, output {q_out!r}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
