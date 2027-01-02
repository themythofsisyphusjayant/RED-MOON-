# Changelog — Qasida

All notable changes are listed here. Version numbers follow
semantic versioning: 1.0.0 (26 Oct 2026) is the first stable
release — the documented language surface will not break
without a major version bump (see docs/STABILITY.md).
0.x releases were pre-stable; breaking changes were possible then.

## Unreleased

- forge_lang Qasida migration slice 7: WIT world
  checking and the world manifest are Qasida.
  `forge_lang/wit.py` (362 lines) is deleted;
  `forge_lang/tools_qasida/wit.fg` is the
  implementation behind the new `qasida wit manifest
  FILE.wit` / `qasida wit check FILE.wit` subcommand
  (check reads the program function list from stdin),
  forwarded by the thin CLI handler through the
  shared bootstrap launcher. The `--wit` build path
  (`build --target wasm --wit`, `emit-wasm --wit`)
  forwards the world check to the same program from
  `compiler.py` over that stdin protocol, so build
  stdout, stderr, exit codes, and emitted wasm are
  unchanged, including parse errors with their
  `line:0:` prefix and the missing/directory WIT
  path errors. Manifest JSON matches the old
  `world_manifest` dict exactly. Own test
  `tests/test_wit_qasida_v1.fg` pins the exact
  pre-migration manifest, check verdicts and errors,
  parse errors, and build paths (a non-UTF-8 `.wit`
  file now prints one stderr line and exits 1
  instead of a traceback; identifiers are ASCII).
  First `qasida wit` run or `--wit` build builds
  and caches the Qasida program, like the other
  Qasida tools. Scope is unchanged: interface
  checking and the manifest only, no
  component-model binary.

- forge_lang Qasida migration slice 6: WASM
  component-type encoding for WIT worlds is Qasida.
  `forge_lang/wit_component.py` (217 lines) is
  deleted; `forge_lang/tools_qasida/wit_component.fg`
  is the implementation behind the new
  `qasida wit-component encode FILE.wit [-o OUT]` /
  `qasida wit-component decode FILE` subcommand,
  forwarded by the thin CLI handler through the
  shared bootstrap launcher (guide/lint/daemon/
  replay/seal/modelcheck/releasekit/signatures
  pattern). The deleted module had no CLI surface
  (its only consumer was the interop test), so no
  existing surface changed; encoded bytes and error
  messages match the Python implementation exactly,
  including the WIT parse errors. Own test
  `tests/test_wit_component_qasida_v1.fg` pins the
  exact pre-migration bytes, decode output, and
  error paths (a non-UTF-8 input or component name
  now prints one stderr line and exits 1 instead of
  a traceback; identifiers are ASCII). Scope is
  unchanged: component-type encoding and validation
  only, no canonical-ABI lift of a core module.

- forge_lang Qasida migration slice 5: machine-readable
  stdlib signatures are Qasida.
  `forge_lang/signatures.py` (145 lines) is deleted;
  `forge_lang/tools_qasida/signatures.fg` is the
  implementation behind `qasida signatures` (one
  module, `--all`, `--list`), forwarded by the thin
  CLI handler through the shared bootstrap launcher
  (guide/lint/daemon/replay/seal/modelcheck/
  releasekit pattern). Extraction is a structural
  declaration scan in the gen_specs.fg shape:
  tokenizer plus recursive descent over top-level
  declarations, types/parameters/defaults/fn-type
  rows re-rendered in parser/pretty canonical form,
  bodies skipped by brace matching. The full `--all`
  output is byte-identical to the Python
  implementation for all 775 stdlib modules. Own
  test `tests/test_signatures_qasida_v1.fg` pins the
  exact pre-migration module/list/all output,
  declaration-file JSON for every declaration kind,
  flag precedence, and error paths (a non-UTF-8 file
  now prints one stderr line and exits 1 instead of
  a traceback; expansion-generated declarations are
  a named limit, not silently listed).

- forge_lang Qasida migration slice 4: release
  integrity and diagnostics are Qasida.
  `forge_lang/releasekit.py` (181 lines) is deleted;
  `forge_lang/tools_qasida/releasekit.fg` is the
  implementation behind `qasida explain`, the
  HMAC-signed seal paths (`check --seal/--verify-seal
  --sign-key`), and `check --fixpoint`, forwarded by
  the thin CLI handlers through the shared bootstrap
  launcher (guide/lint/daemon/replay/seal/modelcheck
  pattern), and dispatch now routes `--fixpoint`/
  `--sign-key` to that handler (fixpoint previously
  routed to the hosted checker, which rejects it, so
  it was reachable only via `--python`). SHA-256 is
  inlined from `stdlib/sha256.fg` and the HMAC
  construction follows `stdlib/hmac.fg`; keys and
  artifacts are exact bytes, so `.sig` files are
  byte-identical, including long keys. Own test
  `tests/test_releasekit_qasida_v1.fg` pins the exact
  pre-migration explain/sign/verify/fixpoint output,
  `.sig` bytes, and error paths (an empty key now
  prints one stderr line and exits 1 instead of a
  traceback). The 2 Jan library daily-ten tests also
  convert in this slice: the ten new
  `tests/test_*_v1.py` files (1,270 lines) are
  deleted and replaced by `.fg` tests run by the
  shared harness, so no `tests/test_*.py` remains.

- forge_lang Qasida migration slice 3: finite model
  checking is Qasida. `forge_lang/modelcheck.py`
  (97 lines) is deleted;
  `forge_lang/tools_qasida/modelcheck.fg` is the
  implementation behind `qasida modelcheck`,
  forwarded by the thin CLI handler through the
  shared bootstrap launcher (guide/lint/daemon/
  replay/seal pattern). It carries its own JSON
  parser (json2.fg node-document shape, int/float
  distinct, duplicate keys last-wins, `\u` escapes,
  Python decoder error messages) and a Python-like
  expression parser/evaluator that validates against
  the original AST whitelist in `ast.walk` order
  before evaluating, so calls, attributes,
  subscripts, and unknown variables are rejected
  with the original's messages and nothing outside
  the whitelist ever evaluates. Own test
  `tests/test_modelcheck_qasida_v1.fg` pins the exact
  pre-migration reports, state dumps, whitelist
  rejects, and malformed-JSON errors (tracebacks
  become one stderr line plus exit 1; integers are
  64-bit and variable values must be scalars).

- forge_lang Qasida migration slice 2: the artifact
  seal is Qasida. `forge_lang/seal.py` (88 lines) is
  deleted; `forge_lang/tools_qasida/seal.fg` is the
  implementation behind `qasida check --seal` /
  `--verify-seal`, forwarded by the thin CLI handler
  through the shared bootstrap launcher
  (guide/lint/daemon/replay pattern), and dispatch now
  routes the two flags to that handler (they previously
  routed to the hosted checker, which rejects them, so
  the seal was reachable only via `--python`). Own test
  `tests/test_seal_qasida_v1.fg` pins the exact
  pre-migration seal/verify output, `.seal` bytes,
  tamper and ELF W^X verdicts (32/64-bit, both endians),
  and error paths (a truncated ELF now prints one
  stderr line and exits 1 instead of a traceback). The
  HMAC `--sign-key` paths stay in releasekit, untouched.

- forge_lang Qasida migration slice 1: replay tokens are
  Qasida. `forge_lang/replay_token.py` (41 lines) is
  deleted; `forge_lang/tools_qasida/replay.fg` is the
  implementation behind `qasida replay`, forwarded by the
  thin CLI handler through the shared bootstrap launcher
  (guide/lint/daemon pattern). Audit of all 79
  `forge_lang/*.py` modules (56,036 lines) and the leaf
  order with blockers: docs/FORGE_LANG_QASIDA_MIGRATION.md.
  Own test `tests/test_replay_qasida_v1.fg` pins the exact
  pre-migration make/run output, negative seed/range,
  empty count, extra/duplicate fields, and error paths
  (malformed tokens now print one stderr line and exit 1
  instead of a traceback).

- Gate fix L: raw-thread runtime contract. The perf slice's
  single-thread fast path made counters, array/closure
  refcounts, split-arena live counts and the weak-live
  count plain operations until the first spawned task
  (`forge_ever_spawned`), and gated the small-block
  freelists on `forge_in_task == 0`. A raw
  `pthread_create` / FFI thread never armed the flag and
  was mistaken for the main thread: plain inc/dec lost
  updates and `forge_int_array_free` double-freed under
  ASan (`test_runtime_c_v1` `threads_refcount`, standalone),
  the freelists raced, and the alloc/free counters lost
  updates. No flag can repair that (a check-then-plain
  sequence races the thread arming the flag, and
  interposing `pthread_create` cannot see separately
  compiled FFI or platform threads), so the flag is gone:
  refcounts, arena live counts and weak-live are atomic on
  every thread unconditionally; alloc/free counters are
  sharded per thread and summed on read, so
  `alloc_count`/`free_count`/`arr_alloc_count`/
  `arr_free_count` stay exact under concurrent allocation
  without locked operations on global counter lines; and
  the freelists are touched only by the one cache-owner
  thread `forge_run_main` claims with a compare-exchange
  (every other thread, raw or spawned, keeps plain
  malloc/free; a second concurrent `forge_run_main` does
  not share the caches, a sequential one reclaims them).
  Callers must still hand each thread its own counted
  reference. Price on the reconstructed analyzer shape
  (2M CSV rows, split + digit validation + agg search,
  interleaved child-CPU medians, identical output, heavy
  parallel load): 0.409s before, 0.452s after (+10.5%);
  making the counters global atomics instead measured
  0.549s (+34%), and plain counters with atomic refcounts
  0.409s, so the shard keeps most of the perf slice's
  counter win while the refcounts pay the atomic cost.
  Own test `tests/test_gatefixl_raw_thread_v1.fg` (raw
  shared-value, allocation and closure churn plus
  cache-owner churn, ASan; also ThreadSanitizer-clean
  locally). Both compilers (counter read/increment
  spellings), hosted compiler rebuilt, bootstrap parity
  7/7.

- Test migration batch 34 (last test_*.py):
  test_gatefixk_blas_shim_v1, which arrived after
  batch 33 was prepared, is Qasida-only (89 Python
  lines deleted, 113 lines of .fg data; 0
  tests/test_*.py files remain), run by the shared
  harness (`mt_run_bespoke34`; scratch probe, as the
  shim check logic is the test, 7 checks including
  probe-completed). The shim still applies to the
  current runtime header, survives runtime body
  drift, and raises on a missing definition, with
  the original check names and final line.

- Test migration batch 33 (final remainder): the last
  7 test_*.py files of the migration remainder
  (top500_batch1, async_batch_v1, systems_batch_y_v1,
  crashdump_v1, comptime_if_v1, gpu_matmul_v1,
  cow_isolation_mut_v1) are Qasida-only (2,819 Python
  lines deleted, 2,563 lines of .fg data; the only
  test_*.py left is the newly added
  test_gatefixk_blas_shim_v1.py), run by the shared
  harness (`mt_run_bespoke33`; native conversion for
  cow_isolation_mut/async_batch/comptime_if/
  top500_batch1, scratch probes for gpu_matmul/
  systems_batch_y/crashdump, 367 checks). Two failing
  originals were real regressions, fixed in both
  compilers with the hosted binary rebuilt (bootstrap
  parity 7/7): extern redeclarations of
  accept4/fcntl64 conflicted with the runtime
  header's _GNU_SOURCE prototypes and broke every
  async demo in both compilers (both codegens now
  omit those redeclarations), and `for v in range(n)`
  tripped the freestanding heap gate although every
  backend lowers it as a counted loop (both checkers
  admit that shape freestanding; both native codegens
  emit the counted loop). Big32-model, MOON-OS-kernel
  and sandbox-ASan checks report
  skipped-as-environment where absent and execute
  where provided.

- CI gate fix: `--blas` shim and complexity ratchet. The
  BLAS shim replaced the runtime's `forge_parallel_matmul`
  by exact whole-body text match; the perf slice's new
  `forge_ever_spawned = 1;` line in that body silently
  turned `--blas` into a no-op (still linked BLAS, dropped
  the undersized-matrix bounds check, `test_blas_v1`
  failed). The shim now locates the definition by
  signature, replaces through its closing brace, and
  raises if it cannot be found. Row polymorphism and the
  perf slice also grew three functions past the complexity
  ratchet (`checker._collect_overload_groups`,
  `needs._expr`, `codegen_expr._gen_bin_op`, which
  `test_library_day_20261222` gates on); each is split by
  a behaviour-preserving helper extraction, baseline
  unchanged. Own test:
  `tests/test_gatefixk_blas_shim_v1.fg`.

- Perf: owned-string equality/copy and single-thread
  counters. Profile (frozen analyzer shape, 2M CSV rows,
  interleaved child-CPU timing): the agg key search was 25M
  `strcmp` calls per 500k rows over names sharing a prefix,
  and the runtime paid ~9 atomic read-modify-writes per row
  for alloc/free counters and refcounts in a program that
  never spawns. When both `==`/`!=` operands are provably
  owned header strings, equality is now length, then last
  and first byte, then one `memcmp` (`forge_str_eq_hdr`);
  copies of provably owned sources use the header length
  instead of `strlen` (`forge_copy_str_hdr`); counters,
  array/closure refcounts, split-arena live counts and the
  weak-live count are plain operations until the first task
  is spawned, then atomic on every thread as before (a
  split data-array cache was measured, showed no win, and
  was not taken). Interleaved medians (identical output,
  heavy parallel load): analyzer CPU ratio 0.66 on 2M rows;
  sieve/matmul unchanged within noise. Safe-mode traps
  still fire located; ASan/UBSan clean, including spawned
  string/array churn. Hosted compiler rebuilt (bootstrap
  parity 7/7). New `tests/test_perf7_ownedstr_v1.fg`.

- Row polymorphism v1: a higher-order function can be
  generic over its callback's whole row --
  `fn map<T, row R>(xs: [T], f: fn(T) -> T row R) -> [T] row R`
  binds capabilities, needs, and fails at the call site.
  The trailing `row R` clause (order: requires, ensures,
  effect, capabilities, needs, fails, row, assurance)
  unions the function's concrete clauses with R. A pure
  callback through `map` keeps a `capabilities none`
  caller capability-free; a console or undeclared
  callback joins console / all six at the call site with
  a witness through `map`; a `needs { fs }` callback
  captures the provider in scope where the value is
  created, so a fake under `provide` swaps through plain
  map/filter/reduce and the real default is captured in
  main, while an unprovided needs callback rejects
  naming the service; a `fails { Io }` callback through
  an apply-shaped row function makes the caller's
  inferred error set exactly { Io }. stdlib `hof.fg`
  map/filter/reduce and `comp.fg`
  comp_range_map/comp_filter_map/comp_range_filter are
  row-polymorphic (multiple carriers may share one row
  variable; their rows union); `provide.fg`
  map_fs/filter_fs/reduce_fs (+clock/stdio/env) remain
  the explicit concrete spellings. The abstract callback
  inside the binder may be passed on, let-bound, and
  called; it may not be stored, returned, spawned,
  deferred, or captured -- its needs bind only at the
  row-polymorphic call site. Both compilers; hosted
  compiler rebuilt; guide Promises/Services name the row
  clause and the row-polymorphic spelling. Limits: one
  row variable per function, only as the trailing row of
  a direct parameter fn type (not in containers, return
  types, let annotations, lambda signatures, nested fn
  types, struct fields, aliases, or casts; concrete
  clauses never combine with `row R` in one fn type); a
  row-polymorphic function cannot be used as a value or
  overloaded; the carrier parameter cannot have a
  default; effect level (total/never_panics) is not
  row-polymorphic, so an indirect call is still
  unconfined; fails exactness is TOP through container
  elements and reduce init flow (sound, imprecise); a
  lambda cannot declare a row clause.

- Test migration batch 32: the 1 Jan 2027 library
  daily-ten tests (dice_v1, cidr_v1, hamming_v1, doi_v1,
  mime_v1, cron_v1, jaccard_v1, braille_v1,
  httpstatus_v1, levenshtein_v1) are Qasida-only
  (1,270 Python lines deleted, 790 lines of .fg data,
  7 test_*.py remain), run by the shared harness
  (`mt_run`, the batch 19 daily-ten shape) with the
  same demo parity, OK/FAIL cases under both
  compilers, fmt idempotence and ASan checks as the
  originals (200 checks). No compiler change; hosted
  compiler and shipped tools untouched.

- Perf: analyzer split/free churn. Profile (gprof, 500k CSV
  rows): `forge_free_str` 6.4M calls (~13/row, about half
  freeing interned 1-char strings whose free is a no-op) and
  `forge_split` 1M calls, each paying a malloc/free pair for
  a ~96-byte two-piece arena plus a counting scan and a
  second fill scan. The null/interned-char free check now
  inlines at the call site (real frees go to
  `forge_free_str_slow`); a short 1-byte-separator `split()`
  that fits the largest small-string cache class is built in
  one scan into a reused cache block and the last piece free
  returns the wiped block to the cache (small general arenas
  likewise; pieces that do not fit fall back unchanged).
  Piece semantics, zero-on-free, and alloc/free accounting
  are unchanged. Interleaved medians (identical output,
  heavy parallel load): analyzer ratio 0.80 (mins
  1299 -> 1014 ms per 500k rows); sieve/matmul mins
  unchanged. Safe-mode traps still fire located; ASan/UBSan
  clean. Hosted compiler rebuilt (bootstrap parity 7/7);
  guide idiom updated. New
  `tests/test_perf6_splitfree_v1.fg`.

- Test migration batch 31: cow_v1, runtime_c_v1,
  perf_weak_sync_v1, user_tests_speed_v1, tailcall_v1 and
  ai_formats_v1 are Qasida-only (1,734 Python lines deleted,
  7 test_*.py remain). tailcall's stale negative control is
  fixed: since the big-stack main landed, the RLIMIT_STACK
  pin constrained nothing and non-tail recursion at 10M
  completed in both compilers; depth/negative/F6 binaries
  now build through a PATH cc shim adding
  -DFORGE_MAIN_STACK_BYTES=1048576, so tail shapes still
  complete at 10M under a 64 KB RLIMIT with a 1 MB main
  stack and the non-tail control overflows again (readable
  stack-overflow exit instead of SIGSEGV). ai_formats'
  read-only mmap_set check reports skipped-as-root when
  euid is 0 (a 0o444 file is still writable for root); CI
  non-root executes the assert as written. No compiler
  change; hosted compiler and shipped tools untouched.

- Test migration batch 30: extension_v1, operator_overload_v1,
  struct_embedding_v1, inline_asm_v1, errcode_v1, tool_cache_v1,
  noheap_freestanding_v1 and stackusage_v1 are Qasida-only
  (3,117 Python lines deleted, 13 test_*.py remain). Fixes:
  multi-file extension-method trap locations name the defining
  file in hosted emit (byte-parity with Python); hosted `check`
  rejects asm() in an instantiated generic template, as Python
  and hosted `emit` already did; emit-big32/emit-wasm reject
  last_errno/try_read_file/try_read_bytes by name before generic
  backend rejections from result.fg can mask them; parse() keeps
  its raised recursion limit so deep expressions check instead of
  hitting RecursionError; noheap/stackusage ASan builds link
  -pthread and the noheap array-parameter needle names the
  readonly view. Hosted compiler rebuilt (bootstrap parity 7/7),
  shipped prebuilt tools rebuilt and manifest refreshed.

- CI core standalone gate fixed: `test_library_day_20261222`
  was failing because the direct fn-field call work grew
  `checker.py::_check_method_call_resolved` (complexity
  14 -> 17) and `contracts.py::_expr_type` (17 -> 18) past
  the complexity ratchet baseline, and the library-day
  test enforces the ratchet. Both functions are refactored
  back under baseline by extracting helpers
  (`_check_fn_field_call`, `_check_method_call_unresolved`,
  `_method_call_type`); no semantics, diagnostics, or
  emitted C change, and the baseline is not raised.
- Ergonomics: `qasida pkg init <path>` scaffolds into that
  directory (created if missing) named after its final
  component (`pkg init sub/my-tool`, `./my-tool/`,
  `/abs/my-tool`); a plain name still scaffolds in the cwd,
  and a non-directory target is refused. Previously a path
  argument scaffolded into the cwd under a mangled name.
  `forge.lock` format 3 additionally pins the package's own
  sources (`forge.toml` + every file under `src/`
  recursively) beside the vendored tree, so `pkg verify`
  catches an edited/added/removed own source and a
  0-dependency lock is no longer trivial; format-1/2 locks
  still verify under their own rules (own sources unpinned,
  noted in the message) and upgrade on re-lock. Derive CLI:
  `--help` / `-h` in flag position returns
  `Err(Name_cli_help())` from `Name_try_from_cli` (both
  compilers and the `srcgen.fg` generators; a field claiming
  that spelling keeps it) instead of unknown-flag, and
  `Name_cli_help` lists it. Refinement violations are now
  E507 with a hint naming the value, type, and predicate
  (plus `qasida explain E507`), not E000 with the generic
  compiler-bug hint. Limits: derive CLI array flags still
  repeat per element (no JSON-array form), `Name_from_cli`
  fails with the help text (the exit-0 path is
  `try_from_cli`), lockfile does not pin `tests/` or empty
  directories/symlink identity, and the ecosystem gap
  (external users/catalog/LSP) is unchanged. Hosted compiler
  and shipped prebuilt tools rebuilt, manifest refreshed.


- Direct fn-field call and file effect-total row: a
  fn-typed struct field can be called directly, `b.f(x)`
  (also `(b.f)(x)`, nested `o.inner.f(x)`, generic and
  call-result receivers), with no let binding first. It
  is an indirect call through the field's fn type, so
  its capabilities row joins exactly (a `capabilities {}`
  field under `capabilities none` is accepted, a console
  or plain field still widens/rejects); a real or visible
  extension method of the same name still wins, and a
  promoted embedded fn field still needs the explicit
  path or a let. A file `effect total;` default now
  gives a named function value the `[]` capabilities row
  like an own `effect total` (own `effect partial` /
  `effect never_panics` opt out to TOP, a file
  capabilities default wins over the file effect
  default), so a pure callback in a total file fits
  `capabilities {}` without a per-function clause
  (including file-total stdlib values such as
  `result_is_digit` through `try_call`).
  Both compilers; guide Services names both (byte pin
  updated). Limits: no row polymorphism yet; a pinned
  receiver's field call still rejects like the let-bound
  read; a void field call in statement position hits
  the existing method-call statement limit.

- The two real regressions proved in batch 28 are fixed in both
  compilers, and their test files are now Qasida-only (batch 29):
  wave2_steals_v1 and top500_syntax move from
  `tests/test_<name>.py` (750 Python lines, deleted, no launcher)
  to `tests/test_<name>.fg` data files (595 lines) run by the
  shared Qasida harness (`mt_run_bespoke29`); 21
  `tests/test_*.py` files remain. Array-of-fn parameters
  (`[fn() -> int]`, structured.fg `sc_scope_sum`) now accept bare
  functions (top row `capabilities { * } fails { * }`) and
  capabilities-none functions element by element, as a direct fn
  parameter always did; the row-spelled array type
  (`[fn() -> int capabilities {} fails {}]`) is a value type
  (an explicit `fails {}` is the empty set and fits any return
  type); push/index-assign element writes and mixed array
  literals (row join) accept the same values, while a `mut`
  array parameter and a let annotation stay exact for
  containers (index assignment aliases the caller's buffer, so
  container subtyping there would launder rows). Array
  ascription (`([1, 2, 3]: [int])`, `([]: [int])`) works again:
  the identity lambda is marked as an ascription, binds at the
  written type instead of the readonly view a plain heap
  parameter binds, and its operand is checked strictly so a
  readonly operand cannot launder into a mutable ascription;
  `readonly [int]` and sized-array ascriptions emit valid C
  closure names (`Readonly_Array_int`, `Array2_int`), empty
  readonly literals fill from context, row spellings of
  one array-of-fn type share a single C array typedef, a tuple
  with an array element inside a fn type mangles identically in
  both compilers, and diagnostics from
  desugared nodes report the operator's real column instead of
  the internal negative key (both compilers now agree). Both
  originals gained falsifiable regression checks before
  conversion (wave2: mixed bare/pure literals both orders,
  row-spelled and nested/tuple parameters, push/index writes,
  top-row-into-pure, mut-exact, let-exact and needs-in-array
  rejections; top500: readonly/sized/empty-readonly/nested
  ascriptions, readonly-launder and user identity-lambda
  rejections, real-column diagnostic), 119 checks across the
  batch. Limits are in `docs/TEST_FILES_QASIDA_MIGRATION.md`.
- Direct fn-field call and file effect-total row: a
  fn-typed struct field can be called directly, `b.f(x)`
  (also `(b.f)(x)`, nested `o.inner.f(x)`, generic and
  call-result receivers), with no let binding first. It
  is an indirect call through the field's fn type, so
  its capabilities row joins exactly (a `capabilities {}`
  field under `capabilities none` is accepted, a console
  or plain field still widens/rejects); a real or visible
  extension method of the same name still wins, and a
  promoted embedded fn field still needs the explicit
  path or a let. A file `effect total;` default now
  gives a named function value the `[]` capabilities row
  like an own `effect total` (own `effect partial` /
  `effect never_panics` opt out to TOP, a file
  capabilities default wins over the file effect
  default), so a pure callback in a total file fits
  `capabilities {}` without a per-function clause
  (including file-total stdlib values such as
  `result_is_digit` through `try_call`).
  Both compilers; guide Services names both (byte pin
  updated). Limits: no row polymorphism yet; a pinned
  receiver's field call still rejects like the let-bound
  read; a void field call in statement position hits
  the existing method-call statement limit.
- Perf: counted push-loop idiom recognition in both
  compilers. The natural array-building loop
  (`let mut xs: [int] = []; let mut i: int = 0;
  while i <= n { push(xs, v); i = i + 1; }`, and the
  `i < n` / counter-dependent-value / multi-array
  spellings) over a fresh `[int]`/`[float]`/`[bool]`
  now lowers to one `fill()` allocation instead of
  per-element push (capacity/refcount/weak-table
  checks plus geometric realloc copying); invariant
  values fill directly, counter-dependent values
  store by index into the pre-sized buffer. Final
  counter value, empty-range behaviour, safe-mode
  overflow/OOB traps and per-iteration value traps
  are preserved; shapes outside the idiom (calls,
  shared arrays, `[str]`/struct elements) keep the
  push loop. `fill` for non-zero 8-byte elements now
  seeds one element and doubles with `memcpy`.

- The failing-originals fix batch test files are now Qasida-only
  (batch 28): 6 more tests (tour_snippets_v1, 18/18 TOUR
  snippets run, already passing at the base head; variadic_v1,
  main run/emit both compilers, freestanding variadic and
  readonly plain-array control rejections, big32 rejection, WASM
  build, 12 rejections, fmt; blood_steals_v1, guide one screen
  at 75 lines with @derive needle, dispatch, signatures
  result/list/unknown/ all, derive generated code both
  compilers, srcgen fmt; pin_v1, demo, 9 OK and 20 rejection
  cases with the parameter case spelled `mut n`, big32/WASM
  rejections, fmt; counterexamples_v1, demo, 7 static and 9
  runtime blame cases exact and byte-identical including the
  clause-fault site suffix, fast mode; and read_line, stdin
  lines/EOF/CRLF/arity/WASM/big32 and a 9,000-char line read in
  full after the dynamic-buffer audit fix) move from
  `tests/test_<name>.py` (1,323 Python lines, deleted, no
  launcher) to `tests/test_<name>.fg` data files (955 lines) run
  by the shared Qasida harness
  (`forge_lang/tools_qasida/migtest_harness.fg` gains
  `mt_run_bespoke28`, +544 lines). Five of the six failed at the
  base head only on stale expectations left by documented
  language changes (explicit-mut readonly parameters, clause-
  fault blame site, read_line dynamic buffer,
  guide/signatures/derive growth); each was fixed in the Python
  original and re-run green before conversion. wave2_steals_v1
  and top500_syntax were proved real regressions, not stale
  (array-of-fn effect rows reject bare and empty-row functions;
  array ascription desugars through a readonly-binding lambda
  and `readonly [int]` ascription breaks C closure mangling), so
  they are left for their checker/codegen slices, not converted
  and not test-edited. 23 `tests/test_*.py` files remain. Limits
  are in `docs/TEST_FILES_QASIDA_MIGRATION.md`.

- The CI-named
  sync-steal/capability-diff/sandbox/hosted-stack/loopproof-negative/untrusted/effects/fences/tools-qasida/library-day
  bespoke test files are now Qasida-only (batch 27):
  10 more tests (sync_steal_v1, signed seal,
  wrong-key and 1-byte tamper rejection, fixpoint,
  explain and CLI explain, region+hotpatch run;
  capability_diff_v1, 10 widening patches flagged,
  10 clean patches not flagged, falsifiable bar;
  sandbox_v1, unsupported-combination rejections,
  pure sandbox run, kernel EPERM blocks for
  open/socket/exec through rogue C, file-cap
  allows open and blocks socket; hosted_stack_v1,
  nested-loop-if, strings.fg import and 160-deep
  nested calls under an explicit 8 MB stack limit;
  loopproof_negative_v1, 5 must-trap and 3 positive
  cases both compilers; untrusted_v1, 30 injection
  routes and 3 shared-array routes blocked, 7 legit
  flows pass, falsifiable bar; effects_v1, demo
  run/emit/dump both compilers, ladder and
  contracts dumps byte-identical, try_call dump,
  erasure emit identity, 18 rejections both
  compilers, fmt, cache stale probe; fences_v1,
  native and freestanding fence emit/build/run both
  compilers, big32 fence .s/.hex/model, spawn and
  generic fence, rejections, WASM no-op, fmt;
  tools_qasida_v1, launcher-only shape for 17
  tools, exact gen_font/simulate_cuda/rebase_soc2/
  read_coredump/make_static_registry/
  complexity_ratchet/gen_specs/check_stdlib/
  bootstrap_check/simulate_cu/bench_compile/fuzz/
  interop/monomorph_dump/constfold_dump/
  dist_train_demo/forge_py outputs, tools_parity.fg;
  and library_day_20261222, loopproof rollback,
  tuple_c_name single import, program both
  compilers, complexity ratchet) move from
  `tests/test_<name>.py` (2,932 Python lines,
  deleted, no launcher) to `tests/test_<name>.fg`
  data files (1,810 lines) run by the shared Qasida
  harness (`forge_lang/tools_qasida/migtest_harness.fg`
  gains `mt_run_bespoke27`, +1,112 lines).
  `.github/workflows/ci.yml` now runs each of the
  ten as `python3 forge.py test
  tests/test_<name>.fg --no-cache --timeout 3600`
  in the same step, in place of the Python files;
  every path ci.yml references exists (42 paths
  audited, 0 missing). ai_formats_v1 is left, not
  converted: its Python original FAILS at the base
  head (the read-only mmap_set check returns 0
  instead of the expected read-only rejection), so
  its ci.yml line stays on the Python file.
  library_day_20261222's original passes at the
  base head and is converted. 304 checks: the
  Python originals all PASS at the base head
  (8b83cd51, QASIDA_STRICT_PROOFS=1 as in CI), the
  converted tests PASS run directly and through
  the selective runner in 3 partitions
  (`ulimit -s 65536`), with the external big32
  model present. 29 `tests/test_*.py` files remain.
  Limits are in `docs/TEST_FILES_QASIDA_MIGRATION.md`.
- The next safe
  aliases/errsets/hex-literals/labeled-break/newtypes/range-syntax/value-patterns/walrus/wrapping
  bespoke test files are now Qasida-only (batch 26):
  9 more tests (aliases_v1, 3 build/run programs, 6
  rejections, fmt rebuild, big32 kernel transcript;
  errsets_v1, demo run/dump both compilers, 15 dump
  cases, 1 hosted-only dump, 10 OK, 3 rejections,
  TOP/generic/?-mismatch splits, cross-file, fmt;
  hex_literals, native values, big32 kernel
  transcript, bare-0x rejection; labeled_break_v1,
  demo both compilers, 17 OK and 7 error cases both
  compilers, big32 model run, WASM labeled
  continue/break under node; newtypes_v1, build/run,
  7 rejections, fmt rebuild, big32 kernel
  transcript; range_syntax_v1, 10 OK cases both
  compilers, 7 big32 model cases, big32/WASM range
  rejections; value_patterns_v1,
  17 OK and 18 error cases both compilers with the
  cache cleared before every run, 2 big32 model
  cases, big32/WASM rejections; walrus_v1, 14 OK
  (one stdin) and 16 error cases both compilers with
  the cache cleared before every run, big32 model,
  WASM under node, freestanding, fmt exact; and
  wrapping_v1, wrapping results, 3 rejections, big32
  kernel transcript, WASM emit) move from
  `tests/test_<name>.py` (3,843 Python lines,
  deleted, no launcher) to `tests/test_<name>.fg`
  data files (3,377 lines) run by the shared Qasida
  harness (`forge_lang/tools_qasida/migtest_harness.fg`
  gains `mt_run_bespoke26`, +433 lines). None of the
  nine is named directly in CI. These are the last
  non-CI-named files outside the failing/reserved/
  heavy list: left, not converted, are
  tour_snippets, wave2_steals, read_line, errcode_v1,
  tool_cache, variadic_v1, extension_v1,
  operator_overload_v1, blood_steals_v1,
  struct_embedding_v1, top500_syntax, inline_asm_v1,
  tailcall_v1, async_batch_v1, systems_batch_y_v1,
  runtime_c_v1, crashdump_v1, stackusage_v1,
  user_tests_speed_v1, noheap_freestanding_v1,
  counterexamples_v1, pin_v1, top500_batch1 and
  comptime_if_v1
  (failing Python originals — top500_batch1's
  big32 kernel build fails identically in the
  Python original at the base head, range() in
  freestanding code — / external big32 model
  unconditionally); cow_v1 and cow_isolation_mut_v1
  are left for their safety/refcount slice;
  perf_weak_sync_v1 is left for its performance
  slice; gpu_matmul_v1 is left for its heavy GPU
  slice. The CI-named sync_steal_v1,
  capability_diff_v1, sandbox_v1, hosted_stack_v1,
  loopproof_negative_v1, untrusted_v1, effects_v1,
  fences_v1, tools_qasida_v1, ai_formats_v1 and
  library_day_20261222 are left for a slice that
  also changes ci.yml. 350 checks: the Python
  originals all PASS at the base head, the converted
  tests PASS run directly and through the selective
  runner in 3 partitions (`ulimit -s 65536`), with
  the external big32 model present. 39
  `tests/test_*.py` files remain. Limits are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.
- Gate fix: the shipped hosted binary is rebuilt from
  current source so hosted emit matches Python emit
  byte-for-byte again. The `REG_RSP` include-order
  fallback landed in `forge_lang/runtime/native.h` and
  the embedded-header source without a binary rebuild,
  and the next hosted rebuild was cut from a tree that
  predated that fix, so hosted emit lacked the 612-byte
  `gregs[15]` fallback block and the effects, assurance
  and capabilities demo emit byte-identical checks
  failed. Rebuilt via Python emit of
  `examples/selfhost_cli.fg` plus split-TU `cc -O1`
  (jobs=2), installed byte-identical at
  `bin/qasida-hosted` and `forge_lang/bin/qasida-hosted`;
  no source change -- the sources were already correct,
  only the binary was stale.

- The next safe
  perf4-intern-refcmp/concurrency-atomic-channel/interop/typed-workers/assurance/leak-followups/capabilities/generators
  bespoke test files are now Qasida-only (batch 25):
  8 more tests (perf4_intern_refcmp_v1, Python-only
  OK/trap cases, emit fragments, ASan probe;
  concurrency_atomic_channel_v1,
  counter/channel/det-gate exact runs, traps,
  rejections, ASan/TSan; interop_v1, every generated
  shim built and run, demos both compilers, ASan FFI
  demo; typed_workers_v1, typed workers/channels
  exact runs, traps, 12 rejections, backend
  rejection, ASan/TSan; assurance_v1,
  demo/dump/import-isolation/generator/erasure/fast-mode
  checks both compilers, 28 rejections, fmt, cache
  probe, stdlib adoption; leak_followups_v1, 20
  probes and 4 rejections both compilers, torture
  program, ASan leak section; capabilities_v1,
  demo/dump/import-isolation/generator/erasure/fast-mode
  checks both compilers, 30 rejections, fmt, cache
  probe, stdlib adoption; and generators_v1, 9 OK
  and 17 error cases both compilers, backend
  rejections, fmt) move from `tests/test_<name>.py`
  (4,557 Python lines, deleted, no launcher) to
  `tests/test_<name>.fg` data files (3,456 lines)
  run by the shared Qasida harness
  (`forge_lang/tools_qasida/migtest_harness.fg`
  gains `mt_run_bespoke25`, +1,085 lines). None of
  the eight is named directly in CI. Left from
  earlier batches, not converted: tour_snippets,
  wave2_steals, read_line, library_day_20261222,
  errcode_v1, ai_formats_v1, tool_cache,
  variadic_v1, extension_v1, operator_overload_v1,
  blood_steals_v1, struct_embedding_v1,
  top500_syntax, inline_asm_v1, tailcall_v1,
  async_batch_v1, systems_batch_y_v1, runtime_c_v1,
  crashdump_v1, stackusage_v1, user_tests_speed_v1,
  noheap_freestanding_v1, counterexamples_v1 and
  pin_v1 (failing Python originals); cow_v1 and
  cow_isolation_mut_v1 are left for their
  safety/refcount slice; perf_weak_sync_v1 is left
  for its performance slice; gpu_matmul_v1 is left
  for its heavy GPU slice. comptime_if_v1 is left
  with the files needing the external big32 model
  unconditionally. The smaller sync_steal_v1,
  capability_diff_v1, sandbox_v1, hosted_stack_v1,
  loopproof_negative_v1, untrusted_v1, effects_v1
  and fences_v1 are named directly in
  .github/workflows/ci.yml, so converting them needs
  a ci.yml change in the same slice. 451 checks: the
  Python originals all PASS at the base head and the
  converted tests PASS run directly there; through
  the selective runner in 3 partitions (`ulimit -s
  65536`) 6 of 8 PASS on the rebased head, with
  assurance_v1 and capabilities_v1 each failing only
  the demo emit hosted-vs-python parity check that
  the Python originals also fail there (native.h
  REG_RSP fallback not yet in the shipped hosted
  binary). 48 `tests/test_*.py` files remain. Limits
  are in `docs/TEST_FILES_QASIDA_MIGRATION.md`.
- Refinement types are typechecker-integrated in both
  compilers: `type Month = int where self >= 1 && self <= 12;`
  is real syntax (previously the declaration did not parse and
  only `qasida check --refinements` scanned literals in text).
  A compile-time constant integer (literal, unary `-`,
  `+ - *`, cast of a constant, immutable `let` of a constant)
  flowing into a refined type is rejected with
  `refinement violation: value 13 does not satisfy Month
  (where self >= 1 && self <= 12)` at let, assign, direct-call
  argument (positional, named, and variadic-element), return,
  cast, and parameter-default sites. The check runs before
  alias expansion erases the refined spelling
  (`forge_lang/refine.py` `check_refinement_sites`, mirrored
  in `examples/selfhost_check.fg` `refine_check_sites` from
  `expand_aliases_prog`; the hosted parser carries the
  predicate in a Pred kid of the AliasDef node). Aliases chain:
  `type M2 = Month;` and `type Quarter = Month where
  self <= 3;` both carry Month's predicate. `fmt` keeps the
  predicate. Demo `examples/refinement_demo.fg` (prints 22),
  own test `tests/test_refinement_types_v1.fg`. Limits,
  named: int targets only; conjunctions of
  `self OP int-literal` only; a non-constant value is not
  trapped at runtime in v1 (use `refine_check` in
  `stdlib/refine.fg` or a `requires` contract); method,
  indirect, and lambda calls and struct-field/array-element
  sites are not checked; compound assignment is checked only
  when the whole desugared expression is constant. Hosted
  binary rebuilt via the split-TU `cc -O1` bootstrap rebuild
  (jobs=2) and installed to both bin paths; prebuilt tools
  rebuilt and the manifest refreshed (guide text gained the
  refinement line).

