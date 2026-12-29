# Benchmarks — Qasida (0.5.0)

Measured 26 Oct 2026 in this VM (Linux x86_64, compiled C
via `cc`, safe mode unless noted). All numbers are from
runs actually executed that day — no projections, no
other-machine figures. Reproduce with:

```sh
python3 forge.py run examples/benchmark.fg
python3 forge.py run examples/tgt_tinystories.fg  # prints train micros
```

## Headline table

| Workload | Qasida | NumPy | Pure Python loops |
|---|---|---|---|
| dot(5000) | **8 µs** | 29 µs | 788 µs |
| matmul 64×64 | 615 µs | **343 µs** | 476,501 µs |
| loop, 1M array reads | 3,802 µs | — | — |

Notes, stated plainly:

- Qasida beats pure Python loops by ~100x on dot and
  ~775x on matmul, because it compiles to C. That is the
  honest comparison for "Python-like code, C-like speed".
- NumPy wins matmul (343 vs 615 µs) because it calls BLAS;
  Qasida's `tensor_matmul` is plain triple loops. At
  dot(5000) Qasida wins only because NumPy's call
  overhead dominates at that size — do not read that as
  "Qasida beats NumPy in general". A BLAS-backed matmul
  is future work, not a claim.
- Dot result agrees across all three: 83308.335 (Qasida
  prints 83308.3 — same value, shorter float printing).

## ML training (the numbers that motivated 0.5.0)

| Model | Forward nodes | Train time, 1500 steps |
|---|---|---|
| Scalar GPT, TinyStories (0.4.0) | 221,844 | single process OOM-killed pre-0.5.0; after the tape-freeing fix, one process completes (see CHANGELOG) |
| Tensor GPT, TinyStories (0.5.0) | 100 | **6.5 s total, 4.35 ms/step** |

The tensor model is the same architecture and data as the
scalar one (12,608 params, seq 8, vocab 500) with a
different init, so the comparison is structural (nodes,
time), not a perplexity race. Held-out perplexities:
scalar single-process 1079 → 385; tensor 549 → 283.

## What is NOT benchmarked here

- Mojo: not installed in this VM, so no Mojo numbers are
  claimed. Any Mojo comparison needs a machine with Mojo.
- PyTorch: not installed in this VM, so no PyTorch
  numbers are claimed either. The `.pt` weight-import
  branch is likewise unrun (see ML_STACK.md).
- GPU: kernel outputs are verified on Kaggle T4 (see
  examples/cuda/README.md), but no GPU training timing is
  claimed — the GPU training loop is code, not a run, in
  0.5.0 (see CHANGELOG).

## Cross-language update (22 Dec 2026, `tools/bench_vs/run_bench.py`)

Measured on Linux x86_64 (5-run median, single-threaded plain loops in every language — `matmul.fg` does **not** use `parallel_matmul`; all results verified identical):

### Apples-to-apples portable (`-O2`, no `-march=native`)

| Task | Qasida safe (`--portable`) | Qasida fast (`--portable`) | C (`cc -O2`) | Rust (`rustc -O`) | Go (`go build`) | Python 3 |
|---|---:|---:|---:|---:|---:|---:|
| `fib` | **8,384 µs**\* | 35,529 µs | 32,563 µs | 35,231 µs | 66,491 µs | 2,160,628 µs |
| `array_sum` | 2,816 µs | **1,979 µs** | 2,035 µs | 2,200 µs | 2,224 µs | 333,002 µs |
| `matmul` | **1,659 µs** | 1,696 µs | 1,664 µs | 2,732 µs | 3,573 µs | 937,725 µs |

### Native (`-O2 -march=native`)

| Task | Qasida safe (default) | C (`cc -O2 -march=native`) |
|---|---:|---:|
| `fib` | **7,643 µs**\* | 38,518 µs |
| `array_sum` | 3,207 µs | **2,113 µs** |
| `matmul` | 1,072 µs | **1,054 µs** |

