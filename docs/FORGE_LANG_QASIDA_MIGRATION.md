# forge_lang compiler modules: Qasida migration

The `tools/` scripts and the `tests/test_*.py` files are
migrated (see TOOLS_QASIDA_MIGRATION.md and
TEST_FILES_QASIDA_MIGRATION.md). This document tracks the
next stage: the Python compiler package itself,
`forge_lang/*.py`, module by module, behind hosted parity,
until Python is a thin launcher plus the reference oracle.
Deleting the oracle itself is a separate decision and is
not part of any slice here.

Rules for every slice:

- One genuinely leaf module at a time. A module is a leaf
  when nothing in the compiler core imports it — in
  practice, CLI-only tool modules whose only importer is
  `forge_lang/cli.py` (or nothing).
- The Qasida implementation becomes the source of truth
  (`forge_lang/tools_qasida/<name>.fg`, built and cached
  via `forge_lang/bootstrap_launcher.py`, exactly as
  guide/lint/daemon/pkg/user-tests/selective do), the
  Python original is deleted in the same slice, and the
  CLI surface (argv, stdout bytes, exit codes) is pinned
  by an own falsifiable `.fg` test captured from the
  pre-migration behaviour.
- The Python compiler keeps working for the `--python`
  path. Compiler-core modules (checker, codegen, parser,
  and the type/feature helpers they import) are not
  deleted piecemeal: their hosted mirrors already exist
  (`examples/selfhost_*.fg`), and removing the Python
  copies is the oracle decision, not a leaf slice.
  Inlining a core helper into its Python callers would
  move Python lines, not remove them, so it does not
  count as migration.
- Error paths that used to raise a Python traceback
  become one-line stderr plus exit 1 (the tools/
  migration precedent); success and usage output stays
  byte-identical.

## Audit (2 Jan 2027, main 8662a179)

79 modules, 56,036 Python lines in `forge_lang/*.py`.
Seven modules are already thin launchers for Qasida
implementations (guide, lint, daemon, pkg, user_tests,
selective_tests, registry_server; 625 lines total), and
four are dispatch/bootstrap infrastructure that stays
Python by design (`__init__`, `bootstrap_launcher`,
`launcher`, `dispatch`). The compiler core and its
helpers are the bulk. The migratable leaves are the
CLI-only tool modules.

