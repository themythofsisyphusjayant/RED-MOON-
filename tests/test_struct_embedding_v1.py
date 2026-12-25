"""Top-500 #111: struct embedding (all-A).

`embed User;` inside a struct body stores the embedded
value as a field named by its type, so the literal form is
`Admin { User: User { ... }, level: 1 }` and the explicit
path `a.User.name` always works. Fields and methods are
promoted transitively at check time (name resolution only:
layout, ownership, move/drop and freeing are exactly a
named field's). An outer declaration wins over a promoted
one; two embedded structs promoting the same name with no
outer declaration is a checker ambiguity error naming both
embedded types, never a silent pick, and the explicit path
still resolves it. Embedding does not confer the embedded
struct's trait impls in v1 (an explicit delegating impl is
required; promoted methods stay callable directly). Named
non-generic structs only: primitives, str, arrays, generic
structs, enums, traits, newtypes and aliases are rejected
with named errors, and embedding cycles are checker errors.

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
CHECKS = [0]

MAIN_PROG = """struct Base { id: int }
impl Base {
    fn label(self) -> str { return "base"; }
}
struct User { embed Base; name: str, tags: [str] }
impl User {
    fn greet(self) -> str { return "hi " + self.name; }
}
struct Admin { embed User; level: int }
struct Vec { x: int, y: int }
impl Vec {
    fn add(self, other: Vec) -> Vec {
        return Vec { x: self.x + other.x, y: self.y + other.y };
    }
    fn neg(self) -> Vec {
        return Vec { x: 0 - self.x, y: 0 - self.y };
    }
    fn eq(self, other: Vec) -> bool {
        return self.x == other.x && self.y == other.y;
    }
    fn cmp(self, other: Vec) -> int { return self.x - other.x; }
}
struct Wrap { embed Vec; tag: str }
struct Box<T> { embed Base; v: T }
struct Counter { n: int }
impl Counter {
    fn get(self) -> int { return self.n; }
}
struct Outer { embed Counter; n: int }
impl Outer {
    fn get(self) -> int { return self.n * 10; }
}
struct Shallow { x: int }
struct Deep { embed Shallow; }
struct Depth { embed Deep; embed Shallow; }
trait Named {
    fn name(self) -> str;
    fn shout(self) -> str { return self.name() + "!"; }
}
struct Person { who: str }
impl Named for Person {
    fn name(self) -> str { return self.who; }
}
struct Employee { embed Person; role: str }
impl Named for Employee {
    fn name(self) -> str { return self.Person.name(); }
}
fn show(t: opaque Named) -> str { return t.shout(); }
struct EmbedField { embed: int }
fn main() {
    let mut a: Admin = Admin {
        User: User {
            Base: Base { id: 7 }, name: "x", tags: ["t", "u"]
        },
        level: 1
    };
    println(a.name);
    println(a.id);
    println(a.greet());
    println(a.label());
    println(a.User.name);
    println(a.User.Base.id);
    a.name = "y";
    println(a.User.name);
    a.id += 1;
    println(a.User.Base.id);
    println(a.level);
    println(len(a.tags));
    let w: Wrap = Wrap { Vec: Vec { x: 3, y: 4 }, tag: "w" };
    let v: Vec = Vec { x: 1, y: 2 };
    let s: Vec = w + v;
    println(s.x);
    println(s.y);
    let nv: Vec = -w;
    println(nv.x);
    println(w == v);
    println(w > v);
    println(w.add(v).y);
    let b: Box<str> = Box { Base: Base { id: 9 }, v: "s" };
    println(b.id);
    println(b.label());
    println(b.v);
    let o: Outer = Outer { Counter: Counter { n: 2 }, n: 5 };
    println(o.n);
    println(o.get());
    println(o.Counter.n);
    println(o.Counter.get());
    let d: Depth = Depth {
        Deep: Deep { Shallow: Shallow { x: 1 } },
        Shallow: Shallow { x: 2 }
    };
    println(d.x);
    let e: Employee = Employee {
        Person: Person { who: "ada" }, role: "eng"
    };
    println(e.name());
    println(e.shout());
    println(show(e));
    let ef: EmbedField = EmbedField { embed: 42 };
    println(ef.embed);
}
"""

MAIN_EXPECTED = """x
7
hi x
base
x
7
y
8
1
2
4
6
-3
false
true
6
9
base
s
5
50
2
2
2
ada
ada!
ada!
42
"""

DEMO_EXPECTED = """jayant
7
hi jayant
base
jayant
7
bunny
8
1
2
"""

# Ambiguity resolved by an outer declaration, and the
# explicit path still reaches both embedded values.
RESOLVED_PROG = """struct A { x: int }
impl A {
    fn who(self) -> str { return "a"; }
}
struct B { x: int }
impl B {
    fn who(self) -> str { return "b"; }
}
struct C { embed A; embed B; x: int }
impl C {
    fn who(self) -> str { return "c"; }
}
fn main() {
    let c: C = C {
        A: A { x: 1 }, B: B { x: 2 }, x: 3
    };
    println(c.x);
    println(c.who());
    println(c.A.x);
    println(c.B.who());
}
"""

RESOLVED_EXPECTED = "3\nc\n1\nb\n"

# Explicit paths resolve an otherwise ambiguous promotion.
ESCAPE_PROG = """struct A { x: int }
impl A {
    fn who(self) -> str { return "a"; }
}
struct B { x: int }
impl B {
    fn who(self) -> str { return "b"; }
}
struct C { embed A; embed B; }
fn main() {
    let c: C = C { A: A { x: 1 }, B: B { x: 2 } };
    println(c.A.x);
    println(c.B.x);
    println(c.A.who());
    println(c.B.who());
}
"""

ESCAPE_EXPECTED = "1\n2\na\nb\n"

# Move semantics are explicit-path exact: moving an
# unrelated field leaves the promoted method usable.
MOVE_PROG = """struct A { name: str }
impl A {
    fn greet(self) -> str { return self.name; }
}
struct C { embed A; other: str }
fn main() {
    let mut c: C = C {
        A: A { name: "x" }, other: "y"
    };
    let taken: str = move(c.other);
    println(taken);
    println(c.greet());
    c.other = "z";
    println(c.other);
}
"""

MOVE_EXPECTED = "y\nx\nz\n"

# #108 extension methods promote from the embedded struct,
# an extension on the outer struct wins over promotion,
# and a trait default method on the embedded struct
# promotes as the real method it materialises to.
EXT_FG = """struct Inner { n: int }
struct Holder { embed Inner; }
trait Doubler {
    fn base(self) -> int;
    fn doubled(self) -> int { return self.base() * 2; }
}
impl Doubler for Inner {
    fn base(self) -> int { return self.n; }
}
impl Inner {
    fn triple(self) -> int { return self.n * 3; }
}
"""

EXT_METHODS_FG = """import "ext.fg";
impl Inner {
    fn via_ext(self) -> int { return self.n + 100; }
}
impl Holder {
    fn triple(self) -> int { return 999; }
}
"""

MAIN_EXT = """import "ext.fg";
import "extmethods.fg";
fn main() {
    let h: Holder = Holder { Inner: Inner { n: 5 } };
    println(h.n);
    println(h.via_ext());
    println(h.triple());
    println(h.Inner.triple());
    println(h.doubled());
}
"""

EXT_EXPECTED = "5\n105\n999\n15\n10\n"

ERROR_CASES = [
    ("ambiguous promoted field",
     """struct A { x: int }
