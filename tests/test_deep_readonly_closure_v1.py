"""Deep readonly closure: tuple/enum/lambda-capture holes.

A plain tuple parameter binds element-wise readonly
((int, [int]) as (int, readonly [int])) and a plain enum
parameter whose payloads transitively contain an array
binds as `readonly E`, so extraction (tuple index, match
binding, struct field, array element, for variable),
return/let laundering, generic identity, passing to a
`mut` parameter, and lambda capture of the parameter all
reject instead of writing through to the caller. Written
`readonly (int, [int])` / `readonly E` views are accepted
and deepen on extraction. Heap-free tuples/enums bind
plain. Capturing a plain local array in a lambda keeps
the existing interior-mutation semantics (the same write
is legal directly on the local). Both compilers must
agree, byte-identical diagnostics included.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]
COMPILERS = [("hosted", FORGE), ("python", FORGE + ["--python"])]

BOX = "struct Box { xs: [int]; n: int; }\n"
ENUM = "enum E { V([int]), N }\n"

PROG = BOX + ENUM + """
enum Color { Red, Green }
fn read_tuple(t: (int, [int])) -> int { return t.0 + t.1[0]; }
fn read_enum(e: E) -> int {
    match e { V(xs) => { return xs[0]; } N => { return 0; } }
    return 0;
}
fn fwd_tuple(t: (int, [int])) -> int { return read_tuple(t); }
fn fwd_enum(e: E) -> int { return read_enum(e); }
fn keep_tuple(t: (int, [int])) -> readonly (int, [int]) { return t; }
fn keep_enum(e: E) -> readonly E { return e; }
fn written(t: readonly (int, [int]), e: readonly E) -> int {
    return t.1[0] + read_enum(e);
}
fn color(c: Color) -> int {
    match c { Red => { return 1; } Green => { return 2; } }
    return 0;
}
fn pair(p: (int, int)) -> int {
    let mut q: (int, int) = p;
    q = (q.0 + 1, q.1);
    return q.0;
}
fn main() -> int {
    let mut xs: [int] = [7];
    println(fwd_tuple((5, xs)));
    println(fwd_enum(V(xs)));
    let t: readonly (int, [int]) = keep_tuple((5, xs));
    println(t.1[0]);
    let e: readonly E = keep_enum(V(xs));
    println(read_enum(e));
    println(written((5, xs), V(xs)));
    println(color(Green));
    println(pair((1, 2)));
    let g = fn() -> int { xs[0] = 8; return xs[0]; };
    println(g());
    println(xs[0]);
    return 0;
}
"""
EXPECTED = "12\n7\n7\n7\n14\n2\n2\n8\n8\n"

MAIN_T = ("fn main() -> int { let mut xs: [int] = [1]; "
          "println(f((0, xs))); println(xs[0]); return 0; }\n")
MAIN_E = ("fn main() -> int { let mut xs: [int] = [1]; "
          "f(V(xs)); println(xs[0]); return 0; }\n")

CASES = [
    ("tuple struct element write through plain param",
     BOX + "fn f(t: (int, Box)) -> int { t.1.xs[0] = 99; return t.1.xs[0]; }\n"
     "fn main() -> int { let mut b: Box = Box { xs: [1], n: 0 }; "
     "return f((0, b)); }\n",
     "cannot assign through a readonly view readonly [int]"),
    ("tuple array extraction to let mut",
     "fn f(t: (int, [int])) -> int { let mut ys: [int] = t.1; "
     "ys[0] = 99; return ys[0]; }\n" + MAIN_T,
     "initialised with readonly [int]"),
    ("tuple array extraction return laundering",
     ("fn f(t: (int, [int])) -> [int] { return t.1; }\n"
     "fn main() -> int { let mut xs: [int] = [1]; "
     "let mut ys: [int] = f((0, xs)); ys[0] = 99; "
     "println(xs[0]); return 0; }\n"),
     "return type is readonly [int]"),
    ("tuple element passed to mut parameter",
     "fn poke(mut xs: [int]) -> int { xs[0] = 99; return xs[0]; }\n"
     "fn f(t: (int, [int])) -> int { return poke(t.1); }\n" + MAIN_T,
     "must be mut [int], got readonly [int]"),
    ("nested tuple extraction",
     ("fn f(t: (int, (int, [int]))) -> int { let mut ys: [int] = t.1.1; "
     "ys[0] = 99; return ys[0]; }\n"
     "fn main() -> int { let mut xs: [int] = [1]; "
     "println(f((0, (0, xs)))); println(xs[0]); return 0; }\n"),
     "initialised with readonly [int]"),
    ("struct tuple field extraction",
     ("struct S { t: (int, [int]); }\n"
     "fn f(s: S) -> int { let mut ys: [int] = s.t.1; ys[0] = 99; "
     "return ys[0]; }\n"
     "fn main() -> int { let mut xs: [int] = [1]; "
     "let mut s: S = S { t: (0, xs) }; println(f(s)); "
     "println(xs[0]); return 0; }\n"),
     "initialised with readonly [int]"),
    ("enum payload write through plain param",
     ENUM + "fn f(e: E) -> int { match e { V(xs) => { xs[0] = 99; } "
     "N => { } } return 0; }\n" + MAIN_E,
     "cannot assign through a readonly view readonly [int]"),
    ("enum struct payload write through plain param",
     BOX + "enum E { V(Box), N }\n"
     "fn f(e: E) -> int { match e { V(b) => { b.xs[0] = 99; } "
     "N => { } } return 0; }\n"
     "fn main() -> int { let mut b: Box = Box { xs: [1], n: 0 }; "
     "f(V(b)); println(b.xs[0]); return 0; }\n",
     "cannot assign through a readonly view readonly [int]"),
    ("enum payload return laundering",
     ENUM + "fn f(e: E) -> [int] { match e { V(xs) => { return xs; } "
     "N => { return [0]; } } return [0]; }\n"
     "fn main() -> int { let mut xs: [int] = [1]; "
     "let mut ys: [int] = f(V(xs)); ys[0] = 99; "
     "println(xs[0]); return 0; }\n",
     "return type is readonly [int]"),
    ("nested enum payload write",
     ("enum Inner { V([int]), N }\nenum Outer { W(Inner), M }\n"
     "fn f(e: Outer) -> int { match e { W(i) => { match i { "
     "V(xs) => { xs[0] = 99; } N => { } } } M => { } } return 0; }\n"
     "fn main() -> int { let mut xs: [int] = [1]; f(W(V(xs))); "
     "println(xs[0]); return 0; }\n"),
     "cannot assign through a readonly view readonly [int]"),
    ("generic enum payload write",
     ("enum Opt<T> { Some(T), None }\n"
     "fn f(e: Opt<[int]>) -> int { match e { Some(xs) => { xs[0] = 99; } "
     "None => { } } return 0; }\n"
     "fn main() -> int { let mut xs: [int] = [1]; f(Some(xs)); "
     "println(xs[0]); return 0; }\n"),
     "cannot assign through a readonly view readonly [int]"),
    ("array of enums element match write",
     ENUM + "fn f(es: [E]) -> int { match es[0] { V(xs) => { xs[0] = 99; } "
     "N => { } } return 0; }\n"
     "fn main() -> int { let mut xs: [int] = [1]; f([V(xs)]); "
     "println(xs[0]); return 0; }\n",
     "cannot assign through a readonly view readonly [int]"),
    ("for over array of tuples extraction",
     ("fn f(ts: [(int, [int])]) -> int { for t in ts { "
     "let mut ys: [int] = t.1; ys[0] = 99; } return 0; }\n"
     "fn main() -> int { let mut xs: [int] = [1]; f([(0, xs)]); "
     "println(xs[0]); return 0; }\n"),
     "initialised with readonly [int]"),
    ("for over array of enums match write",
     ENUM + "fn f(es: [E]) -> int { for e in es { match e { "
     "V(xs) => { xs[0] = 99; } N => { } } } return 0; }\n"
     "fn main() -> int { let mut xs: [int] = [1]; f([V(xs)]); "
     "println(xs[0]); return 0; }\n",
     "cannot assign through a readonly view readonly [int]"),
    ("lambda capturing tuple parameter extraction",
     "fn f(t: (int, [int])) -> int { let g = fn() -> int { "
     "let mut ys: [int] = t.1; ys[0] = 99; return ys[0]; }; "
     "return g(); }\n" + MAIN_T,
     "initialised with readonly [int]"),
    ("lambda capturing enum parameter match write",
     ENUM + "fn f(e: E) -> int { let g = fn() -> int { match e { "
     "V(xs) => { xs[0] = 99; } N => { } } return 0; }; return g(); }\n"
     + MAIN_E,
     "cannot assign through a readonly view readonly [int]"),
    ("generic identity cannot launder tuple",
     "fn id<T>(x: T) -> T { return x; }\n"
     "fn f(t: (int, [int])) -> int { let mut u: (int, [int]) = id(t); "
     "let mut ys: [int] = u.1; ys[0] = 99; return ys[0]; }\n" + MAIN_T,
     "initialised with (int, readonly [int])"),
    ("generic identity cannot launder enum",
     ENUM + "fn id<T>(x: T) -> T { return x; }\n"
     "fn f(e: E) -> int { let mut e2: E = id(e); match e2 { "
     "V(xs) => { xs[0] = 99; } N => { } } return 0; }\n" + MAIN_E,
     "initialised with readonly E"),
    ("written readonly tuple extraction",
     "fn f(t: readonly (int, [int])) -> int { let mut ys: [int] = t.1; "
     "ys[0] = 99; return ys[0]; }\n" + MAIN_T,
     "initialised with readonly [int]"),
    ("written readonly enum payload write",
     ENUM + "fn f(e: readonly E) -> int { match e { V(xs) => { xs[0] = 99; } "
     "N => { } } return 0; }\n" + MAIN_E,
     "cannot assign through a readonly view readonly [int]"),
    ("readonly scalar type rejected",
     ("fn f(x: readonly int) -> int { return x; }\n"
     "fn main() -> int { return f(1); }\n"),
     "readonly only applies to array, struct, tuple and enum types"),
]


# Python-only: a concrete heap parameter of a generic
# function deepens on instantiation. The hosted checker
# does not re-check generic template bodies on
# instantiation (pre-existing gap, same for a concrete
# [int] parameter), so this shape is pinned for Python
# only until hosted generic-body checking lands.
PY_ONLY_CASES = [
    ("concrete tuple parameter of generic function",
     ("fn f<T>(t: (int, [int]), y: T) -> int { let mut ys: [int] = t.1; "
     "ys[0] = 99; return ys[0]; }\n"
     "fn main() -> int { let mut xs: [int] = [1]; "
     "println(f((0, xs), 1)); println(xs[0]); return 0; }\n"),
     "initialised with readonly [int]"),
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
        src = os.path.join(td, "p.fg")
        with open(src, "w") as f:
            f.write(PROG)
        for cname, forge in COMPILERS:
            r = run(forge + ["run", src], td)
            if not check(f"closure program runs ({cname})",
                         r.returncode == 0 and r.stdout == EXPECTED,
                         repr(r.stdout) + r.stderr.strip()[-200:]):
                failures.append(f"program ({cname})")
        for name, prog, frag in CASES:
            p = os.path.join(td, "c.fg")
            with open(p, "w") as f:
                f.write(prog)
            diags = []
            for cname, forge in COMPILERS:
                rr = run(forge + ["run", p], td)
                diags.append(rr.stderr + rr.stdout)
                ok = rr.returncode != 0 and frag in diags[-1]
                if not check(f"{name} rejected ({cname})", ok,
                             diags[-1].strip()[-200:]):
                    failures.append(f"{name} ({cname})")
            if not check(f"{name} diagnostics identical",
                         diags[0] == diags[1],
                         repr(diags[0][-160:]) + " vs " +
                         repr(diags[1][-160:])):
                failures.append(f"{name} diagnostics")
        for name, prog, frag in PY_ONLY_CASES:
            p = os.path.join(td, "c.fg")
            with open(p, "w") as f:
                f.write(prog)
            rr = run(FORGE + ["--python", "run", p], td)
            diag = rr.stderr + rr.stdout
            if not check(f"{name} rejected (python)",
                         rr.returncode != 0 and frag in diag,
                         diag.strip()[-200:]):
                failures.append(f"{name} (python)")
    if failures:
        print(f"FAILED: {failures}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