- Gate fixes: `forge_lang/runtime/native.h` no longer
  requires `_GNU_SOURCE` to win the include race -- when a
  translation unit includes system headers before native.h
  (as `tests/test_runtime_c_v1.py` does), glibc locks in
  features.h and `REG_RSP` is undeclared in the SIGSEGV
  handler; the x86-64 branch now falls back to gregset
  index 15 (the kernel ucontext RSP slot) when `__USE_GNU`
  is absent, and the hosted embedded header
  (`examples/selfhost_codegen_header.fg`, hash
  d1d6910de1e2d575) is regenerated to match. The daemon
  test harness polling flake is fixed at the root:
  `mt_daemon_wait14` counted a partial, non-newline-
  terminated JSON line as complete and the exit poll
  broke on an empty `rc.txt` created before the shell
  wrote the code; both now wait for complete data (same
  fixes in the daemon_check wait/rc poll). The guide pin
  is updated to the live guide: 75 lines (was 73) with
  the matching normalised-bytes sha256 in
  `tests/test_guide_qasida_v1.fg`.

- The next safe
  panic-recover/perf3-push-split/env-service-docgen/capability-row/loopproof-perf2/deep-readonly-closure/fails-traps/zero-free/effects-higher-order/file-effects
  bespoke test files are now Qasida-only (batch 24):
  10 more tests (panic_recover_v1,
  demo/OK/fatal/reject/backend cases both compilers,
  fmt; perf3_push_split_v1, Python-only OK/trap/reserve
  cases, emit fragments, ASan probe;
  env_service_docgen_v1, env swap, 5 rejections,
  docgen/LSP probe; capability_row_v1,
  accept/combined, 12 rejections, fmt;
  loopproof_perf2_v1, run/emit both compilers, emit
  parity; deep_readonly_closure_v1, program, 21
  rejections with identical diagnostics, Python-only
  case; fails_traps_v1, fails checks, witness
  parity, IoError, 7 exact trap locations;
  zero_free_v1, demo, 12 OK cases, memset fragments,
  C probe, fmt; effects_higher_order_v1,
  higher-order fake swap, fails row, 11 rejections,
  fmt; and file_effects_v1,
  demo/dump/import-isolation/generator/erasure/fast-mode
  checks both compilers, 12 rejections, fmt, cache
  probe, stdlib adoption) move from
  `tests/test_<name>.py` (3,291 Python lines,
  deleted, no launcher) to `tests/test_<name>.fg`
  data files (2,551 lines) run by the shared Qasida
  harness
  (`forge_lang/tools_qasida/migtest_harness.fg`
  gains `mt_run_bespoke24`, +843 lines). None of the
  ten is named directly in CI. These are the next
  safe files outside the files needing the external
  big32 model unconditionally. Left from earlier
  batches, not converted: tour_snippets,
  wave2_steals, read_line, library_day_20261222,
  errcode_v1, ai_formats_v1, tool_cache,
  variadic_v1, extension_v1, operator_overload_v1,
  blood_steals_v1, struct_embedding_v1,
  top500_syntax, inline_asm_v1, tailcall_v1,
  async_batch_v1, systems_batch_y_v1, runtime_c_v1,
  crashdump_v1, stackusage_v1, user_tests_speed_v1,
  noheap_freestanding_v1, counterexamples_v1 and
  pin_v1 (failing Python originals); cow_v1 and
  cow_isolation_mut_v1 are left for their
  safety/refcount slice; perf_weak_sync_v1 is left
  for its performance slice; gpu_matmul_v1 is left
  for its heavy GPU slice (the n=256 native compile
  and simulation each run for many minutes under
  load). 350 checks: the Python originals all PASS
  at the base head, the converted tests PASS run
  directly and through the selective runner in 3
  partitions (`ulimit -s 65536`). 56
  `tests/test_*.py` files remain. Limits are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.
- Ergonomics: reproducible exact-set package lockfile.
  `qasida pkg lock` now writes `forge.lock` format 2
  (sorted dependencies/files, package name/version, no
  absolute paths or timestamps -- the same tree locks
  byte-identically anywhere) hashing every regular file
  under `vendor/<dep>/` recursively, including nested
  modules and non-`.fg` assets. `qasida pkg verify` is
  exact-set and fails on a malformed lock, duplicate keys,
  non-hex hashes, unsafe paths, any
  declared/vendored/locked dependency difference, and
  files added, removed, or changed since locking; `pkg
  lock` refuses an inconsistent vendor tree without
  overwriting the existing lock. Format-1 locks are still
  read under the same rules and upgraded by re-running
  `pkg lock`. (Previously verify silently passed malformed
  locks and extra vendored files, and lock ignored nested
  and non-`.fg` files.) Limits: empty directories and
  symlink identity are not recorded (a symlink hashes as
  its target's bytes); dependency source/version is not
  recorded because `vendor/<dep>/` carries no manifest --
  the hashes pin the content a build consumes. The shipped
  prebuilt tools (`pkg`/`lint`/`guide`/`user_tests`/
  `selective`) are rebuilt against the current hosted
  compiler and `bin/tools/manifest.json` refreshed, so a
  cold first run installs them instead of falling back to
  a source compile on a stale compiler id.
  `pkg add` now records the dependency inside the
  `[dependencies]` section instead of appending it at end
  of file (under `[lint]` in an init'd package, where the
  manifest parser never saw it).
  `tests/test_pkg_lock_v2.fg` pins the lock/verify
  contract end to end from a clean temp project;
  `docs/ECOSYSTEM.md` updated.

- Complexity ratchet gate fix: `forge_lang/effects.py`
  `_call` (25 -> 21, baseline 24) and `_walk_expr`
  (33 -> 30, baseline 32) refactored back under baseline
  by extracting `_try_call` and `_walk_var` helpers;
  behaviour-identical, baseline file untouched. Also
  `reserve(a, 64);` as a statement: the hosted checker's
  ExprStmt dispatch omitted `reserve`, so the hosted
  compiler rejected the statement form the Python
  compiler accepts; dispatch fixed in
  `examples/selfhost_check.fg` (hosted binary rebuild
  carries it to the hosted compiler), pinned in
  `tests/test_perf3_push_split_v1.py`.

- Typed workers take richer arguments and payloads, and
  structured parallel map/reduce land in `workers.fg`:
  `spawn_task(f, args...)` now accepts any number of typed
  payload arguments (int, float, bool, str, struct, enum,
  tuple, or array of those; owned copies move to the
  worker), and enum/tuple payloads work for `Worker<T>`
  results and `TChan<T>` channels too, including freeing
  queued enum/tuple values on `tchan_free`. The legacy
  0-arg and 1-int-arg spawn forms keep their exact lowering;
  other callees get a generated `ForgeTaskArgs_<callee>`
  blob. Worker result slots are 128-byte aligned so
  neighbouring workers' completion state does not share a
  cache line. `par_map_affine(xs, a, b, workers,
  deterministic)` runs contiguous chunks on real threads
  and always returns input order (deterministic joins in
  chunk order; non-deterministic joins as chunks finish and
  still concatenates in order), and `par_reduce_sum(xs,
  workers, deterministic)` is the matching sum. Both
  compilers implement the checker/codegen changes and emit
  identical C for the new programs. Limits: no void, union,
  fn, or opaque payloads; no mut/extern/generic/variadic
  worker callees; a generic callback parallel map still
  needs a bare named chunk function per operation
  (`par_map_affine` is the built-in one); freeing a channel
  while another thread may use it remains a program error;
  a tuple argument with heap elements follows direct-call
  ownership and may leak its elements (pre-existing
  tuple-parameter behaviour). Hosted binary rebuilt via
  split-TU clang -O0 (cc -O1 OOM-killed under parallel
  load) and installed to both bin paths.

- Perf: interned 1-char strings, array ref-cell freelist,
  and `str_compare` against a 1-byte literal inlined. The
  analyzer profile paid, per CSV digit, a 1-char string
  alloc/free/memset triple for `s[i]` plus two `strcmp`
  calls for `str_compare(c, "0")`/`str_compare(c, "9")`,
  and every `split()` result paid a malloc/free pair for
  its 8-byte array refcount cell. Now `s[i]` returns a
  shared immortal interned char (free is a no-op,
  self-append detaches first; extern FFI must treat a
  1-char string as read-only, as with a literal), ref
  cells recycle through a bounded main-thread freelist
  (wiped on free, cached only at refcount 0 after weak
  entries naming the cell are nulled), a 1-byte-literal
  `str_compare` lowers to a two-byte compare with
  `strcmp`-identical byte-difference semantics (NUL and
  non-ASCII literals keep the `strcmp` path in both
  compilers), and `split()` reuses its measured length
  instead of a second `strlen`. Both compilers
  (`forge_lang/codegen_expr.py` +
  `examples/selfhost_codegen.fg`, header mirror
  regenerated); hosted binary rebuild carries it to the
  hosted compiler. New
  `tests/test_perf4_intern_refcmp_v1.py`.

- The next safe
  threads-refcount/deep-recursion/gatefix-nested-calls/gatefix-refcount-readonly/loopproof-o3/hosted-stack-launcher/deep-readonly/needs-provide/generic-inc-fix/mut-inout
  bespoke test files are now Qasida-only (batch 23):
  10 more tests (threads_refcount_v1,
  compile_file/cc, 5 threaded runs;
  deep_recursion_v1, ordinary recursion and readable
  stack overflow; gatefix_nested_calls_v1,
  nested-1640 emit/run byte-identical,
  hoist/tainted, fresh-scan probe;
  gatefix_refcount_readonly_v1, OK/rejection cases
  both compilers, diagnostics and argv probes;
  loopproof_o3_v1, elision and soundness negatives,
  hosted parity, INT64_MIN trap;
  hosted_stack_launcher_v1, identity/argv probes,
  launcher at 8 MB stack and Python agreement;
  deep_readonly_v1, programs both compilers, 16
  rejections with identical diagnostics;
  needs_provide_v1, provider swap,
  capability/propagation/escape failures, fmt;
  generic_inc_fix_v1, demo, 6 OK cases, 3 ASan
  cases, fmt; and mut_inout_v1, inout run/emit
  byte-identical, guards, invalidation, 5
  rejections) move from `tests/test_<name>.py`
  (1,976 Python lines, deleted, no launcher) to
  `tests/test_<name>.fg` data files (1,396 lines)
  run by the shared Qasida harness
  (`forge_lang/tools_qasida/migtest_harness.fg`
  gains `mt_run_bespoke23`, +675 lines). None of the
  ten is named directly in CI. These are the next
  safe files outside the files needing the external
  big32 model unconditionally. Left from earlier
  batches, not converted: tour_snippets,
  wave2_steals, read_line, library_day_20261222,
  errcode_v1, ai_formats_v1, tool_cache,
  variadic_v1, extension_v1, operator_overload_v1,
  blood_steals_v1, struct_embedding_v1,
  top500_syntax, inline_asm_v1, tailcall_v1,
  async_batch_v1, systems_batch_y_v1, runtime_c_v1,
  crashdump_v1, stackusage_v1, user_tests_speed_v1,
  noheap_freestanding_v1, counterexamples_v1 and
  pin_v1 (failing Python originals); cow_v1 and
  cow_isolation_mut_v1 are left for their
  safety/refcount slice; perf_weak_sync_v1 is left
  for its performance slice. 175 checks: the Python
  originals all PASS at the base head, the converted
  tests PASS run directly and through the selective
  runner in 3 partitions (`ulimit -s 65536`). 65
  `tests/test_*.py` files remain. Limits are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.
- `@derive(Cli)` now covers every field, and derive JSON
  decode accepts `\uXXXX` escapes: CLI flags previously
  covered primitive fields only (array/struct fields silently
  took their default and were missing from `Name_cli_help`).
  Primitive flags keep the last value, array flags repeat and
  append in order (`--tags a --tags b`, `--nums 1 --nums 2`),
  and struct / `[struct]` flags take a JSON object value
  decoded by the nested type's `Name_from_json`, with errors
  naming the field (`User_from_cli: field 'home':
  Point_from_json: ...`); `Cli` on a struct with struct
  fields therefore needs `Json` on the nested type too.
  Short flags remain primitive-only. JSON string decode
  (keys and values) now accepts `\uXXXX` including surrogate
  pairs, encoded to UTF-8; lone surrogates, bad hex, `\u`
  for control code points other than tab/newline/
  carriage-return, `\u007f`, `\b`/`\f` and raw control
  bytes in a string are rejected as a wrong-typed field, and
  `Name_to_json` now escapes tab/carriage-return as well as
  newline. Both compilers (`forge_lang/expand.py` +
  `examples/selfhost_expand.fg`, hosted binary rebuilt -O1)
  and the `srcgen.fg` text generators (`sg_derive_cli_text`,
  `sgdv_*` helpers) carry the same behaviour; generic-struct
  derive remains unsupported. New
  `tests/test_derive_cli_unicode_v1.fg` (3 cases under both
  compilers); the two existing derive tests' help-text
  expectations gain the new flag lines.

- The next safe
  rc/weak/lifetime/move/drop/chelp-fix/mut-params/readonly/move-branch-field/use-after-move
  bespoke test files are now Qasida-only (batch 22):
  10 more tests (rc_v1, demo, 2 rejections, fmt
  stdlib; weak_v1, demo, 3 rejections, fmt demo;
  lifetime_v1, demo, overflow, fmt stdlib; move_v1,
  demo, 4 rejections, fmt demo; drop_v1, demo,
  checker cases, freestanding/big32/wasm rejections,
  fmt; chelp_fix, 6 write_bytes programs
  run/results/fmt/after-fmt; mut_params_v1, program
  run, 9 rejections, fmt keeps mut spelling;
  readonly_v1, build/results, 7 rejections, fmt
  formatted-still-runs, big32/wasm rejections;
  move_branch_field, demo, 7 OK and 7 reject cases,
  second loop move, backend rejections, fmt; and
  useaftermove_v1, demo, 11 OK and 14 reject cases,
  backend rejections, fmt) move from
  `tests/test_<name>.py` (1,289 Python lines,
  deleted, no launcher) to `tests/test_<name>.fg`
  data files (1,297 lines) run by the shared Qasida
  harness
  (`forge_lang/tools_qasida/migtest_harness.fg`
  gains `mt_run_bespoke22`, +193 lines). None of the
  ten is named directly in CI. These are the next
  safe files outside the compiler-core, safety,
  performance, and effects-semantics test files, and
  outside the files needing the external big32 model
  unconditionally. Rechecked at this head and left
  failing, not converted: pin_v1 (pin of a
  parameter). Left from earlier batches, not
  converted: tour_snippets, wave2_steals, read_line,
  library_day_20261222, errcode_v1, ai_formats_v1,
  tool_cache, variadic_v1, extension_v1,
  operator_overload_v1, blood_steals_v1,
  struct_embedding_v1, top500_syntax, inline_asm_v1,
  tailcall_v1, async_batch_v1, systems_batch_y_v1,
  runtime_c_v1, crashdump_v1, stackusage_v1,
  user_tests_speed_v1, noheap_freestanding_v1 and
  counterexamples_v1 (failing Python originals);
  cow_v1 is left for its safety/refcount slice. 139
  checks: the Python originals all PASS at the base
  head, the converted tests PASS run directly and
  through the selective runner in 3 partitions
  (`ulimit -s 65536`). 75 `tests/test_*.py` files
  remain. Limits are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.
- Capability row in fn types: a callback parameter can
  declare `fn(int) -> int capabilities {}` (or
  `capabilities { console }`, clause order capabilities,
  needs, fails), and calling through it joins exactly
  that set instead of widening an indirect call to all
  six capabilities -- a pure callback under
  `capabilities none` is no longer a false positive.
  Row subtyping is subset-based; a named function's row
  is its declared ceiling (file default, or [] for
  `effect total`), undeclared is TOP and fits only a
  plain parameter. Lambdas may carry a `capabilities`
  clause, checked against the body with a witness. The
  row may sit in container types (struct field, tuple
  element) and generic callback parameters, and
  `try_call` of a named function with a declared ceiling
  joins that ceiling. Plain fn types still widen.
  Both compilers implement it; the row is erased at
  runtime. Limits: no row polymorphism; building an
  array/enum of row callbacks is exact-match only, so a
  declared-ceiling value does not yet construct into
  `[fn(int) -> int capabilities {}]` by literal or push
  (mutable container covariance would be unsound);
  calling a fn-typed
  struct field directly (`b.f(x)`) still needs a
  let-binding first.

- The next safe
  infer/allocfail/traps/hw-string-fill/invariants/contracts/oldnew/eventloop
  bespoke test files are now Qasida-only (batch 21):
  8 more tests (infer_v1, empty-array inference
  build/results, 2 rejections, fmt; allocfail_v1,
  try_alloc demo, 8 OK and 5 reject cases, emitted
  C, big32/wasm rejections, ASan; traps, big32
  CSR/trap/halt or SKIP, checker and trap_handler
  cases, native/wasm rejections, hosted control or
  SKIP; hw_string_fill_v1, fill/reserve/char_at and
  geometric append under --python, OK/trap/reject
  cases, emitted-C fragments, ASan probe;
  invariants_v1, struct invariants both compilers,
  dump/elision/fatal/error/try_call/effects/fast/backend/freestanding/fmt/cache;
  contracts_v1, requires/ensures both compilers,
  dump/generic/elision/fatal/error/try_call/fast/backend/freestanding/fmt/cache;
  oldnew_v1, old() snapshots both compilers,
  aliasing/dump/effects/fatal/error/fast/backend/freestanding/stdlib/fmt/cache;
  and eventloop_v1, demo and 16 OK cases both
  compilers, backend cases, fmt demo and lib) move
  from `tests/test_<name>.py` (2,564 Python lines,
  deleted, no launcher) to `tests/test_<name>.fg`
  data files (2,329 lines) run by the shared Qasida
  harness
  (`forge_lang/tools_qasida/migtest_harness.fg`
  gains `mt_run_bespoke21`, +680 lines). None of the
  eight is named directly in CI. These are the next
  safe files outside the compiler-core, safety,
  performance, and effects-semantics test files, and
  outside the files needing the external big32 model
  unconditionally. Rechecked at this head and left
  failing, not converted: counterexamples_v1 (3
  checks). Left from earlier batches, not converted:
  tour_snippets, wave2_steals, read_line,
  library_day_20261222, errcode_v1, ai_formats_v1,
  tool_cache, variadic_v1, extension_v1,
  operator_overload_v1, blood_steals_v1,
  struct_embedding_v1, top500_syntax, inline_asm_v1,
  tailcall_v1, async_batch_v1, systems_batch_y_v1,
  runtime_c_v1, crashdump_v1, stackusage_v1,
  user_tests_speed_v1 and noheap_freestanding_v1
  (failing Python originals); cow_v1 is left for its
  safety/refcount slice. 289 checks with the big32
  model absent (294 with it): the Python originals
  all PASS at the base head, the converted tests
  PASS run directly and through the selective runner
  in 3 partitions (`ulimit -s 65536`). 84
  `tests/test_*.py` files remain. Limits are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.
- The next safe
  never/defer/blood-steals-v2/peek-poke/bitwise/arg-order/freestanding/trycatch
  bespoke test files are now Qasida-only (batch 20):
  8 more tests (never_v1, never/bottom type
  build/results, 5 rejections, fmt, big32/wasm
  rejections; defer_v1, block-scoped defer exact
  output, 2 rejections, fmt round-trip, big32/wasm
  rejections; blood_steals_v2, provide fakes/refine
  run, replay token and CLI, modelcheck and CLI,
  refinement scan and CLI; peek_poke, big32 model
  transcript or SKIP, volatile-helper emit, guarded
  poke safe/fast, checker and wasm rejections;
  bitwise, native/wasm/big32 values, checker
  rejections, fmt stability; arg_order_v1,
  left-to-right argument evaluation run/emit both
  compilers, byte-identical emit, trap cases;
  freestanding, exit codes, ldd/nm, void/fast,
  overflow halt, big32 or SKIP, rejections, hosted
  control; and trycatch_v1, demo and OK/fatal/reject
  cases both compilers, debug backtrace, defer pin,
  backend/freestanding rejections, fmt) move from
  `tests/test_<name>.py` (1,996 Python lines,
  deleted, no launcher) to `tests/test_<name>.fg`
  data files (1,358 lines) run by the shared Qasida
  harness
  (`forge_lang/tools_qasida/migtest_harness.fg`
  gains `mt_run_bespoke20`, +527 lines). None of the
  eight is named directly in CI. These are the next
  safe files outside the compiler-core, safety,
  performance, and effects-semantics test files, and
  outside the files needing the external big32 model
  unconditionally. Rechecked at this head and left
  failing, not converted: blood_steals_v1 (26/30),
  struct_embedding_v1 (1/75), top500_syntax (9/98),
  inline_asm_v1, tailcall_v1 (62/66),
  async_batch_v1, systems_batch_y_v1, runtime_c_v1,
  crashdump_v1, stackusage_v1 and
  user_tests_speed_v1; gpu_matmul_v1's original did
  not finish within 20 minutes under load. Left from
  earlier batches, not converted: tour_snippets,
  wave2_steals, read_line, library_day_20261222,
  errcode_v1, ai_formats_v1, tool_cache,
  variadic_v1, extension_v1, and
  operator_overload_v1 (failing Python originals);
  cow_v1 is left for its safety/refcount slice. 169
  checks: the Python originals all PASS at the base
  head, the converted tests PASS run directly and
  through the selective runner in 3 partitions
  (`ulimit -s 65536`). 92 `tests/test_*.py` files
  remain. Limits are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.
- The 31 Dec 2026 library daily-ten stdlib test
  files are now Qasida-only (batch 19): 10 more
  tests (dea, US DEA registration number; nhs, UK
  NHS mod-11; npi, US NPI Luhn over 80840; abn,
  Australian Business Number mod-89; cpf, Brazilian
  CPF two check digits; cas, CAS Registry Number;
  isni, ISNI ISO 7064 MOD 11-2; iccid, ICCID E.118
  Luhn; geohash, encode/decode in integer
  microdegrees; and ulid,
  validation/timestamp/construction, all `_v1`, each
  with the demo under both compilers, hosted ==
  python parity, 3 OK and 3 FAIL cases under both
  compilers, fmt on the stdlib module and demo, and
  the ASan demo run) move from
  `tests/test_<name>_v1.py` (1,330 Python lines,
  deleted, no launcher) to `tests/test_<name>_v1.fg`
  data files (828 lines) run by the shared Qasida
  harness
  (`forge_lang/tools_qasida/migtest_harness.fg`,
  unchanged, `mt_run`). None of the ten is named
  directly in CI. These are the next safe files
  outside the compiler-core, safety, performance,
  and effects-semantics test files. Left from
  earlier batches, not converted: tour_snippets,
  wave2_steals, read_line, library_day_20261222,
  errcode_v1, ai_formats_v1, tool_cache,
  variadic_v1, extension_v1, and
  operator_overload_v1 (failing Python originals);
  cow_v1 is left for its safety/refcount slice. 200
  checks (20 per file): the Python originals all
  PASS at the base head, the converted tests PASS
  run directly and through the selective runner in 3
  partitions (`ulimit -s 65536`). 100
  `tests/test_*.py` files remain. Limits are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.
- The next safe
  derive/unions/default-args/named-args/overload/backtrace/nested-fn
  bespoke test files are now Qasida-only
  (batch 18): 8 more tests
  (derive_from_json, srcgen supported-shape
  pins, generated from_json round-trip and
  rejects under both compilers, from_cli
  unknown-flag failure, srcgen fmt
  idempotent; derive_attribute, @derive
  round-trip under both compilers, 8
  rejection cases under both compilers,
  srcgen [Struct] round-trip, fmt idempotent
  on the three derive stdlib files; unions,
  union program build/run, alias cast, 11
  rejection cases, fmt round-trip,
  big32/wasm named rejections; default_args
  and named_args, main run/emit under both
  compilers with byte-identical emit,
  freestanding build+run exit codes, big32
  freestanding build with the external model
  check when present, wasm build, 11 and 14
  rejection cases under both compilers, the
  str default '~' divergence pin, fmt on the
  demos; overload, main and demo run/emit
  under both compilers with byte-identical
  emit and mangled-name pins, freestanding
  and wasm builds, 12 rejection cases, fmt
  on the demo; backtrace, demo and 6 case
  programs in debug and release under both
  compilers with exact stderr traces,
  release/debug backtrace-string proof,
  spawned-task panic trace, --debug
  rejections, fmt on the demo; and nestedfn,
  18 OK and 12 error cases under both
  compilers, big32/wasm/freestanding named
  Lambda rejections, fmt statement form and
  idempotence) move from
  `tests/test_<name>.py` (2,383 Python
  lines, deleted, no launcher) to
  `tests/test_<name>.fg` data files (1,455
  lines) run by the shared Qasida harness
  (`forge_lang/tools_qasida/migtest_harness.fg`,
  +704 lines). These are the next safe files
  outside the compiler-core, safety,
  performance, and effects-semantics test
  files. Rechecked at this head: variadic_v1
  (2 freestanding plain-array control
  checks: the heap-backed needle says
  '[int]', the error now says 'readonly
  [int]'), extension_v1 and
  operator_overload_v1 (multi-file emit
  byte-identical hosted vs python) fail in
  their Python originals and are left
  failing, not converted, as are
  tour_snippets, wave2_steals, read_line,
  library_day_20261222, errcode_v1,
  ai_formats_v1, and tool_cache from earlier
  batches; cow_v1 is left for its
  safety/refcount slice. The new
  `mt_run_bespoke18` entry point preserves
  each file as written: check names, order,
  compiler modes, timeouts, environment
  scrubbing, failure counts, and final lines
  match the originals; the big32 model check
  still runs only when the external model is
  present, through a helper in scratch, the
  backtrace binary string proof greps the
  binary, its fmt step still runs in place
  on the demo, and nestedfn still clears
  /tmp/qasida_cache before each run. 275
  checks, all PASS through the selective
  runner in 3 partitions (`ulimit -s
  65536`). 110 `tests/test_*.py` files
  remain. Limits are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.

- Complexity ratchet green again by refactor, with
  no baseline change: 18 functions that had grown
  past their recorded complexity (checker
  `valid_type` 27, `check_func` 34, codegen
  `gen_print` 17, diagnostics `suggested_fix` 23
  over the new-function cap, loopproof
  `_call_arg_roots` 21 over the cap, and 13 more)
  were split by extracting helpers (fn-type
  validation, parameter-default and crash-handler
  checks, lambda-parameter and struct-field checks,
  field-move checking, spawn/assert effect calls,
  declaration pre-scan, fn-type parsing, print row
  building, tail-call fixup checks, call-argument
  conversion, owned-parameter predicate, entry
  contract emission, per-code suggested fixes,
  lambda formatting, and loopproof call-root and
  R3-guard helpers). Behaviour-identical: the
  ratchet baseline file is untouched, bootstrap
  emit stays 7/7 byte-identical, and
  `test_library_day_20261222` passes including
  the ratchet check.
- CI verify test fixed in the z3-present
  environment: `test_verify_v1` asserted the
  overall SMT status of an unannotated-loop
  program was `unknown`, but `verify_smt`
  aggregates the overall status to `partial`
  (no counterexample, not everything proved)
  and reports `unknown` per function. The
  harness now pins both levels plus the
  loop-invariant reason; the failure only
  appeared where z3-solver is installed, as
  in CI. Also: the standalone step still ran
  the deleted `tests/test_pkg_remote_v1.py`
  after batch 17 converted it; that line now
  runs the migrated .fg test through the
  selective runner. Ride-along:
  `test_oldnew_v1` and the TOUR `old()`
  snippet now spell the mutating array
  parameters `mut xs`, matching the
  explicit-mut breaking change (caller `len`
  after `grow` is 4, write-through), and the
  old-of-array/struct rejection pins now name
  the `readonly` view type.
- The next safe
  diagnostics/macros/png/proxy/pkg-remote/atomic-print/fstr/self-append/trait-defaults
  bespoke test files are now Qasida-only
  (batch 17): 9 more tests
  (diagnostics_hint_quality, plain and JSON
  code/hint/suggested-edits for exclusivity
  E403, fails E504, needs E505, derive E506,
  and field E205, --apply-fixes round-trips,
  explain coverage, classification edges,
  and suggested-edit ambiguity refusals;
  macros_modules_const, demo plus 10 OK and
  17 error cases under both compilers with
  byte-identical emit, folded-literal pin,
  fmt fixed point; pngdec2, fixture list
  pin, 20 fixtures plus inflate and photo
  demos and the backward-compat demo under
  both compilers against the PIL reference,
  RGBA byte-exact; proxy_connect, direct,
  via CONNECT proxy, no_proxy bypass, 403
  refusal, proxy auth, and non-http scheme
  ignored against local TLS/proxy servers;
  pkg_remote, hashing/hashless registry
  add-remote, tamper refusal, scheme and
  token-over-http refusals, localhost token
  publish and env-token default, flag-value
  usage errors, serve --host and
  FORGE_REGISTRY_HOST, static registry flow
  and tamper refusal, shipped
  registry-static hashes; atomic_print,
  single-printf emit pin and 50 whole-line
  runs of the fast scope demo; fstr, the C
  string-runtime driver under ASan+UBSan and
  -O3; str_self_append, hosted and Python
  builds with exact output and the
  append-inplace emit pin; and
  trait_defaults, main/demo/resolved/multi
  under both compilers with byte-identical
  emit, specialisation pin, 7 rejection
  cases, big32/wasm named rejections, fmt on
  the demo) move from `tests/test_<name>.py`
  (2,466 Python lines, deleted, no launcher)
  to `tests/test_<name>.fg` data files
  (1,243 lines) run by the shared Qasida
  harness
  (`forge_lang/tools_qasida/migtest_harness.fg`,
  +1,327 lines). These are the next safe
  files outside the compiler-core, safety,
  performance, and effects-semantics test
  files and the files needing the external
  big32 model. Rechecked at this head:
  cow_v1's original passes again (left for
  its safety/refcount slice); tour_snippets,
  wave2_steals, read_line,
  library_day_20261222, errcode_v1, and
  ai_formats_v1 still fail in their Python
  originals and are left failing, not
  converted, as is tool_cache from earlier
  batches. The new `mt_run_bespoke17` entry
  point preserves each file as written:
  check names, order, failure counts, and
  final lines match the originals; where an
  original imported a Python launcher API
  (diagnostics classification/suggested
  fixes, pkg _http_json) or used PIL and
  local servers (PNG fixture generation and
  pixel reference, TLS/CONNECT proxy,
  registry/static/recording/token-gated
  servers), the harness drives that same
  API/oracle/server through a Python
  launcher invocation or a background helper
  in scratch and compares the printed result
  in Qasida, pkg commands run through the
  CLI in each consumer directory, and the
  rest runs through the CLI or filesystem.
  300 checks, all PASS through the selective
  runner in 3 partitions (`ulimit -s
  65536`). 108 `tests/test_*.py` files
  remain. Limits are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.

- CI stale test references fixed: the
  standalone regression step still ran six
  Python test files deleted by the Qasida
  test migration (agent_skill, stdlib_dir,
  str_order, print_arrays, run_command_argv,
  comp), failing the test job at
  test_agent_skill_v1.py. Each line now runs
  the migrated .fg test through the selective
  runner, the same pattern as the other
  migrated tests in CI; coverage unchanged.
  Unmasking agent_skill exposed a stale pin
  in skills/qasida/SKILL.md: the `mut`
  grow example pinned caller `len` 3, but
  write-through makes it 4 in both
  compilers; pin and push prose corrected.
- The next safe
  daemon/specs/blas/jpeg/filesystem bespoke
  test files are now Qasida-only (batch 16):
  5 more tests (daemon_check, cold/warm
  cache hits, diagnostics identical to
  one-shot incremental JSON, interleaved
  warm latency median < 50 ms and 5x below
  one-shot, edit and imported-file
  invalidation, missing-file E001,
  bad-request survival, ping, shutdown;
  specs, committed specs header,
  regeneration byte-equal and deterministic,
  independent parser coverage count,
  invariant structs,
  clause/inferred/assurance/capability pins,
  mutated-source and hand-edited drift
  negatives, synthetic
  declared-effect/generic/unknown
  extraction, CLI --check/--stdout, its CI
  line updated and the selective crc32
  oracle entry updated to the .fg test,
  which now names forge_lang/stdlib so a
  stdlib change still selects it; blas,
  --blas dispatch to the Python compiler,
  reference and --blas first lines,
  undersized-input bounds abort, its CI line
  updated; jpeg, 11 fixtures plus 16-bit DQT
  and 640x480 photo under both compilers
  against the PIL pixel oracle at the same
  maxdiff bars, progressive and non-JPEG
  rejection; and filesystem, 5 demos, 13 OK,
  2 fatal, 10 reject, 3 freestanding, and 5
  backend cases under both compilers, fmt on
  the demos) move from
  `tests/test_<name>.py` (1,443 Python
  lines, deleted, no launcher) to
  `tests/test_<name>.fg` data files (785
  lines) run by the shared Qasida harness
  (`forge_lang/tools_qasida/migtest_harness.fg`,
  +735 lines). These are the next safe files
  outside the compiler-core, safety,
  performance, and effects-semantics test
  files and the files needing the external
  big32 model; cow, tour_snippets,
  wave2_steals, read_line,
  library_day_20261222, and tool_cache
  remain left from earlier batches, and
  errcode_v1 (4 backend-reject checks fail
  at this head: the emit-big32/emit-wasm
  try_read_file error no longer carries the
  pinned fragment) and ai_formats_v1 (the
  read-only mmap_set assert fails) are left
  failing, not converted. The new
  `mt_run_bespoke16` entry point preserves
  each file as written: check names, order,
  failure counts, and final lines match the
  originals; where an original imported a
  Python launcher API (dispatch _decide, the
  stdlib parser for the specs coverage
  count) or used PIL as the pixel oracle and
  fixture generator, the harness drives that
  same API/oracle through a Python launcher
  invocation and compares the printed result
  in Qasida, and the rest runs through the
  CLI, the filesystem, or FIFOs to the
  daemon; assert-style daemon_check and blas
  stop at the first failure with a FAIL line
  instead of a Python traceback. 181 checks,
  all PASS through the selective runner in 3
  partitions (`ulimit -s 65536`). 117
  `tests/test_*.py` files remain. Limits are
  in `docs/TEST_FILES_QASIDA_MIGRATION.md`.

- Higher-order effect/error rows:
  a callback parameter can carry
  `fn(str) -> str needs { fs }` or
  `fn(int) -> Result<int, Err>
  fails { Io }`; passing a needs
  function as a value captures the
  provider in scope at creation, so
  a fake provided there is what the
  callback reads when called, and
  calling through the row requires
  the service at the call site
  (unprovided use rejects naming
  it). provide.fg gains
  map/filter/reduce per service
  (map_fs, filter_clock,
  reduce_env, ...); pure callbacks
  fit a row parameter, row values
  cannot be stored in containers,
  spawned, deferred, or captured
  beyond their row, and capturing
  the provided provider value in a
  lambda is an escape. Lambdas may
  carry needs/fails clauses,
  checked like named functions;
  an undeclared fails clause is
  the top row. Both compilers;
  limits: provider captured
  lexically at creation, no row
  polymorphism, no capability row
  (indirect calls still widen
  capabilities conservatively).
- The next safe guide/selective/tools
  bespoke test files are now Qasida-only
  (batch 15): 8 more tests (guide_qasida,
  exact guide bytes hash with the live
  stdlib count normalised, 73-line shape,
  needles, launcher holds no guide text,
  dispatch equality, guide_parity.fg;
  selective_qasida, launcher shape,
  real-repo oracle supersets, selects-all
  changes, superset extraction fixture,
  cache v2 roundtrip, timeout, JSON results,
  selective_parity.fg, default cache env
  override; seal, seal/verify clean, 1-bit
  tamper, W^X non-ELF/RWX/RX, CLI
  seal/verify, its CI line updated to the
  .fg test; def_store,
  cold/warm/line-shift/body-edit/signature-edit/cached-error
  recheck counts and the CLI
  --def-incremental JSON; incremental_cache,
  check/graph cache hits and misses,
  imported-file invalidation, MCP cache
  reuse with the warm<cold timing line, LSP
  diagnostic cache, WIT world manifest, its
  CI line updated; runtime_extract, loader
  == .h files == generated C == hosted
  header + sha256 hash, its CI line updated;
  registry, publish, traversal, symlinks,
  auth, Content-Length probes, concurrent
  double-publish, version hashes, bind host
  defaults and overrides, bad PORT, token
  warnings, its CI line updated; and verify,
  strip-main, fuzz/SMT proof report with the
  z3 branch taken only when z3 is present,
  method contracts under both compilers, its
  CI line updated) move from
  `tests/test_<name>.py` (1,410 Python
  lines, deleted, no launcher) to
  `tests/test_<name>.fg` data files (555
  lines) run by the shared Qasida harness
  (`forge_lang/tools_qasida/migtest_harness.fg`,
  +789 lines). guide_qasida and
  selective_qasida convert now that the
  guide is re-pinned at 73 lines and the
  selective crc32 oracle names the .fg test;
  the selective lint oracle entry is updated
  to test_lint_qasida_v1.fg and that test
  now names forge_lang/lint.py, the CLI
  route it drives, so a lint.py change still
  selects it (the Python original failed
  exactly that one oracle check at this
  head, 23 passed, 1 failed; the other 7
  originals PASS alongside). These are the
  next safe files outside the compiler-core,
  safety, performance, and effects-semantics
  test files and the files needing the
  external big32 model; cow, tour_snippets,
  wave2_steals, read_line,
  library_day_20261222, and tool_cache
  remain left from earlier batches. The new
  `mt_run_bespoke15` entry point preserves
  each file as written: check names, order,
  failure counts, and final lines match the
  originals; where an original imported a
  Python launcher API
  (guide_text/_cache_bin, selective
  plan/extract/cache/main,
  seal/verify/wx_violations, def_store
  check, cache/MCP/LSP/WIT, codegen headers
  and compile_file, registry serve defaults,
  verify _strip_existing_main), the harness
  drives that same API through a one-line
  Python launcher invocation and compares
  the printed result in Qasida, and the rest
  runs through the CLI, the filesystem, or
  curl against the registry server;
  assert-style def_store, incremental_cache,
  and verify stop at the first failure with
  a FAIL line instead of a Python traceback.
  137 checks (162 with z3 present, as in
  CI), all PASS through the selective runner
  in 4 partitions (`ulimit -s 65536`). 120
  `tests/test_*.py` files remain. Limits are
  in `docs/TEST_FILES_QASIDA_MIGRATION.md`.

- Diagnostics hint quality: fails,
  needs/provide, derive, and field
  errors no longer classify as E000
  with the generic hint, and a mut
  exclusivity error no longer carries
  the E302 arity hint. New specific
  codes E205 (unknown/missing field),
  E403 (mut exclusivity), E504 (fails
  clause), E505 (unprovided service),
  and E506 (derive/attribute), each
  with a hint naming the exact
  variant/service/field, qasida
  explain coverage, and safe
  suggested edits where unambiguous
  (fails add-variant, needs
  add-service, derive/field typo
  rename; --apply-fixes round-trips),
  identical in plain and JSON check.
  No suggested edit where the choice
  is the programmer's (which
  overlapping argument to copy, a
  name with no close match).
