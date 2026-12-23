"""loopproof negative / mutation tests (audit item F): the
bounds-check elimination in forge_lang/loopproof.py must NOT fire
where its proof does not hold. Each FAIL case is a program that
would read out of bounds (or misbehave) if the check were wrongly
eliminated — it must fail loudly with a bounds error instead.
Each OK case is a program where the proof SHOULD fire (or where a
mutation must invalidate it) and the program must produce the
right answer.

  FAIL (must trap with "out of bounds"):
    R5 OOB guard: a[i] for i in 0..5 on a 3-long array — the R5
      guard (hi >= len) must fire, not an unchecked read.
    R2 bad modulus: a[i % 5] on a 3-long array — n=5 > len, so R2
      must not eliminate; the per-access check traps.
    R3 bad product: a[i*2] for i in 0..3 on a 3-long array — the
      R3 guard must fire.
    aliased push: b = a; push(b, 9) — CoW leaves a at len 3, so
      a[3] is OOB; the analysis must not conclude a grew to 4.
    wrapping index: a[wrapping_add(INT64_MAX, 1)] — the wrapped
      (negative) index must trap, not get a bogus tight interval.
  OK (must print the right answer):
    push inside loop: push(a, 9) inside the loop grows a, so a[i]
      stays in bounds — the proof must NOT use the stale len 3
      (that would wrongly trap a correct program). Sum is 24.
    R5 positive control: a[i] for i in 0..5 on a 5-long array — 15.
    R2 positive control: a[i % 3] for i in 0..9 — 180.

Runs every case under BOTH compilers (forge.py run and
--python run): loopproof exists in both, and the answers must agree.

Run: python3 tests/test_loopproof_negative_v1.py
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# (name, program, expected stdout or None, must_fail)
CASES = [
    ("R5 OOB guard fires",
     ("fn main() -> int {\n"
     "    let a = [1, 2, 3];\n"
     "    let mut s = 0;\n"
     "    for i in 0..5 {\n"
     "        s = s + a[i];\n"
     "    }\n"
     "    println(s);\n"
     "    return 0;\n"
     "}\n"),
     None, True),
    ("R2 bad modulus traps",
     ("fn main() -> int {\n"
     "    let a = [1, 2, 3];\n"
     "    let mut s = 0;\n"
     "    for i in 0..10 {\n"
     "        s = s + a[i % 5];\n"
     "    }\n"
     "    println(s);\n"
     "    return 0;\n"
     "}\n"),
     None, True),
    ("R3 bad product traps",
     ("fn main() -> int {\n"
     "    let a = [1, 2, 3];\n"
     "    let mut s = 0;\n"
     "    for i in 0..3 {\n"
     "        s = s + a[i * 2];\n"
     "    }\n"
     "    println(s);\n"
     "    return 0;\n"
     "}\n"),
     None, True),
    ("aliased push does not extend a",
     ("fn main() -> int {\n"
     "    let mut a = [1, 2, 3];\n"
     "    let b = a;\n"
     "    push(b, 9);\n"
     "    let mut s = 0;\n"
     "    for i in 0..4 {\n"
     "        s = s + a[i];\n"
     "    }\n"
     "    println(s);\n"
     "    return 0;\n"
     "}\n"),
     None, True),
    ("wrapping index traps",
     ("fn main() -> int {\n"
     "    let a = [1, 2, 3];\n"
     "    let i = wrapping_add(9223372036854775807, 1);\n"
     "    println(a[i]);\n"
     "    return 0;\n"
     "}\n"),
     None, True),
    ("push inside loop not mis-proven",
     ("fn main() -> int {\n"
     "    let mut a = [1, 2, 3];\n"
     "    let mut s = 0;\n"
     "    for i in 0..5 {\n"
     "        push(a, 9);\n"
     "        s = s + a[i];\n"
     "    }\n"
     "    println(s);\n"
     "    return 0;\n"
     "}\n"),
     "24\n", False),
    ("R5 positive control",
     ("fn main() -> int {\n"
     "    let a = [1, 2, 3, 4, 5];\n"
     "    let mut s = 0;\n"
     "    for i in 0..5 {\n"
     "        s = s + a[i];\n"
     "    }\n"
     "    println(s);\n"
     "    return 0;\n"
     "}\n"),
     "15\n", False),
    ("R2 positive control",
     ("fn main() -> int {\n"
     "    let a = [10, 20, 30];\n"
     "    let mut s = 0;\n"
     "    for i in 0..9 {\n"
     "        s = s + a[i % 3];\n"
     "    }\n"
     "    println(s);\n"
     "    return 0;\n"
     "}\n"),
     "180\n", False),
]


def run_case(prog_path, use_python):
    args = [sys.executable, os.path.join(ROOT, "forge.py")]
    if use_python:
        args.append("--python")
    args += ["run", prog_path]
    return subprocess.run(args, cwd=ROOT, capture_output=True, text=True,
                          timeout=120, check=False)


def main():
    failures = []
    with tempfile.TemporaryDirectory() as td:
        for name, prog, want_out, must_fail in CASES:
            p = os.path.join(td, "c.fg")
            with open(p, "w", encoding="utf-8") as f:
                f.write(prog)
            for label, use_python in (("hosted", False), ("python", True)):
                r = run_case(p, use_python)
                if must_fail:
                    ok = (r.returncode != 0
                          and "out of bounds" in r.stderr)
                    detail = (f"rc={r.returncode} "
                              f"err={r.stderr.strip()[:100]!r}")
                else:
                    ok = (r.returncode == 0 and r.stdout == want_out)
                    detail = f"rc={r.returncode} out={r.stdout!r}"
                print(f"  {'PASS' if ok else 'FAIL'} {name} [{label}] {detail}")
                if not ok:
                    failures.append(f"{name} [{label}]")
    if failures:
        print(f"FAIL: {failures}")
        return 1
    print("PASS: loopproof negative/mutation cases (8 cases x 2 compilers)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
