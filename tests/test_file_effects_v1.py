#!/usr/bin/env python3
"""File-level effect defaults v1: `effect <level>;` at the
top of a file holds every top-level non-extern function
defined in that file to the level (exactly as if it carried
the clause), unless it declares its own level or opts out
with `effect partial`. Methods, externs, closures and
generator functions are exempt (the v1 declaration scope).
Defaults never leak across imports. --dump-effects shows
the effective (= inferred) level plus the governing source:
declared / file-default / opt-out / inferred.

Both compilers must agree byte-identically on dump output,
emitted C and rejection messages. Exits 0 only if every
check passes.
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]
FAILURES = []

DEMO_EXPECTED = "10\n20\nhello jayant\n"
DEMO_DUMP = (
    "fn clamp: total (file-default)\n"
    "fn at: total (file-default)\n"
    "fn greet: never_panics (opt-out)\n"
    "fn main: never_panics (opt-out)\n"
)

# Whole scope in one program: generic template under the
# default, own clause replacing the default, opt-out,
# exempt extern and method (the method prints under a
# total default and is still only inferred).
SCOPE_PROG = """effect total;

extern fn puts(s: str) -> int;
fn ident<T>(x: T) -> T {
    return x;
}
fn clamp(x: int) -> int {
    if x < 0 {
        return 0;
    }
    return x;
}
fn greet(name: str)
    effect never_panics
{
    println("hello " + name);
}
fn raw(xs: [int], i: int) -> int
    effect partial
{
    return xs[i];
}
struct Counter { v: int }
impl Counter {
    fn show(c: Counter) -> int {
        println(c.v);
        return c.v;
    }
}
fn main() -> int
    effect partial
{
    println(clamp(ident(3)));
    greet("jayant");
    return 0;
}
"""
SCOPE_DUMP = (
    "fn puts: unconfined (inferred)\n"
    "fn ident: total (file-default)\n"
    "fn clamp: total (file-default)\n"
    "fn greet: never_panics (declared)\n"
    "fn raw: unconfined (opt-out)\n"
    "fn main: never_panics (opt-out)\n"
    "fn Counter__show: never_panics (inferred)\n"
)

# A weaker default is a ceiling, not a summary: the dump
# still shows the stronger proved level.
WEAKER_PROG = """effect unconfined;

