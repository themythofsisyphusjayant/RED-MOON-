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

## Update — segfault root cause and fix (27 Dec 2026, after 3.0.0)

The three segfaults above were root-caused the same day: stack
overflow in the hosted compiler's recursive checker at the
default 8 MB main-thread stack, exposed only through the
installed `qasida` entry point, which lacked the 64 MB
`RLIMIT_STACK` raise the repo shim already had. The raise is now
shared (`forge_lang/dispatch.py`) and covered by
`tests/test_hosted_stack_launcher_v1.py` (16/16, including the
three repros plus minimal variants under an 8 MB soft limit,
launcher and Python compiler agreeing). Fixed on `main`; PyPI
`qasida==3.0.0` remains affected until the next release. See
LIMITATIONS.md for workarounds on 3.0.0.
