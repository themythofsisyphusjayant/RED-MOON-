"""Top-500 #86: page-table helpers v1 (tests/test_pagetable_v1.py).
Pure Qasida in forge_lang/stdlib/pagetable.fg: a flat single-level
page table in the RISC-V Sv39 flavour — map, unmap, protect and
translate pages, with permission checks, over a [int] entry array.
All expected values were hand-computed before the first Qasida run.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "pagetable.fg";\n'

DEMO_EXPECTED = ("0\n0\n1\n32768\n32772\nr-x\n0\n0\n0\n3\n40960\n"
                 "rw-\n0\n0\n1\n0\n2\nfalse\n-1\n")

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("map then translate, offsets preserved",
     IMP + "fn main() {\n"
     "  let t = pt_new();\n"
     "  let m = pt_map(t, 4096, 32768, 10);\n"
     "  println(m.0);\n"
     "  let t1: PageTable = m.1;\n"
     "  println(pt_translate(t1, 4096));\n"
     "  println(pt_translate(t1, 5000));\n"
     "  println(pt_translate(t1, 8192));\n"
     "  println(pt_translate(t1, 4097));\n"
     "  println(pt_translate(t1, 2097152));\n"
     "  println(pt_translate(t1, 0 - 4096));\n}\n",
     "0\n32768\n33672\n-1\n32769\n-2\n-2\n"),
    ("double map rejected, original entry kept",
     IMP + "fn main() {\n"
     "  let t = pt_new();\n"
     "  let m1 = pt_map(t, 4096, 32768, 6);\n"
     "  println(m1.0);\n"
     "  let t1: PageTable = m1.1;\n"
     "  let m2 = pt_map(t1, 4096, 40960, 10);\n"
     "  println(m2.0);\n"
     "  println(pt_translate(t1, 4096));\n"
     "  println(pt_count(t1));\n}\n",
     "0\n-4\n32768\n1\n"),
    ("unaligned va/pa and bad flags rejected",
     IMP + "fn main() {\n"
     "  let t = pt_new();\n"
     "  println(pt_map(t, 4097, 32768, 6).0);\n"
     "  println(pt_map(t, 4096, 32769, 6).0);\n"
     "  println(pt_map(t, 4096, 0 - 4096, 6).0);\n"
     "  println(pt_map(t, 4096, 32768, 4).0);\n"
     "  println(pt_map(t, 4096, 32768, 256).0);\n"
     "  println(pt_map(t, 4096, 32768, 0 - 1).0);\n"
     "  println(pt_map(t, 2097152, 32768, 6).0);\n"
     "  println(pt_map(t, 0 - 4096, 32768, 6).0);\n"
     "  println(pt_count(t));\n}\n",
     "-1\n-2\n-2\n-5\n-5\n-5\n-3\n-3\n0\n"),
    ("unmap frees the slot and drops the count",
     IMP + "fn main() {\n"
     "  let t = pt_new();\n"
     "  let m1 = pt_map(t, 4096, 32768, 6);\n"
     "  let t1: PageTable = m1.1;\n"
     "  let m2 = pt_map(t1, 8192, 36864, 6);\n"
     "  let t2: PageTable = m2.1;\n"
     "  println(pt_count(t2));\n"
     "  let u1 = pt_unmap(t2, 4096);\n"
     "  println(u1.0);\n"
     "  let t3: PageTable = u1.1;\n"
     "  println(pt_count(t3));\n"
     "  println(pt_is_mapped(t3, 4096));\n"
     "  println(pt_translate(t3, 4096));\n"
     "  println(pt_is_mapped(t3, 8192));\n"
     "  let u2 = pt_unmap(t3, 4096);\n"
     "  println(u2.0);\n"
     "  println(pt_unmap(t3, 4097).0);\n"
     "  println(pt_unmap(t3, 2097152).0);\n}\n",
     "2\n0\n1\nfalse\n-1\ntrue\n-3\n-1\n-2\n"),
    ("protect changes permissions, keeps the page",
     IMP + "fn main() {\n"
     "  let t = pt_new();\n"
     "  let m1 = pt_map(t, 4096, 32768, 6);\n"
     "  let t1: PageTable = m1.1;\n"
     "  let p1 = pt_protect(t1, 4096, 2);\n"
     "  println(p1.0);\n"
     "  let t2: PageTable = p1.1;\n"
     "  println(pt_check(t2, 4096, 1));\n"
     "  println(pt_check(t2, 4096, 0));\n"
     "  println(pt_translate(t2, 4096));\n"
     "  println(pt_flags(t2, 4096));\n"
     "  println(pt_count(t2));\n"
     "  let p2 = pt_protect(t2, 8192, 2);\n"
     "  println(p2.0);\n"
     "  println(pt_protect(t2, 4096, 4).0);\n"
     "  println(pt_protect(t2, 4097, 2).0);\n"
     "  println(pt_protect(t2, 2097152, 2).0);\n}\n",
     "0\n0\n1\n32768\n2\n1\n-3\n-4\n-1\n-2\n"),
    ("check reads the right bit per access",
     IMP + "fn main() {\n"
     "  let t = pt_new();\n"
     "  let m1 = pt_map(t, 4096, 32768, 10);\n"
     "  let t1: PageTable = m1.1;\n"
     "  println(pt_check(t1, 4096, 0));\n"
     "  println(pt_check(t1, 4096, 1));\n"
     "  println(pt_check(t1, 4096, 2));\n"
     "  println(pt_check(t1, 4096, 7));\n"
     "  println(pt_check(t1, 8192, 0));\n"
     "  println(pt_check(t1, 4097, 0));\n"
     "  println(pt_check(t1, 2097152, 0));\n}\n",
     "1\n0\n1\n0\n-1\n1\n-2\n"),
    ("entry pack/unpack round-trips",
     IMP + "fn main() {\n"
     "  println(pt_entry_pack(32768, 11));\n"
     "  println(pt_entry_ppn(8203));\n"
     "  println(pt_entry_flags(8203));\n"
     "  println(pt_entry_pack(0, 1));\n"
     "  println(pt_vpn(4096));\n"
     "  println(pt_vpn(5000));\n"
     "  println(pt_vpn(8192));\n"
     "  println(pt_offset(5000));\n"
     "  println(pt_align_down(5000));\n"
     "  println(pt_align_down(4096));\n}\n",
     "8203\n8\n11\n1\n1\n1\n2\n904\n4096\n4096\n"),
    ("new_cap bounds",
     IMP + "fn main() {\n"
     "  println(pt_new_cap(0).0);\n"
     "  println(pt_new_cap(513).0);\n"
     "  println(pt_new_cap(0 - 1).0);\n"
     "  let c = pt_new_cap(4);\n"
     "  println(c.0);\n"
     "  let t: PageTable = c.1;\n"
     "  println(pt_count(t));\n"
     "  println(pt_map(t, 16384, 32768, 6).0);\n"
     "  println(pt_map(t, 12288, 32768, 6).0);\n"
     "  let t2: PageTable = pt_map(t, 12288, 32768, 6).1;\n"
     "  println(pt_count(t2));\n}\n",
     "false\nfalse\nfalse\ntrue\n0\n-3\n0\n1\n"),
    ("perm_str spells all three bits",
     IMP + "fn main() {\n"
     "  println(pt_perm_str(2));\n"
     "  println(pt_perm_str(6));\n"
     "  println(pt_perm_str(10));\n"
     "  println(pt_perm_str(14));\n"
     "  println(pt_perm_str(0));\n"
     "  println(pt_perm_str(22));\n"
     "  println(pt_perm_str(255));\n}\n",
     "r--\nrw-\nr-x\nrwx\n---\nrw-\nrwx\n"),
    ("value semantics: map does not touch the old table",
     IMP + "fn main() {\n"
     "  let t0 = pt_new();\n"
     "  let m = pt_map(t0, 4096, 32768, 6);\n"
     "  println(m.0);\n"
     "  println(pt_count(t0));\n"
     "  println(pt_is_mapped(t0, 4096));\n"
     "  let t1: PageTable = m.1;\n"
     "  println(pt_count(t1));\n"
     "  println(pt_is_mapped(t1, 4096));\n"
     "  let u = pt_unmap(t1, 4096);\n"
     "  println(pt_count(t1));\n"
     "  println(pt_count(u.1));\n}\n",
     "0\n0\nfalse\n1\ntrue\n1\n0\n"),
    ("count tracks map/unmap",
     IMP + "fn main() {\n"
     "  let t0 = pt_new();\n"
     "  let m1 = pt_map(t0, 4096, 32768, 6);\n"
     "  let t1: PageTable = m1.1;\n"
     "  let m2 = pt_map(t1, 8192, 36864, 10);\n"
     "  let t2: PageTable = m2.1;\n"
     "  let m3 = pt_map(t2, 12288, 40960, 22);\n"
     "  let t3: PageTable = m3.1;\n"
     "  println(pt_count(t3));\n"
     "  println(pt_flags(t3, 4096));\n"
     "  println(pt_flags(t3, 8192));\n"
     "  println(pt_flags(t3, 12288));\n"
     "  println(pt_flags(t3, 16384));\n"
     "  println(pt_flags(t3, 4097));\n"
     "  let u = pt_unmap(t3, 8192);\n"
     "  println(pt_count(u.1));\n"
     "  println(pt_flags(u.1, 8192));\n}\n",
     "3\n6\n10\n22\n-1\n6\n2\n-1\n"),
]

# The page-table API reports errors as values (int codes), never by fail().
FAIL_CASES = []

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "pagetable_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"pagetable demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"pagetable demo ({mode})")
    if not check("pagetable demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("pagetable demo parity")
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
    for rel in ("forge_lang/stdlib/pagetable.fg",
                "examples/pagetable_demo.fg"):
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
        c_path = os.path.join(td, "pagetable.c")
        bin_path = os.path.join(td, "pagetable_asan")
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
