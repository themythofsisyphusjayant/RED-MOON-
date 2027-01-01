# Qasida — A Guided Tour

Twelve steps. The first ten are runnable programs in
`examples/tour/`; steps 11-12 are inline. Every `qasida`
snippet in this tour is extracted and run by
`tests/test_tour_snippets_v1.py`, so none of them can rot.
The language stood at 433 of its Top-500 features landed on
25 Dec 2026 (contracts, effects, capabilities, and #107-#111
below among them), with the completion wave in progress.
Run any tour step with:

```
python3 forge.py run examples/tour/step01_hello.fg
```

Every output below was produced by running the step.

## 1. Hello

`examples/tour/step01_hello.fg`

```qasida
fn main() -> int {
    println("Hello, Qasida!");
    return 0;
}
```

Output:

```
Hello, Qasida!
```

`main` returns `int` (or nothing). `println` prints its
arguments separated by spaces, then a newline.

## 2. Variables and types

`examples/tour/step02_vars.fg`

```qasida
fn main() -> int {
    let name: str = "teju";
    let mut count: int = 0;
    count = count + 5;
    let pi: float = 3.14159;
    let ok: bool = true;
    println(name, count, pi, ok);
    return 0;
}
```

Output:

```
teju 5 3.14159 true
```

`let` is immutable; `let mut` is mutable. A plain array
parameter is readonly inside the callee — declare
`mut xs: [int]` for a true inout parameter: `push`, field
writes, and rebinding inside the callee are caller-visible.
A non-place argument's write-back is discarded, closures
capture by value, and there is no `mut self` or `mut` on
extern functions, lambdas, or function values. Or use
`copy_arr(xs)` (stdlib `copy.fg`) for a mutable local copy
before assigning to it. There is no null and no implicit conversion:
convert explicitly with `x as float` or `x as int`.

## 3. Control flow

`examples/tour/step03_flow.fg`

```qasida
fn main() -> int {
    let mut total: int = 0;
    for v in [1, 2, 3, 4, 5] {
        if v == 4 {
            break;
        }
        total = total + v;
    }
    println("total =", total);
    return 0;
}
```

Output:

```
total = 6
```

`if` / `else if` / `else`, `while`, `for v in array`, and
`break` / `continue` (innermost loop). A non-void function
must end its body with a `return`; the compiler says so and
tells you the fix.

## 4. Functions

`examples/tour/step04_funcs.fg`

```qasida
fn twice(n: int) -> int {
    return n * 2;
}
fn main() -> int {
    println("twice 21 =", twice(21));
    return 0;
}
```

Output:

```
twice 21 = 42
```

### Contracts

A top-level function may carry `requires` / `ensures` clauses
between its return type and its body (`examples/contracts_demo.fg`):

```qasida
fn at(xs: [int], i: int) -> int
    requires i >= 0 && i < len(xs)
    ensures result == xs[i]
{
    return xs[i];
}
```

`requires` is the caller's promise, checked at entry in safe
mode; `ensures` is the callee's promise about `result`, checked
at every return. A broken promise aborts with blame — "caller
broke requires of at (...) at file:line" or "at broke its
ensures (...)". Clause expressions are pure (parameters,
`result` in `ensures`, literals, arithmetic, comparisons,
`len(...)`, field and index reads; no calls). A deliberately
tiny prover discharges the sites it can prove from literals,
guards, and the caller's own contract, and elides the bounds /
division checks a clause proves; `qasida check
--dump-contracts` lists proved vs runtime sites. Fast mode
strips the runtime checks entirely: promises are trusted, not
checked. A kept contract proves only the promise that was
written, not the promise that should have been written — this
is not a verified language. v1 limits: top-level functions
only (no methods, closures, nested or extern functions), and
big32/WASM/CUDA reject reachable contracted functions by
name instead of dropping clauses silently.

Inside `ensures`, `old(expr)` snapshots expr's entry value,
so `result` can be promised against what the caller passed
in (`examples/oldnew_demo.fg`):

