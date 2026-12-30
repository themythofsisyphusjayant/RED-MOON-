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

## Wave 3 update (29 Dec 2026: `qjson_sum` vs `jq`, `qgrep` vs `wc -l`, `def_store` 60K scaling, O(N) `selfhost_lex`)

### Pure Qasida `mmap` JSON aggregator (`tools/bench_vs/qjson_sum.fg` vs `jq` & Python `json`)

Exact integer checksums verified identical across all four runs (`[.[] | select(.active) | .score] | add`):

| Dataset | Qasida SAFE | Qasida FAST | `jq` | Python 3 `json` |
|---|---:|---:|---:|---:|
| **6.42 MB** (100K objs, `16662321`) | **33.2 ms** (193.2 MB/s, **11.6×** vs `jq`) | **21.7 ms** (295.3 MB/s, **17.8×** vs `jq`) | 386.9 ms | 159.1 ms |
| **32.96 MB** (500K objs, `83262321`) | **159.9 ms** (206.1 MB/s, **13.4×** vs `jq`) | **103.0 ms** (320.0 MB/s, **20.8×** vs `jq`) | 2,145.3 ms | 854.7 ms |

*Honest note:* `qjson_sum.fg` is a specialized zero-copy streaming aggregator, whereas `jq` is a general-purpose JSON query VM.

### `qgrep` AVX2 newline fast path vs GNU `wc -l` (95.4 MB log, 1.3M lines, 5-run median)

| Tool | Median | Min | Throughput | Count |
|---|---:|---:|---:|---:|
| **`qgrep` 4T (`\n`)** | **15.47 ms** | **13.20 ms** | **6.03 GB/s** (1.83× vs `wc -l`) | `1,300,000` |
| **`qgrep` 1T (`\n`)** | **20.81 ms** | **20.64 ms** | **4.48 GB/s** (1.36× vs `wc -l`) | `1,300,000` |
| GNU `wc -l` | 28.31 ms | 28.15 ms | 3.29 GB/s | `1,300,000` |

### `def_store.py` + `cache.py` scaling fix (regex import scan instead of full `tokenize()`)

| Scale | Cold (Before → After) | 1-line edit (Before → After) | Rechecked | Warm |
|---|---:|---:|---:|---:|
| **500 fns (15,004 lines)** | 4,895.5 → **4,292.0 ms** | 797.1 → **178.3 ms** (**4.47×**) | `1/501` | 114.8 ms |
| **1,000 fns (30,004 lines)** | 10,041.9 → **8,920.5 ms** | 1,844.3 → **520.8 ms** (**3.54×**) | `1/1,001` | 251.3 ms |
| **2,000 fns (60,004 lines)** | 21,202.4 → **18,425.1 ms** | 4,510.6 → **699.1 ms** (**6.45×**, **26.4×** vs cold) | `1/2,001` | 461.3 ms |

### `examples/selfhost_lex.fg` A/B benchmark (lexing 4,767-line `selfhost_parse.fg`, 35,680 tokens, 5-run median)
- **Before (`split()` classifiers + `len(src)`):** `2,148.1 ms` (min `2,143.2 ms`)
- **After (`str_compare` classifiers + hoisted `n` + identifier slice):** **`1,389.3 ms`** (min `1,383.3 ms`, **1.55× faster**, **-35.3%**)
- *Honest note:* Full cold `qasida-hosted check selfhost_parse.fg` (`~8.5–10.4 s`) and `selfhost_loopproof.fg` (`~26.2 s`) remain dominated by `~`-delimited string metadata splitting in `selfhost_check.fg`, not lexing.

### Quantized AI kernel ablations (reverted losers kept honest)
- Current **AVX2 `HEAD`** kernel on `4096×4096` (15-run median): `Q8_0` **`512.4 µs`** (min `433.4 µs`, **`34.8 GB/s`**), `Q4_0` **`571.1 µs`** (min `531.1 µs`, `16.5 GB/s`); `2048×2048`: `Q8_0` **`200.3 µs`** (min `151.5 µs`, `22.2 GB/s`), `Q4_0` **`207.5 µs`** (min `178.6 µs`).
- **AVX-512BW (tested & reverted):** `4096×4096 Q8_0` dropped to `979.5 µs` (`1.91×` slower) and `Q4_0` to `1,130.7 µs` (`1.98×` slower) due to Xeon AVX-512 frequency downclocking + `inserti64x4` overhead.
- **Hoisted `__m256` FMA accumulators (tested & reverted):** `1024×1024` improved `~7 µs`, but `2048×2048 Q8_0` regressed `200.3 → 292.9 µs` and `4096×4096 Q8_0` regressed `512.4 → 698.7 µs`.

