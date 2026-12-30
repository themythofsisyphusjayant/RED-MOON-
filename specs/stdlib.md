# Qasida stdlib specs — contracted functions and invariant structs

<!-- GENERATED FILE — DO NOT EDIT.
     Regenerate with: python3 tools/gen_specs.py
     tests/test_specs_v1.py regenerates this file and
     byte-compares it, so a hand edit (or a source change
     without regeneration) fails the test suite. -->

Every top-level standard-library function that carries a
contract (`requires` / `ensures`), a declared effect
level, a governing file effect default, a declared
assurance level, a governing file assurance default, a
declared capability ceiling, or a governing file
capabilities default,
and every struct that carries an `invariant`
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

Functions without contracts, a declared level or a file
effect default are not listed; their inferred levels are
available per module via `qasida check --dump-effects
<file>` (which also prints each level's governing source:
declared / file-default / opt-out / inferred).

- A file may open with `effect <level>;`: every top-level
  function defined in that file is held to the level
  unless it declares its own level or opts out with
  `effect partial`. Entries below name the file default
  where it governs; an opt-out entry says so.
- Assurance levels (`checked` < `contracted` < `proved`)
  state how much evidence stands behind a function's
  promises: `checked` is type/safe-mode runtime checks
  only, `contracted` carries a clause (runtime residue
  allowed), `proved` additionally has a governing
  `total`/`never_panics` effect promise and zero runtime
  residue at counted contract sites in the program being
  checked. `proved` is program-relative, so no stdlib
  function declares it; stdlib adoption is `contracted`
  where a clause already exists. A file may open with
  `assurance <level>;` like the effect default, with
  `assurance partial` as the per-function opt-out.
  `qasida check --dump-assurance <file>` lists each
  function's level with its evidence counts.
- Capability ceilings (`capabilities clock, console, file,
  machine, net, process`, or `capabilities none`) state
  which IO domains a function may touch, inferred as the
  union over its builtins and callees (unknown callees —
  extern, indirect, `try_call` — widen to all six). A
  declared set narrower than the inferred set is a checker
  error with a witness chain. `total` implies the empty
  set; `never_panics` constrains panics, not capabilities.
  A file may open with `capabilities <set>;` like the
  effect default, with `capabilities partial` as the
  per-function opt-out. `qasida check
  --dump-capabilities <file>` lists each function's
  inferred set with its governing ceiling. A ceiling is a
  compile-time promise, not a sandbox: it says which
  domains, not which files/hosts, and not read-vs-write.

- `old(expr)` inside `ensures` snapshots expr's entry
  value (scalar shapes only in v1, e.g. `old(len(xs))`,
  `old(xs[i])`, `old(s.field)`), so `result` can be promised
  against what the caller passed in.
- `invariant` is a struct's promise about its own fields,
  checked at construction and after field mutation in
  safe mode; breaking it blames the site that broke it.
  Inside functions taking the struct, the prover may use
  the invariant as a fact.

194 contracted/declared function(s) in 38 module(s); 4 invariant struct(s).

## `forge_lang/stdlib/atomicfile.fg`

### `atomic_write`

```qasida
fn atomic_write(path: str, content: str) -> bool
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `file`

### `atomic_write_bytes`

```qasida
fn atomic_write_bytes(path: str, data: [int]) -> bool
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `file`

## `forge_lang/stdlib/base64.fg`

### `b64_decode`

```qasida
fn b64_decode(s: str) -> [int]
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `b64_encode`

```qasida
fn b64_encode(data: [int]) -> str
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `b64_val`

```qasida
fn b64_val(c: str) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `hex_decode`

```qasida
fn hex_decode(s: str) -> [int]
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `hex_encode`

```qasida
fn hex_encode(data: [int]) -> str
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `hex_val`

```qasida
fn hex_val(c: str) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

## `forge_lang/stdlib/binsearch.fg`

### `bs_binary_search`

```qasida
fn bs_binary_search(xs: [int], target: int) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `bs_binary_search_f`

```qasida
fn bs_binary_search_f(xs: [float], target: float) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `bs_lower_bound`

```qasida
fn bs_lower_bound(xs: [int], target: int) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `bs_lower_bound_f`

```qasida
fn bs_lower_bound_f(xs: [float], target: float) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `bs_upper_bound`

```qasida
fn bs_upper_bound(xs: [int], target: int) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `bs_upper_bound_f`

```qasida
fn bs_upper_bound_f(xs: [float], target: float) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

