#!/usr/bin/env python3
"""Compile-time benchmark for the Qasida compilers.

Measures wall-clock time to compile real programs with both
compilers (hosted = default dispatch, Python = --python), in
three modes:

  check  type-check only          (forge.py check FILE)
  emit   check + emit C to stdout (forge.py emit FILE)
  build  emit + cc -O2 to binary  (forge.py build FILE -o OUT)

each cold-cache and warm-cache. "Cold" clears /tmp/qasida_cache
(the hosted compiler's emitted-C cache) before the timed run;
"warm" runs the same command once untimed first, so the cache
is populated exactly as a repeat edit-compile cycle would find
it. (The Python compiler has no cache; cold/warm is measured
anyway so the two compilers stay directly comparable.)

Runs are interleaved: each repetition round walks every
(program, compiler, mode, cache) cell in a rotated order, so
slow machine drift is spread across cells instead of landing
on whichever cell ran last. Report is median + min per cell.

Usage:
    python3 tools/bench_compile.py [--reps N] [--json OUT]
                                   [--programs a.fg,b.fg]
                                   [--modes check,emit,build]

Run from the repository root: hosted stdlib imports resolve
relative to the working directory. Numbers from a shared or
loaded machine are noisy; the doc that publishes a baseline
(docs/COMPILE_TIME.md) records the machine and load caveats
alongside the table. This script never edits sources; build
outputs go to a temporary directory.
"""
import argparse
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = "/tmp/qasida_cache"

DEFAULT_PROGRAMS = [
    "tools/bench_vs/fib.fg",        # small, no imports
    "tools/bench_vs/matmul.fg",     # bench_vs kernel, no imports
    "examples/contracts_demo.fg",   # stdlib import + contracts
    "examples/effects_demo.fg",     # effect declarations
    "examples/hello2.fg",           # minimal program
]


def machine_info():
    info = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "nproc": os.cpu_count(),
    }
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    info["mem_total_kb"] = int(line.split()[1])
                    break
    except OSError:
        pass
    try:
        info["loadavg"] = list(os.getloadavg())
    except OSError:
        pass
    cc = shutil.which("cc")
    if cc:
        try:
            out = subprocess.run([cc, "--version"], capture_output=True,
                                 text=True, timeout=30, check=False)
            info["cc"] = out.stdout.splitlines()[0] if out.stdout else cc
        except (OSError, subprocess.SubprocessError):
            info["cc"] = cc
    return info


def command_for(compiler, mode, program, out_path, extra_hosted):
    cmd = [sys.executable, os.path.join(REPO, "forge.py")]
    env = None
    if compiler == "python":
        cmd.append("--python")
    elif compiler in extra_hosted:
        env = dict(os.environ)
        env["QASIDA_HOSTED_BIN"] = extra_hosted[compiler]
    cmd.append(mode)
    cmd.append(program)
    if mode == "build":
        cmd += ["-o", out_path]
    return cmd, env


def run_once(cmd, env=None):
    start = time.perf_counter()
    r = subprocess.run(cmd, cwd=REPO, capture_output=True, timeout=900,
                       env=env, check=False)
    elapsed = time.perf_counter() - start
    return elapsed, r.returncode, len(r.stdout), r.stderr[-500:]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--json", default=None, help="write raw results here")
    ap.add_argument("--programs", default=None,
                    help="comma-separated repo-relative .fg paths")
    ap.add_argument("--modes", default="check,emit,build")
    ap.add_argument("--compilers", default="hosted,python")
    ap.add_argument("--extra-hosted", action="append", default=[],
                    metavar="LABEL=PATH",
                    help="extra hosted binary variant, e.g. for "
                         "interleaved before/after measurement; "
                         "LABEL then names a --compilers entry")
    args = ap.parse_args()
    extra_hosted = {}
    for item in args.extra_hosted:
        label, _, path = item.partition("=")
        extra_hosted[label] = os.path.abspath(os.path.expanduser(path))

    programs = (args.programs.split(",") if args.programs
                else DEFAULT_PROGRAMS)
    modes = args.modes.split(",")
    compilers = args.compilers.split(",")
    for p in programs:
        if not os.path.isfile(os.path.join(REPO, p)):
            print(f"missing program: {p}", file=sys.stderr)
            return 1

    cells = [(p, c, m, cache)
             for p in programs for c in compilers
             for m in modes for cache in ("cold", "warm")]
    samples = {cell: [] for cell in cells}
    failures = []

    print(f"machine: {json.dumps(machine_info())}")
    print(f"cells: {len(cells)}  reps: {args.reps}  "
          f"total timed runs: {len(cells) * args.reps}")

    with tempfile.TemporaryDirectory(prefix="qasida_bench_compile_") as td:
        out_path = os.path.join(td, "bench_out")
        for rep in range(args.reps):
            # Rotate cell order each round so drift is shared.
            k = (rep * 7) % len(cells)
            order = cells[k:] + cells[:k]
            for cell in order:
                program, compiler, mode, cache = cell
                cmd, env = command_for(compiler, mode, program,
                                       out_path, extra_hosted)
                if cache == "cold":
                    shutil.rmtree(CACHE_DIR, ignore_errors=True)
                else:
                    # Prime exactly as a repeat compile would.
                    _, rc, _, err = run_once(cmd, env)
                    if rc != 0:
                        failures.append((cell, "prime", rc, err))
                        continue
                elapsed, rc, _out_len, err = run_once(cmd, env)
                if rc != 0:
                    failures.append((cell, "timed", rc, err))
                    print(f"FAIL {cell} rc={rc}: {err!r}", file=sys.stderr)
                    continue
                samples[cell].append(elapsed)
            print(f"rep {rep + 1}/{args.reps} done", flush=True)

    rows = []
    for cell in cells:
        vals = samples[cell]
        if not vals:
            continue
        rows.append({
            "program": cell[0], "compiler": cell[1], "mode": cell[2],
            "cache": cell[3], "n": len(vals),
            "median_s": statistics.median(vals),
            "min_s": min(vals),
            "samples_s": vals,
        })

    print("\n| program | compiler | mode | cache | median | min | n |")
    print("|---|---|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['program']} | {r['compiler']} | {r['mode']} | "
              f"{r['cache']} | {r['median_s'] * 1000:.0f} ms | "
              f"{r['min_s'] * 1000:.0f} ms | {r['n']} |")

    if args.json:
        with open(args.json, "w") as f:
            json.dump({"machine": machine_info(), "reps": args.reps,
                       "rows": rows,
                       "failures": [str(x) for x in failures]}, f, indent=1)
        print(f"\nraw results: {args.json}")
    if failures:
        print(f"{len(failures)} failed runs", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
