#!/usr/bin/env python3
"""Verify opt-in `qasida run --fat-strings` / `emit --fat-strings` (24B SSO, NUL-safe)."""

import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORGE = os.path.join(ROOT, "forge.py")

PROG = r"""
fn greet(a: str, b: str) -> str {
    return a + b;
}

fn main() -> int {
    let s: str = "ab\0cd";
    let t: str = "ab\0ce";
    let u: str = "नमस्ते";
    let j: str = greet("ab\0", "cd");
    let sub: str = substr(s, 3, 2);
    println("nul_len=", len(s));
    println("utf8_bytes=", len(u));
    println("eq_same=", s == j);
    println("eq_diff=", s == t);
    println("sub=", sub);
    println("sub_len=", len(sub));
    return 0;
}
"""


def main() -> None:
    with tempfile.TemporaryDirectory() as td:
        fp = os.path.join(td, "fstr_demo.fg")
        with open(fp, "w", encoding="utf-8") as f:
            f.write(PROG)

        # 1. End-to-end `forge.py run --fat-strings`
        r = subprocess.run(
            [sys.executable, FORGE, "run", "--fat-strings", fp],
            capture_output=True, text=True, check=False,
        )
        assert r.returncode == 0, f"rc={r.returncode}\nstderr={r.stderr}"
        expected = (
            "nul_len= 5\n"
            "utf8_bytes= 18\n"
            "eq_same= true\n"
            "eq_diff= false\n"
            "sub= cd\n"
            "sub_len= 2\n"
        )
        assert r.stdout == expected, f"got:\n{r.stdout!r}\nwant:\n{expected!r}"

        # 2. Standalone `emit --fat-strings` compiled with ASan + UBSan + -Wpedantic
        re = subprocess.run(
            [sys.executable, FORGE, "emit", "--fat-strings", fp],
            capture_output=True, text=True, check=True,
        )
        cpath = os.path.join(td, "out.c")
        exe = os.path.join(td, "out")
        with open(cpath, "w", encoding="utf-8") as f:
            f.write(re.stdout)
        subprocess.run(
            ["cc", "-O2", "-std=c11", "-fsanitize=address,undefined", "-Wall", "-Wextra", "-Wpedantic", cpath, "-o", exe],
            check=True,
        )
        ra = subprocess.run([exe], capture_output=True, text=True, check=True)
        assert ra.stdout == expected, ra.stdout

        # 3. Phase 2b: for-range, break/continue, div/mod, leak-free heap concat/print/len
        p2b = os.path.join(td, "fstr_p2b.fg")
        with open(p2b, "w", encoding="utf-8") as f:
            f.write(r"""
fn main() -> int {
    let mut sum: int = 0;
    for i in 0..10 {
        if i % 2 == 0 {
            continue;
        }
        if i == 9 {
            break;
        }
        sum = sum + i;
    }
    let mut s: str = "x";
    for j in 0..12 {
        s = s + "abc";
    }
    println("sum=", sum, "div=", 17 / 5, "mod=", 17 % 5);
    println("heap_len=", len(s));
    println("tmp_len=", len(s + "!!"));
    println("tmp_print=", "hi:" + s);
    return 0;
}
""")
        r2 = subprocess.run(
            [sys.executable, FORGE, "emit", "--fat-strings", p2b],
            capture_output=True, text=True, check=True,
        )
        c2 = os.path.join(td, "out2.c")
        e2 = os.path.join(td, "out2")
        with open(c2, "w", encoding="utf-8") as f:
            f.write(r2.stdout)
        subprocess.run(
            ["cc", "-O2", "-std=c11", "-fsanitize=address,undefined", "-Wall", "-Wextra", "-Wpedantic", c2, "-o", e2],
            check=True,
        )
        ra2 = subprocess.run([e2], capture_output=True, text=True, check=True)
        want2 = (
            "sum= 16 div= 3 mod= 2\n"
            "heap_len= 37\n"
            "tmp_len= 39\n"
            "tmp_print= hi:xabcabcabcabcabcabcabcabcabcabcabcabc\n"
        )
        assert ra2.stdout == want2, f"got:\n{ra2.stdout!r}\nwant:\n{want2!r}"

        # 4. Unsupported construct fails cleanly with named error
        bad = os.path.join(td, "bad.fg")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("struct S { x: int; }\nfn main() -> int { return 0; }\n")
        rb = subprocess.run(
            [sys.executable, FORGE, "emit", "--fat-strings", bad],
            capture_output=True, text=True, check=False,
        )
        assert rb.returncode != 0
        assert "--fat-strings v2" in rb.stderr, rb.stderr

    print("fat_strings_cli_v1: PASS (Phase 2b leak-free + len('ab\\0cd')==5, ASan+UBSan+-Wpedantic clean)")


if __name__ == "__main__":
    main()
