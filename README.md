# Qasida

A statically typed language that compiles to native code — and compiles itself.

[![Qasida v3.0.1](https://img.shields.io/badge/Qasida-v3.0.1-blue)](https://github.com/themythofsisyphusjayant/RED-MOON-/releases/tag/v3.0.1)
[![PyPI](https://img.shields.io/pypi/v/qasida.svg)](https://pypi.org/project/qasida/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Qasida is a language for safe, simple, fast tools, CLIs, and small ML programs. It was rebuilt from scratch after a research pass over what people are actually building in 2025–2026 — Zig, Mojo, Carbon, Gleam, Odin, Hare, Roc, Vale — and what developers praise and complain about in Rust, Go, Zig, and Mojo.

The conclusion that drives it: no single language has replaced Rust, Go, or C, and the ones gaining real production use have a narrow beachhead, not a promise to be good at everything. Qasida's beachhead is safe, simple, fast tools — with C-level latency and Python-style ML ease, in one binary.

Technical names (`forge.py`, `forge_lang`, `.fg` files) are unchanged for compatibility, so existing programs keep working.

## The problem

Most languages force a trade at the boundary between tools and ML: write the fast part in a systems language and the model part in Python, then glue them together across a process boundary. The glue is where the bugs, the latency, and the deployment pain live. Qasida's bet is that one language can cover both sides of that boundary — checked arithmetic and real tensors in the same program, compiled to one native binary with no runtime to install.

That bet sets the design, in four rules:

| Rule | What it means in practice |
|---|---|
| Safe by default | Checked integer arithmetic and bounds-checked indexing; a failure aborts with a readable message instead of wrapping or crashing. Fast mode is an explicit opt-in for hot code already validated in safe mode. |
| No null, no coercion | There is no null value and no implicit conversion. Casts are explicit (`x as float`). If a program compiles, its types mean what they say. |
| Immutable by default | Bindings are immutable unless declared `mut`. A plain array parameter is readonly inside the callee; write-through needs an explicit `mut xs: [int]` parameter. Mutation is visible in the signature, not hidden in a call. |
| Small to learn, complete to use | One syntax for tools and ML: structs, arrays, and string tools next to tensors, autograd, and a transformer stack — all in the standard library, not an add-on. |

What Qasida is **not**: a Rust or Go replacement, a kernel language, a browser language, or an ML ecosystem rival. Its scope is deliberate — tools, CLIs, servers, and small ML programs — and the roadmap is built outward from that beachhead, not from a feature checklist.

## Status

| Measure | Value |
|---|---|
| Language version | 3.0.1 (28 Dec 2026) |
| Compiler | Self-hosted — the Qasida compiler compiles itself, and is the default since 11 Nov 2026 (Python fallback: `forge.py --python`, or `QASIDA_COMPILER=python`) |
| Install | `pip install qasida` (PyPI, live since 16 Nov 2026) |
| Qasida code in repo | 1,406 `.fg` files, ~97,000 lines (counted 27 Nov 2026) |
| Standard library | 644 modules in `forge_lang/stdlib/` (644/644 check clean standalone) |
| Registry packages | 30 in `packages/` |
| Library program | 500 complete / 0 partial / 0 to build of 500 (100%, 26 Dec 2026) |
| License | MIT |

## What's new — 22 Dec 2026

A full day of verified landings on `main`, aimed at one direction: making Qasida safe for an AI-human team to build with, where authority growth and prompt injection are caught by the checker, not by review luck.

- **S1 Capability diff.** `qasida check --capability-diff OLD.fg NEW.fg` compares each function's effective authority and flags a patch when authority grows — a function gains a capability, a new IO function appears, or a ceiling widens even if unused. Narrowing and pure additions never flag. Verified: 10/10 authority-widening patches flagged, 0 false flags.
- **S2 `Untrusted<T>` + endorsement gate.** `qasida check --untrusted file.fg` taint-tracks external data (HTTP, files, argv, request bodies, LLM/tool output) through variables, transforms, containers, helper returns, and control flow. Consequential sinks — running commands, writing/renaming files, responding over HTTP — are checker errors unless the value passes `endorse(value, validator)`, the only declassifier. Printing untrusted data stays legal. Verified: 33/33 injection routes blocked in the test suite (30 original + 3 shared-array routes an external reviewer used to bypass an earlier version, now regression tests); 7/7 legitimate flows pass. That is a test-suite result, not a proof no other route exists. Honest limit: this stops control hijack, not persuasion.
- **Top-500 #107: overloading by arity and type** (both compilers). Ambiguous calls are errors, an overloaded function used as a value is rejected, and method/extern overloading is refused — conservative by design. Formatter idempotent.
- **Agent tooling (Phase A/B).** JSON diagnostics with stable E-codes, `check_multi`, a graph IR, a stdio MCP server, `--sandbox` (Landlock/seccomp, defence-in-depth — not a proof of isolation), and `verify --fuzz` / `--smt`.
- **ML loading (Phase C).** mmap safetensors/GGUF loaders with f32/Q8_0/Q4_0 kernels and an SLM demo, hardened in a follow-up audit pass — parsing untrusted model files is new attack surface and is treated that way.
- **Incremental cache (Phase D).** Warm compiles are dramatically faster via a content cache; invalidation correctness is the standing risk and is covered by cache tests whenever the compiler or stdlib changes.
- **Compiler quality.** Atomic print (one `printf` per statement, fixing a thread-interleaving race), monolith decomposition, complexity hotspots eliminated under a ratchet, full LSP (rename, symbols, semantic tokens), FFI/BLAS, docgen JSON, and CI hardening — strict-proof test hermeticity, a tools job (Ruff/Bandit/Semgrep), and macOS runner-starvation fixes so cancelled jobs no longer masquerade as failures.

What this does **not** claim: Qasida is a checked-promise language, not a verified one (see [THREAT_MODEL.md](THREAT_MODEL.md)). The sandbox, taint gate, and capability ceilings are compile-time and defence-in-depth controls, each with stated limits.

## What's new in 3.0.1

Released 28 Dec 2026 — [v3.0.1](https://github.com/themythofsisyphusjayant/RED-MOON-/releases/tag/v3.0.1) · `pip install qasida`

Patch release fixing defects found by the external validation kit and an independent review of 3.0.0:

- **Hosted compiler stack:** the installed `qasida` command now raises the stack limit the same way the repo shim did, fixing segfaults on ordinary nested-loop programs (bubble sort, sieve, computed-index assignment).
- **Untrusted gate:** `qasida check --untrusted` now tracks taint through shared arrays — a callee writing untrusted text into a caller's array, aliasing, and `push` are all flagged (33/33 injection routes blocked in the test suite; that is a test-suite result, not a proof no other route exists).
- **Hello world without OpenSSL:** OpenSSL is linked only when a program calls `http_get`, so a fresh install needs only Python and a C compiler; a clean-container CI job proves pip-install + hello.
- **Deep recursion** now fails with a readable `stack overflow (recursion too deep)` error instead of segfaulting.
- **Tests are machine-independent:** no hardcoded local paths.

Since 3.0.1 (on `main`, unreleased): explicit `mut` parameters close the immutability leak the reviewer found — a plain array parameter binds readonly in the callee (alias/push/nested/return routes included), and write-through must be declared `mut xs: [int]`. Struct fields remain shallow (an array inside a struct parameter is shared); see [validation/LIMITATIONS.md](validation/LIMITATIONS.md).

## What's new in 3.0.0

Released 27 Dec 2026 — [v3.0.0](https://github.com/themythofsisyphusjayant/RED-MOON-/releases/tag/v3.0.0) · `pip install qasida`

- **Top-500 complete: 500/500 HAVE, 0 PARTIAL, 0 GAP** (26 Dec 2026). Since 2.4.0 the catalogue closed out in full — the remaining language, library, OS-track, and tooling items all landed to the same bar (own test ALL PASS under both compilers, bootstrap 7/7 byte-identical, formatter idempotent).
- **Language surface.** Overloading by arity and type, extension methods, operator overloading, trait default methods, struct embedding, async/await over generators, and the macros/modules/const batch (mixins, first-class modules, anonymous structs, const functions, hygienic and procedural macros, type-level numbers, user-defined syntax, staged compilation) — one token-level expansion layer desugaring to core Qasida in both compilers.
- **Checked promises.** Contracts, invariants, effect levels and capability effects, assurance levels, counterexample errors, and the agent-safety work above (capability diff, `Untrusted<T>` endorsement gate) — authority growth and prompt injection caught by the checker, with stated limits in [THREAT_MODEL.md](THREAT_MODEL.md).
- **Honest v1 limits.** JNI/Go/Win32/ObjC interop is compile-checked only (running needs those toolchains); CUDA is simulate-only here (the hardware gate runs on Kaggle); the GC is an explicit-graph cycle collector, not a full tracing collector; user-defined syntax is statement-position only; WASM components are encoding only. Full detail in [CHANGELOG.md](CHANGELOG.md).

## What's new in 2.4.0

Released 27 Nov 2026 — [v2.4.0](https://github.com/themythofsisyphusjayant/RED-MOON-/releases/tag/v2.4.0) · `pip install qasida`

- **Top-500 sprint week: 398 of 500 (79.6%).** Since 2.3.0 the count climbed from 373 to 398: inferred error sets (#50), crash dumps (#60), labeled break/continue (#62), range syntax and wildcard match arms (#67, #76), value patterns in match (#69), comptime if (#70), walrus assignment expressions (#72), generator functions (#74), nested function definitions (#77), a checker-verified tail-call guarantee (#78), and single-threaded event loops (#80). Each landed to the full bar (bootstrap 7/7 byte-identical, full suite PASS under both compilers).
- **Real decoders and a public registry.** PNG decoder v2 (pure Qasida, 51 checks byte-exact), JPEG decoder 30/30 against PIL, and the public package registry live on GitHub Pages (30 packages).
- **Sprint library batches.** The Day 3 error-cluster libraries, Day 4 control-flow libraries, and Day 5 ergonomics (trailing commas, shadowing, underscore bindings) — all verified under both compilers.

## Quickstart

Requirements: Python 3 and a C compiler (`cc` / `gcc`).

```sh
pip install qasida
qasida --version       # Qasida 3.0.1
```

On systems with externally managed Python (Debian/Ubuntu), install into a virtual environment instead:

```sh
python3 -m venv ~/.venv/qasida && source ~/.venv/qasida/bin/activate
pip install qasida
```

From source:

```sh
git clone https://github.com/themythofsisyphusjayant/RED-MOON-
cd RED-MOON-
sh scripts/install.sh   # checks python3 + cc, installs qasida to ~/.local/bin
qasida --version
```

Run your first program — verified live against the PyPI 2.3.0 install, 21 Nov 2026:

```sh
qasida run examples/hello2.fg
```

```
sum = 7.5 len = 3
i = 0 xs[i] = 1.5
i = 1 xs[i] = 2.5
i = 2 xs[i] = 3.5
sqrt(2) = 1.41421 exp(1) = 2.71828
```

More to try:

```sh
qasida run examples/matrix.fg
qasida run examples/ml_linear_regression.fg
qasida run examples/benchmark_scaling.fg
qasida build examples/benchmark.fg -o bench
python3 forge.py test   # full test suite
```

New to programming? Start here, in simple words: [docs/HIGH_SCHOOL_GUIDE.md](docs/HIGH_SCHOOL_GUIDE.md). For a guided tour of the language, see [docs/TOUR.md](docs/TOUR.md). Writing Qasida with an AI agent? Point it at [skills/qasida/SKILL.md](skills/qasida/SKILL.md) — the in-repo agent skill: verified examples (extracted and run under both compilers by `tests/test_agent_skill_v1.py`), the gotchas that break model-written code, contracts/effect levels, and the verified-checkpoint workflow.

## External validation

Self-reported tests are not independent validation. The
[validation kit](validation/README.md) lets anyone install the
published release and check 22 classic programs, a seeded
differential fuzz against Python, and benchmarks in under ten
minutes — with known failures listed openly in
[validation/LIMITATIONS.md](validation/LIMITATIONS.md), including
three program shapes that currently segfault the hosted compiler.
Reviewers: start with
[validation/REVIEWER_GUIDE.md](validation/REVIEWER_GUIDE.md).

## Language in 30 seconds

```qasida
import "ml.fg";

fn main() -> int {
    let xs: [float] = [1.0, 2.0, 3.0];
    let mut total: float = 0.0;
    for v in xs {
        total = total + v;
    }
    println("mean =", mean(xs), "total =", total);
    return 0;
}
```

Types: `int` (64-bit), `float` (64-bit), `bool`, `str`, `[T]` arrays, plus user-defined **structs**:

```qasida
struct Point { x: float; y: float; }
let mut q: Point = Point { x: 3.0, y: 4.0 };
q.x = 6.0;
```

Casts are explicit: `x as float`, `y as int`. There is no null and no implicit conversion.

Builtins include `print` / `println`, `push`, `fail`, `assert`, `len`, `range`, `clock_micros`, `sqrt`, `exp`, `log`, `pow`, `abs`, `sin`, `cos`, `tan`, file I/O, string tools, HTTP builtins, and `peek32` / `poke32` / CSR builtins for the freestanding track. Standard library (`forge_lang/stdlib/`, `import "ml.fg"`): `dot`, `mean`, `relu`, `sigmoid`, `matmul`, plus `strings.fg`, `stats.fg`, `tensor.fg`, `autograd.fg`, `nn.fg`, and more.

### Feature map

| Area | What is in the language today |
|---|---|
| Types | `int`, `float`, `bool`, `str`, arrays, structs, explicit casts, no null, no implicit conversion |
| Safety | Checked arithmetic, bounds-checked indexing, immutable-by-default bindings and parameters |
| Control flow | `for` / `while`, `break` / `continue`, `if` / `else`, early `return`, `fail` |
| Functions | First-class enough for the library program; closures and higher-order functions are in progress under the Top-500 roadmap |
| I/O & strings | File I/O, string tools, formatting, regex (`regex.fg`, `regexfull.fg`), CSV, JSON, TOML, XML |
| Concurrency | `async.fg`, `channels.fg`, `workerpool.fg`, `pool.fg`, `taskqueue.fg` |
| Systems | `peek32` / `poke32`, CSR builtins, `ecall`, `trap_handler`, freestanding builds with no host OS |
| ML | Tensors, reverse-mode autograd, transformer blocks, Adam/AdamW, KV-cache inference, int8 quantization |
| Tooling | Package manager, formatter, LSP + VS Code extension, REPL, debugger `#line` info, browser playground |

## Architecture

Qasida compiles in a conventional pipeline — lexer, parser, type checker, C codegen, `cc` — but the compiler itself is written in Qasida. The hosted compiler is the default; the Python implementation remains as a fallback and as the reference for parity checks.

```mermaid
flowchart LR
    SRC["Qasida source<br/>.fg"] --> LEX["Lexer + Parser<br/>forge_lang/ + self-hosted<br/>sources in examples/selfhost_*"]
    LEX --> CHK["Type checker<br/>forge_lang/checker.py<br/>no null, no coercion,<br/>immutable by default"]
    CHK --> CG["Codegen — four backends"]
    CG --> C["C codegen<br/>forge_lang/codegen.py<br/>cc -O2 / -O3<br/>native binary"]
    CG --> RV["big32 codegen<br/>forge_lang/codegen_rv.py<br/>RISC-V assembly"]
    CG --> WASM["WASM codegen<br/>forge_lang/codegen_wasm.py<br/>browser playground"]
    CG --> CUDA["CUDA emit<br/>forge_lang/codegen_cuda.py<br/>GPU kernels, Tesla T4"]
```

| Stage | Implementation | Notes |
|---|---|---|
| Lexer / parser | `forge_lang/` (Python) + self-hosted Qasida sources in `examples/selfhost_*` | The hosted compiler's lexer, parser, checker, inference, and codegen are Qasida programs |
| Type checker | `forge_lang/checker.py` + hosted checker | No null, no coercion, immutable by default; one-message errors |
| C codegen | `forge_lang/codegen.py` + hosted codegen | Safe mode: checked arithmetic, bounds checks, `-march=native` by default; fast mode: `-O3 -march=native`, unchecked |
| big32 codegen | `forge_lang/codegen_rv.py` | Straight to RISC-V assembly for the big32 CPU — no C in the middle |
| WASM codegen | `forge_lang/codegen_wasm.py` | Powers the browser playground |
| CUDA emit | `forge_lang/codegen_cuda.py` | GPU kernels, verified on a real Tesla T4 |

**Self-hosting, verified.** The hosted compiler bootstraps byte-identically (7/7 bootstrap emits byte-identical at the 2.3.0 bar), and every release fix is verified against the full bar: corpus 99/99, regression 62/62, fuzz 86/86 in both modes, parity 96/96, full suite PASS under both compilers. The two compilers are kept in lockstep — a hosted emit that disagrees with the Python emit is a bug, not a difference of opinion.

**Modes.** Safe mode is the default: checked integer arithmetic, bounds-checked indexing, and runtime contract checks (`requires`/`ensures` clauses with caller/callee blame — `old(expr)` inside `ensures` snapshots a scalar entry value, e.g. `old(len(xs))` — and struct `invariant` clauses checked at construction and after field mutation), aborting with a readable message instead of wrapping or crashing. Fast mode (`--mode fast`, `-O3 -march=native`, unchecked) is an explicit opt-in for hot code you have already validated in safe mode; it strips contract checks too — promises are trusted, not checked. Effect levels (`effect total` / `never_panics` / `unconfined` clauses, inferred for every function and listed with their governing source by `qasida check --dump-effects`) are checked at compile time and erased at runtime; a declaration stronger than the inferred level is an error naming the witness. A file may state the promise once with a top-of-file `effect total;` default holding every top-level function defined in that file to the level, with `effect partial` as the per-function opt-out; defaults never leak across imports. Assurance levels (`assurance checked` / `contracted` / `proved` clauses, or a top-of-file `assurance contracted;` default with `assurance partial` opt-out) state how much evidence stands behind a function's promises — `checked` is type/safe-mode runtime checks only, `contracted` carries a clause with runtime residue allowed, `proved` additionally has a governing `total`/`never_panics` effect promise and zero runtime residue at counted contract sites in this program (program-relative, deliberately not SPARK's Bronze/Silver/Gold/Platinum) — checked at compile time with a witness when the evidence falls short, erased at runtime, and listed with evidence counts by `qasida check --dump-assurance`. Capability ceilings (`capabilities none` / `capabilities console, file` clauses, or a top-of-file `capabilities <set>;` default with `capabilities partial` opt-out) state which IO domains — `clock`, `console`, `file`, `machine`, `net`, `process` — a function may touch, inferred as the union over its builtins and callees with unknown callees (extern, indirect, `try_call`) widening to all six; a declared set narrower than inferred is a checker error with a witness chain, ceilings are erased at runtime, and `qasida check --dump-capabilities` lists each inferred set with its governing ceiling. A ceiling is a compile-time promise, not a sandbox. Counterexample errors: an assurance `proved` residue error or a default argument provably violating `requires` shows concrete values where the interval prover can construct them — a certain `counterexample: i = 5, len(xs) = 2`, a labelled `possible counterexample: ... (consistent with the known facts; the prover cannot rule it out)`, or the honest `no counterexample found; not proved` — and runtime contract/invariant blame carries the clause atoms' actual values (arrays as `len(...)` only, strings truncated to 32 chars with their length; fast mode strips checks and values together). The contracted stdlib surface — signatures, `requires`/`ensures` clauses, effect, assurance and capability levels and invariant structs, readable without the bodies — is generated into [specs/stdlib.md](specs/stdlib.md) by `python3 tools/gen_specs.py` (do not hand-edit it; `tests/test_specs_v1.py` regenerates and byte-compares, so specs cannot silently drift from source). `--portable` reproduces the old `-O2` behaviour exactly. What all of this does and does not guarantee — trusted base, known holes, non-goals — is stated in [THREAT_MODEL.md](THREAT_MODEL.md): a checked-promise language, not a verified one.

## Performance

All numbers below are measured, not projected, and the regressions are reported alongside the wins. Full detail: [docs/BENCHMARKS.md](docs/BENCHMARKS.md).

### Quant latency vs C

Safe mode vs C `-O3`, median of 5, re-measured 20 Nov 2026 (Qasida time / C time; lower is better; run dir `blackmoon-iso/quant/run-20261120-24320/`):

| Benchmark | Qasida safe vs C -O3 | Reading |
|---|---:|---|
| Order-book update | 1.10× | Within ~10% of C |
| Tick processing | 3.49× | Still 3.49× slower; cause is a single checked-add site, fix in progress |
| Black–Scholes | 0.97× | Faster than C |
| Monte Carlo | 0.84× | Faster than C |
| Matrix multiply | 1.99× | ~2× off C in safe mode; buffer provenance (push-built arrays), a redesign, not a tuning fix |
| Allocation | 1.34× | Within ~a third of C |

![Qasida safe-mode time vs C -O3, quant benchmarks](figures/benchmarks_quant.png)

Qasida safe-mode time vs C `-O3`, median of 5, re-measured 20 Nov 2026. Green bars beat C; the dashed line is parity. Tick processing (3.49×) and matrix multiply (1.99×) are the two known safe-mode gaps — the first is a single checked-add site with a fix in progress, the second a buffer-provenance redesign.

In fast mode (`-O3 -march=native`), matrix multiply ties C at ~12.5k µs / 20 reps, and fast mode ties or beats C everywhere else. The 2.3.0 release numbers (order-book 1.03–1.08×, tick 3.71×, Black–Scholes 0.91–0.98×, Monte Carlo 0.92–1.01×, matmul 2.09–2.14×) held on re-measurement within noise, except matmul's 5-run batch, which looked 27% faster until the 9-round interleaved min comparison (1.99× vs 2.0× recorded) showed it was a machine regime, not a compiler gain.

### Compile time

Hosted compiler 2.3.0, cold medians, re-measured 20 Nov 2026:

| Program | Hosted, cold | Python compiler, cold |
|---|---:|---:|
| Medium program (255 lines) | 0.57 s | 0.62 s |
| Checker (5,254 lines) | 6.2 s | 2.0 s |
| Codegen (6,898 lines) | ~35.8 s | 7.0 s |

![Compile time, hosted vs Python compiler, cold medians](figures/compile_time.png)

Cold compile times, medians, 20 Nov 2026 (log scale). The hosted compiler matches Python on a small program but is slower on the two large emits — the codegen case regressed 34% against the 26.6 s recorded at release, and is under investigation.

Warm re-compiles use the emitted-C cache: 0.004 s for the medium program, ~0.2 s for the 6,898-line codegen. Two things to be plain about: the codegen case regressed 34% against the 26.6 s recorded at release, and the Python compiler is currently faster than the hosted binary on the two large emits. Both are under investigation. The 6.77× / 12.28× / 16.42× speedups quoted at the 2.2.0 release (vs 2.1.0) are therefore not quoted here as current — the recorded Python baseline they were measured against (3.8 s / 79.6 s / 437.3 s) is stale; Python has since improved to the numbers above.

### Microsecond latency, measured

A dot product is the unit of ML work. Real Qasida timing (`examples/benchmark_scaling.fg`, safe mode, 100 repetitions each, measured 26 Oct 2026 — your numbers will vary):

| Vector size | Average time per dot |
|------------:|---------------------:|
| 1,000       | 1.03 µs |
| 5,000       | 5.98 µs |
| 10,000      | 10.67 µs |
| 20,000      | 21.59 µs |

![Dot-product scaling](figures/benchmark_scaling.png)

Roughly 1 microsecond per 1,000 elements — linear, as it should be for contiguous arrays. Against NumPy and pure Python (26 Oct 2026, `docs/BENCHMARKS.md`): `dot(5000)` at 8 µs vs NumPy 29 µs vs pure Python loops 788 µs; `matmul 64×64` at 615 µs vs NumPy 343 µs (BLAS wins — Qasida's `tensor_matmul` is plain triple loops, and a BLAS-backed matmul is future work, not a claim).

```sh
python3 forge.py run examples/benchmark.fg            # safe mode
python3 forge.py run examples/benchmark.fg --mode fast # -O3 -march=native, unchecked
```

## ML in Qasida

- **Tensors** (`forge_lang/stdlib/tensor.fg`): shape + flat data, matmul, softmax, GELU. **Autograd** (`forge_lang/stdlib/autograd.fg`): a real reverse-mode tape — no hand-written backward code.
- **Transformer blocks** (`forge_lang/stdlib/nn.fg`): Linear, LayerNorm, causal attention, MLP, Adam/AdamW, schedules, clipping, checkpoints, int8 quantization, sampling.
- **Tiny GPT** (`examples/tiny_gpt.fg`): 1 block, 1 head, 776 params, trained by autograd on one sentence — loss 2.274 → 0.360 in ~5 seconds. Generation at this size loops or rambles; the training is the proof.
- **Inference** (`forge_lang/stdlib/inference.fg`): KV-cache steps match a full forward exactly (diff 0). **GPU**: fused attention / LayerNorm / embedding / fp16 kernels in `examples/cuda/`, verified on Kaggle Tesla T4.
- **TinyStories word GPT** (`examples/gpt_tinystories.fg`): real TinyStories data, 12,608 params, held-out perplexity 1078.88 → 385.06 in the single-process run (26 Oct 2026). Sampled output is real words in salad order — not fluent sentences. The tensor version of the same model (100 forward nodes vs 221,844 scalar nodes) trains 1,500 steps in 6.5 s total, 4.35 ms/step, with held-out perplexity 549 → 283.

The loss surface for the linear-regression example (`examples/ml_linear_regression.fg`, data `y = 2x + 1`). Gradient descent walks down this bowl toward the star at `w = 2, b = 1, loss = 0`.

![3D loss surface](figures/loss_3d.png)

The same run, traced: `w` and `b` converge toward their true values (2 and 1) over 500 gradient-descent iterations, from the real output of `examples/ml_regression_trace.fg` (26 Oct 2026).

![Regression convergence](figures/regression_convergence.png)

Final result after 500 iterations: `w = 2.0211, b = 0.923818`, prediction for `x=6`: `13.0504` — close to the true `w = 2, b = 1, prediction = 13`, not exact, and that honesty matters.

A tiny MLP doing XOR (`examples/ml_mlp_xor.fg`, hand-set sigmoid weights, no Python runtime, no GPU framework):

```
xor 0 0 = 0 (raw 4.54391e-05)
xor 0 1 = 1 (raw 0.999955)
xor 1 0 = 1 (raw 0.999955)
xor 1 1 = 0 (raw 4.54391e-05)
```

![XOR heatmap](figures/xor_heatmap.png)

```sh
python3 forge.py run examples/tiny_gpt.fg      # trains + generates
python3 forge.py run examples/inference_demo.fg # KV-cache proof
python3 tools/simulate_cuda.py                  # CUDA mirrors
```

## Standard library

644 modules in `forge_lang/stdlib/`, plus 30 registry packages in `packages/`. A sample of the coverage — every module named here exists in the tree:

| Area | Modules |
|---|---|
| ML & numerics | `tensor`, `autograd`, `nn`, `ml`, `numpy`, `pandas`, `sklearn`, `scipy`, `fft`, `quant`, `linearmodels`, `svm`, `clustering`, `decisiontree`, `xgboost`, `lightgbm`, `keras`, `transformers`, `ppo`, `bandits`, `gym`, `rl` |
| Data & formats | `csv`, `json`, `toml`, `xml`, `ini`/`dotenv` config, `markdown`, `mdhtml`, `tarball`, `gzip`, `zlib`, `huffman`, `base64`, `hashlib`, `hmac`, `jwt` |
| Systems & web | `http_server`, `http_client`, `rest`, `webhook`, `regex`, `regexfull`, `sql`, `db`, `fsutils`, `pathlib`, `osinfo`, `spawn`, `tempfile` |
| Concurrency | `async`, `channels`, `workerpool`, `pool`, `taskqueue`, `parallel`, `ratelimit`, `retry-backoff` |
| Everyday | `strings`, `strutils`, `stats`, `statistics`, `datetime`, `dates`, `timezone`, `calendar`, `uuid`, `semver`, `slugify`, `textwrap`, `unittest`, `test`, `log`, `profiler`, `cli`, `cli-table`, `tui`, `plot`, `svg`, `canvas` |
| Geometry & shapes | `vec2`, `vec3`, `triangle`, `rect`, `circle`, `sphere`, `cone`, `cylinder`, `torus`, plus the full polyhedron set |
| Registry packages | `units`, `money`, `geometry`, `interest`, `loans`, `tax`, `statistics`, `matrices`, `vectors`, `primes`, `fractions`, `roman`, `morse`, `cooking`, `budget`, `grades`, `dice`, `colors`, `speed`, `angle`, `bases`, `bmi`, `checks`, `data`, `factors`, `percentages`, `polynomials`, `search`, `sorting`, `textstats` |

The library program behind this is a 500-item roadmap (`docs/LIBRARY_ROADMAP_100.md`, catalog `docs/TOP_500_FEATURES.md`, tracker `docs/TOP_500_PROGRESS.md`) — Mojo / Python / Rust / Go equivalents, built in Qasida itself:

| Status | Count (11 Nov 2026 recount) |
|---|---:|
| Complete (HAVE) | 71 |
| Partial (PARTIAL) | 62 |
| To build (GAP) | 367 |
| **Total** | **500** |

Next in priority: #42, error wrapping with context — currently blocked on a design choice (new syntax vs helper function vs Result method).

## Ecosystem

The full tooling is documented in `docs/ECOSYSTEM.md`:

- **Package manager:** `qasida pkg init/add/build/run/test/list` — vendored dependencies, no registry needed · 30 registry packages in `packages/` (units, money, geometry, interest, …)
- **Formatter:** `qasida fmt <file.fg> [--check]` — idempotent, canonical style
- **Language server:** `qasida lsp` — real-checker diagnostics + completion, with a VS Code extension in `editors/vscode/qasida/` (highlighting, snippets, diagnostics + completion via LSP, Run/Check/Format/Build commands)
- **REPL:** `qasida repl` — keep `let` definitions, evaluate expressions
- **Debugger:** `build --debug` emits `#line` info
- **Playground:** `web/playground.html` — the real compiler under Pyodide, programs run as WebAssembly, no install
- **HTTP server:** `http_listen` / `accept` / `read_request` / `respond` builtins + routing demo, verified live with curl
- **Regex engine:** `forge_lang/stdlib/regex.fg` — literals, `.`, `*` `+` `?`, classes, `\d \w \s`, `^` `$`
- **CI:** `.github/workflows/ci.yml` runs the test suite, formatter check, and ecosystem examples

## Qasida on big32 — the language, running on its own CPU

Qasida has a second backend: instead of C (x86), it can compile straight to RISC-V assembly for **big32**, the 32-bit CPU in the [`BIG-32`](https://github.com/themythofsisyphusjayant/BIG-32) repo. A Qasida program compiled this way runs on big32 in simulation — no x86, no C compiler in the middle.

```sh
python3 forge.py build --target big32 examples/big32/hello.fg -o out/hello
# -> out/hello.s (big32 assembly) + out/hello.hex (for the simulator)
python3 tests/run_big32_tests.py   # model + Verilog, compared with x86
```

Verified programs (`examples/big32/`, each run on x86, in the big32 Python model, and in Icarus Verilog, with identical UART):

| Program | UART output |
|---|---|
| `hello.fg` | `hello from Forge on big32` / `forge + big32` |
| `sum.fg` | `sum = 55` |
| `fib.fg` | `fib = 55` (recursive, the call-spill proof) |
| `muldiv.fg` | `mul = 83810205`, `div = 14 rem = 2`, `neg = -42` |
| `loop_call.fg` | `total = 14`, `len = 5 xs[2] = 4` |
| `forge_os.fg` | Forge OS demo — boots, runs two apps, halts via ECALL |

**Freestanding track:** `--freestanding` builds without any host OS, with raw memory (`peek32`/`poke32`), bitwise operators, CSR builtins, an `ecall` builtin, and a `trap_handler` hook. The full roadmap is `docs/FREESTANDING.md` — the path to a bootable Qasida kernel. The from-scratch OS itself now lives in its own repo: [**MOON-OS**](https://github.com/themythofsisyphusjayant/MOON-OS).

Other backends: **WASM** (`--target wasm`) and **CUDA** emit (`examples/cuda/`, verified on a real Tesla T4).

## Layout

```
forge.py              CLI: check / build / run / emit / fmt / doc / lsp / repl / test,
                      --mode safe|fast, --target native|big32|wasm, --freestanding
forge_lang/           lexer, parser, checker, inference, C codegen, big32 + WASM codegen, driver
                      (plus the self-hosted Qasida compiler — the default since 11 Nov 2026)
forge_lang/stdlib/    644 modules: ml, strings, stats, tensor, autograd, nn, regex, http_server, ...
examples/             768 .fg files: hello2, matrix, benchmark, ML regression, MLP XOR, tiny GPT,
                      big32/, os/, cuda/, trig_demo, selfhost_*
editors/vscode/qasida/   VS Code extension (LSP client: diagnostics, completion, hover, definition,
                         symbols, formatting, references)
packages/             30 registry packages (units, money, geometry, interest, ...)
docs/                 HIGH_SCHOOL_GUIDE.md (start here) · TOUR.md · ECOSYSTEM.md · FREESTANDING.md
                      STABILITY.md · BENCHMARKS.md · FFI.md · DEBUGGING.md · TOP_500_PROGRESS.md
figures/              README figures — benchmark_scaling, loss_3d, xor_heatmap, regression_convergence
                      regenerate via scripts/make_figures.py; benchmarks_quant.png and compile_time.png
                      are from the 20 Nov 2026 re-test (blackmoon-iso/quant/run-20261120-24320/)
tests/                test suite + programs that must fail safely
SPEC_V2.md            the v2 language specification
THREAT_MODEL.md       guarantees, trusted base, known holes, non-goals
RESTART.md            why v2 was restarted, and what the research locked in
CHANGELOG.md          what is in each release, and what is honestly not done yet
```

## Project map

```mermaid
flowchart TD
    CLI["forge.py — CLI (qasida)"] --> LANG["forge_lang — lexer, parser, checker"]
    LANG --> NAT["codegen: native C → gcc"]
    LANG --> WASM["codegen_wasm: WebAssembly"]
    LANG --> RV["codegen_rv: big32 RISC-V"]
    LANG --> CUDA["codegen_cuda: GPU emit"]
    NAT --> APPS["examples/apps — Moon Notes, Gallery, Browser, Code"]
    NAT --> ML["stdlib — tensor, autograd, nn, gpt + libraries"]
    RV --> OS["MOON-OS — from-scratch OS in Qasida (own repo)"]
    ML --> LIBS["Library program — 500 items, numpy + pandas first"]
```

## Project status

| Track | State |
|---|---|
| Language 3.0.1 | Released 28 Dec 2026, on PyPI; self-hosted compiler is the default |
| Quant latency (Fixes 1–3) | Complete and verified to the full bar; re-measured 20 Nov, held within noise |
| Compile speed (Steps 2–6) | Done at 2.2.0, but the 20 Nov re-test shows the codegen case regressed 34% and Python now beats hosted on large emits — under investigation, not yet fixed |
| Standard library | 644 modules (644/644 check clean standalone); Top-500 at 500/500 complete (100%, 26 Dec 2026) |
| big32 backend | Verified programs run identically on x86, Python model, and Verilog; freestanding track in progress toward a bootable kernel |
| MOON-OS | Separate repo; OS work continues there, in Qasida |
| VS Code extension | Complete (diagnostics, completion, dot-completion, hover, definition, symbols, formatting, references); unpublished (needs a publisher account) |
| Registry | 30 packages live on the public registry (GitHub Pages, read-only static host) — `qasida pkg add-static https://themythofsisyphusjayant.github.io/RED-MOON-/registry-static <name>@<ver>` |

### Known limits

Qasida is production-oriented, not a finished Rust/Go/Mojo rival. The public registry is live at https://themythofsisyphusjayant.github.io/RED-MOON-/registry-static/ (read-only static host; publishing is via git). It still has no fluent text generation, no big32 float division / ordered comparisons / printing / casts, and no PNG/JPEG loading. The playground's end-to-end run in a real browser is not yet verified here. The Step-6 emitted-C cache can serve stale C across compiler rebuilds — clear `/tmp/qasida_cache/` after a rebuild. The compile-speed regression on the largest file, and the Python compiler currently beating the hosted binary on large emits, are open and under investigation. The lifetime-allocator slice has not landed: the kernel builds to 4,319 words but the Python big32 model has 4,096 words of instruction memory. Full details — what is done, what is not, and what is next — live in [CHANGELOG.md](CHANGELOG.md) and `SPEC_V2.md`, not hidden.

## Dedication

*For Kavya — to whom this qasida, this ode, is dedicated.*

## Links

- **PyPI:** [pypi.org/project/qasida](https://pypi.org/project/qasida/) — `pip install qasida`
- **Releases:** [github.com/themythofsisyphusjayant/RED-MOON-/releases](https://github.com/themythofsisyphusjayant/RED-MOON-/releases) — latest: [v3.0.1](https://github.com/themythofsisyphusjayant/RED-MOON-/releases/tag/v3.0.1)
- **Changelog:** [CHANGELOG.md](CHANGELOG.md)
- **Docs:** [docs/HIGH_SCHOOL_GUIDE.md](docs/HIGH_SCHOOL_GUIDE.md) (start here) · [docs/TOUR.md](docs/TOUR.md) · [docs/ECOSYSTEM.md](docs/ECOSYSTEM.md) · [docs/FREESTANDING.md](docs/FREESTANDING.md) · [docs/FFI.md](docs/FFI.md) · [docs/DEBUGGING.md](docs/DEBUGGING.md) · [docs/STABILITY.md](docs/STABILITY.md) · [docs/BENCHMARKS.md](docs/BENCHMARKS.md) · [docs/COMPILE_TIME.md](docs/COMPILE_TIME.md) (compile-time baseline, staged targets, methodology — reproduce with `tools/bench_compile.py`) · [THREAT_MODEL.md](THREAT_MODEL.md) (guarantees, trusted base, known holes)
- **OS track:** [MOON-OS](https://github.com/themythofsisyphusjayant/MOON-OS) · **CPU track:** [BIG-32](https://github.com/themythofsisyphusjayant/BIG-32)
