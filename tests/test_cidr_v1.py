#!/usr/bin/env python3
"""Library daily-ten 1 Jan 2027: cidr v1 (tests/test_cidr_v1.py).
Pure Qasida in forge_lang/stdlib/cidr.fg: IPv4 CIDR parsing, network, broadcast, host count, containment.
All expected values computed by an independent Python reference
(~/workspace/blackmoon-iso/lib-20270101/gen.py, reference.txt)
before the first Qasida run. Every case runs under BOTH
compilers (hosted + python), mirroring the 31 Dec batch.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

DEMO_EXPECTED = '192.168.1.128\n192.168.1.191\n64\ntrue\nfalse\n'

OK_CASES = [('slash32 hosts', 'import "cidr.fg";\nfn main() {\n  println(cidr_host_count("10.0.0.1/32"));\n}\n', '1\n'), ('slash0 network', 'import "cidr.fg";\nfn main() {\n  println(cidr_network("10.1.2.3/0"));\n}\n', '0.0.0.0\n'), ('valid check', 'import "cidr.fg";\nfn main() {\n  println(cidr_valid("10.0.0.0/33"));\n}\n', 'false\n')]

FAIL_CASES = [('prefix too big', 'import "cidr.fg";\nfn main() {\n  println(cidr_prefix("10.0.0.0/33"));\n}\n'), ('bad octet', 'import "cidr.fg";\nfn main() {\n  println(cidr_parse_ipv4("10.0.0.256"));\n}\n'), ('three octets', 'import "cidr.fg";\nfn main() {\n  println(cidr_parse_ipv4("10.0.0"));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, check=False, cwd=cwd, capture_output=True, text=True)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "cidr_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"cidr demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"cidr demo ({mode})")
    if not check("cidr demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("cidr demo parity")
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
    for rel in ("forge_lang/stdlib/cidr.fg", "examples/cidr_demo.fg"):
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
    with tempfile.TemporaryDirectory() as td:
        c_path = os.path.join(td, "cidr.c")
        bin_path = os.path.join(td, "cidr_asan")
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