struct B { x: int }
struct C { embed A; embed B; }
fn main() {
    let c: C = C { A: A { x: 1 }, B: B { x: 2 } };
    println(c.x);
}
""",
     ["ambiguous promoted field 'x' on struct 'C'",
      "embedded structs 'A' and 'B' both promote 'x'",
      "use the explicit path ('.A.x' or '.B.x')"]),
    ("ambiguous promoted method",
     """struct A { x: int }
impl A {
    fn who(self) -> str { return "a"; }
}
struct B { x: int }
impl B {
    fn who(self) -> str { return "b"; }
}
struct C { embed A; embed B; }
fn main() {
    let c: C = C { A: A { x: 1 }, B: B { x: 2 } };
    println(c.who());
}
""",
     ["ambiguous promoted method 'who' on struct 'C'",
      "embedded structs 'A' and 'B' both promote 'who'"]),
    ("embedding cycle",
     """struct A { embed B; }
struct B { embed A; }
fn main() { println(1); }
""",
     "embedding cycle: A embeds B embeds A is not supported"),
    ("self embedding cycle",
     """struct A { embed A; }
fn main() { println(1); }
""",
     "embedding cycle: A embeds A is not supported"),
    ("generic embed spelled",
     """struct Pair<T> { v: T }
struct C { embed Pair<int>; }
fn main() { println(1); }
""",
     "generic embedded structs are not supported in v1"),
    ("generic embed bare",
     """struct Pair<T> { v: T }
struct C { embed Pair; }
fn main() { println(1); }
""",
     "generic embedded structs are not supported in v1"),
    ("primitive embed",
     """struct C { embed int; }
fn main() { println(1); }
""",
     "embed target 'int' in struct 'C' is not a named struct"),
    ("str embed",
     """struct C { embed str; }
fn main() { println(1); }
""",
     "embed target 'str' in struct 'C' is not a named struct"),
    ("array embed",
     """struct C { embed [int]; }
fn main() { println(1); }
""",
     "is not a named struct"),
    ("unknown embed",
     """struct C { embed Nope; }
fn main() { println(1); }
""",
     "embed target 'Nope' in struct 'C' is not a named struct"),
    ("enum embed",
     """enum Color { Red, Green }
struct C { embed Color; }
fn main() { println(1); }
""",
     "embed target 'Color' in struct 'C' is not a named struct"),
    ("trait embed",
     """trait T {
    fn f(self) -> int;
}
struct C { embed T; }
fn main() { println(1); }
""",
     "embed target 'T' in struct 'C' is not a named struct"),
    ("newtype embed",
     """type Count = int;
