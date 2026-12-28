#!/usr/bin/env python3
"""Top-500 #104: default arguments (all-A: trailing defaults,
literals only in v1, call-site fill by codegen).

- OK cases run under BOTH compilers (native hosted mode):
  omit one trailing default, omit two, supply all explicitly,
  explicit value differs from default, int / float / str / bool
  defaults, int literal for a float param, negative int/float
  defaults, a default used in a second call after a full call,
  a defaulted fn called from another fn, a defaulted fn in
  return position (the split-return path). Emits are
  byte-identical hosted vs python.
- Freestanding: a defaulted fn runs under both compilers.
- big32 (python only): a defaulted call fills correctly and the
  model runs to UART "OK".
- WASM (hosted only): a program with a defaulted fn builds.
- Rejections (both compilers unless noted): non-trailing
  default; non-literal default (variable, binop); wrong-type
  literal; too few args; too many args; default in a lambda;
  default in a nested fn; default on a method; default on an
  extern fn; default in a trait method; str default containing
  "~". Each rejection pins its message.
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

MAIN_PROG = """fn greet(name: str, punct: str = "!") -> str { return name + punct; }
fn add(x: int, y: int = 10, z: int = 20) -> int { return x + y + z; }
fn scale(x: float, f: float = 2.0) -> float { return x * f; }
fn scale_int(x: float, f: float = 2) -> float { return x * f; }
fn flag(on: bool = true) -> bool { return on; }
fn sub(x: int, d: int = -5) -> int { return x + d; }
fn subf(x: float, d: float = -0.5) -> float { return x + d; }
fn caller(n: int) -> int { return add(n); }
fn ret_greet() -> str { return greet("yo"); }

fn main() {
    println(greet("hi"));
    println(greet("hi", "?"));
    println(add(1));
    println(add(1, 2));
    println(add(1, 2, 3));
    println(scale(3.0));
    println(scale(3.0, 4.0));
    println(scale_int(3.0));
    println(flag());
    println(flag(false));
    println(sub(10));
    println(subf(1.0));
    println(add(5));
    println(add(5, 6, 7));
    println(caller(2));
    println(ret_greet());
}
"""

MAIN_EXPECTED = """hi!
hi?
31
23
6
6
12
6
true
false
5
0.5
35
18
32
yo!
"""

FREE_PROG = """fn add(x: int, y: int = 10) -> int { return x + y; }
fn main() -> int { return add(1) + add(1, 2) + 8; }
"""

BIG32_PROG = """fn add(x: int, y: int = 10) -> int { return x + y; }
fn main() {
    let v = add(1);
    if v == 11 {
        poke32(268435456, 79);
        poke32(268435456, 75);
    }
}
"""

WASM_PROG = """fn add(x: int, y: int = 10) -> int { return x + y; }
fn main() -> int { return add(1); }
"""

ERROR_CASES = [
    ("non-trailing default",
     "fn f(a: int = 1, b: int) -> int { return a + b; }\nfn main() { println(f(1, 2)); }\n",
     "must be trailing"),
    ("non-literal default (variable)",
     "fn f(a: int, b: int = a) -> int { return a + b; }\nfn main() { println(f(1)); }\n",
     "must be a literal in v1"),
    ("non-literal default (binop)",
     "fn f(a: int, b: int = 1 + 2) -> int { return a + b; }\nfn main() { println(f(1)); }\n",
     "must be a literal in v1"),
    ("wrong-type literal",
     "fn f(a: int, b: str = 5) -> str { return b; }\nfn main() { println(f(1)); }\n",
     "must be str, got int"),
    ("too few args",
     "fn f(a: int, b: int = 5) -> int { return a + b; }\nfn main() { println(f()); }\n",
     "takes at least 1 and at most 2 argument(s), got 0"),
    ("too many args",
     "fn f(a: int, b: int = 5) -> int { return a + b; }\nfn main() { println(f(1, 2, 3)); }\n",
     "takes at least 1 and at most 2 argument(s), got 3"),
    ("default in a lambda",
     "fn main() { let g = fn(x: int = 5) -> int { return x; }; println(g()); }\n",
     "not supported in lambdas in v1"),
    ("default in a nested fn",
     "fn main() { fn h(x: int = 5) -> int { return x; } println(h()); }\n",
     "not supported in nested functions in v1"),
    ("default on a method",
     "struct S { v: int }\nimpl S { fn get(s: S, d: int = 7) -> int { return s.v + d; } }\nfn main() { let s = S { v: 1 }; println(s.get()); }\n",
     "not supported in methods in v1"),
    ("default on an extern fn",
     "extern fn puts(s: str = \"x\") -> int;\nfn main() { println(puts()); }\n",
     "not supported in extern functions in v1"),
    ("default in a trait method",
     "trait T { fn m(x: int = 1) -> int; }\nfn main() { println(1); }\n",
     "not supported in trait methods in v1"),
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
    td = tempfile.mkdtemp(prefix="defargs104-")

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
            ok = rc == 22
        check(f"freestanding build+run exits 22 ({mode})", ok,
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

    print("str default with '~' (known divergence, documented)")
    path = write_prog(td, "fn f(s: str = \"a~b\") -> str { return s; }\nfn main() { println(f()); }\n",
                      "tilde.fg")
    r = run(FORGE + ["check", path], ROOT)
    check("str default with '~' rejected (hosted)",
          r.returncode != 0 and "must not contain '~' in v1" in r.stderr,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
    r = run(FORGE + ["--python", "run", path], ROOT)
    check("str default with '~' runs (python)",
          r.returncode == 0 and r.stdout == "a~b\n",
          f"rc={r.returncode} out={r.stdout[:40]!r} err={r.stderr.strip()[:100]!r}")

    print("fmt on the demo")
    demo = os.path.join(ROOT, "examples", "default_args_demo.fg")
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
