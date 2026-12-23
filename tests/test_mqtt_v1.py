"""Top-500 #211: MQTT and AMQP messaging v1 (tests/test_mqtt_v1.py).
Pure Qasida in forge_lang/stdlib/mqtt.fg: MQTT packets
(v3.1.1) over [int] byte arrays — the fixed header with
remaining-length varint, UTF-8 string fields, and
builders for CONNECT and PUBLISH. All expected values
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

IMP = 'import "mqtt.fg";\n'

DEMO_EXPECTED = '1\n0\n2\n193\n2\n321\n2\n4\n48\n2\ntrue\nPUBLISH\n0\n65\n66\n16\ntrue\nCONNECT\n14\n9\ntrue\nPUBLISH\n7\nPINGREQ\nunknown\nfalse\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("remaining-length varints round-trip",
     IMP + "fn main() {\n"
     "  println(mqtt_remaining_decode(mqtt_remaining_len(0), 0).0);\n"
     "  println(mqtt_remaining_decode(mqtt_remaining_len(127), 0).0);\n"
     "  println(mqtt_remaining_decode(mqtt_remaining_len(128), 0).0);\n"
     "  println(mqtt_remaining_decode(mqtt_remaining_len(16384), 0).0);\n"
     "  println(len(mqtt_remaining_len(128)));\n"
     "  println(len(mqtt_remaining_len(16384)));\n}\n",
     "0\n127\n128\n16384\n2\n3\n"),
    ("encode/decode round-trips a PUBLISH",
     IMP + "fn main() {\n"
     "  let p = mqtt_encode(3, 2, [1, 2]);\n"
     "  let d = mqtt_decode(p);\n"
     "  println(d.ok);\n"
     "  println(d.typ);\n"
     "  println(d.flags);\n"
     "  println(d.len);\n"
     "  println(d.payload[0]);\n"
     "  println(d.payload[1]);\n}\n",
     "true\n3\n2\n2\n1\n2\n"),
    ("utf8 prefixes the length",
     IMP + "fn main() {\n"
     "  let u = mqtt_utf8([65, 66]);\n"
     "  println(u[0]);\n"
     "  println(u[1]);\n"
     "  println(u[2]);\n"
     "  println(u[3]);\n}\n",
     "0\n2\n65\n66\n"),
    ("connect builds a valid packet",
     IMP + "fn main() {\n"
     "  let c = mqtt_connect([120]);\n"
     "  println(len(c));\n"
     "  let d = mqtt_decode(c);\n"
     "  println(d.ok);\n"
     "  println(d.typ);\n"
     "  println(d.len);\n"
     "  println(d.payload[0]);\n"
     "  println(d.payload[1]);\n}\n",
     "15\ntrue\n1\n13\n0\n4\n"),
    ("publish with qos 1 adds a packet id",
     IMP + "fn main() {\n"
     "  let p = mqtt_publish([116], [109], 1);\n"
     "  println(len(p));\n"
     "  let d = mqtt_decode(p);\n"
     "  println(d.ok);\n"
     "  println(d.typ);\n"
     "  println(d.flags);\n"
     "  println(d.len);\n"
     "  println(d.payload[0]);\n"
     "  println(d.payload[1]);\n"
     "  println(d.payload[2]);\n"
     "  println(d.payload[3]);\n"
     "  println(d.payload[4]);\n"
     "  println(d.payload[5]);\n}\n",
     "8\ntrue\n3\n2\n6\n0\n1\n116\n0\n1\n109\n"),
    ("type names",
     IMP + "fn main() {\n"
     "  println(mqtt_type_name(1));\n"
     "  println(mqtt_type_name(2));\n"
     "  println(mqtt_type_name(4));\n"
     "  println(mqtt_type_name(8));\n"
     "  println(mqtt_type_name(9));\n"
     "  println(mqtt_type_name(13));\n"
     "  println(mqtt_type_name(14));\n"
     "  println(mqtt_type_name(0));\n}\n",
     "CONNECT\nCONNACK\nPUBACK\nSUBSCRIBE\nSUBACK\nPINGRESP\nDISCONNECT\nunknown\n"),
    ("decode rejects a truncated packet",
     IMP + "fn main() {\n"
     "  println(mqtt_decode([48, 3, 65]).ok);\n}\n",
     "false\n"),
]

# The mqtt API reports some errors by fail().
FAIL_CASES = [
    ("encode with type 0 fails",
     IMP + "fn main() {\n"
     "  let p = mqtt_encode(0, 0, []);\n"
     "  println(len(p));\n}\n"),
    ("encode with flags 16 fails",
     IMP + "fn main() {\n"
     "  let p = mqtt_encode(3, 16, []);\n"
     "  println(len(p));\n}\n"),
    ("publish with qos 3 fails",
     IMP + "fn main() {\n"
     "  let p = mqtt_publish([116], [109], 3);\n"
     "  println(len(p));\n}\n"),
]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "mqtt_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"mqtt demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"mqtt demo ({mode})")
    if not check("mqtt demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("mqtt demo parity")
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
    for rel in ("forge_lang/stdlib/mqtt.fg", "examples/mqtt_demo.fg"):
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
        c_path = os.path.join(td, "mqtt.c")
        bin_path = os.path.join(td, "mqtt_asan")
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