| module | lines | class | hosted / Qasida equivalent | imported by (forge_lang) |
| --- | ---: | --- | --- | --- |
| `__init__.py` | 4 | infra (thin exception) | — | - |
| `drops.py` | 19 | compiler core/helper | __drop handling in selfhost_check/codegen | codegen_rv, codegen_wasm |
| `traits.py` | 26 | compiler core/helper | mangle inlined in selfhost_check/codegen | checker, codegen, codegen_expr, fixedints, infer, never, ... |
| `guide.py` | 29 | launcher (done) | tools_qasida/guide.fg | cli |
| `moves.py` | 29 | compiler core/helper | — | codegen_rv, codegen_wasm |
| `pins.py` | 29 | compiler core/helper | — | codegen_rv, codegen_wasm |
| `weaks.py` | 31 | compiler core/helper | weak_found scan in selfhost_codegen.fg | codegen |
| `mmaps.py` | 33 | compiler core/helper | — | codegen_rv, codegen_wasm |
| `defers.py` | 34 | compiler core/helper | — | codegen_rv, codegen_wasm |
| `lint.py` | 40 | launcher (done) | tools_qasida/lint.fg | cli |
| `allocfail.py` | 41 | compiler core/helper | — | codegen_rv, codegen_wasm |
| `replay_token.py` | 41 | cli leaf — DELETED slice 1 | tools_qasida/replay.fg (slice 1) | cli |
| `daemon.py` | 45 | launcher (done) | tools_qasida/daemon.fg | cli |
| `capdiff.py` | 70 | cli leaf | — | cli |
| `embedding.py` | 79 | compiler core/helper | — | checker |
| `ranges.py` | 88 | compiler core/helper | — | codegen_rv, codegen_wasm |
| `seal.py` | 88 | cli leaf — DELETED slice 2 | tools_qasida/seal.fg (slice 2) | cli |
| `user_tests.py` | 89 | launcher (done) | tools_qasida/user_tests.fg | cli |
| `modelcheck.py` | 97 | cli leaf — DELETED slice 3 | tools_qasida/modelcheck.fg (slice 3) | cli |
| `never.py` | 102 | compiler core/helper | — | codegen_rv, codegen_wasm |
| `selective_tests.py` | 102 | launcher (done) | tools_qasida/selective.fg | cli |
| `launcher.py` | 103 | infra (thin exception) | — | - |
| `opaques.py` | 118 | compiler core/helper | — | checker, checker_call, codegen, codegen_expr, codegen_rv,... |
| `repl.py` | 132 | cli leaf | — | cli |
| `unions.py` | 133 | compiler core/helper | — | checker, checker_stmt, codegen, codegen_expr, codegen_rv,... |
| `signatures.py` | 145 | cli leaf — DELETED slice 5 | tools_qasida/signatures.fg (slice 5) | cli |
| `pkg.py` | 149 | launcher (done) | tools_qasida/pkg.fg | cli |
| `constfold.py` | 161 | compiler core/helper | — | compiler |
| `fixedints.py` | 163 | compiler core/helper | — | checker, codegen, codegen_expr, codegen_rv, codegen_wasm,... |
| `graph.py` | 168 | cli leaf | — | cache, cli |
| `registry_server.py` | 171 | launcher (done) | tools_qasida/registry_server.fg | - |
| `cache.py` | 172 | cli leaf | — | def_store, lsp, mcp_server |
| `sizedarrays.py` | 178 | compiler core/helper | — | checker, checker_call, checker_common, checker_stmt, code... |
| `releasekit.py` | 181 | cli leaf — DELETED slice 4 | tools_qasida/releasekit.fg (slice 4) | cli |
| `tuples.py` | 192 | compiler core/helper | — | checker, checker_call, codegen, codegen_expr, codegen_rv,... |
| `sandbox.py` | 210 | cli leaf | — | cli, compiler |
| `wit_component.py` | 217 | cli leaf — DELETED slice 6 | tools_qasida/wit_component.fg (slice 6) | - |
| `bootstrap_launcher.py` | 219 | infra (thin exception) | — | daemon, guide, lint, pkg, registry_server, selective_test... |
| `readonly.py` | 228 | compiler core/helper | — | checker, checker_call, checker_common, checker_stmt, code... |
| `stackusage.py` | 228 | cli leaf | — | cli |
| `generics.py` | 232 | compiler core/helper | — | checker, checker_call, checker_stmt, codegen, fntypes, ge... |
| `assurance.py` | 237 | compiler core/helper | — | checker |
| `errors.py` | 267 | compiler core/helper | — | assurance, cache, checker, checker_call, checker_stmt, cl... |
| `checker_common.py` | 277 | compiler core/helper | in selfhost_check.fg | checker, checker_call, checker_stmt |
| `mcp_server.py` | 294 | cli leaf | — | cli |
| `docgen.py` | 301 | cli leaf | — | cli, graph, lsp, mcp_server |
| `lexer.py` | 308 | compiler core/helper | examples/selfhost_lex.fg | diagnostics, docgen, expand, lsp, parser, pretty, verify |
| `verify.py` | 342 | cli leaf | — | cli |
| `refine.py` | 345 | compiler core/helper | — | checker, cli |
| `untrusted.py` | 349 | cli leaf | — | cli |
| `wit.py` | 362 | cli leaf — DELETED slice 7 | tools_qasida/wit.fg (slice 7) | compiler |
| `dispatch.py` | 409 | infra (thin exception) | — | launcher |
| `fat_strings.py` | 410 | cli leaf | — | cli |
| `smt.py` | 544 | compiler core/helper | — | verify |
| `pretty.py` | 547 | compiler core/helper | — | cli, contracts, diagnostics, docgen, graph, lsp, mcp_serv... |
| `compiler.py` | 600 | compiler core/helper | — | cache, capdiff, cli, def_store, diagnostics, fat_strings,... |
| `def_store.py` | 619 | cli leaf | — | cli |
| `infer.py` | 668 | compiler core/helper | examples/selfhost_infer.fg | compiler, fat_strings |
| `fntypes.py` | 675 | compiler core/helper | — | checker, checker_call, checker_stmt, codegen, codegen_exp... |
| `lsp.py` | 911 | other | — | cli, mcp_server |
| `diagnostics.py` | 1002 | compiler core/helper | — | cli, dispatch, lsp |
| `needs.py` | 1018 | compiler core/helper | — | checker |
| `ast_nodes.py` | 1048 | compiler core/helper | — | allocfail, assurance, checker, checker_call, checker_stmt... |
| `codegen_cuda.py` | 1061 | compiler core/helper | — | compiler |
| `cli.py` | 1094 | compiler core/helper | examples/selfhost_cli.fg (core commands) | bootstrap_launcher, launcher |
| `codegen_wasm.py` | 1156 | compiler core/helper | — | compiler |
| `checker_stmt.py` | 1221 | compiler core/helper | in selfhost_check.fg | checker |
| `checker_call.py` | 1573 | compiler core/helper | in selfhost_check.fg | checker |
| `effects.py` | 1609 | compiler core/helper | — | assurance, capdiff, checker, graph |
| `contracts.py` | 1819 | compiler core/helper | — | checker, codegen, codegen_expr, codegen_stmt, effects, ve... |
| `codegen_stmt.py` | 1831 | compiler core/helper | in selfhost_codegen.fg | codegen, codegen_expr |
| `generators.py` | 1868 | compiler core/helper | — | checker |
| `codegen_expr.py` | 2178 | compiler core/helper | in selfhost_codegen.fg | codegen |
| `codegen_rv.py` | 2672 | compiler core/helper | — | compiler |
| `parser.py` | 3141 | compiler core/helper | examples/selfhost_parse.fg | compiler, diagnostics, docgen, lsp, pretty, signatures |
| `loopproof.py` | 3556 | compiler core/helper | examples/selfhost_loopproof.fg | codegen |
| `codegen.py` | 4066 | compiler core/helper | examples/selfhost_codegen.fg | compiler |
| `expand.py` | 4125 | compiler core/helper | examples/selfhost_expand.fg | diagnostics, parser, pretty |
| `checker.py` | 6917 | compiler core/helper | examples/selfhost_check.fg | cache, capdiff, compiler, def_store, diagnostics, fat_str... |

