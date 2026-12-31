#!/usr/bin/env python3
"""Contracts v1: requires/ensures clauses between return type
and body, result in ensures, blame-correct forge_fail, tiny
interval prover with elision, --dump-contracts, fast mode
strips runtime residue, pure clauses only, top-level fns only.

Both compilers must agree: run output, emitted C, blame
messages, dump output, and rejection messages are pinned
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

MAIN_PROG = """import "result.fg";

fn at(xs: [int], i: int) -> int
    requires i >= 0 && i < len(xs)
    ensures result == xs[i]
{
    return xs[i];
}

fn get_or(xs: [int], i: int, fallback: int) -> int
    requires i >= 0
{
    if i < len(xs) {
        return at(xs, i);
    }
    return fallback;
}

fn first<T>(xs: [T]) -> T
    requires len(xs) > 0
{
    return xs[0];
}

fn safe_div(a: int, b: int) -> Result<int, str>
    ensures result.ok == (b != 0)
{
    if b == 0 {
        return Result { ok: false, value: 0, error: "division by zero" };
    }
    return Result { ok: true, value: a / b, error: "" };
}

fn with_default(x: int = 5) -> int
    requires x > 0
{
    return x;
}

fn variadic_sum(first: int, rest: ...int) -> int
    requires first > 0
{
    let mut total: int = first;
    let mut i: int = 0;
    while i < len(rest) {
        total = total + rest[i];
        i = i + 1;
    }
    return total;
}

