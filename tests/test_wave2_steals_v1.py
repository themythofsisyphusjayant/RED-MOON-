#!/usr/bin/env python3
"""Tests for Wave 2 stdlib additions:
  - forge_lang/stdlib/propcheck_run.fg (callable property tests + binary shrinking)
  - forge_lang/stdlib/structured.fg (structured scope + deterministic race/timeout)

Runs on both compilers (hosted and --python) and checks ASan cleanliness.
"""

import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORGE = os.path.join(ROOT, "forge.py")

PROG = r"""import "propcheck_run.fg";
import "structured.fg";

fn always_nonneg(x: int) -> bool {
    return x * x >= 0;
}

fn under_42(x: int) -> bool {
    return x < 42;
}

fn sum_lt_20(a: int, b: int) -> bool {
    return a + b < 20;
}

fn work_a() -> int { return 11; }
fn work_b() -> int { return 31; }

fn main() -> int {
    let ok: PropResult = pc_for_all_int(17, 200, 0, 1000, always_nonneg);
    println(ok.passed, ok.trials);

    let bad: PropResult = pc_for_all_int(17, 200, 0, 1000, under_42);
    println(bad.passed, bad.shrunk_fail);

    let pair: [int] = pc_for_all_pair(7, 200, 0, 50, sum_lt_20);
    println(pair[0], pair[4] + pair[5]);

    let tasks: [DetTask] = [
        sc_task("primary", 40, 1),
        sc_task("replica", 10, 2),
        sc_task("cache", 10, 3),
    ];
    let r: RaceOutcome = sc_det_race(tasks);
    println(r.winner, r.elapsed_ms, r.value, r.cancelled);

    let t_ok: [int] = sc_det_timeout(sc_task("fast", 10, 99), 25);
    let t_to: [int] = sc_det_timeout(sc_task("slow", 50, 99), 25);
    println(t_ok[0], t_ok[2], t_to[0], t_to[1]);
    println(sc_det_all_done_ms(tasks));

    let s: int = sc_scope_sum([work_a, work_b]);
    println(s);
    return 0;
}
"""

EXPECTED = [
    "true 200",
    "false 42",
    "0 20",
    "replica 10 2 2",
    "0 99 1 25",
    "40",
    "42",
]


def main():
    with tempfile.TemporaryDirectory(prefix="qasida_wave2_") as td:
        p = os.path.join(td, "wave2.fg")
        with open(p, "w", encoding="utf-8") as f:
            f.write(PROG)
        for label, extra in (("hosted", ()), ("python", ("--python",))):
            r = subprocess.run(
                [sys.executable, FORGE, *extra, "run", p],
                cwd=ROOT, capture_output=True, text=True, check=False,
            )
            assert r.returncode == 0, f"{label} failed: {r.stderr}"
            lines = r.stdout.strip().splitlines()
            assert lines == EXPECTED, (label, lines, EXPECTED)
        # ASan check on emitted C
        em = subprocess.run(
            [sys.executable, FORGE, "--python", "emit", p],
            cwd=ROOT, capture_output=True, text=True, check=True,
        )
        cfile = os.path.join(td, "wave2.c")
        bfile = os.path.join(td, "wave2_asan")
        with open(cfile, "w", encoding="utf-8") as f:
            f.write(em.stdout)
        subprocess.run(
            ["cc", "-O1", "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
             cfile, "-o", bfile, "-lm", "-pthread"],
            check=True,
        )
        ra = subprocess.run([bfile], capture_output=True, text=True, check=True)
        assert ra.stdout.strip().splitlines() == EXPECTED, ra.stdout
    print("wave2_steals_v1: all checks passed (hosted + python + ASan)")


if __name__ == "__main__":
    main()