- The next safe tools-parity / CLI /
  diagnostics bespoke test files are now
  Qasida-only (batch 14): 8 more tests
  (dispatch_parity, the shared dispatch
  rule identity, 60 argv shapes agreeing
  between forge.py and the launcher, and
  34 documented routes, its CI line
  updated to the .fg test; qsearch, the
  mmap SIMD literal searcher under
  ASan+UBSan with 1T/4T/8T parity;
  selective_tests, the fixture mini-repo
  cache/changed/pattern/fingerprint/
  corrupt-cache/JSON plan behaviour, its
  CI line updated; agent_tooling, check
  --error-format json clean/multi-error/
  parse/missing, graph --json, and the
  MCP server with all 10 tools, its CI
  line updated; diagnostics_tooling,
  warnings vs errors, minimization,
  auto-fix, comptime E801, expand,
  incremental cache, and LSP recovery;
  diagnostics_hints, hint/explain
  coverage for every code, E303/E402
  classification, suggested edits,
  ambiguity refusal, plain/JSON check,
  and --apply-fixes round-trips;
  daemon_qasida, the daemon protocol
  battery over a FIFO with warm-cache
  latency and daemon_parity.fg; and
  lint_qasida, the recorded 20-case
  findings battery compared field for
  field and lint_parity.fg) move from
  `tests/test_<name>.py` (1,738 Python
  lines, deleted, no launcher) to
  `tests/test_<name>.fg` data files
  (782 lines) run by the shared Qasida
  harness
  (`forge_lang/tools_qasida/migtest_harness.fg`,
  +912 lines). These are the next safe
  files outside the compiler-core,
  safety, performance, and
  effects-semantics test files and the
  files needing the external big32
  model; tool_cache was also run
  alongside and left, its original
  failing at this head (the shipped
  tools manifest is stale: guide source
  hash and every compiler id mismatch,
  so the fresh-cache shipped install
  fails), as do guide_qasida,
  selective_qasida, cow, tour_snippets,
  wave2_steals, read_line, and
  library_day_20261222 from earlier
  batches. The new `mt_run_bespoke14`
  entry point preserves each file as
  written: check names, order, failure
  counts, and final lines match the
  originals; where an original imported
  a Python launcher API (dispatch
  _decide identity, selective_tests
  plan/cache/fingerprint, diagnostics
  collect/minimize/apply_fixes/expand/
  cached diagnostics, LSP diagnostics,
  hint/explain tables, and the daemon/
  lint cache-binary paths), the harness
  drives that same API through a
  one-line Python launcher invocation
  and compares the printed result in
  Qasida, and the rest runs through the
  CLI, the filesystem, a FIFO, or cc;
  assert-style dispatch_parity, qsearch,
  and agent_tooling stop at the first
  failure with a FAIL line instead of a
  Python traceback. 326 checks, all PASS
  through the selective runner in 4
  partitions (`ulimit -s 65536`); all 8
  Python originals were also run
  alongside and PASS. 126
  `tests/test_*.py` files remain. Limits
  are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.

- CI repair (31 Dec 2026): ruff ISC004
  parenthesised in expand.py derive
  generators and the derive-attribute
  test, shebangs dropped from the
  mut-inout/typed-workers tests
  (EXE001), clean-hello now runs the
  converted
  tests/test_openssl_conditional_v1.fg
  (the .py was deleted in migration,
  so the job failed on a missing
  file), the guide pin moves 70 -> 73
  lines with a new byte hash (the
  typed-fails/concurrency lines are
  intentional surface, kept rather
  than merged away), and the
  selective-test oracle names the
  converted .fg tests
  (crc32, bootstrap_launcher; the
  bootstrap test names its
  lint/daemon dependencies so
  extraction selects it).

- The next safe Qasida-tools parity / CLI
  bespoke test files are now Qasida-only
  (batch 13): 10 more tests
  (bootstrap_launcher, the shared cache
  launcher API; validation_kit, kit
  structure, 3 tasks, and fuzz
  determinism; ffi_flags, dispatch routing
  and the C shared library build/run with
  -L/-l, its CI line updated to the .fg
  test; runners_qasida, thin LSP/big32/WASM
  launchers with stub node/iverilog/vvp and
  runners_parity.fg; registry_qasida, thin
  transport, the real HTTP server
  publish/auth/hash/traversal behaviour,
  and registry_parity.fg; run_tests_qasida,
  thin launcher, synthetic-root report
  shape, and run_tests_parity.fg;
  pkg_qasida, init/add/list/lock/verify/
  build/run/test through the pkg CLI and
  pkg_parity.fg; lint, seeded/clean JSON
  findings, --fix, [lint] allow, and pkg
  init ergonomics; user_tests_qasida,
  discovery shapes/rejects, local-import
  cache invalidation, per-test timeout,
  replay-token errors, and
  user_tests_parity.fg; and
  plain_check_rich, rich plain check
  diagnostics, parse recovery, refactor
  cascade, hosted-verbatim edges, and JSON
  shape) move from `tests/test_<name>.py`
  (1,490 Python lines, deleted, no launcher)
  to `tests/test_<name>.fg` data files
  (548 lines) run by the shared Qasida
  harness
  (`forge_lang/tools_qasida/migtest_harness.fg`,
  +731 lines). These are the next safe
  files outside the compiler-core, safety,
  performance, and effects-semantics test
  files and the files needing the external
  big32 model; guide_qasida and
  selective_qasida were also run alongside
  and left, their originals failing at this
  head (the guide is 73 lines, not the
  pinned 70; the selective oracle still
  names test_crc32_v1.py), as do cow,
  tour_snippets, wave2_steals, read_line,
  and library_day_20261222 from earlier
  batches. The new `mt_run_bespoke13`
  entry point preserves each file as
  written: check names, order, failure
  counts, and final lines match the
  originals; where an original imported a
  Python launcher API, the harness drives
  that same API through a one-line Python
  launcher invocation and compares the
  printed result in Qasida, and the rest
  runs through the CLI, the filesystem, or
  curl; assert-style ffi_flags stops at the
  first failure with a FAIL line instead of
  a Python traceback. 160 checks, all PASS
  through the selective runner in 4
  partitions (`ulimit -s 65536`); all 10
  Python originals were also run alongside
  and PASS. 131 `tests/test_*.py` files
  remain. Limits are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.

- The checked_casts/sizedarrays/sizedunif_fix
  trio and the next safe CLI/stdlib/docs
  bespoke test files are now Qasida-only
  (batch 12): 10 more tests (checked_casts,
  sizedarrays, and sizedunif_fix, the
  PROG/CASES files whose big32 gate was
  fixed separately, checked_casts pinning
  big32 acceptance via forge_f2i in the
  emitted assembly; run_command_argv, the
  shell-free argv builtin under both
  compilers; stdlib_dir, hosted
  --stdlib-dir, the QASIDA_STDLIB override
  and dispatch log, local shadowing, the
  missing-import error, and the cache
  fingerprint; user_test_cmd, test/prop
  discovery, the selective cache and JSON
  output, shrink/replay tokens, and assert
  isolation; json_typed, the typed JSON
  accessors and http probe under both
  compilers; fat_strings_cli, run/emit
  --fat-strings under ASan+UBSan+-Wpedantic;
  agent_skill, every SKILL.md program
  fmt-checked and run under both compilers
  with pinned output; and driver_builtins,
  run_command/fail_compile/eprintln exact
  stdout/stderr/rc, rejects, and big32/wasm
  gates) move from `tests/test_<name>.py`
  (1,543 Python lines, deleted, no launcher)
  to `tests/test_<name>.fg` data files
  (1,142 lines) run by the shared Qasida
  harness
  (`forge_lang/tools_qasida/migtest_harness.fg`,
  +836 lines). These are the next safe
  files outside the compiler-core, safety,
  performance, and effects-semantics test
  files, the files needing the external
  big32 model, and cow and tour_snippets,
  whose checks still fail identically in
  the Python originals (readonly refcount;
  tour snippet 5 readonly push); wave2,
  read_line, and library_day were also run
  alongside and left, their originals
  failing at this head (ASan run, the
  long-line split, the complexity ratchet).
  The trio reuses `mt_run_prog_cases` (new
  backend kind 8 for the big32-accepts
  gate); the new `mt_run_bespoke12` and
  `mt_run_driver12` entry points preserve
  each other file as written: compiler
  order, stdin, timeouts, env handling,
  check names, order, detail text,
  failure-list names, and the final lines
  match the originals; assert-style
  originals stop at the first failure with
  a FAIL line instead of a Python
  traceback. 242 checks, all PASS through
  the selective runner in 4 partitions
  (`ulimit -s 65536`); all 10 Python
  originals were also run alongside and
  PASS. 141 `tests/test_*.py` files
  remain. Limits are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.

- Fuzz seed 189 no longer crashes the hosted
  compiler: a valid program with calls nested
  85 deep segfaulted silently (rc=139, empty
  output) in hosted emit/run while the Python
  compiler ran it fine. Root cause: the hosted
  codegen walk spends ~3.5 MB of stack per
  call-nesting level at -O0 (cg_gen_expr
  ~1.2 MB + cg_gen_call ~2.2 MB frames,
  HCodegen threaded by value), so 75-deep
  nesting overflowed the 256 MB entry-thread
  stack, and the SIGSEGV handler missed it
  because a frame larger than the remaining
  stack faults a few KB above sp, not below.
  Fix, in both compilers (runtime header
  native.h and its selfhost mirror): the
  entry thread stack is 1 GB with a
  quartering fallback ladder (down to 16 MB,
  then inline) so a platform that refuses
  the full virtual reservation degrades
  gracefully, and the handler recognises
  fault addresses within 64 MB either side
  of sp, so recursion past the new ceiling
  still fails readably with exit 1. The
  shipped hosted binary is rebuilt at -O1
  (the documented bootstrap flags), halving
  the codegen frames again. Regression:
  test_hosted_stack_v1 gains 160-deep nested
  calls (emit + run, over twice the old
  ceiling; rc=139 before the fix);
  test_deep_recursion_v1 builds its overflow
  case with a 16 MB stack override, since
  depth alone (even 100M) now fits in the
  1 GB stack and returns normally.
  Limit: nesting depth is still bounded by
  stack size — roughly 4x the old ceiling
  from the larger stack — not eliminated;
  past it the
  failure is a readable stack-overflow
  error, never a silent segfault.

- Typed workers and typed/string channels: `import
  "workers.fg";` adds `spawn_task(f, arg) -> Worker<T>`
  (bare fn, 0/1 int parameter, typed non-void return),
  `join_task(w) -> T` (int/float/bool/str/struct/array;
  double join and joining a panicked worker trap instead of
  hanging), `task_done(w)` polling, and scope-join of
  unjoined workers. `tchan_new(cap, proto) -> TChan<T>` is a
  bounded blocking channel carrying T values (send/try_send,
  recv/try_recv, close/drain, len, free frees queued
  payloads); `schan_*` is the string channel over an int
  handle. Phantom handle structs (`Worker<T>`/`TChan<T>`)
  construct through a placeholder type parameter the
  expected type fills. String alloc/free counters are now
  atomic, so concurrent string frees are TSan-clean.
  Hosted mirror updated (`examples/selfhost_check.fg`,
  `selfhost_codegen.fg`, `selfhost_infer.fg`, regenerated
  header); hosted binary rebuild at the wave gate.
  Regression: `tests/test_typed_workers_v1.py`,
  `examples/workers_demo.fg`.

- Verification speed: `qasida test <file.fg>` no longer pays
  two tool compiles on first use or a harness recompile on
  every rerun. `user_tests` and `selective` now ship prebuilt
  under `forge_lang/bin/tools/` with the same hash-verified
  manifest as pkg/lint/guide (any mismatch falls back to
  compiling from source). The compiled test harness is
  cached keyed by the selective content fingerprint (source,
  transitive imports, run parameters, propcheck, the
  user-tests tool, core compiler), so an unchanged rerun, a
  shrink rerun, and a replay (minimal passed through
  `QASIDA_TEST_REPLAY_MINIMAL`, set explicitly per run)
  reuse one binary; `--no-cache` bypasses both caches and
  the selective pass cache is still read/written only for
  normal cached runs. Test cases run in bounded parallel
  batches of four, each in its own process with its own
  timeout, results in discovery order. Shrink boundary,
  replay token, JSON, and `--list` output are unchanged.
  Regression: `tests/test_user_tests_speed_v1.py`.

- Perf/hardware slice: inline push fast path, split arena,
  parse_int loop, small-string cache. `push` on scalar and
  struct arrays now inlines the spare-capacity/unshared append
  into the caller (copy-on-write detach, geometric growth and
  the `[int]` weak-table sync stay in an out-of-line slow
  path; a shared array with spare capacity still detaches).
  `split` allocates every piece of one call in a single arena
  block plus an exact-size result array instead of one malloc
  per piece; pieces keep owned-string semantics (free in any
  order, last free wipes and releases the arena, zero-on-free
  retained). `parse_int` drops `strtoll` for a hand loop with
  identical observable semantics (leading whitespace, sign,
  trailing junk rejects, overflow clamps). Small owned
  strings (<=128-byte blocks) recycle through a bounded
  main-thread freelist by size class; spawned tasks keep
  plain malloc/free. Hosted mirror updated
  (`examples/selfhost_codegen.fg` struct-push generator,
  regenerated `examples/selfhost_codegen_header.fg`); hosted
  binary rebuild at the wave gate. Regression:
  `tests/test_perf3_push_split_v1.py`.


- The bespoke small test files are now
  Qasida-only (batch 11): 10 more tests
  (hosted_stdlib_cwd, the hosted binary
  resolving stdlib imports from a scratch
  cwd; str_order and print_arrays, exact
  stdout under both compilers, print_arrays
  with byte-identical emit parity; the
  closures and function-values proofs, demos
  under hosted then QASIDA_COMPILER=python;
  runtime_io, full-length read_line under
  the Python compiler; nestedpush_fix and
  structpush_fix, the shared-push regression
  cases with fmt checks; openssl_conditional,
  the cc-wrapper OpenSSL link checks; and
  qjson, the C runtime under
  ASan+UBSan+-Wpedantic) move from
  `tests/test_<name>.py` (836 Python lines,
  deleted, no launcher) to
  `tests/test_<name>.fg` data files (674
  lines) run by the shared Qasida harness
  (`forge_lang/tools_qasida/migtest_harness.fg`,
  +330 lines). These are the remaining safe
  bespoke small files outside the
  compiler-core, safety, performance, and
  effects-semantics test files, the files
  needing the external big32 model, the
  checked_casts/sizedarrays/sizedunif_fix
  trio, whose big32 gate was fixed
  separately and which convert in a later
  batch, and cow and tour_snippets, whose
  checks still fail identically in the
  Python originals (readonly refcount;
  tour snippet 5 readonly push). The new
  `mt_run_bespoke11` entry point preserves
  each file as written: compiler order,
  stdin, timeouts, env scrubbing, check
  names, order, detail text, failure-list
  names, and the final lines match the
  originals; assert-style originals stop at
  the first failure with a FAIL line instead
  of a Python traceback. 51 checks, all PASS
  through the selective runner in 4
  partitions (`ulimit -s 65536`); all 10
  Python originals were also run alongside
  and PASS. 148 `tests/test_*.py` files
  remain. Limits are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.

- The big32 gate checks in `checked_casts`,
  `sizedarrays`, and `sizedunif_fix` pass again.
  Sized arrays: the checker now rejects them on
  big32/WASM before body checking (Python
  `_reject_sized_on_backend`, mirrored as
  `sized_reject_backend` in the hosted checker),
  following the opaque/readonly precedent, so
  `--target big32 --freestanding` reports the
  named `big32: sized arrays are not supported
  in v1` error instead of the freestanding heap
  gate masking it with the array-literal error.
  Native freestanding still reports the heap
  error, and the codegen gates stay as backstop.
  Checked casts: the test expectation was stale
  — big32 has accepted float-to-int casts since
  soft-float v2 (0.7.1, `forge_f2i`) — so it now
  pins acceptance (build succeeds, helper
  emitted) instead of rejection.

- The small demo/program template test
  files are now Qasida-only (batch 10): 10
  more tests (allocator, arena, and avec,
  whose demo runs with exact stdout before
  fmt on the stdlib module; mmap and
  mmap_grow32_fix, whose program is formatted
  with a temp path before its reject cases
  and backend gates; alias_sized_fix,
  struct_nested_fix, and nested_empty_fix,
  the nested-array/alias regression programs;
  traits, built with build-reject cases; and
  opaques, on the batch 9 PROG/CASES entry
  point) move from `tests/test_<name>.py`
  (1,158 Python lines, deleted, no launcher)
  to `tests/test_<name>.fg` data files (1,310
  lines) run by the shared Qasida harness
  (`forge_lang/tools_qasida/migtest_harness.fg`,
  +151 lines). These are the remaining safe
  small-template families outside the
  compiler-core, safety, performance, and
  effects-semantics test files, the files
  needing the external big32 model, and the
  checked_casts/sizedarrays/sizedunif_fix
  trio whose big32 gate still fails in the
  Python originals, and cow, whose demo
  currently fails identically in the Python
  original (readonly refcount). The new `mt_run_small`
  entry point preserves each file as written:
  results are checked only when the demo or
  program head succeeded, arena keeps its
  exact-stdout cases, avec and mmap keep
  their "<name> fails" checks with the bare
  name in the failure list, mmap_grow32_fix
  keeps its exact-name fail cases and
  emit-big32/emit-wasm gates, nested_empty
  keeps its fragment-free reject cases,
  traits keeps its title line, build-reject
  cases, and sequential (unnested) fmt
  checks. Check names, order, detail text,
  failure-list names, and the final
  `FAILED: [...]` / `ALL PASS` lines match
  the originals. 70 checks, all PASS through
  the selective runner in 4 partitions
  (`ulimit -s 65536`). 158 `tests/test_*.py`
  files remain. Limits are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.

- First-run tool caching: `qasida pkg`, `qasida lint`, and
  `qasida guide` no longer compile their Qasida programs on
  first use on Linux x86_64. The three tools ship as prebuilt
  binaries (`forge_lang/bin/tools/`, portable `cc -O2`, no
  `-march=native`) and the bootstrap launcher installs one
  into the shared cache only when its manifest entry verifies
  against the current tool source, the current compiler, and
  the shipped file's own hash; any mismatch, other platform,
  or `QASIDA_NO_SHIPPED_TOOLS=1` falls back to compiling from
  source as before. The tool cache key now covers the
  compiler identity as well as the tool source, so upgrading
  the compiler rebuilds cached tools instead of reusing
  binaries built by the older compiler. Covered by
  `tests/test_tool_cache_v1.py`; rebuild recipe and measured
  first/second-run timings in `docs/COMPILE_TIME.md`.

- `@derive(Json, Eq, Debug, Cli)` attribute on structs:
  compile-time expansion in both compilers (Python
  `forge_lang/expand.py`, hosted mirror
  `examples/selfhost_expand.fg`) generates `Name_default`
  plus the requested `Name_to_json` / `Name_from_json`
  (typed decode returning `Result<Name, str>`; missing,
  unknown, duplicate and wrong-typed fields rejected with
  an error naming the struct and field), `Name_eq`,
  `Name_debug`, and `Name_cli_help` / `Name_try_from_cli`
  / `Name_from_cli` (unknown flags, missing values and
  wrong-typed values rejected by name; unique
  first-letter short flags). Generated functions call the
  `dv_*` helpers in the new stdlib module
  `derive_runtime.fg` (import emitted once per file).
  Field types: `int`/`float`/`str`/`bool`, arrays of
  those, a named struct, or an array of named structs
  (a nested/array-element struct needs the same derive on
  itself); unknown, duplicate or misplaced derives and
  unsupported field types are expansion errors naming the
  problem. The `srcgen.fg` `sg_derive_*_text` generators
  gain `[Struct]` field support too. Plain `check`
  diagnostics now expand expansion-layer forms first, so
  a valid `@derive` (or macro/module) file no longer
  reports parse errors at the attribute. Limits: generic
  structs and embed/mixin/invariant items are rejected
  by name; CLI flags cover primitive fields only
  (array/struct fields take their default). Regression:
  `tests/test_derive_attribute_v1.py`.

