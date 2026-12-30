# tools/ scripts: Qasida migration (migrated)

Seventeen `tools/*.py` scripts are now thin launchers (the
named Python exception) forwarding argv — plus, where
needed, the values Qasida cannot read itself (repo root, `$RUFF`, `$PATH`,
`$HOME`, the Python interpreter, a scratch file,
cpu count, load average, platform) — to
Qasida programs in `forge_lang/tools_qasida/`,
built and cached via `forge_lang/bootstrap_launcher.py`
exactly as guide/lint/pkg/selective/user-tests do. The
entry points and outputs are unchanged:
`python3 tools/<name>.py ...` works as before, including
in CI (`tools/complexity_ratchet.py` in the tools job,
`tools/simulate_cuda.py` from `tests/run_tests.py`,
`tools/gen_specs.py --check` and
`tools/check_stdlib.py` in the specs/stdlib step,
`tools/bootstrap_check.py` in the bootstrap step).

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
| `bootstrap_check.py` | 231 | 61 | `bootstrap_check.fg` |
| `bench_compile.py` | 208 | 73 | `bench_compile.fg` |
| `simulate_cu.py` | 172 | 54 | `simulate_cu.fg` |
| `fuzz.py` | 665 | 60 | `fuzz.fg` |
| `interop.py` | 733 | 57 | `interop.fg` |
| `forge_py.py` | 246 | 70 | `forge_py.fg` |
| `dist_train_demo.py` | 105 | 61 | `dist_train_demo.fg` |
| `monomorph_dump.py` | 63 | 51 | `monomorph_dump.fg` |
| `constfold_dump.py` | 26 | 51 | `constfold_dump.fg` |
| total | 3492 | 872 | net 2620 fewer Python lines |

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
reporting (check_stdlib); corpus emit comparison and
the split-TU parallel hosted rebuild
(bootstrap_check); cell scheduling, timing,
median/min statistics, machine-info assembly, and
table/JSON reporting (bench_compile); kernel-launch
rewriting to a serial loop, gcc invocation, and run
reporting (simulate_cu); valid-by-construction
seeded program generation, safe/fast/hosted outcome
classification, and summary/corpus reporting
(fuzz); every interop shim generator (C++, embedded
CPython, N-API, JNI + Java class + stub header, Go
c-shared, safe wrappers, Win32, Objective-C,
bit-exact floats, callback registry, dlopen), the
Itanium/JNI manglers, and the stable-ABI manifest
+ symbol checker (interop); the ctypes binding module
generator (forge_py, byte-identical generated module,
import surface preserved by the launcher loading it);
coordinator/worker gradient, all-reduce, SGD, and
reporting over localhost TCP (dist_train_demo);
template/instantiation grouping and reporting over
the compiler's expand view (monomorph_dump); and the
fold-counting pass over the expand view
(constfold_dump). gen_specs/check_stdlib
delegate the checking itself to the compiler — one reference-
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
bootstrap_check, bench_compile, and simulate_cu are
pinned in the same test (exact `--help` text for
bootstrap_check, simulate_cu exact run output and
missing-include rejection, bench_compile
missing-program text and one-cell machine/table/JSON
shape — timings and load vary, so shape not bytes);
the full bootstrap corpus comparison stays CI's own
step, and its output (including the stale-hosted
FAIL shape: first differing line and character
counts) is byte-identical to the Python original's.
fuzz is pinned in the same test (exact `--help`
text, seeded smoke summary, seed-sequence
determinism across runs, a `--compare-hosted`
smoke, and the timeout-0 CRASH shape with corpus
copy); the suite's own fuzz smoke in
`tests/run_tests.py` (5 seeds) keeps passing
unchanged, and a 200-seed `--compare-hosted` run
(seed 0-199) passes with no failures.
interop parity is byte-exact shim generation: the
usage doc, `abi-manifest`/`abi-check` JSON and exit
codes, the manglers, and every generated file
(C++/CPython/dlopen/callback/floatbits/N-API/JNI/
Go/safe-wrapper/Win32/ObjC, including empty-method
generators) match the Python original byte for
byte, pinned by sha256 in
`tests/test_tools_qasida_v1.py` plus
`tests/tools_parity.fg` Qasida-side;
`tests/test_interop_v1.py` builds and runs every
generated shim through the `gen` subcommands,
unchanged in what it proves. The generators were
importable Python functions; they are now
`python3 tools/interop.py gen <kind> <outdir>
[args...]` subcommands taking signatures as
`label=name(param:type,...)->ret` and printing the
list the Python function returned, one item per
line (see `docs/INTEROP.md`).
Full-tree gen_specs parity is byte-exact:
`--stdout` reproduces the committed `specs/stdlib.md`
(191 functions in 38 modules, 4 invariant structs),
pinned by `tests/test_specs_v1.py`; check_stdlib
reports the full `743/743 passed` count.
monomorph_dump/constfold_dump reports, usage docs,
and counts are byte-identical on the pinned programs
(generics_demo, constfold_demo, plus synthetic
void/array-type, struct-literal/match-arm quirk, and
overflow/div-by-zero cases); dist_train_demo's
loss/params lines are byte-identical at 0/1/10/200
rounds (parameters and gradients travel as exact
sign/exponent/mantissa triples); forge_py's generated
module is sha256-identical to the pre-migration file
and its import surface is exercised against built
shared libraries (scalar, bool, int-array, and struct
calls). `tests/tools_parity.fg` (Qasida-side, driving the built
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
- bootstrap_check/bench_compile/simulate_cu error
  paths that were Python tracebacks (unreadable
  `.cu`, invalid launch) now print a one-line message
  to stderr and exit 1, keeping the `ValueError`
  message text; argparse error text is approximated
  (exit 2 kept, `--help` byte-identical at the
  default 80-column width). Subprocess timeouts from
  the originals (600 s emit, 900 s bench run, 1800 s
  rebuild cc) are not enforced. bench_compile timings
  are integer microseconds (`clock_micros`), so JSON
  sample/median/min seconds are exact decimals rather
  than Python's float repr of `perf_counter` deltas;
  platform/python-version/cpu-count/load-average/cc
  path are forwarded by the launcher (no getenv or
  platform builtin), `mem_total_kb` and the `cc
  --version` line are read/run in Qasida.
  bootstrap_check TU packing sizes are byte counts
  (the original counted characters; packing only
  balances the bins), and an invalid
  `$QASIDA_REBUILD_JOBS` falls back to 4 instead of
  crashing.
- fuzz's PRNG is a seeded 32-bit xorshift, not
  Python's Mersenne Twister: the same seed always
  generates the same program in the Qasida
  implementation, and the generator structure,
  option lists and weights, literal pools, and
  coverage shapes are the original's, but the
  seed-to-program sequence differs from the Python
  original's (exact historical seed programs are
  not reproduced). Per-run timeouts use the
  external `timeout` command (a run exiting 124
  itself is reported as a timeout, still a CRASH;
  `--timeout 0` expires immediately, as
  `subprocess.run(timeout=0)` did; a negative
  timeout means no limit instead of raising).
  Signal death surfaces through the shell as
  128+signal instead of a negative returncode and
  still classifies CRASH (a run exiting 128+ by
  itself now also classifies CRASH, not
  RUNTIME-FAIL). Unwritable keep/corpus paths
  print a one-line message and exit 1 instead of
  raising; argparse error text is approximated
  (exit 2 kept, `--help` byte-identical at the
  default 80-column width).
