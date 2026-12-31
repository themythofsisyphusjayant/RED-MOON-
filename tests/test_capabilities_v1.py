#!/usr/bin/env python3
"""Capability effects v1: clock/console/file/machine/net/process.

Every function has an inferred capability set — the union
over its direct builtins and its callees — computed by the
effect walker's fixpoint (recursion included). Unknown
callee shapes (extern, indirect through a plain fn type,
try_call of an undeclared function, unknown-receiver
method) widen to all six, never silently capability-free
(an indirect call through a capability-row fn type joins
exactly that row: test_capability_row_v1.py);
spawn joins process plus the spawned function's set. A
declared `capabilities <set>` clause, or a file
`capabilities <set>;` default holding every top-level
non-extern function defined in that file (own clause
replaces it, `capabilities partial` opts out), narrower
than the inferred set is a checker error naming the first
missing capability and a witness chain to the builtin that
exercises it. `total` implies the empty set; `never_panics`
constrains panics, not capabilities; declared `unconfined`
imposes no ceiling. Methods, externs, closures and
generator functions are exempt from declarations (the v1
scope) but inferred and dumped. Defaults never leak across
imports. --dump-capabilities shows the inferred set plus
the governing ceiling.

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

DEMO_EXPECTED = "hello world\n10\n"
DEMO_DUMP = (
    "fn clamp: [] (file-default [])\n"
    "fn greet: [console] (declared [console])\n"
    "fn load: [file] (declared [file])\n"
    "fn main: [console] (opt-out)\n"
)

# Whole scope in one program: generic template under the
# default, own wider clause replacing the default, opt-out,
# exempt extern (all six) and method (inferred only).
SCOPE_PROG = """capabilities none;

