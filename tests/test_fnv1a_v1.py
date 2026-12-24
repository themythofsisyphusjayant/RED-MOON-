"""Library daily-ten 23 Dec 2026: fnv1a v1 (tests/test_fnv1a_v1.py).
Pure Qasida in forge_lang/stdlib/fnv1a.fg: FNV-1a 32-bit hash over bytes/strings with incremental update.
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

IMP = 'import "fnv1a.fg";\n'

DEMO_EXPECTED = '2166136261\n3826002220\n3214735720\n3826002220\n3214735720\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('known vectors', 'import "fnv1a.fg";\nfn main() {\n  println(fnv1a32_of_str(""));\n  println(fnv1a32_of_str("a"));\n  println(fnv1a32_of_str("foobar"));\n}\n', '2166136261\n3826002220\n3214735720\n'), ('bytes match string', 'import "fnv1a.fg";\nfn main() {\n  println(fnv1a32_of_bytes([97, 98, 99]));\n  println(fnv1a32_of_str("abc"));\n}\n', '440920331\n440920331\n'), ('incremental equals one-shot', 'import "fnv1a.fg";\nfn main() {\n  println(fnv1a32_update(fnv1a32_of_str("foo"), fnv1a_str_bytes("bar")));\n}\n', '3214735720\n'), ('empty update is identity', 'import "fnv1a.fg";\nfn main() {\n  println(fnv1a32_update(2166136261, []));\n}\n', '2166136261\n')]

# The fnv1a API reports these errors by fail().
FAIL_CASES = [('byte out of range fails', 'import "fnv1a.fg";\nfn main() {\n  println(fnv1a32_of_bytes([256]));\n}\n'), ('hash out of range fails', 'import "fnv1a.fg";\nfn main() {\n  println(fnv1a32_update(4294967296, [97]));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, check=False, cwd=cwd, capture_output=True, text=True)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "fnv1a_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"fnv1a demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"fnv1a demo ({mode})")
    if not check("fnv1a demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("fnv1a demo parity")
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
    for rel in ("forge_lang/stdlib/fnv1a.fg", "examples/fnv1a_demo.fg"):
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
        c_path = os.path.join(td, "fnv1a.c")
        bin_path = os.path.join(td, "fnv1a_asan")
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
