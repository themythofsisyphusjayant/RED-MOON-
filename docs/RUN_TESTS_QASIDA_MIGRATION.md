# tests/run_tests.py: Qasida migration (runner core)

The test-suite runner core is now Qasida:
`forge_lang/tools_qasida/run_tests.fg`, built and
cached via `forge_lang/bootstrap_launcher.py` exactly
as the migrated tools are. `tests/run_tests.py` is a
thin launcher (the named Python exception): it
forwards the values Qasida cannot read itself (repo
root, the invoking cwd, the Python interpreter, a
scratch file, and the node path or `""` when node is
absent) plus argv, and holds no suite logic.
`python3 tests/run_tests.py` and `qasida test` with
no patterns (which runs this file from the repo root)
work as before.

| file | Python before | launcher now | Qasida program |
| --- | ---: | ---: | --- |
| `tests/run_tests.py` | 522 | 56 | `run_tests.fg` (1129 lines) |

Net 466 fewer Python lines. This slice is the runner
core only: the individual test files are **not**
converted.

## Audit (pre-migration sizes)

| harness file | lines | this slice |
| --- | ---: | --- |
| `tests/run_tests.py` | 522 | migrated (above) |
| `tests/lsp_smoke.py` | 267 | unchanged; still driven by the runner |
| `tests/run_big32_tests.py` | 138 | unchanged |
| `tests/run_wasm_tests.py` | 85 | unchanged |
| `forge_lang/bootstrap_launcher.py` | 78 | unchanged; shared launcher |
| `tests/test_*.py` | 390 files, ~79.7k lines total across `tests/*.py` | unchanged, not converted |
| `tests/*.fg` parity programs | 40 files | one added (`run_tests_parity.fg`) |

## What moved

Every check the Python runner ran, in the same order:
47 exact-stdout `expect` runs (safe and fast modes),
6 structured-concurrency ordering checks, 20
needle groups (spawn, FFI, inference, ML demos,
dev demo, image/cnn/rnn/selfhost, simulate_cuda,
MLP), the fuzz smoke (5 seeds), the big32 build/hex
checks with their `SKIP:` lines, the WASM strings
build under node compared with the native run, the
`--debug` `#line` checks and built-binary run, the
formatter idempotence sweep, file-and-args, the
benchmark in both modes, the safety-abort,
compile-rejection, and fix-hint diagnostic tables,
the LSP smoke test, and the check-elimination
emitted-C inspections. Selection is unchanged: there
is none — the original ignored argv and always ran
the full suite, and so does this. Failure messages
(including Python `repr` quoting), the
`FAIL: N failure(s)` / ` - ...` report, the
`PASS: all Forge v2 tests passed` line, and exit
codes (0 pass, 1 failures) are byte-identical.

The checks still drive the same external programs as
before: the reference compiler (`forge.py`) for
run/check/build, `tools/fuzz.py`,
`tools/simulate_cuda.py`, `tests/lsp_smoke.py`, node
for the WASM demo (skipped only when node is absent,
as before), and the built debugger demo binary (run
in the invoking cwd, as before). Formatter selection
(`examples/**/*.fg` plus `forge_lang/stdlib/*.fg`,
relative to the invoking cwd, sorted together —
915 + 743 files at migration time), sorting, and
reporting are in Qasida; the formatting itself is
the reference compiler's `forge_lang/pretty.py`,
driven in one batch invocation instead of the
original in-process import (reimplementing the
formatter in Qasida is a separate slice).

## Parity

`tests/test_run_tests_qasida_v1.py` pins the
pre-migration report shape against a synthetic root
whose `forge.py` stub always exits 3, so every check
fails deterministically: exit 1, `FAIL: 146
failure(s)`, exact first/last failure lines, the
formatter diff/error failures, the big32 failure
shape with no `SKIP:`, argv ignored, and the
launcher-only shape; `tests/run_tests_parity.fg`
pins the same shapes Qasida-side. The PASS path is
also validated end to end against a synthetic root
whose stub compiler returns every expected output
(`PASS: all Forge v2 tests passed`, exit 0), and
selective-mode planning (`--selective --list` and
`--changed tests/run_tests.py --list`, the latter
selecting all tests as a core-file change) passes.
A real full-suite run through the Qasida runner was
started at migration time but was still on the
scaled-GPT demo after 28 minutes under heavy shared
machine load (2:53 of CPU), so a completed real
full-suite PASS is not claimed here; it remains the
gate to re-run on an unloaded machine.

## Limits

- A child killed by a signal surfaces through the
  shell as 128+signal in failure messages instead of
  Python's negative returncode (the fuzz-tool
  precedent). Pass/fail classification is unchanged.
- Python `repr` quoting in failure messages covers
  the named escapes (`\n`, `\r`, `\t`, `\'`, `\\`);
  other control characters pass through raw where
  Python would print `\xNN`, and non-ASCII text
  passes through as UTF-8 where Python `repr` of a
  `str` would also keep printable characters — only
  non-printable code points differ.
- The formatter batch list is newline/tab separated:
  a path containing a tab or newline is not
  supported, and a formatter error message has tabs
  and newlines flattened to spaces. Dot-names are
  skipped in the recursive listing, matching glob;
  symlinked directories are followed by the listing
  where glob's `**` may not follow them.
- Error paths that were Python tracebacks (formatter
  import failure, an unreadable `--keep-c` output)
  now print the underlying error to stderr and exit
  1 with no PASS/FAIL report (formatter) or record a
  failure line (missing C output), instead of a
  traceback.
- The node path is resolved by the launcher at
  startup (`shutil.which`) instead of at the WASM
  section; nothing in the suite changes `PATH`, so
  the skip decision is the same.
- Selective-mode cache fingerprinting
  (`forge_lang/tools_qasida/selective.fg`) lists
  `tests/run_tests.py` as a core file; the Qasida
  runner file is not yet listed there, so a
  runner-only change does not by itself invalidate
  selective pass caches. Adding it is a one-line
  follow-up in the selective slice's own change.