- `needs { env }` joins fs/clock/stdio as a service kind,
  backed by a new `getenv(name) -> str` builtin (the
  process environment value, `""` when unset; effect
  never_panics, capability process like `args`;
  freestanding/big32/WASM reject it by name). `env_get`
  is the service op: PvEnv under `provide { env: e }`,
  RealEnv by default in main, propagation-or-provide and
  non-escaping errors naming `env` exactly as for fs.
  Env is read-only in v1. A stray service-op call now
  enters the resolver even with no needs/provide in the
  file (unless shadowed by a user function of the same
  name, e.g. dotenv.fg's `env_get`), so it is rejected
  naming the service instead of as an undefined function,
  and resolves against main's real default from main.
  Docgen and LSP surface the declared surface: rendered
  signatures (docgen, graph, LSP hover/completion/
  symbols) carry `capabilities` / `needs { ... }` /
  `fails { ... }` in clause order, docgen Markdown and
  JSON carry needs and fails (Markdown previously dropped
  fails), LSP hover lists needs, and the new
  `textDocument/signatureHelp` returns the clause-bearing
  label with parameters and the active parameter. The
  guide's Promises/Services lines name env/env_get
  (still exactly 70 lines). Covered by
  `tests/test_env_service_docgen_v1.py`.
- The language-feature case-template test
  files are now Qasida-only (batch 9): 10
  more tests (shadowing, trailing_commas,
  underscore_unused, and wildcard_match,
  whose OK/ERR cases run under both
  compilers, and fixedints, ranges, slice, trig,
  tuples, and void, whose program,
  cases, fmt checks, and backend gates share
  the PROG/CASES template) move from
  `tests/test_<name>.py` (1,984 Python lines,
  deleted, no launcher) to
  `tests/test_<name>.fg` data files (1,838
  lines) run by the shared Qasida harness
  (`forge_lang/tools_qasida/migtest_harness.fg`,
  +337 lines). These are the largest
  remaining safe families outside the
  compiler-core, safety, performance, and
  effects-semantics test files and the files
  needing the external big32 model. The new
  `mt_run_cases_both` and
  `mt_run_prog_cases` entry points preserve
  each file as written: the both-compilers
  files scrub an ambient `QASIDA_COMPILER`
  and the PROG/CASES files do not, as in the
  originals; underscore_unused also requires
  no unused/warning text on stderr;
  trailing_commas keeps its
  fmt-strips-trailing-comma check;
  wildcard_match keeps its big32/wasm reject
  checks; fixedints
  keeps its accepted cases and runtime
  overflow cases; ranges builds the
  formatted program even when fmt
  --check fails; trig runs its backend
  gates before fmt. Check names,
  order, detail text, failure-list names,
  and the final `TOTAL` / `FAILURES` /
  `FAILED: [...]` / `ALL PASS` lines match
  the originals. 184 checks, all PASS
  through the selective runner in 4
  partitions (`ulimit -s 65536`). 166
  `tests/test_*.py` files remain. Limits are
  in `docs/TEST_FILES_QASIDA_MIGRATION.md`.

- `needs { env }` joins fs/clock/stdio as a service kind,
  backed by a new `getenv(name) -> str` builtin (the
  process environment value, `""` when unset; effect
  never_panics, capability process like `args`;
  freestanding/big32/WASM reject it by name). `env_get`
  is the service op: PvEnv under `provide { env: e }`,
  RealEnv by default in main, propagation-or-provide and
  non-escaping errors naming `env` exactly as for fs.
  Env is read-only in v1. A stray service-op call now
  enters the resolver even with no needs/provide in the
  file (unless shadowed by a user function of the same
  name, e.g. dotenv.fg's `env_get`), so it is rejected
  naming the service instead of as an undefined function,
  and resolves against main's real default from main.
  Docgen and LSP surface the declared surface: rendered
  signatures (docgen, graph, LSP hover/completion/
  symbols) carry `capabilities` / `needs { ... }` /
  `fails { ... }` in clause order, docgen Markdown and
  JSON carry needs and fails (Markdown previously dropped
  fails), LSP hover lists needs, and the new
  `textDocument/signatureHelp` returns the clause-bearing
  label with parameters and the active parameter. The
  guide's Promises/Services lines name env/env_get
  (still exactly 70 lines). Covered by
  `tests/test_env_service_docgen_v1.py`.
- Error-handling front doors: common failures are now
  catchable `Result` values with named errors instead of
  program aborts. `try_parse_int` / `try_parse_float`
  (`result.fg`) reject empty, malformed, and out-of-range
  numbers by name (overflow no longer clamps silently, and
  `inf` / `nan` / hex are not numbers here). `j2_try_parse`
  (`json2.fg`) validates a document before parsing and
  returns `Result<JParse, str>`; `json_parse` and every
  typed accessor in `json.fg` build on it, so malformed
  JSON such as `{"age": }` returns
  `json: unexpected character at byte 8` and the program
  survives. The validator also names trailing garbage,
  unquoted keys, bad escapes, unsupported `\u` / `\b` /
  `\f` escapes, out-of-range numbers, and nesting deeper
  than 512. File reading already had this shape
  (`try_read_file`, `read_file_err`, `read_file_io`); the
  legacy `parse_int`, `read_file`, and `j2_parse` keep
  their aborting behaviour unchanged. Regression:
  `tests/test_result_frontdoors_v1.fg`.

- The demo/cases template test files are now
  Qasida-only (batch 8): 21 more tests (comp,
  dict, guard, ifexpr, iflet, multireport,
  snippet, errmode, errrender, foreach,
  loopelse, matchguard, repeatwhile, errclass,
  errtimeout, errdoc, errtranslate, errlog,
  sentinel, errexplain, and errjson, all
  `_v1`) move from `tests/test_<name>_v1.py`
  (5,617 Python lines, deleted, no launcher)
  to `tests/test_<name>_v1.fg` data files
  (4,284 lines) run by the shared Qasida
  harness
  (`forge_lang/tools_qasida/migtest_harness.fg`,
  +376 lines). These are the largest remaining
  safe family outside the compiler-core,
  safety, performance, and effects-semantics
  test files: every file shares the
  `DEMO_EXPECTED` / `OK_CASES` shape (demo
  under both compilers with separate runs and
  results checks, OK cases under both
  compilers with exact stdout and stderr
  needles, in-place fmt of the demo). The new
  `mt_run_demo_cases` entry point preserves
  each file as written: stack limit raised to
  65536 KiB for every child, for hosted runs
  only, or not at all, per file; each file's
  fmt check and failure naming; errexplain
  and errjson reject cases under both
  compilers; and errjson's `json.loads`
  re-check of the escaper case (parsed fields
  compared exactly). Check names, order, and
  the `ALL PASS` / `FAILED: [...]` final lines
  match the originals. 496 checks, all PASS
  through the selective runner in 7 partitions
  (`ulimit -s 65536`). 175 `tests/test_*.py`
  files remain. Limits are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.


- Plain `qasida check` now shows rich multi-error
  diagnostics by default: every collected error with its
  code, location, source snippet, caret, hint, and
  `qasida explain` pointer, matching the Python path and
  `--error-format json` coverage without needing the flag
  (refactoring cascades report every stale site). The
  hosted checker still runs first, so a clean file, dump
  flags, argparse errors, and a missing file keep their
  exact hosted output and speed; only a checker rejection
  is re-rendered, with the hosted one-liner as fallback
  when collection finds nothing. `QASIDA_RICH_DIAGNOSTICS=0`
  restores the one-line hosted error. Files with imports
  now get the same blank-and-retry error recovery in the
  diagnostics collector (JSON included), so independent
  errors in one function surface together. Covered by
  `tests/test_plain_check_rich_v1.py`; the exact-stderr
  assertions in `tests/test_counterexamples_v1.py` now pin
  the rich format with the same exact message text.

- The daily-ten library demo test files and the
  two non-exact-stdout stdlib tests are now
  Qasida-only (batch 7): 28 more tests (the 26
  daily-ten files `test_daily_20261110` through
  `test_daily_20261122`, plus eigpower and
  dataaugment) move from `tests/test_<name>.py`
  (2,899 Python lines, deleted, no launcher) to
  `tests/test_<name>.fg` data files (3,073
  lines) run by the shared Qasida harness
  (`forge_lang/tools_qasida/migtest_harness.fg`,
  +434 lines). The daily entry point
  (`mt_run_daily`) preserves each file as
  written: default-compiler-only for
  20261110/11, Python compiler for every demo
  then the hosted subset (all but tgt_demo) for
  20261112, Python then hosted for 20261113,
  and hosted then Python per demo with the
  original 180-second timeout for the rest,
  with stdin from /dev/null or the per-demo
  INPUT text where the originals had it; the
  Python compiler is selected with
  `QASIDA_COMPILER=python` and `FORGE_PY` is
  honoured, as in the originals. eigpower keeps
  its float-tolerance line specs under both
  compilers, fmt on temp copies with real files
  checked untouched, and its ASan stderr rule;
  dataaugment keeps its Python-only demo, OK
  cases, bounds cases (every printed value
  strictly inside the amount of its base and
  moved), in-place fmt, and ASan run. 1,543
  checks, all PASS through the selective runner
  in 7 partitions (`ulimit -s 65536`). 195
  `tests/test_*.py` files remain. Limits are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.

- Loop-proof performance: counted `<=` / `>=` loops, stride
  steps (`j = j + p` with `p` proven positive), affine counter
  indices (`a[i + 1]`, `a[i - 1]`), and non-negative entry
  expressions (`j = p * p`) now prove array accesses in bounds
  at compile time, alongside the existing `<` / `>` counted
  loops. Sized arrays, array literals, and counted push-fill
  loops give exact length facts, so a sieve marking loop over
  a table filled to `n + 1` needs no guard at all. Covered
  scalar accesses in a proven loop go through a hoisted
  `restrict` data pointer with the length hoisted beside it,
  under the same unshared-buffer discipline as the ivdep
  pragma. Out-of-bounds companions still trap with exit 1.
  Regression: `tests/test_loopproof_perf2_v1.py`.

- The second-generation stdlib template-like test
  files are now Qasida-only (batch 6): 19 more
  stdlib tests (cliparse, csv3, datasets2,
  dotenv2, emailparse, feedreader2, ini2, md5,
  polyroots, pool, ragpack, semver3, shellutils,
  template3, timezone2, toml2, unicode2, xml2,
  yaml2) move from `tests/test_<name>_v1.py`
  (4,018 Python lines, deleted, no launcher) to
  `tests/test_<name>_v1.fg` data files (3,705
  lines) run by the shared Qasida harness
  (`forge_lang/tools_qasida/migtest_harness.fg`,
  +386 lines): the default-only and Python-only
  in-place-fmt files use the existing variant
  entry point, and a new second-generation entry
  point (`mt_run_stdlib2`) preserves the rest as
  written -- demo/cases under both compilers
  with parity where the original had it, cases
  Python-only for feedreader2, combined case
  checks for template3/yaml2, fmt on temp copies
  with real files checked untouched or
  byte-identical (csv3, feedreader2, ini2,
  polyroots, semver3, unicode2, yaml2),
  in-place fmt restored byte-identical for
  template3, pool's big32/wasm tuple-reject
  checks, and each file's ASan stderr rule.
  Parity/untouched checks compare bytes instead
  of md5 digests. 377 checks, all PASS through
  the selective runner in 4 partitions
  (`ulimit -s 65536`). The fmt checks also
  normalized `forge_lang/stdlib/cliparse.fg`
  in place, as the Python original's in-place
  fmt would have; that file is included so the
  converted tests leave a clean tree. 222
  `tests/test_*.py`
  files remain. Limits are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.

- Deep readonly closure for tuples and enums: a plain
  tuple parameter binds element-wise readonly
  (`(int, [int])` as `(int, readonly [int])`) and a plain
  enum parameter whose payloads transitively contain an
  array binds as `readonly E`, with match bindings,
  struct fields, array elements, loop variables, lambda
  captures, generic identity and concrete parameters of
  generic functions all deepening the same way, so no
  extraction route can write through to the caller or
  launder a view back to mutable. Written
  `readonly (int, [int])` / `readonly E` views are
  accepted; heap-free tuples and enums still bind plain.
  Both compilers check it identically. Regression:
  `tests/test_deep_readonly_closure_v1.py`. This is a
  breaking change for programs that mutated a tuple or
  enum parameter interior without declaring it; there is
  no `mut` tuple/enum parameter in v1, so pass the array
  as its own `mut` parameter instead.

- The remaining systems exact-template stdlib
  test files are now Qasida-only (batch 5): 16
  more stdlib tests (socket, irq, chan, inotify,
  signal, flock, nbio, driver, pm, panic, sleep,
  watchdog, syscall, netif, pmap, tls) move from
  `tests/test_<name>_v1.py` (3,257 Python lines,
  deleted, no launcher) to
  `tests/test_<name>_v1.fg` data files (2,867
  lines) run by the unchanged template entry
  point of the shared Qasida harness
  (`forge_lang/tools_qasida/migtest_harness.fg`).
  These complete the systems template set left
  by batch 4. Their timing/signal semantics are
  pure-model semantics preserved verbatim: the
  cases are deterministic state models (explicit
  microsecond timestamps and deadline arithmetic
  for sleep, a pending-FIFO dispatch model with
  an uncatchable KILL for signal, formatted
  register dumps for panic, tick/kick state for
  watchdog), with no live OS signals, wall-clock
  sleeps, sockets, or syscalls in the originals
  or the conversions; every demo, OK/FAIL case,
  and expected output is carried over unchanged
  and still runs under both compilers. 372
  checks, all PASS through the selective runner
  in 4 partitions (`ulimit -s 65536`). 240
  `tests/test_*.py` files remain. Limits are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`. The fmt
  checks also normalized
  `forge_lang/stdlib/socket.fg` in place (one
  blank line after the import, as the Python
  original's in-place fmt would have); that
  fmt-normalized file is included so the
  converted tests leave a clean tree.

- The variant-main stdlib test files and a safe
  subset of the systems exact-template files are
  now Qasida-only (batch 4): 20 more stdlib tests
  (json3, schemavalidate, randchoice, logging,
  huff, lu, knn, rat, retry, polyfit, pcap,
  pagetable, dtb, mqtt, http2, websocket, dns,
  grpc, dma, stun) move from
  `tests/test_<name>_v1.py` (4,471 Python lines,
  deleted, no launcher) to
  `tests/test_<name>_v1.fg` data files (4,166
  lines) run by the shared Qasida harness
  `forge_lang/tools_qasida/migtest_harness.fg`,
  which gains a variant entry point
  (`mt_run_variant`) preserving each variant
  file's own compiler choice, FAIL stderr
  needles, and extra checks (json3 temp-copy fmt
  plus real-files-unchanged, randchoice
  big32/wasm reject) instead of strengthening
  them to the shared template; the systems files
  use the unchanged template entry point. The
  systems subset is the exact-template
  protocol/format/state files with no live
  network, OS, timing, signal, sleep, syscall,
  or panic semantics in their cases. 433 checks,
  all PASS through the selective runner in 5
  partitions (`ulimit -s 65536`). 256
  `tests/test_*.py` files remain. Limits are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.

- The remaining exact-template stdlib test files
  are now Qasida-only (batch 3): 44 more stdlib
  tests (rle, roman, ean13, quotedprintable, fnv1a,
  adler32, hamming74, base58, isbn10, vigenere,
  verhoeff, luhn, uuencode, djb2, fletcher16,
  fletcher32, orcid, morse, graycode, base85,
  crc16, base62, iban, pearson, joaat, damm,
  base36, base26, bcd, upc, base45, vin, affine,
  crc24, caesar, atbash, issn, nato, sdbm,
  soundex, rot47, crc8, ean8, rot13) move from
  `tests/test_<name>_v1.py` (5,764 Python lines,
  deleted, no launcher) to
  `tests/test_<name>_v1.fg` data files run by the
  shared Qasida harness
  `forge_lang/tools_qasida/migtest_harness.fg`
  from batch 1, unchanged, with the same
  demo/OK/FAIL cases, expected outputs,
  both-compiler runs, fmt checks, and ASan demo
  check (868 checks, all PASS through the
  selective runner in 6 partitions). These are
  all the remaining exact-template files outside
  the systems/network/timing/safety-adjacent
  group and the variant-main group, which are
  left for their own slices. 276
  `tests/test_*.py` files remain. The fmt checks
  also normalized
  `forge_lang/stdlib/schemavalidate.fg` and
  `forge_lang/stdlib/pcap.fg` (one blank line
  each); those are included. Limits are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.

- The next largest safe batch of individual test
  files is now Qasida-only (batch 2): 36 more
  stdlib tests (xxencode, base32hex, crockford32,
  sscc, iswc, ismn, zbase32, gln, bkdr, rshash,
  base64url, macaddr, xxhash32, railfence,
  murmur3, playfair, autokey, ipv4, beaufort,
  crc32c, isrc, gtin14, lei, base16, isin, cusip,
  bic, sedol, imei, aba, base32, varint, isbn13,
  crc32, zigzag, hexcolor) move from
  `tests/test_<name>_v1.py` (4,756 Python lines,
  deleted, no launcher) to
  `tests/test_<name>_v1.fg` data files run by the
  shared Qasida harness
  `forge_lang/tools_qasida/migtest_harness.fg`
  from batch 1, unchanged, with the same
  demo/OK/FAIL cases, expected outputs,
  both-compiler runs, fmt checks, and ASan demo
  check (730 checks, all PASS through the
  selective runner in 6 partitions). These are
  the next largest exact-template files;
  systems/network/timing/safety-adjacent and
  variant-main template tests are left for their
  own slices. 320 `tests/test_*.py` files remain.
  Limits are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.

- The largest safe batch of individual test files
  is now Qasida-only: 36 stdlib tests (urlparse,
  kdtree, html, functools, colorsys, trie,
  stringio, operator, ical, heapq, dijkstra, dfs,
  dectree, cache, bisect, sha256, naivebayes,
  matrix, kmeans, itertools, impute, eigen,
  clitable, bytesio, btree, bfs, split, scaler,
  roc, pca, logreg, linreg, confusion, choice,
  shuffle, crossval) move from
  `tests/test_<name>_v1.py` (4,904 Python lines,
  deleted, no launcher) to
  `tests/test_<name>_v1.fg` data files run by the
  shared Qasida harness
  `forge_lang/tools_qasida/migtest_harness.fg`,
  with the same demo/OK/FAIL cases, expected
  outputs, both-compiler runs, fmt checks, and
  ASan demo check (668 checks). The selective
  runner discovers and runs `tests/test_*.fg`
  through `qasida test`, and its core list now
  names the .fg test runners. Systems/network/
  timing/safety-adjacent template tests are left
  for their own slices. Limits and the
  tools-in-core follow-up are in
  `docs/TEST_FILES_QASIDA_MIGRATION.md`.

- The remaining test harness runners are now
  implemented in Qasida: `tests/lsp_smoke.py` (267
  to 51 launcher lines;
  `forge_lang/tools_qasida/lsp_smoke.fg` drives
  `forge.py --python lsp` with the same framed
  JSON-RPC conversation and assertions),
  `tests/run_big32_tests.py` (138 to 69;
  `run_big32_tests.fg`, same programs, generated
  testbench byte-identical, model/Verilog UART
  comparison), and `tests/run_wasm_tests.py` (85 to
  56; `run_wasm_tests.fg`, same plain/WIT/WIT-bad
  cases) -- net 314 fewer Python lines, same
  failure messages, PASS/FAIL reports, and exit
  codes. Parity: `tests/test_runners_qasida_v1.py`
  plus `tests/runners_parity.fg` Qasida-side pin
  the synthetic PASS/FAIL shapes; the real LSP and
  WASM runs are stdout-identical to pre-migration,
  and big32 passes all seven programs through the
  real build/x86/model with stub iverilog/vvp
  (iverilog is not installed on the migration
  machine, so a real Verilog PASS is not claimed).
  Limits are listed in
  `docs/RUNNERS_QASIDA_MIGRATION.md`.
- The test-suite runner core is now implemented in
  Qasida: `tests/run_tests.py` (522 to 56 launcher
  lines; `forge_lang/tools_qasida/run_tests.fg`)
  runs every check in the same order with the same
  selection (none: argv ignored, suite always runs
  in full), failure messages, `SKIP:` lines,
  PASS/FAIL report, and exit codes, so
  `python3 tests/run_tests.py` and `qasida test`
  with no patterns are unchanged. The individual
  `tests/test_*.py` files are not converted. Parity:
  `tests/test_run_tests_qasida_v1.py` pins the
  pre-migration report shape on a synthetic failing
  root (146 failures, exact first/last lines) plus
  `tests/run_tests_parity.fg` Qasida-side; the PASS
  path validates end to end on a synthetic root and
  selective-mode planning passes. A real full-suite
  run was load-blocked at migration time and is not
  claimed (see the migration doc).
  Audit, what moved, and limits are in
  `docs/RUN_TESTS_QASIDA_MIGRATION.md`.
- The remaining `tools/` scripts are now implemented
  in Qasida: `tools/forge_py.py` (246 to 70 launcher
  lines; `forge_lang/tools_qasida/forge_py.fg`
  generates the ctypes binding module
  byte-identically and the launcher loads it on
  import, so `from tools.forge_py import ForgeLib` is
  unchanged), `tools/dist_train_demo.py` (105 to 61;
  coordinator and two worker processes over localhost
  TCP, exact sign/exponent/mantissa float transport),
  `tools/monomorph_dump.py` (63 to 51; grouping and
  reporting over the compiler's expand view), and
  `tools/constfold_dump.py` (26 to 51; fold counting
  over the expand view, original walk quirks
  preserved) -- net 207 fewer Python lines across the
  four. Parity: reports, usage docs, fold counts, and
  dist-train loss/params lines are byte-identical on
  the pinned cases, and the generated forge_py module
  is sha256-identical, all pinned in
  `tests/test_tools_qasida_v1.py` plus
  `tests/tools_parity.fg` Qasida-side. Named
  exceptions left in Python:
  `tools/prepare_tinystories.py` (network fetch) and
  `tools/import_torch_weights.py` (the `.pt` branch
  needs torch). Limits are listed in
  `docs/TOOLS_QASIDA_MIGRATION.md`.

- `tools/interop.py` is now implemented in Qasida
  (`forge_lang/tools_qasida/interop.fg`): every
  interop shim generator (C++, embedded CPython,
  Node N-API, JNI + Java class + stub header, Go
  c-shared, safe wrappers, Win32, Objective-C,
  bit-exact floats, callback registry, dlopen),
  the Itanium/JNI manglers, and the stable-ABI
  manifest/checker move out of Python (733 to 57
  launcher lines, net 676 fewer). Parity: generated
  shim bytes, the usage doc, ABI JSON/exit codes,
  and mangler output are byte-identical to the
  Python original, pinned by sha256 in
  `tests/test_tools_qasida_v1.py` plus
  `tests/tools_parity.fg` Qasida-side;
  `tests/test_interop_v1.py` builds and runs every
  generated shim through the new `gen` subcommands.
  Limits: the importable Python generator API is
  replaced by `gen <kind> <outdir> [args...]`
  subcommands taking
  `label=name(param:type,...)->ret` signatures;
  traceback error paths become one-line stderr +
  exit 1 (original `ValueError` text kept),
  malformed `gen` invocations exit 2.

- `tools/fuzz.py` is now implemented in Qasida
  (`forge_lang/tools_qasida/fuzz.fg`):
  valid-by-construction seeded program generation,
  safe/fast/hosted outcome classification, and
  summary/corpus reporting move out of Python
  (665 to 60 launcher lines, net 605 fewer).
  Seeded parity: the generator structure, option
  lists and weights, literal pools, and coverage
  shapes are the original's, but the PRNG is a
  seeded 32-bit xorshift rather than Python's
  Mersenne Twister, so the same seed always
  generates the same program in the Qasida
  implementation while the seed-to-program
  sequence differs from the Python original's.
  Parity: exact `--help` text, seeded smoke
  summary, seed-sequence determinism,
  `--compare-hosted` smoke, and the timeout-0
  CRASH shape pinned in
  `tests/test_tools_qasida_v1.py` plus
  `tests/tools_parity.fg` Qasida-side; a 200-seed
  `--compare-hosted` run passes with no failures.
  Limits: per-run timeouts use the external
  `timeout` command (exit 124 itself reports as a
  timeout, still CRASH; negative timeout means no
  limit), signal death surfaces as 128+signal
  (still CRASH), unwritable keep/corpus paths are
  one-line stderr + exit 1, and argparse errors
  are approximated (exit 2 kept).

- `tools/bootstrap_check.py`, `tools/bench_compile.py`,
  and `tools/simulate_cu.py` are now implemented in
  Qasida (`forge_lang/tools_qasida/bootstrap_check.fg`,
  `bench_compile.fg`, `simulate_cu.fg`): corpus emit
  comparison and the split-TU parallel hosted rebuild,
  compile-time cell scheduling/timing/statistics and
  table/JSON reporting, and kernel-launch rewriting
  plus gcc invocation move out of Python (611 to 188
  launcher lines, net 423 fewer). Parity: exact
  `--help` text, simulate_cu exact run output and
  error shapes, bench_compile missing-program text
  and one-cell machine/table/JSON shape, and the full
  bootstrap corpus output byte-identical to the
  Python original's, pinned in
  `tests/test_tools_qasida_v1.py` plus
  `tests/tools_parity.fg` Qasida-side. Limits:
  traceback error paths become one-line stderr + exit
  1 (ValueError message text kept), argparse errors
  approximated (exit 2 kept), subprocess timeouts not
  enforced, bench timings are integer microseconds so
  JSON seconds are exact decimals, and an invalid
  `$QASIDA_REBUILD_JOBS` falls back to 4.

- `tools/gen_specs.py` and `tools/check_stdlib.py` are
  now implemented in Qasida
  (`forge_lang/tools_qasida/gen_specs.fg`,
  `check_stdlib.fg`): declaration scanning, specs
  rendering/drift checking, and stdlib
  listing/counting/reporting move out of Python
  (425 to 107 launcher lines, net 318 fewer); the
  checking itself is delegated to the reference
  compiler, one invocation per module through a
  scratch wrapper importing the module plus a dummy
  main, preserving the old standalone
  `require_main=False` semantics (the hosted compiler
  lags typed-`fails`/`readonly` syntax and cannot
  check every stdlib module yet). Parity:
  `gen_specs.py --stdout` byte-reproduces the committed
  `specs/stdlib.md` (191 functions, 38 modules, 4
  invariant structs), `--check` reports up to date,
  and `check_stdlib.py` reports `743/743 passed`;
  synthetic counts/clauses/drift/failure shapes are
  pinned in `tests/test_tools_qasida_v1.py` plus
  `tests/tools_parity.fg` Qasida-side, and
  `tests/test_specs_v1.py` now drives the CLI.
  Limits: extraction is a whitespace-normalised
  textual scan (formatter-canonical sources render
  byte-identically; unformatted clause spacing can
  differ, and an invalid stdlib file reports
  `unknown` inferred levels instead of crashing
  gen_specs); one compiler process per module makes
  both tools slower than the in-process originals;
  check failure messages are the first diagnostics
  message. New `--stdlib-dir`/`--specs-path`
  overrides exist for tests; defaults unchanged.
- needs/provide v1: `fn load(p: str) -> str needs { fs }`
  declares a service (kinds: fs, clock, stdio); callers
  either declare the same `needs` (propagation, with a
  named error otherwise) or supply a provider lexically
  with `provide { fs: memfs } { ... }`. The function is
  monomorphised per provider assignment (static dispatch,
  no vtables) over a hidden `mut [Provider]` box
  parameter, so writes inside a provide block are visible
  in the provider value afterwards; `main` without a
  provide block gets the real providers. Service
  operations are fs_read/fs_write/fs_exists, clock_now/
  clock_advance, and stdio_print. Real providers call the
  real builtins, so capability inference sees
  file/clock/console through them; the fakes touch
  nothing, making `capabilities none` plus
  `provide { fs: memfs }` a compile-time proof that no
  real IO is reachable. Service handles cannot escape
  (return/store/capture/spawn/defer are checker errors).
  `needs`/`provide` are contextual keywords. Providers
  and mut writers live in stdlib `provide.fg` (RealFs,
  RealClock, RealStdio, memfs_write_mut,
  pvclock_advance_mut, pvstdio_print_mut); env has no
  real provider yet. Both compilers desugar identically.
  Regression: `tests/test_needs_provide_v1.py`.
- Six `tools/` scripts are now implemented in Qasida
  (`forge_lang/tools_qasida/gen_font.fg`,
  `simulate_cuda.fg`, `complexity_ratchet.fg`,
  `rebase_soc2.fg`, `make_static_registry.fg`,
  `read_coredump.fg`, shipped as package data), built
  and cached via the shared bootstrap launcher:
  glyph emission, the CUDA kernel simulation (no numpy
  anymore), the complexity ratchet (ruff resolution,
  output parsing, baseline, verdict), SOC2 literal
  rebasing, static-registry building (sha256 +
  manifest), and the QCD1 core-dump reader. The
  `tools/*.py` files shrink 618 to 227 lines total:
  thin launchers (the named Python exception) forwarding
  argv (plus root/env/scratch for the ratchet); net 391
  fewer Python lines. Entry points and outputs are
  unchanged, including CI. Parity:
  `tests/test_tools_qasida_v1.py` (32/32) pins the exact
  pre-migration bytes (gen_font by sha256, simulate_cuda
  demo text, rebase/coredump/static-registry outputs,
  complexity ratchet against a fake ruff) plus
  `tests/tools_parity.fg` Qasida-side; existing gates
  (`test_pkg_remote_v1`, `test_systems_batch_y_v1`,
  `test_library_day_20261222`, run_tests simulate_cuda
  needles) pass unchanged. Limits: traceback error
  paths become one-line stderr + exit 1 (coredump keeps
  the `ValueError:` message text); float rendering is
  16 significant digits (exact for the demo, not a
  general shortest-repr); static-registry tree removal
  is POSIX `rm -rf` (pkg precedent). See
  `docs/TOOLS_QASIDA_MIGRATION.md`.

- User-program tests (`qasida test <file.fg>`) are now
  implemented in Qasida
  (`forge_lang/tools_qasida/user_tests.fg`, shipped as
  package data): test_*/prop_* discovery and signature
  validation, harness generation (user main renamed, local
  imports absolutised), safe-mode harness compile, per-test
  process runs with timeouts, property shrink reporting,
  replay tokens, the content fingerprint, the selective
  pass-cache decision, and text/JSON reporting live in the
  Qasida program, built and cached via the shared bootstrap
  launcher. `forge_lang/user_tests.py` shrinks 403 to 89
  lines: a thin launcher (the named Python exception, no
  user-test logic) forwarding path/root/cwd/stdlib/tmp/
  Python/options; net 314 fewer Python lines. The cache file
  stays owned by the selective tool (also Qasida): load/save,
  default path, and the core fingerprint are read through
  its launcher entry points. Parity:
  `tests/test_user_test_cmd_v1.py` passes unchanged, and
  `tests/test_user_tests_qasida_v1.py` (17/17) plus
  `tests/user_tests_parity.fg` pin discovery shapes and
  rejections, local-import absolutisation, fingerprint
  invalidation on imported-file edits, timeout, and
  replay/range errors. Fingerprint composition bumps to
  version 2 (normalised absolute import paths, this tool's
  own bytes included; v1 entries simply do not match and
  rerun). Limits: discovery is a lexical top-level scan, so
  a syntactically invalid file can `--list` and then fail at
  harness compile with the compiler's real error; per-test
  timeout uses the external `timeout` command (a test
  exiting 124 itself is reported as a timeout, still a
  failure, never cached).

- Selective test running is now implemented in Qasida
  (`forge_lang/tools_qasida/selective.fg`, shipped as package
  data): discovery, dependency extraction, the core-import
  closure, SHA-256 fingerprints, the pass-cache JSON format,
  changed-path force-all rules, fnmatch patterns, plan
  formatting/JSON, and running the plan with per-test timeouts
  live in the Qasida program, built and cached via the shared
  bootstrap launcher. `forge_lang/selective_tests.py` shrinks
  609 to 101 lines: a thin launcher (the named Python
  exception, no selective logic) forwarding root/patterns/
  changed/list/json/cache/timeout plus environment values
  Qasida cannot read itself; net 508 fewer Python lines.
  Parity: selection is a superset-or-equal of the previous
  Python implementation for representative changed paths
  (core, stdlib, tooling, test-only, unknown, CI, runtime,
  example; oracle captured first, pinned in
  `tests/test_selective_qasida_v1.py` plus
  `tests/selective_parity.fg`), and
  `tests/test_selective_tests_v1.py` passes unchanged (26/26).
  Extraction is a conservative superset of the old AST walk
  (raw-text dotted/import scan including `from forge_lang
  import x` and relative imports, string literals with
  `os.path.join` reconstruction, path-like tokens, embedded
  `import "x.fg"` expansion, glob scopes; `invokes_core`
  always true), so it may run more tests, never fewer.
  Fingerprint composition and the pass cache bump to version
  2 (version 1 entries simply do not match and rerun; unknown
  cache roots/fields are preserved), and `CORE_FILES` now
  lists the launcher and `selective.fg`. Limits: each launcher
  API call spawns the cached binary; per-test timeout uses the
  external `timeout` command (a test exiting 124 itself is
  reported as a timeout, still a failure, never cached).

- Hardware slice: `fill(n, v)` builds a `[int]`/`[float]`/`[bool]`
  in one allocation, `reserve(xs, n)` pre-sizes array capacity
  without changing length (scalar and `[str]` arrays in v1), and
  `char_at(s, i)` returns the byte at `i` as an `int` with zero
  allocation (bounds-trapped in safe mode like `s[i]`). Owned
  strings now carry a hidden length/capacity header before their
  bytes: `len(s)` is O(1) for owned values and `s = s + piece`
  append loops grow geometrically instead of rescanning and
  exact-reallocating per iteration. Zero-on-free is retained and
  now wipes the full capacity. Foreign strings (literals, extern
  results) keep the previous `strlen` paths. Regression:
  `tests/test_hw_string_fill_v1.py`.
- `qasida guide` is now implemented in Qasida
  (`forge_lang/tools_qasida/guide.fg`, shipped as package data):
  the one-screen guide text (exactly 70 lines) and the live
  stdlib module count (`readdir` over `forge_lang/stdlib/`,
  missing dir counts 0, as before) live in the Qasida program,
  with byte-exact output parity against the previous Python
  implementation. `forge_lang/guide.py` shrinks 96 to 29 lines:
  a thin launcher (the named Python exception, no guide text or
  logic) that builds/caches the program via the shared
  bootstrap launcher and returns its stdout; net 67 fewer
  Python lines. Dispatch and the CLI are unchanged. Parity:
  `tests/test_guide_qasida_v1.py` (exact-bytes hash with the
  count normalised, needles, live count, dispatch equality)
  plus `tests/guide_parity.fg` (Qasida-side) pass, and
  `tests/test_blood_steals_v1.py` passes unchanged.

- Typed `fails { Variant, ... }` clauses on functions returning
  `Result<T, E>` (E an enum): the declared set must cover the
  checker's inferred error set, so a new failure in a leaf flags
  every transitive caller that declared a narrower set; the error
  names the undeclared variant and the witness caller chain.
  Clause order is pinned (requires, ensures, effect, capabilities,
  needs, fails, assurance); `fails` is contextual, not a keyword, and is
  erased at runtime. Both compilers check it identically.
  Stdlib: `IoError` (alias over `ErrCode`) and `read_file_io`,
  which declares exactly the variants it maps from errno, so a
  caller can declare `fails { NotFound }` after handling the rest;
  `read_file` is unchanged. Regression:
  `tests/test_fails_traps_v1.py`.
- Trap locations: division by zero, integer overflow,
  `parse_int`/`parse_float` failures, and out-of-bounds indexing
  (array and string, read and write, including hoisted loopproof
  guards) now print `at <file>:<line>`; bounds traps also print
  `(index <i>, len <n>)`. Safe traps still exit 1. Both compilers
  emit identical messages (basename only, for byte-identical C).
- Shared bootstrap launcher: the duplicated build/cache logic
  in the `qasida lint` and `qasida daemon` Python launchers now
  lives once in `forge_lang/bootstrap_launcher.py` (the named
  Python exception, no tool logic); `lint.py` shrinks 103 to 40
  lines and `daemon.py` 121 to 46, net 60 fewer Python lines.
  Behaviour is unchanged (same content-keyed cache names, hosted
  compiler when present, Python compiler as bootstrap), and
  future Qasida tools reuse the helper instead of duplicating
  it. Selective-test migration design recorded in
  `docs/SELECTIVE_QASIDA_MIGRATION.md`.

- `qasida daemon` is now implemented in Qasida
  (`forge_lang/tools_qasida/daemon.fg`, shipped as package
  data): the JSON-lines protocol (ready/check/ping/shutdown,
  bad-JSON survival), request validation, the in-memory LRU
  cache with content-key invalidation (file + transitive
  imports + flags + compiler version), hit/miss accounting,
  and response shaping all live in the Qasida program, with
  exact protocol/diagnostics parity against the previous
  implementation. `forge_lang/daemon.py` shrinks to a thin
  launcher that builds/caches the program (hosted compiler
  when present, Python compiler as bootstrap) and forwards
  stdin/stdout; dispatch still routes `daemon` to that
  launcher. On an in-memory miss the check itself delegates
  to one `check --incremental --error-format json` invocation
  (exact diagnostics payload, on-disk cache consulted, its
  cache_hit reported through); warm hits spawn nothing. The
  in-memory key digest is a documented equivalent (dual
  32-bit FNV-1a/djb2 over the same bytes, not the disk
  cache's SHA-256) and is private to the daemon process.
  Limits: responses are written via `/dev/stdout` (println
  is stdio-buffered and would deadlock a line protocol), so
  the daemon needs a POSIX stdout that is a pipe or terminal
  (redirecting stdout straight to a regular file truncates
  it per response; pipe through `cat` instead); a blank request line
  is indistinguishable from EOF through `read_line` and ends
  the session; a failed cold check returns an exit_code 2
  error response and the daemon keeps serving. First run
  builds the daemon program and caches it under
  `~/.cache/qasida` (override with `QASIDA_CACHE_DIR`).
  Regression: `tests/test_daemon_qasida_v1.py` +
  `tests/daemon_parity.fg` (existing
  `tests/test_daemon_check_v1.py` unchanged).

- `qasida lint` is now implemented in Qasida
  (`forge_lang/tools_qasida/lint.fg`, shipped as package data):
  rules W001-W006, `[lint] allow` config, `--fix` safe edits,
  human/JSON output, and exit codes all live in the Qasida
  program, with exact finding parity (code, message, position,
  hint, suggested edits) against the previous implementation on
  the seeded/clean regression battery. `forge_lang/lint.py`
  shrinks to a thin launcher that builds/caches the program
  (hosted compiler when present, Python compiler as bootstrap)
  and forwards argv; dispatch still routes `lint` to that
  launcher. Limits: the Qasida implementation is a token scanner
  mirroring the rule semantics, not a full parser, so a syntax
  error beyond unbalanced delimiters or an unterminated
  string/comment may lint instead of reporting the parse error,
  and destructuring `let` patterns are not tracked as bindings.
  First run builds the lint program and caches it under
  `~/.cache/qasida` (override with `QASIDA_CACHE_DIR`).
  Regression: `tests/test_lint_qasida_v1.py` +
  `tests/lint_parity.fg`.

- Real shared-state concurrency for spawned workers (previously
  `spawn`/`scope` joined real threads but workers could share
  nothing; the atomic/mutex/channel stdlib modules were
  single-threaded models). New builtins, both compilers:
  `atomic_new/load/store/fetch_add/cas/free` — a cache-line-padded
  seq-cst atomic int cell behind an int handle, so it can be
  passed as a spawned worker's single int argument;
  `chan_new(cap)/chan_send/chan_recv` — a bounded blocking int
  channel (mutex + condition variables), plus `chan_try_send`,
  `chan_try_recv` (`[value]` or `[]`), `chan_close` (blocked
  senders wake with `false`, receivers drain), `chan_len`,
  `chan_free`; and a deterministic gate for replayable
  interleavings: `det_gate_begin(seed, parties)`, bracket each
  chunk with `det_yield(id)` ... `det_yield(id)` (seeded
  splitmix64 order per round, one chunk at a time),
  `det_gate_end()`. Handles are tagged registry indices: a
  freed or wrong-kind handle traps instead of dereferencing
  freed memory; free only after the spawning scope joins.
  Freestanding/WASM/big32 reject the new builtins by name.
  `structured.fg` gains `sc_det_schedule(seed, steps)`, the
  pure seeded interleaving harness. Regression:
  `tests/test_concurrency_atomic_channel_v1.py` (shared counter
  exact over 20 runs, channel producer/consumer exact sequence,
  close/drain semantics, deterministic-gate replay identical
  across runs, rejections, ASan/TSan probe where available).


- Typed JSON front door: `json.fg` now imports the real
  `json2.fg` parser and exposes `json_get_str` /
  `json_get_num` / `json_get_int` / `json_get_bool` plus
  `*_path` variants for nested objects, all returning
  `Result<T, str>` with named errors for a missing key
  (`json: missing key 'age'`) or a wrong-typed value
  (`json: key 'age' is string, not number`) instead of a
  silent empty string or zero. `json_get_int` rejects
  fractions and magnitudes beyond exact float integers.
  The legacy stringly `json_get` is deprecated in place
  (string values only, `""` for missing or non-string)
  and kept for existing callers; `examples/json_demo.fg`,
  the tour, and `qasida guide` now show the typed path.
  Limit: malformed JSON still fails inside the json2
  parser with its own message rather than returning an
  error Result (no panic-catching surface in the stdlib
  yet). Regression: `tests/test_json_typed_v1.py`.
- `http_server.fg`: `http_serve_n` now checks the
  `http_close` result (returns -1 if closing the listener
  ever reports failure; the current runtime close always
  succeeds), so building a program that uses it no longer
  leaks a C unused-variable warning for the discarded
  close result.
- Derive Json round-trip: `sg_derive_from_json_text` in
  `srcgen.fg` generates `Name_default` and a typed
  `Name_from_json(text) -> Result<Name, str>` that rejects
  missing, unknown, duplicate and wrong-typed fields with an
  error naming the struct and field; nested struct fields
  decode through the nested type's own `from_json` and
  `[int]`/`[float]`/`[str]`/`[bool]` fields element by
  element, so `Name_from_json(Name_to_json(v))` round-trips
  (encode now covers nested/array fields too, as do the
  generated Eq/Debug). Emit `sg_derive_helper_text` once plus
  `sg_derive_struct_text` per struct for several structs;
  `sg_derive_all_text` bundles both for one. CLI derive gains
  unique-first-letter short flags (`-x` for `--x`, shown in
  `Name_cli_help`) and `Name_try_from_cli`, which rejects
  unknown flags, missing values and wrong-typed values by
  name instead of silently skipping/defaulting them;
  `Name_from_cli` now `fail()`s with that error. Limits: no
  `@derive` attribute syntax yet (expansion is emitting the
  generated text), arrays of structs and nested arrays are
  unsupported, CLI flags cover primitive fields only, JSON
  string escapes are the json2.fg set (no `\u`). Regression:
  `tests/test_derive_from_json_v1.py`.



- `qasida daemon`: persistent JSON-lines check server over
  stdin/stdout (`{"method":"check","file":"prog.fg"}` ->
  diagnostics, `exit_code`, `cache_hit`, `elapsed_ms`; plus
  `ping`/`shutdown` and a startup `ready` line). A one-shot
  `check --incremental` pays Python/compiler startup even on a
  cache hit; the daemon pays it once and answers warm checks
  from an in-memory layer over the existing content-hash
  diagnostics cache (file + transitive imports + flags +
  diagnostics/compiler version), so edits, import edits, and
  compiler upgrades invalidate exactly as the disk cache does.
  Diagnostics and exit codes are identical to
  `check --incremental --error-format json`; measured warm
  median 0.9 ms vs 899 ms one-shot, interleaved under load.
  Limits: file-based checks only (no unsaved-buffer source),
  incremental-check semantics (no codegen pass), one request
  at a time. Regression: `tests/test_daemon_check_v1.py`.

- Typed JSON front door: `json.fg` now imports the real
  `json2.fg` parser and exposes `json_get_str` /
  `json_get_num` / `json_get_int` / `json_get_bool` plus
  `*_path` variants for nested objects, all returning
  `Result<T, str>` with named errors for a missing key
  (`json: missing key 'age'`) or a wrong-typed value
  (`json: key 'age' is string, not number`) instead of a
  silent empty string or zero. `json_get_int` rejects
  fractions and magnitudes beyond exact float integers.
  The legacy stringly `json_get` is deprecated in place
  (string values only, `""` for missing or non-string)
  and kept for existing callers; `examples/json_demo.fg`,
  the tour, and `qasida guide` now show the typed path.
  Limit: malformed JSON still fails inside the json2
  parser with its own message rather than returning an
  error Result (no panic-catching surface in the stdlib
  yet). Regression: `tests/test_json_typed_v1.py`.
- `http_server.fg`: `http_serve_n` now checks the
  `http_close` result (returns -1 if closing the listener
  ever reports failure; the current runtime close always
  succeeds), so building a program that uses it no longer
  leaks a C unused-variable warning for the discarded
  close result.
- Derive Json round-trip: `sg_derive_from_json_text` in
  `srcgen.fg` generates `Name_default` and a typed
  `Name_from_json(text) -> Result<Name, str>` that rejects
  missing, unknown, duplicate and wrong-typed fields with an
  error naming the struct and field; nested struct fields
  decode through the nested type's own `from_json` and
  `[int]`/`[float]`/`[str]`/`[bool]` fields element by
  element, so `Name_from_json(Name_to_json(v))` round-trips
  (encode now covers nested/array fields too, as do the
  generated Eq/Debug). Emit `sg_derive_helper_text` once plus
  `sg_derive_struct_text` per struct for several structs;
  `sg_derive_all_text` bundles both for one. CLI derive gains
  unique-first-letter short flags (`-x` for `--x`, shown in
  `Name_cli_help`) and `Name_try_from_cli`, which rejects
  unknown flags, missing values and wrong-typed values by
  name instead of silently skipping/defaulting them;
  `Name_from_cli` now `fail()`s with that error. Limits: no
  `@derive` attribute syntax yet (expansion is emitting the
  generated text), arrays of structs and nested arrays are
  unsupported, CLI flags cover primitive fields only, JSON
  string escapes are the json2.fg set (no `\u`). Regression:
  `tests/test_derive_from_json_v1.py`.


- `qasida lint <file>... [--json] [--fix] [--allow CODE] [--lib]`:
  opt-in ergonomics lints reusing the diagnostics warning engine
  (W001 unused variable, W002 unused function -- suppressed for
  library files without `main` or with `--lib`, so imported/stdlib
  files do not flood) plus four new rules: W003 unused import,
  W004 silently discarded Result/bool return value, W005
  shadowing an outer binding, W006 `let mut` never written.
  Every finding carries a hint; `--json` emits
  `{ok, files, finding_count, fixed_count, findings}` with the
  standard diagnostic dict shape; exit 1 on findings. `--fix`
  applies only safe edits (unused-variable `_` rename,
  unused-import removal) and re-lints. Rules can be allowed per
  run (`--allow W005`) or per project (`[lint] allow = "W005"`
  in forge.toml). `qasida explain` covers W003-W006; dispatch
  routes `lint` to Python (hosted deferred). Python-only in v1;
  unused-import detection resolves the imported file and stays
  silent when it cannot. Regression: `tests/test_lint_v1.py`.
- `qasida pkg init [name] [--lib]` now also writes `AGENTS.md`
  (build/test/lint commands and language rules for agents), a
  `tests/test_main.fg` assertion skeleton, a fuller README stub,
  and a `[lint]` section in forge.toml. `--lib` creates
  `src/lib.fg` instead of `src/main.fg`. Init never overwrites:
  if any file it would write already exists (previously a stray
  `src/main.fg` without forge.toml was silently clobbered),
  nothing is written and the conflicts are listed.
- User-program tests: `qasida test <file.fg>` discovers
  `test_*` functions (`-> bool`, `-> int` with 0 passing, or
  void with asserts; each runs in its own process so an abort
  does not stop the rest) and `prop_*` properties
  (`fn prop_x(x: int) -> bool`, or two int arguments) in a user
  program and runs them, integrating the existing pieces:
  propcheck_run.fg seeded trials (`--seed/--trials/--lo/--hi`,
  defaults 17/200/0/1000) with automatic shrinking of a failing
  property to a minimal case, a replay token on failure
  (`qasida test <file.fg> --replay <token>` reproduces it;
  `qasida replay <token>` regenerates the case list), the
  selective pass cache (an unchanged all-pass file is not
  recompiled or rerun; `--no-cache` bypasses, any edit or
  parameter change invalidates), `--list`, and `--json` output.
  The program's `main` is not run. V1 limits: int properties
  only, shrinking assumes a threshold-like property (the shrunk
  case always still fails), pair properties shrink by decrement
  and get no replay token, and only all-pass runs are cached.
  Regression: `tests/test_user_test_cmd_v1.py`.

- Diagnostics: every error code now carries a concrete hint
  (per-code default table in `forge_lang/errors.py`; an explicit
  site hint or a fix phrase in the message wins), and immutable
  reassign / readonly write-through classify as E303/E402
  instead of the generic E301. Plain Python-path `qasida check`
  renders friendly diagnostics (code, location, snippet, caret,
  hint) for every error site -- a rename refactor reports all
  stale sites; `--minimize` keeps the collapsed primary set.
  `--error-format json` keeps its schema with `hint` always
  populated and machine-applicable `suggested_edits` for
  did-you-mean renames, unused variables, immutable `let mut`,
  and readonly `mut` parameters (ambiguous cases get a hint
  only, never an edit). `--apply-fixes` (alias of `--fix`)
  applies only unambiguous edits, reports the count, and
  re-checks. `qasida explain` now covers every code including
  E801/W001/W002 and routes to Python in dispatch. Hosted
  divergence, honestly: the hosted plain-`check` fast path
  still prints its one-line error (speed path untouched);
  rich diagnostics are Python-path, reached via
  `--error-format json`, `--apply-fixes`, `--warnings`, or
  `--python check`. Regression:
  `tests/test_diagnostics_hints_v1.py`.

- Selective test running: `qasida test --selective` skips
  standalone tests with an unchanged cached pass (content
  fingerprint over the test, its statically resolved
  dependencies, and the core compiler for tests that invoke
  it); `--changed PATH` (repeatable) runs only tests affected
  by those paths, with core, CI, packaging, or unknown paths
  selecting every test. `--list` prints the run/skip plan
  without executing, `--json` makes it machine-readable, and
  positional patterns filter test names. Plain `qasida test`
  still runs the full suite. V1 limits: dependency extraction
  is static and conservative, the first cache-mode run runs
  everything uncached, and a core compiler change reruns
  every compiler-invoking test. Regression:
  `tests/test_selective_tests_v1.py`.
- Explicit `mut` parameters: a plain array parameter now binds
  as a readonly view inside the callee in both compilers;
  write-through must be declared `fn poke(mut xs: [int])`.
  Alias, `push`, nested-element, return, annotated-alias and
  struct-field-store routes cannot launder a readonly
  parameter back to mutable, and a readonly view cannot be
  passed to a `mut` parameter. New stdlib `copy.fg`
  (`copy_arr`) for the copy-then-change pattern; stdlib,
  examples and the self-hosting compiler migrated (copy at
  escape/append sites, `mut` for deliberate out-parameters
  and shared ownership). Struct fields remain shallow.
  Regression: `tests/test_mut_params_v1.py`. This is a
  breaking change for programs that mutated array parameters
  without declaring it.

## 3.0.1 — 2026-12-28

Patch release. Fixes defects found by the external validation
kit and an independent review of the published 3.0.0 install;
no language-surface changes.

- Hosted compiler stack: the installed `qasida` entry point now
  shares the repo shim's `RLIMIT_STACK` raise
  (`forge_lang/dispatch.py`), fixing segfaults (exit 139) on
  nested-loop programs such as bubble sort, a sieve, and
  computed-index assignment. Regression:
  `tests/test_hosted_stack_launcher_v1.py`.
- Untrusted gate: `qasida check --untrusted` taint now tracks
  through shared arrays — callee mutation of a caller's array,
  aliasing (`ys = xs`), and `push`/`insert`/`extend`/`append`
  taint the receiver. The three reviewer bypass routes are
  regression tests; 33/33 injection routes blocked in the test
  suite, 7/7 legitimate flows pass. The earlier "0 reach a
  sink" wording was stronger than the evidence and is scoped
  to the test suite.
- OpenSSL is linked only when a program calls `http_get`;
  hello world on a fresh Ubuntu needs only Python and a C
  compiler. Missing headers fall back to a readable runtime
  https failure. Proven by a clean-container CI job
  (`clean-hello`) and `tests/test_openssl_conditional_v1.py`.
- Deep recursion fails readably: `qasida: runtime error: stack
  overflow (recursion too deep)`, exit 1, instead of a silent
  segfault (`tests/test_deep_recursion_v1.py`).
- Tests no longer hardcode local paths
  (`~/workspace/...` removed from 47 test files; external
  big32/MOON-OS paths via `BIG32_TOOLS_DIR` /
  `MOON_OS_KERNEL_FG` environment overrides).
- External validation kit in `validation/` updated to pin
  `qasida==3.0.1`; known limitations, including the open
  immutable-by-default container leak, are documented in
  `validation/LIMITATIONS.md`.

## 3.0.0 — 2026-12-27

Qasida 3.0.0 closes the Top-500 catalogue: **HAVE 500/500,
PARTIAL 0, GAP 0** (completed 26 Dec 2026). Since 2.4.0
(27 Nov 2026) this release adds, in both compilers unless
noted: overloading by arity and type, extension methods,
operator overloading, trait default methods, struct
embedding, async/await and for-await over generators with
an async runtime, and the macros/modules/const batch
(mixins, first-class modules, anonymous structs, const
functions, macros, compile-time execution, hygienic and
procedural macros, type-level numbers, user-defined
syntax, staged compilation). It also adds the
checked-promise layer — contracts, invariants, effect and
capability effects, assurance levels, counterexample
errors — and the agent-safety tooling (capability diff,
`Untrusted<T>` endorsement gate, JSON diagnostics, MCP
server, sandbox), plus daily-ten library and OS-track
batches throughout December. Each slice landed to the
standing bar: own test ALL PASS under both compilers,
bootstrap 7/7 byte-identical, formatter idempotent,
ASan clean where applicable.

Honest v1 limits in this release: JNI/Go/Win32/ObjC
interop is compile-checked only (running it needs those
toolchains); CUDA is simulate-only in this tree (the
hardware gate runs on Kaggle); the GC is an explicit-graph
cycle collector, not a full tracing collector;
user-defined syntax is statement-position only; WASM
component support is encoding only. Qasida remains
production-oriented, not a finished Rust/Go/Mojo rival,
and has no users/ecosystem to speak of yet.

Detailed entries follow, newest first.

- Macros/modules/const batch M, Top-500 #112/#113/#118/
  #120/#461/#462/#470/#471/#473/#479/#480 (26 Dec 2026,
  both compilers): mixins, first-class modules, anonymous
  structs, const functions, macros, compile-time execution,
  hygienic and procedural macros, type-level numbers,
  user-defined syntax, staged compilation — one token-level
  expansion layer desugaring to core Qasida in both
  compilers. Proof tests/test_macros_modules_const_v1.py
  92/92 ALL PASS. Top-500 complete: HAVE 500/500.

- Async batch A, Top-500 #261/#267/#269/#270/#274/#276/
  #277/#278/#280 (26 Dec 2026, both compilers): async/await
  and for-await syntax desugaring over generators, asyncrt
  runtime (cancellation, green threads, async iterators,
  non-blocking I/O, epoll-create + readiness multiplexing,
  self-signal handling, async HTTP handlers). Proof
  tests/test_async_batch_v1.py 66/66 ALL PASS.

- Struct embedding, Top-500 #111 (25 Dec 2026, both
  compilers; Jayant ordered all-A): `embed User;` inside a
  struct body stores the embedded value as a field named
  by its type, so the literal is
  `Admin { User: User { ... }, level: 1 }` (no flattened
  form) and the explicit path `a.User.name` always works.
  Fields and methods are promoted transitively at check
  time (name resolution only: layout, ownership, move/drop
  and freeing are exactly a named field's), including
  #108 extension methods, #109 operator methods and #110
  trait defaults on the embedded struct. An outer
  declaration wins over a promoted one, and a shallower
  embed wins over a deeper one; two embedded structs
  promoting the same name with no outer declaration is a
  checker ambiguity error naming both embedded types,
  never a silent pick, and the explicit path still
  resolves it. Embedding does not confer the embedded
  struct's trait impls in v1: promoted methods are
  callable directly, but `opaque` conformance needs an
  explicit delegating impl. Named non-generic structs
  only: primitives, `str`, arrays, generic structs,
  enums, traits, newtypes and aliases are named checker
  errors, and embedding cycles are rejected. big32/WASM
  keep their existing named struct rejections. Own test
  `tests/test_struct_embedding_v1.py` 75/75 both
  compilers; demo `examples/struct_embedding_demo.fg`.
  HAVE 433/500.

- Trait default methods, Top-500 #110 (25 Dec 2026, both
  compilers; Jayant ordered all-A): a trait method with a
  body is a default — `fn label(self) -> str { return
  self.name(); }` beside signature-only required methods
  (the receiver-less required form stays; a required
  method may also write bare `self`). An impl method with
  the exact signature overrides the default; absence uses
  the default, and a mismatched signature is a checker
  error, not an overload. Defaults may call sibling trait
  methods (required or default, chained and recursive)
  and ordinary functions. Lowering is compile-time
  specialisation only, no vtable change: each
  non-overriding impl gets the default as its ordinary
  `Struct__method`, so static dispatch, opaque dispatch
  and #108/#109 resolution see a real method. An inherent
  method wins over a default; two traits defaulting the
  same method for one struct with no override is a
  checker ambiguity error naming both traits, never a
  silent pick. Structs only in v1; no generic traits,
  bounds, associated types/consts in this slice, and a
  default `drop` is a named rejection. big32/WASM keep
  their named method-call rejections. Own test
  `tests/test_trait_defaults_v1.py` 43/43 both compilers;
  demo `examples/trait_defaults_demo.fg`. HAVE 432/500.

- Operator overloading, Top-500 #109 (23 Dec 2026, both
  compilers; Jayant ordered all-A): named methods inside
  `impl`, no new syntax — `a + b` desugars to `a.add(b)`.
  Mapping: `+` add, `-` sub, `*` mul, `/` div, `%` rem,
  unary `-` neg, `==` eq (must return `bool`; `!=` is not
  eq), ordering `< <= > >=` only through one `cmp`
  returning `int`. Structs only (own or #108 extension
  impl with import visibility); built-in scalar/`str`/
  array meanings cannot be redefined, and
  opaque/enum/union/tuple/array receivers are named v1
  rejections. Exact match on (left type, operator, right
  type), so `vec + vec` and `vec + int` coexist;
  ambiguity errors naming both, no implicit conversions,
  no automatic commuted form. Compound assignment
  desugars (`a += b` is `a = a + b`, likewise
  `-= *= /= %=`); `&&`/`||` are never overloadable.
  Mangling reuses the method/extension schemes (lone real
  `Struct__add`, overloaded group and extensions
  `__qasida_ext__...`). big32/WASM keep their named
  method-call rejections. Own test
  `tests/test_operator_overload_v1.py` 50/50 both
  compilers; demo `examples/operator_overload_demo.fg`.
  HAVE 431/500.