```qasida
fn grow(mut xs: [int], v: int) -> int
    ensures result == old(len(xs)) + 1
{
    push(xs, v);
    return len(xs);
}
```

The snapshot is a value copy taken at entry, after the
`requires` check; a fault while snapshotting (say
`old(xs[i])` out of bounds) is the ensures failure. Only
snapshot-safe types may be snapshotted in v1 — scalars and
structs/tuples/enums of scalars. `old(xs)` on an array (or
`old(s)` on a string, or a struct containing one) is a named
rejection: a shallow copy would alias mutable state, since
element mutation through an alias is visible. Snapshot a
scalar instead: `old(len(xs))`, `old(xs[i])`,
`old(acct.balance)`. `old()` in `requires` or the body,
`old(result)` and nested `old(old(x))` are named errors.
The prover seeds `old(x) == x` for stable snapshots; fast
mode strips snapshots with the rest of the contract
residue.

### Invariants

A struct may carry one `invariant` clause after its fields
(`examples/invariants_demo.fg`): a pure bool expression over
the fields by bare name, the struct's promise about itself.

```qasida
struct Account {
    balance: int;
    cap: int;
    invariant balance >= 0 && balance <= cap;
}
```

It is checked at construction (every struct literal) and
after field mutation — including nested containers
(`outer.inner.balance = ...` re-checks `inner`, then
`outer`) and index assignment through a field
(`buf.data[0] = ...` re-checks `buf`). Because methods take
the receiver by value, a mutating method's field assignments
are its boundary check. Breaking the invariant aborts in
safe mode blaming the site that broke it: "invariant of
Account broken (balance >= 0 && balance <= cap) at
file:line". Inside functions taking the struct, the prover
may use the invariant as a fact, so `n > 0 && n <=
len(data)` discharges the bounds check in `b.data[b.n - 1]`;
`--dump-contracts` also lists `struct Name invariant:
PROVED at P sites, RUNTIME at R`. Fast mode strips the
checks, like contract checks. v1 limits: no invariants on
generic structs (named rejection), one clause per struct
(join with `&&`), fields before the clause, `result` is not
available, and big32/WASM/CUDA reject reachable invariant
structs by name. Extern-returned structs are trusted, and
mutating a shared array through a field (`push(a.items, x)`)
is not re-checked until the next field assignment or
construction.

### Effect levels

Every function also has an inferred effect level — `total`
(never panics, no IO, no spawn/extern/indirect call, and
terminates: no `while`, no recursion), `never_panics` (no
panic reachable; IO, loops, and recursion allowed), or
`unconfined` (anything may happen). Inference only ever
widens: it claims the strongest level it can prove from the
body, the contracts prover's discharged sites, and callee
summaries, and widens whenever it is unsure. A top-level
function may declare its level with an `effect` clause after
any `requires`/`ensures` clauses
(`examples/effects_demo.fg`):

```qasida
fn at(xs: [int], i: int) -> int
    requires i >= 0 && i < len(xs)
    effect total
{
    return xs[i];
}
```

Declaring a stronger level than the one inferred is a
checker error naming the function, the declared vs inferred
level, and the first witness (the call or operation that
widened it); declaring a weaker level is allowed.

A whole file can state its promise once
(`examples/file_effects_demo.fg`):

```qasida
effect total;

fn clamp(x: int, lo: int, hi: int) -> int {
    if x < lo {
        return lo;
    }
    if x > hi {
        return hi;
    }
    return x;
}

fn main() -> int
    effect partial
{
    println(clamp(99, 0, 10));
    return 0;
}
```

`effect total;` at the top of the file (among the imports,
before the first declaration) holds every top-level
function defined in that file to `total`, exactly as if
each carried the clause — a new function that prints or
indexes unproved fails the check with a witness until it
opts out with `effect partial` or declares its own level.
An IO `main` under a `total` default must opt out, as
above. Defaults never leak across imports: an imported
file keeps its own default (or none), and yours never
reaches into it. Methods, externs and generator functions
are exempt and stay inferred-only.

