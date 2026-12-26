"""Top-500 batch M: macros / modules / const family.

#112 mixins, #113 first-class modules, #118 anonymous
structs, #120 const functions, #461 macros, #462
compile-time execution, #470 hygienic macros, #471
procedural macros, #473 type-level numbers, #479
user-defined syntax, #480 staged compilation.

One token-level expansion layer desugars all of it to core
Qasida before parsing, mirrored in both compilers
(forge_lang/expand.py + examples/selfhost_expand.fg).
Identity when a file uses none of the new forms.

QASIDA_COMPILER is scrubbed in run() so a "hosted" run
really uses the hosted driver.

Exits 0 only if every check passes. Prints one PASS/FAIL
line per check.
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
CHECKS = [0]

DEMO_EXPECTED = """hi jayant
hi jayant!
21
admin root
admin root!
3
0
20
13
13
42
55
55
144
22
1
2
42
2
1
99
199
HI
42
unless ran
42
quoted
42
b
v
10
18
7
25
anon
true
"""

OK_CASES = [
    ("mixin_required_override", """mixin Greeter {
    fn name(self) -> str;
    fn greet(self) -> str { return "hi " + self.name(); }
}
struct Person { who: str }
impl Greeter for Person {
    fn name(self: Person) -> str { return self.who; }
}
fn main() {
    let p = Person { who: "jay" };
    println(p.greet());
}
""", "hi jay\n"),
    ("module_return_conversion", """module Inc {
    fn apply(a: int) -> int { return a + 1; }
}
module type Step {
    fn apply(int) -> int;
}
fn make() -> Step {
    return Inc;
}
fn main() {
    let s: Step = make();
    println(s.apply(41));
    let m: Inc = Inc;
    println(m.apply(1));
}
""", "42\n2\n"),
    ("anon_nested_array", """fn main() {
    let p = struct { pos: struct { x: 1, y: 2 }, tags: ["a", "b"] };
    println(p.pos.x + p.pos.y);
    println(p.tags[1]);
    let q: struct { pos: struct { x: int, y: int }, tags: [str] } = p;
    println(q.pos.y);
}
""", "3\nb\n2\n"),
    ("const_comptime_stmt", """const fn square(n: int) -> int { return n * n; }
const LIMIT: int = square(9);
fn main() {
    comptime { let t = square(3); }
    let arr = comptime { [square(2), square(3)] };
    println(arr[0] + arr[1]);
    println(LIMIT);
    let mut x = 5;
    println(square(x));
}
""", "13\n81\n25\n"),
    ("macro_fragments", """macro declare(?name: ident, ?ty: type, ?val: expr) {
    let ?name: ?ty = ?val;
}
macro run_twice(?body: block) {
    ?body
    ?body
}
fn main() {
    declare!(answer, int, 40 + 2);
    println(answer);
    let mut n = 0;
    run_twice!({ n = n + 1; });
    println(n);
}
""", "42\n2\n"),
    ("proc_repeat", """proc_macro repeat_print(n: int, s: str) -> tokens {
    let mut out = "";
    let mut i = 0;
    while i < n {
        out = out + "println(\\"" + s + "\\");";
        i = i + 1;
    }
    return out;
}
fn main() {
    repeat_print!(2, "yo");
}
""", "yo\nyo\n"),
    ("syntax_dbg", """syntax dbg {
    dbg ?e: expr ; => println(?e);
}
fn main() {
    let x = 20;
    dbg x + 22;
}
""", "42\n"),
    ("staged_quote_splice", """stage1 fn gen_mul() -> str {
    let mut out = "fn mul3(a: int) -> int { return a";
    let mut i = 0;
    while i < 2 {
        out = out + " + a";
        i = i + 1;
    }
    return out + "; }";
}
splice gen_mul();
fn main() {
    splice quote { println(mul3(14)); };
}
""", "42\n"),
    ("cg_explicit", """struct Fixed<const N: int> { data: [int; N] }
fn sum_n<const N: int>(v: [int; N]) -> int {
    let mut total = 0;
    let mut i = 0;
    while i < N {
        total = total + v[i];
        i = i + 1;
    }
    return total;
}
fn main() {
    let a: Fixed<1 + 2> = Fixed<1 + 2> { data: [10, 20, 12] };
    println(a.data[2]);
    println(sum_n<3>([1, 2, 39]));
}
""", "12\n42\n"),
    ("identity_names", """fn main() {
    let module = 40;
    let quote = 2;
    println(module + quote);
}
""", "42\n"),
]

ERR_CASES = [
    ("mixin_ambiguity", """mixin A { fn hi(self) -> str { return "A"; } }
mixin B { fn hi(self) -> str { return "B"; } }
struct S { mixin A; mixin B; x: int }
fn main() { let s = S { x: 1 }; println(s.hi()); }
""", "both provide method 'hi'"),
    ("mixin_required_missing", """mixin M {
    fn name(self) -> str;
    fn greet(self) -> str { return "hi " + self.name(); }
}
struct S { mixin M; x: int }
fn main() { let s = S { x: 1 }; println(s.greet()); }
""", "missing method 'name'"),
    ("module_sig_missing", """module M { fn f(a: int) -> int { return a; } }
module type Sig { fn f(int) -> int; fn g(int) -> int; }
fn use(m: Sig) -> int { return m.f(1); }
fn main() { println(use(M)); }
""", "does not satisfy module type 'Sig': missing fn 'g'"),
    ("module_unknown_member", """module M { fn f(a: int) -> int { return a; } }