struct C { embed Count; }
fn main() { println(1); }
""",
     "embed target 'Count' in struct 'C' is not a named struct"),
    ("duplicate embed",
     """struct A { x: int }
struct C { embed A; embed A; }
fn main() { println(1); }
""",
     "duplicate embed 'A' in struct 'C'"),
    ("embed collides with field",
     """struct A { x: int }
struct C { embed A; A: int }
fn main() { println(1); }
""",
     "duplicate field 'A' in struct 'C'"),
    ("flattened literal",
     """struct A { x: int }
struct C { embed A; y: int }
fn main() {
    let c: C = C { x: 1, y: 2 };
    println(c.y);
}
""",
     "struct 'C' has no field 'x'"),
    ("literal missing embedded field",
     """struct A { x: int }
struct C { embed A; y: int }
fn main() {
    let c: C = C { y: 2 };
    println(c.y);
}
""",
     "struct literal 'C' is missing field"),
    ("no automatic trait conformance",
     """trait T {
    fn f(self) -> int;
}
struct A { x: int }
impl T for A {
    fn f(self) -> int { return self.x; }
}
struct C { embed A; }
fn show(t: opaque T) -> int { return t.f(); }
fn main() {
    let c: C = C { A: A { x: 1 } };
    println(show(c));
}
""",
     "must be opaque T, got C"),
    ("moved promoted field then promoted method",
     """struct A { name: str }
impl A {
    fn greet(self) -> str { return self.name; }
}
struct C { embed A; other: str }
fn main() {
    let mut c: C = C {
        A: A { name: "x" }, other: "y"
    };
    let taken: str = move(c.name);
    println(taken);
    println(c.greet());
}
""",
     "use of value 'c.A' with moved field 'c.A.name'"),
]

BACKEND_PROG = """struct User { name: str }
impl User {
    fn greet(self) -> str { return self.name; }
}
struct Admin { embed User; level: int }
fn describe(a: Admin) -> str { return a.greet(); }
fn main() {
    let a: Admin = Admin {
        User: User { name: "x" }, level: 1
    };
    println(describe(a));
}
"""


def write_prog(td, src, name):
    path = os.path.join(td, name)
    with open(path, "w") as f:
        f.write(src)
    return path


def run(args, cwd, timeout=120):
    env = dict(os.environ)
    env.pop("QASIDA_COMPILER", None)
    env.pop("QASIDA_STRICT_PROOFS", None)
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=env, timeout=timeout, check=False)


def check(name, ok, detail=""):
    CHECKS[0] += 1
    if ok:
        print(f"PASS {name}")
    else:
        print(f"FAIL {name} {detail}")
        FAILURES.append(name)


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
    td = tempfile.mkdtemp(prefix="embedding111-")

    print("native main program (both compilers)")
    path = write_prog(td, MAIN_PROG, "main.fg")
    emits = run_both("main", path, MAIN_EXPECTED)
    check("main emit resolves promotion to explicit paths",
          ").User).name" in emits["hosted"]
          and ").Base).id" in emits["hosted"]
          and "User__greet" in emits["hosted"]
          and "Base__label" in emits["hosted"])

    print("demo (both compilers)")
    demo = os.path.join(ROOT, "examples",
                        "struct_embedding_demo.fg")
    run_both("demo", demo, DEMO_EXPECTED)

    print("ambiguity resolved by outer declaration (both)")
    path = write_prog(td, RESOLVED_PROG, "resolved.fg")
    run_both("resolved", path, RESOLVED_EXPECTED)

    print("explicit-path escape from ambiguity (both)")
    path = write_prog(td, ESCAPE_PROG, "escape.fg")
    run_both("escape", path, ESCAPE_EXPECTED)

    print("move semantics explicit-path exact (both)")
    path = write_prog(td, MOVE_PROG, "move.fg")
    run_both("move", path, MOVE_EXPECTED)

    print("extension + trait-default promotion (both)")
    multi = os.path.join(td, "multi")
    os.makedirs(multi)
    write_prog(multi, EXT_FG, "ext.fg")
    write_prog(multi, EXT_METHODS_FG, "extmethods.fg")
    main_multi = write_prog(multi, MAIN_EXT, "main.fg")
    run_both("multi", main_multi, EXT_EXPECTED)

    print("rejections (both compilers)")
    for name, prog, needle in ERROR_CASES:
        path = write_prog(td, prog, "err.fg")
        check_both_error(name, path, needle)

    print("big32/wasm named rejection (both compilers)")
    path = write_prog(td, BACKEND_PROG, "backend.fg")
    for target, needle in (
            ("emit-wasm", ("wasm: parameter of type Admin in "
                           "'describe' is not supported in v2")),
            ("emit-big32", ("big32 structs support int/bool/str "
                            "fields only, not User in struct "
                            "Admin (v1)"))):
        for mode, prefix in (("hosted", []),
                             ("python", ["--python"])):
            r = run(FORGE + prefix + [target, path], ROOT)
            check(f"{target} embed rejection ({mode})",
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
        print(f"FAIL: {len(FAILURES)}/{CHECKS[0]} check(s) failed:")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    print(f"ALL PASS ({CHECKS[0]} checks)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
