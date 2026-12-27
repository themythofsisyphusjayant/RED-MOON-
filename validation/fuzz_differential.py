#!/usr/bin/env python3
"""Seeded differential check: Qasida vs Python.

Generates one Qasida program evaluating many seeded arithmetic,
string and list cases, computes the same cases in Python, and
compares line by line. Operands are kept small and positive so
checked-arithmetic aborts and negative-modulo semantics do not
mask real mismatches; those semantics are documented in
LIMITATIONS.md instead.

Usage: python3 validation/fuzz_differential.py [--seed N] [--cases N]
Exit code 0 only if every case matches.
"""

import argparse
import os
import random
import shutil
import subprocess
import sys
import tempfile


def build_cases(seed, count):
    rng = random.Random(seed)
    q_lines, expected = [], []
    for _ in range(count):
        kind = rng.randrange(4)
        if kind == 0:  # integer arithmetic
            a, b = rng.randrange(1, 500), rng.randrange(1, 97)
            op = rng.choice(["+", "-", "*", "/", "%"])
            if op == "-" and a < b:
                a, b = b, a
            q_lines.append(f"    println({a} {op} {b});")
            expected.append(str({
                "+": a + b, "-": a - b, "*": a * b,
                "/": a // b, "%": a % b,
            }[op]))
        elif kind == 1:  # comparisons and logic
            a, b = rng.randrange(0, 100), rng.randrange(0, 100)
            q_lines.append(
                f"    println({a} < {b}, {a} == {b}, {a} >= {b});")
            expected.append(
                f"{str(a < b).lower()} {str(a == b).lower()} "
                f"{str(a >= b).lower()}")
        elif kind == 2:  # strings
            word = "".join(rng.choice("abcdefg")
                           for _ in range(rng.randrange(2, 9)))
            cut = rng.randrange(1, len(word) + 1)
            q_lines.append(
                f'    println(len("{word}"), substr("{word}", 0, {cut}), '
                f'"{word}" == "{word}");')
            expected.append(f"{len(word)} {word[:cut]} true")
        else:  # list sum / max via loop in generated code is heavy;
            # use literal array length and indexing instead
            xs = [rng.randrange(0, 50) for _ in range(5)]
            idx = rng.randrange(5)
            lit = ", ".join(str(x) for x in xs)
            q_lines.append(
                f"    println(len([{lit}]), [{lit}][{idx}]);")
            expected.append(f"5 {xs[idx]}")
    program = "fn main() -> int {\n" + "\n".join(q_lines) + \
        "\n    return 0;\n}\n"
    return program, expected


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=20261227)
    parser.add_argument("--cases", type=int, default=200)
    args = parser.parse_args()

    exe = os.environ.get("QASIDA") or shutil.which("qasida")
    if not exe:
        print("FAIL: `qasida` not found. Run: pip install qasida==3.0.0")
        return 2
    program, expected = build_cases(args.seed, args.cases)
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "fuzz_cases.fg")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(program)
        proc = subprocess.run([exe, "run", path], capture_output=True,
                              text=True, timeout=120, check=False)
    if proc.returncode != 0:
        print(f"FAIL: qasida exited {proc.returncode}: "
              f"{proc.stderr.strip()[:300]}")
        return 1
    got = proc.stdout.strip().splitlines()
    mismatches = [(i, e, g) for i, (e, g) in
                  enumerate(zip(expected, got)) if e != g]
    if len(got) != len(expected):
        print(f"FAIL: expected {len(expected)} lines, got {len(got)}")
        return 1
    for i, e, g in mismatches[:10]:
        print(f"MISMATCH case {i}: python={e!r} qasida={g!r}")
    print(f"differential: {args.cases - len(mismatches)}/{args.cases} "
          f"match (seed {args.seed})")
    return 0 if not mismatches else 1


if __name__ == "__main__":
    sys.exit(main())
