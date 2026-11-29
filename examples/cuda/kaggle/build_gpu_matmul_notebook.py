#!/usr/bin/env python3
"""Regenerate examples/cuda/kaggle/gpu-matmul.ipynb from the live compiler.

The notebook embeds the .cu that `qasida emit-cuda` produces for
examples/gpu_matmul_demo.fg RIGHT NOW, so the hardware run always
tests the current backend — never a stale copy pasted by hand.
Regenerate after any change to the CUDA backend and before pushing
the notebook to Kaggle:

    python3 examples/cuda/kaggle/build_gpu_matmul_notebook.py

(Do NOT run this while a test or gate is using /tmp/qasida_cache.)
"""
import json
import os
import subprocess
import sys

REPO = os.path.expanduser("~/workspace/forge-v2")
DEMO = os.path.join(REPO, "examples", "gpu_matmul_demo.fg")
KDIR = os.path.join(REPO, "examples", "cuda", "kaggle", "gpu-matmul")
OUT = os.path.join(KDIR, "gpu-matmul.ipynb")

EXPECTED = "19\n22\n43\n50\n"
NVCC_FLAGS = ("-O2 -fmad=false "
              "-gencode arch=compute_75,code=sm_75 "
              "-gencode arch=compute_80,code=sm_80 "
              "-gencode arch=compute_89,code=sm_89")


def main():
    subprocess.run(["rm", "-rf", "/tmp/qasida_cache"], check=True)
    cu_path = os.path.join(KDIR, "gpu_matmul.cu")
    r = subprocess.run(
        ["python3", "forge.py", "--python", "emit-cuda", DEMO,
         "-o", cu_path],
        cwd=REPO, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, end="")
        print(r.stderr, end="", file=sys.stderr)
        raise SystemExit("emit-cuda failed (exit %d)" % r.returncode)
    with open(cu_path) as f:
        cu = f.read()
    assert "__forge_kernel_0" in cu, "emitted .cu has no kernel"
    assert "FORGE_CUDA_CHECK(cudaMalloc" in cu, ".cu lacks checked calls"

    write_cell = (
        "with open('gpu_matmul.cu', 'w') as f:\n"
        "    f.write(r'''" + cu + "''')\n"
        "with open('expected.txt', 'w') as f:\n"
        "    f.write(%r)\n"
        "print('wrote gpu_matmul.cu (%d bytes) + expected.txt')" % (
            EXPECTED, len(cu)))
    cells = [
        {"cell_type": "code", "execution_count": None, "metadata": {},
         "outputs": [], "source": write_cell.splitlines(True)},
        {"cell_type": "code", "execution_count": None, "metadata": {},
         "outputs": [], "source": [
             "!nvidia-smi > gpu_info.txt 2>&1; cat gpu_info.txt\n",
             "!nvcc --version > nvcc_info.txt 2>&1; cat nvcc_info.txt\n"]},
        {"cell_type": "code", "execution_count": None, "metadata": {},
         "outputs": [], "source": [
             "!nvcc %s gpu_matmul.cu -o gpu_matmul > compile.txt 2>&1; "
             "cat compile.txt; ls -la gpu_matmul\n" % NVCC_FLAGS]},
        {"cell_type": "code", "execution_count": None, "metadata": {},
         "outputs": [], "source": [
             "!./gpu_matmul > cuda_output.txt 2>&1; cat cuda_output.txt\n"]},
        {"cell_type": "code", "execution_count": None, "metadata": {},
         "outputs": [], "source": [
             "expected = open('expected.txt').read()\n",
             "got = open('cuda_output.txt').read()\n",
             "print('expected:', repr(expected))\n",
             "print('got:     ', repr(got))\n",
             "assert got == expected, 'MISMATCH — the GPU result differs "
             "from the CPU reference'\n",
             "print('MATCH — the Qasida `parallel for` matmul is correct "
             "on the T4')\n"]},
    ]
    nb = {
        "cells": cells,
        "metadata": {
            "kernelspec": {"display_name": "Python 3",
                           "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3.10.0"},
        },
        "nbformat": 4,
        "nbformat_minor": 4,
    }
    with open(OUT, "w") as f:
        json.dump(nb, f, indent=1)
        f.write("\n")
    print("wrote %s (%d cells, .cu %d bytes)" % (OUT, len(cells), len(cu)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
