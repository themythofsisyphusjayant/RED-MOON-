#!/usr/bin/env python3
"""Old/new v1: old(expr) in ensures snapshots expr's entry
value, checked against result at every return.

Snapshot semantics pinned here: value copy of a snapshot-safe
type (scalars, structs/tuples/enums of scalars) taken at
entry after the requires check; a fault while snapshotting
is the ensures contract failure. Array/str-bearing shapes
are named rejections — a shallow copy would alias mutable
state (element mutation through an alias is visible, probed
21 Dec 2026), so old(len(xs)) / old(xs[i]) / old(s.field)
are the spellings. Fast mode strips snapshots with the rest
of the contract residue. Both compilers must agree on run
output, emitted C, blame, dump output and rejections.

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

fn deposit(a: Account, amount: int) -> Account
    requires amount >= 0 && a.balance + amount <= a.cap
    ensures result.balance == old(a.balance) + amount && result.cap == old(a).cap
{
    return Account { balance: a.balance + amount, cap: a.cap };
}

fn grow(mut xs: [int], v: int) -> int
    ensures result == old(len(xs)) + 1
{
    push(xs, v);
    return len(xs);
}

fn bump_first(mut xs: [int]) -> int
    requires len(xs) > 0
    ensures result == old(xs[0]) + 1
{
    xs[0] = xs[0] + 1;
    return xs[0];
}

fn inc(x: int) -> int
    requires x >= 0 && x < 100
    ensures result == old(x) + 1
    effect total
{
    return x + 1;
}

enum Sig { Pos, Neg }

fn flip(p: (int, int)) -> (int, int)
    ensures result.0 == old(p).1 && result.1 == old(p).0
{
    return (p.1, p.0);
}

fn keep(s: Sig) -> Sig
    ensures result == old(s)
{
    return s;
}

fn main() -> int {
    let acct: Account = Account { balance: 50, cap: 100 };
    let richer: Account = deposit(acct, 20);
    println(richer.balance);
    println(richer.cap);
    let xs: [int] = [10, 20, 30];
    println(grow(xs, 40));
    println(len(xs));
    println(bump_first(xs));
    println(xs[0]);
    println(inc(41));
    let q: (int, int) = flip((3, 7));
    println(q.0);
    println(q.1);
    match keep(Pos()) {
        Pos => { println(1); }
        Neg => { println(0); }
    }
    return 0;
}
"""
# grow/bump_first take `mut xs` (explicit-mut params):
# push/element writes are visible to the caller, so the
# caller's len(xs) is 4 after grow, and xs[0] is 11.
MAIN_EXPECTED = "70\n100\n4\n4\n11\n11\n42\n7\n3\n1\n"

# Aliasing soundness: the snapshot must NOT move when the
# array is mutated through an alias after entry. A shallow
# old(xs) would read 99 here; old(xs[0]) reads the entry 1.
ALIAS_PROG = """fn sneaky(mut xs: [int]) -> int
    requires len(xs) > 0
    ensures result == old(xs[0])
{
    let mut ys: [int] = xs;
    ys[0] = 99;
    return 1;
}
fn main() -> int {
    let xs: [int] = [1, 2, 3];
    println(sneaky(xs));
    println(xs[0]);
    return 0;
}
"""

DUMP_PROG = """fn inc(x: int) -> int
    ensures result == old(x) + 1
{
    return x + 1;
}
fn grow(mut xs: [int]) -> int
    ensures result == old(len(xs)) + 1
{
    push(xs, 9);
    return len(xs);
}
fn main() -> int {
    let xs: [int] = [1, 2];
    println(inc(1));
    println(grow(xs));
    return 0;
}
"""
# inc is proved (stable snapshot old(x) == x seeded); grow
# stays runtime (len changes under push, no such fact).
DUMP_EXPECTED = (
    "fn inc ensures: PROVED at 1 return sites, RUNTIME at 0\n"
    "fn grow ensures: PROVED at 0 return sites, RUNTIME at 1\n"
)

FATAL_CASES = [
    ("callee broke ensures against old",
     "fn f(x: int) -> int\n    ensures result == old(x) + 1\n{\n    return x;\n}\nfn main() -> int { println(f(1)); return 0; }\n",
     "contract failed: f broke its ensures (result == old(x) + 1)"),
    ("snapshot fault is ensures failure",
     "fn f(xs: [int], i: int) -> int\n    ensures result == old(xs[i])\n{\n    return 0;\n}\nfn main() -> int { let xs: [int] = [1]; println(f(xs, 5)); return 0; }\n",
     "contract failed: f broke its ensures (result == old(xs[i]))"),
    ("alias mutation does not move the snapshot (broken promise caught)",
     "fn f(mut xs: [int]) -> int\n    requires len(xs) > 0\n    ensures result == old(xs[0])\n{\n    let mut ys: [int] = xs;\n    ys[0] = 99;\n    return xs[0];\n}\nfn main() -> int { let xs: [int] = [1]; println(f(xs)); return 0; }\n",
     "contract failed: f broke its ensures (result == old(xs[0]))"),
]

