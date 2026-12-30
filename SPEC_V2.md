# Qasida Specification

## 1. Types

`int` (signed 64-bit), `float` (64-bit double), `bool`, `str`,
`void` (function return only), and `[T]` dynamic arrays where `T`
is `int`, `float`, `bool`, `str`, or a struct type, and arrays
nest: `[[int]]` matrices work on native. There is no null.

## 2. Functions, variables, control flow

```
fn name(a: int, b: [float]) -> float { ... }
let x: int = 5;          // immutable
let mut y = 10;          // mutable, type inferred
let xs: [float] = [];    // empty array needs an annotation
```

Statements: `let`, assignment (`x = ...`, `a[i] = ...`), `if` /
`else if` / `else`, `while`, `for v in array { ... }`, `break`,
`return`, bare blocks, `scope` blocks (below). Conditions must be
`bool`. A non-void function must end its body with a `return`.
`fn main()` takes no arguments and returns `int` or nothing.

### 2b. Structured concurrency: `scope`

`spawn worker(1);` starts a thread for a void function taking 0
or 1 int argument, and `main` joins all spawned threads before
returning. A `scope` block gives that join a lexical boundary:

```
scope {
    spawn worker(1);
    spawn worker(2);
}
println("after scope");   // both workers have finished here
```

At the closing brace the scope joins every task spawned while
it was open — directly, or transitively by functions called from
inside it. A `return` or `break` that leaves the scope joins
first, so no task outlives the block that spawned it. Scopes
nest; an inner scope's tasks are joined by the inner scope, and
the outer scope's join skips threads already joined. Tasks
spawned outside any scope keep the old behaviour: joined at
`main`'s return.

What a scope does NOT do: it returns no results (spawned
functions are void, and their return values are discarded), it
does not cancel a hung task (a scope that waits on a task that
never finishes waits forever, like any join), and it does not
propagate a worker's failure beyond `fail()`'s process abort.
Futures, results, and channels are future work. `scope` is not
a reserved word: it is recognised only as `scope` followed by
`{` at statement position, so `scope` still works as an ordinary
variable name. On WASM and big32, where threads are not
supported, a scope block runs as a plain block and a `spawn`
inside it fails as before.

## 3. Expressions

Precedence: `||` -> `&&` -> `== !=` -> `< <= > >=` -> `+ -` ->
`* / %` -> unary -> postfix (`a[i]`, `x as float`) -> primary.

