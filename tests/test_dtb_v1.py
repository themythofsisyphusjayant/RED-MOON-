"""Top-500 #88: device-tree parsing v1 (tests/test_dtb_v1.py).
Pure Qasida in forge_lang/stdlib/dtb.fg: FDT header parse,
structure-block token walk, node/property lookup by byte
name, u32 property reads. The fixture DTB (root with
#address-cells=2, #size-cells=1; child "cpu" with reg=7)
was built by the independent Python replica in
~/workspace/blackmoon-iso/daily-20261201/replica_dtb.py,
which also produced every expected value below. Every
case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "dtb.fg";\n'
FIXTURE = """[
    208, 13, 254, 237, 0, 0, 0, 163, 0, 0, 0, 56, 0, 0, 0, 132,
    0, 0, 0, 40, 0, 0, 0, 17, 0, 0, 0, 16, 0, 0, 0, 0,
    0, 0, 0, 31, 0, 0, 0, 76, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0,
    0, 0, 0, 3, 0, 0, 0, 4, 0, 0, 0, 0, 0, 0, 0, 2,
    0, 0, 0, 3, 0, 0, 0, 4, 0, 0, 0, 15, 0, 0, 0, 1,
    0, 0, 0, 1, 99, 112, 117, 0, 0, 0, 0, 3, 0, 0, 0, 4,
    0, 0, 0, 27, 0, 0, 0, 7, 0, 0, 0, 2, 0, 0, 0, 2,
    0, 0, 0, 9, 35, 97, 100, 100, 114, 101, 115, 115, 45, 99, 101, 108,
    108, 115, 0, 35, 115, 105, 122, 101, 45, 99, 101, 108, 108, 115, 0, 114,
    101, 103, 0
]"""
ADDR_CELLS = "[35, 97, 100, 100, 114, 101, 115, 115, 45, 99, 101, 108, 108, 115]"
SIZE_CELLS = "[35, 115, 105, 122, 101, 45, 99, 101, 108, 108, 115]"
REG = "[114, 101, 103]"
CPU = "[99, 112, 117]"
MISSING = "[109, 105, 115, 115, 105, 110, 103]"

DEMO_EXPECTED = "true\n17\n163\n56\n132\n2\n3\ntrue\n2\ntrue\n7\nfalse\n0\n"

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("u32be reads big-endian, 0 out of range",
     IMP + "fn main() {\n"
     "  let b: [int] = " + FIXTURE + ";\n"
     "  println(dtb_u32be(b, 0));\n"
     "  println(dtb_u32be(b, 4));\n"
     "  println(dtb_u32be(b, 20));\n"
     "  println(dtb_u32be(b, 1000));\n"
     "  println(dtb_u32be(b, 0 - 4));\n}\n",
     "3490578157\n163\n17\n0\n0\n"),
    ("bad magic rejected",
     IMP + "fn main() {\n"
     "  let b: [int] = [0, 13, 254, 237, 0, 0, 0, 163];\n"
     "  println(dtb_parse(b).0);\n"
     "  println(dtb_magic_ok(b));\n"
     "  let c: [int] = [208, 13, 254, 237];\n"
     "  println(dtb_magic_ok(c));\n}\n",
     "false\nfalse\ntrue\n"),
    ("short buffer rejected",
     IMP + "fn main() {\n"
     "  let b: [int] = [208, 13];\n"
     "  println(dtb_parse(b).0);\n"
     "  println(dtb_parse([]).0);\n}\n",
     "false\nfalse\n"),
    ("find_prop reports value offset and length",
     IMP + "fn main() {\n"
     "  let b: [int] = " + FIXTURE + ";\n"
     "  let p = dtb_parse(b);\n"
     "  let d: Dtb = p.1;\n"
     "  let a = dtb_find_prop(b, d, [], " + SIZE_CELLS + ");\n"
     "  println(a.0);\n"
     "  println(a.1);\n"
     "  println(a.2);\n"
     "  let r = dtb_find_prop(b, d, " + CPU + ", " + REG + ");\n"
     "  println(r.0);\n"
     "  println(r.1);\n"
     "  println(r.2);\n"
     "  let m = dtb_find_prop(b, d, " + CPU + ", " + MISSING + ");\n"
     "  println(m.0);\n"
     "  println(m.1);\n"
     "  println(m.2);\n}\n",
     "true\n92\n4\ntrue\n116\n4\nfalse\n0\n0\n"),
    ("prop_u32 missing returns false, root cells read back",
     IMP + "fn main() {\n"
     "  let b: [int] = " + FIXTURE + ";\n"
     "  let p = dtb_parse(b);\n"
     "  let d: Dtb = p.1;\n"
     "  let s = dtb_prop_u32(b, d, [], " + SIZE_CELLS + ");\n"
     "  println(s.0);\n"
     "  println(s.1);\n"
     "  let m = dtb_prop_u32(b, d, " + CPU + ", " + MISSING + ");\n"
     "  println(m.0);\n"
     "  println(m.1);\n}\n",
     "true\n1\nfalse\n0\n"),
    ("corrupt structure token fails the count with -1",
     IMP + "fn main() {\n"
     "  let b: [int] = [208, 13, 254, 237, 0, 0, 0, 64, 0, 0, 0, 56, 0, 0, 0, 64, 0, 0, 0, 40, 0, 0, 0, 17, 0, 0, 0, 16, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 8, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 77, 0, 0, 0, 0];\n"
     "  let p = dtb_parse(b);\n"
     "  println(p.0);\n"
     "  let d: Dtb = p.1;\n"
     "  println(dtb_count_nodes(b, d));\n"
     "  println(dtb_count_props(b, d));\n}\n",
     "true\n-1\n-1\n"),
]

# The DTB API reports errors as values, never by fail().
FAIL_CASES = []

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "dtb_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"dtb demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"dtb demo ({mode})")
    if not check("dtb demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("dtb demo parity")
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
    for rel in ("forge_lang/stdlib/dtb.fg", "examples/dtb_demo.fg"):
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
        c_path = os.path.join(td, "dtb.c")
        bin_path = os.path.join(td, "dtb_asan")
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