## Slice 1: replay_token.py deleted (41 lines)

`forge_lang/replay_token.py` was the smallest genuine
leaf: no compiler imports, one consumer
(`cli.py` `_cmd_replay`), and its behaviour already
mirrored in Qasida — `tools_qasida/user_tests.fg` carries
`make_token`/`parse_token` for the `qasida test --replay`
consumer, with the same LCG as `stdlib/proptest.fg`.

- New `forge_lang/tools_qasida/replay.fg` is the
  implementation behind `qasida replay` (token make/parse,
  deterministic case regeneration, output shaping).
- `_cmd_replay` in `forge_lang/cli.py` only forwards argv
  through the shared bootstrap launcher.
- `forge_lang/replay_token.py` is deleted. Net Python:
  33 fewer lines (41 deleted, 4 added in cli.py, 4 in
  dispatch.py comments).
- `tests/test_replay_qasida_v1.fg` pins the exact
  pre-migration behaviour: make/run stdout bytes,
  negative seed and range, hi below lo, zero count,
  extra/duplicate token fields, and the error paths.
  The shared harness's blood-steals case now pins replay
  shape/parse/cases through the CLI instead of importing
  the deleted module.
- Limits: a malformed token now prints one line
  (`qasida: replay: not a replay token: '...'`) and
  exits 1 instead of a Python traceback; integer fields
  use the strict sign-plus-digits shape user_tests.fg
  already enforced (Python's `int()` also accepted
  underscores); only the 20 shown cases are generated
  (the Python original generated all `count` and printed
  the first 20 — same output, no huge list); an empty
  range (`hi = lo - 1`) is a named error instead of a
  ZeroDivisionError traceback. First `qasida replay` run
  builds and caches the Qasida program, like guide/lint.

## Slice 2: seal.py deleted (88 lines)

`forge_lang/seal.py` was the next leaf: no compiler
imports, one consumer (`cli.py` `_cmd_check_releasekit`
for `check --seal` / `--verify-seal` without
`--sign-key`; the HMAC signing paths are releasekit's
and are untouched), plus the shared harness pinning its
Python API directly.

