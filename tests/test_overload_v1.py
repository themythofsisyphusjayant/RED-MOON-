#!/usr/bin/env python3
"""Top-500 #107: overloading by arity and type (all-A).

Exact-match only after #104 defaults, #105 named arguments
and #106 variadic packing are resolved per candidate; a
call matching two candidates through an existing coercion
is an ambiguity error naming the candidates, never a
silent first pick. Return type is not part of identity.
Top-level functions only in v1 (methods, lambdas, nested
fns, externs, trait methods, builtins, main and fn-type
values keep their existing duplicate/named errors).
Generic overloads participate; their instantiations take
an __inst__ marker so they cannot collide with a concrete
overload's mangled name (__qasida_ovl__...).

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

MAIN_PROG = """fn add(a: int, b: int) -> int { return a + b; }
fn add(a: float, b: float) -> float { return a + b; }
fn add(a: str, b: str) -> str { return a + b; }
fn greet() -> str { return "hi"; }
fn greet(name: str) -> str { return "hi " + name; }
fn tag(n: int, x: int) -> str { return "int"; }
fn tag(n: int, x: str) -> str { return "str"; }
struct Pt { x: int, y: int }
fn area(p: Pt) -> int { return p.x * p.y; }
fn area(side: int) -> int { return side * side; }
fn describe(n: int) -> str { return "num"; }
fn describe(s: str) -> int { return len(s); }
fn first<T>(xs: [T]) -> T { return xs[0]; }
fn first(x: int) -> int { return x * 10; }
fn rect(w: int, h: int) -> int { return w * h; }
fn rect(w: int) -> int { return w * w; }
fn cfg(a: int, b: int = 10) -> int { return a + b; }
fn cfg(a: str) -> int { return len(a); }
fn total(nums: ...int) -> int {
    let mut t = 0;
    let mut i = 0;
    while i < len(nums) {
        t = t + nums[i];
        i = i + 1;
    }
    return t;
}
fn total(s: str) -> int { return len(s); }
fn show(xs: [int]) -> int { return len(xs); }
fn show(parts: ...str) -> int { return len(parts); }
fn take(xs: readonly [int]) -> int { return len(xs); }
fn take(n: int) -> int { return n; }
fn caller(n: int) -> int { return add(n, 1) + area(n); }

