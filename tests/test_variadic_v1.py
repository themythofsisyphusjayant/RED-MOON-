#!/usr/bin/env python3
"""Top-500 #106: variadic functions (all-A: Go-style typed
trailing `...T`, e.g. `fn sum(nums: ...int) -> int`; exactly
ONE variadic parameter and it MUST be last; inside the body
the pack IS an ordinary `[T]` array; caller passes 0..n
values each type-checked individually; checker resolves the
pack to ONE array-literal argument before emission; emitted
C never sees `...`, no C va_list; top-level `fn` only in v1).

- OK cases run under BOTH compilers (native hosted mode):
  zero/one/many extra args; pack as array (len/index/iterate/
  push); fixed+pack; pack of strings; pack of floats; pack of
  a struct type; generic variadic (`first<T>`); variadic fn called from another fn;
  defaults+variadic (F4); named fixed args of a variadic fn
  with an empty pack; variadic call in return position
  (split-return path). Emits are byte-identical hosted vs
  python.
- Freestanding: a variadic program is REJECTED exactly like a plain
  `[int]`-param program — the pack IS an ordinary heap-backed array
  and freestanding v1 has no heap allocator (control program with a
  plain `[int]` param fails with the identical message, both
  compilers). Same for big32 (python only).
- WASM (hosted only): a program with a variadic call builds.
- Rejections (both compilers unless noted): wrong element type
  (position-named); too few fixed args; variadic not last; two
  variadic params; default on a variadic param; variadic param
  supplied by name; positional after named with a pack; array
  passed as a pack; variadic in a lambda / method / extern fn;
  generic variadic with an empty call (unbound type parameter).
  Each rejection pins its message.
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

MAIN_PROG = """fn sum(nums: ...int) -> int {
    let mut total = 0;
    let mut i = 0;
    while i < len(nums) {
        total = total + nums[i];
        i = i + 1;
    }
    return total;
}
fn count_strs(parts: ...str) -> int { return len(parts); }
fn sum_f(nums: ...float) -> float {
    let mut total = 0.0;
    let mut i = 0;
    while i < len(nums) {
        total = total + nums[i];
        i = i + 1;
    }
    return total;
}
fn log_msg(level: str, parts: ...str) -> str {
    let mut out = level;
    let mut i = 0;
    while i < len(parts) {
        out = out + "|" + parts[i];
        i = i + 1;
    }
    return out;
}
fn first<T>(xs: ...T) -> T { return xs[0]; }
fn with_default(a: int = 1, rest: ...int) -> int {
    let mut total = a;
    let mut i = 0;
    while i < len(rest) {
        total = total + rest[i];
        i = i + 1;
    }
    return total;
}
struct Pt { x: int, y: int }
fn sum_pts(pts: ...Pt) -> int {
    let mut total = 0;
    let mut i = 0;
    while i < len(pts) {
        total = total + pts[i].x + pts[i].y;
        i = i + 1;
    }
    return total;
}
fn grow(nums: ...int) -> int {
    push(nums, 99);
    return len(nums);
}
fn caller(n: int) -> int { return sum(n, n + 1, n + 2); }
fn ret_sum() -> int { return sum(4, 5, 6); }

