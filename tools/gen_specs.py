#!/usr/bin/env python3
"""Generate specs/stdlib.md: the contracted stdlib surface,
readable without reading the bodies.

Specs separation (slice 3 of the Rattle programme, 20 Dec
2026): every top-level stdlib function carrying a contract
(`requires` / `ensures`), a declared effect level, and/or
a governing file effect default (`effect <level>;` at the
top of its file; `effect partial` opt-outs included), and
every function carrying a declared assurance level or a
governing file assurance default (`assurance <level>;`;
assurance levels slice, 21 Dec 2026), and every function
carrying a declared capability ceiling or a governing
file capabilities default (`capabilities <set>;`;
capability effects slice, 21 Dec 2026) gets
one entry in specs/stdlib.md — signature, clauses, declared
level, the inferred effect level, and the declared/inferred
capability sets — so the promise a
caller relies on can be read in one place. The file is
GENERATED from the .fg sources; tests/test_specs_v1.py
regenerates it and byte-compares, so specs cannot silently
drift from source.

Extraction uses the real parser (forge_lang.parser), not
regex: clause expressions are rendered back with the
formatter's fmt_expr, so what the spec shows is what the
checker parsed. The inferred level comes from running the
checker + effect analysis on the module standalone (the
same summaries `qasida check --dump-effects` prints); a
module that does not check standalone (e.g. it relies on
an importer for a name) is reported as `unknown` rather
than guessed — and if it later starts checking, the spec
changes and the drift test forces a regeneration.

Output is deterministic: modules and functions sorted by
name, no timestamps, no absolute paths.

Usage:
    python3 tools/gen_specs.py            # rewrite specs/stdlib.md
    python3 tools/gen_specs.py --check    # exit 1 if specs/ is stale
    python3 tools/gen_specs.py --stdout   # print, write nothing
"""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from forge_lang.parser import parse
from forge_lang.pretty import fmt_expr, fmt_params

STDLIB_DIR = os.path.join(ROOT, "forge_lang", "stdlib")
SPECS_PATH = os.path.join(ROOT, "specs", "stdlib.md")
REGEN_CMD = "python3 tools/gen_specs.py"

HEADER = """# Qasida stdlib specs — contracted functions and invariant structs

<!-- GENERATED FILE — DO NOT EDIT.
     Regenerate with: python3 tools/gen_specs.py
     tests/test_specs_v1.py regenerates this file and
     byte-compares it, so a hand edit (or a source change
     without regeneration) fails the test suite. -->

Every top-level standard-library function that carries a
contract (`requires` / `ensures`), a declared effect
level, a governing file effect default, a declared
assurance level, a governing file assurance default, a
declared capability ceiling, or a governing file
capabilities default,
and every struct that carries an `invariant`
clause, extracted from `forge_lang/stdlib/*.fg` so the
promise can be read without reading the body.

- `requires` is the caller's promise, checked at entry in
  safe mode; breaking it blames the caller.
- `ensures` is the callee's promise about `result`,
  checked at every return; breaking it blames the callee.
- The inferred effect level (`total` < `never_panics` <
  `unconfined`) is what effect inference proves about the
  body standalone: `total` never panics, does no IO and
  terminates; `never_panics` cannot panic but may do IO
  or loop; `unconfined` is the conservative default when
  a panic source is unproved. `unknown` means the module
  does not check standalone, so no level is claimed.
  Ambient out-of-memory / stack overflow are outside the
  ladder. A kept contract proves only the promise that
  was written — this is a checked promise, not a proof
  that the function computes the right answer.

Functions without contracts, a declared level or a file
effect default are not listed; their inferred levels are
available per module via `qasida check --dump-effects
<file>` (which also prints each level's governing source:
declared / file-default / opt-out / inferred).

- A file may open with `effect <level>;`: every top-level
  function defined in that file is held to the level
  unless it declares its own level or opts out with
  `effect partial`. Entries below name the file default
  where it governs; an opt-out entry says so.
- Assurance levels (`checked` < `contracted` < `proved`)
  state how much evidence stands behind a function's
  promises: `checked` is type/safe-mode runtime checks
  only, `contracted` carries a clause (runtime residue
  allowed), `proved` additionally has a governing
  `total`/`never_panics` effect promise and zero runtime
  residue at counted contract sites in the program being
  checked. `proved` is program-relative, so no stdlib
  function declares it; stdlib adoption is `contracted`
  where a clause already exists. A file may open with
  `assurance <level>;` like the effect default, with
  `assurance partial` as the per-function opt-out.
  `qasida check --dump-assurance <file>` lists each
  function's level with its evidence counts.
- Capability ceilings (`capabilities clock, console, file,
  machine, net, process`, or `capabilities none`) state
  which IO domains a function may touch, inferred as the
  union over its builtins and callees (unknown callees —
  extern, indirect, `try_call` — widen to all six). A
  declared set narrower than the inferred set is a checker
  error with a witness chain. `total` implies the empty
  set; `never_panics` constrains panics, not capabilities.
  A file may open with `capabilities <set>;` like the
  effect default, with `capabilities partial` as the
  per-function opt-out. `qasida check
  --dump-capabilities <file>` lists each function's
  inferred set with its governing ceiling. A ceiling is a
  compile-time promise, not a sandbox: it says which
  domains, not which files/hosts, and not read-vs-write.

- `old(expr)` inside `ensures` snapshots expr's entry
  value (scalar shapes only in v1, e.g. `old(len(xs))`,
  `old(xs[i])`, `old(s.field)`), so `result` can be promised
  against what the caller passed in.
- `invariant` is a struct's promise about its own fields,
  checked at construction and after field mutation in
  safe mode; breaking it blames the site that broke it.
  Inside functions taking the struct, the prover may use
  the invariant as a fact.
"""