fn main() {
    println(add(1, 2));
    println(add(1.5, 2.5));
    println(add("qa", "sida"));
    println(greet());
    println(greet("jayant"));
    println(tag(1, 2));
    println(tag(1, "x"));
    println(area(Pt { x: 3, y: 4 }));
    println(area(5));
    println(describe(7));
    println(describe("abcd"));
    println(first([7, 8]));
    println(first(3));
    println(rect(w: 3, h: 4));
    println(rect(w: 3));
    println(cfg(1));
    println(cfg("xyz"));
    println(total(1, 2, 3));
    println(total());
    println(total("hello"));
    println(show([1, 2]));
    println(show("a", "b"));
    let xs = [1, 2, 3];
    println(take(xs));
    println(take(9));
    println(caller(2));
}
"""

MAIN_EXPECTED = """3
4
qasida
hi
hi jayant
int
str
12
25
num
4
7
30
12
9
11
3
6
0
5
2
2
3
9
7
"""

DEMO_EXPECTED = """3
4
qasida
hi
hi jayant
"""

FREE_PROG = """fn add(a: int, b: int) -> int { return a + b; }
fn add(a: int) -> int { return a + 100; }
fn main() -> int { return add(1, 2) + add(1); }
"""

WASM_PROG = """fn add(a: int, b: int) -> int { return a + b; }
fn add(a: str, b: str) -> str { return a + b; }
fn main() -> int { return add(1, 2); }
"""

ERROR_CASES = [
    ("duplicate same signature",
     "fn f(x: int) -> int { return x; }\nfn f(x: int) -> str { return \"s\"; }\nfn main() { println(1); }\n",
     "duplicate function 'f'"),
    ("no overload matches lists candidates",
     "fn f(x: int) -> int { return x; }\nfn f(x: str) -> int { return len(x); }\nfn main() { println(f(true)); }\n",
     "no overload of 'f' matches (bool); candidates: f(x: int) -> int; f(x: str) -> int"),
    ("ambiguity via int-literal adaptation",
     "fn f(x: int) -> int { return x; }\nfn f(x: i32) -> int { return 2; }\nfn main() { println(f(5)); }\n",
     "call to 'f' is ambiguous; matching overloads: f(x: int) -> int; f(x: i32) -> int"),
    ("ambiguity via defaults",
     "fn f(a: int) -> int { return a; }\nfn f(a: int, b: int = 0) -> int { return a + b; }\nfn main() { println(f(1)); }\n",
     "call to 'f' is ambiguous"),
    ("ambiguity via variadic",
     "fn f(a: int) -> int { return a; }\nfn f(xs: ...int) -> int { return len(xs); }\nfn main() { println(f(1)); }\n",
     "call to 'f' is ambiguous"),
    ("named arg matching no overload",
     "fn f(a: int) -> int { return a; }\nfn f(b: str) -> int { return len(b); }\nfn main() { println(f(c: 1)); }\n",
     "no overload of 'f' matches (int); candidates:"),
    ("generic + concrete ambiguity",
     "fn pick<T>(x: T) -> T { return x; }\nfn pick(x: str) -> str { return x; }\nfn main() { println(pick(\"a\")); }\n",
     "call to 'pick' is ambiguous; matching overloads: pick<T>(x: T) -> T; pick(x: str) -> str"),
    ("method overload rejected",
     "struct S { v: int }\nimpl S {\n    fn get(s: S) -> int { return s.v; }\n    fn get(s: S, x: int) -> int { return s.v + x; }\n}\nfn main() { println(1); }\n",
     "duplicate method 'get' for struct 'S'"),
    ("extern overload rejected",
     "extern fn f(x: int) -> int;\nfn f(x: str) -> int { return len(x); }\nfn main() { println(1); }\n",
     "duplicate function 'f'"),
    ("trait method overload rejected",
     "trait T {\n    fn m(x: int) -> int;\n    fn m(x: str) -> int;\n}\nfn main() { println(1); }\n",
     "duplicate method 'm' in trait 'T'"),
    ("overloaded fn as value rejected",
     "fn f(x: int) -> int { return x; }\nfn f(x: str) -> int { return len(x); }\nfn main() { let g = f; println(1); }\n",
     "overloaded function 'f' cannot be used as a value in v1"),
    ("second main rejected",
     "fn main() { println(1); }\nfn main(x: int) { println(x); }\n",
     "duplicate function 'main'"),
]


def run(args, cwd, timeout=120):
    env = dict(os.environ)
    env.pop("QASIDA_COMPILER", None)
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


def main():
    td = tempfile.mkdtemp(prefix="overload107-")

    print("native main program (both compilers)")
    path = write_prog(td, MAIN_PROG, "main.fg")
    emits = {}
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["run", path], ROOT)
        check(f"main run output ({mode})",
              r.returncode == 0 and r.stdout == MAIN_EXPECTED,
              f"rc={r.returncode} out={r.stdout[:80]!r} err={r.stderr.strip()[:120]!r}")
        r = run(FORGE + prefix + ["emit", path], ROOT)
        check(f"main emit ok ({mode})", r.returncode == 0,
              f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
        emits[mode] = r.stdout if r.returncode == 0 else ""
    check("main emit byte-identical hosted vs python",
          bool(emits["hosted"]) and emits["hosted"] == emits["python"])
    check("main emit uses mangled overload names",
          "__qasida_ovl__add__0__2__pint__pint" in emits["hosted"]
          and "__qasida_ovl__first__1__1__p_a_y0_z__inst__int" in emits["hosted"])

    print("demo (both compilers)")
    demo = os.path.join(ROOT, "examples", "overload_demo.fg")
    demo_emits = {}
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["run", demo], ROOT)
        check(f"demo run output ({mode})",
              r.returncode == 0 and r.stdout == DEMO_EXPECTED,
              f"rc={r.returncode} out={r.stdout[:80]!r} err={r.stderr.strip()[:120]!r}")
        r = run(FORGE + prefix + ["emit", demo], ROOT)
        demo_emits[mode] = r.stdout if r.returncode == 0 else ""
    check("demo emit byte-identical hosted vs python",
          bool(demo_emits["hosted"])
          and demo_emits["hosted"] == demo_emits["python"])

    print("freestanding + wasm")
    path = write_prog(td, FREE_PROG, "free.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        out = os.path.join(td, f"free_{mode}")
        r = run(FORGE + prefix + ["build", path, "--freestanding",
                                   "-o", out], ROOT)
        check(f"freestanding overload build ({mode})",
              r.returncode == 0,
              f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
    path = write_prog(td, WASM_PROG, "wasm.fg")
    out = os.path.join(td, "wasm_out")
    r = run(FORGE + ["build", path, "--target", "wasm", "-o", out],
            ROOT, timeout=180)
    check("wasm build succeeds (hosted)", r.returncode == 0,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")

    print("rejections (both compilers)")
    for name, prog, needle in ERROR_CASES:
        path = write_prog(td, prog, "err.fg")
        for mode, prefix in (("hosted", []), ("python", ["--python"])):
            r = run(FORGE + prefix + ["check", path], ROOT)
            check(f"{name} rejected ({mode})",
                  r.returncode != 0 and needle in r.stderr,
                  f"rc={r.returncode} err={r.stderr.strip()[:140]!r}")

    print("fmt on the demo")
    r = run(FORGE + ["--python", "fmt", "--check", demo], ROOT)
    check("fmt --check passes on demo", r.returncode == 0,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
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
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")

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
