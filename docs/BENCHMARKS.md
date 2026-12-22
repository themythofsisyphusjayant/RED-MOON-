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