*\*Note on `fib`:* Qasida's safe-mode `forge_add(fib(n-1), fib(n-2))` triggers a different GCC `-O2` optimization path on recursive calls than plain `+` (notice Qasida fast mode is 35,529 µs vs. C's 32,563 µs). Do **not** read `fib` as "Qasida is 4× faster than C in general." On `matmul`, Qasida matches C within ~1.7% at identical flags (`1,659` vs `1,664 µs` portable; `1,072` vs `1,054 µs` native). On `array_sum`, Qasida fast matches C (`1,979` vs `2,035 µs`), while safe mode pays ~1.38× (`2,816 µs`) for runtime checks not elided by the loop prover.

## Opt-in BLAS (`--blas`, `libopenblas.so.0` and reference `libblas.so.3`)

### OpenBLAS (`libopenblas0-pthread 0.3.26`, 5-run median, warmed up)

| Matrix size | Default (`forge_parallel_matmul`, 4 threads) | `--blas` (`cblas_dgemm`, OpenBLAS) | Speedup | Match |
|---|---:|---:|---:|---|
| 64×64 | 382 µs | **64 µs** | **5.97×** | `47.375` == `47.375` |
| 256×256 | 7,216 µs | **516 µs** | **13.98×** | `189.625` == `189.625` |
| 512×512 | 92,260 µs | **3,108 µs** | **29.68×** | `381.625` == `381.625` |

### Reference BLAS (`libblas.so.3`, prior run without OpenBLAS)

| Matrix size | Default (`forge_parallel_matmul`, 4 threads) | `--blas` (`cblas_dgemm`, reference BLAS) | Match |
|---|---:|---:|---|
| 64×64 | 433 µs | **226 µs** (1.9× faster) | `23.15` == `23.15` |
| 256×256 | 18,323 µs | **15,199 µs** (1.2× faster) | `100.68` == `100.68` |

## Phase C native AI kernels (`forge_lang/runtime/ai_kernels.c`, 22 Dec 2026)

Measured on Linux x86_64 (`cc -O3 -march=native`, `libopenblas0-pthread 0.3.26`, warmed up, 5-run median for matmul / 10-run median for matvec):

### `f32` matmul (`qas_f32_matmul` scalar vs `cblas_sgemm` OpenBLAS)

| Matrix size | Scalar `f32` | OpenBLAS `cblas_sgemm` | Speedup vs scalar `f32` | Speedup vs `f64` OpenBLAS above | Match |
|---|---:|---:|---:|---:|---|
| 64×64 | 39.2 µs | **15.7 µs** | 2.49× | 4.08× | `0.2408` == `0.2408` |
| 256×256 | 2,127.7 µs | **126.7 µs** | 16.80× | 4.07× | `0.2374` == `0.2374` |
| 512×512 | 20,793.6 µs | **741.6 µs** | **28.04×** | **4.19×** | `0.1241` == `0.1241` |

### `1024×1024` matvec (`f32` vs `Q8_0` vs `Q4_0`)

| Kernel | Weight bytes | Compression vs `f32` | Median latency | `out[0]` |
|---|---:|---:|---:|---:|
| `f32` scalar | 4,194,304 B | 1.00× | 1,598.0 µs | `-0.7200` |
| `f32` OpenBLAS (`cblas_sgemv`) | 4,194,304 B | 1.00× | **94.7 µs** (16.87×) | `-0.7200` |
| `Q8_0` portable scalar | 1,114,112 B | **3.76× smaller** | 1,476.8 µs | `-0.7226` |
| `Q8_0` AVX2+FMA (float inner) | 1,114,112 B | **3.76× smaller** | 473.3 µs (3.40× vs prior scalar) | `max_diff=1.43e-06` |
| `Q8_0` AVX2 int-dot (`_mm256_maddubs_epi16`) | 1,114,112 B | **3.76× smaller** | 410.6 µs (3.60× vs scalar) | `max_diff=0.0406` |
| `Q8_0` AVX2+F16C 4-row tiled + 3-worker pool | 1,114,112 B | **3.76× smaller** | **140.6 µs** (**10.11×** vs scalar `1,421.8 µs`) | 30-run median |
| `Q4_0` portable scalar | 589,824 B | **7.11× smaller** | 1,453.4 µs | `-0.7207` |
| `Q4_0` AVX2+FMA (float inner) | 589,824 B | **7.11× smaller** | 448.1 µs (3.32× vs prior scalar) | `max_diff=1.43e-06` |
| `Q4_0` AVX2 int-dot (`_mm256_maddubs_epi16`) | 589,824 B | **7.11× smaller** | 383.2 µs (3.87× vs scalar) | `max_diff=0.0422` |
| `Q4_0` AVX2+F16C 4-row tiled + 3-worker pool | 589,824 B | **7.11× smaller** | **150.2 µs** (**9.68×** vs scalar `1,453.4 µs`) | 30-run median |

