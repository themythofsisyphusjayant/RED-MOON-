"""Own test: test-suite runner core Qasida migration.

tests/run_tests.py (522 lines) is now a thin launcher;
the runner core is Qasida
(forge_lang/tools_qasida/run_tests.fg): same checks in
the same order, same selection (none: argv ignored,
suite always runs in full), same failure messages,
SKIP lines, PASS/FAIL report, and exit codes. The
individual tests/test_*.py files are not converted.
This is the minimal harness exception: it pins the
pre-migration report shape against a synthetic root
whose forge.py stub always exits 3 (every check fails
deterministically), the launcher-only shape, and runs
tests/run_tests_parity.fg (Qasida-side). The real
suite passing is `python3 tests/run_tests.py` itself.

Run: python3 tests/test_run_tests_qasida_v1.py
"""

import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from forge_lang.bootstrap_launcher import cached_binary

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS {name}")
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def main():
    with open(os.path.join(
            REPO, "tests", "run_tests.py"),
            encoding="utf-8") as f:
        launcher = f.read()
    check("launcher is thin",
          len(launcher.splitlines()) <= 60,
          f"{len(launcher.splitlines())} lines")
    check("launcher forwards to Qasida program",
          'cached_binary("run_tests")' in launcher)
    check("launcher holds no suite logic",
          "expect(" not in launcher
          and "failures" not in launcher
          and "hello2" not in launcher)
    with open(os.path.join(
            REPO, "forge_lang", "tools_qasida",
            "run_tests.fg"), encoding="utf-8") as f:
        fg = f.read()
    check("Qasida runner has PASS report",
          "PASS: all Forge v2 tests passed" in fg)
    check("Qasida runner has FAIL report",
          " failure(s)" in fg)

    binary = cached_binary("run_tests")
    with tempfile.TemporaryDirectory() as td:
        root = os.path.join(td, "root")
        write(os.path.join(root, "forge.py"),
              "import sys\nprint('stub out')\n"
              "print('stub err',file=sys.stderr)\n"
              "raise SystemExit(3)\n")
        write(os.path.join(root, "forge_lang",
                           "__init__.py"), "")
        write(os.path.join(root, "forge_lang",
                           "pretty.py"),
              "def format_source(s):\n"
              "    if 'BOOM' in s:"
              " raise ValueError('boom fmt')\n"
              "    if s.startswith('GROW'):"
              " return s+'x'\n"
              "    return s\n")
        write(os.path.join(root, "examples", "a.fg"),
              "GROW\n")
        write(os.path.join(root, "examples", "sub",
                           "b.fg"), "BOOM\n")
        write(os.path.join(root, "forge_lang", "stdlib",
                           "c.fg"),
              "fn main() -> int { return 0; }\n")
        proc = subprocess.run(
            [binary, "--root", root, "--cwd", root,
             "--python", sys.executable,
             "--tmp", os.path.join(td, "tmp"),
             "--node", "", "--", "--help", "ignored"],
            capture_output=True, text=True, check=False)
        out = proc.stdout
        lines = out.splitlines()
        check("exit 1 on failures",
              proc.returncode == 1, str(proc.returncode))
        check("FAIL count exact",
              lines[:1] == ["FAIL: 146 failure(s)"],
              repr(lines[:1]))
        check("failure lines all prefixed",
              len(lines) == 147
              and all(ln.startswith(" - ")
                      for ln in lines[1:]),
              f"{len(lines)} lines")
        check("first failure exact",
              len(lines) > 1 and lines[1] == (
                  " - examples/hello2.fg (safe): "
                  "expected 'sum = 7.5 len = 3\\n"
                  "i = 0 xs[i] = 1.5\\n"
                  "i = 1 xs[i] = 2.5\\n"
                  "i = 2 xs[i] = 3.5\\n"
                  "sqrt(2) = 1.41421 "
                  "exp(1) = 2.71828\\n', got rc=3 "
                  "out='stub out\\n' "
                  "err='stub err\\n'"),
              repr(lines[1:2]))
        check("fmt diff failure in order",
              " - fmt: examples/a.fg is not idempotent"
              in lines)
        check("fmt error failure in order",
              " - fmt: examples/sub/b.fg failed to "
              "format: boom fmt" in lines)
        check("big32 failure shape, no SKIP",
              " - big32_struct_demo big32 build "
              "failed: 'stub out\\n' 'stub err\\n'"
              in lines and "SKIP:" not in out)
        check("last failure exact",
              lines[-1:] == [
                  (" - tests/bad_break_fn.fg: expected "
                  "error 'break outside a loop', "
                  "got rc=3 out='stub out\\n' "
                  "err='stub err\\n'")],
              repr(lines[-1:]))
        check("no PASS line on failure",
              "PASS: all Forge v2 tests" not in out)
        check("stderr empty on report",
              proc.stderr == "", repr(proc.stderr[:200]))

        proc = subprocess.run(
            [sys.executable,
             os.path.join(REPO, "forge.py"), "run",
             os.path.join(REPO, "tests",
                          "run_tests_parity.fg"),
             "--", binary, td, sys.executable],
            cwd=REPO, capture_output=True, text=True,
            check=False)
        check("run_tests_parity.fg passes",
              proc.returncode == 0
              and "run_tests_parity: all passed"
              in proc.stdout,
              proc.stdout[-800:] + proc.stderr[-400:])

    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