extern fn puts(s: str) -> int;
fn ident<T>(x: T) -> T {
    return x;
}
fn clamp(x: int) -> int
    capabilities file
{
    return x;
}
fn raw(xs: [int], i: int) -> int
    capabilities partial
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
    capabilities partial
{
    println(clamp(ident(3)));
    return 0;
}
"""
SCOPE_DUMP = (
    "fn puts: [clock, console, file, machine, net, process] "
    "(inferred)\n"
    "fn ident: [] (file-default [])\n"
    "fn clamp: [] (declared [file])\n"
    "fn raw: [] (opt-out)\n"
    "fn main: [console] (opt-out)\n"
    "fn Counter__show: [console] (inferred)\n"
)

# Recursion/mutual recursion union + spawn joining process
# and the spawned set.
RECURSE_PROG = """fn ping(n: int) -> int {
    if n <= 0 {
        println(n);
        return 0;
    }
    return pong(n - 1);
}
fn pong(n: int) -> int {
    return ping(n - 1);
}
fn worker(n: int) {
    println(n);
}
fn spawner() -> int
    capabilities console, process
{
    spawn worker(1);
    return ping(2);
}
fn main() -> int {
    println(spawner());
    return 0;
}
"""
RECURSE_DUMP = (
    "fn ping: [console] (inferred)\n"
    "fn pong: [console] (inferred)\n"
    "fn worker: [console] (inferred)\n"
    "fn spawner: [console, process] "
    "(declared [console, process])\n"
    "fn main: [console, process] (inferred)\n"
)

# Ladder interaction: total implies [], never_panics may
# print, unconfined (unproved index) stays capability-free.
LADDER_PROG = """fn pure(x: int) -> int
    effect total
    capabilities file
{
    return x;
}
fn greet(name: str)
    effect never_panics
    capabilities console
{
    println("hello", name);
}
fn raw(xs: [int], i: int) -> int
    effect unconfined
    capabilities none
{
    return xs[i];
}
fn main() -> int {
    greet("world");
    println(pure(1));
    return 0;
}
"""
LADDER_DUMP = (
    "fn pure: [] (declared [file])\n"
    "fn greet: [console] (declared [console])\n"
    "fn raw: [] (declared [])\n"
    "fn main: [console] (inferred)\n"
)

# Assurance interaction: proved + capabilities none kept;
# the capabilities clause is not the effect promise.
PROVED_PROG = """fn at(xs: [int], i: int) -> int
    requires i >= 0 && i < len(xs)
    ensures result == xs[i]
    effect total
    capabilities none
    assurance proved
{
    return xs[i];
}
fn main() -> int {
    let xs: [int] = [10, 20, 30];
    if 1 < len(xs) {
        println(at(xs, 1));
    }
    return 0;
}
"""
PROVED_DUMP = (
    "fn at: [] (declared [])\n"
    "fn main: [console] (inferred)\n"
)

ERROR_CASES = [
    ("declared narrower, direct builtin",
     ("fn f(path: str) -> str\n    capabilities console\n"
     "{\n    return read_file(path);\n}\n"
     "fn main() -> int { println(f(\"x\")); return 0; }\n"),
     ("function 'f' declares capabilities [console] but its "
     "inferred capabilities include file (witness: "
     "f -> read_file at 4:12)")),
    ("declared narrower, witness chain through callees",
     ("fn load(path: str) -> str {\n"
     "    return read_file(path);\n}\n"
     "fn mid(path: str) -> str {\n"
     "    return load(path);\n}\n"
     "fn f(path: str) -> str\n    capabilities console\n"
     "{\n    return mid(path);\n}\n"
     "fn main() -> int { println(f(\"x\")); return 0; }\n"),
     ("function 'f' declares capabilities [console] but its "
     "inferred capabilities include file (witness: "
     "f -> mid -> load -> read_file at 2:12)")),
    ("file default narrower, IO main",
     ("capabilities none;\nfn main() -> int {\n"
     "    println(1);\n    return 0;\n}\n"),
     ("function 'main' falls under the file capabilities "
     "default [] but its inferred capabilities include "
     "console (witness: main -> println at 3:5)")),
    ("extern call widens to all",
     ("extern fn puts(s: str) -> int;\n"
     "fn f() -> int\n    capabilities none\n"
     "{\n    return puts(\"x\");\n}\n"
     "fn main() -> int { return f(); }\n"),
     ("function 'f' declares capabilities [] but its "
     "inferred capabilities include clock (witness: "
     "f -> puts at 5:12)")),
    ("indirect call widens to all",
     ("fn f(g: fn(int) -> int, x: int) -> int\n"
     "    capabilities none\n"
     "{\n    return g(x);\n}\n"
     "fn inc(x: int) -> int { return x + 1; }\n"
     "fn main() -> int { println(f(inc, 1)); return 0; }\n"),
     ("function 'f' declares capabilities [] but its "
     "inferred capabilities include clock (witness: "
     "f -> indirect call at 4:12)")),
    ("try_call widens to all",
     ("import \"result.fg\";\nimport \"aba.fg\";\n"
     "fn f() -> int\n    capabilities console\n"
     "{\n    let r: Result<int, str> = "
     "try_call(aba_digit, \"a\");\n"
     "    println(r.ok);\n    return 0;\n}\n"
     "fn main() -> int { return f(); }\n"),
     ("function 'f' declares capabilities [console] but its "
     "inferred capabilities include clock (witness: "
     "f -> try_call at 6:31)")),
    ("spawn without process",
     ("fn worker(n: int) {\n    println(n);\n}\n"
     "fn spawner() -> int\n    capabilities console\n"
     "{\n    spawn worker(1);\n    return 0;\n}\n"
     "fn main() -> int { return spawner(); }\n"),
     ("function 'spawner' declares capabilities [console] "
     "but its inferred capabilities include process "
     "(witness: spawner -> spawn operation at 7:5)")),
    ("spawn joins spawned set",
     ("fn worker(n: int) {\n    println(n);\n}\n"
     "fn spawner() -> int\n    capabilities process\n"
     "{\n    spawn worker(1);\n    return 0;\n}\n"
     "fn main() -> int { return spawner(); }\n"),
     ("function 'spawner' declares capabilities [process] "
     "but its inferred capabilities include console "
     "(witness: spawner -> worker -> println at 2:5)")),
    (("proved without effect promise, capabilities do not "
     "substitute"),
     ("fn at(xs: [int], i: int) -> int\n"
     "    requires i >= 0 && i < len(xs)\n"
     "    ensures result == xs[i]\n"
     "    capabilities none\n"
     "    assurance proved\n"
     "{\n    return xs[i];\n}\n"
     "fn main() -> int {\n    let xs: [int] = [1, 2];\n"
     "    if 1 < len(xs) { println(at(xs, 1)); }\n"
     "    return 0;\n}\n"),
     ("function 'at' declares assurance proved but has no "
     "governing effect promise (witness: no effect clause "
     "or file effect default)")),
    ("duplicate directive",
     ("capabilities none;\ncapabilities console;\n"
     "fn main() -> int\n    capabilities partial\n"
     "{\n    return 0;\n}\n"),
     "duplicate file capabilities default in v1"),
    ("directive after a declaration",
     ("fn f(x: int) -> int { return x; }\n"
     "capabilities none;\nfn main() -> int\n"
     "    capabilities partial\n"
     "{\n    return f(1);\n}\n"),
     ("file capabilities default must come before any "
     "declaration (put 'capabilities none;' at the top "
     "of the file, among the imports)")),
    ("unknown directive capability",
     "capabilities env;\nfn main() -> int { return 0; }\n",
     ("unknown capability 'env' (expected clock, console, "
     "file, machine, net, process, or none)")),
    ("partial as directive",
     "capabilities partial;\nfn main() -> int { return 0; }\n",
     ("capabilities partial is a per-function opt-out from "
     "a file capabilities default, not a file capabilities "
     "default itself")),
    ("partial with no file default",
     ("fn f(x: int) -> int\n    capabilities partial\n"
     "{\n    return x;\n}\n"
     "fn main() -> int { return f(1); }\n"),
     ("capabilities partial needs a file capabilities "
     "default in the same file (add 'capabilities <set>;' "
     "at the top of the file, or declare a set instead)")),
    ("unknown clause capability",
     ("fn f(x: int) -> int\n    capabilities random\n"
     "{\n    return x;\n}\n"
     "fn main() -> int { return f(1); }\n"),
     ("unknown capability 'random' (expected clock, console, "
     "file, machine, net, process, none, or partial)")),
    ("duplicate capability in clause",
     ("fn f(x: int) -> int\n    capabilities file, file\n"
     "{\n    return x;\n}\n"
     "fn main() -> int { return f(1); }\n"),
     ("duplicate capability 'file' in capabilities clause "
     "in v1")),
    ("none combined with others",
     ("fn f(x: int) -> int\n    capabilities none, file\n"
     "{\n    return x;\n}\n"
     "fn main() -> int { return f(1); }\n"),
     ("capabilities none cannot be combined with other "
     "capabilities")),
    ("partial combined with others",
     ("capabilities none;\n"
     "fn f(x: int) -> int\n    capabilities partial, file\n"
     "{\n    return x;\n}\n"
     "fn main() -> int\n    capabilities partial\n"
     "{\n    return f(1);\n}\n"),
     ("capabilities partial is a per-function opt-out from "
     "a file capabilities default and cannot be combined "
     "with other capabilities")),
    ("trailing comma",
     ("fn f(x: int) -> int\n    capabilities file,\n"
     "{\n    return x;\n}\n"
     "fn main() -> int { return f(1); }\n"),
     "capabilities clause needs a capability name after ','"),
    ("duplicate clause",
     ("fn f(x: int) -> int\n    capabilities none\n"
     "    capabilities console\n{\n    return x;\n}\n"
     "fn main() -> int { return f(1); }\n"),
     "duplicate capabilities clause in v1"),
    ("effect after capabilities (clause order)",
     ("fn f(x: int) -> int\n    capabilities none\n"
     "    effect total\n{\n    return x;\n}\n"
     "fn main() -> int { return f(1); }\n"),
     "effect must come before capabilities"),
    ("capabilities after assurance (clause order)",
     ("fn f(x: int) -> int\n    assurance checked\n"
     "    capabilities none\n{\n    return x;\n}\n"
     "fn main() -> int { return f(1); }\n"),
     "capabilities must come before assurance"),
    ("clause on a method",
     ("struct S { v: int }\nimpl S {\n"
     "    fn get(s: S) -> int\n        capabilities none\n"
     "    {\n        return s.v;\n    }\n}\n"
     "fn main() -> int { return 0; }\n"),
     ("capabilities clauses are not supported in methods "
     "in v1")),
    ("clause on an extern",
     ("extern fn puts(s: str) -> int\n"
     "    capabilities none;\n"
     "fn main() -> int { return 0; }\n"),
     ("capabilities clauses are not supported in extern "
     "functions in v1")),
    ("partial clause on a lambda",
     ("fn main() -> int {\n"
     "    let f = fn(x: int) -> int capabilities partial "
     "{ return x; };\n    println(f(1));\n"
     "    return 0;\n}\n"),
     ("capabilities partial is a per-function opt-out from "
      "a file capabilities default and is not supported "
      "in lambdas in v1")),
    ("clause on a nested function",
     ("fn main() -> int {\n    fn helper(x: int) -> int\n"
     "        capabilities none\n    {\n"
     "        return x;\n    }\n    println(helper(1));\n"
     "    return 0;\n}\n"),
     ("capabilities clauses are not supported in nested "
     "functions in v1")),
    ("clause on a trait method",
     ("trait T {\n    fn get(x: int) -> int "
     "capabilities none;\n}\n"
     "fn main() -> int { return 0; }\n"),
     ("capabilities clauses are not supported in trait "
     "methods in v1")),
    ("clause on a generator",
     ("import \"generators.fg\";\nfn gen() -> Generator<int>\n"
     "    capabilities none\n{\n    yield 1;\n}\n"
     "fn main() -> int { return 0; }\n"),
     ("capabilities clauses are not supported on generator "
     "functions in v1")),
    ("partial on a generator",
     ("import \"generators.fg\";\ncapabilities none;\n"
     "fn gen() -> Generator<int>\n"
     "    capabilities partial\n{\n    yield 1;\n}\n"
     "fn main() -> int\n    capabilities partial\n"
     "{\n    return 0;\n}\n"),
     ("capabilities clauses are not supported on generator "
     "functions in v1")),
    ("directive without semicolon keeps placement error",
     "capabilities file\nfn main() -> int { return 0; }\n",
     ("capabilities clauses belong between a function's "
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
        r = run(FORGE + prefix + ["check", "--dump-capabilities",
                                  path], ROOT)
        dumps[mode] = r.stderr
        check(f"{label} dump exact ({mode})",
              r.returncode == 0 and r.stdout == "ok: no errors\n"
              and r.stderr == expected,
              f"rc={r.returncode} err={r.stderr[:240]!r}")
    check(f"{label} dump byte-identical hosted vs python",
          dumps["hosted"] == dumps["python"] == expected)


def main():
    td = tempfile.mkdtemp(prefix="capabilities-v1-")
    demo = os.path.join(ROOT, "examples",
                        "capabilities_demo.fg")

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
        r = run(FORGE + prefix + ["check", "--dump-capabilities",
                                  demo], ROOT)
        check(f"demo dump exact ({mode})",
              r.returncode == 0 and r.stdout == "ok: no errors\n"
              and r.stderr == DEMO_DUMP,
              f"rc={r.returncode} err={r.stderr[:200]!r}")
        r = run(FORGE + prefix + ["check", "--help"], ROOT)
        check(f"check --help lists --dump-capabilities ({mode})",
              r.returncode == 0
              and "--dump-capabilities" in r.stdout
              and "print capability sets to stderr" in r.stdout,
              f"rc={r.returncode} out={r.stdout[:160]!r}")
    check("demo emit byte-identical hosted vs python",
          bool(emits["hosted"]) and emits["hosted"] == emits["python"])

    dump_case(td, "scope dump", SCOPE_PROG, SCOPE_DUMP,
              "scope.fg")
    dump_case(td, "recursion/spawn dump", RECURSE_PROG,
              RECURSE_DUMP, "recurse.fg")
    dump_case(td, "ladder dump", LADDER_PROG, LADDER_DUMP,
              "ladder.fg")
    dump_case(td, "proved dump", PROVED_PROG, PROVED_DUMP,
              "proved.fg")

    print("import isolation (both compilers)")
    write_prog(td, "capabilities none;\n"
               "fn lib_id(x: int) -> int {\n"
               "    return x;\n}\n",
               "lib_none.fg")
    write_prog(td, "fn lib_print(x: int) {\n"
               "    println(x);\n}\n", "lib_plain.fg")
    main_prog = write_prog(
        td,
        "capabilities none;\nimport \"lib_none.fg\";\n"
        "import \"lib_plain.fg\";\n"
        "fn helper(x: int) -> int {\n"
        "    return lib_id(x);\n}\nfn main() -> int\n"
        "    capabilities partial\n{\n"
        "    lib_print(helper(1));\n    return 0;\n}\n",
        "iso_main.fg")
    iso_expected = (
        "fn helper: [] (file-default [])\n"
        "fn main: [console] (opt-out)\n"
        "fn lib_id: [] (file-default [])\n"
        "fn lib_print: [console] (inferred)\n")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", "--dump-capabilities",
                                  main_prog], ROOT)
        check(f"importer default does not leak into imports "
              f"({mode})",
              r.returncode == 0 and r.stderr == iso_expected,
              f"rc={r.returncode} err={r.stderr[:240]!r}")
    # The imported file's own default is enforced even when
    # the importer has none.
    write_prog(td, "capabilities none;\n"
               "fn lib_bad(x: int) -> int {\n"
               "    println(x);\n    return x;\n}\n",
               "lib_bad.fg")
    bad_main = write_prog(
        td, "import \"lib_bad.fg\";\nfn main() -> int {\n"
        "    return lib_bad(1);\n}\n", "iso_bad_main.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", bad_main], ROOT)
        check(f"imported file's own default enforced ({mode})",
              r.returncode != 0
              and "function 'lib_bad' falls under the file "
                  "capabilities default []" in r.stderr,
              f"rc={r.returncode} err={r.stderr.strip()[:200]!r}")

    print("generator exemption (both compilers)")
    gen_prog = write_prog(
        td,
        "import \"generators.fg\";\ncapabilities none;\n"
        "fn gen() -> Generator<int> {\n    yield 1;\n"
        "    yield 2;\n}\nfn main() -> int\n"
        "    capabilities partial\n{\n    return 0;\n}\n",
        "gen.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", "--dump-capabilities",
                                  gen_prog], ROOT)
        check(f"generator summaries inferred-only ({mode})",
              r.returncode == 0
              and "fn gen: [] (inferred)" in r.stderr
              and "fn gen_next: [] (inferred)" in r.stderr,
              f"rc={r.returncode} err={r.stderr[:240]!r}")

    print("erasure: declarations do not change emitted C")
    with_decl = write_prog(td, pathlib.Path(demo).read_text(encoding="utf-8"),
                           "erase_decl.fg")
    plain = write_prog(
        td,
        "fn clamp(x: int, lo: int, hi: int) -> int {\n"
        "    if x < lo {\n        return lo;\n    }\n"
        "    if x > hi {\n        return hi;\n    }\n"
        "    return x;\n}\n"
        "fn greet(name: str) {\n"
        "    println(\"hello\", name);\n}\n"
        "fn load(path: str) -> str {\n"
        "    return read_file(path);\n}\n"
        "fn main() -> int {\n"
        "    greet(\"world\");\n"
        "    println(clamp(99, 0, 10));\n"
        "    return 0;\n}\n",
        "erase_plain.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r1 = run(FORGE + prefix + ["emit", with_decl], ROOT)
        r2 = run(FORGE + prefix + ["emit", plain], ROOT)
        check(f"emit identical with/without declarations "
              f"({mode})",
              r1.returncode == 0 and r2.returncode == 0
              and bool(r1.stdout) and r1.stdout == r2.stdout,
              f"rc1={r1.returncode} rc2={r2.returncode}")

    print("fast mode: checker still enforces the ceiling")
    fast_bad = write_prog(
        td, "capabilities none;\nfn main() -> int {\n"
        "    println(1);\n    return 0;\n}\n", "fast_bad.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", "--mode", "fast",
                                  fast_bad], ROOT)
        check(f"fast check rejects IO main under none ({mode})",
              r.returncode != 0
              and "falls under the file capabilities default []"
                  in r.stderr,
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
        "import \"lib_none.fg\";\nassurance checked;\n"
        "capabilities file, console;\n"
        "effect never_panics;\n"
        "fn main() -> int\n    effect partial\n"
        "    capabilities partial\n"
        "    assurance partial\n{\n"
        "    println(lib_id(1));\n    return 0;\n}\n",
        "fmt_order.fg")
    r = run(FORGE + ["--python", "fmt", fmt_src], ROOT)
    canonical = ("effect never_panics;\n"
                 "capabilities console, file;\n"
                 "assurance checked;\n\n"
                 "import \"lib_none.fg\";\n\n"
                 "fn main() -> int\n    effect partial\n"
                 "    capabilities partial\n"
                 "    assurance partial\n{\n"
                 "    println(lib_id(1));\n    return 0;\n}\n")
    ok = r.returncode == 0
    if ok:
        with open(fmt_src) as f:
            ok = f.read() == canonical
        r2 = run(FORGE + ["--python", "fmt", "--check", fmt_src],
                 ROOT)
        ok = ok and r2.returncode == 0
    check("fmt puts directives first (effect, capabilities, "
          "assurance), canonical list, idempotent", ok,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")

    print("step-6 cache stale probe (hosted)")
    cache_prog = ("fn main() -> int {\n    println(1);\n"
                  "    return 0;\n}\n")
    path = write_prog(td, cache_prog, "cache_probe.fg")
    r1 = run(FORGE + ["emit", path], ROOT)
    write_prog(td, "capabilities none;\n" + cache_prog,
               "cache_probe.fg")
    r2 = run(FORGE + ["emit", path], ROOT)
    check("cache does not hide added file default",
          r1.returncode == 0 and r2.returncode != 0
          and "falls under the file capabilities default []"
              in r2.stderr,
          f"rc1={r1.returncode} rc2={r2.returncode} "
          f"err={r2.stderr.strip()[:200]!r}")
    write_prog(td, "capabilities console;\n" + cache_prog,
               "cache_probe.fg")
    r3 = run(FORGE + ["check", "--dump-capabilities", path], ROOT)
    check("dump prints after cache fill",
          r3.returncode == 0
          and r3.stderr == "fn main: [console] "
                           "(file-default [console])\n",
          f"rc={r3.returncode} err={r3.stderr[:200]!r}")

    print("stdlib adoption (grep-counted)")
    import glob
    import re
    directive_files = []
    governed = 0
    clauses = 0
    for path in sorted(glob.glob(os.path.join(
            ROOT, "forge_lang", "stdlib", "*.fg"))):
        with open(path) as f:
            text = f.read()
        m = re.search(r"^capabilities ([a-z, ]+);", text, re.MULTILINE)
        if m:
            directive_files.append(
                (os.path.basename(path), m.group(1)))
            governed += len(re.findall(r"^fn ", text, re.MULTILINE))
        clauses += len(re.findall(r"^    capabilities ",
                                  text, re.MULTILINE))
    check("11 stdlib files carry a capabilities directive "
          "(77 functions governed)",
          directive_files == ADOPT_FILES
          and governed == ADOPT_GOVERNED,
          f"directive_files={directive_files} "
          f"governed={governed}")
    check("0 stdlib functions carry an own capabilities "
          "clause (adoption is whole-file)",
          clauses == ADOPT_CLAUSES, f"clauses={clauses}")

    print()
    if FAILURES:
        print(f"FAIL: {len(FAILURES)} check(s) failed:")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    print("ALL PASS")
    return 0


ADOPT_FILES = [
    ("base64.fg", "none"), ("binsearch.fg", "none"),
    ("bisect.fg", "none"), ("checksum.fg", "none"),
    ("counter.fg", "none"), ("decimal.fg", "none"),
    ("dirs.fg", "file"), ("operator.fg", "none"),
    ("sleep.fg", "clock"), ("slice.fg", "none"),
    ("stdio.fg", "console"),
]
ADOPT_GOVERNED = 77
ADOPT_CLAUSES = 0

if __name__ == "__main__":
    raise SystemExit(main())
