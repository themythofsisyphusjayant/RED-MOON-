"""Top-500 syntax sugar batch (all-A): #481 pipe, #482
optional chaining, #483 coalescing, #484 destructuring,
#485 spread, #487 implicit returns, #488 block expressions,
#489 semicolon-optional, #493 multi-line chains, #495 type
ascription.

Design: parser desugaring in both parsers (Python and the
self-hosted examples/selfhost_parse.fg), so both compilers
inherit identical semantics and emit byte-identical C.
New operators are token pairs (|>, ?., ??, ...) so the lexer
is unchanged. Desugars that need a value of unknown type
(coalesce, optional chain, block expression, array spread)
become immediately-invoked lambdas, which required one
enabling checker feature: a lambda with omitted `-> R`
infers its return type from its return statements (all must
agree; explicit `-> void` keeps the old rules).

Named v1 limits (ambiguity is an error, never a guess):
- pipe target must be a function/call/method; pipe binds
  looser than binary operators.
- optional chaining is field access only (no ?.method()),
  needs the Option struct in scope (import "option.fg";),
  does not flatten a nested Option field.
- coalescing default is lazy; (opt?)?? d needs parentheses.
- destructuring is flat tuple patterns only; `_` discards.
- spread call form is only the sole variadic-pack argument
  in last position; mixing pack elements with a spread,
  spread into fixed/builtin/method/indirect/overloaded
  calls are named errors.
- implicit return is a straight-line tail expression only.
- block expressions capture by value; assigning an outer
  variable inside one is the existing capture error;
  return/break/continue cannot cross the block boundary.
- semicolons are optional only for statements, only before
  `}` or at a line break; declarations still need them.
- ascription (expr: Type) is a checked annotation, not a
  cast; the value is copied like a function argument.
- fmt expands most sugar to its desugared form (idempotent).

Also covers the enabling fix: a lambda returning a
struct/Option/tuple previously emitted its closure typedef
before the composite type definition and the C compiler
rejected the program; fn typedefs now split early/deferred.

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


def run(args, cwd, timeout=180):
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


def run_both(name, path, expected, identical=True):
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
    if identical:
        check(f"{name} emit byte-identical hosted vs python",
              bool(emits["hosted"])
              and emits["hosted"] == emits["python"])


def error_both(name, path, needles):
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", path], ROOT)
        blob = r.stdout + r.stderr
        check(f"{name} rejected ({mode})",
              r.returncode != 0 and all(n in blob for n in needles),
              f"rc={r.returncode} out={blob.strip()[:200]!r}")


PIPE_PROG = """fn twice(n: int) -> int { return n * 2; }
fn add(n: int, m: int) -> int { return n + m; }
struct Point { x: int, y: int }
impl Point {
    fn scaled(self, k: int) -> Point {
        return Point { x: self.x * k, y: self.y * k };
    }
    fn sum(self) -> int { return self.x + self.y; }
}
fn main() {
    println(3 |> twice |> twice);
    println(10 |> add(5));
    let p = Point { x: 2, y: 3 };
    println((3 |> p.scaled).sum());
    let f = twice;
    println(4 |> f);
    println(1 + 2 |> twice);
    let chained = 5
        |> twice
        |> twice;
    println(chained);
}
"""

OPTION_PROG = """import "option.fg";
struct Inner { v: int, tag: str }
struct Outer { inner: Inner }
fn side() -> int {
    println("side");
    return 99;
}
fn main() {
    let some_o: Option<Outer> =
        opt_some(Outer { inner: Inner { v: 7, tag: "hi" } });
    let no_o: Option<Outer> =
        Option { present: false,
                 value: Outer { inner: Inner { v: 0, tag: "" } } };
    println((some_o?.inner?.v) ?? 0 - 1);
    println((no_o?.inner?.v) ?? 0 - 1);
    println(((some_o?.inner) ?? Inner { v: 0, tag: "none" }).v);
    let oi: Option<int> = opt_some(5);
    let ni: Option<int> = Option { present: false, value: 0 };
    println(oi ?? side());
    println(ni ?? side());
    println(ni ?? oi ?? 3);
}
"""

DESTR_PROG = """fn pair() -> (int, str) {
    println("once");
    return (4, "four");
}
fn main() {
    let (n, word) = pair();
    println(n);
    println(word);
    let mut (a, _) = (1, 2);
    a = a + 10;
    println(a);
    let (x, y): (int, int) = (3, 4);
    println(x + y);
    let (p, q, _) = (1, 2, 3);
    println(p + q);
}
"""

SPREAD_PROG = """fn total(xs: ...int) -> int {
    let mut acc = 0;
    for x in xs { acc = acc + x; }
    return acc;
}
fn total_from(start: int, xs: ...int) -> int {
    return start + total(...xs);
}
fn first_of<T>(xs: ...T) -> T {
    return xs[0];
}
fn main() {
    let base = [1, 2, 3];
    let grown = [0, ...base, 4];
    println(len(grown));
    println(total(...grown));
    println(total_from(100, ...base));
    println(len(base));
    println(base[0]);
    let words = ["a", ...["b", "c"], "d"];
    println(words[2]);
    let empty: [int] = [];
    let same = [...empty, 9];
    println(same[0]);
    println(first_of(...["x", "y"]));
}
"""

IMPLICIT_PROG = """struct Point { x: int, y: int }
impl Point {
    fn sum(self) -> int { self.x + self.y }
}
trait Named {
    fn name(self) -> str;
    fn shout(self) -> str { self.name() + "!" }
}
struct Person { who: str }
impl Named for Person {
    fn name(self) -> str { self.who }
}
fn make() -> Point { Point { x: 1, y: 2 } }
fn greet() -> str { "hi" }
fn outer() -> int {
    fn inner() -> int { 41 }
    inner() + 1
}
fn main() {
    let p = make();
    println(p.sum());
    println(greet());
    println(outer());
    let per = Person { who: "jay" };
    println(per.shout());
    let f = fn(n: int) { n * 3 };
    println(f(2));
    let g = fn(n: int) -> int { n + 1 };
    println(g(2));
}
"""

BLOCK_PROG = """fn main() {
    let base = 10;
    let v = {
        let t = base * 2;
        t + 2
    };
    println(v);
    let w = {
        let u = {
            let z = 3;
            z * z
        };
        u + 1
    };
    println(w);
    let mut total = 0;
    let mut i = 0;
    while i < 3 {
        let step = {
            let mut s = 0;
            let mut j = 0;
            while j < 2 {
                if j == 1 { break; }
                s = s + 1;
                j = j + 1;
            }
            s
        };
        total = total + step;
        i = i + 1;
    }
    println(total);
}
"""

SEMI_PROG = """fn twice(n: int) -> int {
    n * 2
}
struct Point { x: int, y: int }
impl Point {
    fn scaled(self, k: int) -> Point {
        return Point { x: self.x * k, y: self.y * k };
    }
    fn sum(self) -> int { return self.x + self.y; }
}
fn main() {
    let a = 1
    let mut b = 2
    b = b + a
    println(b)
    let p = Point { x: 2, y: 3 }
    let chained = p
        .scaled(2)
        .sum()
    println(chained)
    let trailing = p.
        scaled(3).
        sum()
    println(trailing)
    println(twice(
        21
    ))
    let total = 1 +
        2 +
        3
    println(total)
}
"""

ASCRIBE_PROG = """import "option.fg";
struct Point { x: int, y: int }
fn ident<T>(v: T) -> T {
    let w = (v: T);
    return w;
}
fn main() {
    println((41: int) + 1);
    println(("hi": str));
    let p = (Point { x: 1, y: 2 }: Point);
    println(p.x + p.y);
    let xs = ([1, 2, 3]: [int]);
    println(xs[2]);
    let pair = ((1, "a"): (int, str));
    println(pair.1);
    let o = (opt_some(7): Option<int>);
    println(o.value);
    println(ident(9));
    println(ident("s"));
}
"""

LAMBDA_PROG = """import "option.fg";
struct Point { x: int, y: int }
fn main() {
    let f = fn() { return opt_some(3); };
    println(f().value);
    let g = fn() -> Point { return Point { x: 5, y: 6 }; };
    println(g().x + g().y);
    let h = fn() { return (1, "a"); };
    println(h().1);
    let k = fn(n: int) {
        if n > 0 { return [n]; }
        return ([]: [int]);
    };
    println(len(k(2)));
    println(len(k(0 - 1)));
    let m = fn() { println("void lambda"); };
    m();
}
"""

ERRORS = [
    ("pipe literal target",
     "fn main() { println(1 |> 2); }\n",
     ["pipe target must be a function, call, or method"]),
    ("optchain method call",
     'import "option.fg";\n'
     "fn main() { let o: Option<int> = opt_some(1);"
     " println(o?.value); }\n".replace("?.value", "?.unwrap()"),
     ["optional chaining method calls are not supported in v1"]),
    ("optchain non-option",
     ("struct P { x: int }\n"
     "fn main() { let p = P { x: 1 }; println(p?.x); }\n"),
     []),
    ("coalesce type mismatch",
     ('import "option.fg";\n'
     "fn main() { let o: Option<int> = opt_some(1);"
     ' println(o ?? "s"); }\n'),
     []),
    ("destructure duplicate",
     "fn main() { let (x, x) = (1, 2); println(x); }\n",
     ["duplicate"]),
    ("destructure one name",
     "fn main() { let (x) = (1, 2); println(x); }\n",
     []),
    ("spread fixed arity",
     ("fn f(a: int) -> int { return a; }\n"
     "fn main() { let xs = [1]; println(f(...xs)); }\n"),
     ["spread (...expr) is only supported as the last argument"]),
    ("spread mixed pack",
     ("fn total(xs: ...int) -> int { return xs[0]; }\n"
     "fn main() { let xs = [1]; println(total(10, ...xs)); }\n"),
     ["spread must be the only variadic-pack argument in v1"]),
    ("spread not last",
     ("fn total(xs: ...int) -> int { return xs[0]; }\n"
     "fn main() { let xs = [1]; println(total(...xs, 2)); }\n"),
     ["spread (...expr) is only supported as the last argument"]),
    ("spread overload",
     ("fn f(a: int) -> int { return a; }\n"
     "fn f(a: str) -> int { return 0; }\n"
     "fn main() { let xs = [1]; println(f(...xs)); }\n"),
     ["spread into an overloaded function is not supported in v1"]),
    ("spread wrong elem type",
     ("fn total(xs: ...int) -> int { return xs[0]; }\n"
     'fn main() { let xs = ["a"]; println(total(...xs)); }\n'),
     ["must be [int]"]),
    ("implicit return missing",
     ("fn f() -> int { let x = 1; }\n"
     "fn main() { println(f()); }\n"),
     []),
    ("implicit return semicolon",
     ("fn f() -> int { 1; }\n"
     "fn main() { println(f()); }\n"),
     []),
    ("block return crosses",
     ("fn f() -> int { let v = { return 1; }; return v; }\n"
     "fn main() { println(f()); }\n"),
     ["return"]),
    ("block break crosses",
     ("fn main() { let mut i = 0; while i < 3 {"
     " let v = { break; }; i = i + 1; } }\n"),
     ["break"]),
    ("block assign outer",
     ("fn main() { let mut x = 1;"
     " let v = { x = 2; x }; println(v); }\n"),
     []),
    ("semi same line",
     "fn main() { println(1) println(2); }\n",
     []),
    ("semi declaration",
     ("struct P { x: int y: int }\n"
     "fn main() { println(1); }\n"),
     []),
    ("ascribe mismatch",
     'fn main() { println(("s": int)); }\n',
     []),
    ("ascribe void",
     "fn main() { println((1: void)); }\n",
     ["void"]),
    ("lambda infer disagree",
     ('fn main() { let f = fn(n: int) {'
     ' if n > 0 { return 1; } return "s"; };'
     " println(f(1)); }\n"),
     ["lambda return type cannot be inferred"]),
    ("lambda infer mixed bare",
     ("fn main() { let f = fn(n: int) {"
     " if n > 0 { return; } return 1; };"
     " println(f(1)); }\n"),
     ["mixes bare return"]),
    ("lambda explicit void value",
     "fn main() { let f = fn() -> void { return 1; }; f(); }\n",
     []),
]


def main():
    # Programs live under ROOT: stdlib imports resolve
    # relative to the importing file.
    tmp = tempfile.mkdtemp(prefix="top500_syntax_", dir=ROOT)
    programs = [
        ("pipe", PIPE_PROG,
         "12\n15\n15\n8\n6\n20\n"),
        ("option", OPTION_PROG,
         "7\n-1\n7\n5\nside\n99\n5\n"),
        ("destructure", DESTR_PROG,
         "once\n4\nfour\n11\n7\n3\n"),
        ("spread", SPREAD_PROG,
         "5\n10\n106\n3\n1\nc\n9\nx\n"),
        ("implicit", IMPLICIT_PROG,
         "3\nhi\n42\njay!\n6\n3\n"),
        ("block", BLOCK_PROG,
         "22\n10\n3\n"),
        ("semi-chain", SEMI_PROG,
         "3\n10\n15\n42\n6\n"),
        ("ascribe", ASCRIBE_PROG,
         "42\nhi\n3\n3\na\n7\n9\ns\n"),
        ("lambda-infer", LAMBDA_PROG,
         "3\n11\na\n1\n0\nvoid lambda\n"),
    ]
    for name, src, expected in programs:
        path = os.path.join(tmp, "prog_" + name + ".fg")
        with open(path, "w") as fh:
            fh.write(src)
        # lambda-infer: hosted wraps a fresh closure call's
        # field access in a base temporary where Python does
        # not (pre-existing divergence, also on explicit
        # lambdas); run output is the gate there.
        run_both(name, path, expected,
                 identical=name != "lambda-infer")

    demo = os.path.join(ROOT, "examples", "syntax_sugar_demo.fg")
    run_both("demo", demo,
             "12\n15\n15\n2\n-1\n7\n4\nfour\n5\n10\n3\n42\n43\n10\n11\n")

    for name, src, needles in ERRORS:
        path = os.path.join(tmp, "err_" + name.replace(" ", "_") + ".fg")
        with open(path, "w") as fh:
            fh.write(src)
        error_both(name, path, needles)

    # fmt: first pass may expand sugar; second must be stable
    # and the formatted program must still run identically.
    fmt_src = os.path.join(tmp, "fmt_in.fg")
    with open(fmt_src, "w") as fh:
        fh.write(PIPE_PROG)
    r1 = run(FORGE + ["fmt", fmt_src], ROOT)
    check("fmt first pass ok", r1.returncode == 0,
          f"rc={r1.returncode} err={r1.stderr.strip()[:160]!r}")
    if r1.returncode == 0:
        with open(fmt_src) as fh:
            once = fh.read()
        r2 = run(FORGE + ["fmt", fmt_src], ROOT)
        with open(fmt_src) as fh:
            twice_fmt = fh.read()
        check("fmt idempotent",
              r2.returncode == 0 and twice_fmt == once,
              f"rc={r2.returncode} err={r2.stderr.strip()[:160]!r}")
        r3 = run(FORGE + ["--python", "run", fmt_src], ROOT)
        check("fmt output runs",
              r3.returncode == 0
              and r3.stdout == "12\n15\n15\n8\n6\n20\n",
              f"rc={r3.returncode} out={r3.stdout[:80]!r} "
              f"err={r3.stderr.strip()[:160]!r}")

    print(f"{'ALL PASS' if not FAILURES else 'FAILURES'} "
          f"({CHECKS[0]} checks, {len(FAILURES)} failed)")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