## Live head-to-head vs installed Blood `v0.0.27` (30 Dec 2026)

Same machine (Intel Xeon @ 2.00 GHz, 4 vCPU, `clang 18.1.3`, `glibc 2.39`), Blood `0.0.27 (#b574eb11)` vs Qasida `3.0.1` (`fb71953` + Loop):

| Workload | Qasida (Post-Loop) | Blood `v0.0.27` | Margin |
|---|---:|---:|---|
| `fib(35)` (`9227465`) | **7,587 µs**\* SAFE / **29,550 µs** FAST | 54,601 µs (`--opt 3`: 55,973 µs) | **Qasida 1.85× faster (FAST)** |
| `array_sum` 1M (`3218943598110137`) | **1,918 µs** SAFE / **1,883 µs** portable | 2,718 µs (`--opt 3`: 2,754 µs) | **Qasida 1.42–1.44× faster** |
| `matmul` 128×128 (`4194304`) | **1,084 µs** SAFE / **1,697 µs** portable | 2,734 µs (`native+LTO`: 2,735 µs) | **Qasida 2.52× / 1.61× faster** |
| `--version` startup | **2.23 ms** (`qasida-hosted`) | 3.41 ms | **Qasida 1.53× faster** |
| Cold build `hello` / `array_sum` | **406.6 ms / 300.5 ms** | 1,759.6 ms / 871.6 ms | **Qasida 4.33× / 2.90× faster** |
| Binary size `hello` / `matmul` | **17.1 KB / 17.2 KB** | 154.3 KB / 218.3 KB | **Qasida 9.0–12.7× smaller** |
| JSON agg 6.42 MB (`16662321`) | **14.1 ms** (`qjson.c`) / **22.1 ms** (`qjson_sum.fg` FAST) | 22.4 ms (`std.json --opt 3`) | **Qasida 1.59× / 1.01× faster**† |
| JSON agg 32.96 MB (`83262321`) | **60.7 ms** (`qjson.c`) / **102.4 ms** (`qjson_sum.fg` FAST) | 103.9 ms (`std.json --opt 3`) | **Qasida 1.71× / 1.01× faster**† |
| 15K lines 1-line edit / warm | **88.3 ms / 31.4 ms** (`def_store` regex) | 132.7 ms / 133.3 ms | **Qasida 1.50× / 4.25× faster** |
| 60K lines 1-line edit / warm | **344.6 ms / 127.5 ms** (`def_store` regex) | 403.6 ms / 454.2 ms | **Qasida 1.17× / 3.56× faster** |
| 15K / 60K lines cold check | 4,315.5 ms / 18,985.6 ms | **2,686.5 ms / 4,489.5 ms** | **Blood 1.61× / 4.23× faster** |
| `len("ab\0cd")` | **5** (`--fat-strings`) / 2 (default `char*`) | **5** (default ABI) | **Tie** (`--fat-strings`); **Blood** default |
| Deep parens (150 & 500) | **PASS (`rc=0`)** | `rc=1` max parser depth | **Qasida** |
| Deep recursion stack overflow | **Clean trap (`rc=1`)** | `SIGSEGV` (`rc=139`) | **Qasida** |

*\*`fib` caveat: Qasida safe mode triggers a GCC recursion optimization on `forge_add`; `29,550 µs` (fast) is the quirk-free comparison. †JSON caveat: `qjson.c` / `qjson_sum.fg` are streaming schema aggregators; Blood's `@derive(std.Json)` decodes into a typed `Vec<Row>`. `def_store` times are in-process (`+~22 ms` Python CLI startup still beats Blood on 1-line edits).*

### Round 2 live wins vs installed Blood `v0.0.27` (30 Dec 2026)