- New `forge_lang/tools_qasida/seal.fg` is the
  implementation (SHA-256 inlined from
  `stdlib/sha256.fg`, as `pkg.fg` does; byte-exact
  `.seal` format and verdict lines; ELF32/64, both
  endians, W^X program-header audit; digest comparison
  with no early exit).
- `_cmd_check_seal` in `forge_lang/cli.py` only forwards
  argv through the shared bootstrap launcher.
  `forge_lang/dispatch.py` now routes
  `check --seal`/`--verify-seal` to that handler, as it
  already did for `--capability-diff`/`--untrusted`:
  before this slice the flags routed to the hosted
  checker, which rejects them, so the seal was
  reachable only via `--python`.
- `forge_lang/seal.py` is deleted. Net Python: 75 fewer
  lines (88 deleted, 10 added in cli.py, 3 in
  dispatch.py).
- `tests/test_seal_qasida_v1.fg` pins the exact
  pre-migration behaviour: seal/verify stdout and
  stderr bytes and exit codes, `.seal` file bytes, no
  seal, tamper, empty file, duplicate/CRLF `.seal`
  fields, ELF W^X indexes for 32/64-bit and both
  endians, truncated ELF, missing file, directory,
  both-flags precedence, and the dispatch route. The
  shared harness's seal case now pins seal/verify/W^X
  through the CLI instead of importing the deleted
  module.
- Limits: a truncated ELF header/program header (or a
  program-header offset with the top bit set) prints
  one line (`qasida: error: truncated ELF header or
  program headers: ...`) and exits 1 instead of a
  Python traceback; the whole file is read into memory
  (the Python original streamed the digest in 64 KiB
  chunks); a non-UTF-8 `.seal` file reads as a mismatch
  (TAMPERED) instead of a decode traceback; an
  unreadable input file fails with the runtime's
  cannot-read error instead of the errno line. First
  seal/verify run builds and caches the Qasida program,
  like guide/lint/replay.

## Slice 3: modelcheck.py deleted (97 lines)

`forge_lang/modelcheck.py` was the next leaf: no
compiler imports, one consumer (`cli.py`
`_cmd_modelcheck`), plus the shared harness pinning
its Python API directly. It had no hosted mirror: a
JSON spec plus a Python-like guard/invariant/set
expression evaluator behind an AST whitelist.

- New `forge_lang/tools_qasida/modelcheck.fg` is the
  implementation. The JSON parser follows the flat
  node-document shape of `stdlib/json2.fg`, extended
  for this tool: int and float nodes are distinct,
  duplicate keys keep every member (extraction takes
  the last, as Python dicts do), `\u` escapes decode
  including surrogate pairs, Python json's
  NaN/Infinity literals are accepted, and malformed
  input reports the Python decoder's message with
  line/column. No stdlib expression evaluator could
  be reused (`stdlib/interp.fg` and `consteval.fg`
  evaluate Qasida, not the Python-like guard
  language), so the expression parser/evaluator is
  new: expressions parse to an AST (calls, attributes,
  subscripts, displays, comprehensions, lambda,
  conditional and walrus expressions, and every
  operator included), validation walks it
  breadth-first in `ast.walk` order against the same
  whitelist and state variables with the original's
  error messages, and only then does evaluation run,
  with Python semantics for the whitelisted subset
  (operand-valued and/or, chained comparisons,
  bool as an int subtype, exact int/float comparison,
  floor-modulo, printf-style string `%`, string
  concat/repeat, Python type-error messages). BFS,
  report lines, state counts, exit codes (0 holds,
  1 violated or inconclusive), and sorted-key
  `json.dumps` state dumps (ensure_ascii, float repr)
  match the deleted module.
- `_cmd_modelcheck` in `forge_lang/cli.py` only
  forwards argv through the shared bootstrap
  launcher; dispatch already routed `modelcheck` to
  that handler, so only its comment changed.
- `forge_lang/modelcheck.py` is deleted. Net Python:
  87 fewer lines (97 deleted, 9 added in cli.py, 1 in
  dispatch.py).
