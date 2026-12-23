"""Top-500 #98 extension: chunking + prompt packing (tests/test_ragpack_v1.py).
ragpack.fg is self-contained (it does NOT import rag.fg): word-chunking
with overlap, case-insensitive punctuation-stripped word-overlap
scoring, ranking by score with lower-index tie-break, and prompt
packing that truncates by dropping the lowest-ranked chunk whole.
Every expected value was hand-computed with plain Python before
the first Qasida run.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "ragpack.fg";\n'
SENT = '"the quick brown fox jumps over the lazy dog and runs fast"'

DEMO_EXPECTED = ("3\nthe quick brown fox jumps\njumps over the lazy dog\n"
                 "dog and runs fast\n2\n1\n0\n1\n"
                 "Q: quick fox dog\nC0: the quick brown fox jumps\n"
                 "C1: jumps over the lazy dog\n")

# (name, program, expected stdout) — must run clean.
OK_CASES = [
    ("chunk 12-word sentence, size 5 overlap 1",
     IMP + "fn main() {\n"
     "  let c: [str] = ragpack_chunk(" + SENT + ", 5, 1);\n"
     "  println(len(c));\n"
     "  println(c[0]);\n"
     "  println(c[1]);\n"
     "  println(c[2]);\n}\n",
     ("3\nthe quick brown fox jumps\njumps over the lazy dog\n"
     "dog and runs fast\n")),
    ("chunk overlap 0 steps by the full size",
     IMP + "fn main() {\n"
     "  let c: [str] = ragpack_chunk(" + SENT + ", 5, 0);\n"
     "  println(len(c));\n"
     "  println(c[0]);\n"
     "  println(c[1]);\n"
     "  println(c[2]);\n}\n",
     "3\nthe quick brown fox jumps\nover the lazy dog and\nruns fast\n"),
    ("chunk overlap size-1 steps one word at a time",
     IMP + "fn main() {\n"
     "  let c: [str] = ragpack_chunk(" + SENT + ", 5, 4);\n"
     "  println(len(c));\n"
     "  println(c[0]);\n"
     "  println(c[3]);\n"
     "  println(c[7]);\n}\n",
     ("8\nthe quick brown fox jumps\nfox jumps over the lazy\n"
     "lazy dog and runs fast\n")),
    ("short text and exactly-size text each give one chunk",
     IMP + "fn main() {\n"
     "  let a: [str] = ragpack_chunk(\"one two three\", 5, 1);\n"
     "  println(len(a));\n"
     "  println(a[0]);\n"
     "  let b: [str] = ragpack_chunk(\"a b c d e\", 5, 1);\n"
     "  println(len(b));\n"
     "  println(b[0]);\n}\n",
     "1\none two three\n1\na b c d e\n"),
    ("chunk size <= 0 gives no chunks",
     IMP + "fn main() {\n"
     "  println(len(ragpack_chunk(" + SENT + ", 0, 1)));\n"
     "  println(len(ragpack_chunk(" + SENT + ", -3, 1)));\n}\n",
     "0\n0\n"),
    ("chunk overlap above size-1 clamps to size-1",
     IMP + "fn main() {\n"
     "  let c: [str] = ragpack_chunk(" + SENT + ", 5, 9);\n"
     "  println(len(c));\n"
     "  println(c[0]);\n"
     "  println(c[7]);\n}\n",
     "8\nthe quick brown fox jumps\nlazy dog and runs fast\n"),
    ("chunk negative overlap clamps to 0",
     IMP + "fn main() {\n"
     "  let c: [str] = ragpack_chunk(" + SENT + ", 5, -2);\n"
     "  println(len(c));\n"
     "  println(c[1]);\n"
     "  println(c[2]);\n}\n",
     "3\nover the lazy dog and\nruns fast\n"),
    ("chunk collapses runs of spaces",
     IMP + "fn main() {\n"
     "  let c: [str] = ragpack_chunk(\"the  quick   brown fox\", 2, 0);\n"
     "  println(len(c));\n"
     "  println(c[0]);\n"
     "  println(c[1]);\n}\n",
     "2\nthe quick\nbrown fox\n"),
    ("chunk of empty text gives no chunks",
     IMP + "fn main() {\n"
     "  println(len(ragpack_chunk(\"\", 5, 1)));\n}\n",
     "0\n"),
    ("score is case-insensitive",
     IMP + "fn main() {\n"
     "  println(ragpack_score(\"Quick FOX\", \"quick fox jumps\"));\n"
     "  println(ragpack_score(\"QUICK\", \"quick\"));\n}\n",
     "2\n1\n"),
    ("score strips punctuation from word ends",
     IMP + "fn main() {\n"
     "  println(ragpack_score(\"fox, dog!\", \"The fox. A dog?\"));\n"
     "  println(ragpack_score(\"(runs)\", \"he runs.\"));\n}\n",
     "2\n1\n"),
    ("score counts duplicate query words once, misses are 0",
     IMP + "fn main() {\n"
     "  println(ragpack_score(\"fox fox fox\", \"fox jumps\"));\n"
     "  println(ragpack_score(\"zebra\", \"fox jumps\"));\n"
     "  println(ragpack_score(\"\", \"fox jumps\"));\n}\n",
     "1\n0\n0\n"),
    ("rank orders by score, ties break to the lower index",
     IMP + "fn main() {\n"
     "  let docs: [str] = [\"fox jumps\", \"dog runs\", \"fox dog\", \"cat naps\"];\n"
     "  let r: [int] = ragpack_rank(\"fox dog cat\", docs, 3);\n"
     "  println(r[0]);\n"
     "  println(r[1]);\n"
     "  println(r[2]);\n}\n",
     "2\n0\n1\n"),
    ("rank k bounds: k <= 0 empty, k > len ranks all",
     IMP + "fn main() {\n"
     "  let docs: [str] = [\"fox\", \"dog\"];\n"
     "  println(len(ragpack_rank(\"fox\", docs, 0)));\n"
     "  println(len(ragpack_rank(\"fox\", docs, -1)));\n"
     "  let r: [int] = ragpack_rank(\"fox dog\", docs, 9);\n"
     "  println(len(r));\n"
     "  println(r[0]);\n"
     "  println(r[1]);\n"
     "  println(len(ragpack_rank(\"fox\", [], 3)));\n}\n",
     "0\n0\n2\n0\n1\n0\n"),
    ("pack builds the exact prompt text",
     IMP + "fn main() {\n"
     "  let docs: [str] = [\"fox jumps high\", \"dog runs fast\", \"cat sleeps\"];\n"
     "  print(ragpack_pack(\"fox dog\", docs, 2, 500));\n}\n",
     "Q: fox dog\nC0: fox jumps high\nC1: dog runs fast\n"),
    ("pack truncates by dropping the lowest-ranked chunk whole",
     IMP + "fn main() {\n"
     "  let docs: [str] = [\"fox jumps high\", \"dog runs fast\", \"cat sleeps\"];\n"
     "  print(ragpack_pack(\"fox dog\", docs, 3, 40));\n}\n",
     "Q: fox dog\nC0: fox jumps high\n"),
    ("pack tiny max_chars truncates the query line itself",
     IMP + "fn main() {\n"
     "  let docs: [str] = [\"fox jumps high\"];\n"
     "  print(ragpack_pack(\"fox dog\", docs, 1, 5));\n}\n",
     "Q: fo"),
    ("pack max_chars <= 0 gives empty string",
     IMP + "fn main() {\n"
     "  let docs: [str] = [\"fox jumps high\"];\n"
     "  print(ragpack_pack(\"fox dog\", docs, 1, 0));\n"
     "  println(\"done\");\n}\n",
     "done\n"),
    ("pack max_chars fitting only the query line drops all chunks",
     IMP + "fn main() {\n"
     "  let docs: [str] = [\"fox jumps high\"];\n"
     "  print(ragpack_pack(\"fox dog\", docs, 1, 11));\n}\n",
     "Q: fox dog\n"),
]


def run(args, cwd):
    env = dict(os.environ)
    env["QASIDA_COMPILER"] = "python"
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=env, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "ragpack_demo.fg")
    r = run([sys.executable, os.path.join(ROOT, "forge.py"), "run", demo],
            ROOT)
    if not check("ragpack demo", r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                 f"(rc={r.returncode} out={r.stdout!r} err={r.stderr[:200]!r})"):
        failures.append("ragpack demo")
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
    # fmt idempotent on both new files.
    for rel in ("forge_lang/stdlib/ragpack.fg", "examples/ragpack_demo.fg"):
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
        c_path = os.path.join(td, "ragpack.c")
        bin_path = os.path.join(td, "ragpack_asan")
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
    print(f"ALL PASS ({1 + len(OK_CASES) + 4 + 1} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
