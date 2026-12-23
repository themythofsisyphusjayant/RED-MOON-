"""Top-500 #87: safe DMA buffers v1 (tests/test_dma_v1.py).
Pure Qasida in forge_lang/stdlib/dma.fg: DMA descriptors
over a [int] memory image, bounds-checked transfers and
fills that return the new image as a value. All expected
values were hand-computed before the first Qasida run; the
demo output was cross-checked against the independent
Python replica in
~/workspace/blackmoon-iso/daily-20261201/replica_irq_dma.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "dma.fg";\n'

DEMO_EXPECTED = ("true\ntrue\ntrue\n1\n2\n3\n1\nfalse\n9\n9\n8\n"
                 "to-device\nfrom-device\nbidirectional\nunknown\n")

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("transfer copies words, source image untouched",
     IMP + "fn main() {\n"
     "  let mem: [int] = [10, 20, 30, 40];\n"
     "  let d = dma_desc_new(0, 2, 2, 0);\n"
     "  let t = dma_transfer(d.1, mem);\n"
     "  println(t.0);\n"
     "  println(t.1[0]);\n"
     "  println(t.1[1]);\n"
     "  println(t.1[2]);\n"
     "  println(t.1[3]);\n"
     "  println(mem[2]);\n}\n",
     "true\n10\n20\n10\n20\n30\n"),
    ("fill writes only the range",
     IMP + "fn main() {\n"
     "  let mem: [int] = [0, 0, 0, 0];\n"
     "  let d = dma_desc_new(0, 1, 2, 0);\n"
     "  let f = dma_fill(d.1, mem, 7);\n"
     "  println(f.0);\n"
     "  println(f.1[0]);\n"
     "  println(f.1[1]);\n"
     "  println(f.1[2]);\n"
     "  println(f.1[3]);\n"
     "  println(mem[1]);\n}\n",
     "true\n0\n7\n7\n0\n0\n"),
    ("overlapping transfer reads the source snapshot",
     IMP + "fn main() {\n"
     "  let mem: [int] = [1, 2, 3, 4];\n"
     "  let d = dma_desc_new(0, 1, 3, 0);\n"
     "  let t = dma_transfer(d.1, mem);\n"
     "  println(t.1[0]);\n"
     "  println(t.1[1]);\n"
     "  println(t.1[2]);\n"
     "  println(t.1[3]);\n}\n",
     "1\n1\n2\n3\n"),
    ("exact-fit transfer is valid, one past is not",
     IMP + "fn main() {\n"
     "  println(dma_valid(dma_desc_new(5, 0, 3, 0).1, 8));\n"
     "  println(dma_valid(dma_desc_new(6, 0, 3, 0).1, 8));\n"
     "  println(dma_valid(dma_desc_new(0, 6, 3, 0).1, 8));\n"
     "  println(dma_valid(dma_desc_new(0, 0, 8, 0).1, 8));\n"
     "  println(dma_valid(dma_desc_new(0, 0, 0, 0).1, 8));\n}\n",
     "true\nfalse\nfalse\ntrue\nfalse\n"),
    ("buf_new rejects bad args and keeps good fields",
     IMP + "fn main() {\n"
     "  println(dma_buf_new(0 - 1, 4, 0).0);\n"
     "  println(dma_buf_new(0, 0, 0).0);\n"
     "  println(dma_buf_new(0, 4, 3).0);\n"
     "  let b = dma_buf_new(2, 4, 2);\n"
     "  println(b.0);\n"
     "  let buf: DmaBuf = b.1;\n"
     "  println(buf.base);\n"
     "  println(buf.len);\n"
     "  println(buf.dir);\n}\n",
     "false\nfalse\nfalse\ntrue\n2\n4\n2\n"),
    ("mark_done sets the flag, new descriptors are not done",
     IMP + "fn main() {\n"
     "  let d = dma_desc_new(0, 4, 3, 1);\n"
     "  let desc: DmaDesc = d.1;\n"
     "  println(desc.done);\n"
     "  let done: DmaDesc = dma_mark_done(desc);\n"
     "  println(done.done);\n"
     "  println(done.src);\n"
     "  println(done.dst);\n"
     "  println(done.len);\n"
     "  println(done.dir);\n}\n",
     "false\ntrue\n0\n4\n3\n1\n"),
]

# The DMA API reports errors as values (bool), never by fail().
FAIL_CASES = []

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "dma_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"dma demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"dma demo ({mode})")
    if not check("dma demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("dma demo parity")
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
    for rel in ("forge_lang/stdlib/dma.fg", "examples/dma_demo.fg"):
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
        c_path = os.path.join(td, "dma.c")
        bin_path = os.path.join(td, "dma_asan")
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
