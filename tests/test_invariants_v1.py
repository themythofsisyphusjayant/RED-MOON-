#!/usr/bin/env python3
"""Invariants v1: struct invariant clauses, checked at
construction and after field/index mutation, blame at the
site that breaks it, usable as prover facts, --dump-contracts
struct lines, fast mode strips runtime residue, pure clauses
only, generic structs rejected in v1.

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

MAIN_PROG = """struct Account {
    balance: int;
    cap: int;
    invariant balance >= 0 && balance <= cap;
}

impl Account {
    fn withdraw(a: Account, amount: int) -> Account {
        let mut next: Account = a;
        next.balance = a.balance - amount;
        return next;
    }
}

struct Outer {
    inner: Account;
    tag: int;
    invariant tag >= 0;
}

struct Buf {
    data: [int];
    n: int;
    invariant n > 0 && n <= len(data);
}

fn last(b: Buf) -> int {
    return b.data[b.n - 1];
}

fn main() -> int {
    let mut acct: Account = Account { balance: 50, cap: 100 };
    acct.balance = 70;
    println(acct.balance);
    let poorer: Account = acct.withdraw(20);
    println(poorer.balance);
    let mut outer: Outer = Outer { inner: acct, tag: 1 };
    outer.inner.balance = 60;
    println(outer.inner.balance);
    outer.tag = 2;
    println(outer.tag);
    let mut buf: Buf = Buf { data: [4, 8, 15], n: 3 };
    buf.data[0] = 5;
    println(last(buf));
    println(buf.data[0]);
    return 0;
}
"""
MAIN_EXPECTED = "70\n50\n60\n2\n15\n5\n"

DUMP_PROG = """struct Account {
    balance: int;
    cap: int;
    invariant balance >= 0 && balance <= cap;
}
fn make(balance: int, cap: int) -> Account {
    return Account { balance: balance, cap: cap };
}
fn main() -> int {
    let mut a: Account = Account { balance: 50, cap: 100 };
    a.balance = 70;
    let b: Account = make(10, 20);
    println(a.balance + b.balance);
    return 0;
}
"""
DUMP_EXPECTED = (
    "struct Account invariant: PROVED at 1 sites, RUNTIME at 2\n"
)

ELISION_PROG = """struct Pos {
    v: int;
    invariant v >= 0;
}
struct Buf {
    data: [int];
    n: int;
    invariant n > 0 && n <= len(data);
}
fn last(b: Buf) -> int {
    return b.data[b.n - 1];
}
fn main() -> int {
    let mut p: Pos = Pos { v: 3 };
    p.v = 5;
    let buf: Buf = Buf { data: [4, 8, 15], n: 3 };
    println(p.v + last(buf));
    return 0;
}
"""

ACCT = ("struct Account {\n    balance: int;\n    cap: int;\n"
        "    invariant balance >= 0 && balance <= cap;\n}\n")
FATAL_CASES = [
    ("construction breaks invariant",
     ACCT + "fn main() -> int {\n    let a: Account = Account { balance: 0 - 1, cap: 100 };\n    println(a.balance);\n    return 0;\n}\n",
     "contract failed: invariant of Account broken (balance >= 0 && balance <= cap) at prog.fg:"),
    ("field assignment breaks invariant",
     ACCT + "fn main() -> int {\n    let mut a: Account = Account { balance: 50, cap: 100 };\n    a.balance = 0 - 5;\n    println(a.balance);\n    return 0;\n}\n",
     "contract failed: invariant of Account broken (balance >= 0 && balance <= cap) at prog.fg:"),
    ("mutating method breaks invariant",
     ACCT + "impl Account {\n    fn withdraw(a: Account, amount: int) -> Account {\n        let mut next: Account = a;\n        next.balance = a.balance - amount;\n        return next;\n    }\n}\nfn main() -> int {\n    let a: Account = Account { balance: 50, cap: 100 };\n    let b: Account = a.withdraw(60);\n    println(b.balance);\n    return 0;\n}\n",
     "contract failed: invariant of Account broken (balance >= 0 && balance <= cap) at prog.fg:"),
    ("nested container breaks invariant",
     ACCT + "struct Outer {\n    inner: Account;\n    tag: int;\n    invariant tag >= 0;\n}\nfn main() -> int {\n    let mut o: Outer = Outer { inner: Account { balance: 50, cap: 100 }, tag: 1 };\n    o.inner.balance = 0 - 1;\n    println(o.inner.balance);\n    return 0;\n}\n",
     "contract failed: invariant of Account broken (balance >= 0 && balance <= cap) at prog.fg:"),
    ("index assignment breaks invariant",
     "struct Arr {\n    items: [int];\n    invariant items[0] >= 0;\n}\nfn main() -> int {\n    let mut a: Arr = Arr { items: [1, 2] };\n    a.items[0] = 0 - 1;\n    println(a.items[0]);\n    return 0;\n}\n",
     "contract failed: invariant of Arr broken (items[0] >= 0) at prog.fg:"),
    ("self-referential field assignment breaks invariant",
     ACCT + "fn main() -> int {\n    let mut a: Account = Account { balance: 50, cap: 100 };\n    a.balance = a.balance - 60;\n    println(a.balance);\n    return 0;\n}\n",
     "contract failed: invariant of Account broken (balance >= 0 && balance <= cap) at prog.fg:"),
    ("clause fault is invariant failure",
     "struct Arr {\n    items: [int];\n    invariant items[1] > 0;\n}\nfn main() -> int {\n    let a: Arr = Arr { items: [1] };\n    println(a.items[0]);\n    return 0;\n}\n",
     "contract failed: invariant of Arr broken (items[1] > 0) at prog.fg:"),
]

ERROR_CASES = [
    ("impure invariant call",
     "fn helper(x: int) -> int { return x; }\nstruct S {\n    v: int;\n    invariant helper(v) > 0;\n}\nfn main() -> int { return 0; }\n",
     "invariant expression must be pure in v1"),
    ("duplicate invariant",
     "struct S {\n    v: int;\n    invariant v > 0;\n    invariant v < 10;\n}\nfn main() -> int { return 0; }\n",
     "duplicate invariant clause in v1 (join conditions with &&)"),
    ("field after invariant",
     "struct S {\n    v: int;\n    invariant v > 0;\n    w: int;\n}\nfn main() -> int { return 0; }\n",
     "struct fields must come before the invariant clause"),
    ("generic struct invariant",
     "struct Box<T> {\n    v: T;\n    invariant true;\n}\nfn main() -> int { return 0; }\n",
     "invariants are not supported on generic structs in v1 (struct 'Box')"),
    ("invariant not bool",
     "struct S {\n    v: int;\n    invariant v;\n}\nfn main() -> int { return 0; }\n",
     "invariant clause of 'S' must be bool, got int"),
    ("result in invariant",
     "struct S {\n    v: int;\n    invariant result > 0;\n}\nfn main() -> int { return 0; }\n",
     "'result' is not available in an invariant clause"),
    ("invariant on fn",
     "fn f(x: int) -> int\n    invariant x > 0\n{\n    return x;\n}\nfn main() -> int { return f(1); }\n",
     "invariant clauses belong inside a struct declaration, after its fields"),
    ("unknown field in invariant",
     "struct S {\n    v: int;\n    invariant w > 0;\n}\nfn main() -> int { return 0; }\n",
     "w"),
]

EFFECTS_PROG = """struct Pos {
    v: int;
    invariant v >= 0;
}
fn make(x: int) -> Pos {
    return Pos { v: x };
}
fn make_lit() -> Pos {
    return Pos { v: 3 };
}
fn get(p: Pos) -> int {
    return p.v;
}
fn main() -> int {
    println(get(make_lit()));
    return 0;
}
"""
EFFECTS_EXPECTED = (
    "fn make: unconfined (inferred)\n"
    "fn make_lit: total (inferred)\n"
    "fn get: total (inferred)\n"
    "fn main: never_panics (inferred)\n"
)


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
    td = tempfile.mkdtemp(prefix="invariants-v1-")
    print("native main program (both compilers)")
    path = write_prog(td, MAIN_PROG, "main.fg")
    emits = {}
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["run", path], ROOT)
        check(f"main run output ({mode})",
              r.returncode == 0 and r.stdout == MAIN_EXPECTED,
              f"rc={r.returncode} out={r.stdout[:80]!r} err={r.stderr.strip()[:160]!r}")
        r = run(FORGE + prefix + ["emit", path], ROOT)
        check(f"main emit ok ({mode})", r.returncode == 0,
              f"rc={r.returncode} err={r.stderr.strip()[:160]!r}")
        emits[mode] = r.stdout if r.returncode == 0 else ""
    check("main emit byte-identical hosted vs python",
          bool(emits["hosted"]) and emits["hosted"] == emits["python"])

    print("dump-contracts struct lines (both compilers, byte-identical)")
    path = write_prog(td, DUMP_PROG, "dump.fg")
    dumps = {}
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", "--dump-contracts", path], ROOT)
        dumps[mode] = r.stderr
        check(f"dump output exact ({mode})",
              r.returncode == 0 and r.stdout == "ok: no errors\n"
              and r.stderr == DUMP_EXPECTED,
              f"rc={r.returncode} err={r.stderr[:200]!r}")
    check("dump byte-identical hosted vs python",
          dumps["hosted"] == dumps["python"] == DUMP_EXPECTED)

    print("elision in emitted C (both compilers)")
    path = write_prog(td, ELISION_PROG, "elision.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["emit", path], ROOT)
        c = r.stdout
        check(f"proved sites emit no invariant check ({mode})",
              r.returncode == 0 and "__forge_inv" not in c
              and "invariant of" not in c,
              f"rc={r.returncode}")
        check(f"bounds check elided by invariant fact ({mode})",
              r.returncode == 0 and "((b).data).data[" in c
              and "forge_int_get" not in c.split("last(")[-1].split("}")[0]
              if "last(" in c else False,
              f"rc={r.returncode}")

    print("fatal blame (both compilers)")
    for name, prog, needle in FATAL_CASES:
        path = write_prog(td, prog, "prog.fg")
        for mode, prefix in (("hosted", []), ("python", ["--python"])):
            r = run(FORGE + prefix + ["run", path], ROOT)
            check(f"{name} ({mode})",
                  r.returncode != 0 and needle in r.stderr,
                  f"rc={r.returncode} err={r.stderr.strip()[:200]!r}")

    print("try_call does not catch invariant failure (both compilers)")
    # (try_call returning a struct does not compile in C even
    # without invariants — pre-existing; the maker returns int.)
    write_prog(td, ACCT + "fn make(x: int) -> int {\n    let a: Account = Account { balance: x, cap: 100 };\n    return a.balance;\n}\n",
               "invariant_lib.fg")
    path = write_prog(td, "import \"result.fg\";\nimport \"invariant_lib.fg\";\nfn main() -> int {\n    let r: Result<int, str> = try_call(make, 0 - 1);\n    println(r.ok);\n    return 0;\n}\n", "trycall.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["run", path], ROOT)
        check(f"try_call does not catch invariant failure ({mode})",
              r.returncode != 0 and "contract failed: invariant of Account broken" in r.stderr,
              f"rc={r.returncode} err={r.stderr.strip()[:200]!r}")

    print("rejections (both compilers)")
    for name, prog, needle in ERROR_CASES:
        path = write_prog(td, prog, "err.fg")
        for mode, prefix in (("hosted", []), ("python", ["--python"])):
            r = run(FORGE + prefix + ["check", path], ROOT)
            check(f"{name} rejected ({mode})",
                  r.returncode != 0 and needle in r.stderr,
                  f"rc={r.returncode} err={r.stderr.strip()[:200]!r}")

    print("effects: unproved invariant check is a panic source")
    path = write_prog(td, EFFECTS_PROG, "effects.fg")
    dumps = {}
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", "--dump-effects", path], ROOT)
        dumps[mode] = r.stderr
        check(f"effects dump exact ({mode})",
              r.returncode == 0 and r.stderr == EFFECTS_EXPECTED,
              f"rc={r.returncode} err={r.stderr[:200]!r}")
    check("effects dump byte-identical hosted vs python",
          dumps["hosted"] == dumps["python"] == EFFECTS_EXPECTED)

    print("fast mode strips runtime residue (python codegen path)")
    path = write_prog(td, FATAL_CASES[0][1], "fast.fg")
    r = run(FORGE + ["--python", "run", "--mode", "fast", path], ROOT)
    check("fast run ignores broken invariant",
          r.returncode == 0 and r.stdout == "-1\n",
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr.strip()[:160]!r}")
    r = run(FORGE + ["--python", "emit", "--mode", "fast", path], ROOT)
    check("fast emit has no invariant residue",
          r.returncode == 0 and "FORGE_CONTRACTS 1" not in r.stdout
          and "__forge_inv" not in r.stdout
          and "invariant of Account" not in r.stdout,
          f"rc={r.returncode}")

    print("backend rejection (python target check)")
    path = write_prog(td, MAIN_PROG, "backend.fg")
    for target in ("big32", "wasm", "cuda"):
        r = run(FORGE + ["--python", "check", "--target", target, path], ROOT)
        check(f"{target} named rejection",
              r.returncode != 0
              and f"invariants are not supported on the {target} backend in v1" in r.stderr,
              f"rc={r.returncode} err={r.stderr.strip()[:200]!r}")
    path = write_prog(td, "import \"slice.fg\";\nfn main() -> int {\n    println(1);\n    return 0;\n}\n",
                      "backend_unused.fg")
    r = run(FORGE + ["--python", "check", "--target", "big32", path], ROOT)
    check("unused invariant stdlib struct does not reject",
          r.returncode == 0,
          f"rc={r.returncode} err={r.stderr.strip()[:200]!r}")

    print("freestanding invariant (both compilers)")
    free_prog = ("struct Pos {\n    v: int;\n    invariant v >= 0;\n}\n"
                 "fn make(x: int) -> Pos {\n    return Pos { v: x };\n}\n"
                 "fn main() -> int { return make(1).v; }\n")
    path = write_prog(td, free_prog, "free.fg")
    emits = {}
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["emit", "--freestanding", path], ROOT)
        emits[mode] = r.stdout if r.returncode == 0 else ""
        check(f"freestanding emit checks invariant ({mode})",
              r.returncode == 0 and "FORGE_FAIL_CONTRACT" in r.stdout
              and "invariant of Pos" in r.stdout,
              f"rc={r.returncode} err={r.stderr.strip()[:160]!r}")
    check("freestanding emit byte-identical",
          bool(emits["hosted"]) and emits["hosted"] == emits["python"])

    print("fmt on the demo")
    demo = os.path.join(ROOT, "examples", "invariants_demo.fg")
    r = run(FORGE + ["--python", "fmt", "--check", demo], ROOT)
    check("fmt --check passes on demo", r.returncode == 0,
          f"rc={r.returncode} err={r.stderr.strip()[:160]!r}")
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
          f"rc={r.returncode} err={r.stderr.strip()[:160]!r}")

    print("step-6 cache stale probe (hosted)")
    cache_prog = ("struct Pos {\n    v: int;\n    invariant v >= 0;\n}\n"
                  "fn make(x: int) -> Pos {\n    return Pos { v: x };\n}\n"
                  "fn main() -> int { println(make(0 - 1).v); return 0; }\n")
    path = write_prog(td, cache_prog, "cache_probe.fg")
    r1 = run(FORGE + ["emit", path], ROOT)
    write_prog(td, cache_prog.replace("v >= 0", "v >= 1"), "cache_probe.fg")
    r2 = run(FORGE + ["emit", path], ROOT)
    check("cache serves new invariant after edit",
          r1.returncode == 0 and r2.returncode == 0
          and "(v >= 0)" in r1.stdout and "(v >= 1)" in r2.stdout
          and "(v >= 0)" not in r2.stdout,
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