## `forge_lang/stdlib/bisect.fg`

### `bi_cmp_str`

```qasida
fn bi_cmp_str(a: str, b: str) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `bi_insort_int`

```qasida
fn bi_insort_int(xs: [int], x: int) -> [int]
    ensures len(result) == old(len(xs)) + 1
    assurance contracted
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: `contracted`
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `bi_insort_str`

```qasida
fn bi_insort_str(xs: [str], x: str) -> [str]
    ensures len(result) == old(len(xs)) + 1
    assurance contracted
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: `contracted`
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `bi_left_int`

```qasida
fn bi_left_int(xs: [int], x: int) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `bi_left_str`

```qasida
fn bi_left_str(xs: [str], x: str) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `bi_rank`

```qasida
fn bi_rank(c: str) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `bi_right_int`

```qasida
fn bi_right_int(xs: [int], x: int) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `bi_right_str`

```qasida
fn bi_right_str(xs: [str], x: str) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

## `forge_lang/stdlib/changelog.fg`

### `changelog_count`

```qasida
fn changelog_count(changes: [str]) -> int
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `changelog_entry`

```qasida
fn changelog_entry(version: str, date: str, changes: [str]) -> str
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

## `forge_lang/stdlib/checksum.fg`

### `adler32_bytes`

```qasida
fn adler32_bytes(data: [int]) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `crc32_bytes`

```qasida
fn crc32_bytes(data: [int]) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `fnv1a_bytes`

```qasida
fn fnv1a_bytes(data: [int]) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

## `forge_lang/stdlib/complex.fg`

### `cx_abs2`

```qasida
fn cx_abs2(a: Cx) -> float
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `cx_add`

```qasida
fn cx_add(a: Cx, b: Cx) -> Cx
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `cx_conj`

```qasida
fn cx_conj(a: Cx) -> Cx
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `cx_mul`

```qasida
fn cx_mul(a: Cx, b: Cx) -> Cx
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `cx_new`

```qasida
fn cx_new(re: float, im: float) -> Cx
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `cx_scale`

```qasida
fn cx_scale(a: Cx, s: float) -> Cx
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `cx_sub`

```qasida
fn cx_sub(a: Cx, b: Cx) -> Cx
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

## `forge_lang/stdlib/compose.fg`

### `compose`

```qasida
fn compose<A, B, C>(f: fn(B) -> C, g: fn(A) -> B) -> fn(A) -> C
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `compose3`

```qasida
fn compose3<A, B, C, D>(f: fn(C) -> D, g: fn(B) -> C, h: fn(A) -> B) -> fn(A) -> D
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

## `forge_lang/stdlib/counter.fg`

### `counter_distinct`

```qasida
fn counter_distinct(c: Counter) -> int
```

- Declared effect: none
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `counter_get`

```qasida
fn counter_get(c: Counter, k: int) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `counter_inc`

```qasida
fn counter_inc(c: Counter, k: int) -> Counter
    ensures len(result.keys) >= old(len(c.keys)) && len(result.keys) <= old(len(c.keys)) + 1
    assurance contracted
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: `contracted`
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `counter_new`

```qasida
fn counter_new() -> Counter
```

- Declared effect: none
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `counter_total`

```qasida
fn counter_total(c: Counter) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

## `forge_lang/stdlib/curry.fg`

### `curry`

```qasida
fn curry<A, B, C>(f: fn(A, B) -> C, x: A) -> fn(B) -> C
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `curry_last`

```qasida
fn curry_last<A, B, C>(f: fn(A, B) -> C, y: B) -> fn(A) -> C
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

## `forge_lang/stdlib/dbg.fg`

### `dbg_bool`

```qasida
fn dbg_bool(name: str, v: bool) -> bool
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `console`

### `dbg_float`

```qasida
fn dbg_float(name: str, v: float) -> float
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `console`

### `dbg_int`

```qasida
fn dbg_int(name: str, v: int) -> int
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `console`

### `dbg_str`

```qasida
fn dbg_str(name: str, v: str) -> str
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `console`

## `forge_lang/stdlib/decimal.fg`

### `dec_abs`

```qasida
fn dec_abs(n: int) -> int
    ensures result >= 0 && (result == old(n) || result == 0 - old(n))
    assurance contracted
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: `contracted`
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `dec_add`

```qasida
fn dec_add(a: Dec, b: Dec) -> Dec
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `dec_cmp`

```qasida
fn dec_cmp(a: Dec, b: Dec) -> int
```

- Declared effect: none
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `dec_digits`

```qasida
fn dec_digits(s: str) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `dec_div`

