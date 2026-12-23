"""Top-500 #100: data augmentation-lite v1 (tests/test_dataaugment_v1.py).
Text/image augmentation-lite in forge_lang/stdlib/dataaugment.fg.
Every function is deterministic: all randomness comes from one
seeded LCG step, aug_lcg, which uses rand.fg's constants
(1103515245 * seed + 12345) % 2147483647, so the same seed always
reproduces the same output. word_drop keeps a word when
lcg_step % 100 >= drop_pct (drop_pct 0 keeps all, 100 drops all)
and never returns empty for a non-empty input; word_swap picks
its two positions from two consecutive LCG steps; word_shuffle
is Fisher-Yates over consecutive LCG steps; case_flip advances
the LCG once per character and flips an ASCII letter when the
step is even; jitter adds (u * 2 - 1) * amount with
u = lcg_step / 2147483647.0; scale is a plain multiply.
Every expected value below was hand-computed with a plain-Python
mirror of that LCG (/tmp/augmirror/mirror.py) BEFORE the first
Qasida run; floats print with %.6g, so jitter values are matched
exactly at that precision and bounds are checked by parsing.
All forge invocations force QASIDA_COMPILER=python: the hosted
binary is being rebuilt by another agent and is off-limits here.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

ENV = dict(os.environ)
ENV["QASIDA_COMPILER"] = "python"

IMP = ('import "dataaugment.fg";\n'
       'fn aug_join(words: [str]) -> str {\n'
       '  let mut out: str = "";\n'
       '  let mut i: int = 0;\n'
       '  while i < len(words) {\n'
       '    if i > 0 {\n'
       '      out = out + " ";\n'
       '    }\n'
       '    out = out + words[i];\n'
       '    i = i + 1;\n'
       '  }\n'
       '  return out;\n'
       '}\n')

WORDS = '["the", "quick", "brown", "fox", "jumps"]'

DEMO_EXPECTED = ("drop 40 seed 42: the quick fox jumps\n"
                 "swap seed 42: the quick brown jumps fox\n"
                 "shuffle seed 42: quick jumps the brown fox\n"
                 "case flip seed 42: qAsIDa auGmENt!\n"
                 "jitter seed 42:\n1.08231\n2.1102\n3.25556\n"
                 "scale 2.5:\n2.5\n5\n7.5\n")

# (name, program, expected stdout) — must run clean.
OK_CASES = [
    ("aug_lcg matches rand.fg constants",
     IMP + "fn main() {\n"
     "  println(aug_lcg(0));\n"
     "  println(aug_lcg(1));\n"
     "  println(aug_lcg(7));\n"
     "  println(aug_lcg(42));\n}\n",
     "12345\n1103527590\n1282168119\n1250496048\n"),
    ("drop 0 keeps every word",
     IMP + "fn main() {\n"
     "  println(aug_join(aug_word_drop(" + WORDS + ", 7, 0)));\n"
     "  println(aug_join(aug_word_drop(" + WORDS + ", 42, 0)));\n}\n",
     "the quick brown fox jumps\nthe quick brown fox jumps\n"),
    ("drop 100 keeps only the first word",
     IMP + "fn main() {\n"
     "  println(aug_join(aug_word_drop(" + WORDS + ", 7, 100)));\n"
     "  println(aug_join(aug_word_drop(" + WORDS + ", 42, 100)));\n}\n",
     "the\nthe\n"),
    ("drop 100 on a single word keeps it; drop 40 seed 7 keeps fox",
     IMP + "fn main() {\n"
     "  println(aug_join(aug_word_drop([\"only\"], 7, 100)));\n"
     "  println(aug_join(aug_word_drop(" + WORDS + ", 7, 40)));\n"
     "  println(aug_join(aug_word_drop(" + WORDS + ", 3, 40)));\n}\n",
     "only\nfox\nbrown jumps\n"),
    ("swap is deterministic: same seed twice, same output",
     IMP + "fn main() {\n"
     "  println(aug_join(aug_word_swap(" + WORDS + ", 42)));\n"
     "  println(aug_join(aug_word_swap(" + WORDS + ", 42)));\n"
     "  println(aug_join(aug_word_swap(" + WORDS + ", 3)));\n}\n",
     ("the quick brown jumps fox\nthe quick brown jumps fox\n"
     "the quick fox brown jumps\n")),
    ("shuffle seed 7 and seed 3 are exact permutations",
     IMP + "fn main() {\n"
     "  println(aug_join(aug_word_shuffle(" + WORDS + ", 7)));\n"
     "  println(aug_join(aug_word_shuffle(" + WORDS + ", 3)));\n"
     "  println(aug_join(aug_word_shuffle(" + WORDS + ", 11)));\n}\n",
     ("brown fox the quick jumps\nquick jumps the brown fox\n"
     "brown fox quick jumps the\n")),
    ("case flip touches letters only, digits and punctuation stay",
     IMP + "fn main() {\n"
     "  println(aug_case_flip(\"a1B!\", 5));\n"
     "  println(aug_case_flip(\"abcXYZ\", 11));\n"
     "  println(aug_case_flip(\"Qasida Augment!\", 42));\n}\n",
     "A1b!\naBCxyz\nqAsIDa auGmENt!\n"),
    ("jitter amount 0 is the identity",
     IMP + "fn main() {\n"
     "  let j: [float] = aug_jitter([1.5, -2.25], 7, 0.0);\n"
     "  println(j[0]);\n"
     "  println(j[1]);\n}\n",
     "1.5\n-2.25\n"),
    ("jitter exact values seed 42 amount 0.5",
     IMP + "fn main() {\n"
     "  let j: [float] = aug_jitter([1.0, 2.0, 3.0], 42, 0.5);\n"
     "  println(j[0]);\n"
     "  println(j[1]);\n"
     "  println(j[2]);\n}\n",
     "1.08231\n2.1102\n3.25556\n"),
    ("scale exact values, including 0 and -1 factors",
     IMP + "fn main() {\n"
     "  let a: [float] = aug_scale([1.0, 2.0, 3.0], 2.5);\n"
     "  println(a[0]);\n"
     "  println(a[1]);\n"
     "  println(a[2]);\n"
     "  let b: [float] = aug_scale([1.5, -2.0], -1.0);\n"
     "  println(b[0]);\n"
     "  println(b[1]);\n"
     "  let c: [float] = aug_scale([1.0, 2.0], 0.0);\n"
     "  println(c[0]);\n"
     "  println(c[1]);\n}\n",
     "2.5\n5\n7.5\n-1.5\n2\n0\n0\n"),
    ("empty inputs stay empty; empty text flips to empty",
     IMP + "fn main() {\n"
     "  println(len(aug_word_drop([], 7, 50)));\n"
     "  println(len(aug_word_swap([], 7)));\n"
     "  println(len(aug_word_shuffle([], 7)));\n"
     "  println(len(aug_jitter([], 7, 0.5)));\n"
     "  println(len(aug_scale([], 2.0)));\n"
     "  println(aug_case_flip(\"\", 7));\n"
     "  println(len(aug_word_swap([\"only\"], 7)));\n"
     "  println(len(aug_word_shuffle([\"only\"], 7)));\n}\n",
     "0\n0\n0\n0\n0\n\n1\n1\n"),
]

# (name, program, base values, amount) — jitter must stay within
# [-amount, +amount] of each base value and must actually move.
BOUNDS_CASES = [
    ("jitter stays inside [-amount, +amount] and moves",
     IMP + "fn main() {\n"
     "  let j: [float] = aug_jitter([10.0, 20.0], 9, 0.25);\n"
     "  println(j[0]);\n"
     "  println(j[1]);\n}\n",
     [10.0, 20.0], 0.25),
]


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=ENV, check=False)


TOTAL = [0]


def check(name, ok, detail=""):
    TOTAL[0] += 1
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "dataaugment_demo.fg")
    r = run([sys.executable, os.path.join(ROOT, "forge.py"), "run", demo],
            ROOT)
    if not check("dataaugment demo", r.returncode == 0
                 and r.stdout == DEMO_EXPECTED,
                 f"(rc={r.returncode} out={r.stdout!r} err={r.stderr[:200]!r})"):
        failures.append("dataaugment demo")
    for name, prog, expected in OK_CASES:
        with tempfile.NamedTemporaryFile("w", suffix=".fg", delete=False,
                                        dir=ROOT) as f:
            f.write(prog)
            path = f.name
        try:
            r = run([sys.executable, os.path.join(ROOT, "forge.py"),
                     "run", path], ROOT)
            ok = r.returncode == 0 and r.stdout == expected
            if not check(name, ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:200]!r})"):
                failures.append(name)
        finally:
            os.unlink(path)
    for name, prog, base, amount in BOUNDS_CASES:
        with tempfile.NamedTemporaryFile("w", suffix=".fg", delete=False,
                                        dir=ROOT) as f:
            f.write(prog)
            path = f.name
        try:
            r = run([sys.executable, os.path.join(ROOT, "forge.py"),
                     "run", path], ROOT)
            ok = False
            detail = f"(rc={r.returncode} out={r.stdout!r})"
            if r.returncode == 0:
                try:
                    vals = [float(x) for x in r.stdout.split()]
                    ok = (len(vals) == len(base)
                          and all(abs(v - b) < amount and v != b
                                  for v, b in zip(vals, base)))
                    detail = f"(vals={vals!r})"
                except ValueError:
                    pass
            if not check(name, ok, detail):
                failures.append(name)
        finally:
            os.unlink(path)
    # fmt idempotent on both new files.
    for rel in ("forge_lang/stdlib/dataaugment.fg",
                "examples/dataaugment_demo.fg"):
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
        c_path = os.path.join(td, "dataaugment.c")
        bin_path = os.path.join(td, "dataaugment_asan")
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
            ok = r.returncode == 0 and r.stdout == DEMO_EXPECTED
            if not check("ASan run clean", ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:300]!r})"):
                failures.append("ASan run")
    if failures:
        print(f"FAILURES: {len(failures)}: {failures}")
        return 1
    print(f"ALL PASS ({TOTAL[0]} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