fn ident(x: int) -> int {
    return x;
}
fn main() -> int {
    println(ident(1));
    return 0;
}
"""
WEAKER_DUMP = (
    "fn ident: total (file-default)\n"
    "fn main: never_panics (file-default)\n"
)

ERROR_CASES = [
    ("default stronger than inferred, index witness",
     "effect total;\nfn f(xs: [int], i: int) -> int {\n    return xs[i];\n}\nfn main() -> int\n    effect partial\n{\n    return 0;\n}\n",
     "function 'f' falls under the file effect default total but its inferred effect is unconfined (witness: index operation at 3:14)"),
    ("IO main under total default needs opt-out",
     "effect total;\nfn main() -> int {\n    println(1);\n    return 0;\n}\n",
     "function 'main' falls under the file effect default total but its inferred effect is never_panics (witness: call to 'println' at 3:5)"),
    ("never_panics default, unproved overflow",
     "effect never_panics;\nfn f(x: int) -> int {\n    return x + 1;\n}\nfn main() -> int\n    effect partial\n{\n    return 0;\n}\n",
     "function 'f' falls under the file effect default never_panics but its inferred effect is unconfined (witness: arithmetic operation '+' at 3:14)"),
    ("own stronger clause still a declaration error",
     "effect never_panics;\nfn f(x: int) -> int\n    effect total\n{\n    println(x);\n    return x;\n}\nfn main() -> int\n    effect partial\n{\n    return 0;\n}\n",
     "function 'f' declares effect total but its inferred effect is never_panics (witness: call to 'println' at 5:5)"),
    ("duplicate directive",
     "effect total;\neffect never_panics;\nfn main() -> int\n    effect partial\n{\n    return 0;\n}\n",
     "duplicate file effect default in v1"),
    ("directive after a declaration",
     "fn f(x: int) -> int {\n    return x;\n}\neffect total;\nfn main() -> int\n    effect partial\n{\n    return f(1);\n}\n",
     "file effect default must come before any declaration (put 'effect total;' at the top of the file, among the imports)"),
    ("unknown directive level",
     "effect pure;\nfn main() -> int { return 0; }\n",
     "unknown effect level 'pure' (expected total, never_panics, or unconfined)"),
    ("partial as directive",
     "effect partial;\nfn main() -> int { return 0; }\n",
     "effect partial is a per-function opt-out from a file effect default, not a file effect default itself"),
    ("partial with no file default",
     "fn f(x: int) -> int\n    effect partial\n{\n    return x;\n}\nfn main() -> int { return f(1); }\n",
     "effect partial needs a file effect default in the same file (add 'effect <level>;' at the top of the file, or declare a level instead)"),
    ("partial on a method",
     "effect total;\nstruct S { v: int }\nimpl S {\n    fn get(s: S) -> int\n        effect partial\n    {\n        return s.v;\n    }\n}\nfn main() -> int\n    effect partial\n{\n    return 0;\n}\n",
     "effect clauses are not supported in methods in v1"),
    ("partial on a generator",
     "import \"generators.fg\";\neffect total;\nfn gen() -> Generator<int>\n    effect partial\n{\n    yield 1;\n}\nfn main() -> int\n    effect partial\n{\n    return 0;\n}\n",
     "effect clauses are not supported on generator functions in v1"),
    ("directive without semicolon keeps placement error",
     "effect total\nfn main() -> int { return 0; }\n",
     "effect clauses belong between a function's return type and its body"),
]


def run(args, cwd, timeout=180):
    env = dict(os.environ)
    env.pop("QASIDA_COMPILER", None)
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=env, timeout=timeout, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        FAILURES.append(name)
    return ok


def write_prog(d, prog, name="prog.fg"):
    path = os.path.join(d, name)
    with open(path, "w") as f:
        f.write(prog)
    return path


def dump_case(td, label, prog, expected, fname):
    print(f"{label} (both compilers, byte-identical)")
    path = write_prog(td, prog, fname)
    dumps = {}
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", "--dump-effects", path], ROOT)
        dumps[mode] = r.stderr
        check(f"{label} dump exact ({mode})",
              r.returncode == 0 and r.stdout == "ok: no errors\n"
              and r.stderr == expected,
              f"rc={r.returncode} err={r.stderr[:240]!r}")
    check(f"{label} dump byte-identical hosted vs python",
          dumps["hosted"] == dumps["python"] == expected)


def main():
    td = tempfile.mkdtemp(prefix="file-effects-v1-")
    demo = os.path.join(ROOT, "examples", "file_effects_demo.fg")

    print("demo program (both compilers)")
    emits = {}
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["run", demo], ROOT)
        check(f"demo run output ({mode})",
              r.returncode == 0 and r.stdout == DEMO_EXPECTED,
              f"rc={r.returncode} out={r.stdout[:80]!r} err={r.stderr.strip()[:120]!r}")
        r = run(FORGE + prefix + ["emit", demo], ROOT)
        check(f"demo emit ok ({mode})", r.returncode == 0,
              f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
        emits[mode] = r.stdout if r.returncode == 0 else ""
        r = run(FORGE + prefix + ["check", "--dump-effects", demo], ROOT)
        check(f"demo dump exact ({mode})",
              r.returncode == 0 and r.stdout == "ok: no errors\n"
              and r.stderr == DEMO_DUMP,
              f"rc={r.returncode} err={r.stderr[:200]!r}")
    check("demo emit byte-identical hosted vs python",
          bool(emits["hosted"]) and emits["hosted"] == emits["python"])

    dump_case(td, "scope dump", SCOPE_PROG, SCOPE_DUMP, "scope.fg")
    dump_case(td, "weaker default dump", WEAKER_PROG, WEAKER_DUMP,
              "weaker.fg")

    print("import isolation (both compilers)")
    write_prog(td, "effect total;\nfn lib_id(x: int) -> int {\n"
               "    return x;\n}\n", "lib_total.fg")
    write_prog(td, "fn lib_print(x: int) {\n    println(x);\n}\n",
               "lib_io.fg")
    main_prog = write_prog(
        td,
        "effect total;\nimport \"lib_total.fg\";\n"
        "import \"lib_io.fg\";\n"
        "fn helper(x: int) -> int {\n    return lib_id(x);\n}\n"
        "fn main() -> int\n    effect partial\n{\n"
        "    lib_print(helper(1));\n    return 0;\n}\n",
        "iso_main.fg")
    iso_expected = (
        "fn helper: total (file-default)\n"
        "fn main: never_panics (opt-out)\n"
        "fn lib_id: total (file-default)\n"
        "fn lib_print: never_panics (inferred)\n")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", "--dump-effects", main_prog],
                ROOT)
        check(f"importer default does not leak into imports ({mode})",
              r.returncode == 0 and r.stderr == iso_expected,
              f"rc={r.returncode} err={r.stderr[:240]!r}")
    # The imported file's own default is enforced even when
    # the importer has none.
    write_prog(td, "effect total;\nfn lib_bad(x: int) -> int {\n"
               "    println(x);\n    return x;\n}\n", "lib_bad.fg")
    bad_main = write_prog(
        td, "import \"lib_bad.fg\";\nfn main() -> int {\n"
        "    return lib_bad(1);\n}\n", "iso_bad_main.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", bad_main], ROOT)
        check(f"imported file's own default enforced ({mode})",
              r.returncode != 0
              and "function 'lib_bad' falls under the file effect "
                  "default total" in r.stderr,
              f"rc={r.returncode} err={r.stderr.strip()[:200]!r}")

    print("generator exemption (both compilers)")
    gen_prog = write_prog(
        td,
        "import \"generators.fg\";\neffect total;\n"
        "fn gen() -> Generator<int> {\n    yield 1;\n    yield 2;\n}\n"
        "fn main() -> int\n    effect partial\n{\n    return 0;\n}\n",
        "gen.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", "--dump-effects", gen_prog],
                ROOT)
        check(f"generator summaries inferred-only ({mode})",
              r.returncode == 0
              # Both compilers agree: the generator exemption
              # leaves gen unconfined/inferred (not enforced
              # against the file total default); the stdlib
              # helpers it lowers to are unconfined too. The old
              # expectation (gen total, gen_next) predates the
              # generators.fg helper rename.
              and "fn gen: unconfined (inferred)\n" in r.stderr
              and "fn gen_zeros_i: unconfined (inferred)\n"
              in r.stderr,
              f"rc={r.returncode} err={r.stderr[:240]!r}")

    print("erasure: directive/opt-out do not change emitted C")
    with_default = write_prog(
        td,
        "effect total;\nfn clamp(x: int) -> int {\n"
        "    if x < 0 {\n        return 0;\n    }\n    return x;\n}\n"
        "fn main() -> int\n    effect partial\n{\n"
        "    println(clamp(3));\n    return 0;\n}\n",
        "erase_default.fg")
    plain = write_prog(
        td,
        "fn clamp(x: int) -> int {\n"
        "    if x < 0 {\n        return 0;\n    }\n    return x;\n}\n"
        "fn main() -> int {\n"
        "    println(clamp(3));\n    return 0;\n}\n",
        "erase_plain.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r1 = run(FORGE + prefix + ["emit", with_default], ROOT)
        r2 = run(FORGE + prefix + ["emit", plain], ROOT)
        check(f"emit identical with/without default ({mode})",
              r1.returncode == 0 and r2.returncode == 0
              and bool(r1.stdout) and r1.stdout == r2.stdout,
              f"rc1={r1.returncode} rc2={r2.returncode}")

    print("fast mode: checker still enforces the default")
    fast_bad = write_prog(
        td, "effect total;\nfn main() -> int {\n"
        "    println(1);\n    return 0;\n}\n", "fast_bad.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", "--mode", "fast", fast_bad],
                ROOT)
        check(f"fast check rejects IO main under total ({mode})",
              r.returncode != 0
              and "falls under the file effect default total"
              in r.stderr,
              f"rc={r.returncode} err={r.stderr.strip()[:200]!r}")

    print("rejections (both compilers)")
    for name, prog, needle in ERROR_CASES:
        path = write_prog(td, prog, "err.fg")
        for mode, prefix in (("hosted", []), ("python", ["--python"])):
            r = run(FORGE + prefix + ["check", path], ROOT)
            check(f"{name} rejected ({mode})",
                  r.returncode != 0 and needle in r.stderr,
                  f"rc={r.returncode} err={r.stderr.strip()[:220]!r}")

    print("fmt on the demo + directive canonical position")
    r = run(FORGE + ["--python", "fmt", "--check", demo], ROOT)
    check("fmt --check passes on demo", r.returncode == 0,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
    probe = os.path.join(td, "fmt_probe.fg")
    shutil.copyfile(demo, probe)
    with open(demo) as f:
        src = f.read()
    r = run(FORGE + ["--python", "fmt", probe], ROOT)
    ok = r.returncode == 0
    if ok:
        with open(probe) as f:
            after = f.read()
        r2 = run(FORGE + ["--python", "fmt", "--check", probe], ROOT)
        ok = r2.returncode == 0 and after == src
    check("fmt rewrite idempotent on demo", ok,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
    fmt_src = write_prog(
        td,
        "import \"lib_total.fg\";\neffect total;\n"
        "fn main() -> int\n    effect partial\n{\n"
        "    println(lib_id(1));\n    return 0;\n}\n",
        "fmt_order.fg")
    r = run(FORGE + ["--python", "fmt", fmt_src], ROOT)
    canonical = ("effect total;\n\nimport \"lib_total.fg\";\n\n"
                 "fn main() -> int\n    effect partial\n{\n"
                 "    println(lib_id(1));\n    return 0;\n}\n")
    ok = r.returncode == 0
    if ok:
        with open(fmt_src) as f:
            ok = f.read() == canonical
        r2 = run(FORGE + ["--python", "fmt", "--check", fmt_src], ROOT)
        ok = ok and r2.returncode == 0
    check("fmt puts directive first, idempotent", ok,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")

    print("step-6 cache stale probe (hosted)")
    cache_prog = ("fn main() -> int {\n    println(1);\n"
                  "    return 0;\n}\n")
    path = write_prog(td, cache_prog, "cache_probe.fg")
    r1 = run(FORGE + ["emit", path], ROOT)
    write_prog(td, "effect total;\n" + cache_prog, "cache_probe.fg")
    r2 = run(FORGE + ["emit", path], ROOT)
    check("cache does not hide added file default",
          r1.returncode == 0 and r2.returncode != 0
          and "falls under the file effect default total" in r2.stderr,
          f"rc1={r1.returncode} rc2={r2.returncode} "
          f"err={r2.stderr.strip()[:200]!r}")
    write_prog(td, "effect never_panics;\n" + cache_prog,
               "cache_probe.fg")
    r3 = run(FORGE + ["check", "--dump-effects", path], ROOT)
    check("dump prints after cache fill",
          r3.returncode == 0
          and r3.stderr == "fn main: never_panics (file-default)\n",
          f"rc={r3.returncode} err={r3.stderr[:160]!r}")

    print("stdlib adoption (grep-counted)")
    import glob
    import re
    adopted = []
    governed = 0
    opt_outs = 0
    for path in sorted(glob.glob(os.path.join(
            ROOT, "forge_lang", "stdlib", "*.fg"))):
        with open(path) as f:
            text = f.read()
        if re.search(r"^effect (total|never_panics);", text,
                     re.MULTILINE):
            adopted.append(os.path.basename(path))
            governed += len(re.findall(r"^fn ", text, re.MULTILINE))
            opt_outs += len(re.findall(r"effect partial", text))
    check("27 stdlib files carry a file effect default",
          len(adopted) == 27, f"adopted={adopted}")
    check("113 stdlib functions governed, 0 opt-outs",
          governed == 113 and opt_outs == 0,
          f"governed={governed} opt_outs={opt_outs}")

    print()
    if FAILURES:
        print(f"FAIL: {len(FAILURES)} check(s) failed:")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
