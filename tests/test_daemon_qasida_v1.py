#!/usr/bin/env python3
"""Own test: Qasida daemon implementation parity.

The daemon protocol lives in forge_lang/tools_qasida/daemon.fg;
this is the minimal harness exception. It drives `qasida
daemon` over the protocol battery (ready/check/ping/shutdown,
bad JSON, unknown method, validation, missing file, warm
cache hit + latency) and builds/runs tests/daemon_parity.fg
(the Qasida-side test). The pre-existing
tests/test_daemon_check_v1.py pins diagnostics parity against
one-shot `check --incremental --error-format json` and
invalidation on edit/import edit.

Run: python3 tests/test_daemon_qasida_v1.py
"""

import json
import os
import statistics
import subprocess
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORGE = os.path.join(REPO, "forge.py")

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


def main():
    with tempfile.TemporaryDirectory() as td:
        env = dict(os.environ)
        env["QASIDA_DIAG_CACHE"] = os.path.join(td, "diag-cache")
        env["PYTHONPATH"] = REPO
        good = os.path.join(td, "good.fg")
        with open(good, "w", encoding="utf-8") as f:
            f.write("fn main() -> int { return 0; }\n")

        proc = subprocess.Popen(
            [sys.executable, FORGE, "--python", "daemon"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, env=env)
        try:
            ready = json.loads(proc.stdout.readline())
            check("ready", ready.get("method") == "ready"
                  and bool(ready.get("version")), ready)

            def request(req):
                start = time.perf_counter()
                proc.stdin.write(json.dumps(req) + "\n")
                proc.stdin.flush()
                resp = json.loads(proc.stdout.readline())
                return resp, (time.perf_counter() - start) * 1000

            cold, _ = request({"id": 1, "method": "check",
                               "file": good})
            check("cold-ok", cold["ok"] is True
                  and cold["exit_code"] == 0
                  and cold["cache_hit"] is False
                  and cold["diagnostics"] == [], cold)
            warm_ms = []
            warm = None
            for i in range(11):
                warm, ms = request({"id": 2 + i, "method": "check",
                                    "file": good})
                warm_ms.append(ms)
            check("warm-hit", warm["ok"] is True
                  and warm["cache_hit"] is True, warm)
            median = statistics.median(warm_ms)
            print(f"daemon warm median {median:.2f} ms")
            check("warm-latency", median < 50, warm_ms)

            proc.stdin.write("not json\n")
            proc.stdin.flush()
            resp = json.loads(proc.stdout.readline())
            check("bad-json", resp["ok"] is False
                  and resp["exit_code"] == 2
                  and resp["id"] is None
                  and resp["error"].startswith("bad JSON:"), resp)
            resp, _ = request({"id": 20, "method": "bogus"})
            check("unknown-method", resp["exit_code"] == 2
                  and resp["error"] == "unknown method: 'bogus' "
                  "(check|ping|shutdown)", resp)
            resp, _ = request({"id": 21, "method": "check"})
            check("missing-file-field", resp["exit_code"] == 2
                  and resp["error"]
                  == "check request needs a 'file' string", resp)
            resp, _ = request({"id": 22, "method": "check",
                               "file": good, "mode": "wild"})
            check("bad-mode", resp["exit_code"] == 2
                  and resp["file"] == good, resp)
            resp, _ = request({"id": 23, "method": "check",
                               "file": os.path.join(td, "nope.fg")})
            check("missing-file", resp["ok"] is False
                  and resp["exit_code"] == 1
                  and resp["diagnostics"][0]["code"] == "E001", resp)
            resp, _ = request({"id": 24, "method": "ping"})
            check("ping", resp["ok"] is True
                  and resp["hits"] == 11
                  and resp["misses"] == 1, resp)
            resp, _ = request({"id": 25, "method": "shutdown"})
            check("shutdown", resp["ok"] is True
                  and resp["id"] == 25, resp)
            check("exit-0", proc.wait(timeout=30) == 0)
        finally:
            if proc.poll() is None:
                proc.kill()

        # Qasida-side parity test.
        sys.path.insert(0, REPO)
        from forge_lang.daemon import _cache_bin
        daemon_bin = _cache_bin()
        parity_bin = os.path.join(td, "daemon_parity")
        build = subprocess.run(
            [sys.executable, FORGE, "--python", "build",
             os.path.join(REPO, "tests", "daemon_parity.fg"),
             "-o", parity_bin],
            capture_output=True, text=True, env=env, timeout=600,
            check=False)
        check("parity-build", build.returncode == 0,
              build.stdout[-500:] + build.stderr[-500:])
        if build.returncode == 0:
            run = subprocess.run(
                [parity_bin, daemon_bin, td, sys.executable],
                capture_output=True, text=True, env=env,
                timeout=300, check=False)
            print(run.stdout, end="")
            check("parity-fg", run.returncode == 0
                  and "daemon_parity: PASS" in run.stdout,
                  run.stderr[-500:])

    print(f"test_daemon_qasida_v1: {PASS} pass, {FAIL} fail")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
