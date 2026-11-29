#!/usr/bin/env python3
"""simulate_cu.py — run an emitted .cu on the CPU via the stub runtime.

Usage:
    python3 tools/simulate_cu.py <file.cu> [-o <binary>] [--run]
        [--define NAME=VALUE ...] [--no-run] [--keep-c]

The local VM has no GPU and no nvcc, so an emitted .cu cannot be
compiled directly. This tool:
  1. Reads the .cu.
  2. Rewrites each kernel launch
         name<<<blocks, threads>>>(args);
     into a serial loop over every thread in the grid:
         { forge_dim3 _g = {blocks, 1, 1};
           forge_dim3 _b = {threads, 1, 1};
           for (unsigned _bx = 0; _bx < blocks; ++_bx)
             for (unsigned _tx = 0; _tx < threads; ++_tx) {
               blockIdx.x = _bx; threadIdx.x = _tx;
               blockDim = _b; gridDim = _g;
               name(args); } }
     (v1 kernels are 1-D: only .x is used. The rewrite handles
     <<<expr, expr>>> with balanced parentheses; a launch whose
     grid/block expressions contain <<< or a string is rejected.)
  3. Prepends the stub header (tools/forge_cuda_stub.h, which
     defines threadIdx/blockIdx/blockDim/gridDim + the cuda* API
     as plain host calls) and a TU-local definition of those
     globals, replacing the `#include <cuda_runtime.h>` line.
  4. Compiles with gcc -ffp-contract=off (matches nvcc
     -fmad=false: no fused multiply-add, so the simulated result
     is bit-exact vs the CPU reference — a fused op would change
     rounding and hide real bugs).
  5. Runs the binary (unless --no-run) and prints its output.

What a passing run proves: the emitted kernel logic computes
the right values, in the right order, with the right copies.
What it does NOT prove: that nvcc accepts the .cu, or that a
real T4 executes it — that is the pending hardware gate on
Kaggle (see ~/workspace/goals/qasida-on-gpu/PHASE1_LAUNCH.md).
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile

STUB_INCLUDE = '#include "forge_cuda_stub.h"'
GLOBALS = (
    "forge_dim3 threadIdx = {0, 0, 0};\n"
    "forge_dim3 blockIdx = {0, 0, 0};\n"
    "forge_dim3 blockDim = {0, 0, 0};\n"
    "forge_dim3 gridDim = {0, 0, 0};\n"
)


def _find_matching(text, start, open_c="(", close_c=")"):
    """Index of the close char matching the open char at start."""
    depth = 0
    for i in range(start, len(text)):
        c = text[i]
        if c == open_c:
            depth += 1
        elif c == close_c:
            depth -= 1
            if depth == 0:
                return i
    raise ValueError("unbalanced %s in .cu text" % open_c)


def rewrite_launches(src):
    """Rewrite every <<<grid, block>>>(args) launch into a serial loop."""
    out = []
    i = 0
    n = len(src)
    while True:
        j = src.find("<<<", i)
        if j < 0:
            out.append(src[i:])
            break
        # The launch is <name><<<grid, block>>>(args); — find the name
        # end (the identifier immediately before <<<).
        k = j
        while k > 0 and (src[k - 1].isalnum() or src[k - 1] == "_"):
            k -= 1
        name = src[k:j]
        if not name or not (name[0].isalpha() or name[0] == "_"):
            raise ValueError("launch at offset %d has no kernel name" % j)
        end_cfg = src.find(">>>", j + 3)
        if end_cfg < 0:
            raise ValueError("launch of %s has no >>>" % name)
        cfg = src[j + 3:end_cfg]
        if cfg.count(",") != 1:
            raise ValueError(
                "launch of %s needs exactly 'grid, block' (1-D only in v1)" % name)
        grid, block = (part.strip() for part in cfg.split(","))
        if not grid or not block:
            raise ValueError("launch of %s has an empty grid/block" % name)
        # The argument list follows the >>>.
        p = end_cfg + 3
        while p < n and src[p] in " \t\r\n":
            p += 1
        if p >= n or src[p] != "(":
            raise ValueError("launch of %s is not followed by (args)" % name)
        close = _find_matching(src, p)
        args = src[p + 1:close]
        # The statement ends at the next ';'.
        semi = src.find(";", close)
        if semi < 0:
            raise ValueError("launch of %s has no terminating ;" % name)
        out.append(src[i:k])
        out.append(
            "{ forge_dim3 _forge_g = {%s, 1, 1};\n"
            "  forge_dim3 _forge_b = {%s, 1, 1};\n"
            "  for (unsigned _forge_bx = 0; _forge_bx < (unsigned)(%s); ++_forge_bx)\n"
            "    for (unsigned _forge_tx = 0; _forge_tx < (unsigned)(%s); ++_forge_tx) {\n"
            "      blockIdx.x = _forge_bx; threadIdx.x = _forge_tx;\n"
            "      blockDim = _forge_b; gridDim = _forge_g;\n"
            "      %s(%s); } }" % (grid, block, grid, block, name, args))
        i = semi + 1
    return "".join(out)


def simulate(cu_path, out_path=None, run=True, defines=None, keep_c=False):
    with open(cu_path, encoding="utf-8") as f:
        src = f.read()
    if "#include <cuda_runtime.h>" not in src:
        raise ValueError("%s does not include <cuda_runtime.h>" % cu_path)
    src = src.replace("#include <cuda_runtime.h>",
                      STUB_INCLUDE + "\n" + GLOBALS, 1)
    src = rewrite_launches(src)
    tmpdir = tempfile.mkdtemp(prefix="forge_sim_cu_")
    c_path = os.path.join(tmpdir, "sim.c")
    with open(c_path, "w", encoding="utf-8") as f:
        f.write(src)
    binary = out_path or os.path.join(tmpdir, "sim")
    tool_dir = os.path.dirname(os.path.abspath(__file__))
    cmd = ["gcc", "-O2", "-ffp-contract=off", "-std=c11",
           "-I", tool_dir, c_path, "-o", binary, "-lm"]
    for d in (defines or []):
        cmd += ["-D", d]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print(res.stdout, end="")
        print(res.stderr, end="", file=sys.stderr)
        raise SystemExit("gcc failed to compile the simulated .cu "
                         "(exit %d)" % res.returncode)
    if keep_c:
        print("simulated C kept at %s" % c_path)
    if run:
        res = subprocess.run([binary], capture_output=True, text=True)
        print(res.stdout, end="")
        if res.stderr:
            print(res.stderr, end="", file=sys.stderr)
        return res.returncode
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("cu", help=".cu file emitted by qasida emit-cuda")
    ap.add_argument("-o", "--output", help="binary path (default: temp)")
    ap.add_argument("--no-run", action="store_true",
                    help="compile only, do not run")
    ap.add_argument("--keep-c", action="store_true",
                    help="print the rewritten C path")
    ap.add_argument("--define", action="append", default=[],
                    help="extra -D passed to gcc (repeatable)")
    args = ap.parse_args(argv)
    return simulate(args.cu, out_path=args.output, run=not args.no_run,
                    defines=args.define, keep_c=args.keep_c)


if __name__ == "__main__":
    raise SystemExit(main())
