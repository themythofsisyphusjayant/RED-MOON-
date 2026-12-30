#!/usr/bin/env python3
"""Own test: `qasida test <file.fg>` verification speed.

Falsifiable checks, in an isolated cache dir: the exact
400 -> 17 shrink boundary, raw case, step count, and replay
token are unchanged; the compiled harness is cached keyed by
content fingerprint and reused untouched on an identical
rerun and on replay (same inode/mtime, identical result);
editing the file misses the harness cache; --no-cache stores
no harness; a negative replay minimal reproduces; test
cases run in bounded parallel batches with results in
discovery order; and on Linux x86_64 the first run installs
the shipped user_tests/selective binaries byte-for-byte
instead of compiling them. JSON/list/selective-cache
behaviour stays pinned by tests/test_user_test_cmd_v1.py.

Run: python3 tests/test_user_tests_speed_v1.py
"""

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORGE = os.path.join(ROOT, "forge.py")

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


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


PROP = """\
fn test_ok() -> bool { return true; }
fn prop_under_17(x: int) -> bool { return x < 17; }
fn main() -> int { println("main"); return 0; }
"""

TOKEN = ("qasida-replay:v1:seed=17:count=200:lo=0:hi=1000"
         ":minimal=17")


def busy(name):
    return (f"fn {name}() -> bool {{\n"
            "    let start: int = clock_micros();\n"
            "    let mut i: int = 0;\n"
            "    while clock_micros() - start < 2000000 "
            "{ i = i + 1; }\n"
            "    return i > 0;\n}\n")


