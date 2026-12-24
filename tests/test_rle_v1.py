"""Library daily-ten 23 Dec 2026: rle v1 (tests/test_rle_v1.py).
Pure Qasida in forge_lang/stdlib/rle.fg: byte-pair run-length encode/decode.
All expected values are known vectors / hand-computed
before the first Qasida run. Every case runs under BOTH
compilers (hosted + python), mirroring test_flock_v1.py.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "rle.fg";\n'

DEMO_EXPECTED = '3\n7\n2\n9\n1\n7\n3\n7\n7\n7\n9\n9\n7\n0\n0\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('basic runs', 'import "rle.fg";\nfn main() {\n  let e: [int] = rle_encode_bytes([5, 5, 5, 5, 2, 2, 9]);\n  println(len(e));\n  println(e[0]);\n  println(e[1]);\n  println(e[4]);\n  println(e[5]);\n}\n', '6\n4\n5\n1\n9\n'), ('round trip', 'import "rle.fg";\nfn main() {\n  let d: [int] = rle_decode_bytes(rle_encode_bytes([1, 1, 2, 3, 3, 3]));\n  println(len(d));\n  println(d[0]);\n  println(d[5]);\n}\n', '6\n1\n3\n'), ('empty both ways', 'import "rle.fg";\nfn main() {\n  println(len(rle_encode_bytes([])));\n  println(len(rle_decode_bytes([])));\n  println(rle_run_count([]));\n}\n', '0\n0\n0\n'), ('alternating bytes', 'import "rle.fg";\nfn main() {\n  println(rle_run_count(rle_encode_bytes([1, 2, 1, 2])));\n}\n', '4\n')]

# The rle API reports these errors by fail().
FAIL_CASES = [('odd length decode fails', 'import "rle.fg";\nfn main() {\n  println(len(rle_decode_bytes([3])));\n}\n'), ('zero count fails', 'import "rle.fg";\nfn main() {\n  println(len(rle_decode_bytes([0, 7])));\n}\n'), ('byte out of range fails', 'import "rle.fg";\nfn main() {\n  println(len(rle_encode_bytes([256])));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, check=False, cwd=cwd, capture_output=True, text=True)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "rle_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"rle demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"rle demo ({mode})")
    if not check("rle demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("rle demo parity")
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
    for rel in ("forge_lang/stdlib/rle.fg", "examples/rle_demo.fg"):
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
        c_path = os.path.join(td, "rle.c")
        bin_path = os.path.join(td, "rle_asan")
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
    total = (2 + 1 + len(OK_CASES) * 2 + len(FAIL_CASES) * 2 + 4 + 1)
    print(f"ALL PASS ({total} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
