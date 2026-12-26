# Compile time — baseline, target, methodology

Measured 20 Dec 2026. Every number below comes from a run of
`tools/bench_compile.py` (or the large-file check named inline)
on the machine described under Methodology. Targets are
labelled as targets; nothing here claims a target is met
unless the measured table says so.

## Baseline (20 Dec 2026, hosted binary at cc -O1)

Median of per-program medians across the five benchmark
programs (range across programs in parentheses), milliseconds:

| compiler | mode | cold cache | warm cache |
|---|---|---|---|
| hosted (-O1) | check | 72 (64–94) | 36 (35–37) |
| hosted (-O1) | emit | 71 (68–95) | 36 (35–37) |
| hosted (-O1) | build (emit + cc -O2) | 445 (424–493) | 383 (355–405) |
| hosted (-O0, previous binary) | check | 77 (68–101) | 39 (37–44) |
| hosted (-O0, previous binary) | emit | 78 (69–105) | 38 (37–45) |
| hosted (-O0, previous binary) | build | 441 (395–467) | 390 (386–418) |
| Python (`--python`) | check | 158 (147–173) | 156 (154–180) |
| Python (`--python`) | emit | 157 (150–177) | 157 (154–175) |
| Python (`--python`) | build | 513 (505–584) | 536 (493–562) |

Per program, median/min in ms, hosted (-O1) then Python,
each as check cold/warm, emit cold/warm, build cold/warm:

| program | hosted check | hosted emit | hosted build | Python check | Python emit | Python build |
|---|---|---|---|---|---|---|
| tools/bench_vs/fib.fg | 64/61 · 37/35 | 68/62 · 35/35 | 493/412 · 383/380 | 147/142 · 155/141 | 150/141 · 154/145 | 513/479 · 508/492 |
| tools/bench_vs/matmul.fg | 94/92 · 35/34 | 95/90 · 37/35 | 445/436 · 392/380 | 172/161 · 174/165 | 177/167 · 175/169 | 584/556 · 562/515 |
| examples/contracts_demo.fg | 89/87 · 36/34 | 91/87 · 37/36 | 443/436 · 405/381 | 173/158 · 156/152 | 157/151 · 157/152 | 518/499 · 536/500 |
| examples/effects_demo.fg | 72/69 · 36/36 | 71/69 · 36/34 | 461/417 · 364/357 | 158/145 · 180/147 | 158/148 · 166/149 | 505/494 · 493/490 |
| examples/hello2.fg | 64/61 · 36/34 | 71/63 · 35/34 | 424/383 · 355/346 | 156/147 · 154/148 | 151/145 · 155/150 | 509/480 · 542/472 |

Large file (supplementary, check only, cold cache, interleaved,
median of 5): `examples/selfhost_parse.fg` (3,368 lines plus
imports) — hosted -O1 **6.10 s** (min 6.03), previous hosted
-O0 **6.95 s** (min 6.91). The Python compiler rejects this
file under `check` (no `fn main`), so there is no Python
number. Emitting the full hosted CLI
(`examples/selfhost_cli.fg`) with the previous -O0 binary took
9 min 09 s in a single run under load; the -O1 binary has not
been measured on it, so no claim is made.

What the baseline says, plainly:

- Small-program check/emit is already fast warm (~36 ms
  hosted) and under 100 ms cold at the median.
- **Build is dominated by `cc -O2`**, not by Qasida: warm
  emit is ~36 ms but warm build is ~383 ms, so roughly
  320–350 ms of every build is the C compiler optimising the
  ~58–65 KB of emitted C (runtime header included). The
  emitted-C cache does not cache the binary, so a repeat
  build pays `cc` in full every time.
- The Python compiler pays ~155 ms before it starts
  (interpreter + imports); it has no cache, so cold and warm
  are the same.
- Large files are the weak spot: seconds for check on
  compiler-sized sources, minutes to emit the whole CLI.

## The -O1 rebuild (landed with this baseline)

The shipped hosted binary was previously built `cc -O0`
(29,768,184 bytes) because `cc -O1` was OOM-killed during the
effects slice. On 20 Dec 2026 the rebuild succeeded on a
quieter machine: emit `examples/selfhost_cli.fg` with the
hosted compiler (37,004,558 bytes of C), then

```
cc -O1 -U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=0 -std=gnu11 \
   -pthread -o qasida-hosted cli.c -lm -lssl -lcrypto
```

giving a 25,162,744-byte binary (md5
`05a54c61f4e59235df15168f1cc34365`, in both `bin/` and
`forge_lang/bin/`).

