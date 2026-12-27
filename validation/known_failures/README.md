# Known failures

Minimal programs that are valid Qasida, pass under the Python
compiler (`qasida --python run <file>`), and segfaulted the
hosted compiler in 3.0.0 (exit 139) through the installed
`qasida` command. Root cause: the installed entry point did not
raise the main-thread stack limit for the hosted compiler's
recursive checker, while the repo shim did. Fixed on `main`
after 3.0.0 (shared raise in `forge_lang/dispatch.py`); the
published `qasida==3.0.0` still crashes until the next release.
They are kept here, unhidden, as regression repros, and the
validation runner reports their status on every run.

| File | Shape | Expected output |
|---|---|---|
| `hosted_nested_range_bound.fg` | Bubble sort, nested `for j in range(2 - i)` | `7 19 42` |
| `hosted_computed_index_assign.fg` | `c[i * 2 + j] = ...` in nested loops | `2 8` |
| `hosted_sieve_flags.fg` | Sieve flags array, nested while loops | `15` |