At `2048×2048` (15-run median, same host, `-O3 -mavx2 -mfma -mf16c -pthread`):
- `Q8_0`: scalar `5,711.5 µs` → **`443.3 µs` (`12.88×`)**
- `Q4_0`: scalar `5,861.5 µs` → **`493.9 µs` (`11.87×`)**

Zero-copy mmap entry points (`qas_f32_matvec_off`, `qas_q8_0_matvec_off`, `qas_q4_0_matvec_off`) verify byte ranges before reading straight from mapped buffers (with an unaligned-offset fallback copy only for `f32`).

*Honest note:* `Q8_0`/`Q4_0` kernels use `#if defined(__AVX2__) && defined(__FMA__)` integer dot-product intrinsics (`_mm256_maddubs_epi16` + `_mm256_madd_epi16`), hardware `F16C` (`_cvtsh_ss` when `-mf16c` is enabled), 4-row register tiling, and a lazy serialized 3-worker pthread pool (Intel Xeon @ 2.00 GHz; **10.11×** / **9.68×** faster than portable scalar at `1024×1024`, now within **~1.48×–1.59×** of OpenBLAS `cblas_sgemv` `94.7 µs` while using **3.76× / 7.11× less RAM**). ARM NEON `vdotq_s32` and AVX-512 VNNI intrinsics are **not** yet implemented, and real external SLM checkpoints / `llama.cpp` head-to-head runs are **not** executed in this offline CI VM.

## Speed update (25 Dec 2026): O3 overflow elision & ablations

7-run median on `tools/bench_vs/array_sum.fg` (exact checksum `3218943598110137`, Intel Xeon @ 2.00 GHz):

| Variant | Median | Notes |
|---|---:|---|
| Qasida `--python` safe (O3) | **1,972 µs** | Bounds hoisted + overflow checks elided (`runs=[1823..2304]`) |
| C (`cc -O2`) | 2,112 µs | Portable `-O2` |
| C (`cc -O2 -march=native`) | 2,163 µs | Native `-O2` |
| Qasida hosted safe (pre-O3 mirror) | 3,304 µs | O3 is implemented in `forge_lang/loopproof.py`; not yet mirrored in `examples/selfhost_loopproof.fg` |

Ablations tested and kept honest:
- **`restrict` on generated C array pointers:** measured `elided -O3` `1,996 µs` vs `elided+restrict -O3` `2,021 µs` on `array_sum.fg` — **zero gain** (noise only). **Abandoned** to avoid unnecessary codegen churn.
- **Fat strings (`{ ptr, len }`):** ABI-breaking cross-backend change; documented with measured cold `check selfhost_parse.fg` (`7,957.9 ms` hosted vs `485.6 ms` Python) and phased rollout plan in [`docs/DESIGN_FAT_STRINGS.md`](DESIGN_FAT_STRINGS.md).
- **4-core parallel hosted rebuild (`tools/bootstrap_check.py`):** splits monolithic `qasida-hosted.c` into 4 balanced `-O1` TUs, cutting rebuild time from >10 min (600 s timeout) to ~3.5 min.

## Wave 2 update (29 Dec 2026, Qasida 3.0.1 + hosted O3 + SIMD + `qgrep` + `fstr.h` + `def_store`)

All numbers measured live on Linux x86_64 (Intel Xeon @ 2.00 GHz, 4 vCPU, AVX2/FMA/F16C/AVX-512):

### Cross-language `tools/bench_vs/run_bench.py` (default hosted binary, **safe mode**)

