"""Perf slice: inline push fast path, split arena, parse_int,
small-string cache (tests/test_perf3_push_split_v1.py).

Profile first (30 Dec 2026, frozen battery programs): the sieve
paid a non-inlined forge_int_push call per element (5M calls);
the analyzer paid one malloc per split piece (30k for 10k CSV
lines), strtoll per row, and a malloc/free pair for every small
string copy. Fixes, all in the C runtime (the named exception
to .fg-default new code) plus the struct-push generator in both
compilers:

- push: inline fast-path wrapper (spare capacity + unshared
  buffer appends in the caller); COW detach, geometric growth
  and the [int] weak-table sync stay in the slow path. The
  shared-with-spare-capacity case below pins that the fast
  path still detaches.
- split: one arena allocation for every piece of a call plus
  an exact-size result array; pieces keep owned-string
  semantics (free in any order, set/push/join/append-copy all
  behave as before, last free wipes and releases the arena).
- parse_int: hand loop, strtoll-identical semantics (leading
  whitespace, sign, trailing junk rejects, overflow clamps).
- small strings: bounded main-thread freelist by size class;
  spawned tasks keep plain malloc/free.

Runs through the Python compiler (--python): the hosted binary
embeds the runtime header at build time, so hosted parity for
this slice lands with the hosted rebuild (mirror sources in
examples/selfhost_*.fg are updated in the same change).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

OK_CASES = [
    ("push growth sum",
     ("fn main() -> int {\n"
      "  let mut xs: [int] = [];\n"
      "  let mut i: int = 0;\n"
      "  while i < 100000 { push(xs, i); i = i + 1; }\n"
      "  let mut s: int = 0;\n"
      "  i = 0;\n"
      "  while i < len(xs) { s = s + xs[i]; i = i + 1; }\n"
      "  println(len(xs));\n  println(s);\n  return 0;\n}\n"),
     "100000\n4999950000\n"),
    ("push shared with spare capacity detaches",
     ("fn main() -> int {\n"
      "  let mut a: [int] = [1, 2];\n"
      "  reserve(a, 64);\n"
      "  let b: [int] = a;\n"
      "  push(a, 3);\n"
      "  println(len(a));\n  println(len(b));\n"
      "  println(a[2]);\n  println(b[1]);\n  return 0;\n}\n"),
     "3\n2\n3\n2\n"),
    ("push str shared detaches, weak sync after push",
     ("fn main() -> int {\n"
      "  let mut ws: [str] = [\"a\"];\n"
      "  reserve(ws, 8);\n"
      "  let vs: [str] = ws;\n"
      "  push(ws, \"b\");\n"
      "  println(len(ws));\n  println(len(vs));\n  println(ws[1]);\n"
      "  let mut a: [int] = [7, 8];\n"
      "  reserve(a, 16);\n"
      "  let w: int = weak_new(a);\n"
      "  push(a, 9);\n"
      "  let up = weak_upgrade(w);\n"
      "  println(up.0);\n  println(len(up.1));\n  println(up.1[2]);\n"
      "  return 0;\n}\n"),
     "2\n1\nb\ntrue\n3\n9\n"),
    ("struct push growth and shared detach",
     ("struct Pt { x: int; name: str; }\n"
      "fn main() -> int {\n"
      "  let mut pts: [Pt] = [];\n"
      "  let mut i: int = 0;\n"
      "  while i < 1000 { push(pts, Pt { x: i, name: \"p\" });"
      " i = i + 1; }\n"
      "  println(len(pts));\n  println(pts[999].x);\n"
      "  println(pts[0].name);\n"
      "  let qs: [Pt] = pts;\n"
      "  push(pts, Pt { x: 5, name: \"q\" });\n"
      "  println(len(pts));\n  println(len(qs));\n"
      "  return 0;\n}\n"),
     "1000\n999\np\n1001\n1000\n"),
    ("split shapes",
     ("fn main() -> int {\n"
      "  let a: [str] = split(\"x,y,,z,\", \",\");\n"
      "  println(len(a));\n  println(a[0]);\n  println(len(a[2]));\n"
      "  println(a[3]);\n  println(len(a[4]));\n"
      "  let b: [str] = split(\"\", \",\");\n"
      "  println(len(b));\n  println(len(b[0]));\n"
      "  let c: [str] = split(\"a::b::c\", \"::\");\n"
      "  println(len(c));\n  println(c[1]);\n"
      "  let d: [str] = split(\"noseparator\", \",\");\n"
      "  println(len(d));\n  println(d[0]);\n"
      "  let e: [str] = split(\"keep\", \"\");\n"
      "  println(len(e));\n  println(e[0]);\n"
      "  return 0;\n}\n"),
     "5\nx\n0\nz\n0\n1\n0\n3\nb\n1\nnoseparator\n1\nkeep\n"),
    ("split arena set push join append-copy",
     ("fn main() -> int {\n"
      "  let mut parts: [str] = split(\"alpha,beta,gamma\", \",\");\n"
      "  parts[1] = \"B\";\n"
      "  push(parts, \"delta\");\n"
      "  println(join(parts, \"-\"));\n"
      "  let mut p: str = parts[0];\n"
      "  p = p + \"!\";\n  println(p);\n  println(len(p));\n"
      "  println(parts[0]);\n"
      "  let mut big: str = \"\";\n"
      "  let mut i: int = 0;\n"
      "  while i < 500 { big = big + \"x,y,\"; i = i + 1; }\n"
      "  let many: [str] = split(big, \",\");\n"
      "  println(len(many));\n  println(many[999]);\n"
      "  return 0;\n}\n"),
     "alpha-B-gamma-delta\nalpha!\n6\nalpha\n1001\ny\n"),
    ("parse_int strtoll semantics",
     ("fn main() -> int {\n"
      "  println(parse_int(\"42\"));\n"
      "  println(parse_int(\"  +42\"));\n"
      "  println(parse_int(\"-0\"));\n"
      "  println(parse_int(\"9223372036854775807\"));\n"
      "  println(parse_int(\"9223372036854775808\"));\n"
      "  println(parse_int(\"-9223372036854775808\"));\n"
      "  println(parse_int(\"-99999999999999999999\"));\n"
      "  println(parse_int(\"0007\"));\n"
      "  return 0;\n}\n"),
     ("42\n42\n0\n9223372036854775807\n9223372036854775807\n"
      "-9223372036854775808\n-9223372036854775808\n7\n")),
    ("small string churn across cache classes",
     ("fn main() -> int {\n"
      "  let mut total: int = 0;\n"
      "  let mut i: int = 0;\n"
      "  while i < 20000 {\n"
      "    let mut s: str = \"abcdefgh\";\n"
      "    s = s + \"ijklmnop\";\n"
      "    let t: str = substr(s, 4, 8);\n"
      "    total = total + len(s) + len(t) + char_at(t, 0);\n"
      "    i = i + 1;\n"
      "  }\n"
      "  println(total);\n"
      "  let mut g: str = \"ab\";\n"
      "  i = 0;\n"
      "  while i < 10 { g = g + g; i = i + 1; }\n"
      "  println(len(g));\n  println(char_at(g, 2047));\n"
      "  return 0;\n}\n"),
     "2500000\n2048\n98\n"),
]

TRAP_CASES = [
    ("parse_int trailing junk",
     ("fn main() -> int {\n  println(parse_int(\"12x\"));\n"
      "  return 0;\n}\n"),
     "parse_int: not an integer"),
    ("parse_int trailing space",
     ("fn main() -> int {\n  println(parse_int(\"12 \"));\n"
      "  return 0;\n}\n"),
     "parse_int: not an integer"),
    ("parse_int sign only",
     ("fn main() -> int {\n  println(parse_int(\"+\"));\n"
      "  return 0;\n}\n"),
     "parse_int: not an integer"),
    ("split piece index out of bounds",
     ("fn main() -> int {\n"
      "  let parts: [str] = split(\"a,b\", \",\");\n"
      "  println(parts[5]);\n  return 0;\n}\n"),
     "array index out of bounds (index 5, len 2)"),
]

EMIT_FRAGS = [
    "static void FN##_push_slow(ST *a, CT v)",
    "static FORGE_ALWAYS_INLINE void FN##_push(ST *a, CT v)",
    "FORGE_STR_ARENA_MAGIC",
    "forge_parse_int_impl",
    "forge_str_cache_class",
    "static void forge_Pt_push_slow(",
    "static FORGE_ALWAYS_INLINE void forge_Pt_push(",
]

EMIT_PROG = (
    "struct Pt { x: int; name: str; }\n"
    "fn main() -> int {\n"
    "  let mut xs: [int] = [];\n"
    "  push(xs, 1);\n"
    "  let mut pts: [Pt] = [];\n"
    "  push(pts, Pt { x: 1, name: \"p\" });\n"
    "  let parts: [str] = split(\"a,b\", \",\");\n"
    "  println(parse_int(\"3\") + xs[0] + pts[0].x + len(parts));\n"
    "  return 0;\n}\n"
)
EMIT_OUT = "7\n"


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True,
                          text=True, check=False)


def forge(*args):
    return run([sys.executable, os.path.join(ROOT, "forge.py"),
                "--python", *args], ROOT)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    with tempfile.TemporaryDirectory() as td:
        def prog_file(src):
            p = os.path.join(td, "c.fg")
            with open(p, "w") as f:
                f.write(src)
            return p

        for name, prog, want in OK_CASES:
            rr = forge("run", prog_file(prog))
            ok = rr.returncode == 0 and rr.stdout == want
            if not check(name, ok,
                         repr(rr.stdout) + (rr.stderr.strip()
                                             .splitlines() or [""])[-1]):
                failures.append(name)
        for name, prog, frag in TRAP_CASES:
            rr = forge("run", prog_file(prog))
            ok = rr.returncode == 1 and frag in rr.stderr
            if not check(name + " traps exit 1", ok,
                         f"rc={rr.returncode} {rr.stderr.strip()}"):
                failures.append(name)
        # reserve() is a statement builtin in both compilers:
        # value position stays rejected, and the hosted
        # ExprStmt dispatch (kind 24) must route it to
        # check_stmt_builtin like push() -- it was missing
        # there, so the hosted checker rejected the statement
        # form the OK cases above use (binary rebuild carries
        # the source fix to the hosted compiler).
        rr = forge("check", prog_file(
            "fn main() -> int {\n"
            "  let mut a: [int] = [1, 2];\n"
            "  let x: int = reserve(a, 64);\n"
            "  return x;\n}\n"))
        ok = (rr.returncode == 1 and "'reserve' can only be "
              "used as a statement" in rr.stderr)
        if not check("reserve as value rejected", ok,
                     f"rc={rr.returncode} {rr.stderr.strip()}"):
            failures.append("reserve as value")
        with open(os.path.join(ROOT, "examples",
                               "selfhost_check.fg")) as f:
            hosted = f.read()
        start = hosted.find("if n.kind == 24")
        seg = hosted[start:hosted.find(
            "check_stmt_builtin(c, e0)", start)]
        if not check("hosted ExprStmt dispatch has reserve",
                     start >= 0
                     and 'e0.name == "reserve"' in seg,
                     "missing from kind-24 dispatch"):
            failures.append("hosted reserve dispatch")
        rr = forge("emit", prog_file(EMIT_PROG))
        if not check("emit runs", rr.returncode == 0, rr.stderr.strip()):
            failures.append("emit")
        else:
            for frag in EMIT_FRAGS:
                if not check(f"emitted C has {frag[:44]}",
                             frag in rr.stdout, "missing"):
                    failures.append(f"emit: {frag[:44]}")
            c_path = os.path.join(td, "probe.c")
            with open(c_path, "w") as f:
                f.write(rr.stdout)
            exe = os.path.join(td, "probe")
            cc = run(["cc", "-O1", "-g", "-fsanitize=address",
                      "-o", exe, c_path, "-lm", "-lpthread",
                      "-lssl", "-lcrypto"], td)
            if not check("ASan probe builds", cc.returncode == 0,
                         cc.stderr.strip()[-400:]):
                failures.append("asan build")
            else:
                env = dict(os.environ,
                           ASAN_OPTIONS="detect_leaks=1:use_sigaltstack=0")
                pr = subprocess.run([exe], capture_output=True,
                                    text=True, env=env, check=False)
                ok = pr.returncode == 0 and pr.stdout == EMIT_OUT
                if not check("ASan probe runs clean", ok,
                             f"rc={pr.returncode} {pr.stderr.strip()[-400:]}"):
                    failures.append("asan run")
    if failures:
        print(f"FAIL: {len(failures)} failure(s): {failures}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
