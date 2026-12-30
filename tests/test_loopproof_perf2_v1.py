"""PERF2 loopproof tests: counted <= / >= loops, stride steps,
affine counter indices, sized-array / array-literal / push-fill
length facts, and hoisted restrict data/len pointers.

Every run case executes under BOTH compilers: the Python
compiler and the hosted mirror (examples/selfhost_loopproof.fg
+ selfhost_codegen.fg) both carry the PERF2 proofs, and the
observable behaviour (stdout, trap exit) must agree — the trap
cases are the companions proving a hoisted guard / elided check
never lets an out-of-bounds access through. Emit assertions
check BOTH compilers' C: covered accesses go through a
restrict pointer with no checked getter/setter, and shapes
outside the proof (unknown stride, aliased access) keep their
checks and get no restrict pointer. The sieve and matmul
programs must additionally emit byte-identical C from both
compilers. (The hosted binary must be rebuilt from
examples/selfhost_cli.fg for the hosted emit checks to see the
mirror; see tools/bootstrap_check.py --rebuild.)

Run: python3 tests/test_loopproof_perf2_v1.py
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# (name, program, expected stdout or None, must_trap_oob)
CASES = [
    ("sieve <= stride var entry p*p fill fact",
     ("fn main() -> int {\n"
     "    let n = 50;\n"
     "    let mut comp: [bool] = [];\n"
     "    let mut i = 0;\n"
     "    while i <= n { push(comp, false); i = i + 1; }\n"
     "    let mut p = 2;\n"
     "    while p * p <= n {\n"
     "        if comp[p] == false {\n"
     "            let mut j = p * p;\n"
     "            while j <= n { comp[j] = true; j = j + p; }\n"
     "        }\n"
     "        p = p + 1;\n"
     "    }\n"
     "    let mut count = 0;\n"
     "    let mut k = 2;\n"
     "    while k <= n {\n"
     "        if comp[k] == false { count = count + 1; }\n"
     "        k = k + 1;\n"
     "    }\n"
     "    println(count);\n"
     "    return 0;\n"
     "}\n"),
     "15\n", False),
    ("descending >= stride",
     ("fn main() -> int {\n"
     "    let a = [0, 10, 20, 30, 40, 50, 60, 70, 80, 90];\n"
     "    let mut s = 0;\n"
     "    let mut k = 9;\n"
     "    while k >= 0 { s = s + a[k]; k = k - 3; }\n"
     "    println(s);\n"
     "    return 0;\n"
     "}\n"),
     "180\n", False),
    ("affine offset a[i + 1] stride 2",
     ("fn main() -> int {\n"
     "    let a = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10];\n"
     "    let mut s = 0;\n"
     "    let mut i = 0;\n"
     "    while i < 9 { s = s + a[i + 1]; i = i + 2; }\n"
     "    println(s);\n"
     "    return 0;\n"
     "}\n"),
     "30\n", False),
    ("sized array <= last index",
     ("fn main() -> int {\n"
     "    let a: [int; 4] = [5, 6, 7, 8];\n"
     "    let mut s = 0;\n"
     "    let mut i = 0;\n"
     "    while i <= 3 { s = s + a[i]; i = i + 1; }\n"
     "    println(s);\n"
     "    return 0;\n"
     "}\n"),
     "26\n", False),
    ("len bound <= len(a) - 1",
     ("fn main() -> int {\n"
     "    let a = [3, 1, 4, 1, 5];\n"
     "    let mut s = 0;\n"
     "    let mut i = 0;\n"
     "    while i <= len(a) - 1 { s = s + a[i]; i = i + 1; }\n"
     "    println(s);\n"
     "    return 0;\n"
     "}\n"),
     "14\n", False),
    ("never-runs <= loop does not trap",
     ("fn main() -> int {\n"
     "    let a = [1, 2, 3];\n"
     "    let mut s = 0;\n"
     "    let mut i = 10;\n"
     "    while i <= 5 { s = s + a[i]; i = i + 1; }\n"
     "    println(s);\n"
     "    return 0;\n"
     "}\n"),
     "0\n", False),
    ("push invalidates literal length fact (grown access ok)",
     ("fn main() -> int {\n"
     "    let mut a = [1, 2, 3];\n"
     "    push(a, 4);\n"
     "    let mut s = 0;\n"
     "    let mut i = 0;\n"
     "    while i <= 3 { s = s + a[i]; i = i + 1; }\n"
     "    println(s);\n"
     "    return 0;\n"
     "}\n"),
     "10\n", False),
    ("aliased access in loop stays correct",
     ("fn main() -> int {\n"
     "    let mut a = [1, 2, 3, 4];\n"
     "    let mut b = a;\n"
     "    let mut i = 0;\n"
     "    while i <= 3 { a[i] = b[i] + 10; i = i + 1; }\n"
     "    println(a[0] + b[3]);\n"
     "    return 0;\n"
     "}\n"),
     "25\n", False),
    ("<= past end traps",
     ("fn main() -> int {\n"
     "    let a = [1, 2, 3];\n"
     "    let mut s = 0;\n"
     "    let mut i = 0;\n"
     "    while i <= 3 { s = s + a[i]; i = i + 1; }\n"
     "    println(s);\n"
     "    return 0;\n"
     "}\n"),
     None, True),
    ("stride guard traps when bound exceeds fill length",
     ("fn main() -> int {\n"
     "    let n = 10;\n"
     "    let m = n + 5;\n"
     "    let mut a: [int] = [];\n"
     "    let mut i = 0;\n"
     "    while i < n { push(a, 0); i = i + 1; }\n"
     "    let mut j = 0;\n"
     "    while j <= m { a[j] = 1; j = j + 3; }\n"
     "    println(a[0]);\n"
     "    return 0;\n"
     "}\n"),
     None, True),
    ("descending entry past end traps",
     ("fn main() -> int {\n"
     "    let a = [1, 2, 3];\n"
     "    let mut s = 0;\n"
     "    let mut k = 5;\n"
     "    while k >= 0 { s = s + a[k]; k = k - 1; }\n"
     "    println(s);\n"
     "    return 0;\n"
     "}\n"),
     None, True),
    ("offset past end traps",
     ("fn main() -> int {\n"
     "    let a = [1, 2, 3];\n"
     "    let mut s = 0;\n"
     "    let mut i = 0;\n"
     "    while i <= 2 { s = s + a[i + 1]; i = i + 1; }\n"
     "    println(s);\n"
     "    return 0;\n"
     "}\n"),
     None, True),
    ("push-grown array still bounds-checked past new end",
     ("fn main() -> int {\n"
     "    let mut a = [1, 2, 3];\n"
     "    push(a, 4);\n"
     "    let mut s = 0;\n"
     "    let mut i = 0;\n"
     "    while i <= 4 { s = s + a[i]; i = i + 1; }\n"
     "    println(s);\n"
     "    return 0;\n"
     "}\n"),
     None, True),
]

# (name, program, substrings required, substrings forbidden)
EMIT_CASES = [
    ("sieve inner store via restrict, no checked setter",
     CASES[0][1],
     ["bool *restrict __lp_data_", "__lp_len_"],
     ["forge_bool_set_loc"]),
    ("unknown stride keeps checked setter, no restrict",
     ("fn g(mut a: [int], p: int) -> int {\n"
     "    let mut j = 0;\n"
     "    while j <= 10 { a[j] = 1; j = j + p; }\n"
     "    return a[0];\n"
     "}\n"
     "fn main() -> int { let mut a = [0, 0, 0]; println(g(a, 2));"
     " return 0; }\n"),
     ["forge_int_set_loc"],
     ["restrict __lp_data_"]),
    ("aliased base in loop blocks restrict hoist",
     CASES[7][1],
     [],
     ["restrict __lp_data_"]),
]


MATMUL = (
    "fn main() -> int {\n"
    "    let n = 6;\n"
    "    let mut a: [int] = [];\n"
    "    let mut i = 0;\n"
    "    while i < n * n { push(a, i + 1); i = i + 1; }\n"
    "    let mut b: [int] = [];\n"
    "    i = 0;\n"
    "    while i < n * n { push(b, 2); i = i + 1; }\n"
    "    let mut c: [int] = [];\n"
    "    i = 0;\n"
    "    while i < n * n { push(c, 0); i = i + 1; }\n"
    "    let mut r = 0;\n"
    "    while r < n {\n"
    "        let mut k = 0;\n"
    "        while k < n {\n"
    "            let mut s = 0;\n"
    "            let mut j = 0;\n"
    "            while j < n {\n"
    "                s = s + a[r * n + j] * b[j * n + k];\n"
    "                j = j + 1;\n"
    "            }\n"
    "            c[r * n + k] = s;\n"
    "            k = k + 1;\n"
    "        }\n"
    "        r = r + 1;\n"
    "    }\n"
    "    println(c[0] + c[35]);\n"
    "    return 0;\n"
    "}\n")

# Programs whose C must be byte-identical from both compilers.
PARITY_CASES = [
    ("sieve", CASES[0][1]),
    ("matmul", MATMUL),
]


def run_case(prog_path, use_python):
    args = [sys.executable, os.path.join(ROOT, "forge.py")]
    if use_python:
        args.append("--python")
    args += ["run", prog_path]
    return subprocess.run(args, cwd=ROOT, capture_output=True,
                          text=True, timeout=180, check=False)


def emit_case(prog_path, use_python=True):
    args = [sys.executable, os.path.join(ROOT, "forge.py")]
    if use_python:
        args.append("--python")
    args += ["emit", prog_path]
    return subprocess.run(args, cwd=ROOT, capture_output=True,
                          text=True, timeout=180, check=False)


def main():
    failures = []
    with tempfile.TemporaryDirectory() as td:
        for name, prog, want_out, must_trap in CASES:
            p = os.path.join(td, "c.fg")
            with open(p, "w", encoding="utf-8") as f:
                f.write(prog)
            for label, use_python in (("hosted", False),
                                      ("python", True)):
                r = run_case(p, use_python)
                if must_trap:
                    ok = (r.returncode == 1
                          and "out of bounds" in r.stderr)
                    detail = (f"rc={r.returncode} "
                              f"err={r.stderr.strip()[:100]!r}")
                else:
                    ok = (r.returncode == 0 and r.stdout == want_out)
                    detail = f"rc={r.returncode} out={r.stdout!r}"
                print(f"  {'PASS' if ok else 'FAIL'} {name} "
                      f"[{label}] {detail}")
                if not ok:
                    failures.append(f"{name} [{label}]")
        for name, prog, required, forbidden in EMIT_CASES:
            p = os.path.join(td, "e.fg")
            with open(p, "w", encoding="utf-8") as f:
                f.write(prog)
            for label, use_python in (("hosted", False),
                                      ("python", True)):
                r = emit_case(p, use_python)
                ok = r.returncode == 0
                detail = f"rc={r.returncode}"
                for sub in required:
                    if sub not in r.stdout:
                        ok = False
                        detail += f" missing {sub!r}"
                for sub in forbidden:
                    if sub in r.stdout:
                        ok = False
                        detail += f" forbidden {sub!r} present"
                print(f"  {'PASS' if ok else 'FAIL'} emit: {name} "
                      f"[{label}] {detail}")
                if not ok:
                    failures.append(f"emit: {name} [{label}]")
        for name, prog in PARITY_CASES:
            p = os.path.join(td, "p.fg")
            with open(p, "w", encoding="utf-8") as f:
                f.write(prog)
            rp = emit_case(p, True)
            rh = emit_case(p, False)
            ok = (rp.returncode == 0 and rh.returncode == 0
                  and rp.stdout == rh.stdout)
            print(f"  {'PASS' if ok else 'FAIL'} emit parity: "
                  f"{name} py_rc={rp.returncode} "
                  f"hosted_rc={rh.returncode} "
                  f"identical={rp.stdout == rh.stdout}")
            if not ok:
                failures.append(f"emit parity: {name}")
    if failures:
        print(f"FAIL: {failures}")
        return 1
    print(f"PASS: loopproof perf2 cases "
          f"({len(CASES)} cases x 2 compilers + "
          f"{len(EMIT_CASES)} emit checks x 2 compilers + "
          f"{len(PARITY_CASES)} emit parity checks)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