ERROR_CASES = [
    ("old in requires",
     "fn f(x: int) -> int\n    requires old(x) > 0\n{ return x; }\nfn main() -> int { return f(1); }\n",
     "'old()' is only available in an ensures clause"),
    ("old in body",
     "fn f(x: int) -> int { return old(x); }\nfn main() -> int { return f(1); }\n",
     "'old()' is only available in an ensures clause"),
    ("old(result)",
     "fn f(x: int) -> int\n    ensures result == old(result)\n{ return x; }\nfn main() -> int { return f(1); }\n",
     "old(result) is not supported in v1"),
    ("nested old",
     "fn f(x: int) -> int\n    ensures result == old(old(x))\n{ return x; }\nfn main() -> int { return f(1); }\n",
     "nested old() is not supported in v1"),
    ("old arity",
     "fn f(x: int) -> int\n    ensures result == old(x, x)\n{ return x; }\nfn main() -> int { return f(1); }\n",
     "old() takes exactly one argument"),
    ("old of impure expr",
     "fn helper(x: int) -> int { return x; }\nfn f(x: int) -> int\n    ensures result == old(helper(x))\n{ return x; }\nfn main() -> int { return f(1); }\n",
     "contract expression must be pure in v1"),
    ("old of array",
     "fn f(xs: [int]) -> int\n    ensures result == len(old(xs))\n{ return len(xs); }\nfn main() -> int { return f([1]); }\n",
     "old() cannot snapshot a value of type readonly [int] in v1"),
    ("old of str",
     "fn f(s: str) -> int\n    ensures result == len(old(s))\n{ return len(s); }\nfn main() -> int { return f(\"a\"); }\n",
     "old() cannot snapshot a value of type str in v1"),
    ("old of struct containing array",
     "struct B { items: [int]; }\nfn f(b: B) -> int\n    ensures result == old(b).items[0]\n{ return 1; }\nfn main() -> int { return 0; }\n",
     "old() cannot snapshot a value of type readonly B in v1"),
    ("old in invariant",
     "struct B { n: int; invariant old(n) >= 0; }\nfn main() -> int { return 0; }\n",
     "'old()' is not available in an invariant clause"),
    ("fn named old",
     "fn old(x: int) -> int { return x; }\nfn main() -> int { return 0; }\n",
     "'old' is reserved for ensures snapshots"),
    ("old of generic parameter",
     "fn f<T>(x: T) -> int\n    ensures result == old(x)\n{ return 1; }\nfn main() -> int { return f(1); }\n",
     "old() cannot snapshot a value of type T in v1"),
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


def main():
    td = tempfile.mkdtemp(prefix="oldnew-v1-")
    print("native main program (both compilers)")
    path = write_prog(td, MAIN_PROG, "main.fg")
    emits = {}
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["run", path], ROOT)
        check(f"main run output ({mode})",
              r.returncode == 0 and r.stdout == MAIN_EXPECTED,
              f"rc={r.returncode} out={r.stdout[:80]!r} "
              f"err={r.stderr.strip()[:120]!r}")
        r = run(FORGE + prefix + ["emit", path], ROOT)
        check(f"main emit ok ({mode})", r.returncode == 0,
              f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
        emits[mode] = r.stdout if r.returncode == 0 else ""
        check(f"snapshot temp emitted ({mode})",
              "__forge_old_0" in emits[mode])
    check("main emit byte-identical hosted vs python",
          bool(emits["hosted"]) and emits["hosted"] == emits["python"])

    print("aliasing soundness (both compilers)")
    path = write_prog(td, ALIAS_PROG, "alias.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["run", path], ROOT)
        check(f"snapshot survives alias mutation ({mode})",
              r.returncode == 0 and r.stdout == "1\n99\n",
              f"rc={r.returncode} out={r.stdout!r} "
              f"err={r.stderr.strip()[:120]!r}")

    print("dump-contracts unchanged shape (both compilers)")
    path = write_prog(td, DUMP_PROG, "dump.fg")
    dumps = {}
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", "--dump-contracts", path],
                ROOT)
        dumps[mode] = r.stderr
        check(f"dump output exact ({mode})",
              r.returncode == 0 and r.stdout == "ok: no errors\n"
              and r.stderr == DUMP_EXPECTED,
              f"rc={r.returncode} err={r.stderr[:160]!r}")
    check("dump byte-identical hosted vs python",
          dumps["hosted"] == dumps["python"] == DUMP_EXPECTED)

    print("effects: snapshot does not falsely deny total")
    eff_prog = (
        "fn inc(x: int) -> int\n"
        "    requires x >= 0 && x < 100\n"
        "    ensures result == old(x) + 1\n"
        "    effect total\n"
        "{\n    return x + 1;\n}\n"
        "fn first(xs: [int]) -> int\n"
        "    requires len(xs) > 0\n"
        "    ensures result >= 0 || result < 0\n"
        "{\n    return xs[0];\n}\n"
        "fn main() -> int { println(inc(1)); return 0; }\n")
    path = write_prog(td, eff_prog, "eff.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", "--dump-effects", path],
                ROOT)
        check(f"inc total with old snapshot ({mode})",
              r.returncode == 0 and "fn inc: total (declared)" in r.stderr,
              f"rc={r.returncode} err={r.stderr[:160]!r}")

    print("fatal blame (both compilers)")
    for name, prog, needle in FATAL_CASES:
        path = write_prog(td, prog, "prog.fg")
        for mode, prefix in (("hosted", []), ("python", ["--python"])):
            r = run(FORGE + prefix + ["run", path], ROOT)
            check(f"{name} ({mode})",
                  r.returncode != 0 and needle in r.stderr,
                  f"rc={r.returncode} err={r.stderr.strip()[:160]!r}")

    print("rejections (both compilers)")
    for name, prog, needle in ERROR_CASES:
        path = write_prog(td, prog, "err.fg")
        for mode, prefix in (("hosted", []), ("python", ["--python"])):
            r = run(FORGE + prefix + ["check", path], ROOT)
            check(f"{name} rejected ({mode})",
                  r.returncode != 0 and needle in r.stderr,
                  f"rc={r.returncode} err={r.stderr.strip()[:160]!r}")

    print("fast mode strips snapshots (python codegen path)")
    path = write_prog(td, FATAL_CASES[0][1], "fast.fg")
    r = run(FORGE + ["--python", "run", "--mode", "fast", path], ROOT)
    check("fast run ignores broken ensures",
          r.returncode == 0 and r.stdout == "1\n",
          f"rc={r.returncode} out={r.stdout!r} "
          f"err={r.stderr.strip()[:120]!r}")
    r = run(FORGE + ["--python", "emit", "--mode", "fast", path], ROOT)
    check("fast emit has no snapshot residue",
          r.returncode == 0 and "__forge_old" not in r.stdout
          and "broke its ensures" not in r.stdout,
          f"rc={r.returncode}")

    print("backend rejection (python target check)")
    path = write_prog(td, DUMP_PROG, "backend.fg")
    for target in ("big32", "wasm", "cuda"):
        r = run(FORGE + ["--python", "check", "--target", target,
                         path], ROOT)
        check(f"{target} named rejection",
              r.returncode != 0
              and f"contracts are not supported on the {target} "
                  f"backend in v1" in r.stderr,
              f"rc={r.returncode} err={r.stderr.strip()[:160]!r}")

    print("freestanding old() (both compilers)")
    free_prog = ("fn f(x: int) -> int\n"
                 "    ensures result == old(x) + 1\n"
                 "{\n    return x + 1;\n}\n"
                 "fn main() -> int { return f(1); }\n")
    path = write_prog(td, free_prog, "free.fg")
    emits = {}
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["emit", "--freestanding", path],
                ROOT)
        emits[mode] = r.stdout if r.returncode == 0 else ""
        check(f"freestanding emit snapshots ({mode})",
              r.returncode == 0 and "__forge_old_0" in r.stdout,
              f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
    check("freestanding emit byte-identical",
          bool(emits["hosted"]) and emits["hosted"] == emits["python"])

    print("stdlib adoption runs (both compilers)")
    std_prog = (
        "import \"bisect.fg\";\nimport \"counter.fg\";\n"
        "import \"decimal.fg\";\nimport \"slice.fg\";\n"
        "fn main() -> int {\n"
        "    let xs: [int] = [1, 3, 5];\n"
        "    let ins: [int] = bi_insort_int(xs, 4);\n"
        "    println(len(ins));\n"
        "    println(ins[2]);\n"
        "    let c: Counter = counter_inc(counter_new(), 7);\n"
        "    println(len(c.keys));\n"
        "    println(dec_abs(0 - 42));\n"
        "    let s: Slice = slice_of([9, 8, 7], 1, 2);\n"
        "    let s2: Slice = slice_set(s, 0, 6);\n"
        "    println(s2.len);\n"
        "    println(slice_get(s2, 0));\n"
        "    return 0;\n}\n")
    path = write_prog(td, std_prog, "std.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["run", path], ROOT)
        check(f"stdlib old() adoption ({mode})",
              r.returncode == 0
              and r.stdout == "4\n4\n1\n42\n2\n6\n",
              f"rc={r.returncode} out={r.stdout!r} "
              f"err={r.stderr.strip()[:120]!r}")

    print("fmt on the demo")
    demo = os.path.join(ROOT, "examples", "oldnew_demo.fg")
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
    cache_prog = ("fn f(x: int) -> int\n"
                  "    ensures result == old(x) + 1\n"
                  "{\n    return x + 1;\n}\n"
                  "fn main() -> int { println(f(1)); return 0; }\n")
    path = write_prog(td, cache_prog, "cache_probe.fg")
    r1 = run(FORGE + ["emit", path], ROOT)
    write_prog(td, cache_prog.replace("old(x) + 1", "old(x) + 2"),
               "cache_probe.fg")
    r2 = run(FORGE + ["emit", path], ROOT)
    check("cache serves new clause after edit",
          r1.returncode == 0 and r2.returncode == 0
          and "old(x) + 1" in r1.stdout
          and "old(x) + 2" in r2.stdout
          and "old(x) + 1" not in r2.stdout,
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