def collect(stdlib_dir=STDLIB_DIR):
    """[(module, fn)] for every top-level stdlib function with
    a contract clause or a declared effect, sorted by
    (module, name). Parse failures propagate: a stdlib file
    the parser cannot read is a bug, not a spec to skip."""
    entries = []
    for name in sorted(os.listdir(stdlib_dir)):
        if not name.endswith(".fg"):
            continue
        path = os.path.join(stdlib_dir, name)
        with open(path, encoding="utf-8") as f:
            prog = parse(f.read())
        for fn in prog.funcs:
            if getattr(fn, "is_extern", False):
                continue
            if (fn.requires is not None or fn.ensures is not None
                    or fn.effect is not None
                    or getattr(fn, "file_effect", None) is not None
                    or getattr(fn, "assurance", None) is not None
                    or getattr(fn, "file_assurance", None)
                    is not None
                    or getattr(fn, "capabilities", None)
                    is not None
                    or getattr(fn, "fails", None) is not None
                    or getattr(fn, "file_capabilities", None)
                    is not None):
                entries.append((name, fn))
    entries.sort(key=lambda e: (e[0], e[1].name))
    return entries


def collect_structs(stdlib_dir=STDLIB_DIR):
    """[(module, struct)] for every top-level stdlib struct
    with an invariant clause, sorted by (module, name)."""
    entries = []
    for name in sorted(os.listdir(stdlib_dir)):
        if not name.endswith(".fg"):
            continue
        path = os.path.join(stdlib_dir, name)
        with open(path, encoding="utf-8") as f:
            prog = parse(f.read())
        for sd in prog.structs:
            if getattr(sd, "invariant", None) is not None:
                entries.append((name, sd))
    entries.sort(key=lambda e: (e[0], e[1].name))
    return entries


def inferred_levels(module_path):
    """({fn name: level name}, {fn name: [capability]}) from
    checking one module standalone, or (None, None) if it
    does not check standalone. Same summaries
    --dump-effects / --dump-capabilities print (Checker
    runs the effect analysis on every check)."""
    from forge_lang.checker import Checker, make_target
    from forge_lang.compiler import load_program
    from forge_lang.effects import LEVEL_NAMES
    from forge_lang.errors import ForgeError
    try:
        program = load_program(module_path)
        checker = Checker(program, target=make_target("native"))
        checker.check(require_main=False)
    except ForgeError:
        return None, None
    levels = {name: LEVEL_NAMES[level]
              for name, level in checker.effect_levels.items()}
    return levels, dict(checker.capability_sets)


def signature(fn):
    type_params = ""
    if fn.type_params:
        type_params = "<" + ", ".join(fn.type_params) + ">"
    params = fmt_params(fn.params, fn.defaults, fn.variadic)
    ret = f" -> {fn.ret}" if fn.ret != "void" else ""
    return f"fn {fn.name}{type_params}({params}){ret}"


