"""In-memory string buffer v1 (tests/test_stringio_v1.py). Pure Qasida
in forge_lang/stdlib/stringio.fg: write inserts at the cursor and
advances it, seek/truncate move or cut the buffer, readline returns
the line including its newline (or the rest at EOF) with the new
buffer. v1 limits: no read(n) with a byte count (see bytesio.fg
for the byte analogue), no encoding handling.
All expected values were hand-computed before the first Qasida run; the demo
output was cross-checked against the independent Python replica in
~/workspace/blackmoon-iso/daily-20261206/replica_libs06.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "stringio.fg";\n'

DEMO_EXPECTED = 'hello world\n11\nhello Qasidaworld\n12\nabc\n3\naa\n\nbb\n5\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('write at a seeked position inserts', 'import "stringio.fg";\nfn main() {\n  let mut s: Sio = sio_new();\n  s = sio_write(s, "abc");\n  s = sio_seek(s, 1);\n  s = sio_write(s, "X");\n  println(sio_getvalue(s));\n  println(sio_tell(s));\n  let l: SioLine = sio_readline(sio_seek(s, 0));\n  println(l.line);\n  println(sio_tell(l.sio));\n}\n', 'aXbc\n2\naXbc\n4\n'), ('truncate past the end is a no-op', 'import "stringio.fg";\nfn main() {\n  let mut s: Sio = sio_new();\n  s = sio_write(s, "hi");\n  s = sio_truncate(s, 10);\n  println(sio_getvalue(s));\n  println(sio_tell(s));\n  s = sio_seek(s, 2);\n  s = sio_write(s, "!");\n  println(sio_getvalue(s));\n  println(sio_tell(s));\n}\n', 'hi\n2\nhi!\n3\n'), ('readline at EOF is empty and does not move', 'import "stringio.fg";\nfn main() {\n  let mut s: Sio = sio_new();\n  s = sio_write(s, "x");\n  s = sio_seek(s, 1);\n  let l1: SioLine = sio_readline(s);\n  println(len(l1.line));\n  println(sio_tell(l1.sio));\n  let l2: SioLine = sio_readline(l1.sio);\n  println(len(l2.line));\n  println(sio_tell(l2.sio));\n}\n', '0\n1\n0\n1\n')]

# The stringio API reports some errors by fail() (or the compiler
# rejects the program); the check is only that the run fails.
FAIL_CASES = [('seek past the end fails', 'import "stringio.fg";\nfn main() {\n  let mut s: Sio = sio_new();\n  s = sio_write(s, "ab");\n  s = sio_seek(s, 5);\n  println(sio_tell(s));\n}\n'), ('negative truncate fails', 'import "stringio.fg";\nfn main() {\n  let mut s: Sio = sio_new();\n  s = sio_truncate(s, 0 - 1);\n  println(sio_tell(s));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "stringio_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"stringio demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"stringio demo ({mode})")
    if not check("stringio demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("stringio demo parity")
    for name, prog, expected in OK_CASES:
        for mode, prefix in MODES:
            with tempfile.NamedTemporaryFile("w", suffix=".fg",
                                            delete=False, dir=ROOT) as f:
                f.write(prog)
                path = f.name
            try:
                r = run([sys.executable, os.path.join(ROOT, "forge.py")] +
                        prefix + ["run", path], ROOT)
                ok = r.returncode == 0 and r.stdout == expected
                if not check(f"{name} ({mode})", ok,
                             f"(rc={r.returncode} out={r.stdout!r} "
                             f"err={r.stderr[:200]!r})"):
                    failures.append(f"{name} ({mode})")
            finally:
                os.unlink(path)
    for name, prog in FAIL_CASES:
        for mode, prefix in MODES:
            with tempfile.NamedTemporaryFile("w", suffix=".fg",
                                            delete=False, dir=ROOT) as f:
                f.write(prog)
                path = f.name
            try:
                r = run([sys.executable, os.path.join(ROOT, "forge.py")] +
                        prefix + ["run", path], ROOT)
                ok = r.returncode != 0
                if not check(f"{name} ({mode})", ok,
                             f"(rc={r.returncode} out={r.stdout!r} "
                             f"err={r.stderr[:200]!r})"):
                    failures.append(f"{name} ({mode})")
            finally:
                os.unlink(path)
    # fmt idempotent on both new files.
    for rel in ("forge_lang/stdlib/stringio.fg", "examples/stringio_demo.fg"):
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
        c_path = os.path.join(td, "stringio.c")
        bin_path = os.path.join(td, "stringio_asan")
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
            ok = (r.returncode == 0 and r.stdout == DEMO_EXPECTED
                  and "ERROR" not in r.stderr)
            if not check("ASan run clean", ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:300]!r})"):
                failures.append("ASan run")
    if failures:
        print(f"FAILURES: {len(failures)}: {failures}")
        return 1
    total = 18
    print(f"ALL PASS ({total} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
