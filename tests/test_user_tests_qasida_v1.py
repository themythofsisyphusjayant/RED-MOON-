#!/usr/bin/env python3
"""Own test: user-program tests Qasida implementation parity.

The implementation lives in
forge_lang/tools_qasida/user_tests.fg; forge_lang/user_tests.py
is only a launcher. Checks discovery/signature errors through
the launcher API, local-import absolutisation plus fingerprint
invalidation when an imported file changes, per-test timeout,
replay-token errors, and the Qasida-side parity program
(tests/user_tests_parity.fg). The end-to-end command behaviour
(pass/shrink/cache/JSON/replay) is pinned unchanged by
tests/test_user_test_cmd_v1.py.

Run: python3 tests/test_user_tests_qasida_v1.py
"""

import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from forge_lang.bootstrap_launcher import cached_binary
from forge_lang.errors import ForgeError
from forge_lang.user_tests import discover, run_user_tests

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
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def main():
    with open(os.path.join(REPO, "forge_lang", "user_tests.py"),
              encoding="utf-8") as f:
        launcher = f.read()
    check("launcher forwards to user_tests.fg",
          "tools_qasida/user_tests.fg" in launcher
          or '"user_tests"' in launcher)
    check("launcher has no test logic",
          "propcheck" not in launcher
          and "QTEST" not in launcher
          and "hashlib" not in launcher
          and "discover" in launcher)

    found = discover(
        "fn test_a() -> bool { return true; }\n"
        "fn test_b() -> int { return 0; }\n"
        "fn test_c() { }\n"
        "fn prop_d(x: int) -> bool { return true; }\n"
        "fn prop_e(a: int, b: int) -> bool { return true; }\n"
        "fn helper() -> int { return 1; }\n", "x.fg")
    check("discover shapes", found == [
        {"name": "test_a", "kind": "test", "arity": 0,
         "ret": "bool"},
        {"name": "test_b", "kind": "test", "arity": 0,
         "ret": "int"},
        {"name": "test_c", "kind": "test", "arity": 0,
         "ret": "void"},
        {"name": "prop_d", "kind": "prop", "arity": 1,
         "ret": "bool"},
        {"name": "prop_e", "kind": "prop", "arity": 2,
         "ret": "bool"}], found)
    for src, needle in [
            ("fn prop_bad(x: str) -> bool { return true; }",
             "prop_bad must be"),
            ("fn test_bad(x: int) -> bool { return true; }",
             "test_bad must be"),
            ("extern fn test_ext() -> bool;",
             "cannot be a test/property"),
            ("fn test_gen<T>() -> bool { return true; }",
             "cannot be a test/property")]:
        try:
            discover(src, "x.fg")
            check(f"discover rejects {needle}", False)
        except ForgeError as e:
            check(f"discover rejects {needle}",
                  needle in str(e) and e.line == 1, str(e))

    with tempfile.TemporaryDirectory(
            prefix="qasida_user_qasida_") as td:
        cache = os.path.join(td, "cache.json")
        write(os.path.join(td, "helper.fg"),
              "fn answer() -> int { return 42; }\n")
        prog = write(os.path.join(td, "prog.fg"),
                     'import "helper.fg";\n'
                     "fn test_answer() -> bool "
                     "{ return answer() == 42; }\n")
        lines = []
        code = run_user_tests(prog, REPO, cache_path=cache,
                              emit=lines.append)
        check("local import passes", code == 0
              and any("1/1 passed" in x for x in lines),
              lines)
        lines = []
        code = run_user_tests(prog, REPO, cache_path=cache,
                              as_json=True, emit=lines.append)
        payload = json.loads("\n".join(lines))
        check("second run cached", code == 0
              and payload["cached"] is True
              and payload["results"][0]["detail"] == "cached",
              payload)
        # Editing the imported file invalidates the pass.
        write(os.path.join(td, "helper.fg"),
              "fn answer() -> int { return 41; }\n")
        lines = []
        code = run_user_tests(prog, REPO, cache_path=cache,
                              as_json=True, emit=lines.append)
        payload = json.loads("\n".join(lines))
        check("import edit invalidates cache", code == 1
              and payload["cached"] is False
              and payload["results"][0]["status"] == "fail",
              payload)

        slow = write(os.path.join(td, "slow.fg"),
                     "fn test_slow() -> bool {\n"
                     "    let start: int = clock_micros();\n"
                     "    let mut i: int = 0;\n"
                     "    while clock_micros() - start "
                     "< 5000000 { i = i + 1; }\n"
                     "    println(i);\n"
                     "    return true;\n}\n")
        lines = []
        code = run_user_tests(slow, REPO, use_cache=False,
                              timeout=1, emit=lines.append)
        check("per-test timeout", code == 1
              and any("timed out after 1s" in x
                      for x in lines), lines)

        for kwargs, needle in [
                ({"lo": 10, "hi": 5}, "--hi 5 is below --lo 10"),
                ({"trials": 0}, "--trials must be at least 1"),
                ({"replay_token": "junk"}, "not a replay token"),
                ({"replay_token":
                  "qasida-replay:v1:seed=1"}, "missing count")]:
            try:
                run_user_tests(prog, REPO, use_cache=False,
                               emit=lambda x: None, **kwargs)
                check(f"error {needle}", False)
            except ForgeError as e:
                check(f"error {needle}", needle in str(e),
                      str(e))

        # Qasida-side parity program drives the binary.
        parity_src = os.path.join(REPO, "tests",
                                  "user_tests_parity.fg")
        parity_bin = os.path.join(td, "user_tests_parity")
        build = subprocess.run(
            [sys.executable, os.path.join(REPO, "forge.py"),
             "build", parity_src, "-o", parity_bin],
            cwd=REPO, capture_output=True, text=True,
            check=False)
        check("parity program builds", build.returncode == 0,
              build.stdout + build.stderr)
        if build.returncode == 0:
            run = subprocess.run(
                [parity_bin, cached_binary("user_tests"), td,
                 REPO, sys.executable,
                 os.path.join(REPO, "forge_lang", "stdlib"),
                 os.path.join(REPO, "forge_lang",
                              "tools_qasida",
                              "user_tests.fg")],
                capture_output=True, text=True, check=False)
            check("qasida parity program",
                  run.returncode == 0
                  and "all checks passed" in run.stdout,
                  run.stdout + run.stderr)

    print(f"user_tests_qasida_v1: {PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
