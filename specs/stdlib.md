# Qasida stdlib specs — contracted functions

<!-- GENERATED FILE — DO NOT EDIT.
     Regenerate with: python3 tools/gen_specs.py
     tests/test_specs_v1.py regenerates this file and
     byte-compares it, so a hand edit (or a source change
     without regeneration) fails the test suite. -->

Every top-level standard-library function that carries a
contract (`requires` / `ensures`) or a declared effect
level, extracted from `forge_lang/stdlib/*.fg` so the
promise can be read without reading the body.

- `requires` is the caller's promise, checked at entry in
  safe mode; breaking it blames the caller.
- `ensures` is the callee's promise about `result`,
  checked at every return; breaking it blames the callee.
- The inferred effect level (`total` < `never_panics` <
  `unconfined`) is what effect inference proves about the
  body standalone: `total` never panics, does no IO and
  terminates; `never_panics` cannot panic but may do IO
  or loop; `unconfined` is the conservative default when
  a panic source is unproved. `unknown` means the module
  does not check standalone, so no level is claimed.
  Ambient out-of-memory / stack overflow are outside the
  ladder. A kept contract proves only the promise that
  was written — this is a checked promise, not a proof
  that the function computes the right answer.

Functions without contracts or a declared level are not
listed; their inferred levels are available per module
via `qasida check --dump-effects <file>`.

9 contracted/declared function(s) in 2 module(s).

## `forge_lang/stdlib/operator.fg`

### `op_div`

```qasida
fn op_div(a: int, b: int) -> int
    requires b != 0
```

- Declared effect: none
- Inferred effect: `unconfined`

### `op_getitem_int`

```qasida
fn op_getitem_int(xs: [int], i: int) -> int
    requires i >= 0 && i < len(xs)
    ensures result == xs[i]
```

- Declared effect: none
- Inferred effect: `total`

### `op_getitem_str`

```qasida
fn op_getitem_str(xs: [str], i: int) -> str
    requires i >= 0 && i < len(xs)
    ensures result == xs[i]
```

- Declared effect: none
- Inferred effect: `total`

### `op_mod`

```qasida
fn op_mod(a: int, b: int) -> int
    requires b != 0
```

- Declared effect: none
- Inferred effect: `unconfined`

## `forge_lang/stdlib/slice.fg`

### `slice_get`

```qasida
fn slice_get(s: Slice, i: int) -> int
    requires i >= 0 && i < s.len
    ensures result == s.arr[s.off + i]
```

- Declared effect: none
- Inferred effect: `unconfined`

### `slice_len`

```qasida
fn slice_len(s: Slice) -> int
    ensures result == s.len
```

- Declared effect: none
- Inferred effect: `total`

### `slice_of`

```qasida
fn slice_of(arr: [int], off: int, len: int) -> Slice
    requires off >= 0 && len >= 0 && off + len <= len(arr)
    ensures result.len == len && result.off == off
```

- Declared effect: none
- Inferred effect: `unconfined`

### `slice_set`

```qasida
fn slice_set(s: Slice, i: int, v: int) -> Slice
    requires i >= 0 && i < s.len
    ensures result.len == s.len
```

- Declared effect: none
- Inferred effect: `unconfined`

### `slice_sub`

```qasida
fn slice_sub(s: Slice, off: int, len: int) -> Slice
    requires off >= 0 && len >= 0 && off + len <= s.len
    ensures result.len == len
```

- Declared effect: none
- Inferred effect: `unconfined`
