# tools/ scripts: Qasida migration (migrated)

Eight `tools/*.py` scripts are now thin launchers (the
named Python exception) forwarding argv — plus, where
needed, the values Qasida cannot read itself (repo root, `$RUFF`, `$PATH`,
`$HOME`, the Python interpreter, a scratch file) — to
Qasida programs in `forge_lang/tools_qasida/`,
built and cached via `forge_lang/bootstrap_launcher.py`
exactly as guide/lint/pkg/selective/user-tests do. The
entry points and outputs are unchanged:
`python3 tools/<name>.py ...` works as before, including
in CI (`tools/complexity_ratchet.py` in the tools job,
`tools/simulate_cuda.py` from `tests/run_tests.py`,
`tools/gen_specs.py --check` and
`tools/check_stdlib.py` in the specs/stdlib step).

| tool | Python before | launcher now | Qasida program |
| --- | ---: | ---: | --- |
| `gen_font.py` | 178 | 34 | `gen_font.fg` |
| `simulate_cuda.py` | 128 | 35 | `simulate_cuda.fg` |
| `complexity_ratchet.py` | 99 | 55 | `complexity_ratchet.fg` |
| `rebase_soc2.py` | 73 | 34 | `rebase_soc2.fg` |
| `make_static_registry.py` | 71 | 35 | `make_static_registry.fg` |
| `read_coredump.py` | 69 | 34 | `read_coredump.fg` |
| `gen_specs.py` | 391 | 54 | `gen_specs.fg` |
| `check_stdlib.py` | 34 | 53 | `check_stdlib.fg` |
| total | 1043 | 334 | net 709 fewer Python lines |

What moved: glyph data/validation/emission (gen_font);
dot/matmul/embedding/layernorm/causal-attention/fp16
simulation with its assertions and Python-repr-style
float rendering (simulate_cuda, no numpy anymore);
ruff resolution, JSON output parsing, baseline
load/update, violation/PASS reporting
(complexity_ratchet); word-boundary literal scanning and
shifting (rebase_soc2); QCD1 checksum verification,
parsing, and reporting (read_coredump); directory
walking, copying, sha256, and the exact
`json.dump(indent=2)` manifest rendering
(make_static_registry); declaration scanning,
specs rendering, and drift checking (gen_specs);
stdlib listing, standalone checking, counting, and
reporting (check_stdlib). The last two delegate the
checking itself to the compiler — one reference-
compiler invocation per module, through a scratch
wrapper importing the module plus a dummy main, which
preserves the old standalone `require_main=False`
semantics (the hosted compiler lags the reference
syntax — typed `fails`, `readonly` — so it cannot
check every stdlib module yet and is not used here).

## Parity

`tests/test_tools_qasida_v1.py` pins the exact
pre-migration outputs: gen_font stdout/file bytes by
sha256, the full simulate_cuda demo text, rebase_soc2
report/file/`--check`/usage, read_coredump
report/usage/corrupt-checksum rejection,
make_static_registry manifest bytes and copied tree
(including rerun-over-existing-output), and
complexity_ratchet against a fake ruff (violation text,
`--update` baseline bytes, PASS text, ruff-missing exit
2), and gen_specs/check_stdlib on a synthetic stdlib
(counts, clause rendering, inferred/unknown levels,
drift messages, check counts and failure shape).
Full-tree gen_specs parity is byte-exact:
`--stdout` reproduces the committed `specs/stdlib.md`
(191 functions in 38 modules, 4 invariant structs),
pinned by `tests/test_specs_v1.py`; check_stdlib
reports the full `743/743 passed` count.
`tests/tools_parity.fg` (Qasida-side, driving the built
binaries directly) pins the same shapes from inside
Qasida. Existing gates that exercise these tools
keep passing unchanged: `tests/test_pkg_remote_v1.py`
(static registry), `tests/test_systems_batch_y_v1.py`
(coredump reader), `tests/test_library_day_20261222.py`
(complexity ratchet), and the simulate_cuda needles in
`tests/run_tests.py`.

## Limits

- Error paths that were Python tracebacks (missing input
  file, unwritable output) now print a one-line message
  to stderr and exit 1; read_coredump keeps the exact
  `ValueError: ...` message text. Success and usage
  outputs are byte-identical.
- simulate_cuda float rendering is 16 significant
  digits, correctly rounded from the exact binary value:
  byte-identical to Python `repr` for every value the
  demo prints, but not a general shortest-repr (a value
  needing 17 digits renders one digit shorter), and the
  supported magnitude range is roughly [2^-7, 2^52).
  fp16 rounding covers normal-range values (the demo's
  are exact small integers); subnormals/overflow are out
  of scope.
- make_static_registry removes an existing output tree
  via POSIX `rm -rf` (the pkg precedent) and refuses a
  non-directory output path instead of raising.
  Manifest string escaping matches Python for ASCII
  names; other control characters render as the
  replacement escape and non-ASCII bytes pass through as
  UTF-8 where Python `ensure_ascii` would emit `\uXXXX`
  (valid JSON either way).
- complexity_ratchet PATH search checks existence only
  (`shutil.which` also checks the executable bit); a
  non-executable `ruff` on PATH surfaces as unparsable
  output, exit 2 either way. Ruff JSON is scanned for
  `filename`/`message` pairs in ruff's emitted order.
- gen_specs extraction is a textual scan of the
  declaration lines, whitespace-normalised, not the
  parser + `fmt_expr`: formatter-canonical sources
  (the stdlib) render byte-identically, but a
  hand-unformatted clause/signature spacing, or a
  clause wrapped in a shape the scanner does not
  recognise, can render differently from the old
  tool; a syntactically invalid stdlib file no longer
  crashes gen_specs itself (check_stdlib / CI checking
  still catches it, and its inferred levels report
  `unknown`). A `needs` clause alone still does not
  list a function, matching the old collect().
- check_stdlib/gen_specs spawn one reference-compiler
  process per checked module (743 / 38) instead of
  checking in-process, so both are slower than the
  Python originals; failure messages are the first
  diagnostics message, not the old `ForgeError` text.
  Success output and counts are byte-identical.
- Not migrated in this batch: `bootstrap_check.py`,
  `constfold_dump.py`, `monomorph_dump.py` (they drive
  compiler internals / parser / checker directly),
  `fuzz.py` and `interop.py`/`forge_py.py` (seeded
  Python-random parity and ctypes library surfaces),
  `import_torch_weights.py` (the `.pt` branch needs
  torch), `prepare_tinystories.py` (network fetch),
  `bench_compile.py`, `simulate_cu.py`,
  `dist_train_demo.py`.