fn main() { println(M.nope(1)); }
""", "module 'M' has no member 'nope'"),
    ("anon_duplicate", """fn main() { let p = struct { x: 1, x: 2 }; println(p.x); }
""", "anonymous struct has a duplicate field"),
    ("anon_nonliteral", """fn main() {
    let v = 3;
    let p = struct { x: v };
    println(p.x);
}
""", "type cannot be inferred from a non-literal"),
    ("const_div_zero", """const fn f(a: int) -> int { return 10 / a; }
fn main() { println(f(0)); }
""", "compile-time: division by zero"),
    ("comptime_div_zero", """fn main() { let x = comptime { 1 / 0 }; println(x); }
""", "compile-time: division by zero"),
    ("macro_no_arm", """macro pick { (one) => 1; }
fn main() { println(pick!(two)); }
""", "no arm matches"),
    ("macro_unknown", """fn main() { println(nope!(1)); }
""", "unknown macro 'nope'"),
    ("proc_bad_return", """proc_macro bad(x: int) -> tokens { return x; }
fn main() { println(bad!(1)); }
""", "must return a token string"),
    ("cg_mismatch", """struct Fixed<const N: int> { data: [int; N] }
fn take(v: Fixed<3>) -> int { return v.data[0]; }
fn main() {
    let a: Fixed<2> = Fixed<2> { data: [1, 2] };
    println(take(a));
}
""", "must be Fixed_3, got Fixed_2"),
    ("cg_bare", """struct Fixed<const N: int> { data: [int; N] }
fn main() { let a = Fixed { data: [1, 2] }; println(a.data[0]); }
""", "needs generic arguments"),
    ("sized_mismatch", """fn sum3(v: [int; 3]) -> int { return v[0]; }
fn main() { println(sum3([1, 2])); }
""", "sized array [int; 3] needs 3 elements, got 2"),
    ("syntax_bad_use", """syntax unless {
    unless ?c: expr ?body: block => if !?c { ?body }
}
fn main() { unless true; }
""", "does not match the registered pattern"),
    ("stage_runtime_call", """stage1 fn gen() -> str {
    return "fn f() -> int { return 1; }";
}
fn main() { println(gen()); }
""", "can only run at compile time"),
    ("splice_runtime", """fn main() {
    let mut s = "println(1);";
    splice s;
}
""", "splice needs a compile-time string"),
]


def run(args, cwd, timeout=300):
    env = dict(os.environ)
    env.pop("QASIDA_COMPILER", None)
    env.pop("QASIDA_STRICT_PROOFS", None)
    return subprocess.run(args, cwd=cwd, capture_output=True,
                          text=True, env=env, timeout=timeout,
                          check=False)


def check(name, ok, detail=""):
    CHECKS[0] += 1
    if ok:
        print(f"PASS {name}")
    else:
        print(f"FAIL {name} {detail}")
        FAILURES.append(name)


def run_both(name, path, expected):
    emits = {}
    for mode, prefix in (("hosted", []),
                         ("python", ["--python"])):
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
          bool(emits["hosted"])
          and emits["hosted"] == emits["python"])
    return emits


def check_both_error(name, path, needle):
    for mode, prefix in (("hosted", []),
                         ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", path], ROOT)
        check(f"{name} rejected ({mode})",
              r.returncode != 0 and needle in r.stderr,
              f"rc={r.returncode} err={r.stderr.strip()[:200]!r}")


def main():
    demo = os.path.join(
        ROOT, "examples", "macros_modules_const_demo.fg")
    emits = run_both("demo", demo, DEMO_EXPECTED)
    # #120 proof: fib(10) folded at compile time in the
    # demo emit (55 present, no fib call for the folded
    # site is harder to isolate; the const decl value and
    # comptime result are literals in emitted C).
    check("demo emit has folded literals",
          "55LL" in emits["python"]
          and "fib((10LL))" not in emits["python"])
    with tempfile.TemporaryDirectory() as tmp:
        for name, source, expected in OK_CASES:
            path = os.path.join(tmp, name + ".fg")
            with open(path, "w", encoding="utf-8") as f:
                f.write(source)
            run_both(name, path, expected)
        for name, source, needle in ERR_CASES:
            path = os.path.join(tmp, name + ".fg")
            with open(path, "w", encoding="utf-8") as f:
                f.write(source)
            check_both_error(name, path, needle)
        # fmt prints the expanded core form; formatting the
        # result again is a fixed point (idempotent).
        probe = os.path.join(tmp, "fmt_probe.fg")
        shutil.copyfile(demo, probe)
        r = run(FORGE + ["--python", "fmt", probe], ROOT)
        check("fmt demo ok", r.returncode == 0,
              f"rc={r.returncode} err={r.stderr.strip()[:160]!r}")
        with open(probe, encoding="utf-8") as f:
            once = f.read()
        r = run(FORGE + ["--python", "fmt", "--check", probe],
                ROOT)
        check("fmt idempotent on expanded demo",
              r.returncode == 0 and bool(once),
              f"rc={r.returncode} out={r.stdout.strip()[:120]!r}")
    if FAILURES:
        print(f"FAILURES: {len(FAILURES)} of {CHECKS[0]} checks")
        return 1
    print(f"ALL PASS ({CHECKS[0]} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
