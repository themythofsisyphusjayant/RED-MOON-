#!/usr/bin/env python3
"""Effect levels v1: total / never_panics / unconfined,
(dump lines carry the governing source since file-level
effect defaults: declared / file-default / opt-out /
inferred; levels pinned here are unchanged),
inferred for every function, declared with an `effect`
clause between signature and body (after requires/ensures),
checked where declared, erased at runtime.

Both compilers must agree: run output, emitted C, dump
output, and rejection messages (with witnesses) are pinned
byte-identically where the brief requires it.

QASIDA_COMPILER is scrubbed in run() so a "hosted" run really
uses the hosted driver. Exits 0 only if every check passes.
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

DEMO_EXPECTED = "20\n10\nhello jayant\n60\n"
DEMO_DUMP = (
    "fn at: total (declared)\n"
    "fn clamp: total (declared)\n"
    "fn greet: never_panics (declared)\n"
    "fn sum: unconfined (declared)\n"
    "fn main: unconfined (inferred)\n"
)

# One program pinning the whole ladder: total (proved index,
# generic identity), never_panics (IO, while, recursion),
# unconfined (unproved index, extern, spawn, indirect call,
# try_call), methods dumped after functions, and a declared
# level weaker than inferred (allowed widening).
DUMP_PROG = """extern fn puts(s: str) -> int;
fn at(xs: [int], i: int) -> int
    requires i >= 0 && i < len(xs)
    effect total
{
    return xs[i];
}
fn ident<T>(x: T) -> T
    effect total
{
    return x;
}
fn greet(name: str)
    effect never_panics
{
    println("hello " + name);
}
fn spin(x: int) -> int {
    while x < 0 {
        return x;
    }
    return x;
}
fn count(n: int) -> int {
    if n == 0 {
        return 0;
    }
    return count(n);
}
fn raw(xs: [int], i: int) -> int {
    return xs[i];
}
fn weaker(x: int) -> int
    effect unconfined
{
    return x;
}
fn worker(n: int) {
    println(n);
}
fn spawner() -> int {
    scope {
        spawn worker(1);
    }
    return 0;
}
fn indirect(f: fn(int) -> int, x: int) -> int {
    return f(x);
}
struct Counter { v: int }
impl Counter {
    fn get(c: Counter) -> int {
        return c.v;
    }
    fn show(c: Counter) -> int {
        println(c.v);
        return c.v;
    }
}
fn main() -> int {
    let xs: [int] = [10, 20, 30];
    println(at(xs, 1));
    println(ident(7));
    greet("jayant");
    println(weaker(3));
    let c: Counter = Counter { v: 5 };
    println(c.get());
    return 0;
}
"""
DUMP_EXPECTED = (
    "fn puts: unconfined (inferred)\n"
    "fn at: total (declared)\n"
    "fn ident: total (declared)\n"
    "fn greet: never_panics (declared)\n"
    "fn spin: never_panics (inferred)\n"
    "fn count: never_panics (inferred)\n"
    "fn raw: unconfined (inferred)\n"
    "fn weaker: total (declared)\n"
    "fn worker: never_panics (inferred)\n"
    "fn spawner: unconfined (inferred)\n"
    "fn indirect: unconfined (inferred)\n"
    "fn main: never_panics (inferred)\n"
    "fn Counter__get: total (inferred)\n"
    "fn Counter__show: never_panics (inferred)\n"
)

# Contracts interaction: proved division is total; an
# unproved requires is the caller's panic source, a proved
# one is free; an unproved ensures is the callee's, a proved
# one is free.
CONTRACT_PROG = """fn div_by(a: int, b: int) -> int
    requires b > 1
    effect total
{
    return a / b;
}
fn caller_proved() -> int
    effect total
{
    return div_by(17, 5);
}
fn caller_unproved(b: int) -> int {
    return div_by(17, b);
}
fn bad_ensures(x: int) -> int
    ensures result > x
{
    return x;
}
fn good_ensures(x: int) -> int
    requires x >= 0 && x < 100
    ensures result > x
    effect total
{
    return x + 1;
}
fn main() -> int {
    println(caller_proved());
    println(good_ensures(1));
    return 0;
}
"""
CONTRACT_DUMP = (
    "fn div_by: total (declared)\n"
    "fn caller_proved: total (declared)\n"
    "fn caller_unproved: unconfined (inferred)\n"
    "fn bad_ensures: unconfined (inferred)\n"
    "fn good_ensures: total (declared)\n"
    "fn main: never_panics (inferred)\n"
)

# Erasure: the same program with and without declarations
# must emit byte-identical C in each compiler.
ERASE_DECL = """fn at(xs: [int], i: int) -> int
    requires i >= 0 && i < len(xs)
    effect total
{
    return xs[i];
}
fn greet(name: str)
    effect never_panics
{
    println("hello " + name);
}
fn main() -> int {
    let xs: [int] = [10, 20, 30];
    println(at(xs, 1));
    greet("jayant");
    return 0;
}
"""
ERASE_PLAIN = """fn at(xs: [int], i: int) -> int
    requires i >= 0 && i < len(xs)
{
    return xs[i];
}
fn greet(name: str) {
    println("hello " + name);
}
fn main() -> int {
    let xs: [int] = [10, 20, 30];
    println(at(xs, 1));
    greet("jayant");
    return 0;
}
"""

ERROR_CASES = [
    ("declared total, unproved index",
     "fn f(xs: [int], i: int) -> int\n    effect total\n{\n    return xs[i];\n}\nfn main() -> int { return 0; }\n",
     "function 'f' declares effect total but its inferred effect is unconfined (witness: index operation at 4:14)"),
    ("declared total, IO",
     "fn f(x: int) -> int\n    effect total\n{\n    println(x);\n    return x;\n}\nfn main() -> int { return 0; }\n",
     "function 'f' declares effect total but its inferred effect is never_panics (witness: call to 'println' at 4:5)"),
    ("declared never_panics, unproved overflow",
     "fn f(x: int) -> int\n    effect never_panics\n{\n    return x + 1;\n}\nfn main() -> int { return 0; }\n",
     "function 'f' declares effect never_panics but its inferred effect is unconfined (witness: arithmetic operation '+' at 4:14)"),
    ("declared total, recursion",
     "fn f(n: int) -> int\n    effect total\n{\n    if n == 0 {\n        return 0;\n    }\n    return f(n);\n}\nfn main() -> int { return 0; }\n",
     "function 'f' declares effect total but its inferred effect is never_panics (witness: call to 'f' at 7:12)"),
    ("declared total, while loop",
     "fn f(x: int) -> int\n    effect total\n{\n    while x < 0 {\n        return x;\n    }\n    return x;\n}\nfn main() -> int { return 0; }\n",
     "function 'f' declares effect total but its inferred effect is never_panics (witness: while loop at 4:5)"),
    ("clause order requires after effect",
     "fn f(x: int) -> int\n    effect total\n    requires x > 0\n{\n    return x;\n}\nfn main() -> int { return f(1); }\n",
     "requires must come before effect"),
    ("clause order ensures after effect",
     "fn f(x: int) -> int\n    effect total\n    ensures result > 0\n{\n    return x;\n}\nfn main() -> int { return f(1); }\n",
     "ensures must come before effect"),
    ("duplicate effect clause",
     "fn f(x: int) -> int\n    effect total\n    effect total\n{\n    return x;\n}\nfn main() -> int { return f(1); }\n",
     "duplicate effect clause in v1"),
    ("unknown effect level",
     "fn f(x: int) -> int\n    effect pure\n{\n    return x;\n}\nfn main() -> int { return f(1); }\n",
     "unknown effect level 'pure' (expected total, never_panics, unconfined, or partial)"),
    ("missing effect level",
     "fn f(x: int) -> int\n    effect\n{\n    return x;\n}\nfn main() -> int { return f(1); }\n",
     "effect clause needs a level (total, never_panics, or unconfined, or partial to opt out of a file effect default)"),
    ("method effect clause",
     "struct S { v: int }\nimpl S {\n    fn get(s: S) -> int\n        effect total\n    {\n        return s.v;\n    }\n}\nfn main() -> int { return 0; }\n",
     "effect clauses are not supported in methods in v1"),
    ("lambda effect clause",
     "fn main() -> int {\n    let g = fn (x: int) -> int effect total { return x; };\n    return g(1);\n}\n",
     "effect clauses are not supported in lambdas in v1"),
    ("nested effect clause",
     "fn main() -> int {\n    fn inner(x: int) -> int\n        effect total\n    {\n        return x;\n    }\n    return inner(1);\n}\n",
     "effect clauses are not supported in nested functions in v1"),
    ("extern effect clause",
     "extern fn puts(s: str) -> int\n    effect total;\nfn main() -> int { return 0; }\n",
     "effect clauses are not supported in extern functions in v1"),
    ("trait effect clause",
     "trait Show { fn show(x: int) -> int effect total; }\nfn main() -> int { return 0; }\n",
     "effect clauses are not supported in trait methods in v1"),
    ("generator effect clause",
     "fn gen() -> Generator<int>\n    effect total\n{\n    yield 1;\n}\nfn main() -> int { return 0; }\n",
     "effect clauses are not supported on generator functions in v1"),
    ("effect clause at top level",
     "effect total\nfn main() -> int { return 0; }\n",
     "effect clauses belong between a function's return type and its body"),
    ("effect clause as statement",
     "fn main() -> int {\n    effect total\n    return 0;\n}\n",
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
              f"rc={r.returncode} err={r.stderr[:200]!r}")
    check(f"{label} dump byte-identical hosted vs python",
          dumps["hosted"] == dumps["python"] == expected)


def main():
    td = tempfile.mkdtemp(prefix="effects-v1-")
    demo = os.path.join(ROOT, "examples", "effects_demo.fg")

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
              f"rc={r.returncode} err={r.stderr[:160]!r}")
    check("demo emit byte-identical hosted vs python",
          bool(emits["hosted"]) and emits["hosted"] == emits["python"])

    dump_case(td, "ladder dump", DUMP_PROG, DUMP_EXPECTED, "dump.fg")
    dump_case(td, "contracts interaction dump", CONTRACT_PROG,
              CONTRACT_DUMP, "contract_dump.fg")

    print("try_call widening dump (both compilers)")
    write_prog(td, "fn guard_target(n: int) -> int {\n    println(n);\n    return n;\n}\n",
               "effect_lib.fg")
    tried = write_prog(td, "import \"result.fg\";\nimport \"effect_lib.fg\";\n"
                       "fn tried() -> int {\n"
                       "    let r: Result<int, str> = try_call(guard_target, 1);\n"
                       "    if r.ok {\n        return 1;\n    }\n    return 0;\n}\n"
                       "fn main() -> int { return tried(); }\n",
                       "tried.fg")
    # result.fg's fallible front doors (try_parse_int /
    # try_parse_float, declared unconfined) and their digit
    # helper (file-default total) are dumped with the rest
    # of the imported module.
    tried_expected = ("fn tried: unconfined (inferred)\n"
                      "fn main: unconfined (inferred)\n"
                      "fn result_value_or: total (file-default)\n"
                      "fn result_is_digit: total (file-default)\n"
                      "fn try_parse_int: unconfined (declared)\n"
                      "fn try_parse_float: unconfined (declared)\n"
                      "fn guard_target: never_panics (inferred)\n")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", "--dump-effects", tried], ROOT)
        check(f"try_call dump exact ({mode})",
              r.returncode == 0 and r.stderr == tried_expected,
              f"rc={r.returncode} err={r.stderr[:200]!r}")

    print("erasure: declarations do not change emitted C")
    decl = write_prog(td, ERASE_DECL, "erase_decl.fg")
    plain = write_prog(td, ERASE_PLAIN, "erase_plain.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r1 = run(FORGE + prefix + ["emit", decl], ROOT)
        r2 = run(FORGE + prefix + ["emit", plain], ROOT)
        check(f"emit identical with/without declarations ({mode})",
              r1.returncode == 0 and r2.returncode == 0
              and bool(r1.stdout) and r1.stdout == r2.stdout,
              f"rc1={r1.returncode} rc2={r2.returncode}")

    print("rejections (both compilers)")
    for name, prog, needle in ERROR_CASES:
        path = write_prog(td, prog, "err.fg")
        for mode, prefix in (("hosted", []), ("python", ["--python"])):
            r = run(FORGE + prefix + ["check", path], ROOT)
            check(f"{name} rejected ({mode})",
                  r.returncode != 0 and needle in r.stderr,
                  f"rc={r.returncode} err={r.stderr.strip()[:200]!r}")

    print("fmt on the demo")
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

    print("step-6 cache stale probe (hosted)")
    # Compile once (fills cache), then strengthen the declared
    # level past what the body proves; the next emit must fail
    # the declaration check, never serve the stale cached C.
    # A dump run after that must still print the dump.
    cache_prog = ("fn f(x: int) -> int\n    effect never_panics\n{\n"
                  "    println(x);\n    return x;\n}\n"
                  "fn main() -> int { return f(1); }\n")
    path = write_prog(td, cache_prog, "cache_probe.fg")
    r1 = run(FORGE + ["emit", path], ROOT)
    write_prog(td, cache_prog.replace("never_panics", "total"),
               "cache_probe.fg")
    r2 = run(FORGE + ["emit", path], ROOT)
    check("cache does not hide strengthened declaration",
          r1.returncode == 0 and r2.returncode != 0
          and "declares effect total" in r2.stderr,
          f"rc1={r1.returncode} rc2={r2.returncode} err={r2.stderr.strip()[:160]!r}")
    write_prog(td, cache_prog, "cache_probe.fg")
    r3 = run(FORGE + ["check", "--dump-effects", path], ROOT)
    check("dump prints after cache fill",
          r3.returncode == 0
          and r3.stderr == "fn f: never_panics (declared)\nfn main: never_panics (inferred)\n",
          f"rc={r3.returncode} err={r3.stderr[:160]!r}")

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
