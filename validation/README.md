# Qasida external validation kit

Qasida has extensive self-reported tests. This kit exists because
that is not the same as independent validation. It lets a stranger
install the published release and check real programs, differential
behaviour and speed in under ten minutes — and see the known
failures, not just the passes.

## One-command reproduce

```sh
pip install qasida==3.0.1
git clone https://github.com/themythofsisyphusjayant/RED-MOON-
cd RED-MOON-
python3 validation/run_validation.py --all
```

Requirements: Python 3 and a C compiler (`cc`/`gcc`), same as
Qasida itself. On externally managed Python, install into a venv.

Options:

- `python3 validation/run_validation.py` — 22 tasks only.
- `--all` — tasks, differential fuzz, benchmarks.
- `--python-compiler` — run tasks with the Python compiler
  (`qasida --python`) instead of the hosted self-hosted compiler.
  Comparing the two is itself a useful check: see
  [LIMITATIONS.md](LIMITATIONS.md).

Exit code is 0 only if everything selected passes. Known failures
are printed separately and never counted as passes.

## What each check proves — and does not prove

| Check | Proves | Does not prove |
|---|---|---|
| `tasks/` (22 classic programs: FizzBuzz, primes, sorting, CSV/config parsing, file round-trip, structs/enums, contracts, …) with expected stdout in `expected.json` | The published 3.0.1 install compiles and correctly runs ordinary programs using only builtins, on your machine | Correctness on programs unlike these; stdlib breadth (tasks deliberately avoid imports so a plain pip install works anywhere); production readiness |
| `fuzz_differential.py` (200 seeded arithmetic/string/list cases vs Python) | Agreement with Python semantics on those generated cases, reproducibly (fixed seed) | Agreement everywhere; negative-modulo and overflow semantics differ by design and are excluded — see LIMITATIONS |
| `bench.py` (3 programs, compiled binary vs CPython, median of 5, outputs must match) | Speed on these three small programs on your machine, with methodology printed | Anything about C, Rust or Go — no such claim is made; compile time is reported separately, not hidden |
| `known_failures/` (3 minimal programs) | Honest current defects: these segfaulted the hosted compiler in 3.0.0, pass under `--python`, and pass on 3.0.1 (the runner reports their current status) | That these are the only defects. Finding more is the point of this kit |

## Found something?

- Read [REVIEWER_GUIDE.md](REVIEWER_GUIDE.md) for a 30-minute
  structured review.
- File a report with the
  [external validation issue template](../.github/ISSUE_TEMPLATE/external_validation.md).
  A failing program with exact commands is the most valuable
  contribution this project can receive right now.
- Current honest state, including the ecosystem/users gap:
  [LIMITATIONS.md](LIMITATIONS.md).
- Results recorded when this kit was built:
  [RESULTS.md](RESULTS.md). Your numbers will differ by machine;
  that is expected, and reporting them is welcome.