String indexing: `s[i]` returns a 1-character string (byte `i` of
`s`). Out of bounds aborts in safe mode ("string index out of
bounds"); fast mode skips the check. Strings are immutable:
`s[i] = ...` is a compile error. Not yet on big32, which has no
runtime string allocation and reports a clear error instead.

* Arithmetic: matching `int` or `float` operands, except `str + str`
  (concatenation) and `int % int`. Integer arithmetic is checked
  in safe mode (overflow, division/modulo by zero abort cleanly);
  in fast mode it is unchecked, like C.
* Comparison and equality: matching numeric operands, plus `str`
  equality by contents.
* Logic: `&&`, `||` on `bool`; unary `-` on numeric, `!` on `bool`.
* Casts: `int as float` and `float as int` (truncation) only.
* Array literals: `[1, 2, 3]`, `[1.0, 2.5]`; all elements must
  have the same type. Arrays are shared by reference on assignment,
  like Python lists: assigning an array does not copy its elements,
  and index assignment `xs[i] = v` is visible through every alias.
  Growth is the exception: `push(xs, v)` is copy-on-write, so
  other aliases do not see a pushed array grow (their `len`
  is unchanged) — push on the owning `let mut` variable, pass
  it to a `mut` (inout) parameter, or return the array. Nested arrays share the same way: `m[i]` is a shared
  row, so `let row = m[i]; row[j] = v;` mutates the matrix, and
  `m[i][j] = v` assigns through it.
* Array parameters are readonly by default: a plain
  `xs: [int]` parameter binds as a readonly view inside the
  callee (index assignment, `push`, aliasing, nested element
  writes, returning it as `[int]`, and storing it in a struct
  field are all rejected). Write-through must be declared in
  the signature: `fn poke(mut xs: [int])`. A `mut` parameter
  is true inout: the callee borrows the caller's place by
  address, so `push` (length and contents), struct field
  writes, and rebinding are caller-visible, through nested
  `mut` calls and field/index/tuple places; the callee
  neither owns nor frees the place, and `push` copy-on-write
  detaches a shared buffer so other aliases keep the old
  header. A non-place argument binds to a temporary whose
  write-back is discarded. Closures capture by value. There
  is no `mut self`, no `mut` on extern functions, lambdas, or
  function values, and a `mut` parameter cannot be moved.
  A readonly view cannot be passed to a `mut` parameter.
  `copy_arr` (stdlib `copy.fg`) makes a fresh mutable copy
  for the copy-then-change pattern.

## 4. Builtins

Statement-only: `print(...)`, `println(...)`, `push(array, value)`,
`fail("message")` (prints to stderr and exits 1).

Expression: `len(str or array) -> int`, `range(n: int) -> [int]`
(0..n-1), `clock_micros() -> int` (monotonic microseconds),
`sqrt/exp/log(float) -> float`, `pow(float, float) -> float`,
`abs(int) -> int`, `read_file(path: str) -> str` (fails if the file
cannot be read), `write_file(path: str, content: str) -> bool`
(true on success), `args() -> [str]` (command-line arguments after
the program name; pass them with `forge.py run file.fg -- a b`),
`parse_int(str) -> int` (fails on non-integer input).

## 4b. Structs (added in Phase C, 26 Oct 2026)

```
struct Point {
    x: float;
    y: float;
}
let p: Point = Point { x: 0.0, y: 0.0 };
let mut q: Point = Point { x: 3.0, y: 4.0 };
q.x = 6.0;
println("distance =", distance(p, q));
```

Rules: every field must be supplied exactly once in a literal,
field types must match, field access requires a struct value,
and field assignment requires the outermost variable to be
`let mut`. Structs can be function parameters and return values
(by value). Arrays of structs work on native: `xs[i]` returns an
owned copy, `xs[i].field` reads the field directly, `push` and
index assignment work, and freeing an array frees its elements'
owned fields. Recursive structs are rejected for now, and struct
arrays are not yet on WASM or big32 (clear errors there).
A struct may carry one `invariant` clause after its fields
— a pure bool expression over the fields by bare name
(same purity rules as contract clauses; `result` is not
available, generic structs reject it by name in v1). It is
checked in safe mode at construction and after field or
index-through-field mutation (every struct-typed container
prefix of the target, innermost first), aborting with
"contract failed: invariant of Name broken (clause) at
file:line"; `try_call` does not catch it. The contract
prover may use the invariant as a fact for parameters and
bindings of that struct type, eliding proved construction/
assignment sites and the bounds/division checks it
discharges; `--dump-contracts` lists `struct Name
invariant: PROVED at P sites, RUNTIME at R`. Fast mode
strips the checks. Native and freestanding runtime-check;
big32/WASM/CUDA reject reachable invariant structs by name.
Extern-returned structs are trusted; mutating a shared
array through a field is re-checked only at the next field
assignment or construction. Parser note: `Name { field: value }` is only treated as
a struct literal when the brace is followed by `field:` or `}` —
so `for v in xs {` and `if x {` still parse as blocks.

## 5. Imports and the standard library

```
import "ml.fg";
```

Imports are resolved relative to the importing file, then the
current directory, then `forge_lang/stdlib/`. `forge_lang/stdlib/ml.fg` provides `dot`,
`mean`, `relu`, `sigmoid`, and `matmul` (flat row-major matrices).

## 6. Modes and compilation

Forge -> C -> `cc` -> native binary, with `-lm` linked.

* Safe mode (default): `-O2`, checked int arithmetic, bounds-checked
  indexing, readable runtime errors.
* Fast mode (`--mode fast`): `-O3 -march=native`, unchecked
  arithmetic and indexing. Contract clauses (`requires` /
  `ensures` and struct `invariant`s, checked with blame in
  safe mode) are stripped
  entirely: promises are trusted, not checked. The binary is
  less portable and can wrap, crash, or read out of bounds on
  bad input. Use it only for hot code you have already
  validated in safe mode.

### 6b. Safe-mode check elimination (native backend only)

Safe mode still emits every check that could fire — but it skips
checks it can prove cannot fire. Nothing observable changes: a
program that aborts in safe mode without elimination aborts with
the same message with elimination, and results are identical.
Three eliminations, all in the native code generator:

* Duplicate checks within one statement: `xs[i] * 3 + xs[i] % 7`
  checks `xs[i]` once; the repeat uses the unchecked access.
  The cache is per-statement and is cleared by any call (a call
  can mutate shared arrays through its parameters) and by any
  statement boundary, and only pure (call-free) index and operand
  expressions are cached. The same rule covers nested arrays,
  struct arrays, string indexes, field reads on struct arrays,
  and repeated identical int operations.
* Guard intervals: after `if n < 2 { return n; }`, the rest of
  the function knows `n >= 2`, so `n - 1` and `n - 2` need no
  overflow check — but `n + 1` still does, and a sum of two
  call results still does. Facts come only from var-vs-literal
  comparisons, are narrowed by later facts on the same path,
  joined across if-arms by hull (never by intersection, which
  would be unsound for assignments on one arm), and are cleared
  around loops (a fact from before a loop may be stale by the
  second iteration) and after matches. Assignments refresh or
  drop the variable's facts; `let` bindings in a branch never
  leak into the join.
* String-index comparisons: `s[i] == "a"` and `s[i] == s[j]`
  compare bytes directly instead of allocating a fresh 1-char
  string and calling strcmp — but the bounds check is still
  emitted in safe mode, so an out-of-bounds index aborts exactly
  as `forge_str_at` would. The literal must be exactly one byte;
  a multi-byte character falls back to the generic path.

WASM and big32 backends keep every check; elimination is a
native-codegen optimization only. Measured cost of the remaining
checks: see docs/BENCHMARKS_SAFETY.md.

### Old/new snapshots in ensures

Inside an `ensures` clause, `old(expr)` denotes expr's
value at function entry: a snapshot (value copy) taken in
safe mode after the `requires` check, read by the clause at
every return, so `result` can be promised against the entry
state — `ensures result == old(len(xs)) + 1`,
`ensures result.balance == old(a.balance) + amount`. A
fault while snapshotting is the ensures contract failure
(callee blame). Only snapshot-safe types may be snapshotted
in v1: scalars (int/float/bool/fixed ints) and
structs/tuples/enums built only from those. An array, a
string, or any value containing one is a named checker
rejection, because a shallow copy would alias mutable
state (element mutation through an alias is visible);
snapshot a scalar instead (`old(len(xs))`, `old(xs[i])`,
`old(s.field)`). `old()` in `requires`, in the body or in
an invariant clause, `old(result)`, nested `old(old(x))`,
an impure snapshot expression, and defining a function
named `old` are named errors; methods cannot carry
contracts in v1, so there is no `old(self.field)` yet. The
prover seeds `old(expr) == expr` for stable snapshots
(parameters and field reads of them — not index or `len`
snapshots, which alias mutation and `push` can change).
`--dump-contracts` output shape is unchanged. A snapshot
allocates nothing; its expression's panic sources count
for effect levels like the clause's. Fast mode strips
snapshots with the contract residue. Native and
freestanding runtime-check; big32/WASM/CUDA reject
reachable contracted functions by name, as for contracts.

### 6c. Effect levels

Every function has an inferred effect level: `total` (never
panics, no IO, no spawn/extern/indirect call, terminates —
no `while`, no direct or mutual recursion), `never_panics`
(no panic reachable; IO, loops, recursion allowed), or
`unconfined` (anything may happen; the default when a panic
source, extern, spawn, or indirect call is unproved).
Inference is conservative and only widens; contract-proved
bounds/division sites and proved `requires` call sites
discharge their panic source, while an unproved `requires`
check is the caller's panic source and an unproved `ensures`
check is the callee's (an `old(...)` snapshot's panic
sources likewise); an unproved invariant check
(construction or mutation site) is likewise a panic source
in the function containing the site, and a proved site is
free. A top-level function may declare
`effect total`, `effect never_panics`, or `effect
unconfined` between its return type and body, after any
`requires`/`ensures` clauses (that order is pinned).
Declaring stronger than inferred is a checker error naming
the function, declared vs inferred, and a witness;
declaring weaker is allowed. A file may open with a
file-level default, `effect total;` (or `never_panics` /
`unconfined`), among the imports and before the first
declaration: it holds every top-level non-extern function
defined in that file to the level exactly as if it carried
the clause, unless the function declares its own level or
opts out with `effect partial` (not a level; a named error
without a file default, and as a directive). A default
stronger than inferred is the same witness error
("falls under the file effect default ..."); a weaker or
equal default is a ceiling only — callers still join the
inferred summary. Defaults never leak across imports:
each file's directive governs only its own functions, and
an imported file's default is enforced on its own
functions. Methods, externs, closures and generator
functions are exempt (no clause or opt-out exists for them
in v1) and stay inferred-only. `qasida check
--dump-effects` prints one `fn name: level (source)` line
per function to stderr, byte-identically in both
compilers, where the level is the effective (= inferred)
level and source is `declared`, `file-default`, `opt-out`
or `inferred` (methods as `Struct__method`, externs
`unconfined (inferred)`). Levels are erased at runtime,
the checker enforces declarations and defaults in fast
mode too, and levels describe safe-mode semantics in both
modes; ambient out-of-memory/stack-overflow are outside
the ladder. Declarations are top-level only in v1;
methods, generics (one template summary), and closures
are inferred under the rules in the design brief.