```qasida
fn dec_div(a: Dec, b: Dec) -> Dec
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `dec_from_int`

```qasida
fn dec_from_int(n: int) -> Dec
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `dec_int_str`

```qasida
fn dec_int_str(n: int) -> str
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `dec_mul`

```qasida
fn dec_mul(a: Dec, b: Dec) -> Dec
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `dec_parse`

```qasida
fn dec_parse(s: str) -> Dec
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `dec_scale`

```qasida
fn dec_scale() -> int
```

- Declared effect: none
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `dec_sub`

```qasida
fn dec_sub(a: Dec, b: Dec) -> Dec
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `dec_to_string`

```qasida
fn dec_to_string(d: Dec) -> str
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

## `forge_lang/stdlib/dirs.fg`

### `dir_create`

```qasida
fn dir_create(path: str) -> bool
```

- Declared effect: none
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: `file` (file default)
- Inferred capabilities: `file`

### `dir_create_all`

```qasida
fn dir_create_all(path: str) -> bool
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `file` (file default)
- Inferred capabilities: `file`

### `dir_list`

```qasida
fn dir_list(path: str) -> [str]
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `file` (file default)
- Inferred capabilities: `file`

### `dir_sort_names`

```qasida
fn dir_sort_names(names: [str]) -> [str]
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `file` (file default)
- Inferred capabilities: `none`

## `forge_lang/stdlib/docgen.fg`

### `doc_api_index`

```qasida
fn doc_api_index(name: str, sig: str) -> str
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `doc_fn_markdown`

```qasida
fn doc_fn_markdown(name: str, sig: str, desc: str) -> str
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `doc_summary`

```qasida
fn doc_summary(name: str, desc: str) -> str
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

## `forge_lang/stdlib/docgen2.fg`

### `dg2_doc_with_example`

```qasida
fn dg2_doc_with_example(name: str, sig: str, desc: str, example: str) -> str
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `dg2_example`

```qasida
fn dg2_example(name: str, code: str) -> str
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `dg2_resolve_links`

```qasida
fn dg2_resolve_links(text: str, names: [str]) -> str
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `dg2_xref`

```qasida
fn dg2_xref(name: str) -> str
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

## `forge_lang/stdlib/docgenhtml.fg`

### `dh_fn_page`

```qasida
fn dh_fn_page(name: str, sig: str, desc: str) -> str
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `dh_index_item`

```qasida
fn dh_index_item(name: str, sig: str) -> str
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `dh_page`

```qasida
fn dh_page(title: str, body: str) -> str
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

## `forge_lang/stdlib/errcode.fg`

### `err_code`

```qasida
fn err_code(e: ErrCode) -> int
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `err_from_code`

```qasida
fn err_from_code(code: int) -> ErrCode
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `err_message`

```qasida
fn err_message(e: ErrCode) -> str
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `err_name`

```qasida
fn err_name(e: ErrCode) -> str
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `read_bytes_err`

```qasida
fn read_bytes_err(path: str) -> Result<[int], ErrCode>
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `file`

### `read_file_err`

```qasida
fn read_file_err(path: str) -> Result<str, ErrCode>
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `file`

### `read_file_io`

```qasida
fn read_file_io(path: str) -> Result<str, IoError>
    fails { NotFound, PermissionDenied, IsADirectory, NotADirectory, Unknown }
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `file`

### `write_bytes_err`

```qasida
fn write_bytes_err(path: str, data: [int]) -> Result<bool, ErrCode>
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `file`

### `write_file_err`

```qasida
fn write_file_err(path: str, content: str) -> Result<bool, ErrCode>
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `file`

## `forge_lang/stdlib/errexplain.fg`

### `explain_error`

```qasida
fn explain_error(code: str) -> str
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `has_explanation`

```qasida
fn has_explanation(code: str) -> bool
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `known_codes`

```qasida
fn known_codes() -> [str]
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

## `forge_lang/stdlib/fileperms.fg`

### `perm_chown`

```qasida
fn perm_chown(path: str, uid: int, gid: int) -> ErrCode
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `file`

### `perm_gid`

```qasida
fn perm_gid(path: str) -> int
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `file`

### `perm_is_dir`

```qasida
fn perm_is_dir(path: str) -> bool
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `file`

### `perm_mode`

```qasida
fn perm_mode(path: str) -> int
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `file`

### `perm_set`

