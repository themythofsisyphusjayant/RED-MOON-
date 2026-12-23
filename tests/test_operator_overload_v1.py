#!/usr/bin/env python3
"""Top-500 #109: operator overloading (all-A).

Named methods inside `impl`, no new syntax: `a + b` desugars
to `a.add(b)`. Mapping: + add, - sub, * mul, / div, % rem,
unary - neg, == eq (must return bool; != is not eq), and
ordering < <= > >= only through one cmp returning int,
desugared as a comparison of the result with 0. Structs
only, own impl or #108 extension impl with import
visibility; built-in scalar/str/array meanings are fixed
and cannot be redefined; opaque/enum/union/tuple/array
receivers are named v1 rejections. Resolution is exact
match on (left type, operator, right type) under the #107
rules, so vec + vec and vec + int coexist; ambiguity is a
checker error naming both candidates, never a silent pick;
no implicit conversions and no automatic commuted form
(2 * vec errors). Owned self/other, no mut self, fresh
owned result. Compound assignment desugars in the parser:
a += b is a = a + b (likewise -=, *=, /=, %=), variable or
field targets only. &&, || and assignment itself are never
overloadable. Mangling reuses the method/extension schemes:
a lone real operator method is Struct__add; an overloaded
real group and extension operator methods use the
__qasida_ext__... per-signature mangling.

QASIDA_COMPILER is scrubbed in run() so a "hosted" run
really uses the hosted driver.

Exits 0 only if every check passes. Prints one PASS/FAIL
line per check.
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]

FAILURES = []

MAIN_PROG = """struct Vec2 { x: int, y: int }
impl Vec2 {
    fn add(self, other: Vec2) -> Vec2 {
        return Vec2 { x: self.x + other.x, y: self.y + other.y };
    }
    fn add(self, n: int) -> Vec2 {
        return Vec2 { x: self.x + n, y: self.y + n };
    }
    fn sub(self, other: Vec2) -> Vec2 {
        return Vec2 { x: self.x - other.x, y: self.y - other.y };
    }
    fn mul(self, n: int) -> Vec2 {
        return Vec2 { x: self.x * n, y: self.y * n };
    }
    fn div(self, n: int) -> Vec2 {
        return Vec2 { x: self.x / n, y: self.y / n };
    }
    fn rem(self, n: int) -> Vec2 {
        return Vec2 { x: self.x % n, y: self.y % n };
    }
    fn neg(self) -> Vec2 {
        return Vec2 { x: -self.x, y: -self.y };
    }
    fn eq(self, other: Vec2) -> bool {
        return self.x == other.x && self.y == other.y;
    }
    fn cmp(self, other: Vec2) -> int {
        let a = self.x + self.y;
        let b = other.x + other.y;
        if a < b { return -1; }
        if a > b { return 1; }
        return 0;
    }
}
struct Cx { re: int, im: int }
impl Cx {
    fn mul(self, other: Cx) -> Cx {
        return Cx { re: self.re * other.re - self.im * other.im,
                    im: self.re * other.im + self.im * other.re };
    }
}
struct Rat { n: int, d: int }
impl Rat {
    fn add(self, other: Rat) -> Rat {
        return Rat { n: self.n * other.d + other.n * self.d,
                     d: self.d * other.d };
    }
    fn eq(self, other: Rat) -> bool {
        return self.n * other.d == other.n * self.d;
    }
    fn cmp(self, other: Rat) -> int {
        let a = self.n * other.d;
        let b = other.n * self.d;
        if a < b { return -1; }
        if a > b { return 1; }
        return 0;
    }
}
struct Tag { name: str, v: int }
impl Tag {
    fn add(self, other: Tag) -> Tag {
        return Tag { name: self.name + other.name, v: self.v + other.v };
    }
}
fn main() {
    let a = Vec2 { x: 1, y: 2 };
    let b = Vec2 { x: 3, y: 4 };
    let c = a + b;
    println(c.x);
    println(c.y);
    let d = a + 10;
    println(d.x);
    println(d.y);
    let direct = a.add(b);
    println(direct.x);
    let direct2 = a.add(5);
    println(direct2.y);
    let e = b - a;
    println(e.x);
    println(e.y);
    let f = a * 3;
    println(f.x);
    println(f.y);
    let q = Vec2 { x: 9, y: 8 } / 2;
    println(q.x);
    println(q.y);
    let r = Vec2 { x: 9, y: 8 } % 4;
    println(r.x);
    println(r.y);
    let g = -a;
    println(g.x);
    println(g.y);
    println(a == Vec2 { x: 1, y: 2 });
    println(a != b);
    println(a < b);
    println(b > a);
    println(a <= a);
    println(a >= b);
    let z = Cx { re: 1, im: 2 } * Cx { re: 3, im: 4 };
    println(z.re);
    println(z.im);
    let half = Rat { n: 1, d: 2 };
    let third = Rat { n: 1, d: 3 };
    let sum = half + third;
    println(sum.n);
    println(sum.d);
    println(half == Rat { n: 2, d: 4 });
    println(third < half);
    let t = Tag { name: "ab", v: 1 } + Tag { name: "cd", v: 2 };
    println(t.name);
    println(t.v);
    let mut h = Vec2 { x: 1, y: 1 };
    h += b;
    println(h.x);
    println(h.y);
    h -= a;
    println(h.x);
    h *= 2;
    println(h.y);
    h /= 3;
    println(h.x);
    h %= 4;
    println(h.y);
    let mut i = 1;
    i += 2;
    println(i);
    i %= 2;
    println(i);
    println(1 + 2);
    println("a" + "b");
}
"""

MAIN_EXPECTED = """4
6
11
12
4
7
2
2
3
6
4
4
1
0
-1
-2
true
true
true
true
true
false
-5
10
5
6
true
true
abcd
3
4
5
3
6
2
2
3
1
3
ab
"""

DEMO_EXPECTED = """4
6
11
12
2
2
3
6
-1
-2
true
true
true
true
true
false
4
5
3
3
6
6
"""

VEC_FG = """struct Vec2 { x: int, y: int }
impl Vec2 {
    fn sum(self) -> int { return self.x + self.y; }
}
"""

EXT_FG = """import "vec.fg";
impl Vec2 {
    fn add(self, other: Vec2) -> Vec2 {
        return Vec2 { x: self.x + other.x, y: self.y + other.y };
    }
}
"""

MAIN_MULTI = """import "vec.fg";
import "ext.fg";
fn main() {
    let a = Vec2 { x: 1, y: 2 };
    let b = Vec2 { x: 3, y: 4 };
    let c = a + b;
    println(c.x);
    println(c.y);
    println(a.sum());
}
"""

MULTI_EXPECTED = """4
6
3
"""

HELPER_FG = """import "ext.fg";
fn helper() -> int { return 1; }
"""

MAIN_TRANSITIVE = """import "vec.fg";
import "helper.fg";
fn main() {
    let a = Vec2 { x: 1, y: 2 };
    let b = Vec2 { x: 3, y: 4 };
    let c = a + b;
    println(c.x);
}
"""

VEC_IMPL = """struct Vec2 { x: int, y: int }
impl Vec2 {
    fn add(self, other: Vec2) -> Vec2 {
        return Vec2 { x: self.x + other.x, y: self.y + other.y };
    }
    fn mul(self, n: int) -> Vec2 {
        return Vec2 { x: self.x * n, y: self.y * n };
    }
}
"""

ERROR_CASES = [
    ("ambiguous generic vs concrete operator",
     ("struct Box<T> { v: T }\n"
      "impl Box<T> {\n"
      "    fn add(self, other: Box<T>) -> Box<T> {\n"
      "        return Box { v: self.v };\n"
      "    }\n"
      "}\n"
      "impl Box<int> {\n"
      "    fn add(self, other: Box<int>) -> Box<int> {\n"
      "        return Box { v: self.v + other.v };\n"
      "    }\n"
      "}\n"
      "fn main() {\n"
      "    let a: Box<int> = Box { v: 1 };\n"
      "    let b: Box<int> = Box { v: 2 };\n"
      "    let c = a + b;\n"
      "    println(c.v);\n"
      "}\n"),
     [("operator '+' on 'Box<int>' and 'Box<int>': "
      "call to method 'add' on 'Box<int>' is ambiguous"),
      "impl Box<T> fn add(self, other: Box<T>) -> Box<T>",
      "impl Box<int> fn add(self, other: Box<int>) -> Box<int>"]),
    ("primitive int redefinition rejected",
     ("impl int { fn add(self, other: int) -> int { return self; } }\n"
      "fn main() { println(1); }\n"),
     ("operator method 'add' cannot be defined on built-in "
     "type 'int' in v1")),
    ("primitive str redefinition rejected",
     ("impl str { fn add(self, other: str) -> str { return self; } }\n"
      "fn main() { println(1); }\n"),
     ("operator method 'add' cannot be defined on built-in "
     "type 'str' in v1")),
    ("array redefinition rejected",
     ("impl [int] { fn add(self, other: [int]) -> [int] { return self; } }\n"
      "fn main() { println(1); }\n"),
     ("operator method 'add' cannot be defined on built-in "
     "type '[int]' in v1")),
    ("commuted form rejected",
     VEC_IMPL + "fn main() {\n"
     "    let a = Vec2 { x: 1, y: 2 };\n"
     "    let c = 2 * a;\n"
     "    println(c.x);\n"
     "}\n",
     "there is no automatic commuted form"),
    ("ordering without cmp rejected",
     VEC_IMPL + "fn main() {\n"
     "    let a = Vec2 { x: 1, y: 2 };\n"
     "    println(a < a);\n"
     "}\n",
     "needs a cmp method returning int on 'Vec2'"),
    ("enum operator rejected",
     ("enum Color { Red, Green }\n"
      "fn main() {\n"
      "    let a: Color = Red;\n"
      "    let b: Color = Green;\n"
      "    let c = a + b;\n"
      "    println(1);\n"
      "}\n"),
     "operator '+' is not supported on enum type 'Color' in v1"),
    ("opaque operator rejected",
     ("trait Shape { fn area() -> int; }\n"
      "struct Rect { w: int, h: int }\n"
      "impl Shape for Rect {\n"
      "    fn area(r: Rect) -> int { return r.w * r.h; }\n"
      "}\n"
      "fn make() -> opaque Shape { return Rect { w: 3, h: 4 }; }\n"
      "fn main() {\n"
      "    let a = make();\n"
      "    let b = make();\n"
      "    let c = a + b;\n"
      "    println(1);\n"
      "}\n"),
     ("operator '+' is not supported on opaque type "
     "'opaque Shape' in v1")),
    ("eq must return bool",
     ("struct V { x: int }\n"
      "impl V { fn eq(self, other: V) -> int { return 1; } }\n"
      "fn main() {\n"
      "    let a = V { x: 1 };\n"
      "    println(a == a);\n"
      "}\n"),
     "needs the eq method on 'V' to return bool, got int"),
    ("cmp must return int",
     ("struct V { x: int }\n"
      "impl V { fn cmp(self, other: V) -> bool { return true; } }\n"
      "fn main() {\n"
      "    let a = V { x: 1 };\n"
      "    println(a < a);\n"
      "}\n"),
     "needs the cmp method on 'V' to return int, got bool"),
    ("undefined operator named",
     ("struct V { x: int }\n"
      "fn main() {\n"
      "    let a = V { x: 1 };\n"
      "    let c = a + a;\n"
      "    println(c.x);\n"
      "}\n"),
     "operator '+' on 'V' and 'V' is not defined in v1"),
    ("logic operator not overloadable",
     VEC_IMPL + "fn main() {\n"
     "    let a = Vec2 { x: 1, y: 2 };\n"
     "    println(a && a);\n"
     "}\n",
     "operator '&&' is not overloadable in v1"),
    ("compound index target rejected",
     ("fn main() {\n"
      "    let mut xs = [1, 2];\n"
      "    xs[0] += 1;\n"
      "    println(xs[0]);\n"
      "}\n"),
     ("compound assignment '+=' needs a variable or field "
     "target in v1")),
]

BACKEND_PROG = VEC_IMPL + """fn main() -> int {
    let a = Vec2 { x: 1, y: 2 };
    let b = Vec2 { x: 3, y: 4 };
    let c = a + b;
    return c.x;
}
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
    td = tempfile.mkdtemp(prefix="operator109-")

    print("native main program (both compilers)")
    path = write_prog(td, MAIN_PROG, "main.fg")
    emits = run_both("main", path, MAIN_EXPECTED)
    check("main emit uses operator mangling",
          "__qasida_ext__Vec2__add__0__2__pVec2__pVec2"
          in emits["hosted"]
          and "__qasida_ext__Vec2__add__0__2__pVec2__pint"
          in emits["hosted"]
          and "Vec2__sub" in emits["hosted"])

    print("demo (both compilers)")
    demo = os.path.join(ROOT, "examples",
                        "operator_overload_demo.fg")
    run_both("demo", demo, DEMO_EXPECTED)

    print("extension operator + visibility (both compilers)")
    multi = os.path.join(td, "multi")
    os.makedirs(multi)
    write_prog(multi, VEC_FG, "vec.fg")
    write_prog(multi, EXT_FG, "ext.fg")
    write_prog(multi, HELPER_FG, "helper.fg")
    main_multi = write_prog(multi, MAIN_MULTI, "main.fg")
    run_both("multi", main_multi, MULTI_EXPECTED)

    transitive = write_prog(multi, MAIN_TRANSITIVE,
                            "main_transitive.fg")
    check_both_error("transitive-only import not visible",
                     transitive,
                     [("operator '+' on 'Vec2' and 'Vec2': "
                      "extension method 'add' on 'Vec2' is "
                      "defined in"), "ext.fg", "not visible here"])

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
        for mode, prefix in (("hosted", []),
                             ("python", ["--python"])):
            r = run(FORGE + prefix + [target, path], ROOT)
            check(f"{target} operator rejection ({mode})",
                  r.returncode != 0 and needle in r.stderr,
                  f"rc={r.returncode} "
                  f"err={r.stderr.strip()[:180]!r}")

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
        r2 = run(FORGE + ["--python", "fmt", "--check", probe],
                 ROOT)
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
