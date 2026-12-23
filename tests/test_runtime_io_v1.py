"""read_line full-input (audit item B): the old forge_read_line used
a static 8 KiB fgets buffer, silently splitting or truncating any
line longer than 8 KiB. The new version reads until '\\n' or EOF
into a growing buffer.

Runs the program through the PYTHON compiler (`forge.py --python
run`): the shipped hosted binary predates the fix and gets the new
runtime only when it is rebuilt, so the hosted path is covered by
the rebuild, not here.

Run: python3 tests/test_runtime_io_v1.py
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

PROG = """fn main() {
    let a = read_line();
    println(len(a));
    let b = read_line();
    println(len(b));
    let c = read_line();
    println(len(c));
    let d = read_line();
    println(len(d));
}
"""

# 20,000-char line (well past the old 8 KiB buffer), a short line, a
# CRLF line (trailing \\r must be stripped), and a final line with no
# trailing newline (EOF terminates it).
STDIN = ("x" * 20000 + "\n" + "hello\n" + "hi\r\n" + "abc")
EXPECTED = "20000\n5\n2\n3\n"


def main():
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "rl.fg")
        with open(p, "w", encoding="utf-8") as f:
            f.write(PROG)
        r = subprocess.run(
            [sys.executable, os.path.join(ROOT, "forge.py"), "--python",
             "run", p],
            cwd=ROOT, input=STDIN, capture_output=True, text=True,
            timeout=120, check=False)
        if r.returncode != 0:
            print(f"FAIL: program exited {r.returncode}: {r.stderr.strip()}")
            return 1
        if r.stdout != EXPECTED:
            print(f"FAIL: got {r.stdout!r}, want {EXPECTED!r}")
            return 1
        # The old buffer would have returned 8191 for the first line
        # and the remainder of it for the second; the exact lengths
        # above already pin the fix, but assert the boundary too.
        p2 = os.path.join(td, "rl2.fg")
        with open(p2, "w", encoding="utf-8") as f:
            f.write("fn main() {\n    let a = read_line();\n    println(len(a));\n}\n")
        r2 = subprocess.run(
            [sys.executable, os.path.join(ROOT, "forge.py"), "--python",
             "run", p2],
            cwd=ROOT, input="y" * 8192 + "\n", capture_output=True,
            text=True, timeout=120, check=False)
        if r2.returncode != 0 or r2.stdout != "8192\n":
            print(f"FAIL: 8192-char boundary: rc={r2.returncode} "
                  f"out={r2.stdout!r} err={r2.stderr.strip()}")
            return 1
    print("PASS: read_line returns full lines (20000, 8192, CRLF, EOF)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
