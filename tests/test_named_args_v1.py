#!/usr/bin/env python3
"""Top-500 #105: named arguments (all-A: `f(name: value)`,
positional first then named in any order, checker resolves
names to declared positions, codegen reorders to full
positional arity at emission in every backend).

- OK cases run under BOTH compilers (native hosted mode):
  all-named in declared order, all-named out of order, mixed
  positional + named, named supplying a middle default while
  an earlier default fills (#104 interplay), named supplying
  all params of a defaulted fn, named values that are a call /
  binop / variable, named args on a generic fn, named args
  from inside another fn, a named call in return position
  (split-return path, full arity). Emits are byte-identical
  hosted vs python.
- Freestanding: a named call runs under both compilers.
- big32 (python only): a named call fills correctly and the
  model runs to UART "OK".
- WASM (hosted only): a program with a named call builds.
- Rejections (both compilers unless noted): unknown name;
  duplicate name (named twice); named + the same param
  positionally; positional after named; missing required param;
  named arg on a fn value; named arg on a builtin; named arg
  on a lambda; named arg on a method; named arg on extern;
  named arg on an enum variant; too many args (positional +
  named over arity, plain and defaulted); wrong-type named
  value names the parameter. Each rejection pins its message.
- fmt: --check passes and a rewrite is idempotent on the demo.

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
MODEL_DIR = os.environ.get(
    "BIG32_TOOLS_DIR",
    os.path.join(os.path.dirname(ROOT), "big32", "tools"))
MODEL = os.path.join(MODEL_DIR, "model.py")

FAILURES = []

MAIN_PROG = """fn dial(host: str, port: int, timeout_ms: int = 5000, retries: int = 3) -> int { return port + timeout_ms + retries; }
fn greet(name: str, punct: str = "!") -> str { return name + punct; }
fn add(x: int, y: int = 10, z: int = 20) -> int { return x + y + z; }
fn f(a: int, b: int) -> int { return a * 10 + b; }
fn ident<T>(x: T, y: T) -> T { return x; }
fn caller(n: int) -> int { return add(n, z: 5); }
fn ret_dial() -> int { return dial("db", 5432, retries: 1); }
fn ret_all() -> int { return dial(host: "db", port: 5432, timeout_ms: 5000, retries: 1); }

