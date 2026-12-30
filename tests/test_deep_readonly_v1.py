#!/usr/bin/env python3
"""Deep readonly structs + mut exclusivity (safety slice).

A plain struct parameter (and method self) whose type
transitively contains an array binds as `readonly Box`
inside the callee: field access deepens (`readonly [T]`,
`readonly Inner`), writes through the view reject, and the
view never coerces back to mutable (return/let laundering
rejects). `mut Box` is the explicit write-through escape
hatch and is exclusive at the call site: no other argument
or the receiver may come from the same root variable.
Heap-free structs bind plain (value copies are never
caller-visible). Both compilers must agree, byte-identical
diagnostics included.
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

PROG = BOX + """
fn poke(mut b: Box) -> int {
    b.xs[0] = 99;
    return b.xs[0];
}
fn read_box(b: readonly Box) -> int {
    return b.xs[0] + b.n;
}
fn read_plain(b: Box) -> int {
    return b.xs[0] + b.n;
}
struct Point { x: int; y: int; }
fn shifted(p: Point) -> Point {
    let mut q: Point = p;
    q.x = q.x + 1;
    return q;
}
fn main() -> int {
    let mut b: Box = Box { xs: [1, 2], n: 10 };
    println(read_box(b));
    println(read_plain(b));
    println(poke(b));
    println(b.xs[0]);
    let mut bs: [Box] = [Box { xs: [7], n: 0 }];
    bs[0].xs[0] = 99;
    println(bs[0].xs[0]);
    let p: Point = Point { x: 1, y: 2 };
    println(shifted(p).x);
    println(p.x);
    return 0;
}
"""
EXPECTED = "11\n11\n99\n99\n99\n2\n1\n"

PROVIDE = """
import "provide.fg";
fn main() -> int {
    let mut fs: MemFs = memfs_new();
    fs = memfs_write(fs, "a.txt", "hello");
    println(memfs_read(fs, "a.txt"));
    println(memfs_count(fs));
    let fs2: MemFs = memfs_write(fs, "b.txt", "world");
    println(memfs_count(fs));
    println(memfs_count(fs2));
    return 0;
}
"""
PROVIDE_EXPECTED = "hello\n1\n1\n2\n"

CASES = [
    ("struct field array write through plain param",
     BOX + "fn f(b: Box) -> int { b.xs[0] = 99; return b.xs[0]; }\n"
     "fn main() -> int { let mut b: Box = Box { xs: [1], n: 0 }; return f(b); }\n",
     "cannot assign through a readonly view readonly [int]"),
    ("struct field assign through plain param",
     BOX + "fn f(b: Box) -> int { let mut c: Box = b; c.n = 9; return c.n; }\n"
     "fn main() -> int { let mut b: Box = Box { xs: [1], n: 0 }; return f(b); }\n",
     "initialised with readonly Box"),
    ("method self interior write",
     BOX + "impl Box { fn poke(self) -> int { self.xs[0] = 99; return self.xs[0]; } }\n"
     "fn main() -> int { let b: Box = Box { xs: [1], n: 0 }; return b.poke(); }\n",
     "cannot assign through a readonly view readonly [int]"),
    ("return laundering plain param struct",
     BOX + "fn f(b: Box) -> Box { return b; }\n"
     "fn main() -> int { let mut b: Box = Box { xs: [1], n: 0 }; return f(b).xs[0]; }\n",
     "return type is readonly Box"),
    ("let laundering plain param struct",
     BOX + "fn f(b: Box) -> int { let mut c: Box = b; return c.xs[0]; }\n"
     "fn main() -> int { let mut b: Box = Box { xs: [1], n: 0 }; return f(b); }\n",
     "initialised with readonly Box"),
    ("array of structs plain param interior write",
     BOX + "fn f(bs: [Box]) -> int { bs[0].xs[0] = 99; return bs[0].xs[0]; }\n"
     "fn main() -> int { let mut bs: [Box] = [Box { xs: [1], n: 0 }]; return f(bs); }\n",
     "readonly"),
    ("readonly Box written type write",
     BOX + "fn f(b: readonly Box) -> int { b.xs[0] = 99; return b.xs[0]; }\n"
     "fn main() -> int { let mut b: Box = Box { xs: [1], n: 0 }; return f(b); }\n",
     "cannot assign through a readonly view readonly [int]"),
    ("readonly Box field assign",
     BOX + "fn f(b: readonly Box) -> int { b.n = 9; return b.n; }\n"
     "fn main() -> int { let mut b: Box = Box { xs: [1], n: 0 }; return f(b); }\n",
     "cannot assign through a readonly view readonly Box"),
    ("push through readonly struct field",
     BOX + "fn f(b: Box) -> int { push(b.xs, 9); return len(b.xs); }\n"
     "fn main() -> int { let mut b: Box = Box { xs: [1], n: 0 }; return f(b); }\n",
     "cannot push to a readonly view readonly [int]"),
    ("exclusivity mut a, a",
     "fn g(mut a: [int], b: [int]) -> int { a[0] = 99; return b[0]; }\n"
     "fn main() -> int { let mut a: [int] = [1]; return g(a, a); }\n",
     "overlaps parameter 'b' in call to 'g'"),
    ("exclusivity mut a, mut a",
     "fn g(mut a: [int], mut b: [int]) -> int { a[0] = 99; return b[0]; }\n"
     "fn main() -> int { let mut a: [int] = [1]; return g(a, a); }\n",
     "overlaps parameter 'b' in call to 'g'"),
    ("exclusivity mut s, mut s.field",
     BOX + "fn g(mut b: Box, mut xs: [int]) -> int { xs[0] = 99; return b.xs[0]; }\n"
     "fn main() -> int { let mut b: Box = Box { xs: [1], n: 0 }; return g(b, b.xs); }\n",
     "overlaps parameter 'xs' in call to 'g'"),
    ("exclusivity mut s.field, s",
     BOX + "fn g(mut xs: [int], b: Box) -> int { xs[0] = 99; return b.xs[0]; }\n"
     "fn main() -> int { let mut b: Box = Box { xs: [1], n: 0 }; return g(b.xs, b); }\n",
     "overlaps parameter 'b' in call to 'g'"),
    ("generic identity cannot launder readonly struct",
     BOX + "fn id<T>(x: T) -> T { return x; }\n"
     "fn f(b: Box) -> Box { return id(b); }\n"
     "fn main() -> int { let mut b: Box = Box { xs: [1], n: 0 }; return f(b).xs[0]; }\n",
     "readonly Box"),
    ("copy_arr of readonly struct array stays readonly",
     "import \"copy.fg\";\n" + BOX +
     "fn f(bs: [Box]) -> [Box] { return copy_arr(bs); }\n"
     "fn main() -> int { let mut bs: [Box] = [Box { xs: [1], n: 0 }]; return f(bs)[0].xs[0]; }\n",
     "readonly Box"),
    ("readonly scalar type rejected",
     "fn f(x: readonly int) -> int { return x; }\n"
     "fn main() -> int { return f(1); }\n",
     "readonly only applies to array and struct types"),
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
        for label, prog, expected in [
                ("deep readonly program", PROG, EXPECTED),
                ("provide effects program", PROVIDE, PROVIDE_EXPECTED)]:
            src = os.path.join(td, "p.fg")
            with open(src, "w") as f:
                f.write(prog)
            for cname, forge in COMPILERS:
                # Random cwd: stdlib imports must resolve from
                # the install, not the working directory.
                r = run(forge + ["run", src], td)
                if not check(f"{label} runs ({cname})",
                             r.returncode == 0 and r.stdout == expected,
                             repr(r.stdout) + r.stderr.strip()[-200:]):
                    failures.append(f"{label} ({cname})")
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
    if failures:
        print(f"FAILED: {failures}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