```qasida
fn perm_set(path: str, mode: int) -> ErrCode
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `file`

### `perm_uid`

```qasida
fn perm_uid(path: str) -> int
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `file`

## `forge_lang/stdlib/functools.fg`

### `ft_const`

```qasida
fn ft_const<A>(v: A) -> fn(int) -> A
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `ft_flip`

```qasida
fn ft_flip<A, B, C>(f: fn(A, B) -> C) -> fn(B, A) -> C
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `ft_identity`

```qasida
fn ft_identity<T>(x: T) -> T
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `ft_partial_int`

```qasida
fn ft_partial_int(f: fn(int, int) -> int, a: int) -> fn(int) -> int
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `ft_pipe`

```qasida
fn ft_pipe<A, B, C>(f: fn(A) -> B, g: fn(B) -> C) -> fn(A) -> C
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

## `forge_lang/stdlib/geo.fg`

### `geo_cos`

```qasida
fn geo_cos(x: float) -> float
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `geo_haversine_km`

```qasida
fn geo_haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `geo_in_box`

```qasida
fn geo_in_box(lat: float, lon: float, lat_min: float, lat_max: float, lon_min: float, lon_max: float) -> bool
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `geo_rad`

```qasida
fn geo_rad(deg: float) -> float
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `geo_sin`

```qasida
fn geo_sin(x: float) -> float
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

## `forge_lang/stdlib/guard.fg`

### `guard_false`

```qasida
fn guard_false(cond: bool, msg: str) -> Result<int, str>
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `guard_ok`

```qasida
fn guard_ok(r: Result<int, str>) -> Result<int, str>
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `guard_positive`

```qasida
fn guard_positive(n: int, msg: str) -> Result<int, str>
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `guard_true`

```qasida
fn guard_true(cond: bool, msg: str) -> Result<int, str>
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

## `forge_lang/stdlib/links.fg`

### `link_create`

```qasida
fn link_create(target: str, linkpath: str) -> bool
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `file`

### `link_read`

```qasida
fn link_read(linkpath: str) -> Result<str, int>
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `file`

## `forge_lang/stdlib/log.fg`

### `log_debug`

```qasida
fn log_debug(msg: str) -> int
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `console`

### `log_error`

```qasida
fn log_error(msg: str) -> int
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `console`

### `log_info`

```qasida
fn log_info(msg: str) -> int
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `console`

### `log_warn`

```qasida
fn log_warn(msg: str) -> int
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `console`

### `logger_log`

```qasida
fn logger_log(lg: Logger, level: int, msg: str) -> int
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `console`

### `logger_new`

```qasida
fn logger_new(level: int) -> Logger
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

## `forge_lang/stdlib/logfmt.fg`

### `lf_emit`

```qasida
fn lf_emit(min_level: int, level: int, msg: str, k1: str, v1: str) -> int
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `console`

### `lf_format`

```qasida
fn lf_format(level: int, msg: str, k1: str, v1: str) -> str
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `lf_format2`

```qasida
fn lf_format2(level: int, msg: str, k1: str, v1: str, k2: str, v2: str) -> str
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `lf_level_name`

```qasida
fn lf_level_name(level: int) -> str
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

## `forge_lang/stdlib/logrot.fg`

### `lr_add`

```qasida
fn lr_add(mut r: LogRot, line: str) -> LrOut
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `lr_len`

```qasida
fn lr_len(r: LogRot) -> int
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `lr_lines`

```qasida
fn lr_lines(mut r: LogRot) -> [str]
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `lr_new`

```qasida
fn lr_new(max_lines: int) -> LogRot
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

## `forge_lang/stdlib/naninf.fg`

### `ni_classify`

```qasida
fn ni_classify(x: float) -> str
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `ni_is_finite`

```qasida
fn ni_is_finite(x: float) -> bool
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `ni_is_inf`

```qasida
fn ni_is_inf(x: float) -> bool
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `ni_is_nan`

```qasida
fn ni_is_nan(x: float) -> bool
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `ni_sign`

```qasida
fn ni_sign(x: float) -> int
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

## `forge_lang/stdlib/operator.fg`

### `op_add`

```qasida
fn op_add(a: int, b: int) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `op_and`

```qasida
fn op_and(a: bool, b: bool) -> bool
```

- Declared effect: none
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `op_concat`

```qasida
fn op_concat(a: str, b: str) -> str
```

- Declared effect: none
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `op_div`

