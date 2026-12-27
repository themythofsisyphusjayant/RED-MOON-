# Validation kit results — 27 Dec 2026

Recorded when the kit was built, against a clean venv install of
the published `qasida==3.0.0` from PyPI (not the repo checkout),
on x86_64 Linux, Python 3.12.3. Reproduce with
`python3 validation/run_validation.py --all`; your machine's
numbers will differ.

## Tasks

22/22 tasks pass under the hosted compiler, stdout matching
`expected.json` exactly. Expected outputs were cross-checked
against known values (fib(20)=6765, 15 primes below 50 summing
to 328, Collatz(27)=111 steps peaking at 9232, mean/variance/
stddev 5/4/2, and so on).

Three natural first versions of tasks (bubble sort, sieve,
matrix multiply) segfaulted the hosted compiler; the shipped
tasks use equivalent forms that pass on both compilers, and the
crashing forms are preserved in `known_failures/` — see
LIMITATIONS.md. That is a defect in 3.0.0, reported here rather
than hidden by the workaround.

## Differential fuzz

200/200 seeded cases match Python (seed 20261227): integer
arithmetic, comparisons, string length/substring/equality, list
length/indexing. Positive operands only, by design.

## Benchmarks (median of 5, compiled binary vs CPython)

| Program | Qasida | Python | Python/Qasida | Build |
|---|---|---|---|---|
| array_sum (1M loop) | 12.7 ms | 158.2 ms | 12.4x | 0.4 s |
| fib(25) recursive | 1.8 ms | 40.1 ms | 22.9x | 0.4 s |
| string_build (20k appends) | 4.6 ms | 32.3 ms | 7.1x | 0.4 s |

Outputs matched exactly. Three small programs, one machine, no
claim about C/Rust/Go. Compile time is shown, not excluded
silently.
