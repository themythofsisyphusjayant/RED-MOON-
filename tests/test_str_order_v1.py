#!/usr/bin/env python3
"""Verify string ordering operators (<, <=, >, >=) on both Python and hosted compilers."""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORGE = os.path.join(ROOT, "forge.py")

SRC = """
fn main() -> int {
    println("a" < "b");
    println("b" < "a");
    println("a" <= "a");
    println("abc" <= "abd");
    println("b" > "a");
    println("a" > "b");
    println("a" >= "a");
    println("" < "a");
    println("a" + "b" < "ac");
    return 0;
}
"""

WANT = "true\nfalse\ntrue\ntrue\ntrue\nfalse\ntrue\ntrue\ntrue\n"


def main():
    with tempfile.TemporaryDirectory(prefix="qasida_strord_") as td:
        p = os.path.join(td, "s.fg")
        with open(p, "w", encoding="utf-8") as f:
            f.write(SRC)
        for label, extra in [("python", ["--python"]), ("hosted", [])]:
            r = subprocess.run([sys.executable, FORGE, *extra, "run", p],
                               capture_output=True, text=True, cwd=ROOT, check=False)
            assert r.returncode == 0, f"{label} failed: {r.stderr}"
            assert r.stdout == WANT, f"{label} wrong stdout: {r.stdout!r}"
            print(f"PASS: str < <= > >= ({label})")
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
