# Selective tests: Qasida migration design (not yet migrated)

`forge_lang/selective_tests.py` (608 lines) is the next tool to
move to `forge_lang/tools_qasida/selective.fg`, reusing
`forge_lang/bootstrap_launcher.py` exactly as lint/daemon do:
the Python module shrinks to a ~40-line launcher forwarding
root/patterns/changed/list/json/cache/timeout, and
`user_tests.py`'s imports (`core_fingerprint`,
`default_cache_path`, `load_cache`, `save_cache`) either keep a
delegating shim or move to the same JSON interface.

## Why not in the launcher-helper slice

Parity surface is much larger than lint/daemon: Python `ast`
import extraction, string-literal dependency scopes, embedded
`import "x.fg"` expansion, fnmatch patterns, SHA-256 content
fingerprints, the pass-cache JSON format, changed-path
force-all rules, and subprocess timeout/output shaping. A
half-parity port would silently skip tests that should run,
which is the one failure mode selective mode must never have
(it may only ever run more, never less).

## Port plan

1. Capture the oracle first: `plan_tests`/`format_plan`/JSON
   output over fixture trees (cache mode, `--changed` core /
   stdlib / unknown / test-only paths, patterns, scopes,
   globbing tests, missing cache, corrupt cache), plus
   `run_plan` pass/fail/timeout cache updates.
2. Implement `selective.fg` against that oracle. Stdlib already
   has `hashlib.fg`, `glob.fg`, `json.fg`, `pathlib.fg`; the
   open pieces are a Python-import scanner equivalent to the
   `ast` walk (line-based import/string scan is acceptable only
   if the oracle shows it never extracts *fewer* deps) and
   subprocess timeout capture.
3. Fingerprints: keep SHA-256 byte-for-byte so existing pass
   caches stay valid; if that proves impractical, bump the
   cache format version so old entries invalidate (run more),
   never reinterpret them.
4. Ship with `tests/test_selective_qasida_v1.py` +
   `tests/selective_parity.fg`; `test_selective_tests_v1.py`
   must pass unchanged. Add `tools_qasida/selective.fg` to
   package data (already globbed) and to selective's own
   `CORE_FILES`.