def render(entries, stdlib_dir=STDLIB_DIR, struct_entries=None):
    if struct_entries is None:
        struct_entries = collect_structs(stdlib_dir)
    levels_by_module = {}
    caps_by_module = {}
    for module, _fn in entries:
        if module not in levels_by_module:
            (levels_by_module[module],
             caps_by_module[module]) = inferred_levels(
                os.path.join(stdlib_dir, module))
    lines = [HEADER]
    lines.append(f"{len(entries)} contracted/declared "
                 f"function(s) in "
                 f"{len(levels_by_module)} module(s); "
                 f"{len(struct_entries)} invariant struct(s).\n")
    current = None
    for module, fn in entries:
        if module != current:
            current = module
            lines.append(f"## `forge_lang/stdlib/{module}`\n")
        lines.append(f"### `{fn.name}`\n")
        lines.append("```qasida")
        lines.append(signature(fn))
        if fn.requires is not None:
            lines.append(f"    requires {fmt_expr(fn.requires)}")
        if fn.ensures is not None:
            lines.append(f"    ensures {fmt_expr(fn.ensures)}")
        if fn.effect is not None:
            lines.append(f"    effect {fn.effect}")
        if getattr(fn, "capabilities", None) is not None:
            caps = fn.capabilities
            if caps == "partial":
                shown = "partial"
            elif caps:
                shown = ", ".join(caps)
            else:
                shown = "none"
            lines.append(f"    capabilities {shown}")
        if getattr(fn, "fails", None) is not None:
            shown = ", ".join(fn.fails)
            lines.append(f"    fails {{ {shown} }}" if shown
                         else "    fails {}")
        if getattr(fn, "assurance", None) is not None:
            lines.append(f"    assurance {fn.assurance}")
        lines.append("```\n")
        levels = levels_by_module[module]
        if levels is None or fn.name not in levels:
            inferred = "unknown (module does not check standalone)"
        else:
            inferred = f"`{levels[fn.name]}`"
        if fn.effect == "partial":
            declared = (f"opt-out (`effect partial`; the file "
                        f"default `{fn.file_effect}` does not "
                        f"apply)")
        elif fn.effect:
            declared = f"`{fn.effect}`"
        elif getattr(fn, "file_effect", None):
            declared = f"`{fn.file_effect}` (file default)"
        else:
            declared = "none"
        lines.append(f"- Declared effect: {declared}")
        lines.append(f"- Inferred effect: {inferred}")
        if getattr(fn, "assurance", None) == "partial":
            declared_a = (f"opt-out (`assurance partial`; the "
                          f"file default `{fn.file_assurance}` "
                          f"does not apply)")
        elif getattr(fn, "assurance", None):
            declared_a = f"`{fn.assurance}`"
        elif getattr(fn, "file_assurance", None):
            declared_a = f"`{fn.file_assurance}` (file default)"
        else:
            declared_a = "none"
        lines.append(f"- Declared assurance: {declared_a}")
        if getattr(fn, "capabilities", None) == "partial":
            fc = fn.file_capabilities
            shown_fc = ", ".join(fc) if fc else "none"
            declared_c = (f"opt-out (`capabilities partial`; "
                          f"the file default `{shown_fc}` "
                          f"does not apply)")
        elif getattr(fn, "capabilities", None) is not None:
            shown_c = (", ".join(fn.capabilities)
                       if fn.capabilities else "none")
            declared_c = f"`{shown_c}`"
        elif getattr(fn, "file_capabilities", None) is not None:
            fc = fn.file_capabilities
            shown_fc = ", ".join(fc) if fc else "none"
            declared_c = f"`{shown_fc}` (file default)"
        else:
            declared_c = "none"
        lines.append(f"- Declared capabilities: {declared_c}")
        caps_map = caps_by_module[module]
        if caps_map is None or fn.name not in caps_map:
            inferred_c = ("unknown (module does not check "
                          "standalone)")
        elif caps_map[fn.name]:
            inferred_c = ("`" + ", ".join(caps_map[fn.name])
                          + "`")
        else:
            inferred_c = "`none`"
        lines.append(f"- Inferred capabilities: {inferred_c}\n")
    current = None
    for module, sd in struct_entries:
        if module != current:
            current = module
            lines.append(f"## `forge_lang/stdlib/{module}` — invariant structs\n")
        lines.append(f"### `{sd.name}`\n")
        lines.append("```qasida")
        lines.append(f"struct {sd.name} {{")
        for fname, ftype in sd.fields:
            lines.append(f"    {fname}: {ftype};")
        lines.append(f"    invariant {fmt_expr(sd.invariant)};")
        lines.append("}")
        lines.append("```\n")
    return "\n".join(lines).rstrip("\n") + "\n"


def generate(stdlib_dir=STDLIB_DIR):
    return render(collect(stdlib_dir), stdlib_dir)


def check(specs_path=SPECS_PATH, stdlib_dir=STDLIB_DIR):
    """(ok, message): byte-compare committed specs against a
    fresh regeneration. The message names the first
    differing line so the drift is visible, not just felt."""
    fresh = generate(stdlib_dir)
    if not os.path.exists(specs_path):
        return False, f"{specs_path} does not exist; run: {REGEN_CMD}"
    with open(specs_path, encoding="utf-8") as f:
        committed = f.read()
    if committed == fresh:
        return True, "specs up to date"
    old = committed.splitlines()
    new = fresh.splitlines()
    for i, (a, b) in enumerate(zip(old, new), 1):
        if a != b:
            return False, (f"specs drift at line {i}:\n"
                           f"  committed: {a}\n"
                           f"  generated: {b}\n"
                           f"regenerate with: {REGEN_CMD}")
    return False, (f"specs drift: committed {len(old)} lines, "
                   f"generated {len(new)} lines; "
                   f"regenerate with: {REGEN_CMD}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true",
                    help="exit 1 if specs/stdlib.md is stale")
    ap.add_argument("--stdout", action="store_true",
                    help="print the generated specs, write nothing")
    args = ap.parse_args(argv)
    if args.check:
        ok, message = check()
        print(message)
        return 0 if ok else 1
    text = generate()
    if args.stdout:
        print(text, end="")
        return 0
    os.makedirs(os.path.dirname(SPECS_PATH), exist_ok=True)
    with open(SPECS_PATH, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"wrote {os.path.relpath(SPECS_PATH, ROOT)} "
          f"({len(collect())} function entries, "
          f"{len(collect_structs())} invariant structs)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