```qasida
fn op_div(a: int, b: int) -> int
    requires b != 0
    assurance contracted
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: `contracted`
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `op_eq`

```qasida
fn op_eq(a: int, b: int) -> bool
```

- Declared effect: none
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `op_getitem_int`

```qasida
fn op_getitem_int(xs: [int], i: int) -> int
    requires i >= 0 && i < len(xs)
    ensures result == xs[i]
    assurance contracted
```

- Declared effect: none
- Inferred effect: `total`
- Declared assurance: `contracted`
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `op_getitem_str`

```qasida
fn op_getitem_str(xs: [str], i: int) -> str
    requires i >= 0 && i < len(xs)
    ensures result == xs[i]
    assurance contracted
```

- Declared effect: none
- Inferred effect: `total`
- Declared assurance: `contracted`
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `op_gt`

```qasida
fn op_gt(a: int, b: int) -> bool
```

- Declared effect: none
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `op_lt`

```qasida
fn op_lt(a: int, b: int) -> bool
```

- Declared effect: none
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `op_mod`

```qasida
fn op_mod(a: int, b: int) -> int
    requires b != 0
    assurance contracted
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: `contracted`
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `op_mul`

```qasida
fn op_mul(a: int, b: int) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `op_neg`

```qasida
fn op_neg(a: int) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `op_not`

```qasida
fn op_not(a: bool) -> bool
```

- Declared effect: none
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `op_or`

```qasida
fn op_or(a: bool, b: bool) -> bool
```

- Declared effect: none
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `op_sub`

```qasida
fn op_sub(a: int, b: int) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

## `forge_lang/stdlib/option.fg`

### `opt_some`

```qasida
fn opt_some<T>(v: T) -> Option<T>
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `opt_value_or`

```qasida
fn opt_value_or<T>(o: Option<T>, fallback: T) -> T
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

## `forge_lang/stdlib/physics2d.fg`

### `phys_aabb_hit`

```qasida
fn phys_aabb_hit(ax: float, ay: float, aw: float, ah: float, bx: float, by: float, bw: float, bh: float) -> bool
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `phys_floor_bounce`

```qasida
fn phys_floor_bounce(b: Body, restitution: float) -> Body
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `phys_new`

```qasida
fn phys_new(x: float, y: float, vx: float, vy: float) -> Body
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `phys_step`

```qasida
fn phys_step(b: Body, dt: float, gravity: float) -> Body
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

## `forge_lang/stdlib/result.fg`

### `result_is_digit`

```qasida
fn result_is_digit(c: str) -> bool
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `result_value_or`

```qasida
fn result_value_or<T, E>(r: Result<T, E>, fallback: T) -> T
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `try_parse_float`

```qasida
fn try_parse_float(s: str) -> Result<float, str> effect unconfined
```

- Declared effect: `total` (file default)
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `try_parse_int`

```qasida
fn try_parse_int(s: str) -> Result<int, str> effect unconfined
```

- Declared effect: `total` (file default)
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

## `forge_lang/stdlib/sentinel.fg`

### `is_eof_read`

```qasida
fn is_eof_read(r: Result<str, ErrCode>) -> bool
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `is_not_found`

```qasida
fn is_not_found(e: ErrCode) -> bool
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `is_sentinel`

```qasida
fn is_sentinel(e: ErrCode) -> bool
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `is_timeout`

```qasida
fn is_timeout(e: ErrCode) -> bool
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `sent_not_found`

```qasida
fn sent_not_found() -> ErrCode
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `sent_timeout`

```qasida
fn sent_timeout() -> ErrCode
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `sentinel_name`

```qasida
fn sentinel_name(e: ErrCode) -> str
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

## `forge_lang/stdlib/sleep.fg`

### `sleep_deadline_add`

```qasida
fn sleep_deadline_add(deadline_us: int, ms: int) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `clock` (file default)
- Inferred capabilities: `none`

### `sleep_elapsed_since`

```qasida
fn sleep_elapsed_since(start_us: int, now_us: int) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `clock` (file default)
- Inferred capabilities: `none`

### `sleep_for_ms`

```qasida
fn sleep_for_ms(ms: int, now_us: int) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `clock` (file default)
- Inferred capabilities: `none`

### `sleep_now_deadline`

```qasida
fn sleep_now_deadline(ms: int) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `clock` (file default)
- Inferred capabilities: `clock`

### `sleep_poll`