`qasida check --dump-effects` lists every function's
effective (= inferred) level plus where its governing
promise came from — `fn clamp: total (file-default)`,
`fn main: never_panics (opt-out)`, `fn at: total
(declared)`, `fn raw: unconfined (inferred)` — byte-
identically in both compilers. Levels are erased at
runtime — no code, no cost, no behaviour change — the
checker still enforces them in fast mode, and they
describe safe-mode semantics in both modes. Ambient
failures (out of memory, stack overflow) are outside
the ladder. v1 limits: declarations on top-level functions
only (methods are inferred and dumped as `Struct__method`
but cannot declare), fn types carry no level so indirect
calls widen to `unconfined`, and a generic function gets one
template summary. This is a checked promise about panic/IO
reachability, not a verified language.

### Assurance levels

Contracts and effect levels each answer one question;
an assurance level states how much evidence stands behind
a function's promises in total (`examples/assurance_demo.fg`).
The ladder is `checked < contracted < proved`, named for
what Qasida actually checks — deliberately not SPARK's
Bronze/Silver/Gold/Platinum, whose guarantees are stronger
than anything here:

- `checked`: the function type-checks and, in safe mode,
  its arithmetic/indexing/division are runtime-checked.
  Every compiling function qualifies, so this is an honest
  floor, not a promise: no contract is required and the
  function may panic, do IO, or diverge.
- `contracted`: the function carries a `requires` and/or
  `ensures` clause, runtime-checked in safe mode wherever
  the prover does not discharge it. Runtime residue is
  allowed — that is what separates it from `proved`.
- `proved`: contracted, plus a governing effect promise
  of `total` or `never_panics`, plus zero runtime residue
  for the declared clauses at counted sites (each clause
  present needs at least one counted site — no vacuous
  proof), plus no uncounted call shape (`spawn`,
  `try_call`, or a bare fn-value reference) reaching it
  in this program.

```qasida
assurance contracted;

fn at(xs: [int], i: int) -> int
    requires i >= 0 && i < len(xs)
    ensures result == xs[i]
    effect total
    assurance proved
{
    return xs[i];
}

fn main() -> int
    assurance partial
{
    let xs: [int] = [10, 20, 30];
    if 1 < len(xs) {
        println(at(xs, 1));
    }
    return 0;
}
```

A level is declared with an `assurance` clause after any
`effect` clause, or for a whole file with
`assurance contracted;` at the top (among the imports,
before the first declaration), holding every top-level
function defined in that file to the level unless it
declares its own or opts out with `assurance partial` —
the file-effect-default shape, including import isolation
and the method/extern/generator exemption. A declaration
the evidence does not meet is a checker error naming the
first witness (the missing clause, the runtime-checked
sites, the missing effect promise, the uncounted call);
declaring a weaker level than the evidence supports is
allowed. `qasida check --dump-assurance` lists every
function's level and source with the evidence counts it
stands on, byte-identically in both compilers. Levels are
erased at runtime and still enforced by the checker in
fast mode.

`proved` is program-relative, and that is the point:
adding a caller that cannot prove the `requires`, or a
`spawn`/`try_call`/fn-value use, breaks the declaration
in that program, with a witness. It claims nothing about
callers outside the program (a future caller breaking
`requires` still meets the runtime entry check), nothing
about whether the clause is the right property, and it
does not count invariant residue. No stdlib function
declares `proved` for exactly that reason; the stdlib
adoption is `contracted` where a clause already exists
(`slice.fg` whole, plus the contracted functions in
`bisect`/`operator`/`counter`/`decimal`).

### Capability effects

