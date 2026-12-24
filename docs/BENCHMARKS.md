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
| `Q8_0` AVX2 int-dot (`_mm256_maddubs_epi16`) | 1,114,112 B | **3.76× smaller** | **410.6 µs** (3.60× vs scalar) | `max_diff=0.0406` |
| `Q4_0` portable scalar | 589,824 B | **7.11× smaller** | 1,483.7 µs | `-0.7207` |
| `Q4_0` AVX2+FMA (float inner) | 589,824 B | **7.11× smaller** | 448.1 µs (3.32× vs prior scalar) | `max_diff=1.43e-06` |
| `Q4_0` AVX2 int-dot (`_mm256_maddubs_epi16`) | 589,824 B | **7.11× smaller** | **383.2 µs** (3.87× vs scalar) | `max_diff=0.0422` |

*Honest note:* `Q8_0`/`Q4_0` kernels now use `#if defined(__AVX2__) && defined(__FMA__)` integer dot-product intrinsics (`_mm256_maddubs_epi16` + `_mm256_madd_epi16`) with per-call dynamic Q8 activation quantization (20-run median, Intel Xeon @ 2.00 GHz; **3.60×** / **3.87×** faster than portable scalar, trading ~0.04 max element diff vs f32 activation), alongside full GGML memory compression (`3.76×` / `7.11×`). ARM NEON `vdotq_s32` and AVX-512 VNNI intrinsics are **not** yet implemented (no ARM/VNNI test hardware in this VM), so OpenBLAS `cblas_sgemv` (`94.7 µs`) remains ~4.0×–4.3× faster for unquantized CPU matvec. Real external SLM checkpoints (e.g. SmolLM/Qwen GGUF) and `llama.cpp` head-to-head comparisons are **not** run in this offline CI VM.
