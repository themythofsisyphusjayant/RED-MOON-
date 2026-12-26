#!/usr/bin/env python3
"""Constant-folding dump (Top-500 #410).

Checks a program, runs forge_lang.constfold.fold_constants, and
reports how many constant expressions were evaluated at compile
time. With QASIDA_CONST_FOLD=1 the same pass runs inside
compile_file before codegen.

Usage: python3 tools/constfold_dump.py <program.fg>
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from forge_lang.checker import check, make_target
from forge_lang.compiler import load_program
from forge_lang.constfold import fold_constants

if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    program = load_program(sys.argv[1])
    check(program, target=make_target("native"))
    print(f"folded: {fold_constants(program)}")
