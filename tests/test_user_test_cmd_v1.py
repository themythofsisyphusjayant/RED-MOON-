#!/usr/bin/env python3
"""`qasida test <file.fg>`: test_*/prop_* discovery in a user
program, property shrinking to the boundary, replay tokens,
selective pass cache, and JSON output.

Falsifiable checks: a passing file passes (and its main does not
run), a failing property shrinks exactly to the boundary (42 for
x < 42) with a replay token that reproduces the failure, an
unchanged second run is served from the selective cache, editing
the file invalidates the cache, and an assert abort in one test
does not stop the others.
"""

import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORGE = os.path.join(ROOT, "forge.py")

PASS_PROG = """\
fn twice(x: int) -> int { return x * 2; }
fn test_twice() -> bool { return twice(21) == 42; }
fn test_asserts() { assert(twice(2) == 4, "twice"); }
fn test_count() -> int { return 0; }
fn prop_twice_even(x: int) -> bool { return twice(x) % 2 == 0; }
fn main() -> int { println("USER MAIN RAN"); return 0; }
"""

FAIL_PROG = """\
fn test_ok() -> bool { return true; }
fn prop_under_42(x: int) -> bool { return x < 42; }
"""

MIXED_PROG = """\
fn test_aborts() { assert(1 == 2, "boom"); }
fn test_still_runs() -> bool { return true; }
fn prop_pair_sum(a: int, b: int) -> bool { return a + b < 20; }
"""


def run(*argv):
    return subprocess.run([sys.executable, FORGE, *argv], cwd=ROOT,
                          capture_output=True, text=True, check=False)


def write(td, name, text):
    path = os.path.join(td, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def main():
    with tempfile.TemporaryDirectory(prefix="qasida_user_test_") as td:
        cache = os.path.join(td, "cache.json")
        ok_file = write(td, "ok.fg", PASS_PROG)

        start = time.time()
        r = run("test", ok_file, "--cache", cache)
        first = time.time() - start
        assert r.returncode == 0, r.stdout + r.stderr
        assert "4/4 passed" in r.stdout, r.stdout
        assert "USER MAIN RAN" not in r.stdout, r.stdout
        assert "cached" not in r.stdout, r.stdout

        # Second run: selective cache, no recompile.
        start = time.time()
        r = run("test", ok_file, "--cache", cache, "--json")
        second = time.time() - start
        assert r.returncode == 0, r.stdout + r.stderr
        payload = json.loads(r.stdout)
        assert payload["ok"] and payload["cached"], payload
        assert payload["passed"] == 4 and payload["failed"] == 0
        assert [x["name"] for x in payload["results"]] == [
            "test_twice", "test_asserts", "test_count",
            "prop_twice_even"], payload
        assert second < first, (first, second)

        # Editing the file invalidates the cached pass.
        write(td, "ok.fg", PASS_PROG + "// changed\n")
        r = run("test", ok_file, "--cache", cache, "--json")
        assert r.returncode == 0, r.stdout + r.stderr
        assert json.loads(r.stdout)["cached"] is False

        # Failing property shrinks to the exact boundary.
        fail_file = write(td, "fail.fg", FAIL_PROG)
        r = run("test", fail_file, "--cache", cache, "--json")
        assert r.returncode == 1, r.stdout + r.stderr
        payload = json.loads(r.stdout)
        assert not payload["ok"] and payload["failed"] == 1
        prop = payload["results"][1]
        assert prop["name"] == "prop_under_42"
        assert prop["status"] == "fail"
        assert prop["raw_fail"] >= 42, prop
        assert prop["shrunk_fail"] == 42, prop
        token = prop["replay_token"]
        assert token and token.endswith("minimal=42"), prop

        # The replay token reproduces the failure at the minimal.
        r = run("test", fail_file, "--replay", token)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "replay reproduced the failure" in r.stdout, r.stdout

        # Text mode names the shrink and prints the replay command.
        r = run("test", fail_file, "--no-cache")
        assert r.returncode == 1
        assert "shrunk to minimal 42" in r.stdout, r.stdout
        assert f"--replay {token}" in r.stdout, r.stdout

        # Assert abort is isolated; pair property shrinks to a+b=20.
        mixed = write(td, "mixed.fg", MIXED_PROG)
        r = run("test", mixed, "--no-cache", "--json",
                "--lo", "0", "--hi", "50")
        assert r.returncode == 1, r.stdout + r.stderr
        results = {x["name"]: x
                   for x in json.loads(r.stdout)["results"]}
        assert results["test_aborts"]["status"] == "fail", results
        assert results["test_still_runs"]["status"] == "pass", results
        pair = results["prop_pair_sum"]
        assert pair["status"] == "fail", pair
        assert sum(pair["shrunk_fail"]) == 20, pair

        # No tests / bad signature are errors, not silent passes.
        empty = write(td, "empty.fg",
                      "fn main() -> int { return 0; }\n")
        r = run("test", empty, "--no-cache")
        assert r.returncode == 1 and "no test_*/prop_*" in r.stderr
        bad = write(td, "bad.fg",
                    "fn prop_bad(x: str) -> bool { return true; }\n")
        r = run("test", bad, "--no-cache")
        assert r.returncode == 1 and "prop_bad" in r.stderr, r.stderr

        # --list discovers without running.
        r = run("test", ok_file, "--list")
        assert r.returncode == 0 and "prop_twice_even" in r.stdout
    print("user_test_cmd_v1: all checks passed")


if __name__ == "__main__":
    main()