- `tests/test_modelcheck_qasida_v1.fg` pins the exact
  pre-migration behaviour: counterexample, holds,
  initial-violation, and inconclusive reports;
  arithmetic, float, chained-comparison, modulo,
  operand-valued-or, and string state dumps;
  duplicate keys; escape and unicode dumps; the
  whitelist rejects (call, attribute, subscript,
  division, power, conditional, membership, unknown
  variable on a short-circuited branch) with exact
  messages; malformed JSON messages; missing file,
  directory, and the dispatch route. The shared
  harness's modelcheck case now pins bad/good/
  rejects-calls through the CLI instead of importing
  the deleted module.
- Limits: error paths that raised a Python traceback
  print one stderr line (`qasida: modelcheck: ...`)
  and exit 1; syntax errors read `invalid syntax in
  '<expr>'` rather than Python's detailed
  SyntaxError. Integers are 64-bit (JSON, literal, or
  arithmetic overflow is a named error, not a big
  int); variable, set, and action-name values must be
  scalars, not arrays/objects; strings may not contain
  NUL (the runtime's strings are C strings); bytes,
  complex, and Ellipsis constants and `\N{...}`
  escapes are rejected by name; JSON nesting is
  capped at 512 and expression nesting at 200; a NaN
  state revisited counts as seen (Python's
  identity-based tuple equality could rediscover it);
  string repeat results are capped at 1000000 bytes.
  First `qasida modelcheck` run builds and caches the
  Qasida program, like guide/lint/replay/seal.

## Slice 4: releasekit.py deleted (181 lines)

`forge_lang/releasekit.py` was the next leaf: no
compiler imports, one consumer (`cli.py`
`_cmd_explain` and `_cmd_check_releasekit` for the
HMAC `--sign-key` paths and `--fixpoint`), plus the
shared harness pinning its Python API directly in
two places (the diagnostics-hints explain table and
the sync-steal sign/verify/fixpoint/explain case).

- New `forge_lang/tools_qasida/releasekit.fg` is the
  implementation: the 32-code explain table with the
  known-code list, HMAC-SHA256 signing of the seal
  digest (`FILE.sig`, byte-identical, key file read
  as exact bytes and stripped of surrounding ASCII
  whitespace as the CLI did, long keys hashed first
  per the HMAC construction), signed verify, and the
  fixpoint byte-compare with first-difference
  offset. SHA-256 is inlined from
  `stdlib/sha256.fg` and the HMAC construction
  follows `stdlib/hmac.fg`, as `seal.fg`/`pkg.fg`
  inline theirs; digest and MAC comparisons do not
  exit early on a mismatch.
- `_cmd_explain` and the fixpoint/sign/verify
  branches of `_cmd_check_releasekit` in
  `forge_lang/cli.py` only forward argv through the
  shared bootstrap launcher. `forge_lang/dispatch.py`
  now routes `check --fixpoint`/`--sign-key` to that
  handler, as it already did for
  `--seal`/`--verify-seal`: before this slice
  `--fixpoint` routed to the hosted checker, which
  rejects it, so fixpoint was reachable only via
  `--python` (the seal slice 2 precedent).
- `forge_lang/releasekit.py` is deleted. Net Python:
  174 fewer lines in `forge_lang/` (181 deleted,
  cli.py 1 fewer, dispatch.py 8 added for the
  routing and comments).
- `tests/test_releasekit_qasida_v1.fg` pins the exact
  pre-migration behaviour: explain
  known/lowercase/padded/unknown, sign/verify clean,
  wrong key, tamper, no signature, duplicate/CRLF
  `.sig` fields, a long binary key over binary data
  (exact `.sig` bytes), fixpoint
  identical/differs/prefix, missing
  artifact/key/other, directory artifact/key, empty
  key, and the dispatch routes. The shared harness's
  two releasekit cases now pin explain/sign/verify/
  fixpoint through the CLI instead of importing the
  deleted module.
- The 2 Jan 2027 library daily-ten arrived with ten
  new `tests/test_*_v1.py` files (arxiv, bytesfmt,
  duration, htmlescape, latlon, percent, querystring,
  tempconv, tzoffset, zipcode; 127 lines each). They
  convert in this slice, batch pattern: deleted and
  replaced by same-named `.fg` tests carrying the
  same demo, OK/FAIL cases, expected outputs, and
  fmt files, run by the shared harness
  (`mt_run`) under both compilers with the ASan demo
  check. Net Python: 1,270 fewer test lines; no
  `tests/test_*.py` remains. See
  TEST_FILES_QASIDA_MIGRATION.md batch 35.
- Limits: an empty signing key prints one line
  (`qasida: error: empty signing key`) and exits 1
  instead of a ValueError traceback; a non-UTF-8
  `.sig` file reads as a mismatch (INVALID) instead
  of a decode traceback; explain code trimming is
  ASCII whitespace and upper-casing is ASCII (the
  Python original stripped/upper-cased Unicode);
  the whole artifact is read into memory (the Python
  original streamed the digest in 64 KiB chunks).
  The missing-key and missing-fixpoint-other errors
  keep the Python CLI's exact shape, which reported
  the check command's FILE argument. First
  explain/sign/verify/fixpoint run builds and caches
  the Qasida program, like guide/lint/replay/seal/
  modelcheck.

## Slice 5: signatures.py deleted (145 lines)

`forge_lang/signatures.py` was the next leaf: one
consumer (`cli.py` `_cmd_signatures`), plus the
shared harness pinning its Python API directly (the
blood-steals case imported `all_signatures`). It
imported parser/pretty to scan declarations, so it
needed the hosted declaration scan the audit called
for.

- New `forge_lang/tools_qasida/signatures.fg` is the
  implementation, in the gen_specs.fg declaration-scan
  shape made structural: a tokenizer plus recursive
  descent over top-level declarations only (imports,
  functions, structs, enums, traits, impls, aliases,
  newtypes), with types, parameter lists, defaults,
  and fn-type rows parsed and re-rendered in the
  parser/pretty canonical form (generics and row
  parameters, variadic and defaulted parameters,
  extern/async/const functions, trait receivers
  dropped, impl receivers typed, refinement
  predicates dropped, duplicate imports kept).
  Function bodies are skipped by brace matching
  (strings and comments respected), never parsed.
  JSON rendering is `json.dumps(indent=1,
  sort_keys=True)` byte shape, ensure_ascii included.
- `_cmd_signatures` in `forge_lang/cli.py` only
  forwards the stdlib path, the working directory,
  and the parsed flags through the shared bootstrap
  launcher; dispatch already routed `signatures` to
  that handler, so only its comment changed.
- `forge_lang/signatures.py` is deleted. Net Python:
  143 fewer lines in `forge_lang/` (145 deleted,
  cli.py 2 added, dispatch.py comment-only);
  74 modules, 55,524 lines remain.
- `tests/test_signatures_qasida_v1.fg` pins the exact
  pre-migration behaviour: a stdlib module, the
  `.fg` form, the dispatch route, `--list`, `--all`
  (no errors, module and function counts, derive
  generators visible), flag precedence
  (list over all over module), two declaration files
  covering every declaration kind, empty and broken
  files, unknown module, missing argument,
  non-UTF-8 input, and a directory argument. The
  full `--all` output was byte-compared against the
  Python implementation during the slice: identical
  for all 775 stdlib modules (4,730 functions). The
  shared harness's blood-steals case now pins
  `--all` through the CLI instead of importing the
  deleted module.
- Limits: declarations generated by the expansion
  layer are not listed (macros, modules, user
  syntax, @derive methods and their import,
  anonymous structs, const-generic
  monomorphisations); module/macro_rules/syntax/
  proc_macro declarations are a named error and
  @derive lists the struct only. Body syntax, clause
  order/contents beyond their shape, and
  checker-level validity are not validated, so a
  file with a broken body still lists its
  declarations. A non-UTF-8 file prints one line
  (`qasida: error: invalid UTF-8 in ...`) and exits
  1 instead of a decode traceback. Default
  expressions render through a precedence printer
  for the common forms (a lambda default renders
  its body as written, trimmed); float defaults
  render by decimal normalisation, which can differ
  from Python's shortest-round-trip repr for long
  decimal literals. First `qasida signatures` run
  builds and caches the Qasida program, like
  guide/lint/replay/seal/modelcheck/releasekit.

## Slice 6: wit_component.py deleted (217 lines)

`forge_lang/wit_component.py` was the next leaf: no
compiler imports and no CLI consumer at all — its
only consumer was the interop test pinning its Python
API (`encode_wit_text` / `decode_component_type`)
directly. It imported `wit.py`'s parser, so the
Qasida implementation carries the `parse_wit` subset
(tokenizer plus package/world/export/import/func
grammar) alongside the component-type encoder and
the validating decoder.

- New `forge_lang/tools_qasida/wit_component.fg` is
  the implementation behind the new
  `qasida wit-component encode FILE.wit [-o OUT]` /
  `qasida wit-component decode FILE` subcommand (the
  forwarding surface the audit called for; the
  deleted module had no CLI of its own, so no
  existing surface changed). Encode writes the
  component-type bytes (preamble, type section,
  functype/comptype/export declarations, primitive
  valtypes) and prints `component: OUT size=N`;
  decode validates and lists one
  `export name(params) -> ret` line per export.
  Encoded bytes and every error message match the
  Python implementation exactly, including the
  `wit.py` parse errors with their `line:0:` prefix
  and the decoder's rejection order.
- `_cmd_wit_component` in `forge_lang/cli.py` only
  forwards argv (and the default output path:
  `.wit` replaced by `.component.wasm`) through the
  shared bootstrap launcher; dispatch routes the
  subcommand to that handler.
- `forge_lang/wit_component.py` is deleted. Net
  Python: 172 fewer lines in `forge_lang/` (217
  deleted, cli.py 41 added for the subparser and
  handler, dispatch.py 4 added); 73 modules, 55,352
  lines remain.
- `tests/test_wit_component_qasida_v1.fg` pins the
  exact pre-migration behaviour: encoded bytes for
  the demo world, the empty world, every primitive
  type, and hyphenated names with comments; decode
  stdout; the default output path; the dispatch
  route; encode errors (imports, non-primitive
  types, the WIT parse error shapes); decode errors
  (preamble, section, deftype, valtype, result tag,
  compdecl, sort, typeidx, size mismatch, truncated
  name, LEB, invalid UTF-8 name); missing file,
  directory input/output, non-UTF-8 input,
  unwritable output, and argparse usage errors. The
  interop test's component case now pins
  encode/decode/reject through the CLI instead of
  importing the deleted module. During the slice the
  CLI was also compared against the Python API on 41
  encode and 76 decode cases (including random
  single-byte mutations): identical bytes, stdout,
  stderr, and exit codes.
- Limits: identifiers are ASCII (the Python
  tokenizer accepted Unicode letters via
  `str.isalpha`); a non-UTF-8 `.wit` file and a
  non-UTF-8 name inside a component binary print one
  stderr line (`qasida: error: invalid UTF-8 in
  ...` / `component decode: invalid UTF-8 in name`)
  and exit 1 instead of a decode traceback; strings
  may not contain NUL (the runtime's strings are C
  strings), so a NUL byte in a decoded name is
  dropped. Scope is unchanged: component-type
  encoding and validation only, no canonical-ABI
  lift of a core module. First `qasida
  wit-component` run builds and caches the Qasida
  program, like guide/lint/replay/seal/modelcheck/
  releasekit/signatures.

## Slice 7: wit.py deleted (362 lines)

`forge_lang/wit.py` was the next candidate: its parser
half already existed in Qasida
(`tools_qasida/wit_component.fg`, slice 6), but
`compiler.py` imported `parse_wit` / `check_world`
in-process for `--wit` builds, and the shared harness
pinned `world_manifest` directly. This slice gives
the build path the hosted/tool subprocess forwarding
the audit called for, in the daemon's cold-check
delegation shape.

- New `forge_lang/tools_qasida/wit.fg` is the
  implementation, reusing the `wit_component.fg`
  tokenizer and package/world/export/import/func
  grammar, extended to keep import signatures and
  each type's canonical form (or first unmapped node)
  alongside its repr. It sits behind the new
  `qasida wit manifest FILE.wit` /
  `qasida wit check FILE.wit` subcommand: manifest
  prints the old `world_manifest` dict as one JSON
  object (`json.dumps` shape, binary component
  encoding still false); check reads the program's
  functions from stdin (tab-separated name, generic
  flag, return type, parameter types) and applies
  the exact `check_world` rules — imports rejected
  by name, generic functions and `main` skipped,
  duplicate functions last-wins, arity/parameter/
  return matching, undeclared functions, and the
  int/float/bool/str/[T] type mapping with the
  innermost unmapped type named.
- `_cmd_wit` in `forge_lang/cli.py` only forwards
  argv through the shared bootstrap launcher;
  dispatch routes the subcommand to that handler.
  `compile_file_wasm` in `forge_lang/compiler.py`
  forwards the `--wit` check to the same program:
  it serialises `program.funcs` to the tool's stdin
  and turns its one-line error back into the
  `ForgeError` the CLI prints, so `build --target
  wasm --wit` and `emit-wasm --wit` stdout, stderr,
  exit codes, and emitted wasm bytes are unchanged.
  A missing or directory WIT path raises the same
  `OSError` the old in-process `open()` raised
  (including the CLI reporting the source file for a
  missing WIT path, as before).
- `forge_lang/wit.py` is deleted. Net Python: 290
  fewer lines in `forge_lang/` (362 deleted,
  compiler.py 36 added for the forwarding protocol,
  cli.py 34 added for the subparser and handler,
  dispatch.py 2 added); 72 modules, 55,062 lines
  remain. The web playground's compiler file list
  drops `wit.py`, and the complexity baseline drops
  its three entries.
- `tests/test_wit_qasida_v1.fg` (added to the CI
  core list) pins the exact pre-migration behaviour:
  manifest JSON for the demo/empty/imports/list/
  hyphenated worlds, the dispatch route, check
  success (generic/main skip, nested lists,
  duplicate last-wins), every check error (imports,
  missing, arity, parameter, nested bad WIT type,
  bad return, return missing/extra, undeclared,
  unmapped forge type), the parse error shapes with
  `line:0:` prefixes, the emit-wasm/build `--wit`
  paths (success, mismatch, missing, directory,
  wrong target), missing/directory/non-UTF-8
  manifest input, and argparse usage errors
  (behaviour-pinned, not exact wording). The shared
  harness's incremental-cache case now pins the
  manifest through the CLI instead of importing the
  deleted module. During the slice the tool was
  also compared against the Python implementation
  on 252 manifest/check cases (hand-written shapes
  plus seeded random worlds, mutations, and program
  function lists): identical stdout, stderr, and
  exit codes.
- Limits: identifiers are ASCII (the Python
  tokenizer accepted Unicode letters via
  `str.isalpha`); a non-UTF-8 `.wit` file prints one
  stderr line (`qasida: error: invalid UTF-8 in
  ...`) and exits 1 instead of a decode traceback;
  strings may not contain NUL (the runtime's strings
  are C strings). First `qasida wit` run (and first
  `--wit` build) builds and caches the Qasida
  program, like guide/lint/replay/seal/modelcheck/
  releasekit/signatures/wit-component. Scope is
  unchanged: interface checking and the manifest
  only, no component-model binary.

## Next candidates, with blockers

In leaf order (CLI-only importers, smallest first):

- `capdiff.py` (70): not a leaf in substance — it imports
  checker/compiler/effects to compute capability sets.
  Migrates only with a hosted graph/capability surface.
- `repl.py` (132), `stackusage.py` (228),
  `untrusted.py` (349), `fat_strings.py` (410),
  `def_store.py` (619), `verify.py` (342),
  `mcp_server.py` (294), `docgen.py` (301),
  `graph.py` (168), `cache.py` (172),
  `sandbox.py` (210): each drives the Python compiler
  in-process (compile/check/graph per request), so each
  needs a hosted-compiler subprocess protocol first —
  the daemon's cold-check delegation is the precedent.
- `capdiff.py` (70), `repl.py` (132), and
  `stackusage.py` (228) remain blocked on a hosted
  subprocess protocol: each drives the Python
  compiler in-process (capability sets, per-request
  compile/check, frame measurement) and needs the
  hosted-compiler surface first. The slice 7 WIT
  forwarding is the narrow precedent — a leaf check
  over serialised function signatures — not yet a
  general compile/check protocol.
- Compiler core and helpers (checker, codegen, parser,
  expand, infer, loopproof, lexer, pretty, diagnostics,
  effects, contracts, generators, and the small
  type/feature helpers drops/moves/pins/weaks/mmaps/
  defers/allocfail/ranges/never/traits/opaques/unions/
  tuples/fixedints/sizedarrays/readonly/generics/
  fntypes/embedding/constfold): hosted mirrors exist
  for the large passes; the small helpers are imported
  by the Python core, so deleting them without deleting
  the oracle would only inline Python into Python. They
  leave with the oracle decision.