- Extension methods, Top-500 #108 (22 Dec 2026, both
  compilers; Jayant ordered all-A): `impl <type> { ... }`
  reuses impl syntax with no new keyword —
  `impl str { fn shout(self) -> str { ... } }`, and
  `impl Point { ... }` in a file not defining Point is an
  extension impl. Extendable: structs from any file,
  `str`, arrays (`[T]` or concrete), generic structs
  (`impl Box<T>`), and `int`/`float`/`bool`;
  opaque/enum/union/tuple receivers are named checker
  errors and an extension cannot make a type implement a
  trait. The receiver is an ordinary first parameter
  named `self` (bare or typed); no `mut self`. A real
  method always wins (duplicating its name+signature is
  an impl-site error; two same-identity extensions error
  naming both files; same-name different-signature
  coexists under #107 exact-match, ambiguity errors).
  An extension is visible only where its defining file
  is directly imported. Generic receivers and overloads
  participate; mangling `__qasida_ext__...` with the
  marker reserved and `__inst__` generic instantiations
  cannot collide with method or overload mangling.
  big32/WASM keep their named method-call rejections.
  Named v1 limits: no extension properties, no
  opaque/enum/union/tuple extension, no `mut self`, no
  trait-conformance-by-extension, no visibility
  modifiers. Own test `tests/test_extension_v1.py` 48/48
  both compilers; demo `examples/extension_demo.fg`.
  HAVE 430/500.

- Overloading by arity and type, Top-500 #107 (22 Dec 2026,
  both compilers; Jayant delegated the design pick, all-A):
  top-level functions may share a name when arity and/or
  parameter types differ. Matching is exact after defaults
  (#104), named arguments (#105) and variadic packing
  (#106) are resolved per candidate; zero matches and
  two-or-more matches are checker errors listing every
  candidate signature — no specificity ranking, never a
  silent first pick. Ambiguity through existing coercions
  (int-literal adaptation, defaults/variadic overlap,
  readonly view, union wrap, never) is an error. Return
  type is not part of identity. Generic overloads
  participate; mangling `__qasida_ovl__...` with the
  marker reserved in fn/struct names and `__inst__`
  generic instantiations cannot collide with generic or
  method mangling. Methods, lambdas/nested fns, externs,
  trait methods, builtins, a second `main` and fn-type
  values keep their existing duplicate/named errors;
  contracts on an overload member and abstract-arg
  overload calls inside a generic template are named v1
  limits. Own test `tests/test_overload_v1.py` 38/38 both
  compilers; demo `examples/overload_demo.fg`. HAVE
  429/500.

- Library-track day (22 Dec 2026, 10 items; HAVE stays 428/500):
  (1) CI-red fix: print/println emit ONE printf with a combined
  format in both compilers (per-arg printf let spawned threads
  interleave mid-line — the dad09b8 scope_demo failure; landed
  51bb0cc4, CI green). (2) tuple_c_name triple definition
  deduped to the single .tuples import. (3) loopproof
  swallowed-exception audit: incremental proof scans and the
  per-function analysis snapshot/roll back on exception, so
  proof failure always keeps the runtime check (a mid-scan
  failure could previously keep partial elisions, and
  covered.add precedes its guard append). (4) subprocess
  PLW1510 x18 audited: returncode was already inspected at
  every site; now explicit check=False. (5) zip B905 x29:
  strict=True x18 where lengths are pre-checked/invariant,
  strict=False x11 where truncation is intentional (defaults/
  variadic/best-effort inference). (6) Unused imports F401 x5
  removed. (7) B023 closure loop-var binds x3. (8) forge_join
  O(n^2) strcat -> cursor+memcpy. (9) CI tools job
  (non-blocking Ruff real-bug rules + Bandit + Semgrep) and a
  complexity ratchet (tools/complexity_ratchet.py + baseline:
  fail only on growth past baseline or a new function over
  complexity 20). (10) B904 raise-from x7 (`from None` on
  user-facing ForgeErrors). Own tests test_atomic_print_v1.py
  + test_library_day_20261222.py; bootstrap 7/7. #107
  overloading untouched (design pick pending).

- Counterexample errors (21 Dec 2026, both compilers):
  when a clause is not proved where proof is required
  (assurance `proved` requires/ensures residue) or is
  provably false as written (default argument violating
  `requires`), the checker error shows concrete values
  where the interval prover can construct them, from its
  facts only (no SMT solver): a certain
  `counterexample: i = 5, len(xs) = 2` (every atom
  exact-known, clause false on those values), a labelled
  `possible counterexample: x = 10 (consistent with the
  known facts; the prover cannot rule it out)` (consistent
  with intervals/difference constraints/disequalities/bool
  facts, may not be reachable), or the honest
  `no counterexample found; not proved` (bounded search:
  <= 6 atoms, <= 50000 assignments, magnitudes <= 10^9;
  float/string clauses widen to it). Values are never
  fabricated — a shown assignment is evaluated against
  the clause first. Runtime contract/invariant blame now
  carries the clause atoms' actual values
  (`[i = 5, len(xs) = 3]`): ints/bools/floats in full,
  arrays as `len(...)` only (never dumped), strings as
  the first 32 chars with `...` and the total length,
  index-read atoms not shown; a fault inside the clause
  reports the same values. Fast mode strips checks and
  values together. Messages and emitted C byte-identical
  in both compilers; cache epoch step6i -> step6j.
  Demo: `examples/counterexample_demo.fg`.

- Capability effects (21 Dec 2026, both compilers): every
  function has an inferred capability set over six IO
  domains — `clock`, `console`, `file`, `machine`, `net`,
  `process` — derived from the real builtin surface (no
  `env`/`random` capability: no such builtin exists;
  `http_get`'s internal proxy-environment lookup rides
  under `net`), computed as the union over direct builtins
  and callees by the effect walker's fixpoint, recursion
  included. Unknown callee shapes (extern FFI, indirect/
  fn-value calls, `try_call`, unknown-receiver methods)
  widen to all six, never silently capability-free;
  `spawn` joins `process` plus the spawned function's
  set. A function may declare a ceiling with a
  `capabilities none` / `capabilities console, file`
  clause after any `effect` clause and before any
  `assurance` clause, or a whole file may open with
  `capabilities <set>;` holding every top-level
  non-extern function defined in that file to the set
  unless it declares its own or opts out with
  `capabilities partial` (not a set; named errors as a
  directive or without a file default; duplicate/late
  directives, unknown/duplicate capabilities and
  clause-order violations named; bare `capabilities file`
  without the semicolon keeps a placement error). A
  declared set narrower than inferred is a checker error
  naming the first missing capability and a witness chain
  (`f -> g -> read_file at 3:5`); declaring wider is
  allowed. Defaults never leak across imports (stamped at
  parse time); methods, externs, closures and generator
  functions are exempt from declarations but inferred and
  dumped. `total` implies the empty set; `never_panics`
  constrains panics, not capabilities; declared
  `unconfined` imposes no ceiling, and an inferred
  `unconfined` level from a panic source does not widen
  the set. `qasida check --dump-capabilities` prints each
  inferred set with its governing ceiling,
  byte-identically in both compilers. Erased at runtime;
  checker still enforces in fast mode; cache epoch
  step6h -> step6i. Stdlib: 3618 of 3751 counted top-level
  functions are capability-free (643/644 modules check
  standalone; `dataset.fg` has a pre-existing undefined
  `rand_next`); adoption whole-file where already true,
  no body changes, 0 opt-outs: `capabilities none;` on
  slice/bisect/operator/counter/decimal/checksum/
  binsearch/base64 (60 governed), `capabilities console;`
  on stdio, `capabilities file;` on dirs, `capabilities
  clock;` on sleep (11 files, 77 governed).
  `specs/stdlib.md` regenerated (190 entries; generator
  extended). THREAT_MODEL.md, docs/TOUR.md, SPEC_V2.md,
  README and the agent skill state what a ceiling does
  and does not guarantee (compile-time promise, not a
  sandbox; domains, not files/hosts or read-vs-write).
  Gates: own test 99 checks ALL PASS both compilers, bootstrap 7/7 byte-identical, corpus 99/99, regression 62/62, fuzz 96/96 agree, ASan program-side leak-clean both compilers (compiler-side not run, batch 1-2 timeout precedent), fmt idempotent, adjacent contracts/effects/file-effects/assurance/invariants/old-new/specs (26 checks)/agent-skill ALL PASS, full suite hosted 235/244 with exactly the 7 known pre-existing big32/read_line failures (identical fail set to the parent assurance suite) plus 2 preexec_fn spawn flakes (errclass/errtimeout) cleared 4x rerun each; zero new failures. HAVE stays 428/500.

- Assurance levels (21 Dec 2026, both compilers): a
  function may declare `assurance checked` / `contracted`
  / `proved` after any `effect` clause, or a whole file
  may open with `assurance <level>;` holding every
  top-level non-extern function defined in that file to
  the level unless it declares its own or opts out with
  `assurance partial` (not a level; named errors as a
  directive or without a file default; duplicate/late
  directives, unknown levels and clause-order violations
  named; bare `assurance proved` without the semicolon
  keeps a placement error). The levels are named for
  Qasida's actual evidence, deliberately not SPARK's
  Bronze/Silver/Gold/Platinum: `checked` is type-checking
  plus safe-mode runtime checks only (every compiling
  function qualifies — a floor, not a promise),
  `contracted` carries a `requires`/`ensures` clause with
  runtime residue allowed, and `proved` additionally
  requires a governing `total`/`never_panics` effect
  promise, zero runtime residue at counted contract sites
  with at least one counted site per clause present (no
  vacuous proof), and no uncounted call shape (`spawn`,
  `try_call`, bare fn-value reference) reaching it in this
  program. `proved` is program-relative and claims
  nothing about clause rightness, outside callers, or
  invariant residue. A declaration the evidence does not
  meet is a checker error naming the first witness
  (clause, requires residue, ensures residue, effect
  promise, uncounted shape — in that pinned order);
  declaring weaker is allowed. Defaults never leak across
  imports (stamped at parse time); methods, externs,
  closures and generator functions are exempt/undeclared.
  `qasida check --dump-assurance` prints each level with
  its source and evidence counts, byte-identically in both
  compilers. Erased at runtime; checker still enforces in
  fast mode; cache epoch step6g -> step6h. Stdlib adoption
  where already true, no body changes: `slice.fg` gains
  `assurance contracted;` whole (5 functions) and the 8
  already-contracted functions in bisect/operator/counter/
  decimal gain the clause (13 adopted, 0 opt-outs); no
  stdlib `proved` (program-relative) and no `checked`
  directive (noise). `specs/stdlib.md` regenerated (126
  entries; generator and drift test extended).
  THREAT_MODEL.md, docs/TOUR.md, SPEC_V2.md, README and
  the agent skill state what each level does and does not
  guarantee. Gates: own test 92 checks ALL PASS both
  compilers, bootstrap 7/7 byte-identical, corpus 99/99,
  regression 62/62, fuzz 96/96 agree, ASan program-side
  leak-clean both compilers (compiler-side not run, batch
  1-2 timeout precedent), fmt idempotent, full suite hosted
  234/243 with exactly the 7 known pre-existing
  big32/read_line failures plus 2 spawn flakes
  (errclass/errtimeout, preexec_fn) cleared 4x rerun each;
  zero new failures. Demo
  examples/assurance_demo.fg. HAVE stays 428/500.
- Threat model (21 Dec 2026, docs only): THREAT_MODEL.md at
  the repo root states what the contracts / invariants /
  effect-levels machinery does and does not guarantee —
  checked promises in safe mode (proved where the prover
  proves, runtime-checked with blame elsewhere), fast mode
  trusting promises, no proof assistant / dependent types /
  verified backend, no sandboxing — enumerates the trusted
  base (Python reference compiler, hosted compiler and
  exactly what bootstrap 7/7 emit identity does and does
  not prove, cc + emitted C including the fortify-off
  hosted build, runtime preamble, Step-6 cache epoch,
  stdlib + specs drift test, selective push apparatus,
  Linux-x86_64-only hosted binary with no recorded raised-
  ISA requirement and no verified portable rebuild,
  big32/WASM/CUDA named rejections and wrapping
  arithmetic), names the known holes current at 1e4c66f5
  (compiler-side ASan incomplete, hosted generic and
  cwd-relative-import gaps, INT_MIN/-1 division corner
  staying runtime-checked, invariant FFI/shared-array
  holes, snapshot-safe-only old(), methods exempt from
  file defaults and contract-free, try_call struct-return
  C failure, duplicate-name hosted fallthrough, WASM/big32
  wrapping, the 7 known suite fails by name), environment
  assumptions, how to verify claims (dump flags, specs
  drift, both compilers), and explicit non-goals (not for
  untrusted code, not security audited). Linked from
  README (Modes, Layout, Links), docs/TOUR.md Where next,
  and the agent skill's deeper references. Also fixes two
  probe-verified doc staleness items from the agent-skill
  slice: SPEC_V2.md now states push copy-on-write semantics
  beside shared-by-reference arrays, and docs/TOUR.md no
  longer claims there is no `continue`. No compiler,
  semantics, stdlib, or specs change; HAVE stays 428/500.
- File-level effect defaults (21 Dec 2026, both compilers):
  a file may open with `effect total;` (or `never_panics` /
  `unconfined`), among the imports and before the first
  declaration, holding every top-level non-extern function
  defined in that file to the level exactly as if it carried
  the clause — including `main` and generic templates —
  unless it declares its own level or opts out with
  `effect partial` (not a fourth level; a named error as a
  directive or without a file default). A default stronger
  than the inferred level is the same witness error in
  file-default words ("function 'main' falls under the file
  effect default total but its inferred effect is
  never_panics (witness: call to 'println' ...)"), so an IO
  `main` under a `total` default must opt out; a weaker or
  equal default is a ceiling only and callers still join
  the inferred summary. Defaults never leak across imports
  (stamped onto the file's own functions at parse time,
  before the merge; an imported file's own default is
  enforced on its own functions). Methods, externs,
  closures and generator functions are exempt and stay
  inferred-only, matching the v1 declaration scope.
  `--dump-effects` now prints `fn name: level (source)` on
  every line — effective (= inferred) level plus governing
  source `declared` / `file-default` / `opt-out` /
  `inferred`, byte-identically in both compilers (pinned
  dumps in the effects/invariants/old-new tests updated;
  levels unchanged). Erased at runtime; the checker still
  enforces defaults in fast mode. Stdlib adoption, chosen
  from a real per-module scan (643 modules): 27 files gain
  a directive whole — 19 `effect total;` (77 functions) and
  8 `effect never_panics;` (36 functions), 113 functions
  governed, 0 opt-outs, no body changes; `specs/stdlib.md`
  regenerated (126 function entries; generator and drift
  test extended to file-default-governed functions). Also
  fixes the invariants entry's leftover GATES_PLACEHOLDER
  with its verified gate numbers. Cache epoch bumped
  step6f -> step6g. Demo examples/file_effects_demo.fg.
  Gates: own test 54 checks ALL PASS both compilers,
  bootstrap 7/7 byte-identical, corpus 99/99, regression
  62/62, fuzz 96/96, contracts/effects/invariants/old-new/
  specs/agent-skill ALL PASS, hosted suite 234/242 and
  python suite 234/242 (7 known fails only in each;
  run_tests.py spawn-output interleaving flake in both
  suites passed on rerun in both modes; hosted suite
  interrupted by a runtime restart at 106 files and
  resumed skipping logged files), ASan program-side
  leak-clean both compilers (compiler-side not run,
  batch-1 timeout precedent), fmt clean on demo. Hosted
  binary rebuilt cc -O1 fortify-off (26,433,856 bytes, md5
  987b4427f186134af2437aae43579ac0, bin/ + forge_lang/bin/).
  Top-500 HAVE stays 428/500.

- Old/new v1 (21 Dec 2026, both compilers): `old(expr)`
  inside an `ensures` clause snapshots expr's entry value
  (value copy taken at entry in safe mode, after the
  `requires` check), so `result` can be promised against
  what the caller passed in — `ensures result ==
  old(len(xs)) + 1`, `ensures result.balance ==
  old(a.balance) + amount`. A fault while snapshotting is
  the ensures contract failure (callee blame). Only
  snapshot-safe types may be snapshotted in v1: scalars
  and structs/tuples/enums of scalars. Arrays, strings and
  values containing them are named rejections — probed
  21 Dec: element mutation through an alias is visible
  (`ys[0] = 99` rewrites `xs[0]`), so a shallow `old(xs)`
  would not be an entry value at all; snapshot a scalar
  instead (`old(len(xs))`, `old(xs[i])`, `old(s.field)`).
  Named rejections: `old()` in `requires`/the body/an
  invariant clause, `old(result)`, nested `old(old(x))`,
  wrong arity, impure snapshot expression, defining `fn
  old`. Methods still cannot carry contracts, so no
  `old(self.field)` yet. The prover seeds `old(expr) ==
  expr` for stable snapshots (parameters and their field
  reads; not index/`len` snapshots, which alias mutation
  and `push` change); `--dump-contracts` shape unchanged.
  Snapshots allocate nothing and do not falsely deny
  `total`/`never_panics`; the snapshot expression's own
  panic sources count like the clause's. Fast mode strips
  snapshots with the contract residue. Native and
  freestanding runtime-check; big32/WASM/CUDA named
  rejection via the contracted-function rule. Stdlib
  adoption: 5 functions carry `old(...)` ensures
  (bi_insort_int, bi_insort_str, counter_inc, dec_abs new;
  slice_set strengthened), 13 contracted stdlib functions
  in `specs/stdlib.md` (regenerated; drift test updated).
  Cache epoch bumped step6e -> step6f. Demo
  examples/oldnew_demo.fg.
  Gates: own test 57 checks ALL PASS both compilers,
  bootstrap 7/7 byte-identical, corpus 99/99, regression
  62/62, fuzz 96/96,
  contracts/effects/invariants/specs/agent-
  skill/bisect/slice ALL PASS, hosted suite 234/241 and
  python suite 233/241 (7 known fails only; python
  gpu_matmul hit its 900s internal timeout under CPU
  starvation and passed 4/4 reruns), ASan program-side
  leak-clean both compilers (compiler-side not run,
  batch-1 timeout precedent), fmt clean on demo. Hosted
  binary rebuilt cc -O1 fortify-off (26,401,080 bytes, md5
  e5a726556690f065618d94ca7890d996, bin/ +
  forge_lang/bin/).
  Top-500 HAVE stays 428/500.

- Invariants v1 (21 Dec 2026, both compilers): a struct may
  carry one `invariant` clause after its fields — a pure
  bool expression over the fields by bare name (same purity
  rules as contract clauses). Checked in safe mode at
  construction and after field mutation (every struct-typed
  container prefix, innermost first) and index assignment
  through a field; mutating methods are checked at their
  field assignments (receiver is by value). Breaking it
  aborts blaming the site: "contract failed: invariant of
  Account broken (balance >= 0 && balance <= cap) at
  file:line"; `try_call` does not catch it, and a fault
  inside the clause reports as the invariant failure. The
  prover uses the invariant as a fact for parameters and
  bindings of that type, eliding proved construction/
  assignment sites and discharged bounds/division checks;
  `--dump-contracts` lists `struct Name invariant: PROVED
  at P sites, RUNTIME at R` byte-identically in both
  compilers. An unproved invariant check is an effect
  panic source. Fast mode strips the runtime residue.
  Named v1 rejections: generic structs, duplicate clause,
  fields after the clause, impure clause, non-bool clause,
  `result` in the clause, invariant on a function. Native
  and freestanding runtime-check; big32/WASM/CUDA reject
  reachable invariant structs by name (unused stdlib
  invariant structs do not break the backend).
  Extern-returned structs are trusted; mutating a shared
  array through a field is re-checked at the next field
  assignment or construction. Stdlib adoption: 4 invariant
  structs (Slice, Rat, Rgb, SemVer), listed in
  `specs/stdlib.md` (generator extended; drift test
  updated). Also fixes a prover soundness hole found by
  the invariants fuzz: a self-referential assignment
  (`x = x + 1`, `a.balance = a.balance - 8`) no longer
  adds the inconsistent equality fact that proved
  anything. Cache epoch bumped step6d -> step6e. Demo
  examples/invariants_demo.fg.
  Gates: own test 59 checks ALL PASS both compilers,
  bootstrap 7/7 byte-identical, corpus 99/99, regression
  62/62, fuzz 96/96, contracts/effects/specs/agent-skill
  ALL PASS, hosted suite 233/240 and python suite 232/240
  (7 known fails only; python threads_refcount flake
  passed 4/4 reruns), ASan program-side leak-clean both
  compilers (compiler-side not run, batch-1 timeout
  precedent), fmt clean on demo.
  Top-500 HAVE stays 428/500.

- Fast compile target + baseline (20 Dec 2026):
  `docs/COMPILE_TIME.md` publishes the measured compile-time
  baseline and staged targets (T1 warm check/emit < 50 ms and
  T2 cold < 100 ms met at 36 ms / 64–95 ms median on the
  shared VM; T3 warm build < 250 ms, T4 Rattle-style
  edit-to-binary < 100 ms, T5 large-file check < 5 s and T6
  Python check/emit < 100 ms all explicitly not met — build
  is dominated by `cc -O2` at ~320–350 ms of the ~383 ms warm
  build, and the emitted-C cache does not cache the binary).
  Reproduce with the new `tools/bench_compile.py` (5 programs
  × hosted/Python × check/emit/build × cold/warm cache, 5
  interleaved reps, median+min). The hosted binary is rebuilt
  at `cc -O1 -U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=0` (25,162,744
  bytes, md5 `05a54c61f4e59235df15168f1cc34365`, both `bin/`
  and `forge_lang/bin/`), replacing the effects-slice `cc -O0`
  binary (29,768,184 bytes) whose -O1 build was OOM-killed:
  -O1 with Ubuntu's default `_FORTIFY_SOURCE=3` measured
  13.54 s median checking `examples/selfhost_parse.fg` —
  twice as slow as -O0 (6.95 s) — while -O1 with fortify off
  (the old -O0 binary's effective setting) is 6.10 s, 12%
  faster, and 6–13% faster on cold small-program check/emit.
  Emitted C byte-identical across -O0/-O1/Python on probes;
  no language or compiler semantics change. Gates: bootstrap
  7/7, corpus 99/99, regression 62/62, contracts/effects/
  specs/agent-skill own tests ALL PASS, hosted suite 232/239
  (7 known fails only; `run_tests.py` flake passed), ASan
  program-side leak-clean both compilers. Pointer from README.
  Top-500 HAVE stays 428/500.

- Agent skill v1 (20 Dec 2026): `skills/qasida/SKILL.md`
  teaches AI models to write correct Qasida — run/check/fmt
  commands (hosted compiler default, `--python` first for
  the Python compiler, `--dump-contracts`/`--dump-effects`,
  fast mode promises trusted), the core rules and verified
  gotchas (no null/coercion, immutable parameters, `println`
  cannot print arrays/structs, float `%.6g`, no `str + int`,
  no string `<` — `str_compare`, `&&` short-circuits,
  `assert` needs a message, `write_file`'s result must be
  bound, `read_line` returns `""` at EOF, `push` growth is
  copy-on-write), contracts (`requires`/`ensures`/`effect`
  clause order, caller/callee blame, pure clauses,
  top-level-only v1, big32/WASM/CUDA rejection), the effect
  ladder, `specs/stdlib.md` regeneration, the hosted
  compiler's cwd-relative stdlib-import gap named honestly,
  and the verified-checkpoint workflow. Every complete
  example is machine-checked: `tests/test_agent_skill_v1.py`
  extracts the 13 fenced `qasida` programs, runs each under
  both compilers against pinned `// expect:` stdout (plus
  exit/stderr/stdin pins), `fmt --check`s them, and
  counts/skips the 2 declared `qasida-fragment` blocks
  (fragments may not hide a `main`). Examples cover
  hello/main, functions/generics/lambda, defaults/named/
  variadic, control flow, arrays, strings, structs/methods,
  enums/match, `Result`/`?`, contracts+effect, file IO,
  stdin/`parse_int`/`assert`, and `fail`. No language
  semantics or compiler change. Own test 64/64 ALL PASS
  both compilers; corpus 99/99; regression 62/62;
  full suite not rerun to completion (no compiler/stdlib
  change; baseline 230/238 hosted on the parent tree;
  partial run 40 pass of 42 logged files, fails only the
  known `test_checked_casts_v1` and a 600s harness timeout
  on the known-flake `run_tests.py`); bootstrap/ASan not
  applicable (no hosted `.fg` or codegen change).
  Pointers from README and `docs/TOUR.md`. Top-500 HAVE stays 428/500 — the
  agent skill is not a catalog item.

- Specs separation v1 (20 Dec 2026): the contracted
  stdlib surface now lives apart from the code in
  `specs/stdlib.md` — every top-level stdlib function
  carrying a contract or a declared effect level, with
  signature, `requires`/`ensures` clauses and declared /
  inferred effect levels, readable without the bodies.
  Generated by `python3 tools/gen_specs.py` (real parser,
  formatter-rendered clause text, inferred levels from
  the same analysis `--dump-effects` prints; a module
  that does not check standalone is listed `unknown`,
  never guessed); do not hand-edit it —
  `tests/test_specs_v1.py` regenerates and byte-compares,
  so specs cannot silently drift from source (mutated-
  source and hand-edited-specs negative cases, determinism
  and an independent coverage count are pinned). 9
  entries today: operator `op_div`/`op_mod`/
  `op_getitem_int`/`op_getitem_str`, slice
  `slice_of`/`slice_get`/`slice_set`/`slice_len`/
  `slice_sub` (`op_getitem_*` and `slice_len` inferred
  `total`, the rest `unconfined` — honest current
  inference). No language semantics or compiler change,
  no source tree moved. Own test 19 checks ALL PASS;
  generator `--check` green; corpus 99/99; regression
  62/62; full suite 230/238 hosted (7 known fails +
  run_tests spawn_demo println-interleaving flake, 4/4
  clean on rerun; python suite not rerun — no compiler
  change); bootstrap/ASan not applicable (no hosted .fg
  or codegen change). Top-500 HAVE stays 428/500 —
  specs separation is not a catalog item.

- Effect levels v1 (20 Dec 2026, both compilers): every
  function gets an inferred effect level — `total` (never
  panics, no IO, no spawn/extern/indirect call, terminates:
  no `while`, no direct/mutual recursion), `never_panics`
  (no panic reachable; IO/loops/recursion allowed), or
  `unconfined` (anything may happen; the default when a
  panic source is unproved). Inference only widens, reusing
  the contracts prover: proved bounds/division sites and
  proved `requires` call sites discharge their panic source,
  an unproved `requires` check is the caller's panic source,
  an unproved `ensures` check is the callee's. A top-level
  function may declare `effect total` / `effect
  never_panics` / `effect unconfined` after any
  `requires`/`ensures` clauses (order pinned); declaring
  stronger than inferred is a checker error naming the
  function, declared vs inferred, and the first witness,
  declaring weaker is allowed. `qasida check
  --dump-effects` lists `fn name: level` for every function
  (methods as `Struct__method`, externs `unconfined`)
  byte-identically in both compilers. Levels are erased at
  runtime — emitted C is byte-identical with and without
  declarations — and describe safe-mode semantics in both
  modes; ambient OOM/stack overflow are outside the ladder.
  Named v1 limits: declarations top-level only (methods
  inferred/dumped), fn types carry no level so indirect
  calls widen, generics get one template summary, closures
  have no summary. Stdlib inferred counts (per-module dump
  over 643/644 modules, deduped by name, 3701 functions):
  total 974, never_panics 52, unconfined 2675; no stdlib
  declarations in v1 (dataset.fg does not check standalone,
  pre-existing undefined `rand_next`). Demo
  examples/effects_demo.fg; own test
  tests/test_effects_v1.py 57 checks ALL PASS both
  compilers; bootstrap 7/7 byte-identical; corpus 99/99;
  regression 62/62; effects fuzz 288/288 both compilers;
  full suite 230/237 hosted + 230/237 python (7 known fails
  each; errclass/errtimeout and threads_refcount artefacts
  pass on rerun); ASan program-side leak-clean both
  compilers, compiler-side errsets re-baselined (668, 43)
  vs control (652, 41) from the added effect-analysis
  state, larger compiler-side ASan targets timed out on
  both binaries; fmt idempotent; tick/matmul interleaved
  medians unchanged (tick 3969->3956 us, matmul
  68351->69404 us, checksums identical). Hosted binary
  rebuilt cc -O0 (cc -O1 OOM-killed / timed out under the
  shared-cell limits), md5 8b5d1fe1ac90e9ed1d469dc1f8eeca09.
  Top-500 HAVE stays 428/500 — effect levels are not a
  catalog item.

- Contracts v1 (20 Dec 2026, both compilers): `requires` /
  `ensures` clauses between a top-level function's return type
  and body, `result` in `ensures`, pure clause expressions
  only, blame-correct safe-mode runtime checks (caller broke
  requires with clause text + call site / callee broke
  ensures), `try_call` does not catch contract failure, and a
  deliberately tiny interval/difference prover (literals,
  guard dominance, caller-contract propagation) that elides
  discharged contract, bounds, and division checks.
  `qasida check --dump-contracts` lists proved vs runtime
  sites byte-identically in both compilers. Fast mode strips
  runtime contract residue entirely — promises are trusted,
  not checked. Named v1 rejections: methods, closures, nested
  and extern functions, duplicate/out-of-order clauses,
  `ensures` on void, `result` in requires/body, impure
  clauses, generator/crash-handler contracts; `invariant` is
  reserved. Native and freestanding runtime-check;
  big32/WASM/CUDA reject reachable contracted functions by
  name. Stdlib adoption: 9 contracted functions (operator
  op_div/op_mod/op_getitem_int/op_getitem_str; slice
  slice_of/slice_get/slice_set/slice_sub/slice_len).
  Demo examples/contracts_demo.fg; own test
  tests/test_contracts_v1.py 59 checks ALL PASS both
  compilers; bootstrap 7/7 byte-identical; corpus 99/99;
  regression 62/62; contracts fuzz 96/96 both compilers;
  full suite 229/236 hosted + 228/236 python in the suite
  run (7 known fails each; the extra python errsets fail was
  a stale hosted binary and passes on rerun, as does
  leak_followups); ASan program-side leak-clean both
  compilers, compiler-side errsets re-baselined (652, 41)
  vs control (612, 36) from the added codegen contract
  fields, remaining compiler-side ASan checks timed out on
  both control and new binaries; fmt idempotent; tick/matmul
  interleaved medians unchanged (tick 3992->4018 us, matmul
  67868->67494 us), contract-elision bench median 53383 us
  with the proved call site emitted as NULL. A kept contract
  proves only the promise written, not the promise that
  should have been written. Top-500 HAVE stays 428/500 —
  contracts are not a catalog item.

- Daily-ten libraries 6 Dec 2026 (both compilers, pure .fg, no
  compiler change): functools (identity / const / flip / partial /
  pipe), operator (ops as named functions), stringio and bytesio
  (in-memory buffers with seek/truncate/readline), cache (FIFO
  memoization store; lru.fg keeps LRU eviction), heapq over
  heap.fg, bisect (binary search, int + str), html (escape /
  unescape / tag building; htmlparse.fg keeps parsing), urlparse
  (fragment + query pairs over url.fg), colorsys (RGB/HSV/HSL;
  color.fg keeps hex and rgb_to_hsl). Own tests 18 checks each,
  180 total, ALL PASS both compilers; demos byte-identical under
  both compilers against an independent replica; fmt idempotent;
  ASan clean on all 10 demos. Full suite 228/235 hosted +
  228/235 python (7 known fails only, no flake). Top-500 HAVE
  stays 428/500 (85.6%) — no Top-500 item landed.

- Top-500 #106 — variadic functions (6 Dec 2026, both compilers):
  Go-style typed trailing `...T` — `fn sum(nums: ...int) -> int`;
  exactly one variadic parameter, must be last; inside the body
  the pack IS an ordinary `[T]` array (len/index/iterate/push);
  caller passes 0..n values each type-checked individually
  (wrong element type names the position); checker resolves the
  pack to ONE array-literal argument before emission; emitted C
  never sees `...`, no C va_list. Defaults + variadic per F4;
  named args work for FIXED params of a variadic fn; the
  variadic param may NOT be supplied by name; passing an array
  where a pack is expected is a named v1 error. Generic variadic
  works (`fn first<T>(xs: ...T) -> T`); empty call `first()`
  errors naming the unbound type parameter. Top-level fn only
  in v1; named rejections for lambdas, methods, extern fns,
  trait methods, fn-type values, builtins, enum variants; no
  printf/format builtin in v1. Freestanding/big32: variadic fns
  cannot run there in v1 (the pack is a heap-backed array and
  freestanding has no heap). Own test
  tests/test_variadic_v1.py 37/37 ALL PASS both compilers;
  bootstrap 7/7 byte-identical (x2); corpus 99/99; regression
  62/62; fuzz sets ALL PASS both compilers; full suite 218/225
  hosted + 217/225 python (known set only); ASan program-side
  2/2 leak-clean + compiler-side == #106 re-baselined table
  exactly (errsets (612, 36), wrapper (7440, 295), codegen
  (12300, 472), cli (12398, 478)); fmt idempotent.
  Parity + bench unrunnable (quant inputs cleaned out after
  #83). HAVE 428/500 (85.6%).

- Top-500 #105 — named arguments (5 Dec 2026, both compilers):
  `f(name: value)` Python/Swift style — positional args first,
  then named in any order; checker resolves names to declared
  positions and validates; codegen reorders to full positional
  arity at emission in every backend (native, big32, WASM,
  CUDA). Completes #104 defaults (skips a middle default).
  Top-level fn only in v1; named rejections for lambdas, nested
  fns, methods, extern fns, trait methods, fn-type values,
  builtins, enum variants. Own test
  tests/test_named_args_v1.py 40/40 ALL PASS both compilers;
  bootstrap 7/7 byte-identical (x2); corpus 99/99; regression
  62/62; fuzz sets ALL PASS both compilers; full suite 206/214
  hosted + 207/214 python (known set only); ASan program-side
  4/4 leak-clean + compiler-side == #104 re-baselined table
  exactly, ZERO growth (errsets (612, 36), wrapper (7412, 294),
  codegen (12244, 470), cli (12342, 476)); fmt idempotent.
  Parity + bench unrunnable (quant inputs cleaned out after
  #83). HAVE 427/500 (85.4%).

- Daily-ten libraries — 5 Dec 2026 (10 pure-.fg roadmap libraries,
  no Top-500 item): seeded choice (#5), dominant eigenpair via power
  iteration (#2), 2-D k-d tree (substitute for parallelmap — pmap.fg
  already covers parallel map/reduce/filter), auto-sized CLI tables
  (#116, built on cli-table.fg), BFS, iterative DFS, Dijkstra
  (weights parallel to the edge list), trie, B-tree (t=2), itertools.
  Own tests 180 checks total, ALL PASS both compilers; demos
  byte-identical hosted vs python against the independent replica;
  fmt idempotent; ASan clean on all 10 demos. Full suite 217/224
  hosted + 217/224 python (7 known fails only, no flake). HAVE stays
  427/500 (85.4%) — no Top-500 library-feasible GAP item remains.

- Daily-ten libraries — 4 Dec 2026 (10 pure-.fg roadmap libraries,
  both compilers, no compiler change): #92 PCA, logistic regression,
  standard scaler, confusion matrix, ROC/AUC, k-fold splits,
  train/test split, mean/median imputation; #8 matrix linalg on
  tensor.fg; #5 seeded shuffle. Own tests 188 checks ALL PASS both
  compilers; demos byte-identical; fmt idempotent; ASan clean. Full
  suite 206/213 hosted (7 known fails only, no flake this run) + 206/213 python (7 known fails only). No Top-500 item landed, so HAVE stays 426/500
  (85.2%).

- Top-500 #218 — packet capture (3 Dec 2026, library slice, no
  compiler change): `pcap.fg` — libpcap file-format parsing +
  Ethernet/IPv4/IPv6/TCP/UDP/ICMP header decode over [int] byte
  arrays (all four magic variants, record walk, VLAN unwrap,
  dotted-decimal IPv4, pcap builders). Decoders report errors as
  values, never fail(). Own test tests/test_pcap_v1.py 36/36 ALL
  PASS both compilers; full suite hosted PASS + python PASS, 0
  failures. Live capture is the named v2. HAVE 426/500 (85.2%).

- Daily-ten libraries — 3 Dec 2026 (10 pure-.fg libraries, both
  compilers, no compiler change): Top-500 #202 TLS record-layer
  framing, #217 network interface listing, #219 STUN framing;
  roadmap #61 SHA-256, #72 parallel map/reduce/filter, #92 linear
  regression, k-means, naive Bayes, decision tree, #117 iCalendar
  events. Own tests 221 checks ALL PASS both compilers; demos
  byte-identical; fmt idempotent; ASan clean. Full suite 194/202 hosted (8 fails: 7 known + threads println-interleave flake, cleared by two consecutive clean 4x series) + 195/202 python (7 known fails only).
  HAVE 425/500 (85.0%).

- Top-500 #104 — default arguments (3 Dec 2026, both compilers):
  `fn f(x, y = 10)` — callers may omit trailing args with defaults
  (literals only in v1; negative literals fold at parse time);
  checker validates arity, codegen fills. Named rejections:
  lambdas, nested fns, methods, extern fns, trait methods. Own test
  tests/test_default_args_v1.py 36/36 ALL PASS both compilers;
  bootstrap 7/7 byte-identical (x2); corpus 99/99; regression 62/62;
  fuzz 276 cases ALL PASS; full suite 184/192 both modes (8 known
  fails only); ASan program-side 4/4 leak-clean; compiler-side
  re-baselined table (612, 36) / (7412, 294) / (12244, 470) /
  (12342, 476). Parity + bench unrunnable (quant inputs gone;
  substitutes recorded). In-slice fix: qasida fmt preserved
  defaults. HAVE 422/500 (84.4%).

- Top-500 #86 — page-table helpers (1 Dec 2026, library slice, no
  compiler change): `pagetable.fg` — flat single-level page table in
  the RISC-V Sv39 flavour (512 entries, 4096-byte pages, Sv39 PTE
  packing (ppn << 10) | flags, V=1 R=2 W=4 X=8 U=16 G=32 A=64 D=128):
  `pt_new` / `pt_new_cap`, `pt_map` / `pt_unmap` / `pt_protect`
  (page-aligned va; errors as values incl. W-without-R rejected),
  `pt_translate` / `pt_flags` / `pt_check` / `pt_is_mapped` (any
  address in the page), `pt_count`, `pt_vpn` / `pt_offset` /
  `pt_align_down`, `pt_entry_pack` / `pt_entry_ppn` /
  `pt_entry_flags`, `pt_perm_str`. Own test
  tests/test_pagetable_v1.py 30/30 ALL PASS both compilers; full
  suite hosted sole failure the known scope_demo
  println-interleaving flake (8/8 direct reruns clean), python PASS
  0 failures. HAVE 411/500 (82.2%).

- Daily-ten 2 Dec 2026 (normal 10+10 rule): 10 libraries + 10 native
  OS apps, all verified under both compilers, fmt-clean, ASan-clean
  on demos. Libraries (pure .fg): `panic.fg` (Top-500 #100, register
  dump over the 32 RISC-V regs + mcause names; test_panic_v1.py
  26/26), `inotify.fg` (#183, watch table + event queue;
  test_inotify_v1.py 26/26), `flock.fg` (#185, shared/exclusive lock
  table; test_flock_v1.py 24/24), `nbio.fg` (#199, async I/O
  completion queue; test_nbio_v1.py 20/20; NOTE: completion is
  remembered in a separate done list so nb_pending stays correct
  after the queue is drained), `socket.fg` (#201, BSD-socket model
  with a loopback buffer; test_socket_v1.py 30/30; NOTE: the API
  prefix is skt_, not sk_ — the emitted C names sk_new/sk_find
  collide with OpenSSL's sk_ stack macros), `http2.fg` (#203, frame
  encode/decode + SETTINGS; test_http2_v1.py 26/26),
  `websocket.fg` (#204, RFC 6455 framing + masking;
  test_websocket_v1.py 26/26), `dns.fg` (#205, RFC 1035 messages;
  test_dns_v1.py 26/26), `grpc.fg` (#210, 5-byte frames + status
  codes + method registry; test_grpc_v1.py 20/20), `mqtt.fg` (#211,
  v3.1.1 packets + CONNECT/PUBLISH builders; test_mqtt_v1.py 28/28).
  252 own-test checks total. Full suite: hosted PASS (0 failures),
  python PASS (0 failures).
  OS apps (MOON-OS, tests/test_daily_20261202_os.py 40 checks,
  0 failures, both compilers): factorial, palindrome, anagram, temp,
  interest, quadratic, matrix, reverse, vowel, hanoi. Top-500 HAVE
  411 -> 421/500 (84.2%). No compiler change.

- Daily-ten 30 Nov 2026 (normal 10+10 rule): 10 libraries + 10 native
  OS apps, all verified under both compilers, fmt-clean, ASan-clean
  on demos. Libraries (documented v1-limit extensions; pure .fg):
  `semver3.fg` (prerelease + build metadata, `||` unions, `1.x`
  wildcards; test_semver3_v1.py 21/21; NOTE: str_compare returns a
  raw char difference, not -1/0/1 — normalised inside the library;
  semver2's sv2_satisfies silently drops the 3rd part of a range),
  `template3.fg` ({{else}}, dotted paths, nested {{#if}};
  test_template3_v1.py 20/20; NOTE: a missing {{name}} stays literal,
  matching template.fg), `yaml2.fg` (flow style [a, b] / {k: v} +
  one-level nesting; test_yaml2_v1.py 17/17), `ini2.fg`
  (last-occurrence-wins + typed int/float/bool getters + section
  listing; test_ini2_v1.py 21/21; NOTE: fallback param is named
  `fallback` — `default` is a C keyword), `polyroots.fg` (bisection
  + Newton + quadratic formula + sign-change bracketing;
  test_polyroots_v1.py 25/25; no-bracket returns lo + pr_bisect_ok
  predicate — no NaN sentinel, Qasida has no NaN literal),
  `eigpower.fg` (power iteration, dominant eigenpair + residual
  gate; test_eigpower_v1.py 19/19; the [[0,1],[1,0]] oscillation
  case stops after 1 step on the RQ-change rule while ep_power_ok
  correctly reports false), `csv3.fg` (multi-line document parse,
  quoted fields spanning newlines + header-indexed lookup;
  test_csv3_v1.py 33/33), `unicode2.fg` (whole-string case
  conversion, title case, swap case, counters;
  test_unicode2_v1.py 27/27), `feedreader2.fg` (double-quoted href,
  <link>url</link> form, summaries/dates, RSS item parsing +
  read tracking; test_feedreader2_v1.py 22/22; NOTE: rss.fg only
  had rss_titles/rss_links, no description parsing), `json3.fg`
  (\uXXXX escapes for ASCII printable + duplicate-key detection;
  test_json3_v1.py 20/20; NOTE: j3_escape_unicode is NOT feasible
  — no ord()/chr() builtin — skipped, not faked). 225 own-test
  checks total. Top-500 GAP scan found no library-buildable GAPs
  (all 92 GAPs are compiler/OS features), so HAVE stays 399/500.
  OS apps (MOON-OS, tests/test_daily_20261130_os.py 40 checks,
  0 failures, both compilers): md5sum, sha256sum (hashes match
  Python hashlib exactly), readlink, realpath, whereis, install,
  mkfifo, mknod, passwd, chsh (tables corrected against the real
  system: python3.12 not 3.10, /bin is a symlink to /usr/bin,
  /bin/false is not in /etc/shells, /dev/loop0 absent on this VM).
  Lifetime allocator v2 adoption into the unified kernel still
  BLOCKED (adopted kernel 4319 words > 4096-word model imem;
  unified alone 3825 words).

- Top-500 #83 — memory barriers / fences (built 29 Nov 2026, all-A
  pick — "Build #83 as recommended (all A)"): single builtin-statement
  `fence()`, zero arguments, sequentially consistent full barrier,
  allowed EVERYWHERE (hosted + freestanding). Native emits
  `__atomic_thread_fence(__ATOMIC_SEQ_CST)`; big32 emits the plain
  `fence` instruction (0x0FF0000F); WASM is a documented no-op (emits
  nothing — single-threaded target). `fence()` as an expression and
  non-zero-arg calls are named errors. `fence.i` / `sfence.vma` stay
  `asm()`-only in v1; acquire/release variants are the named v2.
  Own test tests/test_fences_v1.py (gates: see the slice record
  ~/workspace/blackmoon-iso/fences-slice/SUMMARY.md).

- GPU backend Phase 1 — `parallel for` matmul proof (local build
  DONE 28 Nov 2026; hardware run COMPLETE 29 Nov 2026, v3 on Kaggle
  — 2x Tesla T4, driver 580.178.04, CUDA 13.0: compile clean,
  cuda_output.txt = 19 22 43 50, matching expected.txt exactly;
  see `~/workspace/goals/qasida-on-gpu/PHASE1_LAUNCH.md`): the language
  can now mark a loop as a GPU kernel with `parallel for idx in
  0..(n * n) { ... }` (contextual keyword — plain `parallel` as an
  identifier still parses). `forge_lang/codegen_cuda.py` rewritten
  from the 94-line canned-program stub to a real AST-walking
  backend: `generate_cuda(program, types)` emits ONE .cu (a
  `__global__` kernel per `parallel for` + host code that
  cudaMallocs, copies host→device, launches `<<<blocks, 256>>>`,
  copies back, and frees — every CUDA call wrapped in
  FORGE_CUDA_CHECK). `compile_file_cuda` + `build_cuda` (nvcc,
  `-fmad=false`, multi-arch sm_75/80/89 — sm_60 dropped 29 Nov 2026,
  CUDA 13.0 no longer supports compute_60) in `compiler.py`;
  `build --target cuda` + `"cuda"` in `--target` choices in
  `cli.py`; `emit-cuda` now backed by the real generator.
  `checker.py` gains the `"cuda"` target entry and named-error
  validation of kernel bodies (no strings/structs/closures/spawn/
  recursion/heap/print/calls inside `parallel for`; no writes to
  outer scalars; no nested `parallel for`; no `parallel for` in
  generator fns). `examples/gpu_matmul_demo.fg` (n=2, known result
  19 22 43 50). Array literals in emitted host code hoist into
  named `static const` arrays (nvcc 13 compiles .cu as C++ and
  rejects compound-literal temporaries). Local verification:
  `tests/test_gpu_matmul_v1.py` (own test — .cu structure checks,
  n=2/64/256 bit-exact vs the f64 Python reference via the CPU stub
  simulator `tools/simulate_cu.py` + `tools/forge_cuda_stub.h`,
  14 named-error cases, hosted-rejects-`parallel-for` case,
  no-nvcc build case, fmt round-trip); Kaggle notebook at
  `examples/cuda/kaggle/gpu-matmul/gpu-matmul.ipynb` (5 cells,
  generated from live compiler output — embedded .cu byte-identical
  to a fresh emit, 4126 bytes). v1 limits: Python-only (hosted
  cannot parse `parallel for`); f64 only; [float]/[int] arrays +
  scalars in kernels; compiler-managed copies per launch; .cu host
  code is unchecked C. No Top-500 item flips — this is a language
  capability, not a Top-500 item.

- #81 inline assembly blocks (29 Nov 2026, all-A pick, both
  compilers; landed after the GPU backend push): builtin-statement
  `asm("...")`
  (no new lexer token, no new keyword), string-literal only in v1 —
  no Qasida variables in or out; values move via peek32/poke32/
  csr_*. Native emits `__asm__ volatile (<lit>::: "memory")`;
  big32 emits the literal as raw lines in the .s output (the big32
  assembler, separate tree, gained bare fence/fence.i/wfi/
  sfence.vma encodings); WASM rejects with a named error.
  Freestanding-only — hosted programs reject asm with a named
  error; asm as an expression is a named error. Own test
  tests/test_inline_asm_v1.py 39/39 ALL PASS both compilers
  (native passthrough runs, exit 42; big32 fence emits + model run
  to UART "OK"). Gates: bootstrap 7/7 byte-identical; parity
  124/124; corpus 99/99; regression 62/62; fuzz 102/102 both
  modes + all sets + all 12 own tests; full suite hosted 152/159
  + python 151/159 (failures exactly the 6 known big32 +
  test_read_line, the audit fix's intentional read_line change, +
  one println-interleaving flake in test_threads_refcount_v1.py,
  4/4 PASS on rerun); ASan program-side 4/4 leak-clean,
  compiler-side 4/4 == the #77/#78 table exactly, zero growth;
  fmt 0 failures; bench no regression (tick 0.98x, matmul 0.42x
  vs C-O3). In-slice finding: the hosted checker never re-checks
  generic template bodies on instantiation (pre-existing, general
  — `println` in a freestanding generic fn still passes hosted
  check); a freestanding guard in the codegen asm branch of both
  compilers closes the asm leak. v1 limits: no operands/
  constraints (v2), statement only, freestanding-only, WASM
  rejects, big32 bare forms only. Landed 29 Nov 2026; HAVE 399/500.

- Daily-ten 29 Nov 2026 (normal 10+10 rule): 10 libraries + 10 native
  OS apps, all verified under both compilers, fmt-clean, ASan-clean
  on demos. Libraries (roadmap items + documented v1-limit extensions;
  pure .fg): `schemavalidate.fg` (#24, NEW: schema_validate /
  schema_validate_enum / schema_check_range / schema_check_len;
  test_schemavalidate_v1.py 18/18), `logging.fg` (#53, NEW: Logger,
  level threshold, log_debug/info/warn/error, log_rotate;
  test_logging_v1.py 17/17; NOTE: log.fg already defines 1-arg
  log_debug/info/warn/error — do not import both), `shellutils.fg`
  (#55, NEW: sh_quote / sh_join / sh_split / sh_run / sh_exit_text;
  test_shellutils_v1.py 18/18; NOTE: sh_run wraps run_command, which
  is system() — shell-based, not spawn/execve; spawn.fg already
  defines an identical sh_run — do not import both),
  `dataaugment.fg` (#100, NEW: seeded word drop/swap/shuffle,
  case flip, float jitter/scale; test_dataaugment_v1.py 18/18),
  `datasets2.fg` (#23 extension, "extend with more sets": tabular
  iris-lite + column means + train/test split;
  test_datasets2_v1.py 16/16), `toml2.fg` (#17 extension: TOML
  arrays + inline tables; test_toml2_v1.py 20/20), `xml2.fg` (#19
  extension: entity decode/encode + nested child lookup +
  well-formedness; test_xml2_v1.py 22/22), `dotenv2.fg` (#60
  extension: $VAR / ${VAR} expansion; test_dotenv2_v1.py 17/17),
  `ragpack.fg` (#98 extension: chunking + top-k prompt packing;
  test_ragpack_v1.py 25/25), `timezone2.fg` (#114 extension:
  DST-aware offsets, 2026 US/EU/AU rules computed from a 1 Jan 2026
  Thursday anchor; test_timezone2_v1.py 14/14). Roadmap note: the
  120-item roadmap is nearly exhausted — only 5 items were genuinely
  absent (#24, #53, #55, #100 + #40 rest-client, already covered by
  rest.fg); the other 5 are extension slices of documented v1 limits.
  OS apps (MOON-OS, tests/test_daily_20261129_os.py 40 checks,
  0 failures, both compilers): file, host, ipcs, lastb, ldd, locate,
  look, mktemp, nslookup, sum (BSD 36979 / SysV 542 for "hello\n",
  cross-checked against system `sum`). Top-500 unchanged at HAVE
  398/500 (no catalog GAP maps to this batch). Lifetime allocator
  v2 adoption into the unified kernel still BLOCKED (adopted kernel
  4319 words > 4096-word model imem; unified alone 3825 words).

- Daily-ten 28 Nov 2026 (first day after the libs-only sprint week;
  normal 10+10 rule resumed): 10 libraries + 10 native OS apps, all
  verified under both compilers, fmt-clean, ASan-clean on demos.
  Libraries (roadmap items; pure .fg): `lu.fg` (LU decomposition
  with partial pivoting: lu_solve / lu_det / lu_factor; tests/
  test_lu_v1.py 19/19), `rat.fg` (exact rational arithmetic: Rat,
  rat_new/add/sub/mul/div/eq/cmp/to_string/to_float; test_rat_v1.py
  14/14), `polyfit.fg` (least-squares polynomial fit: polyfit /
  poly_eval / poly_fit_err; test_polyfit_v1.py 15/15), `huff.fg`
  (Huffman-lite: huff_compress/decompress, canonical codes,
  huff_code_len; test_huff_v1.py 14/14), `md5.fg` (MD5, RFC 1321
  vectors incl. the 55/56-byte padding boundary; test_md5_v1.py
  13/13), `cliparse.fg` (CLI flags/subcommands: cli_parse /
  cli_flag / cli_opt / cli_pos / cli_sub / cli_opt_or;
  test_cliparse_v1.py 14/14), `retry.fg` (retry with backoff +
  jitter: RetryPolicy, retry_delay / retry_jitter /
  retry_should_retry / retry_delays; test_retry_v1.py 15/15),
  `knn.fg` (k-nearest neighbours: knn_dist / knn_predict /
  knn_predict_proba / knn_accuracy; test_knn_v1.py 15/15),
  `emailparse.fg` (email header/body parse, folded headers,
  case-insensitive names; test_emailparse_v1.py 14/14),
  `randchoice.fg` (seeded choice/shuffle/sample over an LCG:
  rand_seed / rand_next / rand_choice / rand_shuffle / rand_sample;
  test_randchoice_v1.py 24/24, incl. big32/WASM tuple gates).
  OS apps (MOON-OS, tests/test_daily_20261128_os.py 40 checks,
  0 failures, both compilers): chgrp, pgrep, pidof, killall, w,
  finger, logger, iostat, lscpu, blkid. Top-500 unchanged at HAVE
  398/500 (no catalog GAP maps to this batch). Lifetime allocator
  v2 adoption into the unified kernel still BLOCKED (adopted kernel
  4319 words > 4096-word model imem; unified alone 3825 words).

## 2.4.0 — 27 Nov 2026

- Single-threaded event loops (Node), Top-500 #80 (27 Nov 2026,
  Sprint Day 7, LIBRARY slice, both compilers; no design word from
  Jayant — forks F1–F7 recorded for his pick): `forge_lang/stdlib/
  eventloop.fg` — `EvTask { kind: int; due_us: int; interval_us:
  int; cb: fn() -> int }`, `EventLoop { tasks: [EvTask]; outbox:
  [EvTask]; out_n: [int]; ran: int; stopped: bool }`; `el_new()` /
  `el_new_cap(cap)`, `el_post`, `el_after`, `el_every` (explicit-now
  posting), `el_post_now` / `el_post_at` / `el_post_every` (re-entrant
  posting from callbacks via a pre-allocated outbox), `el_tick`
  (due order, ties in posting order, at most once per tick),
  `el_run` (live driver on `clock_micros()`), `el_pending` /
  `el_ran` / `el_stopped`. Callback return 0 = continue, 1 = stop
  the loop at once. Own test tests/test_eventloop_v1.py 43/43 ALL
  PASS both compilers. ASan program-side 34/34 leak-clean;
  compiler-side 4/4 == the #78 table EXACTLY, ZERO growth
  (dump-flag 612/36, check-wrapper 7384/293, codegen 12188/468,
  cli 12286/474 — re-measured by the pipeline run after two SIGKILLs).
  v1 limits: NATIVE ONLY; no sleep
  (`el_run` busy-waits); no real I/O readiness (#278); outbox
  fixed-capacity (default 64). Demo examples/eventloop_demo.fg.

- Nested function definitions, Top-500 #77 (27 Nov 2026,
  Sprint Day 7, both compilers; Jayant's word 27 Nov: "Build #77 as
  recommended" — all recommended options F1A–F6A):
  `fn name(params) -> Ret { body }` as a STATEMENT inside a function
  body (Python `def` shape), `-> Ret` required (missing return type
  is a parse error). Checker-side desugar rewrites it in place to
  `let name = fn(params) -> Ret { body };` BEFORE the body's
  statements are checked (Python `_check_stmts`, hosted
  program-level `resolve_nestedfn_prog` in selfhost_check.fg,
  running AFTER walrus and BEFORE comptime); no infer change, no
  codegen change. Binding lives in the ENCLOSING BLOCK, visible
  AFTER its declaration line, dies at block end, NOT hoisted
  (use-before-def is the existing `undefined function` error).
  Capture by value, read-only, exactly like closures (#101). Own
  test tests/test_nestedfn_v1.py 65/65 ALL PASS both compilers.
  ASan program-side 36/36 leak-clean; compiler-side 4/4 == the #74
  table EXACTLY, ZERO growth (dump-flag 612/36, check-wrapper
  7384/293, codegen 12188/468, cli 12286/474). Emit compare 106
  PASS, 0 FAIL. v1 limits: NO recursion (named error); may NOT
  shadow a top-level fn name or a parameter name (named check-time
  errors); NOT in match arms or comptime-if branches in v1 (named
  errors); a nested fn itself is NOT generic (named error); NATIVE
  ONLY in v1 — big32/WASM codegen reject Lambda outright (the plain
  fn-literal form fails identically, so this is a pre-existing
  closure limit, not a #77 gap); freestanding keeps the existing
  named lambda error. In-slice fix (p6, pre-existing Python-only
  bug): the capture collector missed write-only captured array
  element writes — single-site fix in the `IndexAssign` Var-base
  branch of `check_stmt`.

- Tail-call guarantee, Top-500 #78 (27 Nov 2026, Sprint Day 7, both
  compilers; Jayant's word 27 Nov: "Build as recommended — all A"):
  tail recursion runs without stack growth on native,
  CHECKER-VERIFIED. `qasida check --dump-tail-calls` prints every
  classified tail call (`tail call: fn <fn> <line>:<col> <callee>`) —
  return calls, void last-statement calls, if/else branches, blocks,
  and match arms in tail position. Always-on, no new syntax, no
  annotation, no keyword. Codegen pins the guarantee with a
  Return-branch TEMP SPLIT: when the return expr is a direct call to
  a non-extern user fn and the frame holds owned locals, the args are
  bound into `__forge_tcarg` temps, the owned locals are freed
  BEFORE the call, then `__forge_ret = callee(temps); return
  __forge_ret;` — so gcc's sibling-call optimisation is never
  blocked by a post-call free. F6-A: the `forge.py run` 64 MB stack
  leak is fixed — the shim passes the pre-raise soft limit to the
  hosted driver as a hidden `--orig-stack-kb` flag and `cmd_run`
  prefixes the run command with `ulimit -s <kb>; exec <prog>`. Own
  test tests/test_tailcall_v1.py 66/66 ALL PASS both compilers
  (incl. 10M-depth runs on a 64 KB stack as built binaries, the
  segfault negative control, and the F6 assertion). ASan
  program-side 28/28 leak-clean; compiler-side 4/4 == the #77 table
  EXACTLY, ZERO growth (dump-flag 612/36, check-wrapper 7384/293,
  codegen 12188/468, cli 12286/474). Emit compare 119 PASS, 0 FAIL.
  v1 limits: NATIVE ONLY (big32/WASM check clean and run, stack
  grows — use fsm.fg #79 instead); void tail calls in functions /
  blocks holding owned string/array locals NOT guaranteed; MethodCall
  tail returns NOT guaranteed (Q-14); debug builds NOT guaranteed;
  indirect tail calls through a local fn var NOT split; `?`, defer,
  comptime-if branches, match guards OUT.

- Generator functions / yield (Python), Top-500 #74 (26 Nov 2026,
  Sprint Day 6, both compilers; Jayant's word 26 Nov: "Build as
  recommended — Python-style yield, checker desugar"):
  `yield expr;` inside `fn name(...) -> Generator<T>` (requires
  `import "generators.fg";`). Checker-side state-machine desugar:
  the generator fn becomes a CONSTRUCTOR plus a STEP FUNCTION
  `<name>_next(g: Generator<T>) -> Option<T>`; state in one shared
  generic struct `Generator<T> { kind: int, cur: T, slots_i: [int],
  slots_s: [str], slots_b: [bool] }`. Element types v1: int/str/bool
  only; `yield` in while/if/for-over-range bodies and top level;
  `for x in g` does NOT work in v1 (manual `next()` loop is the
  idiom); `return` ends iteration. Own test
  tests/test_generators_v1.py 57/57 ALL PASS both compilers. ASan
  program-side 18/18 leak-clean; compiler-side deltas vs the #70
  table (codegen and cli each +2046B/+102 — but the v72 ASan binary
  gives the IDENTICAL codegen and check-wrapper numbers, so the delta
  is PRE-EXISTING (between #70 and #72, not from #74) and #74
  introduced ZERO compiler-side leak growth). Emit compare
  75 PASS, 0 FAIL. v1 limits: native only (big32/WASM/freestanding
  are named check-time errors); no generic generator fns; no `defer`
  or walrus in a generator body; no `yield` in a match arm,
  comptime-if branch, scope block, nested lambda, or `for` over an
  array. Forks for Jayant: the `next()` API is per-generator
  `<name>_next(g)` (a uniform `next(g)` is a v2 item); `for x in g`
  is a v2 item.

- Assignment expressions (Python walrus), Top-500 #72 (25 Nov 2026,
  Sprint Day 5, both compilers; Jayant's word 25 Nov: "Build as
  recommended — walrus, :=, conditions-only, checker desugar"):
  `name := expr` in `if`/`while` conditions at hoistable positions
  (whole condition, under `!`, under a comparison, under the LEFT
  operand of `&&`/`||`); binding declared in the enclosing block as
  `let mut`; `while` desugars to an initial binding + a re-read
  appended to the body end; `continue` targeting a walrus-`while` is
  a named error in v1; `fmt` always parenthesises a walrus. Own test
  tests/test_walrus_v1.py 65/65 ALL PASS both compilers. ASan
  compiler-side == the #70 table (dump-flag 612/36, check 4078/155,
  codegen 10142/366, cli 10240/372 — zero growth). Emit compare 65
  PASS, 0 FAIL (case 13 is a documented pre-existing hosted
  divergence: a `while` inside a nested Block leaks the enclosing
  fact into the body — the hand-written manual desugar diverges
  identically with no walrus present; needs a separate codegen
  slice).

- Comptime if, Top-500 #70 (25 Nov 2026, Sprint Day 5, both
  compilers; Jayant's word 25 Nov: "Build as recommended — comptime
  if, fixed predicates, function-body only"): `comptime if target ==
  "big32" { ... } else { ... }` — fixed predicates target/arch/os/
  mode/debug/freestanding with &&/||/!, discarded branch parsed-only
  (never checked or compiled), function-body only in v1, `qasida
  check --target {native,big32,wasm}` (default native). Own test
  tests/test_comptime_if_v1.py 71/71 ALL PASS both compilers.
  In-slice fix: two Returns in one block no longer redefine
  `__forge_ret` (pre-existing, newly reachable via a spliced-in
  return). ASan compiler-side deltas vs the #69 baseline (check
  +52B/5, codegen +78B/6, cli +78B/6, dump flag 612/36 exact)
  accepted as pre-existing — the selfhost files contain no
  ComptimeIf nodes, so #70's resolver logic cannot execute during
  those checks; program-side 44/44 leak-clean.

- Value patterns in match, Top-500 #69 (25 Nov 2026, Sprint Day 5,
  both compilers; Jayant's word 25 Nov: "Build as recommended —
  structs in, guards out"): `match x { 2 => { ... } "hi" => { ... }
  Point { x: 0, y: n } => { ... } _ => { ... } }` — int, bool and
  string literals plus struct patterns (field literals, bindings
  and `_`; all fields present). Exhaustiveness is a compile error;
  first-match-wins; the scrutinee is evaluated once (also folded
  into the plain-enum shape). Own test
  tests/test_value_patterns_v1.py 75/75 ALL PASS both compilers.
  OUT of v1: float/range/tuple/array/type patterns, `|`
  alternation, guards, bare-variable catch-all. big32 lowers
  int/bool patterns only; WASM has no match support (unchanged).
  ASan compiler-side deltas vs the #62 baseline (check +24B/1,
  codegen +80B/3, cli +80B/3) accepted as pre-existing — the selfhost
  files contain no match statements, so #69's new code cannot execute
  during those checks; program-side 34/34 leak-clean.

- Trailing commas, shadowing, underscore for unused bindings,
  Top-500 #490, #494 and #496 (25 Nov 2026, Sprint Day 5, both
  compilers): trailing commas in array/call/struct/tuple literals,
  fn params, fn types, generic args and method calls (own test
  30/30); same-scope `let x = x + 1` rebinds, RHS reads the old
  binding, same type in v1 (own test 34/34); `_`-prefixed bindings
  verified already working — there is no unused-variable warning
  mechanism at all (own test 15/15). v1 limits: type-changing
  shadowing rejected; a nested-block shadow whose RHS reads the
  shadowed name miscompiles in both compilers (pre-existing);
  1-tuple literals rejected with a clear error.

- Range syntax in for loops + wildcard match arm, Top-500 #67 and
  #76 (25 Nov 2026, Sprint Day 5, verification, both compilers):
  `for i in 0..n` (half-open `..` literal) and `match c { Red => {
  ... } _ => { ... } }` were already implemented — the catalog
  entries were stale ([PARTIAL] and [GAP]) — and are now proven by
  own tests: tests/test_range_syntax_v1.py 29/29 and
  tests/test_wildcard_match_v1.py 24/24, ALL PASS both compilers.
  One real gap found and fixed in-slice: `0..n` in a for loop was
  rejected on big32 while `range()` worked — big32 now lowers a
  range literal as a for-loop source to the same counted loop as
  `range(n)`. Range values on big32 and all ranges on WASM stay
  v1 limits; inclusive `..=` is not part of #67.

- Labeled break/continue, Top-500 #62 (24 Nov 2026, sprint, both
  compilers): Go-style `outer: for ... { break outer; }` /
  `continue outer;` — a label prefix on the loop, no new lexer token.
  Labels are function-scoped in their own namespace (a label may
  share a name with a variable); an inner loop may reuse an outer
  label name — the inner wins while in scope (Rust-like); there is
  NO duplicate-label error for loops; a labeled break/continue inside
  a nested function/closure does not see the outer function's labels.
  A labeled break runs crossed-frame cleanup (defers downto the
  labeled loop's defer frame, scope joins at each crossed depth,
  frame frees downto the labeled loop's frame) then gotos the
  per-loop end label; a labeled continue jumps to the labeled loop's
  continue label after the same cleanup. Unlabeled break/continue
  are unchanged; v1 is loops only (no labeled blocks). Own test
  tests/test_labeled_break_v1.py 58/58 ALL PASS both compilers;
  demo examples/labeled_break_demo.fg. Note: p_defer.fg segfaults
  the new hosted binary at the default 8 MB stack (the label-stack /
  snapshot work pushed it over the edge) — the driver already raises
  the hosted child's stack to 64 MB, and the emit-compare harness
  was fixed the same way; no compiler change.

- Crash dumps in freestanding mode, Top-500 #60 (24 Nov 2026,
  sprint, both compilers): on fail, the compiler snapshots
  registers, calls a user-defined `crash_handler(code: int, pc: int)`
  hook if defined with exactly that name and signature, prints the
  pinned dump, then halts. Crash codes: 0 OTHER, 1 USER, 2 ASSERT,
  3 F2I, 4 OVERFLOW, 5 DIVZERO, 6 BOUNDS, 7 OOM. big32 prints the
  full 30-register dump over UART; native x86_64 prints the partial
  dump (rip, rbx, rbp, r12-r15, rsp) to stderr via a raw write
  syscall. A string literal as the fail()/assert() message is now
  exempt from the freestanding heap rejection (both compilers).
  Own test tests/test_crashdump_v1.py 109/109 ALL PASS both
  compilers; demo examples/crashdump_demo.fg. `-ffreestanding` is
  now passed for freestanding builds (both compilers). Follow-ups
  stay open: trap-fault dump, freestanding backtrace.

- Sprint Day 4 control-flow libraries, Top-500 #63, #64, #65, #66,
  #68, #71, #73, #127, #128, #342, #345 (24 Nov 2026, libs-only):
  eleven pure-Qasida libraries, no compiler change, no new syntax.
  #63 iflet.fg: iflet_ok over Result<int, str>, iflet_some over
  Option<int>, wl_step while-let returning the count consumed (the
  direct `next: fn(int) -> Option<int>` step is unbuildable — both
  compilers fail the fn typedef for a generic-struct return — so
  the step is split into has_next + next_value). #64 guard.fg:
  guard_true/guard_false/guard_positive/guard_ok returning
  Result<int, str> so the caller early-returns via `?` (a library
  cannot early-return from the caller). #65 matchguard.fg:
  mg_match_int predicate-dispatch over (value, predicate, action)
  tables (first match wins, fallback otherwise). #66 foreach.fg:
  fe_each over iter.fg Iter values and fe_each_str over string
  chars, plus fe_map_iter via hof.fg map. #68 repeatwhile.fg:
  rw_run/rw_until over fn values with state in a caller-owned
  shared [int] buffer (closures capture by value; captured scalars
  are read-only in v1). #71 ifexpr.fg: eager ite_int/ite_str/
  ite_bool plus lazy ite_lazy_* over fn values (lazy calls only the
  chosen branch). #73 loopelse.fg: le_run(body, on_else) with body
  codes 0=continue, 1=break, 2=done-cleanly; on_else runs only on
  clean completion. #127 dict.fg: string-keyed Dict as parallel
  key/value arrays (copy-on-write) plus DictStr. #128 comp.fg:
  comp_range_map / comp_filter_map / comp_range_filter on hof.fg
  map/filter. #342 multireport.fg: MultiError aggregation with
  mr_render and mr_json via errors_to_json (#341); library-side
  only, does not hook the checker. #345 snippet.fg:
  render_snippet_ctx / render_error_ctx on errrender.fg (#54) with
  before/after context lines and a "(+N more lines)" note for spans
  past the line end. Own tests 18/18–26/26 ALL PASS both compilers
  per item (all re-run by the coordinator); ASan program-side 0
  leaks except #64 (demo 3B/3, probe 1B/1 — a pre-existing `?`
  unwrap leak, 1 byte per Ok Result unwrap in both compilers).
  Full suite hosted 109/115, python 106/116 (6 known big32 in both;
  never now passes both modes; the 3 standing python extras —
  move_branch_field, useaftermove, noheap_freestanding — are
  Python-vs-hosted divergences in concurrent in-flight #60 tree
  edits, not this slice's).

- Inferred error sets, Top-500 #50 (24 Nov 2026, sprint): for every
  function returning `Result<T, E>` where E is an enum, the checker
  now computes the set of E-variants it can produce (own literal
  Err-returns, `?`-propagated callee sets, directly returned callee
  Results, enum-typed locals), by a second checker pass with a
  worklist fixpoint over the call graph — and a `match` on a value
  with a known inferred set is exhaustive over that set, not the
  whole enum. No new syntax, no codegen change, no new runtime
  behaviour. A function that only ever fail()s has an EMPTY
  error-set; a match on an empty set needs zero arms. Extra match
  arms are permitted. New flag `qasida check --dump-error-sets`
  prints one line per analysed function to stderr after checking.
  v1 limits: generic functions narrow per-instantiation under
  Python only (hosted infers TOP for generic callees); a `?` whose
  error type mismatches the enclosing return is rejected by Python
  but accepted by hosted (widens to TOP, pre-existing divergence);
  Python rejects enum/Result-typed struct fields (pre-existing);
  hosted check is ~2x slower on big files (selfhost_check.fg 2.7x,
  over the flag). Own test tests/test_errsets_v1.py 75/75 both
  compilers; full suite 97/104 both modes (7 known big32).

- try/catch across a module boundary, Top-500 #48 (23 Nov 2026,
  sprint): new builtin `try_call(f, ...)` returning `Result<R, str>`,
  f a bare foreign function name (defined in a different .fg file
  from the caller), v1 arity 0-or-1 argument, fail()-only. A guarded
  call that fail()s returns Err(message) and the program continues;
  success returns Ok(value); `?` propagates. Only fail() is caught:
  runtime faults (bounds, overflow, div-by-zero, OOM) and assert
  stay fatal via forge_fail, untouched. In a --debug build a caught
  failure still prints its backtrace, and the catch path truncates
  the backtrace stack so a later failure's trace shows only its own
  frames. Nesting ships (handler stack, cap 32); try_call inside a
  spawned task works and panicked_tasks() stays 0; a task spawned
  inside a guarded call is NOT caught (#44 behaviour). Mechanism: a
  thread-local setjmp/longjmp handler stack in the native preamble
  (ForgeHandler: jmp_buf + volatile char *msg + bt_depth/bt_dropped);
  the fail() lowering checks the handler first (copies the message
  into the handler slot and longjmps — no print, no panicked_tasks
  bump, no exit), else today's behaviour byte-identically;
  forge_fail untouched. Requires import "result.fg". Named
  rejections: same-file callee, closure/fn-typed-variable/method
  callee, generic or void callee, no Result import, arity outside
  0-or-1, --freestanding, --target big32, --target wasm. Own test
  tests/test_trycatch_v1.py 68/68 ALL PASS both compilers; demo
  examples/trycatch_demo.fg. Gates 23 Nov (live binary rebuild 1,
  md5 125537498a7a0f584a6cec28149ece2d): emit comparison 12/12;
  bootstrap 7/7 byte-identical; parity 124/124; corpus 99/99;
  regression 62/62; fuzz 102/102 both modes + fv 56/56 + closure
  66/66 + fs 56/56 + tc 38/38; full suite 95/102 hosted + 95/102
  Python (7 known big32); ASan compiler-side clean; ASan
  program-side demo clean, unwind leak measured 60 bytes in 3
  allocations (identical debug/release); benchmarks tick q_safe
  3566 us, matmul q_safe 17704 us — no regression attributable to
  #48 (old #47 binary measures identically on this VM today).
  v1 limits: on the Err path the callee's owned locals and fresh
  argument temps leak (measured 60 bytes / 3 allocs), and defers in
  the guarded call do not run.

- Hosted generic-call refcount fix (23 Nov 2026): a generic function
  call returning a struct, array or closure leaked under the hosted
  compiler only (Day 3's errlog demo: 112 bytes in 7 allocs). Root
  cause: the hosted checker does not rewrite generic call names to
  mangled instantiation names (unlike Python's checker), so the hosted
  freshness predicates (cg_is_fresh_struct / cg_is_fresh_array /
  cg_is_fresh_fn) looked the unmangled template name up in the
  function table, missed, and the receiving site emitted an extra
  unbalanced ownership inc (forge_arr_inc on the returned struct's
  array field, forge_arr_inc on a returned array, forge_closure_inc
  on a returned closure's env). Fix mirrors the cg_is_fresh_str
  pattern: fall back to the infer map, which holds the substituted
  return type. Minimal probes before the fix — generic struct 44
  bytes in 4 allocs, generic [str] 8 bytes in 1 alloc, generic
  capturing-lambda return 24 bytes in 1 alloc, all hosted-only,
  Python clean; after the fix all four probes are leak-free under
  ASan and hosted emit is byte-identical to Python's on the repro.
  Own test tests/test_generic_inc_fix_v1.py 24/24 ALL PASS both
  compilers (incl. ASan runs); bootstrap 7/7 byte-identical; parity
  124/124; corpus 99/99; regression 62/62; fuzz 102/102 both modes
  + fv 56/56 + closure 66/66 + fs 56/56; full suite 94/101 hosted +
  94/101 Python (7 known big32 pre-existing failures in both).
  Python compiler unchanged; errlog.fg stays de-genericized.

- Panic vs recover boundary, Top-500 #44 (21 Nov 2026, pipeline
  run — implemented in both compilers; gates passed 22 Nov 2026,
  Sprint Day 2, tree stable after the closures slice): fail() on a
  spawned task's thread ends just that task (prints "qasida: task
  panicked: <msg>", counts one panic, exits the thread); siblings
  run to completion and the scope join proceeds normally. New
  builtin panicked_tasks() -> int reads the count after a join, so
  a program can recover (branch, retry, report, continue). fail()
  on the main thread is unchanged (exit 1). Own test
  tests/test_panic_recover_v1.py 41/41 ALL PASS under both
  compilers; demo ASan-clean under both; fresh hosted binary
  bootstrap 7/7 byte-identical. v1 limits, stated: forge_fail
  runtime faults (bounds, overflow, div-by-zero, OOM) still kill
  the process even in a task; a panicked task's owned locals are
  not freed (measured 32-byte leak for an allocating failing task
  under LeakSanitizer); the panic message is printed, not
  retrievable. Gates 22 Nov (live binary rebuild 5): own test
  41/41 both compilers; parity 124/124; corpus 99/99; regression
  62/62; fuzz 102/102 both modes + fv 56/56 + closure 66/66;
  full suite 79/86 hosted + 78/86 Python (7 known big32
  pre-existing failures in both; Python run_tests.py scope_demo
  fast flake, 7/8 reruns clean). Catalog marks #44 [HAVE].

- Error codes as enums, Top-500 #46 (22 Nov 2026, Sprint Day 2
  gates run, both compilers): typed errno-style errors for
  syscalls. New builtin last_errno() -> int reads the code of the
  most recent failed write (0 if none); new fallible read builtins
  try_read_file(path) -> Result<str, int> and try_read_bytes(path)
  -> Result<[int], int> (fopen failure returns Err(errno), success
  returns Ok(content)); library forge_lang/stdlib/errcode.fg with
  enum ErrCode (Success, NotFound, PermissionDenied, AlreadyExists,
  IsADirectory, NotADirectory, InvalidArgument, Interrupted,
  NoSpace, ReadOnlyFs, TooManyOpen, BrokenPipe, ConnectionRefused,
  TimedOut, Unknown) + err_from_code / err_code / err_name /
  err_message + read_file_err / read_bytes_err / write_file_err /
  write_bytes_err. Own test tests/test_errcode_v1.py 56/56 ALL PASS
  under both compilers; demo ASan-clean under both. Gates 22 Nov
  (live binary build 4): bootstrap 7/7 byte-identical; parity
  124/124; corpus 99/99; regression 62/62; fuzz 102/102 both modes
  + fv 56/56 + closure 66/66; full suite 80/87 hosted + 80/87
  Python (7 known big32 pre-existing failures in both, no flake);
  ASan compiler-side fuzz 102/102 + 56/56 + 66/66, zero sanitizer
  reports. v1 limits, stated: read_file stays process-fatal (no
  sentinel change — breaking, needs Jayant's word); a failed write
  records errno but a later success does not clear it; concurrent
  failing tasks race on last_errno; bookkeeping mallocs can still
  forge_fail under true OOM; no http_get/mmap errno path; no
  retryable/fatal classification (#59), no inferred error sets
  (#50). Catalog marks #46 [HAVE].

- Filesystem builtins + builtin-argument temp leak fix, Top-500
  #181/#187/#188/#189/#190 (22 Nov 2026, libs-only sprint week,
  both compilers): 14 thin libc builtins (mkdir, readdir,
  try_readdir, rename, symlink, readlink, try_readlink, chmod,
  chown, stat_mode, stat_uid, stat_gid, is_dir, str_compare) +
  libraries dirs.fg (#181, sorted dir_list), atomicfile.fg (#187,
  write-temp-then-rename), links.fg (#188, Result<str, int>
  link_read), fileperms.fg (#189, typed ErrCode results), walk.fg
  (#190, sorted recursive walk + walk_files). The slice was blocked
  on a pre-existing general compiler leak — builtin call lowerings
  never freed fresh str/array argument temps — fixed in-slice with
  a shared helper (_builtin_call / cg_builtin_call) that binds fresh
  args to named temps and frees them after the call, covering all
  builtin lowerings + try_* conditional frees + push/literal/enum
  skip-copy + eprintln/fail/assert msg binding + for-over-fresh-
  array free + str BinOp +/==/!= + str IndexAssign (value-temp-
  first; a free-before-eval UAF found by fuzz seed 1). Own test
  tests/test_filesystem_v1.py 96/96 ALL PASS under both compilers;
  fs fuzz 56/56. Gates 22 Nov (hosted rebuild 5, md5
  ee7d269849e05f365b2d34f288c0c0d5): bootstrap 7/7 byte-identical;
  parity 124/124; corpus 99/99; regression 62/62; fuzz 102/102
  both modes + fv 56/56 + closure 66/66 + fs 56/56; full suite
  82/89 hosted + 82/89 Python (7 known big32 pre-existing failures
  in both, no flake); ASan compiler-side fuzz 102/102 + 56/56 +
  66/66 + 56/56, zero sanitizer reports; ASan program-side 18/18;
  parent zero-fs-code probe rc=0, zero leaks (was 42 bytes / rc=1);
  fmt 14/14; benchmarks tick q_safe 2412 µs, matmul q_safe 13299 µs
  (no regression). v1 limits, stated: no inotify (#183 still GAP);
  rename across filesystems fails EXDEV; chown needs privilege;
  Index into a fresh array/struct and FieldAccess on a fresh struct
  still leak; enum scope-end freeing and match-arm binding freeing
  still leak (torture program's only remaining leaks: 24 bytes in
  2 allocations, down from 1121 bytes in 70 pre-fix); a return
  inside a for-over-fresh loop leaks the iterable. Catalog marks
  #181/#187/#188/#189/#190 [HAVE].

- Backtraces on fail in debug builds, Top-500 #47 (22 Nov 2026,
  libs-only sprint week, implemented in both compilers; gates
  passed, live binary rebuild 2 md5 d9b3269867ef7d1c9bb45417e06e3374):
  `build --debug` prints a native backtrace on fail() (main thread
  and spawned tasks — the task's chain only, panicked_tasks() counts
  it), runtime faults via forge_fail (bounds, overflow, div-by-zero,
  OOM), and assert failure; release builds print the fail message
  only, byte-identical to today's output. Mechanism: a thread-local
  shadow stack in the preamble (ForgeBtFrame, cap 1024, balanced
  drops), not C backtrace()/execinfo.h — push at function entry,
  per-statement forge_bt_setline(N) stamp, explicit exit pops; frames
  print innermost-first as ` N: <fn> at <file>:<line>`. The hosted
  driver implements --debug (was deferred with an explicit
  rejection); debug bit added to the Step-6 cache key; named
  rejections for --debug + --target big32/wasm, --freestanding,
  --shared. Hosted per-function file via the loader's (name, file)
  pairs (impl methods as Struct__method; generic instantiations
  resolve to their template) — imported files named correctly
  (hosted dbg_demo debug C has 12 `stdlib/dbg.fg` matches). Own test
  tests/test_backtrace_v1.py 45/45 ALL PASS under both compilers;
  demo examples/backtrace_demo.fg. Gates 22 Nov: bootstrap 7/7
  byte-identical (ulimit -s 65536); parity 124/124 agree + 124/124
  byte-identical; corpus 99/99; regression 62/62; fuzz existing
  102/102 hosted + 102/102 Python, fv 56/56, closure 66/66, fs
  56/56; full suite 83/90 hosted + 82/90 Python (7 known big32
  pre-existing failures in both; Python run_tests.py scope_demo
  flake — known println-interleaving class, 4/4 direct reruns
  clean, flake stands); ASan compiler-side fuzz 102/102 + 56/56 +
  66/66 + 56/56 under the bt ASan binary (md5
  8e94b9b7cbed0e2b3917db482a220ed9), zero sanitizer reports; ASan
  program-side debug==release, 0 report lines; fmt 5/5 idempotent;
  benchmarks tick q_safe 2365 µs, matmul q_safe 13231 µs (no
  regression vs fs r5: 2412 / 13299). v1 limits, stated: hosted
  spells imported files relative where Python absolutizes — same
  file, different spelling; run stays release-only; no backtraces
  for fail_compile/check-time errors; no backtrace() builtin
  (printed, not retrievable). Catalog marks #47 [HAVE].

- PNG decoder v2 (21 Nov 2026): a REAL general PNG decoder in pure
  Qasida, closing the "PNG/JPEG NOT supported" honest gap for PNG
  (JPEG still needs a DCT decoder — still out of scope, stated).
  `zl_inflate` in `stdlib/zlib.fg` decodes any zlib stream —
  stored, fixed-Huffman and dynamic-Huffman DEFLATE blocks — and
  returns [] on corrupt input instead of failing; `stdlib/pngdec.fg`
  decodes all five filters, color types 0/2/3/4/6 at bit depths
  1/2/4/8 (sub-byte palette/gray unpacked), Adam7 interlace, and
  tRNS transparency, to RGBA. Verified byte-exact against PIL on
  20 fixtures (all color types, all filters, stored/fixed/dynamic
  blocks, interlaced, tRNS, 64x64 photo) under BOTH compilers,
  plus the inflate demo on 5 streams; `pd_decode` keeps its v1
  signature ([w, h, r, g, b, ok], 1x1 RGB) and now accepts any
  DEFLATE block type. Out of scope, stated: bit depth 16, APNG
  animation (decodes to the default image), chunk CRC checks
  (Adler-32 IS verified). New: `examples/pngdec2_demo.fg`,
  `examples/pngdec2_test.fg`, `examples/zlinflate_demo.fg`,
  `tests/test_pngdec2.py` (0 failures), `tests/fixtures_png/`.
  Note: `forge.py fmt` strips file-leading `//` comments, so
  `fmt --check` differs on these files as it already does on
  `checksum.fg`/`gzip.fg` — fmt was NOT run on them.

- Public Qasida registry is live (read-only static host):
  https://themythofsisyphusjayant.github.io/RED-MOON-/registry-static/
  — 30 packages, all 0.1.0, generated by
  `tools/make_static_registry.py` into `registry-static/`
  (`packages.json` + `packages/<name>/<version>/<file>.fg`),
  served by GitHub Pages (already enabled; no new account, no
  spending). Clients: `qasida pkg list-static <url>` and
  `qasida pkg add-static <url> name@ver` — verified end to end
  from a clean consumer (vendored file byte-identical, import
  + run of `luhn_valid` returns true). Honest limits, verified
  the same day: `add-remote` does not work against static files
  (its URL scheme needs one path to be both a JSON file and a
  directory — the filesystem refuses), and `publish-remote`
  does not work against static files (no POST); publishing to
  the public registry is via git (see `registry/README.md`
  "Republishing"). `publish-remote` with a token remains
  verified against a local dynamic server (publish lands,
  missing token 401, duplicate version 409, `add-remote`
  byte-identical).

## 2.3.0 — 16 Nov 2026

- Quant-latency phase COMPLETE (Fix 1, Fix 2, Fix 3), each verified to
  the full bar (bootstrap 7/7 byte-identical, corpus 99/99, regression
  62/62, fuzz 86/86 both modes, parity 96/96, suite PASS both modes).
  Fix 1: bounds-check hoisting (B1) + range analysis (B2) + overflow
  narrowing (B3) — order-book bounds checks 20 → 4, then the last 4
  gone under Fix 2. Fix 2: overflow narrowing extended to builder-loop
  bounds/increments, loop guards moved before the rep loop — matmul at
  `-O3 -march=native` ~69k → ~13k μs/20 reps (7.3x, checksum 517008).
  Fix 3: `-march=native` is now the safe-mode default, with
  `--portable` reproducing the old `-O2` behaviour exactly. Final
  safe-mode numbers (median of 5, vs C `-O3`): order-book ~1.03–1.08x
  (tied), tick 3.71x, Black–Scholes 0.91–0.98x (tied), Monte Carlo
  0.92–1.01x (tied), matmul 2.09–2.14x, alloc 1.09–1.12x; fast mode
  ties or beats C everywhere. Honest limit: safe-mode matmul stays
  ~90–95k μs/20 reps (scalar) — the vectorization win is `-O3` only;
  the `-O2` blocker is buffer provenance (push-built arrays), a bigger
  redesign, not fixed here.
- Trig builtins `sin(x: float) -> float`, `cos(x: float) -> float`,
  `tan(x: float) -> float`, lowering directly to libm (quant/trig).
  Same shape as sqrt/exp/log: one float argument, one-message
  checker error otherwise. Freestanding and big32 reject them like
  the other libm builtins; WASM rejects them with the generic
  unsupported-call error. New demo `examples/trig_demo.fg` plus
  `tests/test_trig_v1.py`, and a Box-Muller Monte Carlo variant
  (`quant/mc_boxmuller.fg`) that the builtins unblock. The trig demo
  is byte-identical to the C reference (13 values, max diff 0.0);
  Box-Muller Monte Carlo mean 0.0114 / stddev 1.0008 vs Acklam
  -0.0029 / 1.0066.
- Daily library batches 13–16 Nov 2026 (40 new stdlib modules, all
  verified under both compilers): 13 Nov aes-lite, async-lite,
  channels, datetime, shell-utils, canvas, font-plus, frames-fast,
  huffman, tablestore; 14 Nov apimock, feedreader, mdhtml, propgen,
  randext, regexfull, strutils, tarball, unittest, workerpool;
  15 Nov bandits, gym, metricstext, tracking, linearmodels, svm,
  clustering, modelselect, summarize, ner; 16 Nov xgboost-lite,
  lightgbm-lite, keras-lite, torch-data, transformers-lite, image-io,
  detection-lite, segmentation-lite, agents-lite, ppo-lite.

## 2.2.0 — 12 Nov 2026

- Compiler speed program (Steps 2–6), each step verified to the full bar
  (bootstrap emit 7/7 byte-identical, corpus 99/99, regression 62/62,
  CLI parity 68/68, full suite hosted == Python, run_tests.py PASS).
  Cold-compile speed vs 2.1.0 (median emit): medium program 6.77x,
  check-wrap (5,254-line checker) 12.28x, codegen-wrap (6,898-line
  codegen) 16.42x. The hosted compiler now runs within 1.55x / 3.52x /
  4.62x of the Python compiler on those three — it was ~10x / ~44x /
  ~76–82x slower in 2.1.0. Steps: (2) real hash map + integer node-ID
  keys in inference; (3) no-copy structs in codegen; (4) hash-indexed
  codegen tables (plus a stack-overflow fix: the codegen state moved
  into one heap array); (5) each import lexed+parsed exactly once;
  (6) incremental compilation, Slice A — a whole-program emitted-C
  cache.
- Warm re-compiles are now effectively instant: the Step 6 cache stores
  emitted C under /tmp/qasida_cache/, keyed on program + dependency
  hashes (re-hashed on every lookup; any doubt means a full rebuild),
  so a warm re-compile takes ~0.1s (medium 0.004s, check-wrap 0.032s,
  codegen-wrap 0.089s — 154x / 196x / 303x vs Step 5 cold).
  Correctness note: the cache is keyed on program+dependency hashes,
  a cleared /tmp only costs a cold recompile, and the emitted C is
  byte-identical to a full rebuild. The cache is ephemeral (VM
  restarts wipe /tmp); cold compiles are unchanged vs Step 5.
- The 7 suite fails are the known ones: run_big32_tests.py (iverilog
  missing) plus test_never_v1, test_opaques_v1, test_readonly_v1,
  test_sizedarrays_v1, test_sizedunif_fix, and test_top500_batch1.
- The from-scratch OS moved out of this repo into
  [MOON-OS](https://github.com/themythofsisyphusjayant/MOON-OS):
  `examples/os/` (169 `.fg` + README.md) and `tests/test_kernel_*.py`
  (126 files) deleted here, along with the OS-app tests
  (`tests/test_os_apps_native.py`, `tests/test_daily_20261112_os.py`),
  the OS half of `tests/test_daily_20261111.py`, the JalOS demo block
  in `tests/run_tests.py`, and `tools/check_jalos_sync.py`. The
  compiler side stays: freestanding mode, `ecall`/`ecall3`, and the
  freestanding selfhost corpus. Post-removal suite (12 Nov 2026,
  `blackmoon-iso/os-removal/` logs): 59 files, **52 pass / 7 fail
  under hosted AND under Python, identical fail set** (run_big32 +
  the 6 pre-existing big32-only cases); `run_tests.py` PASS in both
  modes (238s hosted, 246s Python). The 10 fails that vanished vs
  Step 6's 170/17 are the 9 deleted kernel tests + run_tests.py.

## 2.1.0 — 11 Nov 2026

- Self-hosted compiler is now the DEFAULT: `qasida` / `forge.py`
  dispatch to the hosted compiler (bin/qasida-hosted, built from
  examples/selfhost_cli.fg) on the proven CLI surface; the Python
  compiler stays the reference and the fallback
  (`--python` / `QASIDA_COMPILER=python`). Minor bump, not 3.0.0:
  the switch-over is a new feature (self-hosted compiler as
  default), not a breaking language change — the command name,
  error prefix and language surface are unchanged since 2.0.0.
  Verified bar on the 2.1.0 binary: full suite 168/16, identical
  to the Python baseline (same 16 fails — iverilog-missing +
  big32-only cases — zero hosted-only divergences), corpus 99/99,
  regression 62/62, CLI parity 68/68, bootstrap emit 7/7
  byte-identical, run_tests.py PASS.
- PyPI wheel now ships the hosted compiler: forge_lang/bin/
  qasida-hosted (Linux x86_64, byte-identical to bin/qasida-
  hosted) is included in the wheel, and the installed `qasida`
  command uses it via forge_lang/launcher.py, which mirrors
  forge.py's dispatch rule exactly (73/73 argv shapes agree).
  On any other platform, or if the binary is missing, it falls
  back to the Python compiler with a warning on stderr.
- Speed (hosted vs Python, same machine, median of 3): hosted
  starts ~50x faster (binary 0.002s vs Python 0.115s) and wins on
  small files (~3.5x on a 20-line program; the 96-file small
  corpus compiles in 3.9s vs Python's 11.3s) — but is ~10x slower
  on a 255-line program, ~44x slower checking the 5,254-line
  checker (80s vs 1.8s), and ~76–82x slower on the 6,898-line
  codegen (emit 437s vs 5.8s). No optimization in this release:
  the speed program (real hash map, stdlib caching, integer
  node-ID keys, no-copy structs, incremental compilation) is
  queued after the release.

## 2.0.0 — 7 Nov 2026

- Renamed to Qasida. The command is now `qasida`, the PyPI package is `qasida`, and the runtime error prefix is `qasida:`. The version is bumped to 2.0.0 because the command name and error prefix are breaking changes. Technical names (`forge.py`, `forge_lang`, `.fg` files, RED-MOON-) are unchanged, so existing programs keep working.

- Daily batch 7 Nov 2026 (verified, pushed 7 Nov 2026
  14:10 IST as 210ad252, tag v1.5.0 + GitHub Release): 10 OS kernels (relay 1/4, stepper 200/120, oled
  128/64, gps 2861/7, ble 72/2, sdcard 8192/2048, loadcell
  512/12, color 255/128, gesture 3/94, fingerprint 97/5 —
  each a freestanding big32 kernel with a model test:
  exact UART transcript, halted, final memory word) and
  10 stdlib geometry modules with demos verified by
  `qasida run` (heptagon 100/35, octagon 125/40, nonagon
  150/45, decagon 200/50, torus 360/360, hemisphere
  250/225, prism 60/94, tetrahedron 64/32, octahedron
  27/27, sector 900/9000; integer-scaled formulas, same
  convention as pentagon/circle). Full suite PASS (log
  forge_suite_daily_20261107_31670.log).
- Zeroing on free (Top-500 #35, v1, default-on):
  every heap buffer the native runtime frees is zeroed
  before free() — arrays, strs, read_bytes temp, HTTP
  recv buffer, spawn thread args. No new syntax; native
  only in v1.
- Pool allocators (Top-500 #37, v1): fixed-size object
  pools for drivers, pure Qasida
  (forge_lang/stdlib/pool.fg, no compiler change).
  One pool serves one fixed object size (an int slot
  in v1), never grows, alloc is O(1) through a separate
  free stack, and out-of-memory is a value (-1). A
  freed slot's value is never clobbered by a
  next-pointer (unlike #22's intrusive freelist), and
  an occupancy bitmap makes double-free and
  use-after-free detectable: pool_free / pool_set /
  pool_get on a free or out-of-range slot return false
  and leave the pool unchanged. Freed slots are zeroed,
  so reuse never leaks the old value. Verified by
  tests/test_pool_v1.py ALL PASS (18 checks: demo,
  alloc order, full -1, double-free, LIFO reuse,
  reset, cap 0/negative, cap 1, bad slots, neighbours,
  set-on-free; fmt idempotent; big32/WASM reject with
  a named error; ASan clean). Native only in v1:
  big32/WASM reject tuple programs.
- Stack-usage diagnostics (Top-500 #38, v1): new `qasida stack
  <file.fg>` subcommand reports the max stack frame size per
  Qasida function from real `cc -fstack-usage` data at -O0, with
  a warning when a frame exceeds the 2048-byte kernel frame
  budget (default limit, `--limit N` overrides it). Generic
  instantiations, methods, freestanding main, and never-emitted
  functions are labelled honestly; runtime helpers are
  summarized. Verified by tests/test_stackusage_v1.py ALL PASS
  (14 checks; ASan clean). Native only in v1: per-function
  frames at -O0, warn-only, no call-chain depth yet.
- No implicit heap allocation in freestanding mode (Top-500 #39,
  v1): the rule is enforced at compile time, in the checker,
  with a named error for the first heap value — any expression
  whose type is heap-backed (str, any array incl. sized, a
  struct/enum/tuple carrying one) is rejected, and push() is
  rejected outright. Plain structs are stack values: a program
  using only int fields builds and runs freestanding, and its
  emitted C contains no malloc, free, or memset. Verified by
  tests/test_noheap_freestanding_v1.py ALL PASS (40 checks;
  ASan clean). Full suite PASS (log
  forge_suite_noheap_10321-6909.log). V1 limits: dead
  declarations naming heap types still declare; sized arrays
  stay rejected.
- Use-after-move checking (Top-500 #40, v1): checker-only
  closing of five holes in the move checking (#27 v2 already
  rejected the direct uses) — push() and index-assign through
  a moved array, whole-value use of an intermediate struct
  path after a nested field move, a while condition the body
  moves, and moving a for loop's iterable in its body. Each
  hole was confirmed as a real heap-use-after-free under
  AddressSanitizer before the fix. Also fixed: assigning a
  whole intermediate struct now revives a moved field under
  it. Verified by tests/test_useaftermove_v1.py ALL PASS
  (demo, 11 run cases, 14 rejection cases; ASan clean).
  Full suite PASS (sole failure the known scope_demo
  println-interleaving flake, 4/4 clean on direct rerun; log
  forge_suite_useaftermove_10671.log). V1 limits: field moves
  in loops still report the v2 message first.
- Pinning / immovable values (Top-500 #34, v1):
  `pin(x);` marks an owned binding immovable for the
  rest of its scope — any whole-value use (let, call
  argument, return), move(x), a move of one of its
  fields, reassignment, or push is a checker error,
  while in-place field/index writes, scalar field
  and element reads, len/refcount, and for-iteration
  still work. Pinning joins path-sensitively over
  branches, loops, and match arms (pinned on any
  path counts after the join), like move v2; native
  codegen emits nothing for the statement. Native
  only; big32/WASM reject pin programs with a named
  error. Limits (rejected with named errors): pin
  needs a variable, not a field; pinning a struct
  with a drop method; indexing a pinned string.

## 1.5.1 — 7 Nov 2026

- PyPI packaging rework (no language change): the
  compiler is now a real installable package. The CLI
  moved from forge.py into forge_lang/cli.py
  (`qasida = "forge_lang.cli:main"`; forge.py is a
  thin shim, `python3 forge.py ...` still works, and
  VERSION stays importable from it). The standard
  library moved from repo-root stdlib/ into
  forge_lang/stdlib/ and ships as package data, so an
  installed `qasida` finds its stdlib; the compiler
  looks in-package first and keeps the old repo-root
  stdlib/ as a legacy fallback. setup.py and
  bin/qasida-pip are deleted (the old data_files
  install under share/qasida is gone); packaging is
  fully in pyproject.toml with the version read from
  forge_lang/__init__.py:__version__ (single source
  of truth). MANIFEST.in ships examples/ and docs/ in
  the sdist. .github/workflows/release.yml builds the
  wheel + sdist, publishes to PyPI, and creates the
  GitHub Release on every v* tag (needs the
  PYPI_API_TOKEN secret; the file itself cannot ride
  the Contents-API push, it lands with a git push).
  Docs, the CI formatter check, and the web playground
  now point at forge_lang/stdlib/.

## 1.5.0 — 6 Nov 2026

- Allocation failure as a value (#36, 7 Nov 2026):
  new builtin try_alloc(n: int) -> Result<[int], str>,
  native-only in v1: Ok with a zero-initialised [int]
  array via calloc, Err("out of memory") when calloc
  returns NULL (verified with try_alloc(2^60) = 2^63
  bytes), Err("bad size") for n < 0, Ok empty for
  n == 0. Works with `?` propagation (an Err reaches
  the caller as a Result). Requires import "result.fg";
  big32/WASM reject it with a named error. Limits:
  [int] only, no fallible implicit allocations, and
  the tiny bookkeeping mallocs (refcount, error-string
  copy) can still forge_fail — only the big calloc is
  fallible.

- Move semantics v2 (fix track, #27 extension):
  moves in branches and loops now work via a
  runtime moved flag per owned variable, with
  path-sensitive checker joins (a use after a
  conditional move is a checker error until
  reassignment revives the variable; a second
  loop move fails at runtime instead of
  transferring a freed buffer), and field moves
  now work in straight-line code (move(s.field)
  transfers that field; sibling fields stay
  usable, the whole struct and the moved field
  do not, assigning the field revives it).
  Limits, rejected with named errors: field
  moves in branches/loops (need per-field
  runtime flags) and moves of for-loop
  variables (borrowed views). Native-only;
  big32/WASM still reject move programs.

- mmap grow + word-width access (fix track, #31
  extension): mmap_grow(m, new_len) extends the
  mapped file with ftruncate and remaps it under
  the same id, returning the new length (grow-only;
  a smaller or equal size fails with a named
  error), and mmap_get32/mmap_set32 read and write
  a 32-bit little-endian word at a byte offset
  (zero-extended, like peek32; a word crossing the
  end fails with "mmap index out of bounds").
  Native-only; big32/WASM still reject mmap
  programs.

- Fix: struct-array push copy-on-write (fix track):
  the per-struct forge_<T>_push helper realloced a
  shared buffer in place — a two-sided push read
  a[2].x == 9 where 4 was expected and ASan reported
  a double-free in realloc. It now detaches first,
  mirroring the scalar helpers: fresh buffer, copy
  slots gaining ownership of their fields each
  (str fields deep-copied, array fields inc'd),
  drop this holder's count on the old buffer. The
  fix track is now complete (all 7 items).

- Daily batch 6 Nov 2026 (unpushed — push
  authorization spent): 10 OS sensor kernels
  (hall 512, pir 1, ph 70, tds 320, flow 12,
  level 80, current 15, voltage 330, power 99,
  encoder 360; each freestanding big32, exact
  UART transcript, halts, final memory word)
  and 10 geometry libraries (sphere, cone,
  cylinder, pyramid, ellipse, trapezoid,
  parallelogram, rhombus, hexagon, pentagon;
  pure Qasida, pi ≈ 3, demos exact). Full
  suite PASS (log forge_suite_daily_20261106_16215.log).

## 1.4.0 — 3 Nov 2026

- Fix: C-helper param-consumption audit (batch-25 follow-up):
  write_bytes freed its array parameter while builtin callers
  transfer no hold — a sole-holder variable died with
  heap-use-after-free on later use, and a shared variable
  drove its refcount below the true holder count (both
  reproduced under ASan; batch 25 had only tested a fresh
  literal). Native gen_expr now wraps a non-fresh array
  argument in a temp with forge_arr_inc, exactly the
  user-function call pattern; fresh arguments pass as-is
  and are freed. All other str/array helpers audited clean
  by code reading + probes (file, read/write, mmap, split,
  join, substr, trim, parallel dot/matmul, http, refcount,
  weak_register). Documented, not fixed here: fresh heap
  string temps passed to a builtin and discarded leak, and
  weak_new on a fresh temp registers an entry that never
  dies — both need semantic follow-ups, not helper edits.
- Fix: type aliases inside sized-array spellings
  now expand (the batch-12 gap: "[N; 3]" reached
  later passes unexpanded and failed as an unknown
  field type; expand_aliases now expands the
  element part and keeps the literal length).
- Fix: nested empty array literals now work
  (`let x: [[int]] = [[]];`, mixed `[[], [1]]`,
  call args, assignment, tuples): the checker
  accepts types up to `[?]` holes in
  dynamic-array/tuple positions (never sized),
  and infer fills literal types from context so
  codegen never sees a hole. Bare holes and
  genuine mismatches still error.
- Fix: nested arrays as struct fields now work
  (`[[int]]` and `[Point]` fields): the typedefs
  were collected but emitted after the struct
  bodies, which hold array fields by value — the
  typedef lines now precede composite bodies
  (helpers still follow the bodies). Enum payload
  structs with nested-array payloads remain a
  documented residual.
- Fix: push to a shared nested array now
  copies-on-write (the batch-18 gap: the inline
  nested-array push path realloced the shared
  buffer in place, dangling the other holders and
  double-freeing at scope exit — reproduced as a
  tcache double free; the path now detaches first
  like the scalar push helpers, copying slots and
  gaining an inner reference each, so the free
  counts stay exact. Inner arrays stay shared by
  reference, as elsewhere).
- Fix: nested sized-array literals now unify
  (`[[1, 2], [3, 4]]` against `[[int; 2]; 2]` was
  rejected as `[[int]]`: the sized-literal check
  compared each element's inferred dynamic type
  against the sized element type instead of
  recursing; it now recurses into nested literals
  at any depth, and under a dynamic outer array
  with sized inner arrays, and infer assigns the
  sized type to inner literals. Precise count
  errors now fire at the offending level, and
  wrong inner sizes / element types are still
  rejected. Native only; big32/WASM keep their
  named sized rejections).
- Top-500 batch 1: binary/octal literals and digit separators
  (0b1010, 0o777, 1_000; malformed literals are compile errors)
  and the `continue` statement (native, big32, WASM, formatter;
  a for-loop continue still runs the increment).
- Top-500 batch 2: traits v1 — trait declarations, impl blocks
  (with or without a trait), method-call syntax with static
  dispatch, and checker-enforced trait conformance. big32 and
  WASM reject trait programs in v1 (no struct parameters /
  structs there yet); generic traits, trait objects, and
  generic bounds are later slices.
- Top-500 batch 3: type aliases v1 — transparent `type` 
  shorthands expanded in the checker before other checking,
  so they work on every backend for already-supported types.
  Chains, arrays, concrete generic instantiations, struct and
  enum aliases, and struct literals via bare-struct aliases
  are in; aliases take no type arguments.
- Top-500 batch 4: wrapping arithmetic (wrapping_add/sub/mul/
  neg, never failing, on native + big32 + WASM) and distinct
  newtypes v1 (`newtype UserId = int;`, cast-only crossings,
  same-newtype equality, native + big32 verified, WASM a
  later slice).
- Top-500 batch 5: union types v1 — `int | str` as a tagged
  value, wrapping at assignment/argument/return/struct-field/
  cast sites, narrowing through match arms named by member
  type, str-payload copy/free discipline; native verified,
  big32/WASM reject union programs in v1. Members are the
  four scalars in v1.
- Top-500 batch 6: opaque types v1 — `opaque Trait` as an
  existential over its implementations, tag-dispatched
  method calls/copies/frees; native verified, big32/WASM
  reject opaque programs in v1.
- Top-500 batch 7: fixed-width integers v1 — i8/i16/i32/
  u8/u16/u32/u64 as distinct scalars (i64 is int), fitting
  literals adapt, checked arithmetic and narrowing casts,
  struct fields; native verified, big32/WASM reject
  fixed-width programs in v1.
- Top-500 batch 8: sized arrays v1 — `[T; N]` as a distinct
  type from `[T]`, exact-count literals, push rejected,
  index/len/iteration like dynamic arrays; native verified,
  big32/WASM reject sized programs in v1.
- Top-500 batch 9: readonly views v1 — `readonly [T]` as a
  read-only handle (index/len/iteration work, push and
  index assignment rejected), mutable-to-view coercion
  within the same array kind; native verified, big32/WASM
  reject readonly programs in v1.
- Top-500 batch 10: never type v1 — `never` as the bottom
  type (never functions must diverge and cannot return,
  never values coerce to any expected type at value
  sites, diverging bodies satisfy the return rule);
  native verified, big32/WASM reject never programs
  in v1.
- Top-500 batch 11: checked float-to-int casts v1 —
  safe mode fails on out-of-range, NaN, or infinite
  floats; fast mode keeps the truncating cast; WASM
  already traps, big32 already rejects.
- Top-500 batch 12: tuple types v1 — `(T1, T2, ...)`
  with owned elements, flowing through let,
  assignment, arguments, returns, and struct fields;
  native verified, big32/WASM reject tuple programs
  in v1. Also: composite structs now emit in
  dependency order (forward struct references work)
  and the lexer treats numbers after a dot as tuple
  indices.
- Top-500 batch 13: local type inference v1 — an
  empty array literal infers its element type from
  a later constraining use (push, assignment,
  annotated let, call argument, return, struct
  field, field assignment); unconstrained literals
  fail with a clear message.
- Top-500 batch 14: first-class ranges v1 — lazy
  half-open `a..b` values of type `range`, with
  len / contains / start / end / sum methods and
  for-loop iteration; big32/WASM reject ranges
  in v1.
- Top-500 batch 15: void/unit consistency v1 —
  void is allowed only as a function or method
  return type; every other use fails in the
  checker with a clear message instead of
  invalid C. §1 Types/safety is now complete.
- Top-500 batch 16: defer v1 — `defer call();`
  runs at the enclosing block's exit, LIFO,
  including early returns, breaks, and
  continues; loop-body defers run each
  iteration. big32/WASM reject defer in v1.
- Top-500 batch 17: allocator-as-value v1 —
  stdlib/allocator.fg, pure Qasida: one
  Allocator struct passed explicitly to
  functions, in bump, freelist, and arena
  kinds; out-of-memory returns -1 as a value.
- Top-500 batch 18: arena allocation v1 —
  stdlib/arena.fg, pure Qasida: a growing
  region with mark/restore for temporary
  allocations. Also fixed two real ownership
  bugs: copy-on-write push on shared arrays,
  and field-assignment ownership for array and
  struct fields.
- Top-500 batch 19: reference counting v1 —
  a `refcount` builtin plus stdlib/rc.fg:
  shared ownership made observable, clone
  gains a holder, last drop frees.
- Top-500 batch 20: weak references v1 —
  a runtime weak table: weak_new registers
  without gaining a holder, weak_upgrade
  reports the current array while alive and
  (false, []) after the last strong holder
  drops.
- Top-500 batch 21: move semantics v1 —
  move(a) transfers the one hold instead of
  copying; the source is dead afterwards and
  any later use is a checker error.
- Top-500 batch 22: copy-on-write arrays v1,
  opt-in — stdlib/cow.fg: a Cow shares its
  buffer until a write (shared writer gets a
  private copy, sole holder writes in place).
  Marked partial: language-default CoW needs
  an explicit decision (it would break Rc's
  shared mutation).
- Top-500 batch 23: stack-allocated slices v1
  — stdlib/slice.fg: a stack header over an
  existing array's buffer, no copy, writes
  through, slicing composes.
- Top-500 batch 24: lifetime-ordered placement
  v1 — stdlib/lifetime.fg: shorts from the
  front, longs from the back, one reset frees
  all shorts while longs survive.
- Top-500 batch 25: memory-mapped files v1 —
  a runtime mmap table: open/get/set/close,
  writes land in the file itself. Also fixed
  two real leaks the demo exposed (read_bytes
  freshness, write_bytes param consumption).
- Top-500 batch 26: allocator-aware collections
  v1 — AVec over the #22 Allocator (one element
  per slot; bump stays exhausted after a pop,
  freelist reuses the freed slot; OOM is a
  value). Pure Qasida. Maps are the next
  slice, so #32 lands PARTIAL.
- Top-500 batch 27: destructor hooks v1 — a
  `drop` method runs when an owned binding dies
  (block/function end, return, break), before
  the free, via an owned copy; the receiver
  parameter itself never hooks (else infinite
  recursion). Native only.

## 1.3.0 — 31 Oct 2026

- Daily batch 31 Oct 2026 (10 OS kernels + 10 libraries, all
  verified by real runs): OS kernels, each a new freestanding
  big32 kernel with a model test (exact UART transcript,
  halted) — rng (LCG driver), beep (note table), rtc (HH:MM:SS
  app), editor (type/backspace), fm (file manager), paint (8x8
  framebuffer), mon (system monitor), bootmenu (app launcher),
  notes (notes app), pipe (byte-stream ring IPC). Libraries,
  each a new pure Qasida stdlib file with a demo verified by
  `qasida run` — uuid, retry-backoff, cli-table, progress,
  email-parse, tfidf, ical-lite, config, timers, changelog.
  Regression suite `tests/run_tests.py` passed.
- Language upgrade 30 Oct 2026: `ecall3(eid, arg0, arg1) -> int`
  (big32 only) — extension id in `a7`, arguments in `a0`/`a1`,
  result in `a0`. Proved by `examples/os/kernel_ecall3.fg` +
  `tests/test_kernel_ecall3.py` (exact transcript `2 / 141 / -2 /
  DONE`, halted; the 141 proves the second argument arrives in `a1`).
  (Both files moved 12 Nov 2026 to MOON-OS —
  https://github.com/themythofsisyphusjayant/MOON-OS.)
  Scope note: this is the three-register call; real SBI also uses
  `a6` for the function id, so exact firmware-SBI calls remain a
  future slice.
- Language upgrade 30 Oct 2026: hex integer literals (`0xFF`,
  `0x10000000`, uppercase `0X` also accepted) — lexer-only, so
  every backend and the checker see a plain int; a bare `0x` with
  no hex digit is a compile error. Proved by
  `tests/test_hex_literals.py` (native values + a big32 model
  kernel using `0x10000000` as the UART address).
- Daily batch 30 Oct 2026 (15 libraries, all pure Qasida with a
  demo each, verified by `qasida run`): fft (radix-2 + inverse,
  Taylor-series twiddles), mathex (erf, gamma), textwrap,
  difflib (LCS ratio — documented as not Python's SequenceMatcher
  ratio), slugify, markdown-lite (to text; HTML pending),
  toml (subset), ini, xml-lite, dotenv, pathlib (POSIX), url
  (parse/build/encode of the reserved set), compress (RLE only;
  Huffman/gzip pending), nlp-words (tokenize/stopwords/stem-lite),
  i18n-lite (two-locale catalog, plural-lite). Two bugs caught by
  the demos and fixed before push: mathex `sign` needed `mut`,
  slugify dropped uppercase letters. No kernel sims this day: a
  big32 diagnostic sim (privilege trace, then CSR-write trace)
  was running, so per the daily rules the OS track is reported
  short honestly instead of colliding with it.
- Daily batch 29 Oct 2026 (16 libraries, all pure Qasida with a
  demo each, verified by `qasida run`): numpy (flat row-major
  arrays, matmul, reductions), pandas (flat DataFrame, filter,
  sort, means), complex, fractions, statistics (mode, quantiles,
  IQR), checksum (crc32/fnv1a/adler32 over byte arrays),
  base64 + hex, semver (struct API — no int-to-string builtin
  exists yet), units, polynomials, optimization (gradient
  descent, least squares), fuzzy (Levenshtein), calendar
  (Zeller weekday), template ({{name}} rendering), color
  (hex/rgb/hsl), money (integer cents). Checksums cross-checked
  against Python; weekdays cross-checked against `date`.
- Daily batch 29 Oct 2026 (10 OS kernels, all freestanding big32
  verified on the Python big32 model with exact UART transcripts
  + memory checks): lifetime-ordered allocator (short pool freed
  by epoch reset, long pool survives), terminal command core
  (prompt/echo/backspace/dispatch over UART RX — the SOC2 window
  draw itself is still pending), shell v2 with digit arguments,
  page bitmap allocator, IPC ring queue, priority scheduler
  policy, filesystem v3 (delete + rename), network loopback
  checksum, calculator app, clock app. No SOC2 vvp sims were run
  this day: the big32 Linux continuation sim was running.
- Traps + firmware calls (Phase D of the freestanding track;
  see docs/FREESTANDING.md): csr_read/csr_write/csr_set/
  csr_clear (literal CSR numbers only), trap_handler hook
  (mtvec + full register save/restore stub + mret), ecall(eid,
  arg) SBI-call primitive; program end clears mtvec before
  halting. Checkpoint is ecall-driven (the model has no timer
  or SBI emulation) with exact UART transcript SCRTK.
- `--freestanding` build mode (Phase C of the freestanding
  track; see docs/FREESTANDING.md): native builds with
  `-nostdlib` and the program's own `_start` (raw exit_group
  syscall, main's return value = exit code); OS needs
  (files, sockets, threads, clock, args, print, libm, extern)
  are clean checker errors and strings/arrays are clean
  codegen errors; big32 runs under the same flag, WASM
  refuses it. `fail()` halts instead of exiting.
- Raw memory builtins `peek32`/`poke32` (Phase B of the
  freestanding track; see docs/FREESTANDING.md): volatile 32-bit
  load/store through a raw address — native via volatile pointer
  helpers, big32 via `lw`/`sw`, WASM rejects loudly. `peek32` is
  an expression, `poke32` is statement-only like `push`; both
  unchecked in every mode, by design. Proven by a big32 model
  run (UART byte write, status/RX reads, RAM round-trip) in
  `tests/test_peek_poke.py`.
- Bitwise operators `& | ^ << >> ~` on ints (first step toward a
  freestanding, bare-metal-capable language; see
  docs/FREESTANDING.md): C-like precedence, two's-complement
  `& | ^`, wrapping `<<`, arithmetic `>>`, shift counts masked
  (0..63 native/WASM, 0..31 big32). Native, WASM, and big32
  backends; `tests/test_bitwise.py` covers all three plus
  checker rejections and formatter stability.

## 1.2.0 — 27 Oct 2026

- HTTPS proxy (CONNECT) support in `http_get` (native backend):
  `https_proxy` / `HTTPS_PROXY` (`http://[user[:pass]@]host[:port]`,
  port defaults to 8080) now tunnels HTTPS through a plain HTTP
  proxy with a `CONNECT host:443` handshake before the TLS
  handshake (SNI, certificate verification, and all existing
  failure messages unchanged); `no_proxy` / `NO_PROXY` bypasses
  the proxy (exact, leading-dot suffix, or `*`). Other proxy
  schemes are ignored and the connection goes direct, as before;
  plain `http://` never uses a proxy. Tested end to end with a
  local CONNECT proxy + local TLS server on a private CA
  (`tests/test_proxy_connect.py`, 6/6): direct, via proxy,
  no_proxy bypass, proxy refusal (clean "proxy CONNECT refused"
  error), proxy auth, and non-http scheme ignored. WASM/big32
  unaffected (native C only).
- Windows port (MinGW-w64, cross-compile verified, not yet
  run-verified): the generated C now has a `#ifdef _WIN32`
  branch — winsock headers, a `forge_sock_t` socket type
  (`SOCKET` on Windows, `int` elsewhere), `closesocket`
  via `forge_sock_close`, lazy `WSAStartup`, link
  `-lws2_32`; fast mode drops `-march=native` for MinGW
  targets. HTTPS is off by default on Windows (no MinGW
  OpenSSL here): `https_get` compiles to a stub that
  fails at runtime with a clear message; plain HTTP and
  non-network programs are unaffected. Opt back in with
  `QASIDA_HAVE_OPENSSL=1` (MSYS2 OpenSSL, untested).
  `QASIDA_NO_OPENSSL=1` builds any platform without
  OpenSSL (same stub). Verified: hello, HTTP registry
  server, scope/threads, struct-array, nested-array,
  break, and https programs all cross-compile with
  `x86_64-w64-mingw32-gcc-posix` 13.2.0. No Wine here,
  so no `.exe` has executed yet — Windows is not
  claimed as supported until one runs.
- Registry deploy files completed (registry/): the server
  now reads `PORT` and `FORGE_REGISTRY_TOKEN` from the
  environment (CLI flags still win), `GET /` and
  `GET /health` answer for health checks, and the
  Dockerfile no longer passes an empty `--token` (which
  used to lock publishing even in open mode). New:
  `render.yaml` (Blueprint), `fly.toml` (with a
  persistent volume for published packages), a systemd
  unit for VPS installs, and a rewritten README with
  exact steps for each. Verified live without Docker
  (no daemon in this VM): health, empty list, publish
  401 without token / ok with token / 409 on republish,
  byte-exact file round-trip, and open-mode publish.
  The Docker image itself is not built here — the
  Dockerfile is a 10-line copy of the verified script.
- JalOS (examples/os/jalos.fg, ~1300 lines — moved 12 Nov 2026 to
  MOON-OS: https://github.com/themythofsisyphusjayant/MOON-OS): a complete
  teaching OS in Qasida — boot, priority scheduler
  (29-tick demo: printer, counter, fibber, sorter,
  idler), first-fit heap allocator with coalescing,
  hierarchical VFS with permissions, users, /proc,
  networking (real HTTP fetch), a package manager
  that really installs registry packages over HTTPS,
  cron/syslog services, and a ~30-command shell with
  script-file and single-command modes. The demo tour
  is offline, deterministic, and wired into the suite
  as an exact-output test. Honest limits (see
  examples/os/README.md, now in MOON-OS): simulated, not bootable;
  text shell, no GUI; plain-string passwords; no
  persistence across shutdown; HTTPS needs direct
  internet (proxied sandboxes break the TLS handshake
  — the language HTTP client has no proxy CONNECT
  yet).

## 1.1.0 — 27 Oct 2026

- Book, Tour, LSP parity, fix-ending diagnostics:
  docs/BOOK.md rewritten as the complete current guide
  (replacing the stale starter: WASM strings/arrays, autograd,
  and GPU training are no longer "not yet"), docs/TOUR.md is a
  10-step guided tour with runnable programs in
  examples/tour/ and verified outputs, the language server now
  completes from the checker's own keyword and builtin sets
  (so `scope`, `break`, `http_listen`, `alloc_count`, and
  friends can no longer drift stale) with an end-to-end stdio
  smoke test in tests/lsp_smoke.py, and checker errors now end
  with fixes where a fix is mechanical — did-you-mean
  suggestions for variables, functions (including builtins),
  types, and enum variants, int/float conversion hints
  ("convert the value with 'value as float'"), missing-return
  and break-outside-loop fix lines, and rejection of C
  keywords as names ("'double' is a C keyword ... rename it")
  instead of cryptic C compiler failures.
- WIT-first WASM components (docs/WIT.md): `forge.py build
  prog.fg --target wasm --wit prog.wit` (and `emit-wasm --wit`)
  checks the program against the WIT world before generating
  the module — every non-`main` function must be declared in
  the world's exports with matching arity, parameter types in
  order, and return type, or the build fails naming the
  difference. Type mapping: int -> s64, float -> f64,
  bool -> bool, str -> string, [T] -> list<T>. World imports
  are rejected (the backend emits a self-contained module with
  no imports), and `--wit` with another target is rejected
  instead of silently ignored. This is interface-contract
  checking, not component-model binary encoding: the emitted
  module is still a core module (see docs/WIT.md for the
  boundary).
- Structured concurrency (`scope`, native backend): a `scope {
  ... }` block joins every task spawned inside it — directly or
  transitively by functions called from inside it — at the
  closing brace, and on any `return` or `break` that leaves the
  scope, so no task outlives its block. Scopes nest (an inner
  join is never repeated by an outer join or by `main`'s
  exit join); tasks spawned outside any scope keep the old
  behaviour (joined at `main`'s return). `scope` is not a
  reserved word — it is recognised only as `scope` followed by
  `{` at statement position, so `scope` still works as an
  ordinary variable name. On WASM and big32 a scope block runs
  as a plain block and `spawn` inside it fails as before.
  No results, cancellation, or channels yet: spawned functions
  are void, and a hung task still hangs the scope that waits
  on it.
- Safe-mode check elimination (native backend only, SPEC §6b):
  duplicate checks within one statement are emitted once (the
  repeat uses the unchecked access; the cache is per-statement
  and cleared by any call); guard intervals skip overflow/div
  checks proven safe by if-guards (e.g. `n - 1` after `if n < 2
  { return n; }`), with hull joins across arms and clearing
  around loops and matches; string-index comparisons (`s[i] ==
  "a"`, `s[i] == s[j]`) compare bytes directly with no
  allocation, keeping the bounds check in safe mode. Nothing
  observable changes: aborts and results are identical, and
  tests pin both the eliminations (emitted-C probes) and the
  checks that must remain (overflow after reassignment, guards
  around loops, out-of-bounds string compares and duplicate
  reads). WASM and big32 keep every check.

- Cost of safety published (docs/BENCHMARKS_SAFETY.md,
  tools/bench_vs/run_safety_bench.py): safe vs fast mode on six
  tasks, compared two ways — shipped flags (safe -O2 vs fast -O3
  -march=native) and matched flags (both -O2, so the only
  difference is the checks). Pure check cost: overflow-check-heavy
  fib 2.7-3.7x, string bounds checks ~1.7x, nested bounds checks
  ~1.4x, array bounds on float work ~1.0x, loop-counter checks
  ~1.0x. The big shipped fast-mode wins (matmul 3.9-5.3x) come
  from -O3/-march=native auto-vectorization, not from dropping
  checks — the matched comparison proves it. Safe and fast compute
  identical results on all six tasks. Caveat, stated in the doc:
  this VM's timing noise moves absolute times up to ~2x between
  runs, so ranges from two runs are reported, not single numbers.

- Registry seeded from 7 to 30 packages (all 0.1.0, each with a
  demo with self-checks and a smoke test): percentages, loans,
  bmi, colors, sorting, search, primes, factors, statistics,
  grades, tax, cooking, budget, checks (Luhn, ISBN-10/13), morse,
  textstats, speed, data, angle, fractions, vectors, matrices
  (built on the new nested arrays), polynomials. All 30 demos
  and 30 smokes pass (60/60); publish of all 30, list, local
  add, and HTTP add-remote verified against a local registry
  server with a fresh consumer. Public hosting still needs the
  maintainer's account.

- Platforms investigated (docs/PLATFORMS.md): Linux x86_64
  remains the verified platform. Windows cross-compilation was
  attempted with MinGW-w64 13.2.0 and fails at the generated
  C's POSIX socket headers — a Windows port needs a winsock
  branch in the runtime, MinGW OpenSSL or conditional HTTPS,
  and the -posix MinGW variant. macOS was not buildable here
  (no SDK/clang/zig); its path is a native build with Xcode
  tools + Homebrew OpenSSL. No macOS or Windows binary is
  claimed. Enabler shipped: `QASIDA_CC` selects the C compiler
  for `run`/`build`/shared-library builds (default `cc`,
  unchanged).

- Killer app: examples/apps/registry_server.fg — a package
  registry server written in Qasida itself, speaking the same
  HTTP API as the Python reference server, so the real `forge
  pkg publish-remote` / `add-remote` clients work against it.
  Verified live: publish (incl. 401 unauthorized, 409 version
  already exists), list, versions, files, byte-exact file
  round-trip, and a fresh consumer installing and running two
  packages. One real bug found and fixed along the way: the
  first version read each request with a single recv, which
  fails when a client sends headers and body as separate
  writes — the server now reads until headers plus
  Content-Length body bytes arrive. Flat on-disk layout plus
  an index file (no directory-listing builtin); listings in
  publish order, not sorted; ASCII-only publish bodies.
  HTTP status reasons gained 401 Unauthorized and 409
  Conflict.

- `break` exits the innermost `while`/`for` loop, on all three
  backends (native, WASM, big32). Breaking frees the loop body's
  locals, so the break path does not leak (verified: 4 allocs, 4
  frees in examples/break_gc_demo.fg). `break` outside a loop is a
  compile error, including inside a function called from a loop.
  This is an addition under the stability promise, not a break:
  no existing program used `break` as an identifier.

- String indexing: `s[i]` returns a 1-character string (byte
  indexing), on native and WASM; safe mode aborts out of bounds,
  fast mode skips the check. Strings stay immutable: `s[i] = ...`
  is a compile error. Not yet on big32 (clear error for now:
  big32 has no runtime string allocation).

- Arrays of structs (native): `[Point]` works — literals, `len`,
  `xs[i]` (owned copy), `xs[i].field` (direct read, no leaked
  sibling fields), `for` loops (borrowed element view), `push`,
  index assignment (frees the old element first), and array free
  (frees elements' owned fields: verified 1/1 array and 2/2 str
  allocs/frees). Generic struct arrays work too. Not yet on WASM
  or big32, which report clear errors.

- Nested arrays (native): `[[int]]` matrices — literals, `len`,
  `m[i][j]` reads, chained `m[i][j] = v` writes, `for` loops over
  rows, row `push` and row replacement, shared-row mutation
  (`let row = m[i]; row[j] = v;` mutates the matrix), and
  balanced nested frees (verified 3/3 array allocs/frees for a
  2-row matrix, 3/3 for `[[str]]`). Triple nesting works too.
  big32 reads nested arrays on the Python model (push remains
  unsupported there, as for all arrays); WASM reports a clear
  error.

## 1.0.0 — 26 Oct 2026 — "Market-ready": stability promise, live playground, HTTP server, regex, real packages, packaged extension, honest benchmarks

- Stability promise: docs/STABILITY.md — semver for real. 1.x adds,
  never breaks; breaking changes require a major version; deprecations
  get at least one minor release of warning. The promise covers the
  documented language surface, stdlib APIs, the qasida CLI, and the
  package format. It does NOT cover missing features (gaps, not breaks),
  experimental backends (CUDA emit, big32 soft-float internals, the
  self-host prototype), performance characteristics, or error wording.
- Front door: the MIT LICENSE now lives in the repo root (it was only
  preserved on GitHub's side before). Landing page updated to 1.0.0
  numbers. Repo rename + hosting + GitHub Pages enable remain the
  maintainer's own clicks.
- Install: re-verified on a clean HOME (install.sh -> qasida 1.0.0,
  demo runs) and a clean pip venv (qasida-pip 1.0.0). PyPI publish
  itself still needs the maintainer's account.
- Live playground v2: web/playground.html is now a real editor. The
  actual compiler runs under Pyodide (fetched from the repo's main
  branch via jsDelivr), the user's program compiles to WebAssembly
  in-browser, and output comes from the WASM stdout buffer. Four
  examples (hello, fib, sum, dice-with-stdlib-import), each verified
  end to end through the same pipeline the page uses. JS syntax-checked
  with node --check. End-to-end run in a real browser is NOT verified
  here (no browser run was available); the page needs one open to
  confirm Pyodide loading. WASM-subset limits are stated on the page:
  imports work only for subset-safe stdlib files (rand/dates verified;
  files using split/structs/float-printing fail the whole program
  because the backend compiles every imported function).
- HTTP server: six new builtins (native only) — http_listen,
  http_accept, http_read_request, http_respond, http_respond_status,
  http_close — plus stdlib/http_server.fg (path parsing, serve_n)
  and examples/http_server_demo.fg (routes / -> greeting,
  /health -> ok, else 404). Verified live: curl returned 200/200/404
  with correct bodies and Content-Lengths, server log showed all
  three routes, clean shutdown after 3 requests, 300 bytes total
  (recomputed by hand: 116 + 85 + 99). Limits, stated: one request per
  connection, single read up to 8191 bytes, no TLS, no chunked bodies,
  IPv4 0.0.0.0. Adding a builtin touches FOUR places, not one:
  checker types, infer types, codegen call mapping, and (for str
  results) the fresh-string list — the first build failed on exactly
  this (emitted `void fd`) until infer was updated.
- Regex: stdlib/regex.fg, a backtracking engine in pure Qasida —
  literals, `.`, `*` `+` `?` with backtracking, classes with ranges
  (a-z/A-Z/0-9 via alphabet-position lookup, since the language has
  no char-to-int conversion), negation, \d \w \s, literal escapes,
  ^ $ anchors; regex_match / regex_find / regex_full_match.
  examples/regex_demo.fg: 36 checks, all pass, including backtracking
  (a+a on "aaa", a*ab on "aab"). NOT supported, matched literally
  instead: groups (...) and alternation | (no closures/function
  values to represent them). Ranges outside the three alphabets never
  match. Worst case is exponential (classic backtracking).
- Registry packages: packages/ ships seven real packages, each with a
  demo main that checks its own values and a smoke test — units,
  money (integer-paise math, hand-built int-to-string), geometry,
  interest (simple/compound/EMI), roman (1..3999, both directions),
  bases (binary/octal/hex, both directions), dice (on stdlib rand).
  Remote flow verified end to end against a local registry server:
  all seven published, list-remote showed all seven, a fresh consumer
  package add-remote'd units@0.1.0 and ran it (5 km = 3.10685 miles,
  100 F = 37.7778 C). Public hosting still needs the maintainer's
  VPS/Render/Fly account + domain + HTTPS.
- VS Code extension: packaged as editors/vscode/forge/forge-1.0.0.vsix
  (verified contents: displayName "Qasida", 1.0.0,
  publisher qasida, updated grammar). Grammar gained the missing
  keywords (enum, extern, spawn, match) and the new builtins. The
  extension is intentionally client-free (grammar + config); the LSP
  server (forge.py lsp) works with any LSP client. Marketplace publish
  needs the maintainer's publisher account.
- Benchmarks: docs/BENCHMARKS_VS.md + tools/bench_vs/run_bench.py —
  same algorithm in Qasida, Python, Go, Rust, C; medians of 3;
  results verified equal across languages. Qasida is ~31x Python
  on fib(35), ~49x on array_sum, ~259x on matmul 128; in the compiled
  cluster with Go/Rust/C (within ~2-4x of C, trading places with Go
  and Rust run to run on this noisy VM). Two findings kept: (1) the
  first loop task was deleted by Rust/C compilers (closed form),
  which is why the task is now runtime-array data; Qasida safe
  mode does NOT fold it (checks block it), fast mode DOES (0us) —
  mechanism verified both ways. (2) Qasida prints floats at 6
  significant digits, so its matmul checksum displays rounded.
- CI: .github/workflows/ci.yml verified current (suite + formatter
  + ecosystem example; node is preinstalled on ubuntu-latest, big32
  checks are compile-only). Upload still blocked: token lacks
  workflow scope (403, as before) — needs a token fix or a web-UI
  upload.
- Gotchas found by this batch (all fixed, all verified after fixing):
  a Qasida fn named `close` collides with libc close() in the
  generated C; the INT_MIN literal overflows (9223372036854775808 >
  i64 max — compute it as 0 - 9223372036854775807 - 1); args()
  excludes the program name; the WASM backend compiles every
  imported function, so one unsupported construct fails the import;
  a demo file named rand.fg shadowed its own stdlib import.

## 0.7.0 — 26 Oct 2026 — "Build everything open": debugger, binary I/O + images, stacked convs, curriculum RNN, big32 structs + soft-float, WASM strings/arrays, fuzzer, big TinyStories run

- Source-level debugger: `forge.py build --debug`
  adds `-g` and the code generator emits per-statement
  `#line` directives naming the Qasida file (main
  file AND imported helpers — verified with readelf's
  line table). Without `--debug` the C has no `#line`
  at all. Caveat: -O2 inlining merges addresses, and
  main's prologue maps to the C file (docs/DEBUGGING.md).
- Binary I/O + images: new builtins `read_bytes` /
  `write_bytes`; `stdlib/image.fg` loads PPM P3 and
  24-bit uncompressed BMP, grayscales, saves PPM P3.
  Verified: BMP == PPM on the same 2x2 image, gray0 =
  0.299, gray3 = 1. PNG/JPEG NOT supported (they need
  inflate/DCT) — stated, not hidden.
- Tape-native im2col (op 21) + stacked convs:
  `cnn_conv2d_tape` lets conv layers stack. Two-conv
  net on 8x8 cross-vs-border: 0.5 -> 1.0. Found by
  running: lr 0.05 oscillates on the deeper net (loss
  frozen at ln 2 with exact gradients); lr 0.01 trains
  it. The demo documents this.
- Curriculum RNN: `examples/rnn_curriculum_demo.fg`
  stages len 3 -> 5 -> 8 with weight transfer; all
  three reach 100% held-out. The 0.6.0 len-8 wall is
  cracked, not worked around.
- big32 structs: local struct variables as consecutive
  frame slots (int/bool/str fields), field reads/writes,
  struct copies; params/returns still rejected.
  Verified on the Python model AND Icarus Verilog.
- big32 soft-float v1: float literals/vars, [float]
  arrays, + - * via forge_fadd/forge_fmul helpers in
  exact 27-bit integer arithmetic with
  round-to-nearest-even. Verified: 12/12 demo checks
  and a 60-case randomized differential test vs
  Python float32, 60/60 on model AND Verilog. Two
  real bugs found and fixed by that fuzzing (the
  subtraction borrow, and the carry-shift sticky
  fold); one test-generator bug found too (pool
  values must be float32-rounded before computing
  expected values). NOT yet: division, ordered
  comparisons, float printing, int<->float casts,
  subnormal fidelity, NaN/Inf.
- WASM strings + arrays: `str` and flat `[int]` /
  `[float]` / `[bool]` / `[str]` with literals,
  concat, `==`, len, indexing, index-assign, push
  (realloc-by-copy), params/returns, fail/assert.
  One exported memory, bump allocator, no free/GC.
  Verified: demo output byte-identical to native.
  Divergence stated in docs/WASM_STRINGS.md: push
  through a WASM parameter DOES reach the caller
  (native push to a parameter does not).
- Fuzzer: `tools/fuzz.py` — seeded valid-by-
  construction programs, safe-vs-fast differential,
  50/50 OK on the default run, 200/200 OK on a
  longer run (seeds 1000-1199). No compiler bugs
  found; corpus dir stays empty until a failure
  appears.
- Big TinyStories run: 2000 stories, 150,000 words,
  vocab 2000 (UNK 3.7%), 153,744 params, 9000 steps,
  87.7 ms/step. Held-out ppl 2128.55 -> 651.44.
  Honest result: much better, still NOT fluent —
  greedy output loops on "collecting", sampled
  output is word salad with structure. Fluent
  generation needs far more scale, not another
  small-model run.
- Correction, carried from the 0.6.0 notes: earlier
  "wasm + big32 suites passed" claims were wrong —
  `tests/run_tests.py` ignores CLI arguments, so
  those runs executed the NATIVE suite twice. The
  suite now has real checks: big32 build checks for
  both demos and a node-based WASM output comparison
  (skipped only when node is absent). WASM/big32
  execution stays verified manually against node and
  the big32 model + Verilog.

## 0.6.0 — 26 Oct 2026 — Ecosystem batch: import dedup, RNN/CNN/classical ML, preprocessing, metrics, CSV, dev libraries

Fixed (compiler, the ecosystem blocker):
- `forge_lang/compiler.py` `load_program` now keeps a
  true visited set instead of clearing it on return.
  Diamond imports used to include a shared file twice
  and fail with "duplicate struct 'Tensor'", which
  forced every library to avoid shared imports and
  made libraries uncombinable. Now nn.fg +
  tensor_autograd.fg (and any other combination)
  compile together; verified by
  examples/import_dedup_demo.fg (tensor loss 0.693147
  trained one Adam step, 1.0 -> 0.99).

Added (tensor autograd, ops 17-20):
- t_maxpool2d, t_sigmoid, t_tanh, t_mse_loss in
  stdlib/tensor_autograd.fg, each backward rule
  checked against finite differences
  (examples/tensor_ops2_demo.fg: sigmoid 6.3e-13,
  tanh 1.2e-11, maxpool routes exactly to argmax
  cells, other cells 0).

Added (ML libraries, all verified by demos):
- stdlib/rnn.fg: LSTM/GRU/plain-RNN cells on the
  tensor tape (out-parameter idiom: cells return
  the tape and write new state ids into an `out`
  array; the new hidden state is also the tape's
  last node). Demo: first-bit memory over 5 steps,
  0.44 -> 1.0. Honest limit found by running: the
  same task at length 8 stalls at chance from
  random init even with forget-bias init — a known
  LSTM optimisation difficulty, not a library bug
  (all cell ops finite-difference checked; lengths
  3 and 5 reach 100%).
- stdlib/cnn.fg: im2col conv + tape maxpool. Demo:
  8x8 cross-vs-border with noise, 0.5 -> 1.0.
  Limit: conv input must be raw image data (first
  layer); stacking convs needs a tape-native
  im2col op, documented in the file.
- stdlib/ml_classical.fg: logistic regression
  (tape + inline Adam), k-NN, k-means. Demo:
  purity 1.0, knn 1.0, logreg 1.0 on synthetic 2D.
- stdlib/preprocess.fg, metrics.fg, csv.fg:
  standardisation, min-max, one-hot, deterministic
  splits, vocab builder; accuracy, confusion,
  precision/recall/F1, MSE/MAE/R2; plain CSV load
  (no quoted commas). Demo: real UCI Iris
  (data/iris.csv, 150 rows) end to end, test acc
  0.933333, macro F1 0.937322.
- Tensor checkpoint demo: nn checkpoints round-trip
  a tensor model with loss diff 0.

Added (developer libraries):
- stdlib/test.fg, log.fg, cli.fg, collections.fg
  (checks, leveled logging, CLI parsing, stacks
  and sets), exercised in examples/dev_demo.fg.

Docs: docs/ECOSYSTEM.md 0.6.0 section (library
table, first-ML-project walkthrough, honest
limits). README Ecosystem section updated.

Still NOT done: fluent generation, GPU training
run (code only), WASM strings/arrays, big32
floats/structs, source-level debugger, self-hosting
compiler, registry host, CI upload, repo rename,
PyPI publish, image/binary data loading, conv
stacking, long-horizon RNN training.

## 0.5.0 — 26 Oct 2026 — Engine batch: tape freeing, tensor autograd, KV-cache, scaled training

Fixed (compiler, the 0.4.0 leak):
- `forge_lang/codegen.py` now frees a block's variables
  when the block ends (`emit_free_frame`, applied to
  Block, If arms, While and For bodies). Before this,
  every array or struct created inside a loop body leaked
  once per iteration — measured on a tape loop: 1,000
  arrays allocated, 0 freed. After: 1,000 allocated,
  1,000 freed, and the scalar TinyStories program trains
  all 3 epochs in ONE process (previously OOM-killed
  twice). A subtlety found while fixing: Assign re-adds
  its target to the current frame even when declared
  outside it, so a frame frees only names absent from
  outer frames — otherwise the same value is freed twice
  (caught by a double-free in testing, fixed before ship).
- `examples/gpt_tinystories.fg` now trains 3 epochs in one
  process by default (resume still works). Single-process
  run 26 Oct 2026: train losses 4.98375, 4.49469, 4.41384;
  held-out loss 6.98368 -> 5.95341, perplexity 1078.88 ->
  385.06. Note: this differs from 0.4.0's 247.39 because
  the old split-process runs reset Adam's moments every
  epoch — an accidental regulariser. The new number is
  the methodologically cleaner one; both are recorded.

Added (tensor autograd):
- `stdlib/tensor_autograd.fg` — a tensor-level tape: one
  node per tensor op (matmul, add, bias, transpose,
  softmax, causal softmax, GELU, layernorm, mul, scale,
  gather, cross-entropy, ReLU, col-slice, concat-cols,
  reshape), with exact backward rules. Every rule is
  checked against central finite differences in
  `examples/tensor_autograd_demo.fg` (all diffs ~1e-9,
  and the demo fails itself if any diff exceeds 0.01).
- `stdlib/tgt.fg` — the gpt2 transformer rebuilt on
  tensor autograd (fused QKV, tied head, 12,608 params at
  the small size), plus tensor Adam and grad clipping.
- `examples/tgt_tinystories.fg` — same data and sizes as
  the scalar run: forward 100 nodes (scalar: 221,844),
  1500 steps in 6.5 s (4.35 ms/step), held-out loss
  6.30804 -> 5.64615, perplexity 548.97 -> 283.20.
  Sampled generation is still word salad; greedy still
  collapses (now on <unk>). Fluency is NOT claimed.

Added (KV-cache for gpt2):
- `stdlib/inference_gpt2.fg` — plain-float KV-cache step
  for any gpt2 layout (blocks, heads, separate Q/K/V).
  `examples/inference_gpt2_demo.fg` verifies it against
  full-sequence forward: max logit diff 4.44e-16
  (float rounding only). Generation past the trained
  sequence length clamps positions to seq-1 — a
  documented approximation, not a silent model change.

Added (scaled training):
- `tools/prepare_tinystories.py` gains `--out-dir`
  (default `data`); `data_scaled/` holds 500 stories,
  75,000 words, 1000-word vocab, UNK 8.5%.
- `examples/tgt_tinystories_scaled.fg` — 2 blocks,
  4 heads, d=32, hidden=64, seq=16 words, 49,664 params,
  1500 strided windows (stride 8) x 3 epochs: train
  5.45016, 4.94801, 4.86257; held-out (offset 60000)
  loss 7.02007 -> 5.24241, perplexity 1118.87 -> 189.13;
  117.6 s total, 26.1 ms/step, forward 136 nodes.
  Sampled output is still salad order, with more
  plausible fragments than at the small size.

Added (ecosystem, all verified by running):
- `docs/BENCHMARKS.md` — dot(5000): Qasida 8 µs,
  NumPy 29 µs, Python loops 788 µs; matmul 64x64:
  Qasida 615 µs, NumPy 343 µs (BLAS wins, stated
  plainly), Python 476,501 µs.
- `web/landing/index.html` — static landing page with
  the verified numbers and honest limits.
- `setup.py` + `pyproject.toml` + `bin/qasida-pip` —
  `pip install .` verified in a clean venv
  (`qasida-pip --version`, demo runs from another cwd).
  PyPI publication still needs the maintainer's account.
- `docs/DEBUGGING.md` — gdb-on-emitted-C recipe,
  allocation counters, and the missing piece (see below).
- `examples/cuda/mlp_train.cu` — GPU SGD trainer for
  XOR using only the verified square-matmul wrapper.
  CODE ONLY, never compiled or run (no nvcc/GPU here);
  needs a Kaggle session with Jayant's token.
- `examples/cuda/kernel.cu` comment corrected: the
  transformer kernels WERE verified on Kaggle T4 in
  0.3.0 (the old "not yet run" comment was stale).

Still NOT done (stated, not implied):
- Fluent generation; GPU training run (code exists,
  run needs a Kaggle token); WASM strings/arrays (the
  backend is 259 lines with no linear memory at all —
  needs memory + a bump allocator + string/array ops,
  a backend rewrite, not a patch); big32 floats/structs
  (the core is integer-only, no FPU — a core extension);
  a source-level debugger (AST nodes carry line but not
  file, so `#line` mapping would misattribute stdlib
  code — needs file tracking through the parser);
  self-hosting compiler; public registry host, CI upload
  and repo rename (maintainer's clicks/accounts);
  PyPI publication; Mojo/PyTorch benchmark numbers
  (neither installed here).

## 0.4.0 — 26 Oct 2026 — TinyStories word GPT

Added:
- `tools/prepare_tinystories.py` — downloads the first 200
  stories of roneneldan/TinyStories (train split) via the HF
  datasets-server rows API, cleans them (lowercase, apostrophes
  removed, other non-letters become spaces), and writes
  `data/tinystories_vocab.txt` (500 words + <unk>), `data/`
  `tinystories_ids.txt` (24,000 word ids) and a provenance
  README. UNK rate in the kept words: 14.8% (28.5% at 200
  words — the reason vocab went to 500).
- `examples/gpt_tinystories.fg` — word-level GPT on that data,
  reusing stdlib/gpt2.fg: 2 blocks, 2 heads, d=16, hidden=32,
  seq=8 words, 500-word vocab, 12,608 params. Adam lr 0.02,
  clip 1.0, 500 strided windows (stride 4, first ~2000 words)
  x 3 epochs. Held-out test (20 windows from word offset
  20000, later stories never trained on): loss 6.98368 ->
  5.51097, perplexity 1078.88 -> 247.39 (a real 4.4x
  generalisation gain, not a training-set fit). Epoch
  training losses: 4.98375, 4.64674 (the third epoch's
  average was lost when its process was OOM-killed during
  the eval phase — see below — but its checkpoint is the
  one evaluated here).
- `examples/gpt_tinystories_eval.fg` — eval-only companion:
  loads the checkpoint and reports test loss + generation
  in its own process.
- `examples/tinystories_load_demo.fg` — suite check that the
  data files load and parse (words = 24000, vocab = 500).

Generation (from "once upon a time there was a little",
30 words): greedy still loops ("cake cake cake ...");
sampled (temp 0.8, seed 123) gives real TinyStories words
in salad order ("some needed smiled kept lot herself toys
lot careful feel idea ..."). Honest verdict: upgraded from
letter salad to word salad — the perplexity gain is the
solid result; fluent sentences are NOT claimed.

Found by running (the important limitation of this batch):
- The native backend retains each training tape's arrays,
  so one process running 1500 steps x ~221k nodes grows
  until the VM's OOM killer ends it (killed during epoch
  1 of the original single-process run, and again during
  the eval phase of the 3-epoch run). Training is therefore
  split into one-epoch processes with checkpoint resume
  (`qasida run examples/gpt_tinystories.fg`,
  `... resume`, `... resume final`), and eval runs as its
  own process. Tape-memory freeing is the open compiler
  fix for 0.5.0, alongside tensor-level autograd.

Not yet done: fluent generation (needs far more data,
params and steps — OpenMythos 44M on the same dataset took
4,850 steps to reach fluent samples), GPU training loop,
tensor-level autograd, KV-cache for the gpt2 layout, public
registry host, CI upload, repo rename.

## 0.3.0 — 26 Oct 2026 — Scaled GPT + GPU-verified kernels

Added:
- `stdlib/gpt2.fg` — generalised transformer: any blocks, any
  head count, any vocab/seq/hidden sizes, with a computed param
  layout (no hard-coded offsets from gpt.fg)
- `examples/gpt_scaled.fg` — 2 blocks, 2 heads, d=16, hidden=32,
  seq=16, 29-char vocab, 5200 params, on a 411-char story:
  training loss 2.559 -> 2.364 over 3 epochs (200 windows each),
  held-out perplexity 58.1 -> 53.9 (test windows 320..327).
  Generation still loops (greedy) / rambles (sampled) — scale
  is in architecture and evaluation now, not in fluent text.
  Checkpoint save/load verified (diff ~8e-07, 6-decimal text).
- GPU kernels VERIFIED on real hardware: Kaggle notebook v4,
  2x Tesla T4, driver 580.178.04, nvcc 12.8.93 — dot 70, matmul
  19 22 43 50, embedding 1 0 0 1 1 0, layernorm ±0.999980,
  attention 1.0/0.0, 0.330238/0.669762, 0.802224/0.197776,
  half matmul 19 22 43 50 — matching simulation to 6 decimals.

Fixed in this batch (both found by running, not by reading):
- Training diverged to NaN at the larger scale: a softmax
  probability can underflow to exactly 0, and log(0) poisons
  the tape. g2_loss now adds 1e-9 before the log.
- The fp16 kernel did not compile on the first GPU run:
  `__half2double` does not exist in CUDA; fixed to
  `(double)__half2float(...)`. Notebook v3 failed to build;
  v4 is the verified run.

Not yet done: fluent generation (needs far more data and
params than 5200 on 411 chars), GPU training loop (kernels
only so far), multi-layer library packaging, public registry
host, CI upload, repo rename.

## 0.2.0 — 26 Oct 2026 — Mojo-level ML stack (tensors, autograd, tiny GPT)

The language gains the pieces that make people use a language for
LLM work, at small-model scale. Everything below is verified by
the test suite or by a recorded run; the limits are listed, not
hidden.

Added:
- `stdlib/tensor.fg` — Tensor (flat row-major + shape), matmul,
  transpose, reshape, softmax, GELU, argmax (demo: 19 22 43 50)
- `stdlib/autograd.fg` — real reverse-mode scalar tape; gradient
  matches a numeric gradient exactly at printed precision
  (df/dx 10.0452 vs numeric 10.0452), plus a sqrt node so
  LayerNorm backward is exact
- `stdlib/nn.fg` — Linear, LayerNorm, single-head causal
  attention, MLP, Adam/AdamW, cosine/step/warmup schedules,
  gradient clipping, checkpoints (float text, 6 decimals),
  int8 quantization, greedy/temperature/top-k/top-p sampling,
  and a new `parse_float` builtin (needed for checkpoint loads)
- `stdlib/tokenizer.fg` — character tokenizer + real BPE
  (23 chars -> 13 tokens on the demo text, round-trips)
- `stdlib/dataset.fg` — sliding-window next-token sequences,
  train/test split, batching, shuffling
- `stdlib/gpt.fg` + `examples/tiny_gpt.fg` — a 1-block, 1-head
  transformer (d=8, hidden=16, tied head, 776 params) trained by
  autograd + Adam on "hello world hello qasida": loss
  2.274 -> 0.360 over 20 epochs (min 0.199 at epoch 16), in ~5 s.
  Generation is the honest weak point: greedy loops on spaces,
  temperature sampling gives varied gibberish — a 776-param model
  on one sentence is a training proof, not a language model.
- `stdlib/inference.fg` — KV-cache inference step: step-by-step
  output matches a full-sequence forward exactly (diff 0);
  quantized step differs by at most 0.026 on the demo step
- `tools/import_torch_weights.py` — imports weights from a text
  file or (with torch installed elsewhere) a .pt state dict into
  Qasida functions; text path verified end to end
- CUDA: fused attention, LayerNorm, embedding and fp16 matmul
  kernels added to `examples/cuda/kernel.cu`, verified by
  `tools/simulate_cuda.py` (attention 1.0/0.0, 0.330/0.670, ...)

Not yet done, and not claimed:
- The new CUDA kernels have NOT run on a real GPU yet (no nvcc
  here; a Kaggle T4 run is the remaining step, as before)
- No torch in this VM, so the .pt branch of the importer is
  provided but not run here; the text branch is verified
- No 1B model, no distributed training, no MLIR compiler — the
  beachhead is small models that train and run natively

## 0.1.0 — 26 Oct 2026 — First Qasida market release

Formerly Forge v2. The language itself is unchanged in this
release; this release is about making it installable and usable
by a stranger.

Added:
- `qasida` command (`bin/qasida`) — `qasida run`, `qasida --version`
- `qasida --version` / `qasida version` — prints "Qasida 0.1.0"
- `scripts/install.sh` — one-command user install, checks python3
  and cc, symlinks into `~/.local/bin`, verifies with the demo
- This changelog

Included from Forge v2 (all verified by tests, see README.md):
- Types int/float/bool/str/[T], structs, enums + match, generics,
  Option/Result, `?` operator, threads, C FFI, HTTP/HTTPS, file I/O
- Safe mode (checked arithmetic, bounds-checked) and fast mode
- ML: dot/matmul, linear regression training, MLP XOR training
  by backprop (loss 0.558973 -> 0.000267766)
- Backends: native C, big32 RISC-V (simulation), WASM (int/float/bool),
  CUDA kernels (verified on Kaggle Tesla T4, dot 70, matmul 19 22 43 50)
- Tooling: `qasida pkg`, `qasida fmt`, `qasida lsp`, `qasida repl`, `qasida doc`
- Examples: hello, matrix, todo CLI, Teju special, dates/rand,
  SQL/table/KV demos, high-school guide, web playground, book starter
- Dedicated to Tejaswini — Qasida (see DEDICATION.md)

Known limits in 0.1.0 (honest, not hidden):
- No public package registry host yet (server + Dockerfile exist)
- WASM: no strings/arrays yet; big32: no floats/structs yet
- No debugger, no fuzzing, no self-hosting compiler yet
- CI workflow is local only until uploaded via GitHub web UI
  (token lacks workflow scope)
- Repo is still called RED-MOON- on GitHub; renaming it is a
  web-UI step, and the tool file is still `forge.py` for
  compatibility — `qasida` is the new market name for it.