Effect levels say whether a function may do IO at all;
capabilities say which IO (`examples/capabilities_demo.fg`).
Every function has an inferred set over six domains —
`clock`, `console`, `file`, `machine`, `net`, `process` —
the union of the builtins it calls and the sets of the
functions it calls. There is no `env` or `random`
capability because there is no such builtin; `machine`
covers the raw builtins (`peek32`/`poke32`, CSR access,
`ecall`, `asm`) so kernel-path code can state its surface
honestly. Unknown callees widen to all six, never silently
capability-free: extern (FFI) calls, indirect/fn-value
calls, `try_call`, and unknown-receiver method calls.
`spawn` joins `process` plus the spawned function's set.

```qasida
capabilities none;

fn clamp(x: int, lo: int, hi: int) -> int {
    if x < lo {
        return lo;
    }
    if x > hi {
        return hi;
    }
    return x;
}

fn greet(name: str)
    effect never_panics
    capabilities console
{
    println("hello", name);
}

fn main() -> int
    capabilities partial
{
    greet("world");
    println(clamp(99, 0, 10));
    return 0;
}
```

A ceiling is declared with a `capabilities` clause after
any `effect` clause and before any `assurance` clause
(`capabilities none`, or a comma list), or for a whole
file with `capabilities none;` at the top (among the
imports, before the first declaration), holding every
top-level function defined in that file to the set unless
it declares its own or opts out with
`capabilities partial` — the file-effect-default shape,
including import isolation and the method/extern/
generator exemption. A declared set narrower than the
inferred set is a checker error naming the first missing
capability and a witness chain to the builtin that
exercises it (`f -> g -> read_file at 3:5`); declaring a
wider set is allowed. `qasida check --dump-capabilities`
lists every function's inferred set with its governing
ceiling, byte-identically in both compilers. Ceilings are
erased at runtime and still enforced by the checker in
fast mode.

The ladder interaction is exact: `total` implies the
empty set, `never_panics` constrains panics and not
capabilities (`write_file` is `never_panics` + `file`),
and declared `unconfined` imposes no ceiling by itself.
A ceiling is a checked promise, not a sandbox: `file`
does not say which files or read-vs-write, ambient
runtime counters (`alloc_count`, `last_errno`) are
outside the set by definition, and nothing here stops
FFI or fast mode from doing what the declaration did not
foresee — an unknown callee is exactly why inference
widens to all six.

### Counterexample errors

When proof is required but the prover cannot discharge a
clause, the error shows values where it can construct
them (`examples/counterexample_demo.fg`). An assurance
`proved` residue error and a default argument that
provably violates `requires` end with one of:

- `counterexample: i = 5, len(xs) = 2` — certain: every
  value is pinned by the facts at that site and the clause
  is false on them; the site as written will fail.
- `possible counterexample: x = 10 (consistent with the
  known facts; the prover cannot rule it out)` — values
  consistent with everything the prover knows that break
  the clause. It may not be reachable in the program; it
  shows what a guard would have to rule out.
- `no counterexample found; not proved` — the bounded
  search (interval facts and clause literals only, no SMT
  solver) found nothing. That is not a proof either.

At runtime, a broken contract or invariant blames with
the actual values:
`contract failed: caller broke requires of at
(i >= 0 && i < len(xs)) at prog.fg:7 [i = 5, len(xs) = 3]`.
Ints, bools and floats are shown in full, arrays as
`len(...)` only (never dumped), strings as their first
32 characters with `...` and the total length when
longer. Fast mode strips the checks and the values
together.

### Reading the specs

You do not have to read a stdlib body to know its
promise. `specs/stdlib.md` collects every contracted,
effect-declared, assurance-declared or
capability-declared stdlib function —
signature, clauses, declared and inferred effect levels,
declared assurance level, declared and inferred
capability sets — and every invariant struct, in
one generated file. It is extracted from the sources by
`python3 tools/gen_specs.py`, never hand-edited: the
test suite regenerates it and byte-compares, so if a
contract changes and the specs are not regenerated, the
tests fail instead of the specs quietly lying. After
changing a contracted stdlib function, rerun
`python3 tools/gen_specs.py` and commit the result with
the source change.

One warning from experience: do not name a function `double`
(or `float`, `int`, `char`, ...). Those are C keywords, and
the compiler rejects them with "is a C keyword ... rename it"
rather than letting the C compiler fail cryptically.