```qasida
fn sleep_poll(deadline_us: int, now_us: int, step_us: int) -> (bool, int)
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `clock` (file default)
- Inferred capabilities: `none`

### `sleep_reached`

```qasida
fn sleep_reached(deadline_us: int, now_us: int) -> bool
```

- Declared effect: none
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: `clock` (file default)
- Inferred capabilities: `none`

### `sleep_remaining`

```qasida
fn sleep_remaining(deadline_us: int, now_us: int) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `clock` (file default)
- Inferred capabilities: `none`

### `sleep_status`

```qasida
fn sleep_status(deadline_us: int, now_us: int) -> str
```

- Declared effect: none
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: `clock` (file default)
- Inferred capabilities: `none`

## `forge_lang/stdlib/slice.fg`

### `slice_get`

```qasida
fn slice_get(s: Slice, i: int) -> int
    requires i >= 0 && i < s.len
    ensures result == s.arr[s.off + i]
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: `contracted` (file default)
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `slice_len`

```qasida
fn slice_len(s: Slice) -> int
    ensures result == s.len
```

- Declared effect: none
- Inferred effect: `total`
- Declared assurance: `contracted` (file default)
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `slice_of`

```qasida
fn slice_of(mut arr: [int], off: int, len: int) -> Slice
    requires off >= 0 && len >= 0 && off + len <= len(arr)
    ensures result.len == len && result.off == off
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: `contracted` (file default)
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `slice_set`

```qasida
fn slice_set(mut s: Slice, i: int, v: int) -> Slice
    requires i >= 0 && i < s.len
    ensures result.len == old(s.len)
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: `contracted` (file default)
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

### `slice_sub`

```qasida
fn slice_sub(mut s: Slice, off: int, len: int) -> Slice
    requires off >= 0 && len >= 0 && off + len <= s.len
    ensures result.len == len
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: `contracted` (file default)
- Declared capabilities: `none` (file default)
- Inferred capabilities: `none`

## `forge_lang/stdlib/sso.fg`

### `ss_cap`

```qasida
fn ss_cap(s: Sso) -> int
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `ss_inline`

```qasida
fn ss_inline(s: Sso) -> bool
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `ss_len`

```qasida
fn ss_len(s: Sso) -> int
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `ss_new`

```qasida
fn ss_new(s: str) -> Sso
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

## `forge_lang/stdlib/stdio.fg`

### `std_error`

```qasida
fn std_error(msg: str) -> int
```

- Declared effect: none
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: `console` (file default)
- Inferred capabilities: `console`

### `std_parse_int`

```qasida
fn std_parse_int(s: str) -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `console` (file default)
- Inferred capabilities: `none`

### `std_read_int`

```qasida
fn std_read_int() -> int
```

- Declared effect: none
- Inferred effect: `unconfined`
- Declared assurance: none
- Declared capabilities: `console` (file default)
- Inferred capabilities: `console`

### `std_read_line`

```qasida
fn std_read_line() -> str
```

- Declared effect: none
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: `console` (file default)
- Inferred capabilities: `console`

### `std_warn`

```qasida
fn std_warn(msg: str) -> int
```

- Declared effect: none
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: `console` (file default)
- Inferred capabilities: `console`

## `forge_lang/stdlib/test.fg`

### `check`

```qasida
fn check(name: str, cond: bool) -> int
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `console`

### `check_close`

```qasida
fn check_close(name: str, got: float, want: float, tol: float) -> int
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `console`

### `check_eq_int`

```qasida
fn check_eq_int(name: str, got: int, want: int) -> int
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `console`

### `check_eq_str`

```qasida
fn check_eq_str(name: str, got: str, want: str) -> int
```

- Declared effect: `never_panics` (file default)
- Inferred effect: `never_panics`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `console`

## `forge_lang/stdlib/version_info.fg`

### `feature_freestanding`

```qasida
fn feature_freestanding() -> bool
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `feature_gc`

```qasida
fn feature_gc() -> bool
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `feature_self_hosted`

```qasida
fn feature_self_hosted() -> bool
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `feature_wasm`

```qasida
fn feature_wasm() -> bool
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `version_at_least`

```qasida
fn version_at_least(maj: int, min: int) -> bool
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `version_code`

```qasida
fn version_code() -> int
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `version_major`

```qasida
fn version_major() -> int
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `version_minor`

```qasida
fn version_minor() -> int
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `version_patch`

```qasida
fn version_patch() -> int
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

### `version_string`

```qasida
fn version_string() -> str
```

- Declared effect: `total` (file default)
- Inferred effect: `total`
- Declared assurance: none
- Declared capabilities: none
- Inferred capabilities: `none`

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