fn main() -> int {
    let xs: [int] = [10, 20, 30];
    println(at(xs, 1));
    println(get_or(xs, 2, 0 - 1));
    println(get_or(xs, 9, 0 - 1));
    println(first(xs));
    let ys: [int] = [30, 40];
    println(first(ys));
    let r: Result<int, str> = safe_div(17, 5);
    println(r.ok);
    println(r.value);
    println(with_default());
    println(with_default(x: 7));
    println(variadic_sum(1, 2, 3));
    return 0;
}
"""
MAIN_EXPECTED = "20\n30\n-1\n10\n30\ntrue\n3\n5\n7\n6\n"

DUMP_PROG = """fn at(xs: [int], i: int) -> int
    requires i >= 0 && i < len(xs)
    ensures result == xs[i]
{
    return xs[i];
}
fn get_or(xs: [int], i: int, fallback: int) -> int
    requires i >= 0
{
    if i < len(xs) {
        return at(xs, i);
    }
    return fallback;
}
fn main() -> int {
    let xs: [int] = [10, 20, 30];
    println(at(xs, 1));
    println(get_or(xs, 2, 0 - 1));
    return 0;
}
"""
DUMP_EXPECTED = (
    "fn at requires: PROVED at 2 call sites, RUNTIME at 0\n"
    "fn at ensures: PROVED at 1 return sites, RUNTIME at 0\n"
    "fn get_or requires: PROVED at 1 call sites, RUNTIME at 0\n"
)

ELISION_PROG = """fn at(xs: [int], i: int) -> int
    requires i >= 0 && i < len(xs)
{
    return xs[i];
}
fn div_by(a: int, b: int) -> int
    requires b > 1
{
    return a / b;
}
fn main() -> int {
    let xs: [int] = [10, 20, 30];
    println(at(xs, 1));
    println(div_by(17, 5));
    return 0;
}
"""

FATAL_CASES = [
    ("caller broke requires",
     "fn at(xs: [int], i: int) -> int\n    requires i >= 0 && i < len(xs)\n{\n    return xs[i];\n}\nfn main() -> int {\n    let xs: [int] = [10, 20, 30];\n    println(at(xs, 5));\n    return 0;\n}\n",
     "contract failed: caller broke requires of at (i >= 0 && i < len(xs)) at prog.fg:"),
    ("callee broke ensures",
     "fn bad(x: int) -> int\n    ensures result > x\n{\n    return x;\n}\nfn main() -> int {\n    println(bad(1));\n    return 0;\n}\n",
     "contract failed: bad broke its ensures (result > x)"),
    ("contract expression fault is contract failure",
     "fn f(xs: [int], i: int) -> int\n    requires xs[i] > 0\n{\n    return xs[0];\n}\nfn main() -> int {\n    let xs: [int] = [10];\n    println(f(xs, 5));\n    return 0;\n}\n",
     "contract failed: caller broke requires of f (xs[i] > 0) at prog.fg:"),
]

ERROR_CASES = [
    ("impure contract call",
     "fn helper(x: int) -> int { return x; }\nfn f(x: int) -> int\n    requires helper(x) > 0\n{\n    return x;\n}\nfn main() -> int { return f(1); }\n",
     "contract expression must be pure in v1"),
    ("ensures on void",
     "fn f(x: int) -> void\n    ensures x > 0\n{\n    println(x);\n}\nfn main() -> int { f(1); return 0; }\n",
     "ensures clause on void function 'f'"),
    ("result in requires",
     "fn f(x: int) -> int\n    requires result > 0\n{\n    return x;\n}\nfn main() -> int { return f(1); }\n",
     "'result' is only available in an ensures clause"),
    ("result in body",
     "fn f(x: int) -> int\n    ensures result > 0\n{\n    return result;\n}\nfn main() -> int { return f(1); }\n",
     "'result' is only available in an ensures clause (rename the variable in the function body)"),
    ("duplicate clause",
     "fn f(x: int) -> int\n    requires x > 0\n    requires x < 10\n{\n    return x;\n}\nfn main() -> int { return f(1); }\n",
     "duplicate requires clause in v1"),
    ("clause order",
     "fn f(x: int) -> int\n    ensures result > 0\n    requires x > 0\n{\n    return x;\n}\nfn main() -> int { return f(1); }\n",
     "requires must come before ensures"),
    ("invariant on fn",
     "fn f(x: int) -> int\n    invariant x > 0\n{\n    return x;\n}\nfn main() -> int { return f(1); }\n",
     "invariant clauses belong inside a struct declaration, after its fields"),
    ("lambda contract",
     "fn main() -> int {\n    let g = fn (x: int) -> int requires x > 0 { return x; };\n    return g(1);\n}\n",
     "contracts are not supported in lambdas in v1"),
    ("nested contract",
     "fn main() -> int {\n    fn inner(x: int) -> int\n        requires x > 0\n    {\n        return x;\n    }\n    return inner(1);\n}\n",
     "contracts are not supported in nested functions in v1"),
    ("extern contract",
     "extern fn puts(s: str) -> int\n    requires len(s) > 0;\nfn main() -> int { return 0; }\n",
     "contracts are not supported in extern functions in v1"),
    ("default violates requires",
     "fn f(x: int = -1) -> int\n    requires x > 0\n{\n    return x;\n}\nfn main() -> int { return f(); }\n",
     ("default argument violates requires of 'f' (x > 0); "
     "counterexample: x = -1")),
    ("clause not bool",
     "fn f(x: int) -> int\n    requires x\n{\n    return x;\n}\nfn main() -> int { return f(1); }\n",
     "requires clause of 'f' must be bool, got int"),
    ("generic ensures equality over T",
     "fn first<T>(xs: [T]) -> T\n    ensures result == xs[0]\n{\n    return xs[0];\n}\nfn main() -> int { return first([1]); }\n",
     "operator '==' needs matching int, float, bool, str or enum operands, got T and T"),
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


def main():
    td = tempfile.mkdtemp(prefix="contracts-v1-")
    print("native main program (both compilers)")
    path = write_prog(td, MAIN_PROG, "main.fg")
    emits = {}
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["run", path], ROOT)
        check(f"main run output ({mode})",
              r.returncode == 0 and r.stdout == MAIN_EXPECTED,
              f"rc={r.returncode} out={r.stdout[:80]!r} err={r.stderr.strip()[:120]!r}")
        r = run(FORGE + prefix + ["emit", path], ROOT)
        check(f"main emit ok ({mode})", r.returncode == 0,
              f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
        emits[mode] = r.stdout if r.returncode == 0 else ""
    check("main emit byte-identical hosted vs python",
          bool(emits["hosted"]) and emits["hosted"] == emits["python"])

    print("dump-contracts (both compilers, byte-identical)")
    path = write_prog(td, DUMP_PROG, "dump.fg")
    dumps = {}
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", "--dump-contracts", path], ROOT)
        dumps[mode] = r.stderr
        check(f"dump output exact ({mode})",
              r.returncode == 0 and r.stdout == "ok: no errors\n"
              and r.stderr == DUMP_EXPECTED,
              f"rc={r.returncode} err={r.stderr[:160]!r}")
    check("dump byte-identical hosted vs python",
          dumps["hosted"] == dumps["python"] == DUMP_EXPECTED)

    # Generic contracted callee: the call site uses the base
    # name while the template node carries type params, so
    # the hosted prover must resolve base -> template (the
    # Python mirror resolves to the monomorphised spec).
    # Regression: hosted counted this 0/0 and kept the
    # runtime residue where Python proved and elided to
    # NULL, breaking main-emit byte parity above.
    print("generic contracted callee (both compilers)")
    generic_prog = (
        "fn first<T>(xs: [T]) -> T\n"
        "    requires len(xs) > 0\n"
        "{\n"
        "    return xs[0];\n"
        "}\n"
        "fn head_or(xs: [int]) -> int {\n"
        "    if len(xs) > 0 {\n"
        "        return first(xs);\n"
        "    }\n"
        "    return 0 - 1;\n"
        "}\n"
        "fn main() -> int {\n"
        "    let ys: [int] = [30, 40];\n"
        "    println(first(ys));\n"
        "    println(head_or(ys));\n"
        "    return 0;\n"
        "}\n")
    generic_dump = (
        "fn first requires: PROVED at 2 call sites, "
        "RUNTIME at 0\n")
    path = write_prog(td, generic_prog, "generic.fg")
    generic_emits = {}
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", "--dump-contracts", path],
                ROOT)
        check(f"generic dump exact ({mode})",
              r.returncode == 0 and r.stdout == "ok: no errors\n"
              and r.stderr == generic_dump,
              f"rc={r.returncode} err={r.stderr[:160]!r}")
        r = run(FORGE + prefix + ["emit", path], ROOT)
        generic_emits[mode] = r.stdout if r.returncode == 0 else ""
        check(f"generic requires elided to NULL ({mode})",
              r.returncode == 0
              and "caller broke requires of first" not in r.stdout,
              f"rc={r.returncode}")
    check("generic emit byte-identical hosted vs python",
          bool(generic_emits["hosted"])
          and generic_emits["hosted"] == generic_emits["python"])

    print("elision in emitted C (both compilers)")
    path = write_prog(td, ELISION_PROG, "elision.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["emit", path], ROOT)
        c = r.stdout
        # The at() body read and div_by() division are proved:
        # no checked getter / forge_div for them. (The runtime
        # header still defines the helpers; look at call sites
        # in the function bodies by checking the plain forms.)
        check(f"bounds check elided ({mode})",
              r.returncode == 0 and "(xs).data[i]" in c,
              f"rc={r.returncode}")
        check(f"div check elided ({mode})",
              r.returncode == 0 and "(a / b)" in c and "forge_div(a, b)" not in c,
              f"rc={r.returncode}")

    print("fatal blame (both compilers)")
    for name, prog, needle in FATAL_CASES:
        path = write_prog(td, prog, "prog.fg")
        for mode, prefix in (("hosted", []), ("python", ["--python"])):
            r = run(FORGE + prefix + ["run", path], ROOT)
            check(f"{name} ({mode})",
                  r.returncode != 0 and needle in r.stderr,
                  f"rc={r.returncode} err={r.stderr.strip()[:160]!r}")

    print("try_call does not catch contract failure (both compilers)")
    write_prog(td, "fn g(x: int) -> int\n    requires x > 0\n{\n    return x;\n}\n", "contract_lib.fg")
    path = write_prog(td, "import \"result.fg\";\nimport \"contract_lib.fg\";\nfn main() -> int {\n    let r: Result<int, str> = try_call(g, 0 - 1);\n    println(r.ok);\n    return 0;\n}\n", "trycall.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["run", path], ROOT)
        check(f"try_call does not catch contract failure ({mode})",
              r.returncode != 0 and "contract failed: caller broke requires of g (x > 0) at indirect call" in r.stderr,
              f"rc={r.returncode} err={r.stderr.strip()[:160]!r}")

    print("rejections (both compilers)")
    for name, prog, needle in ERROR_CASES:
        path = write_prog(td, prog, "err.fg")
        for mode, prefix in (("hosted", []), ("python", ["--python"])):
            r = run(FORGE + prefix + ["check", path], ROOT)
            check(f"{name} rejected ({mode})",
                  r.returncode != 0 and needle in r.stderr,
                  f"rc={r.returncode} err={r.stderr.strip()[:160]!r}")

    print("fast mode strips runtime residue (python codegen path)")
    path = write_prog(td, FATAL_CASES[1][1], "fast.fg")
    r = run(FORGE + ["--python", "run", "--mode", "fast", path], ROOT)
    check("fast run ignores broken ensures",
          r.returncode == 0 and r.stdout == "1\n",
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr.strip()[:120]!r}")
    r = run(FORGE + ["--python", "emit", "--mode", "fast", path], ROOT)
    check("fast emit has no contract residue",
          r.returncode == 0 and "FORGE_CONTRACTS 1" not in r.stdout
          and "__forge_contract_site" not in r.stdout
          and "broke its ensures" not in r.stdout,
          f"rc={r.returncode}")

    print("backend rejection (python target check)")
    path = write_prog(td, DUMP_PROG, "backend.fg")
    for target in ("big32", "wasm", "cuda"):
        r = run(FORGE + ["--python", "check", "--target", target, path], ROOT)
        check(f"{target} named rejection",
              r.returncode != 0
              and f"contracts are not supported on the {target} backend in v1" in r.stderr,
              f"rc={r.returncode} err={r.stderr.strip()[:160]!r}")

    print("freestanding scalar contract (both compilers)")
    free_prog = ("fn f(x: int) -> int\n    requires x > 0\n    ensures result > 0\n"
                 "{\n    return x;\n}\nfn main() -> int { return f(1); }\n")
    path = write_prog(td, free_prog, "free.fg")
    emits = {}
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["emit", "--freestanding", path], ROOT)
        emits[mode] = r.stdout if r.returncode == 0 else ""
        check(f"freestanding emit checks contract ({mode})",
              r.returncode == 0 and "FORGE_FAIL_CONTRACT" in r.stdout,
              f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
    check("freestanding emit byte-identical",
          bool(emits["hosted"]) and emits["hosted"] == emits["python"])

    print("fmt on the demo")
    demo = os.path.join(ROOT, "examples", "contracts_demo.fg")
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
    # Compile once (fills cache), then change only the clause
    # text; the next emit must carry the new clause, never the
    # stale cached C.
    cache_prog = ("fn f(x: int) -> int\n    requires x > 0\n{\n    return x;\n}\n"
                  "fn main() -> int { println(f(0 - 1)); return 0; }\n")
    path = write_prog(td, cache_prog, "cache_probe.fg")
    r1 = run(FORGE + ["emit", path], ROOT)
    write_prog(td, cache_prog.replace("x > 0", "x > 1"), "cache_probe.fg")
    r2 = run(FORGE + ["emit", path], ROOT)
    check("cache serves new clause after edit",
          r1.returncode == 0 and r2.returncode == 0
          and "(x > 0)" in r1.stdout and "(x > 1)" in r2.stdout
          and "(x > 0)" not in r2.stdout,
          f"rc1={r1.returncode} rc2={r2.returncode}")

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