## 5. Arrays

`examples/tour/step05_arrays.fg`

```qasida
fn main() -> int {
    let mut xs: [int] = [1, 2, 3];
    push(xs, 4);
    println("len =", len(xs), "last =", xs[3]);
    return 0;
}
```

Output:

```
len = 4 last = 4
```

Arrays are `[T]`, indexed from 0, bounds-checked in safe mode
(the default). `push` appends; `len` gives the length. Arrays
of structs and nested arrays (`[[int]]` matrices) work too —
see `examples/struct_array_demo.fg` and
`examples/nested_array_demo.fg`.

Two construction helpers for known-size work: `fill(n, v)` builds
a `[int]`, `[float]` or `[bool]` of length `n` with every element
`v` in one allocation (the sieve/DP-table shape), and
`reserve(xs, n)` pre-sizes an array's capacity to at least `n`
without changing its length, so a following push loop pays no
growth copying. A negative size or capacity traps at runtime.

## 6. Strings

`examples/tour/step06_strings.fg`

```qasida
fn main() -> int {
    let s: str = "banana";
    println(s[0], s[1], s[2]);
    println("upper check:", s[1] == "a");
    return 0;
}
```

Output:

```
b a n
upper check: true
```

`s[i]` is a 1-character string (byte indexing), bounds-checked
in safe mode. Strings are immutable: `s[i] = ...` is a compile
error. String builtins: `split`, `join`, `substr`, `trim`,
`starts_with`, `ends_with`; strings support `==`/`!=` only
(no `<` ordering). For byte-scanning loops, `char_at(s, i)`
returns the byte at `i` as an `int` (0-255) with no allocation,
bounds-checked exactly like `s[i]`. Building a string with
`s = s + piece` in a loop grows geometrically, and `len(s)` on
an owned string is O(1).

## 7. Structs

`examples/tour/step07_structs.fg`

```qasida
struct Point {
    x: int;
    y: int;
}
fn main() -> int {
    let p: Point = Point { x: 3, y: 4 };
    println("p =", p.x, p.y);
    return 0;
}
```

Output:

```
p = 3 4
```

Field definitions end with `;`. A struct containing another
struct must be defined in the same file, after the inner one.

## 8. Enums and match

`examples/tour/step08_enums.fg`

```qasida
enum Color { Red, Green, Blue }
fn name(c: Color) -> str {
    let mut s: str = "";
    match c {
        Red => { s = "red"; },
        Green => { s = "green"; },
        Blue => { s = "blue"; },
        _ => { s = "other"; },
    }
    return s;
}
fn main() -> int {
    println(name(Green));
    return 0;
}
```

Output:

```
green
```

`match` is exhaustive: miss a variant and the compiler lists
exactly which ones are missing. Match arms are triples —
pattern, optional binding, body. `Option`/`Result` and `?`
work the same way; see `examples/option_result_demo.fg`.

## 9. Structured concurrency

`examples/tour/step09_scope.fg`

```qasida
fn worker(n: int) {
    println("worker done", n);
}
fn main() -> int {
    scope {
        spawn worker(1);
        spawn worker(2);
    }
    println("after scope");
    return 0;
}
```

Output:

```
worker done 1
worker done 2
after scope
```

`spawn` starts a thread for a void function taking 0 or 1 int
argument. A `scope` block joins every task spawned inside it —
directly or by functions called from inside it — at the
closing brace, and on any `return` or `break` that leaves it.
So "after scope" always prints after both workers finish. Tasks
spawned outside any scope are joined when `main` returns.

## 10. WebAssembly

`examples/tour/step10_wasm.fg`

```qasida
fn add(a: int, b: int) -> int {
    return a + b;
}
fn main() -> int {
    return add(40, 2);
}
```

```console
$ python3 forge.py emit-wasm examples/tour/step10_wasm.fg -o step10.wasm
built wasm: step10.wasm (1227 bytes)
$ node tools/run_wasm.mjs step10.wasm
42
```

