# Selective tests: Qasida migration (migrated)

`forge_lang/selective_tests.py` is now a thin launcher (the
named Python exception) forwarding root/patterns/changed/
list/json/cache/timeout and the environment values Qasida
cannot read itself (home, `$QASIDA_TEST_CACHE`, the Python
executable, the root realpath, the epoch second) to
`forge_lang/tools_qasida/selective.fg`, built and cached via
`forge_lang/bootstrap_launcher.py` exactly as lint/daemon do.
Discovery, dependency extraction, the core-import closure,
SHA-256 fingerprints, the pass-cache JSON format, changed-path
force-all rules, fnmatch patterns, plan formatting/JSON, and
running the plan with per-test timeouts all live in Qasida.
`user_tests.py`'s imports (`core_fingerprint`,
`default_cache_path`, `load_cache`, `save_cache`) keep working
through the launcher's delegating shims.

## Parity rule

Selection may only ever run more tests than the old Python
implementation, never fewer. The oracle was captured first
(`plan_tests` selections for representative changed paths on
the real repo: core, stdlib module, tooling module, test-only,
unknown, CI, runtime, example) and the Qasida selection is a
superset-or-equal for every case, pinned as subset assertions
in `tests/test_selective_qasida_v1.py` plus
`tests/selective_parity.fg`; `tests/test_selective_tests_v1.py`
passes unchanged (26/26).

Extraction is a conservative superset of the old AST walk: a
byte scan for `forge_lang` dotted names and import statements
(including `from forge_lang import x` and relative imports,
which the AST version missed), quoted-string literals with
`os.path.join` reconstruction (direct string arguments only)
and adjacent-literal concatenation, path-like tokens anywhere
in the file (comments included), embedded `import "x.fg"`
expansion (transitive), the test-name-to-stdlib stem, and
wholesale directory scopes for globbing tests. A static scan
cannot prove a test never invokes the compiler dynamically, so
`invokes_core` is conservatively always true: a core change
invalidates every cached pass. The core-import closure never
enters the dispatchers (cli/dispatch/launcher), which lazily
import per-subcommand tooling.

## Fingerprints and cache version

SHA-256 is embedded in `selective.fg` (same construction as
stdlib `hashlib.fg`; tool programs cannot rely on
cwd-relative stdlib imports). `core_fingerprint` keeps the
exact old byte construction over `CORE_FILES`, which now also
lists `forge_lang/selective_tests.py` and
`forge_lang/tools_qasida/selective.fg`, so a selective-mode
change invalidates cached passes and selects everything. The
per-test fingerprint composition is version 2 (per-file
segment digests, so scope files are hashed once per plan) and
the pass cache is version 2: version 1 entries are never
reinterpreted, they simply do not match and the tests run
again. Unknown cache roots/fields are preserved on save.

## Limits

- Each launcher API call spawns the cached selective binary
  (first call builds it once, content-keyed).
- Per-test timeout uses the external `timeout` command; a test
  exiting 124 by itself is reported as a timeout (still a
  failure, still never cached).
- Plan extraction is a raw-text scan, so a path mentioned only
  in a comment still selects its dependents (run more).