### 6d. Assurance levels

A top-level function may declare an assurance level —
`assurance checked`, `assurance contracted`, or
`assurance proved` — between its return type and body,
after any `requires`/`ensures`/`effect` clauses (that
order is pinned), or a whole file may open with
`assurance <level>;` among the imports, before the first
declaration, holding every top-level non-extern function
defined in that file to the level unless it declares its
own level or opts out with `assurance partial` (not a
level; a named error without a file default, and as a
directive). Defaults never leak across imports. Methods,
externs, closures, nested functions, trait methods and
generator functions reject an assurance clause by name
and are exempt from a file default (the v1 declaration
scope); generics are judged once, on the template.

The levels are exact claims about evidence the checker
already computes, named for that evidence (not SPARK's
Bronze/Silver/Gold/Platinum, whose guarantees Qasida does
not make). `checked`: the function type-checks and its
safe-mode arithmetic/indexing/division are runtime-
checked; every compiling function qualifies, so it is a
floor, not a promise. `contracted`: the function carries
a `requires` and/or `ensures` clause, runtime-checked in
safe mode wherever the prover does not discharge it;
runtime residue is allowed, and a struct `invariant`
alone does not count in v1. `proved`: contracted, plus a
governing effect promise of `total` or `never_panics`
(own clause or file effect default, already verified by
effect inference; `effect partial` and `unconfined` do
not count), plus zero runtime residue for the declared
clauses at counted contract sites with at least one
counted site per clause present (no vacuous proof), plus
no uncounted call shape (`spawn`, `try_call`, or a bare
fn-value reference) reaching it in this program. A
declaration the evidence does not meet is a checker error
naming the function, the level, and the first witness in
pinned order (clause presence, requires residue, ensures
residue, effect promise, uncounted call shape);
declaring a weaker level is allowed. `qasida check
--dump-assurance` prints one `fn name: level (source)`
line per function and method to stderr, with the
per-clause proved/runtime counts and the inferred effect
level and source as evidence, byte-identically in both
compilers; undeclared functions and exempt shapes dump
as `undeclared (inferred)`, an opt-out as
`checked (opt-out)`. Levels are erased at runtime, the
checker enforces declarations in fast mode too, and they
describe safe-mode evidence in both modes. `proved` is
program-relative: it claims every counted site in this
program is discharged and no semantic panic is reachable
under the precondition (ambient OOM/stack failure
excluded), nothing about callers outside the program,
the rightness of the clause, or invariant residue. No
stdlib function declares `proved`; stdlib adoption is
`contracted` where a clause already exists.

