"""In-process incremental check/graph cache with transitive import invalidation.

Used by `forge_lang/mcp_server.py` and `forge_lang/lsp.py` so repeated checks
and semantic-graph queries on unchanged files (including all imported modules)
return in sub-millisecond time instead of re-lexing, re-parsing, and re-checking.
"""

import hashlib
import os
from collections import OrderedDict

from .checker import check_multi
from .compiler import load_program
from .errors import ForgeError
from .graph import build_graph

_MAX_ENTRIES = 64
_STDLIB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stdlib")


def _file_sig(path):
    """Return (realpath, mtime_ns, size, sha256) for `path`, or None if missing."""
    try:
        real = os.path.realpath(path)
        st = os.stat(real)
        with open(real, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        return (real, st.st_mtime_ns, st.st_size, digest)
    except OSError:
        return None


def _collect_import_sigs(path, seen=None):
    """Return a sorted tuple of file signatures for `path` and its imports."""
    if seen is None:
        seen = set()
    real = os.path.realpath(path)
    if real in seen:
        return ()
    seen.add(real)
    sig = _file_sig(real)
    if sig is None:
        return ((real, -1, -1, ""),)
    out = [sig]
    base = os.path.dirname(real)
    try:
        with open(real, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return tuple(out)
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith('import "'):
            continue
        rest = s[len('import "'):]
        q = rest.find('"')
        if q < 0:
            continue
        imp = rest[:q]
        candidates = (
            os.path.join(base, imp),
            os.path.join(os.getcwd(), imp),
            os.path.join(_STDLIB_DIR, os.path.basename(imp)),
        )
        found = next((c for c in candidates if os.path.exists(c)), None)
        if found is not None:
            out.extend(_collect_import_sigs(found, seen))
    return tuple(sorted(set(out)))


class IncrementalCache:
    """Bounded LRU cache keyed by (kind, realpath, mode, target) and file/import sigs."""

    def __init__(self, max_entries=_MAX_ENTRIES):
        self._max = max_entries
        self._store = OrderedDict()
        self.hits = 0
        self.misses = 0

    def clear(self):
        self._store.clear()
        self.hits = 0
        self.misses = 0

    def _get(self, key, sig):
        entry = self._store.get(key)
        if entry is not None and entry[0] == sig:
            self._store.move_to_end(key)
            self.hits += 1
            return entry[1]
        self.misses += 1
        return None

    def _put(self, key, sig, value):
        self._store[key] = (sig, value)
        self._store.move_to_end(key)
        while len(self._store) > self._max:
            self._store.popitem(last=False)

    def check(self, path, mode="safe", target="native"):
        real = os.path.realpath(path)
        key = ("check", real, mode, target)
        sig = _collect_import_sigs(real)
        cached = self._get(key, sig)
        if cached is not None:
            return cached
        try:
            prog = load_program(path)
        except ForgeError as e:
            result = {"ok": False, "file": path, "error_count": 1, "diagnostics": [e.to_dict(path)]}
            self._put(key, sig, result)
            return result
        _eff, _cap, errors = check_multi(prog, require_main=False, target=target, mode=mode)
        result = {
            "ok": len(errors) == 0,
            "file": path,
            "error_count": len(errors),
            "diagnostics": [e.to_dict(path) for e in errors],
        }
        self._put(key, sig, result)
        return result

    def graph(self, path, mode="safe", target="native"):
        real = os.path.realpath(path)
        key = ("graph", real, mode, target)
        sig = _collect_import_sigs(real)
        cached = self._get(key, sig)
        if cached is not None:
            return cached
        result = build_graph(path, mode=mode, target=target)
        self._put(key, sig, result)
        return result


GLOBAL_CACHE = IncrementalCache()
