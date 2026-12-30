# tests/lsp_smoke.py, tests/run_big32_tests.py, tests/run_wasm_tests.py: Qasida migration

The three remaining test harness runners are now
Qasida: `forge_lang/tools_qasida/lsp_smoke.fg`,
`forge_lang/tools_qasida/run_big32_tests.fg`, and
`forge_lang/tools_qasida/run_wasm_tests.fg`, built
and cached via `forge_lang/bootstrap_launcher.py`
exactly as the migrated tools and the test-suite
runner core are. The Python files are thin
launchers (the named Python exception): each
forwards the values Qasida cannot read itself and
holds no test logic. `python3 tests/lsp_smoke.py`
(also driven by the suite runner and CI),
`python3 tests/run_big32_tests.py
[--big32-dir ../big32]`, and
`python3 tests/run_wasm_tests.py` work as before.

| file | Python before | launcher now | Qasida program |
| --- | ---: | ---: | --- |
| `tests/lsp_smoke.py` | 267 | 51 | `lsp_smoke.fg` (754 lines) |
| `tests/run_big32_tests.py` | 138 | 69 | `run_big32_tests.fg` (450 lines) |
| `tests/run_wasm_tests.py` | 85 | 56 | `run_wasm_tests.fg` (348 lines) |

Net 314 fewer Python lines (490 to 176). The
individual `tests/test_*.py` files are still not
converted; this slice is the three harness runners
the runner-core audit left unchanged. The big32
checkout is only read (its model and Verilog
sources), never written; no big32 repo files were
edited.

## What moved

- **LSP smoke**: the same documents (good, broken,
  dot-completion, unformatted, cross-file caller),
  the same framed JSON-RPC requests in the same
  order, and the same assertions in the same order:
  initialize capabilities, good-file diagnostics
  empty, hover signature/contract/effect/doc,
  definition line, document symbols with Point's
  x/y children, 2 worker references, completion
  labels, dot-completion fields, one formatting
  edit, workspace symbol, prepareRename
  identifier/keyword, cross-file rename edit counts
  and new text, semantic-tokens provider plus data
  length at least 10 and a multiple of 5, the
  did-you-mean diagnostic as the only diagnostic,
  shutdown reply, and exit code 0. Same PASS line,
  same exit codes. The request sequence is fixed
  (no reply changes what is sent next), so the
  Qasida program writes the whole framed stream to
  its scratch file, feeds it to
  `forge.py --python lsp` on stdin in the repo
  root, and runs the assertions over the framed
  replies: matched by id, `publishDiagnostics`
  consumed in arrival order — the original
  `wait_for` matching. Checks read reply bodies
  structurally (key presence/truthiness, occurrence
  counts, balanced-array extraction for children,
  rename changes, and semantic-token data) rather
  than through a JSON parser.
- **big32**: the same seven programs in sorted
  order with the same expected UART text; build
  with `--target big32`, x86 reference run, big32
  Python model, and Icarus Verilog simulation, all
  in the repo root; the generated testbench
  `examples/big32/out/tb_forge.v` is byte-identical
  to the original template with the same absolute
  `.hex` path substituted; the `$readmemh` WARNING
  filtering, the model `halted=` line, per-program
  `PASS/FAIL: name | x86 ok=... | model: ... |
  verilog: ...` lines, failure messages (including
  Python `repr` quoting), the missing-checkout
  message and exit 1, and the final PASS/FAIL
  report are unchanged. The launcher keeps the
  argparse surface (`--big32-dir`, `--help`,
  argparse's error exit 2) and forwards the
  resolved big32 dir and the iverilog/vvp paths.
- **WASM**: the same five plain cases, two
  WIT-first cases, and eight WIT-mismatch cases in
  the same order with the same expected results and
  needles; `.wasm` outputs still land in `/tmp`
  under the same names; `emit-wasm` still runs in
  the repo root and node (`tools/run_wasm.mjs`)
  still runs in the invoking cwd; failure messages,
  the `FAIL:` report, the PASS line, and exit codes
  are unchanged. Argv is ignored, as before (also
  for `lsp_smoke.py`).

## Parity

`tests/test_runners_qasida_v1.py` pins the
launcher-only shape and runs
`tests/runners_parity.fg` (Qasida-side) against a
synthetic root whose stub compiler returns every
expected output: the WASM PASS report byte-exact
with argv ignored, one exact WASM failure line and
report, the big32 PASS lines and final report with
stub iverilog/vvp (including the WARNING-filtered
UART comparison), the generated testbench path,
the missing-checkout line byte-exact, and the LSP
closed-stream failure shape — 13 checks, all
passing at migration time.

Real runs at migration time, against the
pre-migration outputs captured first:

- `python3 tests/lsp_smoke.py`: PASS, stdout
  byte-identical to the pre-migration run.
- `python3 tests/run_wasm_tests.py`: PASS, stdout
  byte-identical to the pre-migration run.
- `python3 tests/run_big32_tests.py
  --big32-dir <big32 checkout>`: iverilog is not
  installed on the migration machine, so a real
  Verilog PASS is **not** claimed. With stub
  iverilog/vvp (the stub vvp prints each program's
  expected UART plus a WARNING line and the
  `[verilog]` tail) all seven programs PASS end to
  end through the real build, x86 reference, and
  big32 Python model, and the generated
  `tb_forge.v` is byte-identical to the original
  template. `--help`, an unknown argument (exit
  2), and a missing checkout (exact message, exit
  1) match the original. Without iverilog the
  runner now reports seven `iverilog failed:`
  shell-127 failure lines and exits 1 (see Limits)
  where the original aborted with a
  `FileNotFoundError` traceback at the first
  program.

## Limits

- A missing iverilog/vvp (big32) or node (WASM)
  surfaces as a shell 127 failure line per program
  or case and the run continues, instead of
  Python's `FileNotFoundError` traceback aborting
  at the first use. The launchers forward the
  literal program name when it is absent so the
  shell reports it. Pass/fail classification is
  unchanged.
- LSP assertion failures print
  `AssertionError: <the original message>` to
  stderr and exit 1 instead of a Python traceback;
  a missing reply prints the original `wait_for`
  message (`RuntimeError: expected LSP message did
  not arrive`, or `LSP process closed the stream`
  when no reply arrived at all) the same way.
  Failure messages that interpolated parsed JSON
  (capabilities, diagnostics, edits) interpolate
  the reply body instead.
- The whole LSP request stream is sent before any
  reply is read (the sequence is fixed), so a
  server that only answers interactively would not
  be exercised the same way; there is no read
  timeout (the original had none either, only its
  10s shutdown wait, which becomes: the server must
  exit 0 after exit/EOF).
- A child killed by a signal surfaces through the
  shell as 128+signal in failure messages instead
  of Python's negative returncode (the fuzz-tool
  precedent). Pass/fail classification is
  unchanged.
- Python `repr` quoting in failure messages covers
  the named escapes (`\n`, `\r`, `\t`, `\'`, `\\`);
  other control characters pass through raw where
  Python would print `\xNN`.
- The node/iverilog/vvp paths are resolved by the
  launchers at startup (`shutil.which`) instead of
  at first use; nothing in these runners changes
  `PATH`, so the decision is the same.