def main():
    linux64 = (sys.platform == "linux"
               and platform.machine() in ("x86_64", "AMD64"))
    with tempfile.TemporaryDirectory(
            prefix="qasida_user_speed_") as td:
        cache = os.path.join(td, "cache")
        env = dict(os.environ, QASIDA_CACHE_DIR=cache,
                   QASIDA_TEST_CACHE=os.path.join(
                       td, "test-cache.json"),
                   HOME=td)
        env.pop("QASIDA_NO_SHIPPED_TOOLS", None)
        env.pop("QASIDA_SHIPPED_TOOLS_DIR", None)

        def run(*argv):
            start = time.time()
            proc = subprocess.run(
                [sys.executable, FORGE, *argv], cwd=td, env=env,
                capture_output=True, text=True, check=False,
                timeout=300)
            return proc, time.time() - start

        def harnesses():
            if not os.path.isdir(cache):
                return {}
            return {name: os.stat(os.path.join(cache, name))
                    for name in os.listdir(cache)
                    if name.startswith("user-test-harness-")}

        prop = os.path.join(td, "verify_prop.fg")
        with open(prop, "w", encoding="utf-8") as fh:
            fh.write(PROP)

        first, first_wall = run("test", prop)
        check("shrink exact 400 -> 17 in 9 steps",
              first.returncode == 1
              and "raw failing case 400 shrunk to "
                  "minimal 17 (9 shrink steps)"
                  in first.stdout
              and f"--replay {TOKEN}" in first.stdout,
              first.stdout + first.stderr)
        stored = harnesses()
        check("harness cached after first run",
              len(stored) == 1, sorted(stored))
        if linux64:
            shipped = os.path.join(
                ROOT, "forge_lang", "bin", "tools")
            for tool in ("user_tests", "selective"):
                installed = [name for name in os.listdir(cache)
                             if name.startswith(tool + "-")]
                check(f"shipped {tool} installed, not compiled",
                      len(installed) == 1
                      and sha(os.path.join(cache, installed[0]))
                      == sha(os.path.join(shipped, tool)),
                      installed)

        second, second_wall = run("test", prop, "--json")
        payload = json.loads(second.stdout)
        result = payload["results"][1]
        check("identical rerun, identical result",
              second.returncode == 1
              and result["raw_fail"] == 400
              and result["shrunk_fail"] == 17
              and result["shrink_steps"] == 9
              and result["replay_token"] == TOKEN
              and payload["cached"] is False, payload)
        check("rerun reuses harness untouched",
              harnesses().keys() == stored.keys()
              and all(os.stat(os.path.join(cache, name)).st_ino
                      == stamp.st_ino
                      and os.stat(
                          os.path.join(cache, name)).st_mtime_ns
                      == stamp.st_mtime_ns
                      for name, stamp in stored.items()))
        print(f"timing: first {first_wall:.2f}s "
              f"rerun {second_wall:.2f}s")

        replay, _ = run("test", prop, "--replay", TOKEN)
        check("replay reproduces at minimal 17",
              replay.returncode == 0
              and "replay reproduced the failure"
                  in replay.stdout, replay.stdout + replay.stderr)
        check("replay reuses the same harness",
              harnesses().keys() == stored.keys())

        # --no-cache bypasses the harness cache entirely.
        before = set(harnesses())
        nocache, _ = run("test", prop, "--no-cache")
        check("--no-cache same shrink, stores no harness",
              nocache.returncode == 1
              and "minimal 17" in nocache.stdout
              and set(harnesses()) == before,
              nocache.stdout + nocache.stderr)

        # Editing the file changes the fingerprint: new
        # harness, new boundary.
        with open(prop, "w", encoding="utf-8") as fh:
            fh.write(PROP.replace("x < 17", "x < 42"))
        edited, _ = run("test", prop)
        check("edit misses harness cache, shrinks to 42",
              edited.returncode == 1
              and "shrunk to minimal 42" in edited.stdout
              and len(harnesses()) == len(before) + 1,
              edited.stdout + edited.stderr)

        # Negative boundary: shrink and replay below zero.
        neg = os.path.join(td, "neg.fg")
        with open(neg, "w", encoding="utf-8") as fh:
            fh.write("fn prop_under_neg(x: int) -> bool "
                     "{ return x < 0 - 33; }\n")
        neg_run, _ = run("test", neg, "--lo", "-100",
                         "--hi", "100", "--json")
        neg_result = json.loads(neg_run.stdout)["results"][0]
        check("negative shrink boundary -33",
              neg_run.returncode == 1
              and neg_result["shrunk_fail"] == -33
              and neg_result["replay_token"].endswith(
                  "minimal=-33"), neg_result)
        neg_replay, _ = run(
            "test", neg, "--replay",
            neg_result["replay_token"])
        check("negative replay reproduces",
              neg_replay.returncode == 0
              and "replay reproduced the failure"
                  in neg_replay.stdout,
              neg_replay.stdout + neg_replay.stderr)

        # Bounded parallel batches: four 2s busy tests plus
        # a failing property, results in discovery order.
        # Serial would take >= 8s of busy time alone on the
        # harness-cached second run.
        par = os.path.join(td, "par.fg")
        with open(par, "w", encoding="utf-8") as fh:
            fh.write(busy("test_a") + busy("test_b")
                     + busy("test_c") + busy("test_d")
                     + "fn prop_under_17(x: int) -> bool "
                       "{ return x < 17; }\n")
        run("test", par)
        par_run, par_wall = run("test", par)
        names = [line.split()[1] for line in
                 par_run.stdout.splitlines()
                 if line.startswith(("PASS ", "FAIL "))]
        check("parallel results in discovery order",
              names == ["test_a", "test_b", "test_c",
                        "test_d", "prop_under_17"], names)
        # Internal elapsed excludes fingerprint/cache spawns:
        # four 2s busy tests in one batch take ~2s, serial
        # would take >= 8s of busy time alone.
        match = re.search(r"passed in ([0-9.]+)s",
                          par_run.stdout)
        internal = float(match.group(1)) if match else 999.0
        check("parallel batch beats serial busy time",
              internal < 6.0, f"internal {internal:.2f}s")
        print(f"timing: parallel cached-harness run "
              f"wall {par_wall:.2f}s internal {internal:.2f}s")

    print(f"user_tests_speed_v1: {PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