fn main() {
    println(sum());
    println(sum(1));
    println(sum(1, 2, 3));
    println(count_strs());
    println(count_strs("a"));
    println(count_strs("a", "b", "c"));
    println(sum_f(1.5, 2.5));
    println(log_msg("info"));
    println(log_msg("info", "boot", "ok"));
    println(log_msg(level: "err"));
    println(first(7, 8));
    println(first("a", "b"));
    println(with_default());
    println(with_default(2));
    println(with_default(2, 3, 4));
    println(with_default(a: 5));
    println(sum_pts());
    println(sum_pts(Pt { x: 1, y: 2 }, Pt { x: 3, y: 4 }));
    println(grow(1, 2));
    println(caller(10));
    println(ret_sum());
}
"""

MAIN_EXPECTED = """0
1
6
0
1
3
4
info
info|boot|ok
err
7
a
1
2
9
5
0
10
3
33
15
"""

FREE_PROG = """fn sum(nums: ...int) -> int {
    let mut total = 0;
    let mut i = 0;
    while i < len(nums) {
        total = total + nums[i];
        i = i + 1;
    }
    return total;
}
fn main() -> int { return sum(10, 10, 3); }
"""

FREE_CONTROL = """fn f(xs: [int]) -> int { return xs[0]; }
fn main() -> int { return f([1, 2]); }
"""

BIG32_PROG = """fn sum(nums: ...int) -> int {
    let mut total = 0;
    let mut i = 0;
    while i < len(nums) {
        total = total + nums[i];
        i = i + 1;
    }
    return total;
}
fn main() {
    let v = sum(1, 2, 3);
    if v == 6 {
        poke32(268435456, 79);
        poke32(268435456, 75);
    }
}
"""

WASM_PROG = """fn sum(nums: ...int) -> int {
    let mut total = 0;
    let mut i = 0;
    while i < len(nums) {
        total = total + nums[i];
        i = i + 1;
    }
    return total;
}
fn main() -> int { return sum(1, 2, 3); }
"""

ERROR_CASES = [
    ("wrong element type (position-named)",
     "fn sum(nums: ...int) -> int { return 0; }\nfn main() { println(sum(1, \"s\")); }\n",
     "argument 2 of 'sum' has type str, expected int"),
    ("too few fixed args",
     "fn f(a: int, b: int, rest: ...int) -> int { return a + b; }\nfn main() { println(f(1)); }\n",
     "takes at least 2 argument(s), got 1"),
    ("variadic not last",
     "fn f(a: ...int, b: int) -> int { return 0; }\nfn main() { println(1); }\n",
     "variadic parameter must be the last parameter"),
    ("two variadic params",
     "fn f(a: ...int, b: ...str) -> int { return 0; }\nfn main() { println(1); }\n",
     "only one variadic parameter is allowed"),
    ("default on a variadic param",
     "fn f(a: ...int = 1) -> int { return 0; }\nfn main() { println(1); }\n",
     "variadic parameter 'a' cannot have a default argument"),
    ("variadic param supplied by name",
     "fn sum(nums: ...int) -> int { return 0; }\nfn main() { println(sum(nums: 1)); }\n",
     "cannot supply variadic parameter 'nums' by name in v1"),
    ("positional after named with a pack",
     "fn log_msg(level: str, parts: ...str) -> str { return level; }\nfn main() { println(log_msg(level: \"x\", \"y\")); }\n",
     "positional argument after named arguments"),
    ("array passed as a pack",
     "fn sum(nums: ...int) -> int { return 0; }\nfn main() { let a = [1, 2]; println(sum(a)); }\n",
     "cannot pass an array as a variadic pack in v1"),
    ("variadic in a lambda",
     "fn main() { let g = fn(nums: ...int) -> int { return 0; }; println(1); }\n",
     "variadic parameters are not supported in lambdas in v1"),
    ("variadic in a method",
     "struct S { v: int }\nimpl S { fn get(s: S, xs: ...int) -> int { return s.v; } }\nfn main() { println(1); }\n",
     "variadic parameters are not supported in methods in v1"),
    ("variadic in an extern fn",
     "extern fn f(xs: ...int) -> int;\nfn main() { println(1); }\n",
     "variadic parameters are not supported in extern functions in v1"),
    ("generic variadic, empty call (unbound T)",
     "fn first<T>(xs: ...T) -> T { return xs[0]; }\nfn main() { println(first()); }\n",
     "could not infer type parameter(s) T for 'first'"),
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
    td = tempfile.mkdtemp(prefix="variadic106-")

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
    # Variadic packs are ordinary heap-backed arrays, and
    # freestanding v1 has no heap: the variadic program must fail
    # with the same heap-backed message as a plain [int]-param
    # control program (identical treatment, both compilers).
    path = write_prog(td, FREE_PROG, "free.fg")
    control = write_prog(td, FREE_CONTROL, "free_control.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        out = os.path.join(td, f"free_{mode}")
        r = run(FORGE + prefix + ["build", path, "--freestanding",
                                   "-o", out], ROOT)
        check(f"freestanding variadic rejected as heap-backed ({mode})",
              r.returncode != 0
              and "has heap-backed type '[int]' (not in freestanding v1" in r.stderr,
              f"build_rc={r.returncode} "
              f"err={r.stderr.strip()[:100]!r}")
        r = run(FORGE + prefix + ["build", control, "--freestanding",
                                   "-o", out], ROOT)
        check(f"freestanding plain-array control rejected identically ({mode})",
              r.returncode != 0
              and "has heap-backed type '[int]' (not in freestanding v1" in r.stderr,
              f"build_rc={r.returncode} "
              f"err={r.stderr.strip()[:100]!r}")

    print("big32 (python only)")
    path = write_prog(td, BIG32_PROG, "big32.fg")
    out = os.path.join(td, "big32")
    r = run(FORGE + ["--python", "build", path, "--target", "big32",
                     "--freestanding", "-o", out], ROOT)
    check("big32 variadic rejected as heap-backed",
          r.returncode != 0
          and "has heap-backed type '[int]' (not in freestanding v1" in r.stderr,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")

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
    demo = os.path.join(ROOT, "examples", "variadic_demo.fg")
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
