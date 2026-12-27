# Known limitations — honest list

Updated 27 Dec 2026 against the published Qasida 3.0.0 install.
This file is part of the validation kit: if you find something
wrong that is not listed here, that is a new finding and we want
the report.

## Confirmed defects found while building this kit

Three ordinary program shapes **segfaulted the hosted
(self-hosted) compiler** in 3.0.0 (exit 139, no diagnostic) when
run through the installed `qasida` command. The same programs
compile and run correctly under the Python compiler
(`qasida --python run ...`) and through the repo shim
(`python3 forge.py run ...`). Minimal repros are in
`known_failures/`:

1. `hosted_nested_range_bound.fg` — bubble sort with nested
   `for j in range(2 - i)`. Expected output `7 19 42`.
2. `hosted_computed_index_assign.fg` — computed-index assignment
   `c[i * 2 + j] = ...` inside nested loops. Expected `2 8`.
3. `hosted_sieve_flags.fg` — sieve with a flags array and nested
   while loops. Expected `15`.

**Root cause (found 27 Dec 2026):** stack overflow, not a
codegen bug. The hosted compiler's recursive checker frames need
more than the default 8 MB main-thread stack on such programs
(they pass at 16 MB). The repo shim raised `RLIMIT_STACK` to
64 MB before exec'ing the hosted binary; the installed entry
point (`forge_lang/launcher.py`, the pip `qasida` command) did
not. The raise now lives once in `forge_lang/dispatch.py`, shared
by both entry points, with regression coverage in
`tests/test_hosted_stack_launcher_v1.py`.

**Status:** fixed on `main` after 3.0.0. The published
`qasida==3.0.0` on PyPI still has the bug until the next release.
Workarounds on 3.0.0: `ulimit -s 65536` before running, run
through `python3 forge.py` from a checkout, or use `--python`.
Invoking the hosted binary directly (`bin/qasida-hosted`) also
still needs a raised stack limit — it cannot raise its own
main-thread stack after start. The runner prints the status of
these repros on every run; on a fixed build they report
"now passes".

## Validation gap (the reason this kit exists)

- Testing so far is overwhelmingly self-reported: own test suite,
  own benchmarks, own feature catalogue (500/500). Independent
  tests, expert review, external users and real applications are
  limited to near zero. This kit is step one, not proof.
- No meaningful ecosystem yet: few external packages, no editor
  marketplace presence, no judge/registry adoption, no known
  production users. Package count in-repo is not adoption.
- Benchmarks compare against CPython on small programs only.
  Earlier internal measurements put Qasida in the same league as
  C/Rust/Go on some kernels, but that is self-reported and this
  kit makes no such claim.

## Language / tooling limits

- Hosted compiler stdlib imports resolve relative to the current
  directory; run from the repo root or use `--python` for
  import-heavy programs. Validation tasks avoid imports for this
  reason, which also means they do not exercise the stdlib.
- Some newer tooling is Python-compiler-side only in v1 (for
  example `qasida guide`, `signatures`, replay/modelcheck/
  refinement checks); hosted equivalents are deferred.
- Contracts, effects and assurance clauses are top-level-only.
- No int-to-string builtin; print pieces separately. Strings have
  no `<` (use `str_compare`). Arrays/structs cannot print directly.
- Integer division truncates and `%` is int-only; semantics for
  negative operands follow truncation, not Python's flooring.
  The differential fuzzer therefore uses positive operands.
- Checked arithmetic aborts on overflow in safe mode by design;
  `--mode fast` removes those checks and must not be the first
  mode a program is validated in.
- Interop limits from the 3.0.0 release notes still apply:
  JNI/Go/Win32/ObjC compile-checked only, CUDA simulate-only
  without the hardware gate, GC is an explicit-graph cycle
  collector rather than a full tracing collector, user-defined
  syntax is statement-position only, WASM components are
  encoding only. Big32/WASM/CUDA backends reject some features
  by name.

## What would change this list

External issue reports with repros, fixes verified by rerunning
this kit, named reviewer reports, and external projects. Until
then, treat every strong claim about Qasida — including ours —
as awaiting independent confirmation.
