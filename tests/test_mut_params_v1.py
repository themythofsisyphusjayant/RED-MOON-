#!/usr/bin/env python3
"""Explicit mut parameters (external reviewer fix, 28 Dec 2026).

A plain array parameter binds as a readonly view inside the
callee; `mut xs: [int]` declares write-through in the
signature. Aliasing, push, nested element writes, returning
the parameter, annotated aliases and struct-field stores
cannot launder a readonly parameter back to mutable.
copy_arr (stdlib copy.fg) is the copy-then-change pattern.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]

PROG = """
import "copy.fg";
fn poke(mut xs: [int]) -> int {
    xs[0] = 99;
    return xs[0];
}
fn total(xs: [int]) -> int {
    let mut t: int = 0;
    for x in xs {
        t = t + x;
    }
    return t;
}
fn bumped(xs: [int]) -> [int] {
    let mut out: [int] = copy_arr(xs);
    out[0] = out[0] + 1;
    return out;
}
fn main() -> int {
    let mut a: [int] = [1, 2, 3];
    println(total(a));
    println(bumped(a)[0]);
    println(a[0]);
    println(poke(a));
    println(a[0]);
    return 0;
}
"""
EXPECTED = "6\n2\n1\n99\n99\n"

CASES = [
    ("index write through non-mut param",
     ("fn f(xs: [int]) -> int { xs[0] = 9; return xs[0]; }\n"
     "fn main() -> int { let mut a: [int] = [1]; return f(a); }\n"),
     "cannot assign through a readonly view"),
    ("alias write through non-mut param",
     ("fn f(xs: [int]) -> int { let mut ys = xs; ys[0] = 9; return ys[0]; }\n"
     "fn main() -> int { let mut a: [int] = [1]; return f(a); }\n"),
     "cannot assign through a readonly view"),
    ("push through non-mut param",
     ("fn f(xs: [int]) -> int { push(xs, 9); return len(xs); }\n"
     "fn main() -> int { let mut a: [int] = [1]; return f(a); }\n"),
     "cannot push to a readonly view"),
    ("nested write through non-mut param",
     ("fn f(xs: [[int]]) -> int { xs[0][0] = 9; return xs[0][0]; }\n"
     "fn main() -> int { let mut a: [[int]] = [[1]]; return f(a); }\n"),
     "cannot assign through a readonly view"),
    ("readonly param passed to mut param",
     ("fn poke(mut xs: [int]) -> int { xs[0] = 9; return xs[0]; }\n"
     "fn f(ys: [int]) -> int { return poke(ys); }\n"
     "fn main() -> int { let mut a: [int] = [1]; return f(a); }\n"),
     "must be mut [int], got readonly [int]"),
    ("returning non-mut param as mutable",
     ("fn f(xs: [int]) -> [int] { return xs; }\n"
     "fn main() -> int { let mut a: [int] = [1]; return f(a)[0]; }\n"),
     "return type is readonly [int]"),
    ("annotated alias laundering",
     ("fn f(xs: [int]) -> int { let mut ys: [int] = xs; ys[0] = 9; return ys[0]; }\n"
     "fn main() -> int { let mut a: [int] = [1]; return f(a); }\n"),
     "initialised with readonly [int]"),
    ("struct field store laundering",
     ("struct Bag { xs: [int]; }\n"
     "fn f(xs: [int]) -> Bag { return Bag { xs: xs }; }\n"
     "fn main() -> int { let mut a: [int] = [1]; return f(a).xs[0]; }\n"),
     "got readonly [int]"),
    ("mut on a scalar parameter",
     ("fn f(mut x: int) -> int { return x; }\n"
     "fn main() -> int { return f(1); }\n"),
     "is not a value type"),
]


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True,
                          text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    with tempfile.TemporaryDirectory() as td:
        src = os.path.join(td, "m.fg")
        with open(src, "w") as f:
            f.write(PROG)
        r = run(FORGE + ["run", src], ROOT)
        if not check("mut program runs", r.returncode == 0
                     and r.stdout == EXPECTED,
                     repr(r.stdout) + r.stderr.strip()[-200:]):
            failures.append("mut program runs")
        for name, prog, frag in CASES:
            p = os.path.join(td, "c.fg")
            with open(p, "w") as f:
                f.write(prog)
            rr = run(FORGE + ["run", p], ROOT)
            ok = rr.returncode != 0 and frag in (rr.stderr + rr.stdout)
            if not check(f"{name} rejected", ok,
                         (rr.stderr.strip().splitlines() or [""])[-1]):
                failures.append(name)
        fmt = os.path.join(td, "f.fg")
        with open(fmt, "w") as f:
            f.write(PROG)
        rf = run(FORGE + ["fmt", fmt], ROOT)
        if not check("fmt runs", rf.returncode == 0,
                     rf.stderr.strip()):
            failures.append("fmt runs")
        else:
            rf2 = run(FORGE + ["fmt", "--check", fmt], ROOT)
            if not check("fmt idempotent", rf2.returncode == 0,
                         rf2.stderr.strip()):
                failures.append("fmt idempotent")
            with open(fmt) as f:
                body = f.read()
            if not check("fmt keeps mut spelling",
                         "mut xs: [int]" in body, ""):
                failures.append("fmt keeps mut spelling")
    if failures:
        print(f"FAILED: {failures}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