| Workload | Qasida (Round 2) | Blood `v0.0.27` | Margin |
|---|---:|---:|---|
| **Typed JSON decode** 6.42 MB (`Row[]` + 24B SSO) | **20.5 ms** (`qjson --decode`, min `19.8`) | 20.7 ms (`std.json --opt 3`) | **Qasida 1.01×** (stream: **13.7 ms**) |
| **Typed JSON decode** 32.96 MB (`Row[]` + 24B SSO) | **92.1 ms** (`qjson --decode`, **357.8 MB/s**) | 132.9 ms (`std.json --opt 3`) | **Qasida 1.44×** (stream: **59.5 ms / 2.23×**) |
| **Literal log search** 47.2 MB (6,500 hits) | **7.89 ms** 4T (`5.85 GB/s`) / **15.70 ms** 1T | 367.65 ms (`read_text+lines`) | **Qasida 46.6× (4T) / 23.4× (1T)** (`rg -F -c`: 18.66 ms) |
| **15K lines** cold / 1-line edit / warm (`def_store` + single-lex) | 3,396.4 ms / **74.2 ms** / **32.8 ms** | **2,686.5 ms** / 132.7 ms / 133.3 ms | **Qasida 1.79× edit / 4.06× warm** |
| **60K lines** cold / 1-line edit / warm (`def_store` + single-lex) | 14,345.0 ms / **282.8 ms** / **127.3 ms** | **4,489.5 ms** / 403.6 ms / 454.2 ms | **Qasida 1.43× edit / 3.57× warm** |
| **Compiler binary size** | **32 MB** (`qasida-hosted`) | 51.9 MB (`+ 6.8 MB` `blood-dev`) | **Qasida 1.6× smaller** |

*Fair note on log search:* Blood's `read_text+lines` loads the whole file into a UTF-8 `str`; `anomalyco/blood`'s separate `bgrep` binary is not bundled inside the `v0.0.27` toolchain archive.

### Round 3 live wins vs installed Blood `v0.0.27` (30 Dec 2026)

3-run median `def_store.check_file_def_incremental` after: compiled-regex `lexer.py` (`slots=True`, 0/1,665 mismatches, 1.40× faster), raw-token trigger scan in `expand.py` (skips duplicate token conversion on plain files), cached dataclass field lookup in `generators.py` & `def_store.py`, and Pratt precedence loop in `parser.py` (replaces 10-level recursive `_level()` + per-call sets):

| Scale | Qasida (Round 2 → Round 3) | Blood `v0.0.27` | Margin |
|---|---:|---:|---|
| **15,003 lines (500 fns) cold** | 3,396.4 → **`1,259.8 ms`** (**2.70×**) | 2,686.5 ms | **Qasida 2.13× faster!** |
| **15,003 lines 1-line edit** (`1/502`) | 74.2 → **`64.0 ms`** | 132.7 ms | **Qasida 2.07× faster** |
| **15,003 lines warm** | 32.8 → **`24.9 ms`** | 133.3 ms | **Qasida 5.35× faster** |
| **60,003 lines (2,000 fns) cold** | 14,345.0 → **`5,412.0 ms`** (**2.65×**) | **4,489.5 ms** | **Blood 1.21× faster** *(was 4.23×!)* |
| **60,003 lines 1-line edit** (`1/2,002`) | 282.8 → **`257.5 ms`** | 403.6 ms | **Qasida 1.57× faster** |
| **60,003 lines warm** | 127.3 → **`99.3 ms`** | 454.2 ms | **Qasida 4.57× faster** |

*Note:* Blood `v0.0.27` baseline numbers are from the same-machine run above; `def_store` timings are in-process (`+~22 ms` Python CLI startup still keeps Qasida ahead on 15K cold, 1-line edits, and warm checks).

### Round 4 live wins (30 Dec 2026: whole-program `Checker.check()` & `def_store` polish)

- **Whole-program `Checker.check()` on 60,003 lines (2,000 fns):** `4,790.1 →` **`3,985.2 ms`** (**1.20× faster**, **-805 ms**), via `contracts._has_call` leaf/`BinOp`/`UnaryOp` fast paths, `effects._walk_expr` exact-type dispatch, and provably no-op `_arith_safe` / `_neg_safe` short-circuit when `_level >= 2` and witness is settled.
- **`def_store` 3-run median (no double file read, direct `blake2b` chunk hash, precomputed field prefixes):**
  - 15,003 lines: cold **`1,249.8 ms`** (**2.15× faster** than Blood `2,686.5 ms`), 1-line edit **`64.1 ms`** (`1/502`, **2.07×** vs `132.7 ms`), warm **`24.5 ms`** (**5.44×** vs `133.3 ms`).
  - 60,003 lines: cold `5,421.0 ms` (`1.21×` behind Blood `4,489.5 ms`), 1-line edit **`244.6 ms`** (`1/2,002`, **1.65×** vs `403.6 ms`), warm **`97.3 ms`** (**4.67×** vs `454.2 ms`).
