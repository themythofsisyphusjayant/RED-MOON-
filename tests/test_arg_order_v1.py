"""Left-to-right argument evaluation (beat-Blood retest 2).

C leaves argument evaluation order unspecified and gcc
evaluates right-to-left, so println(grow(a), len(a), a[2])
read the stale length and trapped on a[2] before grow ran.
Call arguments (user/method/opaque/indirect/fn-value calls
and print/println) are now sequenced into temporaries in
source order when one of them can have an effect or trap;
pure argument lists keep the plain C call.

The stale-fact half: println(shrink(a), a[i]) must trap, not
read out of bounds. Loop-proof hoisted guards now reject an
array passed to a non-pure call in the loop body, and the
contract prover threads facts through subexpressions in
evaluation order, dropping len/field facts after a call.

Pinned on both compilers with exact stdout/stderr: the grow
repro, observable call order, void/method/opaque/indirect
calls, the reverse-order trap (index before grow), and the
shrink traps (same statement, separate statements, loop).

Python test harness (named exception to .fg-default): it must
drive both compiler binaries, like the existing
tests/test_*_v1.py harness files.
Run: python3 tests/test_arg_order_v1.py
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]

PROG = """
fn g() -> int { println(111); return 1; }
fn h() -> int { println(222); return 2; }
fn grow(mut xs: [int]) -> int { push(xs, 9); return len(xs); }
fn shrink(mut xs: [int]) -> int { xs = []; return 0; }
fn show(x: int, y: int, z: int) -> int {
  println(x); println(y); println(z); return 0;
}
fn sink(x: int, y: int) { println(x + y); }
struct Counter { n: int; }
impl Counter {
  fn add(c: Counter, x: int, y: int) -> int {
    return c.n + x + y;
  }
}
trait Adder { fn add2(x: int, y: int) -> int; }
struct Rect { w: int; }
impl Adder for Rect {
  fn add2(r: Rect, x: int, y: int) -> int {
    return r.w + x + y;
  }
}
fn make() -> opaque Adder { return Rect { w: 7 }; }
fn make_fn() -> fn(int, int) -> int {
  return fn(x: int, y: int) -> int { return x * 10 + y; };
}
fn greet(s: str, n: int) -> int {
  println(s); println(n); return n;
}
fn main() -> int {
  let mut a: [int] = [1, 2];
  println(grow(a), len(a), a[2]);
  println(show(grow(a), len(a), a[3]));
  println(g(), h());
  sink(g(), h());
  let c: Counter = Counter { n: 100 };
  println(c.add(g(), h()));
  let o: opaque Adder = make();
  println(o.add2(g(), h()));
  let f = fn(x: int, y: int) -> int { return x * 10 + y; };
  println(f(g(), h()));
  println(make_fn()(g(), h()));
  println(greet("hi" + "!", g()));
  let mut b: [int] = [1, 2, 3];
  println(shrink(b), len(b));
  return 0;
}
"""
EXPECTED = (
    "3 3 9\n"
    "4\n4\n9\n0\n"
    "111\n222\n1 2\n"
    "111\n222\n3\n"
    "111\n222\n103\n"
    "111\n222\n10\n"
    "111\n222\n12\n"
    "111\n222\n12\n"
    "111\nhi!\n1\n1\n"
    "0 0\n"
)

# (name, program, expected stdout, expected stderr fragment)
TRAPS = [
    ("index before grow traps first",
     ("fn grow(mut xs: [int]) -> int {\n"
      "  push(xs, 9); println(777); return len(xs);\n"
      "}\n"
      "fn main() -> int {\n"
      "  let mut a: [int] = [1, 2];\n"
      "  println(a[2], grow(a));\n"
      "  return 0;\n"
      "}\n"),
     "",
     "array index out of bounds (index 2, len 2)"),
    ("shrink in same println traps",
     ("fn shrink(mut xs: [int]) -> int { xs = []; return 0; }\n"
      "fn main() -> int {\n"
      "  let mut a: [int] = [1, 2, 3];\n"
      "  let i: int = 0;\n"
      "  if i < 3 {\n"
      "    println(shrink(a), a[i]);\n"
      "  }\n"
      "  return 0;\n"
      "}\n"),
     "",
     "array index out of bounds (index 0, len 0)"),
    ("shrink in loop same statement traps",
     ("fn shrink(mut xs: [int]) -> int { xs = []; return 0; }\n"
      "fn main() -> int {\n"
      "  let mut a: [int] = [1, 2, 3];\n"
      "  let mut i: int = 0;\n"
      "  while i < 3 {\n"
      "    println(shrink(a), a[i]);\n"
      "    i = i + 1;\n"
      "  }\n"
      "  return 0;\n"
      "}\n"),
     "",
     "array index out of bounds (index 0, len 0)"),
    ("shrink in loop separate statement traps",
     ("fn shrink(mut xs: [int]) -> int { xs = []; return 0; }\n"
      "fn main() -> int {\n"
      "  let mut a: [int] = [1, 2, 3];\n"
      "  let mut i: int = 0;\n"
      "  while i < 3 {\n"
      "    println(shrink(a));\n"
      "    println(a[i]);\n"
      "    i = i + 1;\n"
      "  }\n"
      "  return 0;\n"
      "}\n"),
     "0\n",
     "array index out of bounds (index 0, len 0)"),
]


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True,
                          text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    with tempfile.TemporaryDirectory() as td:
        src = os.path.join(td, "arg_order.fg")
        with open(src, "w") as fh:
            fh.write(PROG)
        emits = {}
        for label, prefix in (("hosted", []),
                              ("python", ["--python"])):
            r = run(FORGE + prefix + ["run", src], ROOT)
            if not check(f"arg order runs ({label})",
                         r.returncode == 0
                         and r.stdout == EXPECTED,
                         repr(r.stdout)
                         + r.stderr.strip()[-200:]):
                failures.append(f"arg order runs ({label})")
            e = run(FORGE + prefix + ["emit", src], ROOT)
            emits[label] = e.stdout
            if not check(f"arg order emits ({label})",
                         e.returncode == 0 and e.stdout != "",
                         e.stderr.strip()[-200:]):
                failures.append(f"arg order emits ({label})")
        if not check("emit byte-identical hosted vs python",
                     emits.get("hosted") == emits.get("python")
                     and emits.get("hosted") != ""):
            failures.append("emit byte-identical")
        if not check("sequencing temps emitted",
                     "__forge_seq" in emits.get("python", "")):
            failures.append("sequencing temps emitted")
        for name, prog, out, frag in TRAPS:
            p = os.path.join(td, "trap.fg")
            with open(p, "w") as fh:
                fh.write(prog)
            for label, prefix in (("hosted", []),
                                  ("python", ["--python"])):
                r = run(FORGE + prefix + ["run", p], ROOT)
                if not check(f"{name} ({label})",
                             r.returncode == 1
                             and r.stdout == out
                             and frag in r.stderr,
                             f"rc={r.returncode} "
                             + repr(r.stdout)
                             + r.stderr.strip()[-200:]):
                    failures.append(f"{name} ({label})")
    if failures:
        print(f"FAIL: {len(failures)} failure(s): {failures}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
