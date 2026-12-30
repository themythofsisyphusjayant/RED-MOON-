#!/usr/bin/env python3
"""Specs separation v1: specs/stdlib.md is generated from
the contracted stdlib functions (signatures + requires /
ensures + declared/inferred effect levels, readable
without the bodies) by tools/gen_specs.py, and this test
is the drift checker: it regenerates the specs and
byte-compares them with the committed file, so a source
change without regeneration — or a hand edit of the
specs — fails here instead of silently diverging.

Extraction uses the real parser, not regex, so clause
text in the specs is what the checker parsed. Named
limits, pinned below: only top-level functions are
listed (methods cannot carry contracts/declarations in
v1 anyway); the inferred level is from checking the
module standalone, and a module that does not check
standalone is listed as `unknown`, never guessed.

Exits 0 only if every check passes.
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
FAILURES = []
CHECKS = [0]

# gen_specs is implemented in Qasida
# (forge_lang/tools_qasida/gen_specs.fg); this test drives
# its CLI, with --stdlib-dir/--specs-path overrides for
# the synthetic cases.
def gen_specs_generate(stdlib_dir=None):
    args = [sys.executable,
            os.path.join(ROOT, "tools", "gen_specs.py"),
            "--stdout"]
    if stdlib_dir is not None:
        args += ["--stdlib-dir", stdlib_dir]
    r = subprocess.run(args, capture_output=True, text=True,
                       cwd=ROOT, check=False)
    assert r.returncode == 0, (r.returncode, r.stderr[:400])
    return r.stdout


def gen_specs_check(specs_path=None, stdlib_dir=None):
    args = [sys.executable,
            os.path.join(ROOT, "tools", "gen_specs.py"),
            "--check"]
    if specs_path is not None:
        args += ["--specs-path", specs_path]
    if stdlib_dir is not None:
        args += ["--stdlib-dir", stdlib_dir]
    r = subprocess.run(args, capture_output=True, text=True,
                       cwd=ROOT, check=False)
    return r.returncode == 0, r.stdout.strip()

SPECS_PATH = os.path.join(ROOT, "specs", "stdlib.md")
STDLIB_DIR = os.path.join(ROOT, "forge_lang", "stdlib")
EXPECTED_NINE = [
    "op_div", "op_mod", "op_getitem_int", "op_getitem_str",
    "slice_of", "slice_get", "slice_set", "slice_sub",
    "slice_len",
    # Old/new v1 adoption: ensures comparing result to an
    # entry snapshot.
    "bi_insort_int", "bi_insort_str", "counter_inc", "dec_abs",
]


def check(name, ok, detail=""):
    CHECKS[0] += 1
    if ok:
        print(f"ok: {name}")
    else:
        print(f"FAIL: {name} {detail}")
        FAILURES.append(name)


def main():
    # Committed specs exist and carry the generated header.
    check("specs/stdlib.md exists", os.path.isfile(SPECS_PATH))
    with open(SPECS_PATH, encoding="utf-8") as f:
        committed = f.read()
    check("header says generated / do not edit / regen command",
          "GENERATED FILE — DO NOT EDIT" in committed
          and "python3 tools/gen_specs.py" in committed)

    # Drift check: regeneration byte-equals the committed file.
    fresh = gen_specs_generate()
    check("regenerated specs byte-equal committed specs",
          fresh == committed,
          "(run: python3 tools/gen_specs.py)")
    ok, message = gen_specs_check()
    check("gen_specs_check() reports up to date", ok, message)

    # Determinism: two generations are identical.
    check("generation is deterministic",
          gen_specs_generate() == fresh)

    # Coverage, counted independently of the generator:
    # parse the stdlib here and count contracted/declared
    # top-level functions plus invariant structs; the specs
    # must have exactly one entry per such function/struct,
    # including the known nine functions.
    from forge_lang.parser import parse
    contracted = []
    invariant_structs = []
    for name in sorted(os.listdir(STDLIB_DIR)):
        if not name.endswith(".fg"):
            continue
        with open(os.path.join(STDLIB_DIR, name),
                  encoding="utf-8") as f:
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
                contracted.append(fn.name)
        for sd in prog.structs:
            if getattr(sd, "invariant", None) is not None:
                invariant_structs.append(sd.name)
    entries = [line for line in committed.splitlines()
               if line.startswith("### `")]
    check(f"coverage: {len(contracted)} contracted/declared "
          f"stdlib functions + {len(invariant_structs)} invariant "
          f"structs == {len(entries)} spec entries",
          len(contracted) + len(invariant_structs) == len(entries)
          and len(contracted) >= 190 and len(invariant_structs) >= 4,
          f"contracted={contracted} structs={invariant_structs}")
    check("invariant structs are listed with clause text",
          all(f"### `{name}`" in committed
              for name in ("Slice", "Rat", "Rgb", "SemVer"))
          and "invariant den > 0;" in committed)
    check("the contracted stdlib functions are listed",
          all(f"### `{name}`" in committed
              for name in EXPECTED_NINE))
    check("clause text present (op_div requires, slice_len ensures)",
          "requires b != 0" in committed
          and "ensures result == s.len" in committed
          and "ensures len(result) == old(len(xs)) + 1" in committed)

    # Inferred levels are the real inference, honestly
    # pinned: proved index/length reads are total; op_div
    # stays unconfined (no ensures, INT_MIN / -1 corner
    # unproved). If inference improves, regeneration
    # changes the specs and this pin is updated with it.
    def entry(name):
        start = committed.index(f"### `{name}`")
        nxt = committed.find("\n### `", start + 1)
        return committed[start:nxt if nxt != -1 else len(committed)]
    check("inferred: op_getitem_int total",
          "Inferred effect: `total`" in entry("op_getitem_int"))
    check("inferred: slice_len total",
          "Inferred effect: `total`" in entry("slice_len"))
    check("inferred: op_div unconfined (honest, unproved corner)",
          "Inferred effect: `unconfined`" in entry("op_div"))
    # Assurance adoption is listed honestly: slice.fg whole
    # under a file default, per-function clauses elsewhere,
    # and no stdlib proved (program-relative).
    check("assurance: slice_len contracted (file default)",
          "Declared assurance: `contracted` (file default)"
          in entry("slice_len"))
    check("assurance: op_div contracted (declared clause)",
          "assurance contracted" in entry("op_div")
          and "Declared assurance: `contracted`"
          in entry("op_div"))
    check("assurance: no stdlib proved declaration",
          "assurance proved" not in committed
          and "Declared assurance: `proved`" not in committed)
    # Capability adoption is listed honestly: whole-file
    # defaults (none/console/file/clock), inferred sets from
    # the real analysis.
    check("capabilities: slice_len none (file default)",
          "Declared capabilities: `none` (file default)"
          in entry("slice_len")
          and "Inferred capabilities: `none`"
          in entry("slice_len"))
    check("capabilities: std_warn console (file default)",
          "Declared capabilities: `console` (file default)"
          in entry("std_warn")
          and "Inferred capabilities: `console`"
          in entry("std_warn"))
    check("capabilities: dir_create file (file default)",
          "Declared capabilities: `file` (file default)"
          in entry("dir_create")
          and "Inferred capabilities: `file`"
          in entry("dir_create"))

    with tempfile.TemporaryDirectory() as td:
        # Negative: mutate a source copy; regeneration must
        # diverge and the checker must report the drift.
        mut_dir = os.path.join(td, "stdlib")
        os.makedirs(mut_dir)
        for name in ("operator.fg", "slice.fg"):
            shutil.copy(os.path.join(STDLIB_DIR, name),
                        os.path.join(mut_dir, name))
        op_path = os.path.join(mut_dir, "operator.fg")
        with open(op_path, encoding="utf-8") as f:
            src = f.read()
        assert "requires b != 0" in src
        with open(op_path, "w", encoding="utf-8") as f:
            f.write(src.replace("requires b != 0",
                                "requires b > 0", 1))
        mutated = gen_specs_generate(mut_dir)
        check("negative: mutated source regenerates differently",
              mutated != committed and "requires b > 0" in mutated)
        ok, message = gen_specs_check(SPECS_PATH, mut_dir)
        check("negative: checker reports source drift",
              not ok and "drift" in message, message)

        # Negative: hand-edit the specs; checker must fail.
        edited = os.path.join(td, "stdlib.md")
        with open(edited, "w", encoding="utf-8") as f:
            f.write(committed.replace("requires b != 0",
                                      "requires b > 0", 1))
        ok, message = gen_specs_check(edited)
        check("negative: checker reports hand-edited specs",
              not ok and "drift" in message, message)

        # Declared-effect-only and generic contracted
        # functions are extracted; a module that does not
        # check standalone is listed as unknown, not guessed.
        syn_dir = os.path.join(td, "synthetic")
        os.makedirs(syn_dir)
        with open(os.path.join(syn_dir, "synth.fg"), "w",
                  encoding="utf-8") as f:
            f.write(
                "fn greet(name: str) -> void\n"
                "    effect never_panics\n"
                "{\n"
                "    println(\"hello\", name);\n"
                "}\n"
                "fn at<T>(xs: [T], i: int) -> T\n"
                "    requires i >= 0 && i < len(xs)\n"
                "    effect total\n"
                "{\n"
                "    return xs[i];\n"
                "}\n")
        with open(os.path.join(syn_dir, "broken.fg"), "w",
                  encoding="utf-8") as f:
            f.write(
                "fn needs_import(x: int) -> int\n"
                "    requires x > 0\n"
                "{\n"
                "    return undefined_helper(x);\n"
                "}\n")
        synth = gen_specs_generate(syn_dir)
        check("declared-effect-only function listed with levels",
              "### `greet`" in synth
              and "effect never_panics" in synth
              and "Declared effect: `never_panics`" in synth
              and "Inferred effect: `never_panics`" in synth)
        check("generic contracted function renders type params",
              "fn at<T>(xs: [T], i: int) -> T" in synth
              and "requires i >= 0 && i < len(xs)" in synth
              and "Inferred effect: `total`" in synth)
        check("non-standalone module listed as unknown",
              "### `needs_import`" in synth
              and "Inferred effect: unknown" in synth)

    # CLI: --check passes on the committed tree and
    # --stdout prints exactly the committed bytes.
    r = subprocess.run(
        [sys.executable, os.path.join(ROOT, "tools", "gen_specs.py"),
         "--check"], capture_output=True, text=True, cwd=ROOT, check=False)
    check("CLI --check exits 0", r.returncode == 0,
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr[:200]!r}")
    r = subprocess.run(
        [sys.executable, os.path.join(ROOT, "tools", "gen_specs.py"),
         "--stdout"], capture_output=True, text=True, cwd=ROOT, check=False)
    check("CLI --stdout equals committed specs",
          r.returncode == 0 and r.stdout == committed,
          f"rc={r.returncode} err={r.stderr[:200]!r}")

    print()
    if FAILURES:
        print(f"FAIL: {len(FAILURES)}/{CHECKS[0]} check(s) failed:")
        for name in FAILURES:
            print(f"  - {name}")
        return 1
    print(f"ALL PASS ({CHECKS[0]} checks)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
