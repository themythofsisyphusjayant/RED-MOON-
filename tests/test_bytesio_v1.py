"""In-memory byte buffer v1 (tests/test_bytesio_v1.py). Pure Qasida in
forge_lang/stdlib/bytesio.fg: bytes are [int] 0..255, write inserts
at the cursor, read(n) clamps at the end, seek/truncate mirror
stringio.fg. v1 limits: no readinto / no file backing (see
binio.fg for files).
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

IMP = 'import "bytesio.fg";\n'

DEMO_EXPECTED = '3\n72\n105\n33\n3\n2\n72\n105\n2\n1\n33\n3\n1\n72\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('write at a seeked position inserts', 'import "bytesio.fg";\nfn main() {\n  let mut b: Bio = bio_new();\n  b = bio_write(b, [1, 2, 3]);\n  b = bio_seek(b, 1);\n  b = bio_write(b, [9]);\n  println(len(bio_getvalue(b)));\n  println(bio_getvalue(b)[1]);\n  println(bio_tell(b));\n}\n', '4\n9\n2\n'), ('read past the end clamps, then reads empty', 'import "bytesio.fg";\nfn main() {\n  let mut b: Bio = bio_new();\n  b = bio_write(b, [10, 20]);\n  b = bio_seek(b, 0);\n  let r1: BioRead = bio_read(b, 5);\n  println(len(r1.bytes));\n  println(bio_tell(r1.bio));\n  let r2: BioRead = bio_read(r1.bio, 1);\n  println(len(r2.bytes));\n  println(bio_tell(r2.bio));\n}\n', '2\n2\n0\n2\n'), ('truncate to zero empties the buffer', 'import "bytesio.fg";\nfn main() {\n  let mut b: Bio = bio_new();\n  b = bio_write(b, [7, 8]);\n  b = bio_truncate(b, 0);\n  println(len(bio_getvalue(b)));\n  println(bio_tell(b));\n}\n', '0\n0\n')]

# The bytesio API reports some errors by fail() (or the compiler
# rejects the program); the check is only that the run fails.
FAIL_CASES = [('byte 256 fails', 'import "bytesio.fg";\nfn main() {\n  let mut b: Bio = bio_new();\n  b = bio_write(b, [256]);\n  println(len(bio_getvalue(b)));\n}\n'), ('negative read fails', 'import "bytesio.fg";\nfn main() {\n  let mut b: Bio = bio_new();\n  let r: BioRead = bio_read(b, 0 - 1);\n  println(len(r.bytes));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "bytesio_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"bytesio demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"bytesio demo ({mode})")
    if not check("bytesio demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("bytesio demo parity")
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
    for rel in ("forge_lang/stdlib/bytesio.fg", "examples/bytesio_demo.fg"):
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
        c_path = os.path.join(td, "bytesio.c")
        bin_path = os.path.join(td, "bytesio_asan")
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
