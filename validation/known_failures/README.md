# Known failures

Minimal programs that are valid Qasida, pass under the Python
compiler (`qasida --python run <file>`), and segfault the hosted
compiler in 3.0.0 (exit 139). They are kept here, unhidden, and
the validation runner reports their status on every run. When
one starts passing, LIMITATIONS.md and this folder get updated
in the same change that fixes it.

| File | Shape | Expected output |
|---|---|---|
| `hosted_nested_range_bound.fg` | Bubble sort, nested `for j in range(2 - i)` | `7 19 42` |
| `hosted_computed_index_assign.fg` | `c[i * 2 + j] = ...` in nested loops | `2 8` |
| `hosted_sieve_flags.fg` | Sieve flags array, nested while loops | `15` |
