#!/usr/bin/env python3
"""Monomorphization dump (Top-500 #407).

Qasida generics are monomorphized: the checker appends one
concrete function/struct per instantiation (identity_int,
identity_str, Pair_int_str, ...) and codegen emits each as an
ordinary specialized definition — no boxing, no dictionary
passing, no runtime type dispatch. This tool proves it for a
program: it checks the program and lists every generic template
with the concrete instantiations the checker produced.

Usage: python3 tools/monomorph_dump.py <program.fg>
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from forge_lang.checker import check, make_target
from forge_lang.compiler import load_program


def dump(path):
    program = load_program(path)
    check(program, target=make_target("native"))
    templates = [fn for fn in program.funcs
                 if getattr(fn, "type_params", None)]
    concrete = [fn for fn in program.funcs
                if not getattr(fn, "type_params", None)]
    lines = []
    total = 0
    for tpl in templates:
        insts = [fn for fn in concrete
                 if fn.name.startswith(tpl.name + "_")]
        total += len(insts)
        lines.append(f"template fn {tpl.name}<{', '.join(tpl.type_params)}>"
                     f" -> {len(insts)} instantiation(s)")
        for fn in insts:
            params = ", ".join(f"{n}: {t}" for n, t in fn.params)
            lines.append(f"  {fn.name}({params}) -> {fn.ret}")
    struct_templates = [sd for sd in (program.structs or [])
                        if getattr(sd, "type_params", None)]
    concrete_structs = [sd for sd in (program.structs or [])
                        if not getattr(sd, "type_params", None)]
    for tpl in struct_templates:
        insts = [sd for sd in concrete_structs
                 if sd.name.startswith(tpl.name + "_")]
        total += len(insts)
        lines.append(f"template struct {tpl.name}"
                     f"<{', '.join(tpl.type_params)}>"
                     f" -> {len(insts)} instantiation(s)")
        for sd in insts:
            fields = ", ".join(f"{n}: {t}" for n, t in sd.fields)
            lines.append(f"  struct {sd.name} {{ {fields} }}")
    lines.append(f"total instantiations: {total}")
    return lines


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    print("\n".join(dump(sys.argv[1])))