### 6d2. Capability effects

A top-level function may declare a capability ceiling —
`capabilities none` or a comma list over the six IO
domains `clock`, `console`, `file`, `machine`, `net`,
`process` (canonical order) — between its return type and
body, after any `requires`/`ensures`/`effect` clauses and
before any `assurance` clause (that order is pinned), or
a whole file may open with `capabilities <set>;` among
the imports, before the first declaration, holding every
top-level non-extern function defined in that file to the
set unless it declares its own set or opts out with
`capabilities partial` (not a set; a named error without
a file default, and as a directive). Defaults never leak
across imports. Methods, externs, closures, nested
functions, trait methods and generator functions reject
a capabilities clause by name and are exempt from a file
default (the v1 declaration scope); generics are judged
once, on the template. Duplicate or unknown capability
names, and `none`/`partial` combined with other names,
are named errors. There is no `env` or `random`
capability: no such builtin exists (`http_get`'s internal
proxy-environment lookup rides under `net`).

Inference is universal and only widens: a function's
inferred set is the union of the capabilities of the
builtins it calls directly and the inferred sets of its
callees (direct calls, known-receiver method calls, drop
hooks), by the same fixpoint as effect levels, recursion
and mutual recursion included. Unknown callee shapes —
extern calls, indirect/fn-value calls, `try_call`,
unknown-receiver method calls, unclassified builtins —
widen to all six, never silently capability-free; an
extern declaration's own inferred set is all six.
`spawn f(...)` joins `process` plus `f`'s set;
`parallel for` joins `process` plus its body's set. A
lambda body's capabilities belong to the lambda; calling
it is an indirect call. A declared set narrower than the
inferred set is a checker error naming the function, the
declared set, the first missing capability in canonical
order, and a witness chain through callees to the builtin
or unknown shape that exercises it; declaring a wider
set is allowed. `total` implies the empty set;
`never_panics` constrains panics, not capabilities;
declared `unconfined` imposes no ceiling by itself, and
an inferred `unconfined` level from a panic source does
not widen the set. A capabilities clause is not an
effect promise and does not satisfy assurance `proved`.
`qasida check --dump-capabilities` prints one
`fn name: [set] (source)` line per function and method
to stderr — inferred set always shown, governing ceiling
named where one governs — byte-identically in both
compilers. Ceilings are erased at runtime, the checker
enforces declarations in fast mode too, and they describe
safe-mode semantics in both modes. A ceiling is a
compile-time promise, not a sandbox: it names domains,
not files/hosts or read-vs-write, and ambient runtime
counters are outside the set by definition.

