"""Own test: LSP/big32/WASM runner Qasida migration.

tests/lsp_smoke.py (267 lines), tests/run_big32_tests.py
(138), and tests/run_wasm_tests.py (85) are now thin
launchers; the implementations are Qasida
(forge_lang/tools_qasida/lsp_smoke.fg,
run_big32_tests.fg, run_wasm_tests.fg): same cases in
the same order, same failure messages, PASS/FAIL
reports, and exit codes. This is the minimal harness
exception: it pins the launcher-only shape, builds
the three programs, provides stub node/iverilog/vvp,
and runs tests/runners_parity.fg (Qasida-side)
against a synthetic root. The real PASS paths are
the three launchers themselves (run_big32_tests
needs a big32 checkout and iverilog).

Run: python3 tests/test_runners_qasida_v1.py
"""

import os
import stat
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from forge_lang.bootstrap_launcher import cached_binary

PASS = 0
FAIL = 0

EXP = {
    "hello": "hello from Forge on big32\n"
             "forge + big32\n",
    "sum": "sum = 55\n",
    "fib": "fib = 55\n",
    "muldiv": "mul = 83810205\n"
              "div = 14 rem = 2\nneg = -42\n"
              "flag = true false\n",
    "loop_call": "total = 14\n"
                 "len = 5 xs[2] = 4\n",
    "break": "total = 10\n",
    "forge_os": "forge OS on big32\nboot ok\n"
                "app_sum = 55\napp_mul = 42\n"
                "done\n",
}
WASM = {"sum": "55", "fib": "55",
        "float_demo": "12566",
        "break_nested": "6", "str_index": "2",
        "wit_add": "42", "wit_list": "42"}


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS {name}")
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def stub(path, body):
    with open(path, "w", encoding="utf-8") as f:
        f.write("#!/usr/bin/env python3\n" + body)
    os.chmod(path, os.stat(path).st_mode
             | stat.S_IXUSR)


def main():
    for name, limit, needles in (
            ("lsp_smoke", 60,
             ("hover", "publishDiagnostics")),
            ("run_wasm_tests", 65,
             ("wit_bad", "emit-wasm")),
            ("run_big32_tests", 80,
             ("EXPECTED", "tb_forge"))):
        with open(os.path.join(
                REPO, "tests", name + ".py"),
                encoding="utf-8") as f:
            launcher = f.read()
        check(f"{name} launcher is thin",
              len(launcher.splitlines()) <= limit,
              f"{len(launcher.splitlines())} lines")
        check(f"{name} launcher forwards to Qasida",
              f'cached_binary("{name}")' in launcher)
        check(f"{name} launcher holds no test logic",
              all(n not in launcher
                  for n in needles))
        with open(os.path.join(
                REPO, "forge_lang", "tools_qasida",
                name + ".fg"), encoding="utf-8") as f:
            fg = f.read()
        check(f"{name} Qasida program has PASS report",
              "PASS:" in fg)
    binaries = [cached_binary(n) for n in (
        "lsp_smoke", "run_wasm_tests",
        "run_big32_tests")]
    with tempfile.TemporaryDirectory() as td:
        node_good = os.path.join(td, "node-good")
        stub(node_good,
             "import os, sys\n"
             f"WASM = {WASM!r}\n"
             "name = os.path.basename(sys.argv[2])"
             "[:-5]\n"
             "print(WASM[name])\n")
        node_bad = os.path.join(td, "node-bad")
        stub(node_bad,
             "import os, sys\n"
             f"WASM = {WASM!r}\n"
             "name = os.path.basename(sys.argv[2])"
             "[:-5]\n"
             "print('54' if name == 'sum'"
             " else WASM[name])\n")
        iverilog = os.path.join(td, "iverilog")
        stub(iverilog,
             "import sys\n"
             "a = sys.argv[1:]\n"
             "open(a[a.index('-o') + 1], 'w')"
             ".write(a[-1] + '\\n')\n")
        vvp = os.path.join(td, "vvp")
        stub(vvp,
             "import re, sys\n"
             f"EXP = {EXP!r}\n"
             "tb = open(open(sys.argv[1]).read()"
             ".strip()).read()\n"
             "name = re.search(r'/([a-z_]+)"
             "\\.hex\"', tb).group(1)\n"
             "sys.stdout.write('WARNING: stub\\n'"
             " + EXP[name]"
             " + '\\n[verilog] halted=1 cycles=2"
             " a0=0\\n')\n")
        proc = subprocess.run(
            [sys.executable,
             os.path.join(REPO, "forge.py"), "run",
             os.path.join(REPO, "tests",
                          "runners_parity.fg"),
             "--", *binaries, td, sys.executable,
             node_good, node_bad, iverilog, vvp],
            cwd=REPO, capture_output=True, text=True,
            check=False)
        check("runners_parity.fg passes",
              proc.returncode == 0
              and "runners_parity: all passed"
              in proc.stdout,
              proc.stdout[-1200:]
              + proc.stderr[-400:])
    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
