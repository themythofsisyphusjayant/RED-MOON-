#!/usr/bin/env python3
"""Assurance levels v1: checked / contracted / proved.

A declared claim about how much evidence stands behind a
function's promises, checked against the contract site
counts and effect summaries: `checked` is type/safe-mode
runtime checks only (every compiling function qualifies),
`contracted` carries a requires/ensures clause (runtime
residue allowed), `proved` additionally has a governing
total/never_panics effect promise, zero runtime residue
at counted contract sites (at least one counted site per
clause present — no vacuous proof), and no uncounted call
shape (spawn / try_call / bare fn-value reference)
reaching it in this program. `proved` is program-relative.
A file may open with `assurance <level>;` holding every
top-level non-extern function defined in that file to the
level, unless it declares its own level or opts out with
`assurance partial`. Methods, externs, closures and
generator functions are exempt (the v1 declaration scope).
Defaults never leak across imports. --dump-assurance shows
the governing level plus the evidence counts.

Both compilers must agree byte-identically on dump output,
emitted C and rejection messages. Exits 0 only if every
check passes.
"""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]
FAILURES = []

DEMO_EXPECTED = "20\n10\n"
DEMO_DUMP = (
    "fn at: proved (declared) requires PROVED 1 RUNTIME 0, "
    "ensures PROVED 1 RUNTIME 0, effect total (declared)\n"
    "fn clamp: contracted (file-default) requires PROVED 1 "
    "RUNTIME 0, ensures PROVED 3 RUNTIME 0, "
    "effect total (inferred)\n"
    "fn main: checked (opt-out) no contract clause, "
    "effect never_panics (inferred)\n"
)

# Whole scope in one program: generic template under the
# default, own weaker clause replacing the default, opt-out,
# exempt extern and method (both undeclared in the dump).
SCOPE_PROG = """assurance contracted;

extern fn puts(s: str) -> int;
fn ident<T>(x: T, n: int) -> T
    requires n >= 0
{
    return x;
}
fn clamp(x: int) -> int
    requires x >= 0
    assurance checked
{
    return x;
}
fn raw(xs: [int], i: int) -> int
    assurance partial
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
    assurance partial
{
    println(clamp(ident(3, 1)));
    return 0;
}
"""
SCOPE_DUMP = (
    "fn puts: undeclared (inferred) no contract clause, "
    "effect unconfined (inferred)\n"
    "fn ident: contracted (file-default) requires PROVED 1 "
    "RUNTIME 0, effect total (inferred)\n"
    "fn clamp: checked (declared) requires PROVED 0 "
    "RUNTIME 1, effect total (inferred)\n"
    "fn raw: checked (opt-out) no contract clause, "
    "effect unconfined (inferred)\n"
    "fn main: checked (opt-out) no contract clause, "
    "effect unconfined (inferred)\n"
    "fn Counter__show: undeclared (inferred) no contract "
    "clause, effect never_panics (inferred)\n"
)

# The checked floor: a file default every function meets,
# claiming nothing more.
WEAKER_PROG = """assurance checked;

fn ident(x: int) -> int {
    return x;
}
fn main() -> int {
    println(ident(1));
    return 0;
}
"""
WEAKER_DUMP = (
    "fn ident: checked (file-default) no contract clause, "
    "effect total (inferred)\n"
    "fn main: checked (file-default) no contract clause, "
    "effect never_panics (inferred)\n"
)

AT_PROVED = (
    "fn at(xs: [int], i: int) -> int\n"
    "    requires i >= 0 && i < len(xs)\n"
    "    ensures result == xs[i]\n"
    "    effect total\n"
    "    assurance proved\n"
    "{\n    return xs[i];\n}\n")