The WASM backend writes a real `.wasm` binary directly (no
toolchain needed) for a subset of the language: int, float,
bool, str, arrays, functions, recursion, print. It wraps on
integer overflow and traps on division by zero and out-of-bounds
indexing — the documented trade-off versus safe mode's readable
aborts. Declare the interface first with WIT
(`--wit prog.wit`); see `docs/WIT.md`.

## 11. Overloading, extension methods, operators, traits, embedding

Five features landed together in Dec 2026 (#107-#111), and
they compose. Overloading (#107) resolves by exact argument
types; extension methods (#108) add methods to a type from
outside its definition (`impl str { ... }`); operator
overloading (#109) is named methods (`add`, `sub`, `mul`,
`neg`, `eq`, `cmp`) that `a + b` desugars to; trait default
methods (#110) give an impl the trait's body unless it
overrides it; struct embedding (#111) promotes the embedded
struct's fields and methods (`u.id` below is `u.Base.id`).

```qasida
struct Vec2 {
    x: int;
    y: int;
}

impl Vec2 {
    fn add(self: Vec2, other: Vec2) -> Vec2 {
        return Vec2 { x: self.x + other.x, y: self.y + other.y };
    }

    fn add(self: Vec2, n: int) -> Vec2 {
        return Vec2 { x: self.x + n, y: self.y + n };
    }
}

impl str {
    fn shout(self: str) -> str {
        return self + "!";
    }
}

struct Base {
    id: int;
}

struct User {
    embed Base;
    name: str;
}

trait Named {
    fn name(self) -> str;
    fn label(self) -> str {
        return "user:" + self.name();
    }
}

impl Named for User {
    fn name(self: User) -> str {
        return self.name;
    }
}

fn main() -> int {
    let a: Vec2 = Vec2 { x: 1, y: 2 };
    let b: Vec2 = a + Vec2 { x: 10, y: 20 };
    let c: Vec2 = a + 100;
    println(b.x, b.y, c.x, c.y);
    println("qasida".shout());
    let u: User = User { Base: Base { id: 7 }, name: "jayant" };
    println(u.id, u.label());
    return 0;
}
```

Output:

```
11 22 101 102
qasida!
7 user:jayant
```

Ambiguity is always a checker error naming the candidates,
never a silent pick. `qasida expand file.fg` shows the
desugared view: promoted accesses become explicit paths,
trait defaults materialise per impl, and operator/extension
methods appear under their mangled names. Full demos:
`examples/operator_overload_demo.fg`,
`examples/extension_demo.fg`,
`examples/trait_defaults_demo.fg`,
`examples/struct_embedding_demo.fg`.

## 12. Diagnostics, seal, and explain

Errors are minimized (primary, non-cascade), rendered with a
source snippet and caret, and carry a stable code:

```console
$ qasida check --minimize prog.fg
error[E201]: undefined variable 'coutn'. Did you mean 'count'?
  --> prog.fg:4:10
   4 |     println(coutn);
     |             ^
  hint: Did you mean 'count'?
  run `qasida explain E201` for details
```

`qasida explain E201` prints the long explanation. Safe
mechanical fixes apply with `qasida check --fix` (the
did-you-mean rename above; an unused variable gains a `_`
prefix). Unused variables/functions are warnings, not
errors: `qasida check --warnings` shows them and still
passes, `-Werror` promotes them to a failing check (try
`examples/diagnostics_demo.fg`). Constant-expression
failures such as `10 / 0` are compile-time errors (E801)
with a location, not runtime traps. The parser and checker
recover, so independent errors report in one pass, in the
CLI and in the language server (`qasida lsp`) alike;
`qasida check --incremental` reuses cached diagnostics for
an unchanged file (content-hash keyed, imports included).
For tamper evidence, `qasida check --seal prog.fg` writes a
digest sidecar and `--verify-seal` checks it (plus an ELF
W^X audit); `--sign-key KEYFILE` adds an HMAC signature.

Agent-first surface (Blood steal, 26 Dec 2026): `qasida guide`
prints the language rules on one screen, and
`qasida signatures result.fg` (or `--all` / `--list`) emits
machine-readable JSON signatures for every stdlib module, not
just the contracted ones in `specs/stdlib.md`. Derive is an
attribute: `@derive(Json, Eq, Debug, Cli)` above a struct
expands at compile time in both compilers to
`Name_default` plus the requested `Name_to_json` /
`Name_from_json` (typed decode returning
`Result<Name, str>`, with missing/unknown/duplicate/
wrong-typed fields rejected by name) / `Name_eq` /
`Name_debug` / `Name_cli_help` / `Name_try_from_cli` /
`Name_from_cli` functions. Field types are
int/float/str/bool, arrays of those, a named struct, or an
array of named structs. CLI flags cover every field:
primitive flags keep the last value, array flags repeat and
append in order (`--tags a --tags b`), and struct /
`[struct]` flags take a JSON object value decoded by the
nested type's `Name_from_json` (so `Cli` on a struct with
struct fields needs `Json` on the nested type too).
`--help` / `-h` in flag position is recognised (unless a
field claims that spelling): `Name_try_from_cli` returns
`Err(Name_cli_help())` instead of an unknown-flag error, so
a caller can print the error text and exit 0, and
`Name_cli_help` lists the help flag. JSON
string decode accepts `\uXXXX` escapes including surrogate
pairs, encoded to UTF-8, in keys and values; lone
surrogates, bad hex, `\u` for control code points other
than tab/newline/carriage-return, `\u007f`, `\b`/`\f` and
raw control bytes in a string are rejected. The `srcgen.fg`
`sg_derive_all_text("Point", fields)` generators remain
for emitting the same derive code as text.

The standard library is 698 `.fg` modules under
`forge_lang/stdlib/` (import by name, e.g.
`import "json.fg";`): data structures, codecs, crypto,
networking, ML (`tensor.fg`, `autograd.fg`, `gpt.fg`), and
OS-building blocks, each with a demo in `examples/` and a
test in `tests/`.

JSON access is typed: `json.fg` parses with the real
`json2.fg` parser and `json_get_num` / `json_get_int` /
`json_get_str` / `json_get_bool` (plus `*_path` variants
taking a key path for nested objects) return
`Result<T, str>`, so a missing key or a wrong-typed value
is a named error instead of a silent empty string.
Malformed JSON is a named error too: `json_parse` (and
every accessor) validates the document first, so
`{"age": }` returns `json: unexpected character at byte 8`
instead of aborting the program. The older stringly
`json_get` is deprecated: it only finds string values and
returns `""` for everything else.

The same pattern covers the other common failures.
`try_parse_int` / `try_parse_float` in `result.fg` return
`Result<T, str>` for bad or out-of-range numbers, and
`try_read_file` / `read_file_io` (in `errcode.fg`) return
`Result` for a missing or unreadable file. The legacy
`parse_int`, `read_file`, and `j2_parse` keep their
aborting behaviour for callers that prefer it.

## Where next

- The full reference: `docs/BOOK.md`, `SPEC_V2.md`.
- Writing Qasida with an AI agent: `skills/qasida/SKILL.md`
  — verified examples, gotchas, contracts/effect levels,
  and the verified-checkpoint workflow.
- Packages: `qasida pkg init / publish / add` — see
  `docs/ECOSYSTEM.md` (30 seed packages).
- The HTTP server, ML stack, and big32 RISC-V backend: also in
  `docs/ECOSYSTEM.md`.
- Safe-mode cost, measured: `docs/BENCHMARKS_SAFETY.md`.
- What the safety machinery does and does not guarantee:
  `THREAT_MODEL.md` (repo root) — trusted base, known holes,
  non-goals.
- Errors that end with a fix: try misspelling a variable — the
  compiler suggests the name you meant; `qasida check --fix`
  applies it, `qasida explain <code>` explains it.
