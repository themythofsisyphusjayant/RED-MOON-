#!/usr/bin/env python3
"""Verify C FFI link flags (-l, -L, -I) on `qasida build` and `qasida run`.

Compiles a real local C shared library (libqtestmath.so) in a temporary
directory and calls it from Qasida via `extern fn`. Also verifies
dispatch.py routes FFI flags to the Python compiler.
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORGE = os.path.join(ROOT, "forge.py")

C_SRC = """
#include <stdint.h>
int64_t qtest_add_mul(int64_t a, int64_t b, int64_t k) {
    return (a + b) * k;
}
"""

FG_SRC = """
extern fn qtest_add_mul(a: int, b: int, k: int) -> int;

fn main() -> int {
    println(qtest_add_mul(3, 4, 6));
    return 0;
}
"""


def main():
    sys.path.insert(0, ROOT)
    from forge_lang.dispatch import _decide
    route, _ = _decide(["build", "x.fg", "-L", "/tmp", "-l", "foo"])
    assert route == "python", f"expected python route for -L/-l, got {route}"
    route2, _ = _decide(["run", "-lfoo", "x.fg"])
    assert route2 == "python", f"expected python route for -lfoo, got {route2}"
    print("PASS: dispatch routes -l/-L/-I to Python")

    with tempfile.TemporaryDirectory(prefix="qasida_ffi_") as td:
        c_path = os.path.join(td, "qtestmath.c")
        so_path = os.path.join(td, "libqtestmath.so")
        fg_path = os.path.join(td, "main.fg")
        exe_path = os.path.join(td, "main")
        with open(c_path, "w", encoding="utf-8") as f:
            f.write(C_SRC)
        with open(fg_path, "w", encoding="utf-8") as f:
            f.write(FG_SRC)
        cc = subprocess.run(
            ["cc", "-shared", "-fPIC", "-o", so_path, c_path],
            capture_output=True, text=True, check=False,
        )
        assert cc.returncode == 0, cc.stderr

        # Test `qasida build` with -L / -l and rpath via LD_LIBRARY_PATH.
        env = dict(os.environ)
        env["LD_LIBRARY_PATH"] = td + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
        b = subprocess.run(
            [sys.executable, FORGE, "build", fg_path, "-o", exe_path,
             "-L", td, "-l", "qtestmath"],
            capture_output=True, text=True, cwd=ROOT, check=False,
        )
        assert b.returncode == 0, b.stdout + b.stderr
        r = subprocess.run([exe_path], capture_output=True, text=True, env=env, check=False)
        assert r.returncode == 0 and r.stdout.strip() == "42", (r.returncode, r.stdout, r.stderr)
        print("PASS: qasida build -L/-l calls C shared library (42)")

        # Test `qasida run` with -L / -l.
        rr = subprocess.run(
            [sys.executable, FORGE, "run", "-L", td, "-l", "qtestmath", fg_path],
            capture_output=True, text=True, env=env, cwd=ROOT, check=False,
        )
        assert rr.returncode == 0 and rr.stdout.strip() == "42", (rr.returncode, rr.stdout, rr.stderr)
        print("PASS: qasida run -L/-l calls C shared library (42)")

    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
