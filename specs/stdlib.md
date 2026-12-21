# Qasida stdlib specs — contracted functions and invariant structs

<!-- GENERATED FILE — DO NOT EDIT.
     Regenerate with: python3 tools/gen_specs.py
     tests/test_specs_v1.py regenerates this file and
     byte-compares it, so a hand edit (or a source change
     without regeneration) fails the test suite. -->

Every top-level standard-library function that carries a
contract (`requires` / `ensures`) or a declared effect
level, and every struct that carries an `invariant`
clause, extracted from `forge_lang/stdlib/*.fg` so the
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

- `old(expr)` inside `ensures` snapshots expr's entry
  value (scalar shapes only in v1, e.g. `old(len(xs))`,
  `old(xs[i])`, `old(s.field)`), so `result` can be promised
  against what the caller passed in.
- `invariant` is a struct's promise about its own fields,
  checked at construction and after field mutation in
  safe mode; breaking it blames the site that broke it.
  Inside functions taking the struct, the prover may use
  the invariant as a fact.

13 contracted/declared function(s) in 5 module(s); 4 invariant struct(s).

## `forge_lang/stdlib/bisect.fg`

### `bi_insort_int`

```qasida
fn bi_insort_int(xs: [int], x: int) -> [int]
    ensures len(result) == old(len(xs)) + 1
```

- Declared effect: none
- Inferred effect: `unconfined`

### `bi_insort_str`

```qasida
fn bi_insort_str(xs: [str], x: str) -> [str]
    ensures len(result) == old(len(xs)) + 1
```

- Declared effect: none
- Inferred effect: `unconfined`

## `forge_lang/stdlib/counter.fg`

### `counter_inc`

```qasida
fn counter_inc(c: Counter, k: int) -> Counter
    ensures len(result.keys) >= old(len(c.keys)) && len(result.keys) <= old(len(c.keys)) + 1
```

- Declared effect: none
- Inferred effect: `unconfined`

## `forge_lang/stdlib/decimal.fg`

### `dec_abs`

```qasida
fn dec_abs(n: int) -> int
    ensures result >= 0 && (result == old(n) || result == 0 - old(n))
```

- Declared effect: none
- Inferred effect: `unconfined`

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
    ensures result.len == old(s.len)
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

## `forge_lang/stdlib/color.fg` — invariant structs

### `Rgb`

```qasida
struct Rgb {
    r: int;
    g: int;
    b: int;
    invariant r >= 0 && r <= 255 && g >= 0 && g <= 255 && b >= 0 && b <= 255;
}
```

## `forge_lang/stdlib/rat.fg` — invariant structs

### `Rat`

```qasida
struct Rat {
    num: int;
    den: int;
    invariant den > 0;
}
```

## `forge_lang/stdlib/semver.fg` — invariant structs

### `SemVer`

```qasida
struct SemVer {
    major: int;
    minor: int;
    patch: int;
    invariant major >= 0 && minor >= 0 && patch >= 0;
}
```

## `forge_lang/stdlib/slice.fg` — invariant structs

### `Slice`

```qasida
struct Slice {
    arr: [int];
    off: int;
    len: int;
    invariant off >= 0 && len >= 0 && off + len <= len(arr);
}
```
