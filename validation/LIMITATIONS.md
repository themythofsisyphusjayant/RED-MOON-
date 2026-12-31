# Known limitations — honest list

Updated 28 Dec 2026 against the published Qasida 3.0.0 install.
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

## External review findings (28 Dec 2026)

An independent reviewer read the code, ran programs, and rated
the portfolio 7/10: safety claims ahead of the code. Status:

- **Untrusted gate bypass via shared arrays** (callee writing
  untrusted text into a caller's array, aliasing, `push`):
  fixed on `main` after 3.0.0; the three routes are regression
  tests (`tests/test_untrusted_v1.py`, 33/33). The earlier
  "0 reach a sink" wording was stronger than the evidence and
  has been scoped to the test suite. Published 3.0.0 still has
  the bypass.
- **Hello world required OpenSSL headers** on a fresh Ubuntu:
  fixed on `main` — OpenSSL is now linked only when a program
  calls `http_get`, with a clean-container CI job proving
  pip-install + hello with only Python and a C compiler.
  Published 3.0.0 still needs the headers or the workaround.
- **Deep recursion segfaulted silently:** fixed on `main` —
  readable `stack overflow (recursion too deep)`, exit 1
  (`tests/test_deep_recursion_v1.py`). Published 3.0.0 still
  segfaults.
- **Machine-dependent tests** (`~/workspace/...` paths): fixed
  on `main` — repo-relative paths, `BIG32_TOOLS_DIR` override
  for the external big32 model.
- **Immutable-by-default leak (CLOSED for array parameters,
  on `main` after 3.0.1):** explicit `mut` parameters. A plain
  array parameter binds as a readonly view in the callee;
  index assignment, aliasing, `push`, nested element writes,
  returning it as a mutable array, annotated aliases and
  struct-field stores are rejected, and a readonly view
  cannot be passed to a `mut` parameter. Remaining shallow
  corner: an array *field* of a struct parameter is still
  shared (no readonly struct type yet), so
  `fn f(b: Bag) { b.xs[0] = 9; }` writes through. Local
  aliases of a local array also still share, like Python
  lists — the guarantee is about call boundaries.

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

- Hosted compiler stdlib imports now resolve relative to the
  binary on Linux (`/proc/self/exe` fallback in
  `examples/selfhost_cli.fg`); on macOS/Windows they still
  resolve relative to the current directory (run from the repo
  root or use `--python`). Validation tasks avoid imports for
  portability.
- Some newer tooling is Python-compiler-side only in v1 (for
  example `qasida guide`, `signatures`, replay/modelcheck);
  hosted equivalents are deferred. Refinement types
  (`type Month = int where self >= 1 && self <= 12;`) are
  checked in both compilers, but only on compile-time
  constant values at let/assign/call/return/cast/default
  sites; non-constant values are not trapped at runtime.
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