fn main() {
    println(dial("db", 5432, retries: 1));
    println(dial(host: "db", port: 5432));
    println(dial("db", port: 5432, retries: 1));
    println(dial("db", 5432));
    println(greet(name: "hi"));
    println(add(1, z: 5));
    println(add(y: 2, x: 1));
    println(add(z: 7, y: 2, x: 1));
    let v = 7;
    println(f(a: 1 + 2, b: v));
    println(f(b: f(a: 1, b: 2), a: 0));
    println(ident(y: 2, x: 1));
    println(caller(1));
    println(ret_dial());
    println(ret_all());
}
"""

MAIN_EXPECTED = """10433
10435
10433
10435
hi!
16
23
10
37
12
1
16
10433
10433
"""

FREE_PROG = """fn add(x: int, y: int = 10) -> int { return x + y; }
fn main() -> int { return add(1, y: 3) + add(1) + 8; }
"""

BIG32_PROG = """fn add(x: int, y: int = 10) -> int { return x + y; }
fn main() {
    let v = add(1, y: 3);
    if v == 4 {
        poke32(268435456, 79);
        poke32(268435456, 75);
    }
}
"""

WASM_PROG = """fn add(x: int, y: int = 10) -> int { return x + y; }
fn main() -> int { return add(1, y: 3); }
"""

ERROR_CASES = [
    ("unknown name",
     "fn f(a: int, b: int) -> int { return a + b; }\nfn main() { println(f(a: 1, c: 2)); }\n",
     "no parameter named 'c' in 'f'"),
    ("duplicate name (named twice)",
     "fn f(a: int, b: int) -> int { return a + b; }\nfn main() { println(f(a: 1, a: 2)); }\n",
     "parameter 'a' supplied twice"),
    ("named + same param positionally",
     "fn f(a: int, b: int) -> int { return a + b; }\nfn main() { println(f(1, a: 2)); }\n",
     "parameter 'a' supplied twice"),
    ("positional after named",
     "fn f(a: int, b: int) -> int { return a + b; }\nfn main() { println(f(a: 1, 2)); }\n",
     "positional argument after named arguments"),
    ("missing required param",
     "fn f(a: int, b: int) -> int { return a + b; }\nfn main() { println(f(a: 1)); }\n",
     "missing required argument 'b' of 'f'"),
    ("named arg on a fn value",
     "fn main() { let g = fn(x: int) -> int { return x; }; println(g(x: 1)); }\n",
     "cannot use named arguments on a function value in v1"),
    ("named arg on a builtin",
     "fn main() { println(len(x: 1)); }\n",
     "named arguments are only supported for user functions in v1"),
    ("named arg on a lambda",
     "fn main() { println((fn(x: int) -> int { return x; })(x: 1)); }\n",
     "named arguments are not supported in lambdas in v1"),
    ("named arg on a method",
     "struct S { v: int }\nimpl S { fn get(s: S) -> int { return s.v; } }\nfn main() { let s = S { v: 1 }; println(s.get(v: 2)); }\n",
     "named arguments are not supported in methods in v1"),
    ("named arg on extern",
     "extern fn puts(s: str) -> int;\nfn main() { println(puts(s: \"x\")); }\n",
     "named arguments are not supported in extern functions in v1"),
    ("named arg on an enum variant",
     "enum E { Some(int) }\nfn main() { let e = Some(x: 1); println(1); }\n",
     "named arguments are not supported for enum variant 'Some' in v1"),
    ("too many args (positional + named)",
     "fn f(a: int, b: int, c: int) -> int { return a + b + c; }\nfn main() { println(f(1, b: 2, c: 3, a: 4)); }\n",
     "'f' takes 3 argument(s), got 4"),
    ("too many args (positional + named, defaulted)",
     "fn f(a: int, b: int = 5, c: int = 6) -> int { return a + b + c; }\nfn main() { println(f(1, b: 2, c: 3, a: 4)); }\n",
     "takes at least 1 and at most 3 argument(s), got 4"),
    ("wrong-type named value names the parameter",
     "fn f(a: int, b: int) -> int { return a + b; }\nfn main() { println(f(a: \"s\", b: 1)); }\n",
     "argument 'a' of 'f' must be int, got str"),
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
    td = tempfile.mkdtemp(prefix="namedargs105-")

    print("native main program (both compilers)")
    path = write_prog(td, MAIN_PROG, "main.fg")
    emits = {}
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["run", path], ROOT)
        check(f"main run output ({mode})",
              r.returncode == 0 and r.stdout == MAIN_EXPECTED,
              f"rc={r.returncode} out={r.stdout[:80]!r} err={r.stderr.strip()[:100]!r}")
        r = run(FORGE + prefix + ["emit", path], ROOT)
        ok = r.returncode == 0
        check(f"main emit ok ({mode})", ok,
              f"rc={r.returncode} err={r.stderr.strip()[:100]!r}")
        emits[mode] = r.stdout if r.returncode == 0 else ""
    check("main emit byte-identical hosted vs python",
          emits["hosted"] and emits["hosted"] == emits["python"])

    print("native freestanding (both compilers)")
    path = write_prog(td, FREE_PROG, "free.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        out = os.path.join(td, f"free_{mode}")
        r = run(FORGE + prefix + ["build", path, "--freestanding",
                                   "-o", out], ROOT)
        ok = r.returncode == 0
        rc = None
        if ok:
            rr = run([out], td, timeout=30)
            rc = rr.returncode
            ok = rc == 23
        check(f"freestanding build+run exits 23 ({mode})", ok,
              f"build_rc={r.returncode} run_rc={rc} "
              f"err={r.stderr.strip()[:100]!r}")

    print("big32 (python only)")
    path = write_prog(td, BIG32_PROG, "big32.fg")
    out = os.path.join(td, "big32")
    r = run(FORGE + ["--python", "build", path, "--target", "big32",
                     "--freestanding", "-o", out], ROOT)
    check("big32 freestanding builds", r.returncode == 0,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
    hexpath = out + ".hex"
    if os.path.exists(MODEL) and r.returncode == 0 and os.path.exists(hexpath):
        sys.path.insert(0, MODEL_DIR)
        import model as big32_model
        res = big32_model.run(hexpath)
        uart = res["uart"].decode("utf-8", "replace")
        check("big32 model runs to UART OK", uart == "OK",
              f"uart={uart!r}")

    print("wasm (hosted only)")
    path = write_prog(td, WASM_PROG, "wasm.fg")
    out = os.path.join(td, "wasm_out")
    r = run(FORGE + ["build", path, "--target", "wasm", "-o", out],
            ROOT, timeout=180)
    check("wasm build succeeds", r.returncode == 0,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")

    print("rejections (both compilers)")
    for name, prog, needle in ERROR_CASES:
        path = write_prog(td, prog, "err.fg")
        for mode, prefix in (("hosted", []), ("python", ["--python"])):
            r = run(FORGE + prefix + ["check", path], ROOT)
            check(f"{name} rejected ({mode})",
                  r.returncode != 0 and needle in r.stderr,
                  f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")

    print("fmt on the demo")
    demo = os.path.join(ROOT, "examples", "named_args_demo.fg")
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
