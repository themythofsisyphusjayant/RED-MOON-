"""Hardware slice: fill/reserve/char_at + geometric string append
(tests/test_hw_string_fill_v1.py).

Owned strings carry a hidden [magic][len][cap] header before the
bytes (char* surface unchanged): len(s) is O(1) for owned values,
self-append grows geometrically, and char_at(s, i) reads a byte
with zero allocation. Foreign values (literals, extern results)
keep the strlen variants -- they have no header to read.
fill(n, v) builds a scalar array in one allocation; reserve(xs, n)
pre-sizes capacity without changing len.

Runs through the Python compiler (--python): the hosted binary
embeds the runtime header at build time, so hosted parity for
this slice lands with the next hosted rebuild (the mirror source
in examples/selfhost_*.fg is updated in the same change).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

OK_CASES = [
    ("fill bool sieve table",
     ("fn main() -> int {\n"
     "  let mut c: [bool] = fill(10, false);\n"
     "  c[3] = true;\n"
     "  println(len(c));\n  println(c[3]);\n  println(c[4]);\n"
     "  return 0;\n}\n"),
     "10\ntrue\nfalse\n"),
    ("fill int and float",
     ("fn main() -> int {\n"
     "  let ys: [int] = fill(4, 7);\n"
     "  let fs: [float] = fill(2, 1.5);\n"
     "  let zs: [int] = fill(0, 9);\n"
     "  println(ys[0] + ys[3]);\n  println(fs[1]);\n"
     "  println(len(zs));\n  return 0;\n}\n"),
     "14\n1.5\n0\n"),
    ("fill then push past capacity",
     ("fn main() -> int {\n"
     "  let mut ys: [int] = fill(2, 1);\n"
     "  push(ys, 5);\n  println(len(ys));\n  println(ys[2]);\n"
     "  return 0;\n}\n"),
     "3\n5\n"),
    ("reserve then push",
     ("fn main() -> int {\n"
     "  let mut xs: [int] = [];\n"
     "  reserve(xs, 100);\n"
     "  println(len(xs));\n"
     "  push(xs, 42);\n  println(xs[0]);\n  println(len(xs));\n"
     "  return 0;\n}\n"),
     "0\n42\n1\n"),
    ("reserve shared array detaches",
     ("fn main() -> int {\n"
     "  let mut a: [int] = [1, 2];\n"
     "  let b: [int] = a;\n"
     "  reserve(a, 64);\n"
     "  push(a, 3);\n"
     "  println(len(a));\n  println(len(b));\n  println(b[1]);\n"
     "  return 0;\n}\n"),
     "3\n2\n2\n"),
    ("reserve str array and field",
     ("struct Bag { vals: [int]; }\n"
     "fn main() -> int {\n"
     "  let mut ws: [str] = [\"a\"];\n"
     "  reserve(ws, 8);\n  push(ws, \"b\");\n  println(ws[1]);\n"
     "  let mut bag: Bag = Bag { vals: [1] };\n"
     "  reserve(bag.vals, 16);\n  push(bag.vals, 2);\n"
     "  println(bag.vals[1]);\n  return 0;\n}\n"),
     "b\n2\n"),
    ("char_at owned and literal",
     ("fn main() -> int {\n"
     "  let s: str = \"hello\";\n"
     "  println(char_at(s, 0));\n  println(char_at(s, 4));\n"
     "  println(char_at(\"literal\", 1));\n"
     "  println(len(s));\n  println(len(\"literal\"));\n"
     "  return 0;\n}\n"),
     "104\n111\n105\n5\n7\n"),
    ("char_at fresh string temp",
     ("fn main() -> int {\n"
     "  println(char_at(\"ab\" + \"cd\", 2));\n"
     "  println(len(\"ab\" + \"cd\"));\n  return 0;\n}\n"),
     "99\n4\n"),
    ("geometric append and alias append",
     ("fn main() -> int {\n"
     "  let mut s: str = \"\";\n"
     "  let mut i: int = 0;\n"
     "  while i < 20000 { s = s + \"abcdefgh\"; i = i + 1; }\n"
     "  println(len(s));\n  println(char_at(s, 159999));\n"
     "  let mut t: str = \"ab\";\n"
     "  t = t + t;\n  t = t + t;\n"
     "  println(t);\n  println(len(t));\n  return 0;\n}\n"),
     "160000\n104\nabababab\n8\n"),
    ("append after every string producer",
     ("fn main() -> int {\n"
     "  let mut a: str = substr(\"hello world\", 6, 5);\n"
     "  a = a + \"!\";\n  println(a);\n  println(len(a));\n"
     "  let mut b: str = trim(\"  hi  \");\n"
     "  b = b + \"!\";\n  println(b);\n"
     "  let parts: [str] = split(\"x,y\", \",\");\n"
     "  let mut c: str = join(parts, \"-\");\n"
     "  c = c + \"!\";\n  println(c);\n  println(len(c));\n"
     "  let mut d: str = parts[0];\n"
     "  d = d + \"!\";\n  println(d);\n"
     "  return 0;\n}\n"),
     "world!\n6\nhi!\nx-y!\n4\nx!\n"),
    ("index owned and literal",
     ("fn main() -> int {\n"
     "  let s: str = \"hello\";\n"
     "  println(s[1]);\n  println(\"literal\"[1]);\n"
     "  return 0;\n}\n"),
     "e\ni\n"),
]

# (name, program, stderr fragment) -- must trap with exit 1.
TRAP_CASES = [
    ("char_at owned out of bounds",
     ("fn main() -> int {\n  let s: str = \"hi\";\n"
     "  println(char_at(s, 5));\n  return 0;\n}\n"),
     "string index out of bounds (index 5, len 2)"),
    ("char_at literal negative",
     ("fn main() -> int {\n  println(char_at(\"hi\", -1));\n"
     "  return 0;\n}\n"),
     "string index out of bounds (index -1, len 2)"),
    ("fill negative size",
     ("fn main() -> int {\n  let xs: [int] = fill(-3, 0);\n"
     "  println(len(xs));\n  return 0;\n}\n"),
     "fill: negative size"),
    ("reserve negative capacity",
     ("fn main() -> int {\n  let mut xs: [int] = [];\n"
     "  reserve(xs, -1);\n  println(0);\n  return 0;\n}\n"),
     "reserve: negative capacity"),
]

# (name, program, error fragment) -- checker must reject.
REJECT_CASES = [
    ("fill str value in v1",
     ("fn main() -> int {\n  let xs: [str] = fill(2, \"a\");\n"
     "  println(len(xs));\n  return 0;\n}\n"),
     "fill() value must be int, float or bool in v1"),
    ("fill size not int",
     ("fn main() -> int {\n  let xs: [int] = fill(\"x\", 0);\n"
     "  println(len(xs));\n  return 0;\n}\n"),
     "fill() size must be int"),
    ("char_at non-str",
     ("fn main() -> int {\n  println(char_at(3, 0));\n"
     "  return 0;\n}\n"),
     "char_at() needs a str"),
    ("reserve readonly view",
     ("fn main() -> int {\n  let a: [int] = [1, 2];\n"
     "  let v: readonly [int] = a;\n  reserve(v, 8);\n"
     "  println(1);\n  return 0;\n}\n"),
     "cannot reserve on a readonly view"),
    ("reserve pinned",
     ("fn main() -> int {\n  let mut a: [int] = [1];\n"
     "  pin(a);\n  reserve(a, 8);\n  println(1);\n"
     "  return 0;\n}\n"),
     "cannot reserve on pinned value"),
    ("reserve nested array in v1",
     ("fn main() -> int {\n  let mut a: [[int]] = [[1]];\n"
     "  reserve(a, 8);\n  println(1);\n  return 0;\n}\n"),
     "reserve() covers [int], [float], [bool] and [str] in v1"),
    ("reserve as a value",
     ("fn main() -> int {\n  let mut a: [int] = [1];\n"
     "  let x: int = reserve(a, 8);\n  println(x);\n"
     "  return 0;\n}\n"),
     "can only be used as a statement"),
]

EMIT_FRAGS = [
    "forge_str_len_hdr(s)",
    "forge_char_at_loc_hdr(s,",
    "forge_fill_bool(",
    "forge_int_reserve(&",
    "typedef struct { uint64_t magic; long long len; long long cap; } ForgeStrHdr;",
    "while (nc < na + nb) nc *= 2;",
    "memset(p, 0, (size_t)h->cap + 1);",
]

EMIT_PROG = (
    "fn main() -> int {\n"
    "  let mut c: [bool] = fill(10, false);\n"
    "  let mut xs: [int] = [];\n"
    "  reserve(xs, 100);\n"
    "  let mut s: str = \"hello\";\n"
    "  s = s + \"!\";\n"
    "  println(len(s));\n  println(char_at(s, 0));\n"
    "  println(len(c));\n  return 0;\n}\n"
)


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
        for name, prog, frag in REJECT_CASES:
            rr = forge("check", prog_file(prog))
            ok = rr.returncode != 0 and frag in (rr.stderr + rr.stdout)
            if not check(name + " rejected", ok,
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
            # ASan probe: the emitted C must run clean under
            # AddressSanitizer (header reads/writes in bounds,
            # geometric realloc, zero-on-free over cap).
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
                # use_sigaltstack=0: entry runs on the 256MB-stack
                # thread (forge_run_main); ASan altstack teardown
                # munmap fails (EINVAL) in some sandboxes and masks
                # the probe result. Leak detection stays on.
                pr = subprocess.run([exe], capture_output=True,
                                    text=True, env=env, check=False)
                ok = pr.returncode == 0 and pr.stdout == "6\n104\n10\n"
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
