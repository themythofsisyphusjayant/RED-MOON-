"""Top-500 #210: gRPC and protobuf RPC v1 (tests/test_grpc_v1.py).
Pure Qasida in forge_lang/stdlib/grpc.fg: gRPC over the
protobuf wire format (#226) — the 5-byte message frame
(1 compression byte + 4-byte big-endian length), the 17
status codes, and a method registry. All expected values
were hand-computed before the first Qasida run; the demo
output was cross-checked against the independent Python
replica in
~/workspace/blackmoon-iso/daily-20261202/replica_libs.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "grpc.fg";\n'

DEMO_EXPECTED = '8\n0\n3\n3\ntrue\nfalse\n3\n1\n3\nOK\nNOT_FOUND\nUNAVAILABLE\nunknown\n/greeter/SayHello\ntrue\nfalse\ntrue\n2\ntrue\nfalse\nfalse\nfalse\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("a frame round-trips",
     IMP + "fn main() {\n"
     "  let f = grpc_frame([9, 8, 7]);\n"
     "  println(len(f));\n"
     "  let m = grpc_parse(f);\n"
     "  println(m.ok);\n"
     "  println(m.len);\n"
     "  println(m.data[0]);\n"
     "  println(m.data[2]);\n"
     "  println(grpc_frame_len(f));\n}\n",
     "8\ntrue\n3\n9\n7\n3\n"),
    ("an empty message frames",
     IMP + "fn main() {\n"
     "  let f = grpc_frame([]);\n"
     "  println(len(f));\n"
     "  let m = grpc_parse(f);\n"
     "  println(m.ok);\n"
     "  println(m.len);\n"
     "  println(len(m.data));\n}\n",
     "5\ntrue\n0\n0\n"),
    ("status names cover the table",
     IMP + "fn main() {\n"
     "  println(grpc_status_name(0));\n"
     "  println(grpc_status_name(1));\n"
     "  println(grpc_status_name(2));\n"
     "  println(grpc_status_name(3));\n"
     "  println(grpc_status_name(4));\n"
     "  println(grpc_status_name(5));\n"
     "  println(grpc_status_name(6));\n"
     "  println(grpc_status_name(7));\n"
     "  println(grpc_status_name(8));\n"
     "  println(grpc_status_name(9));\n"
     "  println(grpc_status_name(10));\n"
     "  println(grpc_status_name(11));\n"
     "  println(grpc_status_name(12));\n"
     "  println(grpc_status_name(13));\n"
     "  println(grpc_status_name(14));\n"
     "  println(grpc_status_name(15));\n"
     "  println(grpc_status_name(16));\n}\n",
     "OK\nCANCELLED\nUNKNOWN\nINVALID_ARGUMENT\nDEADLINE_EXCEEDED\nNOT_FOUND\nALREADY_EXISTS\nPERMISSION_DENIED\nRESOURCE_EXHAUSTED\nFAILED_PRECONDITION\nABORTED\nOUT_OF_RANGE\nUNIMPLEMENTED\nINTERNAL\nUNAVAILABLE\nDATA_LOSS\nUNAUTHENTICATED\n"),
    ("the registry dedupes and counts",
     IMP + "fn main() {\n"
     "  let mut r: GrpcRegistry = grpc_registry_new();\n"
     "  let a = grpc_register(r, \"a\", \"b\");\n"
     "  println(a.0);\n"
     "  r = a.1;\n"
     "  let b = grpc_register(r, \"a\", \"b\");\n"
     "  println(b.0);\n"
     "  let c = grpc_register(r, \"a\", \"c\");\n"
     "  println(c.0);\n"
     "  r = c.1;\n"
     "  println(grpc_count(r));\n"
     "  println(grpc_lookup(r, \"a\", \"b\"));\n"
     "  println(grpc_lookup(r, \"a\", \"d\"));\n}\n",
     "true\nfalse\ntrue\n2\ntrue\nfalse\n"),
    ("parse rejects short, mismatched and compressed frames",
     IMP + "fn main() {\n"
     "  println(grpc_parse([0, 0, 0]).ok);\n"
     "  println(grpc_parse([0, 0, 0, 0, 3, 1, 2]).ok);\n"
     "  println(grpc_parse([1, 0, 0, 0, 0]).ok);\n}\n",
     "false\nfalse\nfalse\n"),
    ("paths join with slashes",
     IMP + "fn main() {\n"
     "  println(grpc_path(\"a\", \"b\"));\n}\n",
     "/a/b\n"),
]

# The grpc API reports errors as values (bool),
# never by fail().
FAIL_CASES = []

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "grpc_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"grpc demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"grpc demo ({mode})")
    if not check("grpc demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("grpc demo parity")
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
    for rel in ("forge_lang/stdlib/grpc.fg", "examples/grpc_demo.fg"):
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
        c_path = os.path.join(td, "grpc.c")
        bin_path = os.path.join(td, "grpc_asan")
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
