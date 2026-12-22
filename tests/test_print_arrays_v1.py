#!/usr/bin/env python3
"""Primitive array printing in print()/println() — both compilers."""

import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]

PROG = """fn main() -> int {
    let ints: [int] = [1, 2, 3];
    let floats: [float] = [1.5, 2.0, 3.25];
    let bools: [bool] = [true, false, true];
    let strs: [str] = ["a", "bb"];
    let empty: [int] = [];
    println(ints);
    println("f=", floats, "b=", bools);
    println(strs);
    println(empty);
    println([10, 20]);
    print(ints);
    println("!");
    return 0;
}
"""

EXPECTED = (
    "[1, 2, 3]\n"
    "f= [1.5, 2, 3.25] b= [true, false, true]\n"
    '["a", "bb"]\n'
    "[]\n"
    "[10, 20]\n"
    "[1, 2, 3]!\n"
)


def main():
    failures = []
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "print_arr.fg")
        with open(p, "w", encoding="utf-8") as f:
            f.write(PROG)
        for label, extra in (("python", ["--python"]), ("hosted", [])):
            r = subprocess.run(FORGE + extra + ["run", p],
                               capture_output=True, text=True, cwd=ROOT, check=False)
            if r.returncode != 0 or r.stdout != EXPECTED:
                failures.append(f"{label}: rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
                print(f"FAIL {label}: rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
            else:
                print(f"PASS {label}: exact output")
        # Byte-identical emit between Python and hosted for array println.
        ep = subprocess.run(FORGE + ["--python", "emit", p],
                            capture_output=True, text=True, cwd=ROOT, check=False)
        eh = subprocess.run(FORGE + ["emit", p],
                            capture_output=True, text=True, cwd=ROOT, check=False)
        if ep.returncode != 0 or eh.returncode != 0 or ep.stdout != eh.stdout:
            failures.append("emit parity mismatch")
            print(f"FAIL emit parity: py_rc={ep.returncode} h_rc={eh.returncode}")
        else:
            print(f"PASS emit parity: byte-identical ({len(ep.stdout)} bytes)")
    if failures:
        print(f"FAILURES: {failures}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
