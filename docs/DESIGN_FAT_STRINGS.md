# Design: Fat Strings (`{ ptr, len }`) — Not a Drop-In Patch

## Status
**Design only (not yet implemented).** Intentionally deferred to avoid an
ABI-breaking rewrite across both compilers, `native.h`, all 4 backends, and
every `extern fn` taking `str`.

## Measured Bottleneck
Measured 22–24 Dec 2026 on Linux x86_64 (`f8d624e`, Intel Xeon @ 2.00 GHz):

| Benchmark | Hosted binary | Python compiler |
|---|---:|---:|
| `check hello2.fg` (cold) | 65.2 ms | 174.0 ms |
| `check hello2.fg` (warm) | 25.0 ms | — |
| `check selfhost_parse.fg` (cold) | **7,957.9 ms** | **485.6 ms** |
| `check selfhost_parse.fg` (warm) | 33.2 ms | — |
| `GLOBAL_CACHE` hit | **0.29 ms** (vs 1,028.3 ms miss, 3,608×) | — |

The hosted self-host compiler's cold `check selfhost_parse.fg` (7.96 s) is ~16×
slower than the Python compiler (0.49 s) primarily because Qasida strings are
currently NUL-terminated `char*` pointers:

- Every `len(s)` / string-concat / slice calls `strlen(s)` — O(n) scanning on
  the hot lexer/parser/codegen paths, turning repeated buffer appends into
  quadratic work.
- Embedded NUL bytes (`\0`) silently truncate strings at C-library boundaries.
- Strings cannot borrow zero-copy slices of `mmap`ped files (e.g., safetensors
  JSON headers or GGUF string metadata) without copying and NUL-terminating.

## Why It Was Not Changed In-Place
Replacing `char*` with `typedef struct { const char *ptr; int64_t len; } ForgeStr;`
is a **breaking ABI migration** touching:

1. **Both compilers:** Python codegen (`forge_lang/codegen.py`) and the hosted
   mirror (`examples/selfhost_codegen.fg`).
2. **Runtime header:** `forge_lang/runtime/native.h` (every `forge_str_*`,
   `printf("%s", ...)`, `mmap_slice`, file/net/JSON/regex helpers).
3. **All 4 backends:** C, big32, CUDA, and WASM emitters.
4. **FFI / `extern fn`:** every C binding expecting `const char *` (OpenSSL,
   SQLite, `fopen`, `execvp`, `printf`), which would need explicit
   `.ptr` / NUL-termination shims at the boundary.
5. **Bootstrap parity:** both compilers must emit identical behavior across all
   7 bootstrap programs and the full self-host suite before flipping the default.

## Safe Phased Rollout Plan

1. **Phase 1 — Additive `ForgeStr` type (`--fat-strings` opt-in, default off)**
   - Introduce `ForgeStr { const char *ptr; int64_t len; }` and `forge_fstr_*`
     helpers (`len` O(1), `slice` O(1) zero-copy, `eq` memcmp with length check,
     `builder` amortized O(1) append with trailing `\0` sentinel so `.ptr` stays
     C-callable where NUL-free).
   - Keep default `char*` ABI untouched.
2. **Phase 2 — Hot-path migration (lexer / parser / codegen / `mmap`)**
   - Add zero-copy `mmap_str_slice(id, off, len)` returning a `ForgeStr` backed
     by the mapped file buffer (no heap copy).
   - Switch `examples/selfhost_lex.fg` and `examples/selfhost_parse.fg` string
     building to an explicit `StrBuf` (`push_str`, `len`, `finish`) to eliminate
     the immediate O(n²) bottleneck **even before** flipping the `str` ABI.
   - Re-measure cold `check selfhost_parse.fg` (target: < 1.5 s hosted).
3. **Phase 3 — FFI boundary shims & parity**
   - Emit automatic `forge_cstr(s)` temporary NUL-termination shims at `extern fn`
     boundaries when `s` is not known NUL-terminated.
   - Mirror `ForgeStr` across `selfhost_codegen.fg`, big32, CUDA, and WASM.
   - Gate behind `bootstrap_check.py` (7/7 byte-identical) + `test_ai_formats_v1.py`.
4. **Phase 4 — Flip default**
   - Once CI passes 4/4 OSes with `--fat-strings`, make `ForgeStr` the default
     `str` representation and deprecate raw `char*` string codegen.

## Immediate Low-Risk Alternative
Before committing to Phase 1–4, migrating the self-host lexer/parser string
concatenation loops to a growable byte/string buffer (`StrBuf`) captures most
of the cold `selfhost_parse.fg` speedup with zero ABI breakage.
