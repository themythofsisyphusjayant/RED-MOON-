"""Perf slice: interned 1-char strings, array ref-cell freelist,
str_compare 1-byte-literal inline (tests/test_perf4_intern_refcmp_v1.py).

Profile first (31 Dec 2026, frozen battery programs on fresh
main): the analyzer validation loop paid, per CSV digit, a
1-char string alloc/free/memset triple (s[i]) plus two strcmp
PLT calls (str_compare(c, "0") / str_compare(c, "9")); every
split() result also paid a malloc/free pair for its 8-byte
array refcount cell. Fixes, all in the C runtime (the named
exception to .fg-default new code) plus the str_compare
lowering in both compilers:

- s[i] returns a shared immortal interned char (256-entry
  table, normal owned-string header): free is a no-op,
  self-append detaches first like a split-arena piece.
  Strings are immutable in the language, so sharing is
  unobservable from Qasida code; extern FFI must treat a
  1-char string as read-only, as with a literal.
- array ref cells recycle through a bounded main-thread
  freelist (wiped on free; tasks keep plain malloc/free).
  A cell is only cached at refcount 0, after weak entries
  naming it are nulled, so reuse cannot alias a live array.
- str_compare against a 1-byte literal lowers to
  forge_str_cmp_char: the answer is decided by the first
  two bytes, byte-difference semantics identical to strcmp
  (empty string included; a NUL/non-ASCII literal stays on
  the strcmp path in both compilers).
- split() reuses its measured length in the fill pass
  instead of a second strlen.

Runs through the Python compiler (--python): the hosted
binary embeds the runtime header at build time, so hosted
parity for this slice lands with the hosted rebuild (mirror
sources in examples/selfhost_*.fg are updated in the same
change).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

OK_CASES = [
    ("interned char value/len/concat",
     ("fn main() -> int {\n"
      "  let s: str = \"xyz\";\n"
      "  println(s[1]);\n  println(len(s[1]));\n"
      "  println(s[0] + s[2]);\n  return 0;\n}\n"),
     "y\n1\nxz\n"),
    ("interned char self-append detaches",
     ("fn main() -> int {\n"
      "  let s: str = \"xyz\";\n"
      "  let mut c: str = s[1];\n"
      "  c = c + \"!\";\n  println(c);\n"
      "  let mut d: str = s[0];\n"
      "  d = d + d;\n  println(d);\n"
      "  println(s[1]);\n  return 0;\n}\n"),
     "y!\nxx\ny\n"),
    ("interned chars in array/struct survive frees",
     ("struct Box { ch: str; }\n"
      "fn main() -> int {\n"
      "  let s: str = \"abc\";\n"
      "  let mut xs: [str] = [];\n"
      "  push(xs, s[0]);\n  push(xs, s[1]);\n  push(xs, s[2]);\n"
      "  let b: Box = Box { ch: s[2] };\n"
      "  println(xs[0] + xs[1] + xs[2] + b.ch);\n"
      "  println(s[0]);\n  return 0;\n}\n"),
     "abcc\na\n"),
    ("str_compare 1-byte literal signs",
     ("fn sign(n: int) -> int {\n"
      "  if n < 0 { return -1; }\n"
      "  if n > 0 { return 1; }\n  return 0;\n}\n"
      "fn main() -> int {\n"
      "  let e: str = \"\";\n  let z: str = \"0\";\n"
      "  let zz: str = \"00\";\n  let za: str = \"0a\";\n"
      "  println(sign(str_compare(e, \"0\")));\n"
      "  println(str_compare(z, \"0\"));\n"
      "  println(sign(str_compare(zz, \"0\")));\n"
      "  println(sign(str_compare(za, \"0\")));\n"
      "  println(sign(str_compare(\"/\", \"0\")));\n"
      "  println(sign(str_compare(\":\", \"0\")));\n"
      "  println(sign(str_compare(\"0\", e)));\n"
      "  println(sign(str_compare(\"0\", zz)));\n"
      "  println(sign(str_compare(\"hello\", \"h\")));\n"
      "  println(sign(str_compare(\"h\", \"hello\")));\n"
      "  return 0;\n}\n"),
     "-1\n0\n1\n1\n-1\n1\n1\n-1\n1\n-1\n"),
    ("str_compare fresh arg freed once",
     ("fn main() -> int {\n"
      "  let mut i: int = 0;\n  let mut total: int = 0;\n"
      "  while i < 10000 {\n"
      "    if str_compare(split(\"k,7\", \",\")[0], \"k\") == 0 {\n"
      "      total = total + 1;\n    }\n"
      "    if str_compare(\"k\", split(\"k,7\", \",\")[0]) == 0 {\n"
      "      total = total + 1;\n    }\n"
      "    i = i + 1;\n  }\n"
      "  println(total);\n  return 0;\n}\n"),
     "20000\n"),
    ("split/push/ref-cell churn stays correct",
     ("fn main() -> int {\n"
      "  let mut i: int = 0;\n  let mut total: int = 0;\n"
      "  while i < 50000 {\n"
      "    let parts: [str] = split(\"alpha,12345\", \",\");\n"
      "    total = total + len(parts[0]) + parse_int(parts[1]);\n"
      "    let mut xs: [int] = [i];\n"
      "    push(xs, i + 1);\n"
      "    total = total + xs[1] - xs[0];\n"
      "    i = i + 1;\n  }\n"
      "  println(total);\n  return 0;\n}\n"),
     "617550000\n"),
    ("shared array still detaches after ref reuse",
     ("fn main() -> int {\n"
      "  let mut i: int = 0;\n"
      "  while i < 1000 {\n"
      "    let tmp: [int] = [i, i + 1];\n"
      "    i = i + tmp[1] - tmp[0];\n  }\n"
      "  let mut a: [int] = [1, 2, 3, 4, 5, 6, 7, 8];\n"
      "  let b: [int] = a;\n"
      "  push(a, 9);\n"
      "  println(len(a));\n  println(len(b));\n"
      "  println(a[8]);\n  println(b[7]);\n  return 0;\n}\n"),
     "9\n8\n9\n8\n"),
]

TRAP_CASES = [
    ("string index out of bounds",
     ("fn main() -> int {\n"
      "  let s: str = \"abc\";\n"
      "  println(s[5]);\n  return 0;\n}\n"),
     "string index out of bounds (index 5, len 3)"),
    ("string negative index",
     ("fn main() -> int {\n"
      "  let s: str = \"abc\";\n"
      "  let i: int = 0 - 1;\n"
      "  println(s[i]);\n  return 0;\n}\n"),
     "string index out of bounds (index -1, len 3)"),
]

EMIT_FRAGS = [
    "FORGE_STR_INTERN_MAGIC",
    "forge_intern_chars[256]",
    "forge_arr_ref_free",
    "forge_ref_cache[256]",
    "forge_str_cmp_char(c, \"0\"[0])",
]

EMIT_PROG = (
    "fn main() -> int {\n"
    "  let s: str = \"a1\";\n"
    "  let c: str = s[1];\n"
    "  let parts: [str] = split(\"x,y\", \",\");\n"
    "  if str_compare(c, \"0\") >= 0 {\n"
    "    println(len(parts) + len(c));\n  }\n"
    "  return 0;\n}\n"
)
EMIT_OUT = "3\n"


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
        print(f"FAILURES: {failures}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
