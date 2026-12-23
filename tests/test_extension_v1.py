#!/usr/bin/env python3
"""Top-500 #108: extension methods (all-A).

`impl <type> { ... }` reuses impl syntax: str, int, float,
bool, arrays ([T] generic or concrete), generic structs
(Box<T>) and a struct defined in another file are extension
impls; a trait impl and an inherent impl in the struct's own
file stay real. The receiver is an ordinary first parameter
named self (bare or typed); no mut self. A real method always
wins: an extension duplicating a real method name+signature
is an impl-site error, and two extensions with the same
name+signature for the same type are an error naming both
files. An extension is visible only in its defining file and
in files that directly import it. Extension methods may
overload by arity/type under the #107 exact-match rules and
mangle as __qasida_ext__<enc(receiver)>__<enc(name)>__
<ntparams>__<nparams>__p<enc(param)>... (generic
instantiations append __inst__<bindings>), which cannot
collide with Struct__method or __qasida_ovl__... because the
qasida_ext marker is reserved. Opaque/enum/union/tuple
receivers are named v1 rejections, and an extension cannot
make a type implement a trait.

QASIDA_COMPILER is scrubbed in run() so a "hosted" run really
uses the hosted driver.

Exits 0 only if every check passes. Prints one PASS/FAIL line
per check.
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]

FAILURES = []

MAIN_PROG = """struct Point { x: int, y: int }
impl Point {
    fn sum(self) -> int { return self.x + self.y; }
}
struct Box<T> { v: T }
impl Box<T> {
    fn get(self) -> T { return self.v; }
}
impl str {
    fn shout(self) -> str { return self + "!"; }
    fn shout(self, n: int) -> str { return self + "?"; }
}
impl int {
    fn double(self) -> int { return self * 2; }
    fn pos(self) -> int requires self > 0 { return self; }
}
impl float {
    fn twice(self) -> float { return self * 2.0; }
}
impl bool {
    fn word(self) -> str { if self { return "yes"; } return "no"; }
}
impl [T] {
    fn first_or(self, d: T) -> T {
        if len(self) > 0 { return self[0]; }
        return d;
    }
}
impl [int] {
    fn total(self) -> int {
        let mut t = 0;
        let mut i = 0;
        while i < len(self) { t = t + self[i]; i = i + 1; }
        return t;
    }
}
fn main() {
    let p = Point { x: 3, y: 4 };
    println(p.sum());
    let a: Box<int> = Box { v: 42 };
    let b: Box<str> = Box { v: "s" };
    println(a.get());
    println(b.get());
    println("hi".shout());
    println("hi".shout(1));
    println(21.double());
    println(3.pos());
    println(1.5.twice());
    println(true.word());
    println([7, 8].first_or(0));
    println(["x"].first_or("d"));
    println([1, 2, 3].total());
}
"""

MAIN_EXPECTED = """7
42
s
hi!
hi?
42
3
3
yes
7
x
6
"""

DEMO_EXPECTED = """7
hi!
hi?
42
3
yes
7
6
"""

POINT_FG = """struct Point { x: int, y: int }
impl Point {
    fn sum(self) -> int { return self.x + self.y; }
    fn label(self) -> str { return "real"; }
}
"""

EXT_FG = """import "point.fg";
impl Point {
    fn double_sum(self) -> int { return self.sum() * 2; }
    fn label(self, n: int) -> str { return "ext"; }
}
impl str {
    fn shout(self) -> str { return self + "!"; }
}
"""

MAIN_MULTI = """import "point.fg";
import "ext.fg";
fn main() {
    let p = Point { x: 3, y: 4 };
    println(p.sum());
    println(p.double_sum());
    println(p.label());
    println(p.label(1));
    println("hi".shout());
}
"""

MULTI_EXPECTED = """7
14
real
ext
hi!
"""

HELPER_FG = """import "ext.fg";
fn helper() -> int { return 1; }
"""

MAIN_TRANSITIVE = """import "point.fg";
import "helper.fg";
fn main() {
    let p = Point { x: 3, y: 4 };
    println(p.double_sum());
}
"""

EXT_COLLIDE_FG = """import "point.fg";
impl Point {
    fn sum(self) -> int { return 0; }
}
"""

MAIN_COLLIDE = """import "point.fg";
import "ext_collide.fg";
fn main() { println(1); }
"""

EXT_A_FG = """import "point.fg";
impl Point {
    fn twice_sum(self) -> int { return self.sum() * 2; }
}
"""

EXT_B_FG = """import "point.fg";
impl Point {
    fn twice_sum(self) -> int { return self.sum() + self.sum(); }
}
"""

MAIN_DUP = """import "point.fg";
import "ext_a.fg";
import "ext_b.fg";
fn main() { println(1); }
"""

ERROR_CASES = [
    ("opaque receiver rejected",
     ("trait Speak { fn say(self: Point) -> str; }\n"
     "struct Point { x: int }\n"
     "impl opaque Speak { fn hi(self) -> str { return \"hi\"; } }\n"
     "fn main() { println(1); }\n"),
     "extension methods on opaque types are not supported in v1"),
    ("enum receiver rejected",
     ("enum Color { Red, Green }\n"
     "impl Color { fn hi(self) -> str { return \"hi\"; } }\n"
     "fn main() { println(1); }\n"),
     "extension methods on enum types are not supported in v1"),
    ("union receiver rejected",
     ("impl int | str { fn hi(self) -> str { return \"hi\"; } }\n"
     "fn main() { println(1); }\n"),
     "extension methods on union types are not supported in v1"),
    ("tuple receiver rejected",
     ("impl (int, str) { fn hi(self) -> str { return \"hi\"; } }\n"
     "fn main() { println(1); }\n"),
     "extension methods on tuple types are not supported in v1"),
    ("mut self rejected",
     ("impl int { fn bump(mut self) -> int { return self; } }\n"
     "fn main() { println(1); }\n"),
     "mut self is not supported in methods in v1"),
    ("extension drop rejected",
     ("impl int { fn drop(self) { println(self); } }\n"
     "fn main() { println(1); }\n"),
     "drop is a destructor hook, not an extension method in v1"),
    ("duplicate extension same file rejected",
     ("impl str { fn shout(self) -> str { return self; } }\n"
     "impl str { fn shout(self) -> str { return self + \"!\"; } }\n"
     "fn main() { println(1); }\n"),
     "duplicate extension method 'shout' for 'str'"),
    ("ambiguous generic vs concrete rejected",
     ("impl [T] { fn pick(self, d: T) -> T { return d; } }\n"
     "impl [int] { fn pick(self, d: int) -> int { return d; } }\n"
     "fn main() { println([1].pick(2)); }\n"),
     "call to method 'pick' on '[int]' is ambiguous"),
    ("no matching extension lists candidates",
     ("impl str { fn shout(self) -> str { return self; } }\n"
     "fn main() { println(\"a\".shout(1)); }\n"),
     ("no method 'shout' on 'str' matches (int); candidates: "
     "impl str fn shout(self) -> str")),
    ("reserved marker rejected",
     ("fn qasida_ext_foo() -> int { return 1; }\n"
     "fn main() { println(1); }\n"),
     ("contains 'qasida_ext', which is reserved for "
     "extension-method mangling in v1")),
]

BACKEND_PROG = """impl int { fn double(self) -> int { return self * 2; } }
fn main() -> int { return 21.double(); }
"""


def run(args, cwd, timeout=120):
    env = dict(os.environ)
    env.pop("QASIDA_COMPILER", None)
    env.pop("QASIDA_STRICT_PROOFS", None)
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


def run_both(name, path, expected):
    emits = {}
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["run", path], ROOT)
        check(f"{name} run output ({mode})",
              r.returncode == 0 and r.stdout == expected,
              f"rc={r.returncode} out={r.stdout[:80]!r} "
              f"err={r.stderr.strip()[:160]!r}")
        r = run(FORGE + prefix + ["emit", path], ROOT)
        check(f"{name} emit ok ({mode})", r.returncode == 0,
              f"rc={r.returncode} err={r.stderr.strip()[:160]!r}")
        emits[mode] = r.stdout if r.returncode == 0 else ""
    check(f"{name} emit byte-identical hosted vs python",
          bool(emits["hosted"]) and emits["hosted"] == emits["python"])
    return emits


def check_both_error(name, path, needles):
    if isinstance(needles, str):
        needles = [needles]
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", path], ROOT)
        check(f"{name} rejected ({mode})",
              r.returncode != 0
              and all(n in r.stderr for n in needles),
              f"rc={r.returncode} err={r.stderr.strip()[:220]!r}")


def main():
    td = tempfile.mkdtemp(prefix="extension108-")

    print("native main program (both compilers)")
    path = write_prog(td, MAIN_PROG, "main.fg")
    emits = run_both("main", path, MAIN_EXPECTED)
    check("main emit uses mangled extension names",
          "__qasida_ext__str__shout__0__1__pstr" in emits["hosted"]
          and "__qasida_ext___a_y0_z__first_uor__1__2__p_a_y0_z__p_y0"
          "__inst__int" in emits["hosted"])

    print("demo (both compilers)")
    demo = os.path.join(ROOT, "examples", "extension_demo.fg")
    run_both("demo", demo, DEMO_EXPECTED)

    print("multi-file struct extension + visibility (both compilers)")
    multi = os.path.join(td, "multi")
    os.makedirs(multi)
    write_prog(multi, POINT_FG, "point.fg")
    write_prog(multi, EXT_FG, "ext.fg")
    write_prog(multi, HELPER_FG, "helper.fg")
    main_multi = write_prog(multi, MAIN_MULTI, "main.fg")
    run_both("multi", main_multi, MULTI_EXPECTED)

    transitive = write_prog(multi, MAIN_TRANSITIVE, "main_transitive.fg")
    check_both_error("transitive-only import not visible", transitive,
                     [("extension method 'double_sum' on 'Point' is "
                      "defined in"), "ext.fg", "not visible here"])

    write_prog(multi, EXT_COLLIDE_FG, "ext_collide.fg")
    collide = write_prog(multi, MAIN_COLLIDE, "main_collide.fg")
    check_both_error("extension duplicating real method", collide,
                     "extension method 'sum' duplicates the real "
                     "method 'sum' on 'Point'")

    write_prog(multi, EXT_A_FG, "ext_a.fg")
    write_prog(multi, EXT_B_FG, "ext_b.fg")
    dup = write_prog(multi, MAIN_DUP, "main_dup.fg")
    check_both_error("duplicate extension names both files", dup,
                     [("duplicate extension method 'twice_sum' for "
                      "'Point'"), "ext_a.fg", "ext_b.fg"])

    print("rejections (both compilers)")
    for name, prog, needle in ERROR_CASES:
        path = write_prog(td, prog, "err.fg")
        check_both_error(name, path, needle)

    print("big32/wasm named rejection (both compilers)")
    path = write_prog(td, BACKEND_PROG, "backend.fg")
    for target, needle in (
            ("emit-wasm", ("wasm: trait method calls are not "
                          "supported in v1")),
            ("emit-big32", ("big32: trait method calls need struct "
                           "parameters, not supported in v1"))):
        for mode, prefix in (("hosted", []), ("python", ["--python"])):
            r = run(FORGE + prefix + [target, path], ROOT)
            check(f"{target} extension rejection ({mode})",
                  r.returncode != 0 and needle in r.stderr,
                  f"rc={r.returncode} err={r.stderr.strip()[:180]!r}")

    print("fmt on the demo")
    r = run(FORGE + ["--python", "fmt", "--check", demo], ROOT)
    check("fmt --check passes on demo", r.returncode == 0,
          f"rc={r.returncode} err={r.stderr.strip()[:160]!r}")
    probe = os.path.join(td, "fmt_probe.fg")
    with open(demo) as f:
        src = f.read()
    with open(probe, "w") as f:
        f.write(src)
    r = run(FORGE + ["--python", "fmt", probe], ROOT)
    ok = r.returncode == 0
    if ok:
        with open(probe) as f:
            after = f.read()
        r2 = run(FORGE + ["--python", "fmt", "--check", probe], ROOT)
        ok = r2.returncode == 0 and after == src
    check("fmt rewrite idempotent on demo", ok,
          f"rc={r.returncode} err={r.stderr.strip()[:160]!r}")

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
