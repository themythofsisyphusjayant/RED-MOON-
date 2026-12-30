"""`qasida daemon`: persistent JSON-lines check server.

A one-shot `qasida check --incremental` still pays Python +
compiler-module startup on every invocation, so even a cache
hit costs hundreds of milliseconds under load. The daemon pays
that startup once, then answers check requests over stdin /
stdout, one JSON object per line:

    -> {"id": 1, "method": "check", "file": "prog.fg"}
    <- {"id": 1, "ok": true, "exit_code": 0, "file": "prog.fg",
        "error_count": 0, "warning_count": 0, "diagnostics": [],
        "warnings": [], "cache_hit": true, "elapsed_ms": 0.4}
    -> {"id": 2, "method": "ping"}       <- {"id": 2, "ok": true, ...}
    -> {"id": 3, "method": "shutdown"}   (daemon exits 0)

On startup the daemon emits one ready line
``{"method": "ready", "version": ...}`` after the compiler
modules are imported, so a client can tell warm from cold.

Check semantics are exactly `check --incremental
--error-format json`: same diagnostics payload, same exit-code
rule (1 on errors, or on warnings with ``"werror": true``).
Optional request fields mirror the CLI flags: ``mode``
(safe|fast), ``target`` (native|big32|wasm), ``freestanding``
and ``werror`` booleans.

Caching is two layers over the existing diagnostics cache:
an in-memory LRU keyed by the same content hash the on-disk
cache uses (file + transitive imports + flags + diagnostics
and compiler version), falling back to
``cached_file_diagnostics``. Any edit to the file or an import,
or a compiler upgrade, changes the key, so a warm answer is
never stale. Bad requests get an error response; the daemon
keeps serving.
"""

import json
import sys
import time
from collections import OrderedDict

from . import __version__ as VERSION
from .diagnostics import _content_key, cached_file_diagnostics
from .errors import ForgeError

_MAX_ENTRIES = 128
_MODES = ("safe", "fast")
_TARGETS = ("native", "big32", "wasm")


class CheckDaemon:
    """Stateful check handler: in-memory cache over the disk cache."""

    def __init__(self, max_entries=_MAX_ENTRIES):
        self._max = max_entries
        self._store = OrderedDict()
        self.hits = 0
        self.misses = 0

    def check(self, req):
        path = req.get("file")
        if not isinstance(path, str) or not path:
            return {"ok": False, "exit_code": 2,
                    "error": "check request needs a 'file' string"}
        mode = req.get("mode", "safe")
        target = req.get("target", "native")
        if mode not in _MODES or target not in _TARGETS:
            return {"ok": False, "exit_code": 2, "file": path,
                    "error": f"mode must be one of {_MODES}, "
                             f"target one of {_TARGETS}"}
        freestanding = bool(req.get("freestanding", False))
        werror = bool(req.get("werror", False))
        start = time.perf_counter()
        try:
            with open(path, "rb"):
                pass
        except OSError:
            err = ForgeError(f"file not found: {path}", code="E001")
            return self._response(path, [err.to_dict(path)], [],
                                  werror, False, start)
        # The content key covers the file, its transitive
        # imports, the flags, and the diagnostics + compiler
        # version, so it is the whole invalidation story.
        key = _content_key(path, mode, target, freestanding, werror)
        payload = self._store.get(key)
        if payload is not None:
            self._store.move_to_end(key)
            self.hits += 1
            hit = True
        else:
            self.misses += 1
            payload, hit = cached_file_diagnostics(
                path, mode=mode, target=target,
                freestanding=freestanding, werror=werror)
            self._store[key] = payload
            while len(self._store) > self._max:
                self._store.popitem(last=False)
        return self._response(path, payload["errors"],
                              payload["warnings"], werror, hit, start)

    @staticmethod
    def _response(path, errors, warnings, werror, hit, start):
        ok = not errors and not (werror and warnings)
        return {
            "ok": ok,
            "exit_code": 0 if ok else 1,
            "file": path,
            "error_count": len(errors),
            "warning_count": len(warnings),
            "diagnostics": errors,
            "warnings": warnings,
            "cache_hit": hit,
            "elapsed_ms": round((time.perf_counter() - start) * 1000, 3),
        }

    def handle(self, req):
        """One request dict -> (response dict, keep_serving)."""
        if not isinstance(req, dict):
            return {"ok": False, "exit_code": 2,
                    "error": "request must be a JSON object"}, True
        method = req.get("method", "check")
        if method == "check":
            resp = self.check(req)
        elif method == "ping":
            resp = {"ok": True, "exit_code": 0, "version": VERSION,
                    "hits": self.hits, "misses": self.misses}
        elif method in ("shutdown", "exit"):
            resp = {"ok": True, "exit_code": 0}
            resp["id"] = req.get("id")
            return resp, False
        else:
            resp = {"ok": False, "exit_code": 2,
                    "error": f"unknown method: {method!r} "
                             "(check|ping|shutdown)"}
        resp["id"] = req.get("id")
        return resp, True


def serve(stdin=None, stdout=None):
    """Run the JSON-lines loop until shutdown or EOF. Returns 0."""
    stdin = stdin if stdin is not None else sys.stdin
    stdout = stdout if stdout is not None else sys.stdout
    daemon = CheckDaemon()
    # Importing this module already pulled in diagnostics; the
    # checker/compiler load lazily on the first cold check, the
    # same one-time cost a one-shot check pays every time.
    stdout.write(json.dumps({"method": "ready",
                             "version": VERSION}) + "\n")
    stdout.flush()
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError as exc:
            resp, keep = ({"id": None, "ok": False, "exit_code": 2,
                           "error": f"bad JSON: {exc}"}, True)
        else:
            resp, keep = daemon.handle(req)
        stdout.write(json.dumps(resp) + "\n")
        stdout.flush()
        if not keep:
            break
    return 0