ERROR_CASES = [
    ("contracted without a clause",
     ("fn f(x: int) -> int\n    assurance contracted\n{\n"
     "    return x;\n}\nfn main() -> int { return f(1); }\n"),
     ("function 'f' declares assurance contracted but has no "
     "requires/ensures clause (witness: no contract clause)")),
    ("proved without a clause",
     ("fn f(x: int) -> int\n    effect total\n"
     "    assurance proved\n{\n    return x;\n}\n"
     "fn main() -> int { return f(1); }\n"),
     ("function 'f' declares assurance proved but has no "
     "requires/ensures clause (witness: no contract clause)")),
    ("proved with runtime requires residue",
     ("fn at(xs: [int], i: int) -> int\n"
     "    requires i >= 0 && i < len(xs)\n"
     "    effect total\n    assurance proved\n{\n"
     "    return xs[i];\n}\nfn main() -> int {\n"
     "    let xs: [int] = [1, 2];\n    println(at(xs, 5));\n"
     "    return 0;\n}\n"),
     ("function 'at' declares assurance proved but 1 requires "
     "call site is runtime-checked (witness: requires "
     "PROVED at 0 call sites, RUNTIME at 1); "
     "counterexample: i = 5, len(xs) = 2")),
    ("proved with runtime ensures residue",
     ("fn f(x: int) -> int\n    ensures result >= 0\n"
     "    assurance proved\n{\n    return x;\n}\n"
     "fn main() -> int { println(f(1)); return 0; }\n"),
     ("function 'f' declares assurance proved but 1 ensures "
     "return site is runtime-checked (witness: ensures "
     "PROVED at 0 return sites, RUNTIME at 1); possible "
     "counterexample: result = -1 (consistent with the "
     "known facts; the prover cannot rule it out)")),
    ("proved with no counted call site (no vacuous proof)",
     ("fn at(xs: [int], i: int) -> int\n"
     "    requires i >= 0 && i < len(xs)\n"
     "    effect total\n    assurance proved\n{\n"
     "    return xs[i];\n}\nfn main() -> int { return 0; }\n"),
     ("function 'at' declares assurance proved but its "
     "requires has no counted call site in this program "
     "(witness: requires PROVED at 0 call sites, RUNTIME at 0)")),
    ("proved without an effect promise",
     ("fn at(xs: [int], i: int) -> int\n"
     "    requires i >= 0 && i < len(xs)\n"
     "    assurance proved\n{\n    return xs[i];\n}\n"
     "fn main() -> int {\n    let xs: [int] = [1, 2];\n"
     "    if 1 < len(xs) { println(at(xs, 1)); }\n"
     "    return 0;\n}\n"),
     ("function 'at' declares assurance proved but has no "
     "governing effect promise (witness: no effect clause "
     "or file effect default)")),
    ("proved with effect unconfined",
     ("fn at(xs: [int], i: int) -> int\n"
     "    requires i >= 0 && i < len(xs)\n"
     "    effect unconfined\n    assurance proved\n{\n"
     "    return xs[i];\n}\nfn main() -> int {\n"
     "    let xs: [int] = [1, 2];\n"
     "    if 1 < len(xs) { println(at(xs, 1)); }\n"
     "    return 0;\n}\n"),
     ("function 'at' declares assurance proved but its "
     "governing effect promise is unconfined "
     "(witness: effect unconfined)")),
    ("proved with effect partial opt-out",
     ("effect total;\nfn at(xs: [int], i: int) -> int\n"
     "    requires i >= 0 && i < len(xs)\n"
     "    effect partial\n    assurance proved\n{\n"
     "    return xs[i];\n}\nfn main() -> int\n"
     "    effect partial\n{\n    let xs: [int] = [1, 2];\n"
     "    if 1 < len(xs) { println(at(xs, 1)); }\n"
     "    return 0;\n}\n"),
     ("function 'at' declares assurance proved but opts out "
     "of its file effect default (witness: effect partial)")),
    ("proved reached by spawn (uncounted site)",
     ("fn worker(n: int)\n    requires n >= 0\n"
     "    effect never_panics\n    assurance proved\n{\n"
     "    println(n);\n}\nfn main() -> int {\n"
     "    worker(1);\n    spawn worker(2);\n"
     "    return 0;\n}\n"),
     ("function 'worker' declares assurance proved but it is "
     "reached by an uncounted call site (witness: spawn "
     "call in 'main')")),
    ("proved reached by fn-value reference (uncounted site)",
     AT_PROVED +
     "fn main() -> int {\n    let xs: [int] = [1, 2];\n"
     "    if 1 < len(xs) { println(at(xs, 1)); }\n"
     "    let g = at;\n    println(g(xs, 0));\n"
     "    return 0;\n}\n",
     ("function 'at' declares assurance proved but it is "
     "reached by an uncounted call site (witness: fn-value "
     "reference in 'main')")),
    ("file default contracted, main has no clause",
     ("assurance contracted;\nfn f(x: int) -> int\n"
     "    requires x >= 0\n{\n    return x;\n}\n"
     "fn main() -> int { println(f(1)); return 0; }\n"),
     ("function 'main' falls under the file assurance "
     "default contracted but has no requires/ensures "
     "clause (witness: no contract clause)")),
    ("duplicate directive",
     ("assurance contracted;\nassurance checked;\n"
     "fn main() -> int\n    assurance partial\n{\n"
     "    return 0;\n}\n"),
     "duplicate file assurance default in v1"),
    ("directive after a declaration",
     ("fn f(x: int) -> int { return x; }\n"
     "assurance contracted;\nfn main() -> int\n"
     "    assurance partial\n{\n    return f(1);\n}\n"),
     ("file assurance default must come before any "
     "declaration (put 'assurance contracted;' at the top "
     "of the file, among the imports)")),
    ("unknown directive level",
     "assurance silver;\nfn main() -> int { return 0; }\n",
     ("unknown assurance level 'silver' (expected checked, "
     "contracted, or proved)")),
    ("partial as directive",
     "assurance partial;\nfn main() -> int { return 0; }\n",
     ("assurance partial is a per-function opt-out from a "
     "file assurance default, not a file assurance "
     "default itself")),
    ("partial with no file default",
     ("fn f(x: int) -> int\n    assurance partial\n{\n"
     "    return x;\n}\nfn main() -> int { return f(1); }\n"),
     ("assurance partial needs a file assurance default in "
     "the same file (add 'assurance <level>;' at the top "
     "of the file, or declare a level instead)")),
    ("unknown clause level",
     ("fn f(x: int) -> int\n    assurance gold\n{\n"
     "    return x;\n}\nfn main() -> int { return f(1); }\n"),
     ("unknown assurance level 'gold' (expected checked, "
     "contracted, proved, or partial)")),
    ("duplicate clause",
     ("fn f(x: int) -> int\n    assurance checked\n"
     "    assurance contracted\n{\n    return x;\n}\n"
     "fn main() -> int { return f(1); }\n"),
     "duplicate assurance clause in v1"),
    ("effect after assurance (clause order)",
     ("fn f(x: int) -> int\n    assurance checked\n"
     "    effect total\n{\n    return x;\n}\n"
     "fn main() -> int { return f(1); }\n"),
     "effect must come before assurance"),
    ("requires after assurance (clause order)",
     ("fn f(x: int) -> int\n    assurance contracted\n"
     "    requires x >= 0\n{\n    return x;\n}\n"
     "fn main() -> int { return f(1); }\n"),
     "requires must come before assurance"),
    ("clause on a method",
     ("struct S { v: int }\nimpl S {\n"
     "    fn get(s: S) -> int\n        assurance checked\n"
     "    {\n        return s.v;\n    }\n}\n"
     "fn main() -> int { return 0; }\n"),
     "assurance clauses are not supported in methods in v1"),
    ("clause on an extern",
     ("extern fn puts(s: str) -> int\n    assurance checked;\n"
     "fn main() -> int { return 0; }\n"),
     ("assurance clauses are not supported in extern "
     "functions in v1")),
    ("clause on a lambda",
     ("fn main() -> int {\n"
     "    let f = fn(x: int) -> int assurance checked "
     "{ return x; };\n    println(f(1));\n    return 0;\n}\n"),
     "assurance clauses are not supported in lambdas in v1"),
    ("clause on a nested function",
     ("fn main() -> int {\n    fn helper(x: int) -> int\n"
     "        assurance checked\n    {\n"
     "        return x;\n    }\n    println(helper(1));\n"
     "    return 0;\n}\n"),
     ("assurance clauses are not supported in nested "
     "functions in v1")),
    ("clause on a trait method",
     ("trait T {\n    fn get(x: int) -> int "
     "assurance checked;\n}\nfn main() -> int { return 0; }\n"),
     ("assurance clauses are not supported in trait "
     "methods in v1")),
    ("clause on a generator",
     ("import \"generators.fg\";\nfn gen() -> Generator<int>\n"
     "    assurance checked\n{\n    yield 1;\n}\n"
     "fn main() -> int { return 0; }\n"),
     ("assurance clauses are not supported on generator "
     "functions in v1")),
    ("partial on a generator",
     ("import \"generators.fg\";\nassurance contracted;\n"
     "fn gen() -> Generator<int>\n    assurance partial\n"
     "{\n    yield 1;\n}\nfn main() -> int\n"
     "    assurance partial\n{\n    return 0;\n}\n"),
     ("assurance clauses are not supported on generator "
     "functions in v1")),
    ("directive without semicolon keeps placement error",
     "assurance proved\nfn main() -> int { return 0; }\n",
     ("assurance clauses belong between a function's "
     "return type and its body")),
]