### 6d2. Counterexample errors

When a clause is not proved where proof is required — an
assurance `proved` requires/ensures residue error — or is
provably false as written — a default argument violating
`requires` — the checker error ends with a counterexample
suffix built only from the interval prover's facts (no SMT
solver): `; counterexample: i = 5, len(xs) = 2` when every
clause atom is exact-known at the first residue site and
the clause is false on those values; `; possible
counterexample: x = 10 (consistent with the known facts;
the prover cannot rule it out)` when values consistent
with every known fact (intervals, difference constraints,
disequalities, bool facts) break the clause but at least
one atom is not exact-known — such values may not be
reachable; or `; no counterexample found; not proved`
when the bounded search (at most 6 atoms, 50000
assignments, magnitudes at most 10^9; float/string clauses
widen to this) finds nothing. Values are never fabricated:
a shown assignment is evaluated against the clause before
it is printed. At runtime, contract and invariant blame
carries the clause atoms' actual values in brackets —
ints, bools and floats in full, arrays as `len(...)` only,
strings as the first 32 characters with `...` and the
total length when longer, index-read atoms not shown —
including when a fault inside the clause is reported as
the contract failure. Fast mode strips the checks and the
values together. Messages and emitted C are
byte-identical in both compilers.

### 6e. Specs separation

The contracted standard-library surface lives apart from
the code: `specs/stdlib.md` lists every top-level stdlib
function carrying a contract, a declared effect level, a
governing file effect default, a declared assurance
level, a governing file assurance default, a declared
capability ceiling, or a governing file capabilities
default —
signature, `requires`/`ensures` clauses, declared and
inferred effect levels, declared assurance level,
declared and inferred capability sets — and
every struct carrying an
`invariant` clause, so the promise can be read without
reading the body. It is generated from the `.fg` sources
by `python3 tools/gen_specs.py` (real parser, clause text
rendered by the formatter, inferred levels from the same
analysis `--dump-effects` prints; a module that does not
check standalone is listed as `unknown`, never guessed).
Do not hand-edit it: `tests/test_specs_v1.py` regenerates
the file and byte-compares it, so a source change without
regeneration, or a hand edit, fails the test suite.
Regenerate after changing any contracted stdlib function
or invariant struct with `python3 tools/gen_specs.py`
(`--check` verifies without writing). Only top-level
functions and structs are listed, matching the v1
contract/effect/invariant declaration scope.

## 7. What v2 deliberately lacks (next phases)

Generics (which `Option`/`Result` depend on), concurrency
(channels/actors), GPU kernels, Python interop, a package manager,
a formatter, and an LSP. Array and string values are not yet freed
(GC is the Phase B memory-manager item). Structs, file I/O, CLI
args, and `qasida test` are DONE (Phase C, 26 Oct 2026). Claiming
v2 "combines C++, Mojo, and Python" means it combines their
*approach* — native speed, Python-like ML syntax, Mojo-like
compiled kernels for small models — not their full ecosystems,
libraries, or GPU stacks.
