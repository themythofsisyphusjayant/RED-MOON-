"""Top-500 #110: trait default methods (all-A).

A trait method with a body instead of `;` is a default:
`fn label(self) -> str { return self.name(); }` beside
signature-only required methods (the receiver-less required
form stays; a required method may also write bare `self`).
An impl method with the exact signature overrides the
default; absence uses the default. Defaults may call
sibling trait methods (required or default, chained and
recursive) and ordinary functions. Lowering is compile-time
specialisation only: each non-overriding impl gets the
default as its ordinary Struct__method, so static dispatch,
opaque dispatch and #108/#109 resolution see a real method
and there is no vtable change. An inherent method wins over
a default; two traits defaulting the same method for one
struct with no override is a checker ambiguity error naming
both traits, never a silent pick. Structs only in v1 (as
#5/#108/#109); no generic traits or bounds in this slice.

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

MAIN_PROG = """struct Rect { w: int, h: int }
struct Sq { s: int }
struct Tri { b: int, h: int }
struct Money { cents: int }
type Count = int;
fn twice(x: int) -> int { return x * 2; }
trait Shape {
    fn area(self) -> int;
    fn name() -> str;
    fn label(self) -> str { return self.name(); }
    fn doubled(self) -> int { return twice(self.area()); }
    fn quad(self) -> int { return self.doubled() * 2; }
    fn scaled(self, n: Count) -> int {
        let k: Count = n;
        return self.area() * k;
    }
    fn countdown(self, n: int) -> int {
        if n <= 0 { return self.area(); }
        return self.countdown(n - 1);
    }
    fn describe(self, prefix: str) -> str {
        return prefix + self.label();
    }
}
impl Shape for Rect {
    fn area(self) -> int { return self.w * self.h; }
    fn name(self) -> str { return "rect"; }
}
impl Shape for Sq {
    fn area(self) -> int { return self.s * self.s; }
    fn name(self) -> str { return "sq"; }
    fn label(self) -> str { return "square!"; }
}
impl Shape for Tri {
    fn area(self) -> int { return self.b * self.h / 2; }
    fn name(self) -> str { return "tri"; }
}
impl Tri {
    fn label(self) -> str { return "triangle!"; }
}
trait EqByCmp {
    fn cmp(self, other: Money) -> int;
    fn eq(self, other: Money) -> bool {
        return self.cmp(other) == 0;
    }
}
impl EqByCmp for Money {
    fn cmp(self, other: Money) -> int {
        if self.cents < other.cents { return -1; }
        if self.cents > other.cents { return 1; }
        return 0;
    }
}
fn show(s: opaque Shape) -> str { return s.label(); }
fn show_doubled(s: opaque Shape) -> int { return s.doubled(); }
fn main() {
    let r = Rect { w: 3, h: 4 };
    println(r.label());
    println(r.doubled());
    println(r.quad());
    println(r.scaled(3));
    println(r.countdown(3));
    println(r.describe("shape: "));
    let q = Sq { s: 5 };
    println(q.label());
    println(q.doubled());
    println(q.describe("shape: "));
    let t = Tri { b: 6, h: 4 };
    println(t.label());
    println(t.describe("shape: "));
    println(show(r));
    println(show(q));
    println(show(t));
    println(show_doubled(r));
    let a = Money { cents: 150 };
    let b = Money { cents: 150 };
    let c = Money { cents: 200 };
    println(a == b);
    println(a != c);
    println(a < c);
    println(a.eq(c));
}
"""

MAIN_EXPECTED = """rect
24
48
36
12
shape: rect
square!
50
shape: square!
triangle!
shape: triangle!
rect
square!
triangle!
24
true
true
true
false
"""

DEMO_EXPECTED = """rect
24
48
square!
50
rect
square!
"""

SHAPE_FG = """struct Rect { w: int, h: int }
trait Shape {
    fn area(self) -> int;
    fn label(self) -> str { return "rect"; }
}
impl Shape for Rect {
    fn area(self) -> int { return self.w * self.h; }
}
"""

EXT_FG = """import "shape.fg";
impl Rect {
    fn label(self, n: int) -> str { return "labelled"; }
}
"""

MAIN_MULTI = """import "shape.fg";
import "ext.fg";
fn main() {
    let r = Rect { w: 3, h: 4 };
    println(r.label());
    println(r.label(3));
    println(r.area());
}
"""

MULTI_EXPECTED = """rect
labelled
12
"""

EXT_DUP_FG = """import "shape.fg";
impl Rect {
    fn label(self) -> str { return "dup"; }
}
"""

MAIN_EXT_DUP = """import "shape.fg";
import "extdup.fg";
fn main() {
    let r = Rect { w: 3, h: 4 };
    println(r.label());
}
"""

RESOLVED_PROG = """struct S { x: int }
struct T { x: int }
trait A {
    fn greet(self) -> str { return "from A"; }
}
trait B {
    fn greet(self) -> str { return "from B"; }
}
impl A for S {
}
impl B for S {
}
impl S {
    fn greet(self) -> str { return "inherent"; }
}
impl A for T {
    fn greet(self) -> str { return "override"; }
}
impl B for T {
}
fn main() {
    let s = S { x: 1 };
    let t = T { x: 2 };
    println(s.greet());
    println(t.greet());
}
"""

RESOLVED_EXPECTED = """inherent
override
"""

ERROR_CASES = [
    ("two-trait ambiguity naming both",
     ("struct S { x: int }\n"
      "trait A { fn greet(self) -> str { return \"a\"; } }\n"
      "trait B { fn greet(self) -> str { return \"b\"; } }\n"
      "impl A for S { }\n"
      "impl B for S { }\n"
      "fn main() { let s = S { x: 1 }; println(s.greet()); }\n"),
     ["ambiguous default method 'greet' for struct 'S'",
      "traits 'A' and 'B' both provide a default"]),
    ("override signature mismatch",
     ("struct S { x: int }\n"
      "trait A { fn greet(self) -> str { return \"a\"; } }\n"
      "impl A for S {\n"
      "    fn greet(self) -> int { return 1; }\n"
      "}\n"
      "fn main() { let s = S { x: 1 }; println(s.greet()); }\n"),
     "does not match the trait signature"),
    ("missing required method still rejected",
     ("struct S { x: int }\n"
      "trait A {\n"
      "    fn need(self) -> int;\n"
      "    fn greet(self) -> str { return \"a\"; }\n"
      "}\n"
      "impl A for S { }\n"
      "fn main() { let s = S { x: 1 }; println(s.greet()); }\n"),
     "is missing method 'need'"),
    ("default without self rejected",
     ("trait A { fn greet() -> str { return \"a\"; } }\n"
      "fn main() { println(1); }\n"),
     "trait default method 'greet' must declare 'self'"),
    ("mut self rejected",
     ("trait A { fn greet(mut self) -> str { return \"a\"; } }\n"
      "fn main() { println(1); }\n"),
     "mut self is not supported in methods in v1"),
    ("default drop rejected",
     ("struct S { x: int }\n"
      "trait A { fn drop(self) { println(1); } }\n"
      "impl A for S { }\n"
      "fn main() { let s = S { x: 1 }; println(s.x); }\n"),
     "trait default method 'drop' is not supported in v1"),
    ("default calling unknown sibling rejected",
     ("struct S { x: int }\n"
      "trait A {\n"
      "    fn greet(self) -> str { return self.nope(); }\n"
      "}\n"
      "impl A for S { }\n"
      "fn main() { let s = S { x: 1 }; println(s.greet()); }\n"),
     "has no method 'nope'"),
]

BACKEND_PROG = """struct Rect { w: int, h: int }
trait Shape {
    fn area(self) -> int;
    fn doubled(self) -> int { return self.area() * 2; }
}
impl Shape for Rect {
    fn area(self) -> int { return self.w * self.h; }
}
fn main() -> int {
    let r = Rect { w: 3, h: 4 };
    return r.doubled();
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
    td = tempfile.mkdtemp(prefix="traitdefaults110-")

    print("native main program (both compilers)")
    path = write_prog(td, MAIN_PROG, "main.fg")
    emits = run_both("main", path, MAIN_EXPECTED)
    check("main emit specialises defaults as Struct__method",
          "Rect__label" in emits["hosted"]
          and "Rect__doubled" in emits["hosted"]
          and "Sq__label" in emits["hosted"]
          and "Tri__label" in emits["hosted"]
          and "Money__eq" in emits["hosted"])

    print("demo (both compilers)")
    demo = os.path.join(ROOT, "examples",
                        "trait_defaults_demo.fg")
    run_both("demo", demo, DEMO_EXPECTED)

    print("ambiguity resolved by inherent/override (both)")
    path = write_prog(td, RESOLVED_PROG, "resolved.fg")
    run_both("resolved", path, RESOLVED_EXPECTED)

    print("extension overload beside a default (both)")
    multi = os.path.join(td, "multi")
    os.makedirs(multi)
    write_prog(multi, SHAPE_FG, "shape.fg")
    write_prog(multi, EXT_FG, "ext.fg")
    write_prog(multi, EXT_DUP_FG, "extdup.fg")
    main_multi = write_prog(multi, MAIN_MULTI, "main.fg")
    run_both("multi", main_multi, MULTI_EXPECTED)
    main_dup = write_prog(multi, MAIN_EXT_DUP, "main_dup.fg")
    check_both_error("extension duplicating a default",
                     main_dup,
                     "duplicates the real method 'label'")

    print("rejections (both compilers)")
    for name, prog, needle in ERROR_CASES:
        path = write_prog(td, prog, "err.fg")
        check_both_error(name, path, needle)

    print("big32/wasm named rejection (both compilers)")
    path = write_prog(td, BACKEND_PROG, "backend.fg")
    for target, needle in (
            ("emit-wasm", ("wasm: parameter of type Rect in "
                           "'Rect__area' is not supported in v2")),
            ("emit-big32", ("struct function parameters are not "
                            "supported on big32 (v1)"))):
        for mode, prefix in (("hosted", []),
                             ("python", ["--python"])):
            r = run(FORGE + prefix + [target, path], ROOT)
            check(f"{target} default rejection ({mode})",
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