def run(args, cwd, timeout=180):
    env = dict(os.environ)
    env.pop("QASIDA_COMPILER", None)
    return subprocess.run(args, cwd=cwd, capture_output=True,
                          text=True, env=env, timeout=timeout, check=False)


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
        r = run(FORGE + prefix + ["check", "--dump-assurance",
                                  path], ROOT)
        dumps[mode] = r.stderr
        check(f"{label} dump exact ({mode})",
              r.returncode == 0 and r.stdout == "ok: no errors\n"
              and r.stderr == expected,
              f"rc={r.returncode} err={r.stderr[:240]!r}")
    check(f"{label} dump byte-identical hosted vs python",
          dumps["hosted"] == dumps["python"] == expected)


def main():
    td = tempfile.mkdtemp(prefix="assurance-v1-")
    demo = os.path.join(ROOT, "examples", "assurance_demo.fg")

    print("demo program (both compilers)")
    emits = {}
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["run", demo], ROOT)
        check(f"demo run output ({mode})",
              r.returncode == 0 and r.stdout == DEMO_EXPECTED,
              f"rc={r.returncode} out={r.stdout[:80]!r} "
              f"err={r.stderr.strip()[:120]!r}")
        r = run(FORGE + prefix + ["emit", demo], ROOT)
        check(f"demo emit ok ({mode})", r.returncode == 0,
              f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
        emits[mode] = r.stdout if r.returncode == 0 else ""
        r = run(FORGE + prefix + ["check", "--dump-assurance",
                                  demo], ROOT)
        check(f"demo dump exact ({mode})",
              r.returncode == 0 and r.stdout == "ok: no errors\n"
              and r.stderr == DEMO_DUMP,
              f"rc={r.returncode} err={r.stderr[:200]!r}")
        r = run(FORGE + prefix + ["check", "--help"], ROOT)
        check(f"check --help lists --dump-assurance ({mode})",
              r.returncode == 0
              and "--dump-assurance" in r.stdout
              and "print assurance levels to stderr" in r.stdout,
              f"rc={r.returncode} out={r.stdout[:160]!r}")
    check("demo emit byte-identical hosted vs python",
          bool(emits["hosted"]) and emits["hosted"] == emits["python"])

    dump_case(td, "scope dump", SCOPE_PROG, SCOPE_DUMP, "scope.fg")
    dump_case(td, "checked floor dump", WEAKER_PROG, WEAKER_DUMP,
              "weaker.fg")

    print("import isolation (both compilers)")
    write_prog(td, "assurance contracted;\n"
               "fn lib_id(x: int) -> int\n"
               "    requires x >= 0\n{\n    return x;\n}\n",
               "lib_c.fg")
    write_prog(td, "fn lib_print(x: int) {\n"
               "    println(x);\n}\n", "lib_plain.fg")
    main_prog = write_prog(
        td,
        "assurance contracted;\nimport \"lib_c.fg\";\n"
        "import \"lib_plain.fg\";\n"
        "fn helper(x: int) -> int\n    requires x >= 0\n{\n"
        "    return lib_id(x);\n}\nfn main() -> int\n"
        "    assurance partial\n{\n"
        "    lib_print(helper(1));\n    return 0;\n}\n",
        "iso_main.fg")
    iso_expected = (
        "fn helper: contracted (file-default) requires "
        "PROVED 1 RUNTIME 0, effect total (inferred)\n"
        "fn main: checked (opt-out) no contract clause, "
        "effect never_panics (inferred)\n"
        "fn lib_id: contracted (file-default) requires "
        "PROVED 1 RUNTIME 0, effect total (inferred)\n"
        "fn lib_print: undeclared (inferred) no contract "
        "clause, effect never_panics (inferred)\n")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", "--dump-assurance",
                                  main_prog], ROOT)
        check(f"importer default does not leak into imports "
              f"({mode})",
              r.returncode == 0 and r.stderr == iso_expected,
              f"rc={r.returncode} err={r.stderr[:240]!r}")
    # The imported file's own default is enforced even when
    # the importer has none.
    write_prog(td, "assurance contracted;\n"
               "fn lib_bad(x: int) -> int {\n"
               "    return x;\n}\n", "lib_bad.fg")
    bad_main = write_prog(
        td, "import \"lib_bad.fg\";\nfn main() -> int {\n"
        "    return lib_bad(1);\n}\n", "iso_bad_main.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", bad_main], ROOT)
        check(f"imported file's own default enforced ({mode})",
              r.returncode != 0
              and "function 'lib_bad' falls under the file "
                  "assurance default contracted" in r.stderr,
              f"rc={r.returncode} err={r.stderr.strip()[:200]!r}")
    # proved is program-relative across imports: a try_call
    # of an imported proved function breaks the declaration
    # in this program (uncounted site).
    write_prog(td, "fn inc(x: int) -> int\n"
               "    requires x >= 0 && x < 100\n"
               "    ensures result == x + 1\n"
               "    effect total\n    assurance proved\n{\n"
               "    return x + 1;\n}\n", "lib_inc.fg")
    tc_main = write_prog(
        td, "import \"result.fg\";\nimport \"lib_inc.fg\";\n"
        "fn main() -> int {\n    println(inc(1));\n"
        "    let r: Result<int, str> = try_call(inc, 2);\n"
        "    println(r.ok);\n    return 0;\n}\n",
        "tc_main.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", tc_main], ROOT)
        check(f"proved broken by try_call in importer ({mode})",
              r.returncode != 0
              and "function 'inc' declares assurance proved "
                  "but it is reached by an uncounted call site "
                  "(witness: try_call call in 'main')"
                  in r.stderr,
              f"rc={r.returncode} err={r.stderr.strip()[:240]!r}")

    print("generator exemption (both compilers)")
    gen_prog = write_prog(
        td,
        "import \"generators.fg\";\nassurance contracted;\n"
        "fn gen() -> Generator<int> {\n    yield 1;\n"
        "    yield 2;\n}\nfn main() -> int\n"
        "    assurance partial\n{\n    return 0;\n}\n",
        "gen.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", "--dump-assurance",
                                  gen_prog], ROOT)
        check(f"generator summaries undeclared ({mode})",
              r.returncode == 0
              and "fn gen: undeclared (inferred)" in r.stderr
              and "fn gen_next: undeclared (inferred)"
                  in r.stderr,
              f"rc={r.returncode} err={r.stderr[:240]!r}")

    print("erasure: declarations do not change emitted C")
    with_decl = write_prog(td, pathlib.Path(demo).read_text(encoding="utf-8"),
                           "erase_decl.fg")
    plain = write_prog(
        td,
        "fn at(xs: [int], i: int) -> int\n"
        "    requires i >= 0 && i < len(xs)\n"
        "    ensures result == xs[i]\n"
        "    effect total\n{\n    return xs[i];\n}\n"
        "fn clamp(x: int, lo: int, hi: int) -> int\n"
        "    requires lo <= hi\n"
        "    ensures result >= lo && result <= hi\n{\n"
        "    if x < lo {\n        return lo;\n    }\n"
        "    if x > hi {\n        return hi;\n    }\n"
        "    return x;\n}\n"
        "fn main() -> int {\n"
        "    let xs: [int] = [10, 20, 30];\n"
        "    if 1 < len(xs) {\n"
        "        println(at(xs, 1));\n    }\n"
        "    println(clamp(99, 0, 10));\n    return 0;\n}\n",
        "erase_plain.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r1 = run(FORGE + prefix + ["emit", with_decl], ROOT)
        r2 = run(FORGE + prefix + ["emit", plain], ROOT)
        check(f"emit identical with/without declarations "
              f"({mode})",
              r1.returncode == 0 and r2.returncode == 0
              and bool(r1.stdout) and r1.stdout == r2.stdout,
              f"rc1={r1.returncode} rc2={r2.returncode}")

    print("fast mode: checker still enforces the declaration")
    fast_bad = write_prog(
        td, "assurance contracted;\nfn main() -> int {\n"
        "    println(1);\n    return 0;\n}\n", "fast_bad.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", "--mode", "fast",
                                  fast_bad], ROOT)
        check(f"fast check rejects clause-less main under "
              f"contracted ({mode})",
              r.returncode != 0
              and "falls under the file assurance default "
                  "contracted" in r.stderr,
              f"rc={r.returncode} err={r.stderr.strip()[:200]!r}")

    print("rejections (both compilers)")
    for name, prog, needle in ERROR_CASES:
        path = write_prog(td, prog, "err.fg")
        for mode, prefix in (("hosted", []),
                             ("python", ["--python"])):
            r = run(FORGE + prefix + ["check", path], ROOT)
            check(f"{name} rejected ({mode})",
                  r.returncode != 0 and needle in r.stderr,
                  f"rc={r.returncode} "
                  f"err={r.stderr.strip()[:220]!r}")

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
        r2 = run(FORGE + ["--python", "fmt", "--check", probe],
                 ROOT)
        ok = r2.returncode == 0 and after == src
    check("fmt rewrite idempotent on demo", ok,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
    fmt_src = write_prog(
        td,
        "import \"lib_c.fg\";\nassurance contracted;\n"
        "effect total;\n"
        "fn main() -> int\n    effect partial\n"
        "    assurance partial\n{\n"
        "    println(lib_id(1));\n    return 0;\n}\n",
        "fmt_order.fg")
    r = run(FORGE + ["--python", "fmt", fmt_src], ROOT)
    canonical = ("effect total;\nassurance contracted;\n\n"
                 "import \"lib_c.fg\";\n\n"
                 "fn main() -> int\n    effect partial\n"
                 "    assurance partial\n{\n"
                 "    println(lib_id(1));\n    return 0;\n}\n")
    ok = r.returncode == 0
    if ok:
        with open(fmt_src) as f:
            ok = f.read() == canonical
        r2 = run(FORGE + ["--python", "fmt", "--check", fmt_src],
                 ROOT)
        ok = ok and r2.returncode == 0
    check("fmt puts directives first (effect, assurance), "
          "idempotent", ok,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")

    print("step-6 cache stale probe (hosted)")
    cache_prog = ("fn main() -> int {\n    println(1);\n"
                  "    return 0;\n}\n")
    path = write_prog(td, cache_prog, "cache_probe.fg")
    r1 = run(FORGE + ["emit", path], ROOT)
    write_prog(td, "assurance contracted;\n" + cache_prog,
               "cache_probe.fg")
    r2 = run(FORGE + ["emit", path], ROOT)
    check("cache does not hide added file default",
          r1.returncode == 0 and r2.returncode != 0
          and "falls under the file assurance default "
              "contracted" in r2.stderr,
          f"rc1={r1.returncode} rc2={r2.returncode} "
          f"err={r2.stderr.strip()[:200]!r}")
    write_prog(td, "assurance checked;\n" + cache_prog,
               "cache_probe.fg")
    r3 = run(FORGE + ["check", "--dump-assurance", path], ROOT)
    check("dump prints after cache fill",
          r3.returncode == 0
          and r3.stderr == "fn main: checked (file-default) "
                           "no contract clause, effect "
                           "never_panics (inferred)\n",
          f"rc={r3.returncode} err={r3.stderr[:200]!r}")

    print("stdlib adoption (grep-counted)")
    import glob
    import re
    directive_files = []
    governed = 0
    clauses = 0
    proved_or_checked = 0
    for path in sorted(glob.glob(os.path.join(
            ROOT, "forge_lang", "stdlib", "*.fg"))):
        with open(path) as f:
            text = f.read()
        if re.search(r"^assurance contracted;", text, re.MULTILINE):
            directive_files.append(os.path.basename(path))
            governed += len(re.findall(r"^fn ", text, re.MULTILINE))
        clauses += len(re.findall(r"^    assurance contracted$",
                                  text, re.MULTILINE))
        proved_or_checked += len(re.findall(
            r"assurance (proved|checked)\b", text))
    check("1 stdlib file carries an assurance directive "
          "(slice.fg, 5 functions governed)",
          directive_files == ["slice.fg"] and governed == 5,
          f"directive_files={directive_files} "
          f"governed={governed}")
    check("8 stdlib functions carry an assurance contracted "
          "clause (13 adopted in total)",
          clauses == 8, f"clauses={clauses}")
    check("no stdlib proved/checked assurance (proved is "
          "program-relative; checked would be noise)",
          proved_or_checked == 0,
          f"proved_or_checked={proved_or_checked}")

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
