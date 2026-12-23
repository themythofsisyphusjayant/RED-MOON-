"""Top-500 #53: leveled logging v1 (tests/test_logging_v1.py).
Leveled in-memory logging in forge_lang/stdlib/logging.fg: a Logger
carries a threshold and a line buffer; log_write appends a formatted
"LEVEL: msg" line only when the level meets the threshold (the caller
rebinds, since Qasida structs are value types); log_rotate keeps only
the last `keep` lines (rotation-lite over the buffer, no files in v1).
Level constants are zero-arg fns (the bi_base() pattern), since no
stdlib file exposes top-level let constants. This module is the LEVEL
+ FORMAT + threshold-filter logger: it does not duplicate logrot.fg's
size-based rotation API and does not import it. Note: log.fg already
defines log_debug(msg) etc. and a Logger struct with different
signatures — import only one of log.fg / logging.fg per program.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "logging.fg";\n'

ENV = dict(os.environ, QASIDA_COMPILER="python")

DEMO_EXPECTED = ("3\nINFO: server started\nWARN: disk nearly full\n"
                 "ERROR: connection lost\n2\nWARN: disk nearly full\n"
                 "ERROR: connection lost\n")

# (name, program, expected stdout) — must run clean.
# Every expected value was hand-computed with a plain-Python mirror
# of logging.fg (/tmp/logging_expected.py) before the first Qasida run.
# Qasida prints bools lowercase ("true"), unlike Python's "True".
OK_CASES = [
    ("level constants are 0..3",
     IMP + "fn main() {\n"
     "  println(LOG_DEBUG());\n"
     "  println(LOG_INFO());\n"
     "  println(LOG_WARN());\n"
     "  println(LOG_ERROR());\n}\n",
     "0\n1\n2\n3\n"),
    ("threshold DEBUG keeps all four levels",
     IMP + "fn main() {\n"
     "  let mut l: Logger = log_new(LOG_DEBUG());\n"
     "  l = log_debug(l, \"d\");\n"
     "  l = log_info(l, \"i\");\n"
     "  l = log_warn(l, \"w\");\n"
     "  l = log_error(l, \"e\");\n"
     "  println(log_count(l));\n"
     "  println(log_render(l));\n}\n",
     "4\nDEBUG: d\nINFO: i\nWARN: w\nERROR: e\n"),
    ("threshold INFO drops debug only",
     IMP + "fn main() {\n"
     "  let mut l: Logger = log_new(LOG_INFO());\n"
     "  l = log_debug(l, \"d\");\n"
     "  l = log_info(l, \"i\");\n"
     "  l = log_warn(l, \"w\");\n"
     "  l = log_error(l, \"e\");\n"
     "  println(log_count(l));\n"
     "  println(log_render(l));\n}\n",
     "3\nINFO: i\nWARN: w\nERROR: e\n"),
    ("threshold WARN keeps warn and error only",
     IMP + "fn main() {\n"
     "  let mut l: Logger = log_new(LOG_WARN());\n"
     "  l = log_debug(l, \"d\");\n"
     "  l = log_info(l, \"i\");\n"
     "  l = log_warn(l, \"w\");\n"
     "  l = log_error(l, \"e\");\n"
     "  println(log_count(l));\n"
     "  println(log_render(l));\n}\n",
     "2\nWARN: w\nERROR: e\n"),
    ("threshold ERROR keeps error only",
     IMP + "fn main() {\n"
     "  let mut l: Logger = log_new(LOG_ERROR());\n"
     "  l = log_debug(l, \"d\");\n"
     "  l = log_info(l, \"i\");\n"
     "  l = log_warn(l, \"w\");\n"
     "  l = log_error(l, \"e\");\n"
     "  println(log_count(l));\n"
     "  println(log_render(l));\n}\n",
     "1\nERROR: e\n"),
    ("level names incl unknown levels",
     IMP + "fn main() {\n"
     "  println(log_level_name(0));\n"
     "  println(log_level_name(1));\n"
     "  println(log_level_name(2));\n"
     "  println(log_level_name(3));\n"
     "  println(log_level_name(4));\n"
     "  println(log_level_name(-1));\n"
     "  println(log_level_name(99));\n}\n",
     "DEBUG\nINFO\nWARN\nERROR\nUNKNOWN\nUNKNOWN\nUNKNOWN\n"),
    ("count, lines and render agree",
     IMP + "fn main() {\n"
     "  let mut l: Logger = log_new(LOG_DEBUG());\n"
     "  l = log_debug(l, \"d\");\n"
     "  l = log_info(l, \"i\");\n"
     "  l = log_warn(l, \"w\");\n"
     "  l = log_error(l, \"e\");\n"
     "  println(log_count(l));\n"
     "  println(log_lines(l)[0]);\n"
     "  println(log_lines(l)[1]);\n"
     "  println(log_lines(l)[3]);\n"
     "  println(log_render(l));\n}\n",
     "4\nDEBUG: d\nINFO: i\nERROR: e\nDEBUG: d\nINFO: i\nWARN: w\nERROR: e\n"),
    ("rotate keeps the last N lines",
     IMP + "fn main() {\n"
     "  let mut l: Logger = log_new(LOG_DEBUG());\n"
     "  l = log_debug(l, \"d\");\n"
     "  l = log_info(l, \"i\");\n"
     "  l = log_warn(l, \"w\");\n"
     "  l = log_error(l, \"e\");\n"
     "  l = log_rotate(l, 2);\n"
     "  println(log_count(l));\n"
     "  println(log_lines(l)[0]);\n"
     "  println(log_lines(l)[1]);\n"
     "  println(log_render(l));\n}\n",
     "2\nWARN: w\nERROR: e\nWARN: w\nERROR: e\n"),
    ("rotate keep 0 and negative keep none",
     IMP + "fn main() {\n"
     "  let mut l: Logger = log_new(LOG_DEBUG());\n"
     "  l = log_debug(l, \"d\");\n"
     "  l = log_info(l, \"i\");\n"
     "  l = log_warn(l, \"w\");\n"
     "  l = log_error(l, \"e\");\n"
     "  let a: Logger = log_rotate(l, 0);\n"
     "  println(log_count(a));\n"
     "  println(log_render(a) == \"\");\n"
     "  let b: Logger = log_rotate(l, -3);\n"
     "  println(log_count(b));\n"
     "  println(log_render(b) == \"\");\n}\n",
     "0\ntrue\n0\ntrue\n"),
    ("rotate keep >= n is unchanged; empty logger",
     IMP + "fn main() {\n"
     "  let mut l: Logger = log_new(LOG_DEBUG());\n"
     "  l = log_debug(l, \"d\");\n"
     "  l = log_info(l, \"i\");\n"
     "  l = log_warn(l, \"w\");\n"
     "  l = log_error(l, \"e\");\n"
     "  let big: Logger = log_rotate(l, 10);\n"
     "  println(log_count(big));\n"
     "  println(log_render(big) == log_render(l));\n"
     "  let e: Logger = log_new(LOG_INFO());\n"
     "  println(log_count(e));\n"
     "  println(log_render(e) == \"\");\n"
     "  println(log_count(log_rotate(e, 0)));\n}\n",
     "4\ntrue\n0\ntrue\n0\n"),
    ("unknown level writes UNKNOWN prefix; threshold above ERROR drops all",
     IMP + "fn main() {\n"
     "  let mut l: Logger = log_new(LOG_DEBUG());\n"
     "  l = log_write(l, 7, \"mystery\");\n"
     "  println(log_lines(l)[0]);\n"
     "  let mut h: Logger = log_new(4);\n"
     "  h = log_error(h, \"never seen\");\n"
     "  println(log_count(h));\n}\n",
     "UNKNOWN: mystery\n0\n"),
]

FAIL_CASES = []


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=ENV, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "logging_demo.fg")
    r = run([sys.executable, os.path.join(ROOT, "forge.py"), "run", demo],
            ROOT)
    if not check("logging demo", r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                 f"(rc={r.returncode} out={r.stdout!r} err={r.stderr[:200]!r})"):
        failures.append("logging demo")
    for name, prog, expected in OK_CASES:
        with tempfile.NamedTemporaryFile("w", suffix=".fg", delete=False,
                                        dir=ROOT) as f:
            f.write(prog)
            path = f.name
        try:
            r = run([sys.executable, os.path.join(ROOT, "forge.py"),
                     "run", path], ROOT)
            ok = r.returncode == 0 and r.stdout == expected
            if not check(name, ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:200]!r})"):
                failures.append(name)
        finally:
            os.unlink(path)
    for name, prog in FAIL_CASES:
        with tempfile.NamedTemporaryFile("w", suffix=".fg", delete=False,
                                        dir=ROOT) as f:
            f.write(prog)
            path = f.name
        try:
            r = run([sys.executable, os.path.join(ROOT, "forge.py"),
                     "run", path], ROOT)
            ok = r.returncode != 0
            if not check(name, ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:200]!r})"):
                failures.append(name)
        finally:
            os.unlink(path)
    # fmt idempotent on both new files.
    for rel in ("forge_lang/stdlib/logging.fg", "examples/logging_demo.fg"):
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
        c_path = os.path.join(td, "logging.c")
        bin_path = os.path.join(td, "logging_asan")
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
            ok = r.returncode == 0 and r.stdout == DEMO_EXPECTED
            if not check("ASan run clean", ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:300]!r})"):
                failures.append("ASan run")
    if failures:
        print(f"FAILURES: {len(failures)}: {failures}")
        return 1
    print(f"ALL PASS ({1 + len(OK_CASES) + len(FAIL_CASES) + 4 + 1} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