The `-D_FORTIFY_SOURCE=0` is load-bearing and measured, not
cosmetic: Ubuntu's gcc enables `_FORTIFY_SOURCE=3` by default
at `-O1` and above, and with it the -O1 binary checked
`selfhost_parse.fg` in **13.54 s median (n=2)** — about twice
as slow as the -O0 binary it replaced (6.95 s). The generated
C is string-op heavy, and the fortified `__*_chk` wrappers
cost more than -O1 gains. With fortify off (the same setting
the old -O0 binary effectively had — fortify needs -O1+), -O1
is 6.10 s, **12% faster than -O0** on the large file and
6–13% faster on cold check/emit for the small programs;
warm-cache and build numbers are within noise of -O0 because
they are dominated by process startup and `cc` respectively.
Emitted C is byte-identical between the -O0, -O1 and Python
compilers on the benchmark programs and the bootstrap demos;
no language or compiler semantics changed.

## Targets (staged; a target is not an achievement)

Inspired by Rattle's goal of sub-100 ms debug edit-to-binary,
stated honestly against the baseline above:

| # | target | status at baseline |
|---|---|---|
| T1 | warm check/emit, small program, hosted: < 50 ms median | **met** (36 ms) |
| T2 | cold check/emit, small program, hosted: < 100 ms median | **met** on this machine (64–95 ms; matmul is close to the line) |
| T3 | warm build (repeat edit-to-binary, cache hit): < 250 ms median | **not met** (355–405 ms; `cc -O2` is the wall — needs a binary cache or an opt-in fast/debug cc mode, both design decisions, not done) |
| T4 | incremental edit-to-binary < 100 ms (Rattle-style) | **not met**, far: needs T3 plus avoiding `cc` on the edit path entirely |
| T5 | large-file check (`selfhost_parse.fg`): < 5 s median | **not met** (6.10 s) |
| T6 | Python check/emit, small program: < 100 ms median | **not met** (~155 ms; import/startup bound) |

Re-measure with `tools/bench_compile.py` before claiming any
of T3–T6; update this file's baseline table with the new
run's machine and date rather than editing numbers in place.

## Methodology

```
python3 tools/bench_compile.py --reps 5 \
    --compilers hosted-o0,hosted-o1,python \
    --extra-hosted hosted-o0=<previous -O0 binary> \
    --extra-hosted hosted-o1=<new -O1 binary>
```

- Programs: `tools/bench_vs/fib.fg`, `tools/bench_vs/matmul.fg`,
  `examples/contracts_demo.fg` (stdlib import + contracts),
  `examples/effects_demo.fg` (effect declarations),
  `examples/hello2.fg`.
- Modes: `check` (type-check only), `emit` (check + emit C),
  `build` (emit + `cc -O2 -march=native` to a binary), via
  `python3 forge.py [--python] <mode> <program>`.
- Cold = `/tmp/qasida_cache` (the hosted emitted-C cache)
  deleted before the timed run. Warm = the same command run
  once untimed first. The Python compiler has no cache; it is
  measured both ways for comparability.
- 5 repetitions, all 90 (program × compiler × mode × cache)
  cells interleaved in rotated order each round, so machine
  drift is spread across cells. Median and min reported.
- Machine: shared Linux x86_64 VM, 4 CPUs visible, 7.8 GiB
  RAM, load average ~1.4–1.9 during the run (other work was
  running on the cell), Python 3.12.3, cc 13.3.0
  (Ubuntu 13.3.0-6ubuntu2~24.04.1). Shared-VM noise is real:
  treat ±10% as noise, and build medians especially (one
  cold-build median, fib hosted -O1 at 493 ms, sits well
  above its 412 ms min). Numbers from a quiet dedicated
  machine will differ; the shape (warm emit ≪ build,
  Python startup-bound, large files slow) is the durable part.

## Binary cache (26 Dec 2026, batch Y #420)

The Python compiler driver now caches built binaries keyed on
the full emitted C source + cc flags + link environment
(`~/.cache/qasida/bin`, override `QASIDA_BIN_CACHE_DIR`,
disable `QASIDA_NO_BIN_CACHE=1`; freestanding/debug/
external-link builds are skipped). A repeat build of identical
input copies the cached binary instead of paying `cc` — the T3
wall above. Measured in `tests/test_systems_batch_y_v1.py` on
`examples/hello2.fg` (shared VM, single run each, treat as
indicative): cold build ~449 ms, cached build ~132 ms,
byte-identical binary. The remaining cached-build cost is
Python startup + check/emit. T3 (<250 ms warm build) is met on
this measurement for the Python driver; the hosted driver's
build path does not have the cache yet (named limit), and
T4/T5/T6 remain open.
