# Qasida — A Guided Tour

Ten steps, each a runnable program in `examples/tour/`. Run
any step with:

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

`let` is immutable; `let mut` is mutable. Function parameters
are immutable too — copy one into a `let mut` local before
assigning to it. There is no null and no implicit conversion:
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
fn grow(xs: [int], v: int) -> int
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
(no `<` ordering).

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
  compiler suggests the name you meant.
