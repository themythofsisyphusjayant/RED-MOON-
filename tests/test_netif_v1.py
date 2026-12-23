"""Top-500 #217: network interface listing v1 (tests/test_netif_v1.py).
Pure Qasida in forge_lang/stdlib/netif.fg: parse /proc/net/dev
text via read_file — interface names plus rx/tx bytes/packets,
sorted by file order, lookup by name, totals. v1 limits: Linux
/proc only, no ioctl, no IPv6 addresses. Known runtime limit:
read_file returns empty for /proc files (they report size 0),
so netif_load() parses to zero interfaces until the runtime
reads proc files; netif_load_path() reads snapshot files.
All expected values were hand-computed before the first Qasida run; the demo
output was cross-checked against the independent Python replica in
~/workspace/blackmoon-iso/daily-20261203/replica_libs.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "netif.fg";\n'

DEMO_EXPECTED = '2\nlo\neth0\n123456\n654321\n5000\n1123456\n2654321\n1000000\nfalse\n0\n0\n0\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('parses one interface', 'import "netif.fg";\nfn main() {\n  let ifs = netif_parse("Inter-|   Receive\\n face |bytes\\n    wlan0: 10 20 0 0 0 0 0 0 30 40 0 0 0 0 0 0\\n");\n  println(len(ifs));\n  println(ifs[0].name);\n  println(ifs[0].rx_bytes);\n  println(ifs[0].tx_bytes);\n  println(ifs[0].rx_packets);\n  println(ifs[0].tx_packets);\n}\n', '1\nwlan0\n10\n30\n20\n40\n'), ('header-only text parses to zero', 'import "netif.fg";\nfn main() {\n  println(len(netif_parse("Inter-|   Receive\\n face |bytes\\n")));\n}\n', '0\n'), ('short lines are skipped', 'import "netif.fg";\nfn main() {\n  let ifs = netif_parse("x\\ny\\n  bad: 1 2 3\\n    lo: 123456 789 0 0 0 0 0 0 654321 987 0 0 0 0 0 0\\n");\n  println(len(ifs));\n  println(ifs[0].name);\n}\n', '1\nlo\n'), ('totals add across interfaces', 'import "netif.fg";\nfn main() {\n  let ifs = netif_parse("Inter-|   Receive                                                |  Transmit\\n face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed\\n    lo: 123456 789 0 0 0 0 0 0 654321 987 0 0 0 0 0 0\\n  eth0: 1000000 5000 0 0 0 0 0 0 2000000 4000 0 0 0 0 0 0\\n");\n  println(netif_total_rx(ifs));\n  println(netif_total_tx(ifs));\n}\n', '1123456\n2654321\n'), ('find returns not-ok for a missing name', 'import "netif.fg";\nfn main() {\n  let ifs = netif_parse("Inter-|   Receive                                                |  Transmit\\n face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed\\n    lo: 123456 789 0 0 0 0 0 0 654321 987 0 0 0 0 0 0\\n  eth0: 1000000 5000 0 0 0 0 0 0 2000000 4000 0 0 0 0 0 0\\n");\n  println(netif_find(ifs, "wlan0").ok);\n  println(netif_find(ifs, "eth0").name);\n}\n', 'false\neth0\n')]

# The netif API reports some errors by fail().
FAIL_CASES = []

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "netif_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"netif demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"netif demo ({mode})")
    if not check("netif demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("netif demo parity")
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
    # load_path reads a snapshot file end to end (read_file path).
    with tempfile.NamedTemporaryFile("w", suffix=".txt",
                                    delete=False, dir=ROOT) as f:
        f.write("Inter-|   Receive                                                |  Transmit\n"
                " face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed\n"
                "    lo: 123456 789 0 0 0 0 0 0 654321 987 0 0 0 0 0 0\n"
                "  eth0: 1000000 5000 0 0 0 0 0 0 2000000 4000 0 0 0 0 0 0\n")
        snap = f.name
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".fg",
                                        delete=False, dir=ROOT) as f:
            f.write(IMP + "fn main() {\n"
                    "  let ifs = netif_load_path(\"" + snap + "\");\n"
                    "  println(len(ifs));\n"
                    "  println(ifs[1].tx_bytes);\n"
                    "}\n")
            path = f.name
        try:
            r = run([sys.executable, os.path.join(ROOT, "forge.py"),
                     "run", path], ROOT)
            ok = r.returncode == 0 and r.stdout == "2\n2000000\n"
            if not check("netif load_path snapshot (hosted)", ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:200]!r})"):
                failures.append("netif load_path snapshot (hosted)")
        finally:
            os.unlink(path)
    finally:
        os.unlink(snap)
    # fmt idempotent on both new files.
    for rel in ("forge_lang/stdlib/netif.fg", "examples/netif_demo.fg"):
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
        c_path = os.path.join(td, "netif.c")
        bin_path = os.path.join(td, "netif_asan")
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
    total = 19
    print(f"ALL PASS ({total} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
