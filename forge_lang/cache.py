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
from .lexer import tokenize

_MAX_ENTRIES = 64
_STDLIB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stdlib")
# Avoid re-reading/re-hashing unchanged files when (realpath, mtime_ns, size) match.
_DIGEST_MEMO: dict[tuple[str, int, int], tuple[tuple[str, int, int, str], tuple[str, ...]]] = {}


def _stat_digest_and_imports(real):
    """Return (sig_tuple, imports_tuple) using memoized stat metadata."""
    try:
        st = os.stat(real)
    except OSError:
        return (real, -1, -1, ""), ()
    stamp = (real, st.st_mtime_ns, st.st_size)
    memo = _DIGEST_MEMO.get(stamp)
    if memo is not None:
        return memo
    try:
        with open(real, "rb") as f:
            raw = f.read()
    except OSError:
        return (real, -1, -1, ""), ()
    digest = hashlib.sha256(raw).hexdigest()
    imports = _extract_imports_from_text(raw.decode("utf-8", errors="ignore"))
    entry = ((real, st.st_mtime_ns, st.st_size, digest), imports)
    if len(_DIGEST_MEMO) > 512:
        _DIGEST_MEMO.clear()
    _DIGEST_MEMO[stamp] = entry
    return entry


def _extract_imports_from_text(text):
    """Extract imported path strings using the real lexer when possible."""
    try:
        toks = tokenize(text)
    except ForgeError:
        return ()
    out = []
    for i in range(len(toks) - 1):
        if toks[i].kind == "KEYWORD" and toks[i].value == "import" and toks[i + 1].kind == "STR":
            out.append(toks[i + 1].value)
    return tuple(out)


def _resolve_import(base, imp):
    candidates = (
        os.path.join(base, imp),
        os.path.join(os.getcwd(), imp),
        os.path.join(_STDLIB_DIR, os.path.basename(imp)),
    )
    return next((c for c in candidates if os.path.exists(c)), None)


def _collect_import_sigs(path, seen=None):
    """Return a sorted tuple of file signatures for `path` and its imports."""
    if seen is None:
        seen = set()
    real = os.path.realpath(path)
    if real in seen:
        return ()
    seen.add(real)
    sig, imports = _stat_digest_and_imports(real)
    out = [sig]
    base = os.path.dirname(real)
    for imp in imports:
        found = _resolve_import(base, imp)
        if found is not None:
            out.extend(_collect_import_sigs(found, seen))
    return tuple(sorted(set(out)))


def buffer_import_sigs(text, base_dir):
    """Compute a signature tuple covering `text` and all imports relative to `base_dir`."""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    out = [(digest,)]
    seen = set()
    for imp in _extract_imports_from_text(text):
        found = _resolve_import(base_dir, imp)
        if found is not None:
            out.extend(_collect_import_sigs(found, seen))
    return tuple(out)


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

    def lsp_diagnostics(self, uri, text, base_dir, compute_fn):
        """Cache LSP diagnostics by (uri, content_hash, transitive import sigs)."""
        key = ("lsp_diag", uri or "", "safe", "native")
        sig = buffer_import_sigs(text, base_dir)
        cached = self._get(key, sig)
        if cached is not None:
            return cached
        result = compute_fn()
        self._put(key, sig, result)
        return result


GLOBAL_CACHE = IncrementalCache()
