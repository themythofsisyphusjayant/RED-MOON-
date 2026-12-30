#!/usr/bin/env python3
"""Mut parameters are true inout (beat-Blood safety3).

`mut xs: [int]` passes the caller's place by address: push
(length and contents), field writes, and rebinding are all
caller-visible, through nested mut calls and field/index/tuple
places. A non-place argument binds to a temporary whose
write-back is discarded. Closures capture by value. Limits:
no `mut self`, no mut on extern/lambda/function values, and a
mut parameter cannot be moved (it is a borrowed place).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]

PROG = """
fn grow(mut xs: [int]) -> int { push(xs, 9); return len(xs); }
fn inner(mut xs: [int]) -> int { push(xs, 8); return len(xs); }
fn outer(mut ys: [int]) -> int { let r: int = inner(ys); push(ys, 7); return r; }
struct Box { n: int; xs: [int]; }
fn growbox(mut b: Box) -> int { b.n = 42; push(b.xs, 7); return len(b.xs); }
fn rebind(mut xs: [int]) -> int { xs = [5, 6, 7, 8]; return len(xs); }
fn rebindbox(mut b: Box) -> int { b = Box { n: 9, xs: [1, 1] }; return b.n; }
fn shadow(mut xs: [int]) -> int { { let mut xs: [int] = [5]; push(xs, 6); println(len(xs)); } push(xs, 9); return len(xs); }
fn gen<T>(mut xs: [T], v: T) -> int { push(xs, v); return len(xs); }
struct Holder { xs: [int]; }
impl Holder { fn add(h: Holder, mut ys: [int]) -> int { push(ys, h.xs[0]); return len(ys); } }
trait Grow { fn add(mut xs: [int]) -> int; }
struct Rect { w: int; }
impl Grow for Rect {
  fn add(r: Rect, mut xs: [int]) -> int { push(xs, r.w); return len(xs); }
}
fn make() -> opaque Grow { return Rect { w: 7 }; }
fn tail(mut xs: [int]) -> int { return grow(xs); }
fn cap(mut xs: [int]) -> int {
  let f = fn() -> int { return len(xs); };
  push(xs, 5);
  return f();
}
fn main() -> int {
  let mut a: [int] = [1, 2];
  println(outer(a)); println(len(a)); println(a[2]); println(a[3]);
  let mut b: Box = Box { n: 1, xs: [5] };
  println(grow(b.xs)); println(len(b.xs));
  let mut m: [[int]] = [[1], [2, 3]];
  println(grow(m[0])); println(len(m[0])); println(m[0][1]);
  let mut boxes: [Box] = [Box { n: 1, xs: [1] }];
  println(growbox(boxes[0])); println(boxes[0].n); println(len(boxes[0].xs));
  let mut t: (int, [int]) = (1, [2]);
  println(grow(t.1)); println(len(t.1));
  println(grow([1, 2, 3]));
  println(rebind(a)); println(len(a)); println(a[0]);
  println(rebindbox(b)); println(b.n); println(len(b.xs));
  let mut c: [int] = [1];
  println(shadow(c)); println(len(c));
  let mut s: [str] = ["x"];
  println(gen(s, "y")); println(len(s)); println(s[1]);
  let mut h: Holder = Holder { xs: [4] };
  let mut d: [int] = [1];
  println(h.add(d)); println(len(d)); println(d[1]);
  let mut e: [int] = [];
  let mut i: int = 0;
  while grow(e) < 3 { i = i + 1; }
  println(len(e)); println(i);
  let mut f: [int] = [1];
  let alias: [int] = f;
  println(grow(f)); println(len(f)); println(len(alias));
  let o: opaque Grow = make();
  let mut g: [int] = [1];
  println(o.add(g)); println(len(g)); println(g[1]);
  println(o.add([1, 2]));
  println(tail(g)); println(len(g));
  println(cap(g)); println(len(g));
  return 0;
}
"""
EXPECTED = (
    "3\n4\n8\n7\n2\n2\n2\n2\n9\n2\n42\n2\n2\n2\n4\n4\n4\n5\n"
    "9\n9\n2\n2\n2\n2\n2\n2\ny\n2\n2\n4\n3\n2\n2\n2\n1\n"
    "2\n2\n7\n3\n3\n3\n3\n4\n"
)

# A length fact must not survive a mut call: after shrink, the
# index is out of bounds and must trap, not read stale memory.
LOOPPROOF_PROG = """
fn shrink(mut xs: [int]) -> int { xs = []; return 0; }
fn main() -> int {
  let mut a: [int] = [1, 2, 3];
  let mut i: int = 0;
  while i < 3 {
    println(shrink(a));
    println(a[i]);
    i = i + 1;
  }
  return 0;
}
"""

CASES = [
    ("mut on extern function",
     ("extern fn ext(mut xs: [int]) -> int;\n"
      "fn main() -> int { return 0; }\n"),
     "mut parameter is not supported on extern function 'ext'"),
    ("mut on lambda",
     ("fn main() -> int {\n"
      "  let f = fn(mut xs: [int]) -> int { return len(xs); };\n"
      "  return 0;\n}\n"),
     "mut parameter is not supported on a lambda"),
    ("mut function used as value",
     ("fn grow(mut xs: [int]) -> int { push(xs, 9); return len(xs); }\n"
      "fn main() -> int { let f = grow; return 0; }\n"),
     "with a mut parameter cannot be used as a value"),
    ("move through mut parameter",
     ("fn f(mut xs: [int]) -> int { let ys = move(xs); return len(ys); }\n"
      "fn main() -> int { let mut a: [int] = [1]; return f(a); }\n"),
     "cannot move mut parameter 'xs'"),
    ("move field of mut parameter",
     ("struct Box { xs: [int]; }\n"
      "fn f(mut b: Box) -> int { let ys = move(b.xs); return len(ys); }\n"
      "fn main() -> int { let mut b: Box = Box { xs: [1] }; return f(b); }\n"),
     "cannot move mut parameter 'b'"),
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
        src = os.path.join(td, "inout.fg")
        with open(src, "w") as f:
            f.write(PROG)
        emits = {}
        for label, prefix in (("hosted", []), ("python", ["--python"])):
            r = run(FORGE + prefix + ["run", src], ROOT)
            if not check(f"inout program runs ({label})",
                         r.returncode == 0 and r.stdout == EXPECTED,
                         repr(r.stdout) + r.stderr.strip()[-200:]):
                failures.append(f"inout program runs ({label})")
            e = run(FORGE + prefix + ["emit", src], ROOT)
            emits[label] = e.stdout
            if not check(f"inout program emits ({label})",
                         e.returncode == 0 and e.stdout != "",
                         e.stderr.strip()[-200:]):
                failures.append(f"inout program emits ({label})")
        if not check("emit byte-identical hosted vs python",
                     emits.get("hosted") == emits.get("python")
                     and emits.get("hosted") != ""):
            failures.append("emit byte-identical")
        # Stdlib provide.fg mut writers (mut [Provider] box):
        # loopproof guards over a mut parameter must spell the
        # inout C name, not the bare variable.
        for name, prog, expected in (
                ("provide mut writers",
                 ('import "provide.fg";\n'
                 "fn main() -> int {\n"
                 "  let mut fs: MemFs = memfs_new();\n"
                 '  fs = memfs_write(fs, "a.txt", "hello");\n'
                 '  println(memfs_read(fs, "a.txt"));\n'
                 "  println(memfs_count(fs));\n"
                 '  let fs2: MemFs = memfs_write(fs, "b.txt", "world");\n'
                 "  println(memfs_count(fs));\n"
                 "  println(memfs_count(fs2));\n"
                 "  return 0;\n}\n"),
                 "hello\n1\n1\n2\n"),
                ("mut array loop guard",
                 ("struct Box { n: int; }\n"
                 "fn sum(mut xs: [Box], lim: int) -> int {\n"
                 "  let mut s: int = 0;\n"
                 "  let mut i: int = 0;\n"
                 "  while i < lim { s = s + xs[i].n; i = i + 1; }\n"
                 "  return s;\n}\n"
                 "fn main() -> int {\n"
                 "  let mut a: [Box] = [Box { n: 1 }, Box { n: 2 },"
                 " Box { n: 3 }];\n"
                 "  println(sum(a, 3));\n"
                 "  return 0;\n}\n"),
                 "6\n")):
            gp = os.path.join(td, "g.fg")
            with open(gp, "w") as f:
                f.write(prog)
            gemits = {}
            for label, prefix in (("hosted", []), ("python", ["--python"])):
                r = run(FORGE + prefix + ["run", gp], td)
                if not check(f"{name} runs ({label})",
                             r.returncode == 0 and r.stdout == expected,
                             repr(r.stdout) + r.stderr.strip()[-200:]):
                    failures.append(f"{name} runs ({label})")
                e = run(FORGE + prefix + ["emit", gp], td)
                gemits[label] = e.stdout
            if not check(f"{name} emit byte-identical",
                         gemits.get("hosted") == gemits.get("python")
                         and gemits.get("hosted") != ""):
                failures.append(f"{name} emit byte-identical")
        lp = os.path.join(td, "lp.fg")
        with open(lp, "w") as f:
            f.write(LOOPPROOF_PROG)
        for label, prefix in (("hosted", []), ("python", ["--python"])):
            r = run(FORGE + prefix + ["run", lp], ROOT)
            if not check(f"length fact invalidated by mut call ({label})",
                         r.returncode != 0,
                         repr(r.stdout) + r.stderr.strip()[-200:]):
                failures.append(f"loopproof invalidation ({label})")
        for name, prog, frag in CASES:
            p = os.path.join(td, "c.fg")
            with open(p, "w") as f:
                f.write(prog)
            for label, prefix in (("hosted", []), ("python", ["--python"])):
                rr = run(FORGE + prefix + ["check", p], ROOT)
                ok = rr.returncode != 0 and frag in (rr.stderr + rr.stdout)
                if not check(f"{name} rejected ({label})", ok,
                             (rr.stderr.strip().splitlines() or [""])[-1]):
                    failures.append(f"{name} rejected ({label})")
    if failures:
        print(f"FAILED: {failures}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