| Task | Qasida hosted SAFE (default) | Qasida hosted SAFE (`--portable`) | Rust (`rustc -O`) | C (`cc -O2`) | Go (`go build`) | Python 3 |
|---|---:|---:|---:|---:|---:|---:|
| `fib` (`9227465`) | **6,998 µs**\* | 7,880 µs\* | 33,322 µs | 31,200 µs | 64,759 µs | 2,163,225 µs |
| `array_sum` (`3218943598110137`) | 1,790 µs | **1,677 µs** | 1,805 µs | 1,975 µs | 2,019 µs | 331,730 µs |
| `matmul` (`4194304`) | **1,044 µs** | 1,658 µs | 2,687 µs | 1,636 µs | 3,254 µs | 935,456 µs |

*Hosted O3 overflow elision mirrored in `examples/selfhost_loopproof.fg` dropped default hosted `array_sum` from `3,256 µs` → `1,790 µs` (`1,677 µs` portable — faster than Rust `-O`, C `-O2`, and Go with zero `--fast` flag!). `*`fib` caveat still applies (GCC recursion quirk).*

### Quantized AI kernels (`forge_lang/runtime/ai_kernels.c` — hoisted `|vx|`, precomputed Q4_0 `xsum`, AVX2 quantize, prefetch, 3-worker pool)

| Size | Kernel | Scalar | Optimized AVX2+F16C+pool | Speedup vs scalar | Multi-thread OpenBLAS `cblas_sgemv` (`f32`) |
|---|---|---:|---:|---:|---:|
| `1024×1024` | `Q8_0` (3.76× smaller) | 1,432.2 µs | **88.2 µs** | **16.24×** | 37.9 µs |
| `1024×1024` | `Q4_0` (7.11× smaller) | 1,455.0 µs | **143.1 µs** | **10.17×** | 37.9 µs |
| `2048×2048` | `Q8_0` (3.76× smaller) | 5,769.2 µs | **334.5 µs** | **17.25×** | 184.7 µs |
| `2048×2048` | `Q4_0` (7.11× smaller) | 5,834.1 µs | **241.5 µs** | **24.16×** | 184.7 µs |

### Zero-copy SIMD literal search (`forge_lang/runtime/qsearch.c` vs `ripgrep` & GNU `grep`, exact line counts)

| Log size | `qgrep` (4T AVX2 mmap) | `qgrep` (1T AVX2 mmap) | `rg -F -c` (1T on single file) | GNU `grep -F -c` | Python 3 |
|---|---:|---:|---:|---:|---:|
| **50.0 MB** (`6,468` lines) | **7.83 ms** (6.24 GB/s) | 14.81 ms (3.30 GB/s) | 19.48 ms (2.51 GB/s) | 28.69 ms (1.70 GB/s) | 599.58 ms |
| **250.0 MB** (`32,343` lines) | **26.41 ms** (9.25 GB/s) | 65.04 ms (3.75 GB/s) | 70.70 ms (3.45 GB/s) | 131.56 ms (1.86 GB/s) | 2,931.36 ms |

*Honest note:* `qsearch.c` is fixed-string literal search only (no regex engine yet); `1T` comparison is apples-to-apples against `rg` single-file mode.

### 24-byte SSO NUL-safe strings (`forge_lang/runtime/fstr.h`) & definition-addressed check (`forge_lang/def_store.py`)
- **`fstr.h` (ASan+UBSan+`-Wpedantic` clean, Phase 1 runtime foundation — not yet default `str` ABI):** `sizeof(QasFStr) == 24`, 22-byte inline SSO (`0` heap allocs), NUL-safe (`len("ab\0cd") == 5`), 1 MB append in **`1.07 ms`**, 1M SSO strings in **`2.17 ms` (`0` heap allocs)**.
- **`def_store.py` (`qasida check --def-incremental` on 4,767-line `examples/selfhost_parse.fg`, 111 fns):** cold `1,093.5 ms` → **1-line body edit `154.9 ms`** (`1/111` rechecked, 110 cached) → unchanged warm **`36.7 ms`**.