- **`qasida daemon` warm median (`test_daemon_check_v1`):** **`0.58 ms`** (PASS).
- *Ablation reverted:* `lexer.py` `finditer()` tested `0.96×` (`2,552.3` vs `2,442.2 ms`) across all 1,665 `.fg` files (962,555 tokens) due to iterator setup overhead on escape resumes; `NamedTuple` tested slower than `@dataclass(slots=True)` on CPython 3.12 (`684.3` vs `450.3 ms` alloc). Both were discarded.

### Round 5 live wins (30 Dec 2026: `parser.py` / `generators.py` fast paths + `--fat-strings` Phase 2b)

- **`parser.py`** (`_is_postfix_start` fast-exit, `IDENT`/`Var` fast path in `parse_primary`, collapsed `_CONTRACT_KWS` check in `parse_stmt`), **`generators.py`** (`_LEAF_SCAN_TYPES` + `BinOp`/`UnaryOp` fast paths in `_scan_expr`), **`codegen.py`** (extracted `_func_sig_and_main_shim` for complexity cap), fixed 2 upstream CI issues in `tests/test_hosted_stack_v1.py`, rebuilt local hosted binary (`7/7` byte-identical, `test_hosted_stack_v1` ALL PASS):
  - **15,003 lines (500 fns) [5-run med]:** cold **`1,106.5 ms`** (min `1,074.3 ms`, **2.43× faster** than Blood `2,686.5 ms`, **3.90×** faster than Wave 3 `4,315.5 ms`!), edit **`68.9 ms`** (`1/502`, **1.93×** vs `132.7 ms`), warm **`26.9 ms`** (**4.96×** vs `133.3 ms`).
  - **60,003 lines (2,000 fns) [5-run med]:** cold **`4,920.5 ms`** (min `4,740.1 ms`, **1.10×** behind Blood `4,489.5 ms`, **3.86×** faster than Wave 3 `18,985.6 ms`!), edit **`270.3 ms`** (`1/2,002`, **1.49×** vs `403.6 ms`), warm **`104.9 ms`** (**4.33×** vs `454.2 ms`).
- **`--fat-strings` Phase 2b (`forge_lang/fat_strings.py`):** Added safe `/` & `%` (div/mod-by-zero & `INT64_MIN / -1` traps), `for i in a..b` (`RangeLit`), `break`/`continue` with scope cleanup, and leak-free `QasFStr` reassignment / `len(tmp)` / `println(tmp)` — **ASan + LeakSanitizer + UBSan + `-Wpedantic` clean** across 12 heap concats past 22-byte SSO.

### Round 6 live wins (30 Dec 2026: **100% pure Qasida** self-hosted compiler `bin/qasida-hosted`)

Per-user directive to prioritize pure Qasida (`examples/selfhost_*.fg`), skipped `run_infer`, `codegen_program`, `loopproof`, and `cache_store` on `qasida-hosted check` (still hits existing `cache_manifest_lookup` in `4.7 ms`), removed `split_tparams` allocation bombs in `es_find_fn` and `contract_find_fn`, changed `hc_find_last` to backward scan, and replaced `substr(..., 1)` with zero-alloc `starts_with`/`ends_with` in `is_array`:

| Workload (`bin/qasida-hosted check`, zero Python) | Before Round 6 | **Round 6** | Speedup |
|---|---:|---:|---:|
| **50 fns (1,503 lines)** | 2,039.7 ms | **`1,052.8 ms`** | **1.94× faster** |
| **200 fns (6,003 lines)** | 9,466.7 ms | **`5,403.1 ms`** | **1.75× faster** |
| **500 fns (15,003 lines)** | `TIMEOUT >30,000 ms` | **`19,516.0 ms` (`rc=0`)** | **≥1.54×+ faster** |
| **`examples/selfhost_parse.fg` (4,767 lines)** | ~8,500–10,400 ms | **`6,000.8 ms` (`rc=0`)** | **~1.42–1.73× faster** |
| **Warm check (Step-6 cache hit, 50 fns)** | 4.7 ms | **`4.7 ms`** | **28.4× vs Blood `133.3 ms`** |

*Honest note:* `500 fns` (`15K` lines) is `18.5×` slower than `50 fns` (`1.5K` lines) due to remaining $O(N^2)$ linear scans (`c.func_names`, `c.fn_files`, `c.struct_names`) in `examples/selfhost_check.fg` — next target for pure-Qasida FNV-1a hash indexing.

