"""Function helpers v1 (tests/test_functools_v1.py). Pure Qasida in
forge_lang/stdlib/functools.fg: identity / const (fixed int
argument: the fully generic const cannot infer its second type
parameter) / flip / partial over binary int fns / pipe. compose.fg
already owns compose/compose3, so functools does not re-implement
them; pipe is the reversed-order twin (g after f). v1 limits: no
partial over non-int fns, no currying.
All expected values were hand-computed before the first Qasida run; the demo
output was cross-checked against the independent Python replica in
~/workspace/blackmoon-iso/daily-20261206/replica_libs06.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "functools.fg";\n'

DEMO_EXPECTED = '7\nhi\n42\n7\n15\n12\n11\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('partial add 100, flipped sub, double pipe', 'import "functools.fg";\nfn inc(x: int) -> int { return x + 1; }\nfn dbl(x: int) -> int { return x * 2; }\nfn add2(a: int, b: int) -> int { return a + b; }\nfn sub2(a: int, b: int) -> int { return a - b; }\nfn shout(s: str) -> str { return s + "!"; }\nfn slen(s: str) -> int { return len(s); }\nfn cat2(a: str, b: str) -> str { return a + b; }\nfn main() {\n  let add100 = ft_partial_int(add2, 100);\n  println(add100(23));\n  let f = ft_flip(sub2);\n  println(f(1, 10));\n  let dd = ft_pipe(dbl, dbl);\n  println(dd(3));\n  println(ft_identity(0));\n}\n', '123\n9\n12\n0\n'), ('const str, identity str, str pipe shout then len', 'import "functools.fg";\nfn inc(x: int) -> int { return x + 1; }\nfn dbl(x: int) -> int { return x * 2; }\nfn add2(a: int, b: int) -> int { return a + b; }\nfn sub2(a: int, b: int) -> int { return a - b; }\nfn shout(s: str) -> str { return s + "!"; }\nfn slen(s: str) -> int { return len(s); }\nfn cat2(a: str, b: str) -> str { return a + b; }\nfn main() {\n  let c = ft_const("x");\n  println(c(7));\n  println(ft_identity("abc"));\n  let p = ft_pipe(shout, slen);\n  println(p("hey"));\n}\n', 'x\nabc\n4\n'), ('flipped concat, partial with a negative', 'import "functools.fg";\nfn inc(x: int) -> int { return x + 1; }\nfn dbl(x: int) -> int { return x * 2; }\nfn add2(a: int, b: int) -> int { return a + b; }\nfn sub2(a: int, b: int) -> int { return a - b; }\nfn shout(s: str) -> str { return s + "!"; }\nfn slen(s: str) -> int { return len(s); }\nfn cat2(a: str, b: str) -> str { return a + b; }\nfn main() {\n  let fc = ft_flip(cat2);\n  println(fc("ab", "cd"));\n  let addneg = ft_partial_int(add2, 0 - 5);\n  println(addneg(5));\n}\n', 'cdab\n0\n')]

# The functools API reports some errors by fail() (or the compiler
# rejects the program); the check is only that the run fails.
FAIL_CASES = [('identity with two args is a type error', 'import "functools.fg";\nfn inc(x: int) -> int { return x + 1; }\nfn dbl(x: int) -> int { return x * 2; }\nfn add2(a: int, b: int) -> int { return a + b; }\nfn sub2(a: int, b: int) -> int { return a - b; }\nfn shout(s: str) -> str { return s + "!"; }\nfn slen(s: str) -> int { return len(s); }\nfn cat2(a: str, b: str) -> str { return a + b; }\nfn main() {\n  println(ft_identity(1, 2));\n}\n'), ('flip of a unary fn is a type error', 'import "functools.fg";\nfn inc(x: int) -> int { return x + 1; }\nfn dbl(x: int) -> int { return x * 2; }\nfn add2(a: int, b: int) -> int { return a + b; }\nfn sub2(a: int, b: int) -> int { return a - b; }\nfn shout(s: str) -> str { return s + "!"; }\nfn slen(s: str) -> int { return len(s); }\nfn cat2(a: str, b: str) -> str { return a + b; }\nfn main() {\n  let f = ft_flip(inc);\n  println(f(1, 2));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "functools_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"functools demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"functools demo ({mode})")
    if not check("functools demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("functools demo parity")
    for name, prog, expected in OK_CASES:
        for mode, prefix in MODES:
            with tempfile.NamedTemporaryFile("w", suffix=".fg",
                                            delete=False, dir=ROOT) as f:
                f.write(prog)
                path = f.name
            try:
                r = run([sys.executable, os.path.join(ROOT, "forge.py")] +
                        prefix + ["run", path], ROOT)
                ok = r.returncode == 0 and r.stdout == expected
                if not check(f"{name} ({mode})", ok,
                             f"(rc={r.returncode} out={r.stdout!r} "
                             f"err={r.stderr[:200]!r})"):
                    failures.append(f"{name} ({mode})")
            finally:
                os.unlink(path)
    for name, prog in FAIL_CASES:
        for mode, prefix in MODES:
            with tempfile.NamedTemporaryFile("w", suffix=".fg",
                                            delete=False, dir=ROOT) as f:
                f.write(prog)
                path = f.name
            try:
                r = run([sys.executable, os.path.join(ROOT, "forge.py")] +
                        prefix + ["run", path], ROOT)
                ok = r.returncode != 0
                if not check(f"{name} ({mode})", ok,
                             f"(rc={r.returncode} out={r.stdout!r} "
                             f"err={r.stderr[:200]!r})"):
                    failures.append(f"{name} ({mode})")
            finally:
                os.unlink(path)
    # fmt idempotent on both new files.
    for rel in ("forge_lang/stdlib/functools.fg", "examples/functools_demo.fg"):
        p = os.path.join(ROOT, rel)
        rf = run([sys.executable, os.path.join(ROOT, "forge.py"),
                  "fmt", p], ROOT)
        if not check(f"fmt runs ({rel})", rf.returncode == 0,
                     rf.stderr.strip()):
            failures.append(f"fmt runs ({rel})")
            continue
        rf2 = run([sys.executable, os.path.join(ROOT, "forge.py"),
                   "fmt", "--check", p], ROOT)
        if not check(f"fmt idempotent ({rel})", rf2.returncode == 0,
                     rf2.stderr.strip()):
            failures.append(f"fmt idempotent ({rel})")
    # ASan: the demo runs clean.
    with tempfile.TemporaryDirectory() as td:
        c_path = os.path.join(td, "functools.c")
        bin_path = os.path.join(td, "functools_asan")
        r = run([sys.executable, os.path.join(ROOT, "forge.py"), "emit",
                 demo], ROOT)
        with open(c_path, "w") as f:
            f.write(r.stdout)
        cc = run(["cc", "-g", "-fsanitize=address", "-o", bin_path, c_path,
                  "-lssl", "-lcrypto", "-lm"], ROOT)
        if cc.returncode != 0:
            check("ASan build", False, f"(cc err={cc.stderr[:300]!r})")
            failures.append("ASan build")
        else:
            r = run([bin_path], ROOT)
            ok = (r.returncode == 0 and r.stdout == DEMO_EXPECTED
                  and "ERROR" not in r.stderr)
            if not check("ASan run clean", ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:300]!r})"):
                failures.append("ASan run")
    if failures:
        print(f"FAILURES: {len(failures)}: {failures}")
        return 1
    total = 18
    print(f"ALL PASS ({total} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