- interop error paths that were Python tracebacks
  (unsupported signature types, unreadable manifest,
  `nm` failure, unwritable output) now print a
  one-line message to stderr and exit 1, keeping
  the original `ValueError` message text where one
  existed (`napi:`/`jni:`/`safewrap:`/`mangle:`);
  malformed `gen` invocations print a usage line
  and exit 2. The importable Python generator API
  (`import interop; gen_cpp_shim(...)`) is gone:
  the `gen` subcommands above are the surface.
  Manifest JSON string escaping/parsing matches
  Python for ASCII names; non-ASCII `\uXXXX`
  escapes in a manifest decode to the replacement
  character.
- monomorph_dump/constfold_dump read the compiler's
  `expand` view instead of compiler internals, so
  rendering follows expand's formatter-canonical
  declarations: a signature shape expand prints
  differently from the checker's tuples (exotic
  clause/union/fn-type spellings) can render
  differently from the old tools, and constfold
  counting is a parser for that view (enum
  discriminants, trait/impl clause expressions, and
  integer literals past i64 other than the INT_MIN
  spelling are not counted). The fn-main gate and
  the struct-literal/match-arm non-walk quirks of
  the original pass are preserved. Error paths that
  were Python tracebacks (missing file, check
  failure) now print a one-line message to stderr
  and exit 1; success and usage outputs are
  byte-identical.
- dist_train_demo's wire protocol is HTTP over
  localhost TCP (Qasida's socket surface) instead of
  raw JSON lines, and `http_listen` binds all
  interfaces, so requests must carry the launcher's
  per-run token (anything else gets 400); workers
  connect to 127.0.0.1 only. The internal `--worker`
  invocation changed shape, invalid `--rounds`
  values print a one-line message and exit 1 instead
  of a traceback, and there is no accept timeout if
  a worker dies mid-round.
- forge_py import now builds/caches the Qasida
  generator and generates the binding module on
  first import (needs the compiler and a writable
  cache); the generated module itself is
  byte-identical, so ctypes behaviour is unchanged.
  As a script, `gen <out.py>` is new; no arguments
  remains the original silent no-op.
- Named exceptions, not migrated:
  `prepare_tinystories.py` (network fetch from the
  Hugging Face datasets-server API; Qasida has no
  HTTPS JSON client surface for it) and
  `import_torch_weights.py` (the `.pt` branch needs
  torch on the machine running it).
