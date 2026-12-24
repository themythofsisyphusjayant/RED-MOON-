"""Library daily-ten 23 Dec 2026: varint v1 (tests/test_varint_v1.py).
Pure Qasida in forge_lang/stdlib/varint.fg: unsigned LEB128 varint encode/decode/size.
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

IMP = 'import "varint.fg";\n'

DEMO_EXPECTED = '0\n172\n2\n128\n128\n1\n300\n2\n3\n34359738368\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('known encodings', 'import "varint.fg";\nfn main() {\n  let a: [int] = varint_encode(300);\n  println(a[0]);\n  println(a[1]);\n  let b: [int] = varint_encode(16384);\n  println(len(b));\n  println(b[0]);\n  println(b[2]);\n}\n', '172\n2\n3\n128\n1\n'), ('boundaries', 'import "varint.fg";\nfn main() {\n  println(varint_encode(0)[0]);\n  println(varint_encode(127)[0]);\n  let c: [int] = varint_encode(128);\n  println(c[0]);\n  println(c[1]);\n}\n', '0\n127\n128\n1\n'), ('decode reports consumed', 'import "varint.fg";\nfn main() {\n  let d = varint_decode([128, 1, 7, 7]);\n  println(d.0);\n  println(d.1);\n}\n', '128\n2\n'), ('large round trip and size', 'import "varint.fg";\nfn main() {\n  println(varint_decode(varint_encode(9223372036854775807)).0);\n  println(varint_size(9223372036854775807));\n  println(varint_size(0));\n}\n', '9223372036854775807\n9\n1\n')]

# The varint API reports these errors by fail().
FAIL_CASES = [('negative encode fails', 'import "varint.fg";\nfn main() {\n  println(len(varint_encode(0 - 1)));\n}\n'), ('truncated decode fails', 'import "varint.fg";\nfn main() {\n  println(varint_decode([172]).0);\n}\n'), ('empty decode fails', 'import "varint.fg";\nfn main() {\n  println(varint_decode([]).0);\n}\n'), ('over-long decode fails', 'import "varint.fg";\nfn main() {\n  println(varint_decode([128, 128, 128, 128, 128, 128, 128, 128, 128, 1]).0);\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, check=False, cwd=cwd, capture_output=True, text=True)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "varint_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"varint demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"varint demo ({mode})")
    if not check("varint demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("varint demo parity")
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
    for rel in ("forge_lang/stdlib/varint.fg", "examples/varint_demo.fg"):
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
        c_path = os.path.join(td, "varint.c")
        bin_path = os.path.join(td, "varint_asan")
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
