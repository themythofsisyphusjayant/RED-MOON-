#!/usr/bin/env python3
"""`qasida daemon`: warm JSON-lines checks.

Pins: identical diagnostics/exit codes to one-shot
`check --incremental --error-format json`, invalidation on
edit and on imported-file edit, bad-request survival, and
warm latency (median of interleaved rounds < 50 ms, and far
below a one-shot incremental invocation measured the same way).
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

GOOD = "fn main() -> int { return 0; }\n"
BAD = 'fn main() -> int { return "nope"; }\n'


def _write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class Daemon:
    def __init__(self, env):
        self.proc = subprocess.Popen(
            [sys.executable, FORGE, "--python", "daemon"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, env=env)
        ready = json.loads(self.proc.stdout.readline())
        assert ready["method"] == "ready", ready
        self.next_id = 0

    def request(self, req):
        self.next_id += 1
        req = {"id": self.next_id, **req}
        start = time.perf_counter()
        self.proc.stdin.write(json.dumps(req) + "\n")
        self.proc.stdin.flush()
        resp = json.loads(self.proc.stdout.readline())
        elapsed_ms = (time.perf_counter() - start) * 1000
        assert resp["id"] == self.next_id, resp
        return resp, elapsed_ms

    def check(self, path, **kw):
        return self.request({"method": "check", "file": path, **kw})

    def close(self):
        resp, _ = self.request({"method": "shutdown"})
        assert resp["ok"] is True
        assert self.proc.wait(timeout=30) == 0


def _oneshot(path, env):
    start = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, FORGE, "--python", "check", "--incremental",
         "--error-format", "json", path],
        capture_output=True, text=True, env=env, timeout=120, check=False)
    elapsed_ms = (time.perf_counter() - start) * 1000
    return proc, json.loads(proc.stdout), elapsed_ms


def main():
    with tempfile.TemporaryDirectory() as td:
        env = dict(os.environ)
        env["QASIDA_DIAG_CACHE"] = os.path.join(td, "diag-cache")
        main_fg = os.path.join(td, "main.fg")
        helper = os.path.join(td, "helper.fg")
        _write(main_fg, GOOD)

        daemon = Daemon(env)
        try:
            # Cold then warm: same verdict, second is a cache hit.
            cold, _ = daemon.check(main_fg)
            assert cold["ok"] is True and cold["exit_code"] == 0, cold
            warm, _ = daemon.check(main_fg)
            assert warm["ok"] is True and warm["cache_hit"] is True, warm
            assert warm["diagnostics"] == cold["diagnostics"] == []

            # Warm latency, interleaved with one-shot incremental
            # invocations so machine load hits both equally.
            warm_ms, oneshot_ms = [], []
            for _ in range(7):
                _, ms = daemon.check(main_fg)
                warm_ms.append(ms)
                proc, payload, ms = _oneshot(main_fg, env)
                oneshot_ms.append(ms)
                assert proc.returncode == 0 and payload["ok"] is True
                assert payload["diagnostics"] == warm["diagnostics"]
            warm_med = statistics.median(warm_ms)
            oneshot_med = statistics.median(oneshot_ms)
            print(f"daemon warm median {warm_med:.2f} ms; "
                  f"one-shot incremental median {oneshot_med:.1f} ms")
            assert warm_med < 50, warm_ms
            assert warm_med * 5 < oneshot_med, (warm_ms, oneshot_ms)

            # Edit invalidation + identical errors to one-shot.
            _write(main_fg, BAD)
            bad, _ = daemon.check(main_fg)
            assert bad["ok"] is False and bad["exit_code"] == 1, bad
            assert bad["cache_hit"] is False, bad
            proc, payload, _ = _oneshot(main_fg, env)
            assert proc.returncode == bad["exit_code"] == 1
            assert payload["diagnostics"] == bad["diagnostics"], (
                payload, bad)
            assert payload["warnings"] == bad["warnings"]
            # Warm repeat of the error is a hit with identical text.
            bad2, _ = daemon.check(main_fg)
            assert bad2["cache_hit"] is True
            assert bad2["diagnostics"] == bad["diagnostics"]

            # Import invalidation: editing the helper flips verdict.
            _write(helper, "fn answer() -> int { return 42; }\n")
            _write(main_fg, 'import "helper.fg";\n'
                            "fn main() -> int { return answer() - 42; }\n")
            ok, _ = daemon.check(main_fg)
            assert ok["ok"] is True, ok
            _write(helper, 'fn answer() -> int { return "bad"; }\n')
            broken, _ = daemon.check(main_fg)
            assert broken["ok"] is False and broken["exit_code"] == 1, broken
            assert broken["cache_hit"] is False, broken

            # Missing file matches the CLI JSON error shape.
            missing, _ = daemon.check(os.path.join(td, "nope.fg"))
            assert missing["ok"] is False and missing["exit_code"] == 1
            assert missing["diagnostics"][0]["code"] == "E001", missing

            # Bad requests do not kill the daemon.
            daemon.proc.stdin.write("not json\n")
            daemon.proc.stdin.flush()
            resp = json.loads(daemon.proc.stdout.readline())
            assert resp["ok"] is False and resp["exit_code"] == 2, resp
            resp, _ = daemon.request({"method": "bogus"})
            assert resp["ok"] is False and resp["exit_code"] == 2, resp
            resp, _ = daemon.request({"method": "ping"})
            assert resp["ok"] is True and resp["hits"] >= 1, resp
        finally:
            daemon.close()
    print("test_daemon_check_v1: PASS")


if __name__ == "__main__":
    main()
