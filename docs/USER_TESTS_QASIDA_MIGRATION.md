# User-program tests: Qasida migration (migrated)

`forge_lang/user_tests.py` is now a thin launcher (the named
Python exception) forwarding the file path (as given,
absolute, and realpath), repo root, cwd, stdlib dir, the
tool's own path, a tmp prefix, the Python executable, and the
run options (seed/trials/lo/hi/json/cache/use-cache/timeout/
replay/list) to `forge_lang/tools_qasida/user_tests.fg`,
built and cached via `forge_lang/bootstrap_launcher.py`
exactly as selective/lint/daemon do. Discovery and signature
validation, harness generation (user `main` renamed out of
the way, local imports absolutised, `propcheck_run.fg`
imported when needed), compiling the harness in safe mode
through the compiler CLI, running each test in its own
process with a timeout, QTEST interpretation, property
shrink reporting, replay tokens (make and parse), the
content fingerprint, the selective pass-cache decision, and
text/JSON reporting all live in Qasida. The launcher API
(`run_user_tests`, `discover`) is unchanged; a QERR reply
from the Qasida program becomes `ForgeError` with line/col.

The cache file itself stays owned by the selective tool
(also Qasida, `tools_qasida/selective.fg`): load/save,
the default cache path, and the core compiler fingerprint
are read through its launcher entry points, so the pass-cache
format has one owner and unknown roots/fields keep being
preserved on save.

## Parity

`tests/test_user_test_cmd_v1.py` passes unchanged: passing
file (user main not run), cached second run, edit
invalidation, shrink to the exact boundary (42) with a
replay token that reproduces, text-mode shrink/replay line,
assert-abort isolation, pair shrink, no-tests/bad-signature
errors, and `--list`. `tests/test_user_tests_qasida_v1.py`
plus `tests/user_tests_parity.fg` (Qasida-side, driving the
binary directly) pin discovery shapes and rejections
(extern/generic/bad params, comments ignored), local-import
absolutisation, fingerprint invalidation when an imported
file changes, per-test timeout, and replay/range/trials
errors.

## Fingerprint version

The content fingerprint composition is version 2: transitive
imports are identified by normalised absolute path (v1 used
realpath) and this tool's own bytes are included, so a
user-tests change invalidates cached passes. Version 1
entries simply do not match and rerun; only all-pass runs
are cached, as before.

## Limits

- Discovery is a lexical top-level scan (comments/strings
  skipped, nested and impl functions ignored,
  extern/generic/async recognised), not the full parser: a
  syntactically invalid file can `--list` tests and then
  fail at harness compile, where the compiler reports the
  real error.
- Int properties only; shrinking assumes a threshold-like
  property (the shrunk case always still fails, but may not
  be the global minimum for a non-monotonic property). Pair
  properties shrink by decrement and get no replay token.
- The user's `main` is renamed and not run; tests must not
  call `main`.
- Per-test timeout uses the external `timeout` command (a
  test exiting 124 itself is reported as a timeout, still a
  failure, never cached).
- Each run spawns the cached binary; cache/core-fingerprint
  reads spawn the selective binary through its launcher.
