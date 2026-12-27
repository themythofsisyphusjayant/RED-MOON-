"""Own test: external validation kit v1 (27 Dec 2026).

Checked existing first: docs/BENCHMARKS*.md existed, but no
validation/ kit, no independent task runner, no issue template.
This test checks the kit structure and runs a fast subset
(3 tasks + fuzz with fewer cases) through the repo compiler so
CI stays quick; the full kit is run by validation/run_validation.py
against the installed release.
"""

import json
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KIT = os.path.join(REPO, "validation")
PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS {name}")
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def main():
    for rel in ("README.md", "LIMITATIONS.md", "REVIEWER_GUIDE.md",
                "RESULTS.md", "run_validation.py",
                "fuzz_differential.py", "bench.py", "expected.json",
                os.path.join("known_failures", "README.md")):
        check(f"kit file {rel}", os.path.isfile(os.path.join(KIT, rel)))
    check("issue template", os.path.isfile(os.path.join(
        REPO, ".github", "ISSUE_TEMPLATE", "external_validation.md")))

    with open(os.path.join(KIT, "expected.json"), encoding="utf-8") as fh:
        expected = json.load(fh)
    tasks = sorted(n for n in os.listdir(os.path.join(KIT, "tasks"))
                   if n.endswith(".fg"))
    check("22 tasks", len(tasks) == 22, f"got {len(tasks)}")
    check("expected covers every task",
          sorted(expected) == tasks,
          f"expected={sorted(expected)} tasks={tasks}")
    known = sorted(n for n in os.listdir(
        os.path.join(KIT, "known_failures")) if n.endswith(".fg"))
    check("3 known failures documented", len(known) == 3,
          f"got {known}")

    # Fast subset through the repo Python compiler.
    for name in ("01_fizzbuzz.fg", "09_csv_parse.fg",
                 "22_contracts.fg"):
        proc = subprocess.run(
            [sys.executable, os.path.join(REPO, "forge.py"),
             "--python", "run", os.path.join(KIT, "tasks", name)],
            cwd=REPO, capture_output=True, text=True, timeout=120,
            check=False)
        check(f"task {name} output",
              proc.returncode == 0
              and proc.stdout.strip() == expected[name].strip(),
              f"exit={proc.returncode} out={proc.stdout[:120]!r}")

    # Differential fuzzer logic: case generation is deterministic
    # and Python-side expectations are well-formed.
    sys.path.insert(0, KIT)
    import fuzz_differential
    program, exp = fuzz_differential.build_cases(20261227, 50)
    program2, exp2 = fuzz_differential.build_cases(20261227, 50)
    check("fuzz deterministic", program == program2 and exp == exp2)
    check("fuzz case count", len(exp) == 50)

    print(f"validation kit test: {PASS} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
