---
name: qasida
description: Write, check, run, and debug Qasida (.fg) programs in this repo — syntax, gotchas that break model-written code, contracts/effect/assurance levels, specs, and the verified-checkpoint workflow. Use whenever creating or editing .fg files or stdlib modules.
---

# Qasida for AI agents

Qasida is a statically typed language compiling to native code
via C. The compiler is self-hosted (written in Qasida) and is
the default; a Python reference compiler is the fallback. This
file is the short, verified path to code that compiles first
time. Deeper references: `docs/TOUR.md`, `SPEC_V2.md`,
`docs/BOOK.md`, `specs/stdlib.md` (contracted stdlib surface),
`THREAT_MODEL.md` (guarantees, trusted base, known holes —
read before claiming a safety property).

Every complete program below is extracted and run under both
compilers by `tests/test_agent_skill_v1.py`; the `// expect:`
lines are its exact stdout. Blocks fenced `qasida-fragment`
are signature/shape sketches, not runnable programs. If you
edit an example, keep its `// expect:` lines true or the test
fails — that is the point.

## Run, check, format

From the repo root (this matters, see the import warning):

```sh
python3 forge.py run prog.fg            # hosted compiler (default)
python3 forge.py --python run prog.fg   # Python compiler; --python first
python3 forge.py check prog.fg          # type-check only
python3 forge.py check --error-format json prog.fg # multi-error JSON + E-codes
python3 forge.py graph --json prog.fg   # semantic graph (contracts, effects, calls)
python3 forge.py mcp                    # zero-dep stdio MCP server (10 tools)
python3 forge.py guide                  # language rules on one screen
python3 forge.py signatures result.fg   # machine-readable stdlib signatures (JSON; --all / --list)
python3 forge.py modelcheck spec.json   # finite model checking, shortest counterexample
python3 forge.py replay TOKEN           # reproduce proptest failure (--make SEED COUNT LO HI MINIMAL)
python3 forge.py check f.fg  # refinement types: `type Month = int where self >= 1 && self <= 12;` — constant violations at let/assign/call/return/cast/default sites are compile errors in both compilers (non-constants not trapped in v1)
python3 forge.py check --dump-contracts prog.fg   # proved vs runtime sites
python3 forge.py check --dump-effects prog.fg     # inferred effect levels
python3 forge.py check --dump-assurance prog.fg   # assurance levels + evidence
python3 forge.py build prog.fg -o prog  # native binary
python3 forge.py fmt prog.fg            # format; fmt --check to verify
python3 forge.py run prog.fg --mode fast  # unchecked, see Modes
```

**Agent tool loop (prefer over guessing from source):**
1. Inspect structure, contracts, effects, and call graph in one call with `python3 forge.py graph --json <file.fg>` (or MCP tool `qasida_graph`).
2. Check edits with `python3 forge.py check --error-format json <file.fg>` (or MCP tool `qasida_check`) — returns all recoverable errors across functions with stable `E001`–`E901` codes, line/col ranges, and hints.
3. For editor-grade queries without a persistent LSP client, run `python3 forge.py mcp` and call `qasida_symbols`, `qasida_hover`, `qasida_definition`, `qasida_references`, `qasida_rename`, `qasida_verify`, `qasida_doc`, or `qasida_fmt`.

Program arguments: `python3 forge.py run prog.fg -- a b`,
read with `args() -> [str]`.

**Import warning (hosted gap, verified):** `import "result.fg";`
resolves relative to the importing file, then the current
directory, then the stdlib. The Python compiler finds the
stdlib relative to its own package from anywhere; the hosted
compiler looks for `forge_lang/stdlib/` (or `stdlib/`) relative
to the current directory, so stdlib imports fail with
`import not found` when you run the hosted compiler from
outside the repo tree. Run from the repo root, or use
`--python`.

## Core rules (the ones models get wrong)

- No null, no implicit conversion. `let x: float = 1;` is an
  error; write `1 as float`. Casts: `x as float`, `y as int`
  (truncates toward zero). Absence is `Option`/`Result`
  (below), with a dummy value in the unused field.
- Immutable by default: `let` cannot be reassigned, function
  parameters are immutable. Copy into a `let mut` local to
  change a parameter's value.
- Semicolons are required. Comments are `//` and `/* */`.
  There are no char literals and no dict/map literals.
- `fn main() -> int` (return an exit code) or `fn main()`
  (void). A non-void function must end its body with `return`.
- Overloading (#107): top-level functions may share a name
  when arity and/or parameter types differ; matching is
  exact after defaults/named/variadic resolution, and a
  call matching two overloads is an ambiguity error (no
  ranking). Return type is not part of identity. Methods,
  lambdas, nested fns, externs and trait methods cannot
  overload in v1; an overloaded name cannot be used as a
  fn value. Do not name a function a C keyword (`double`,
  `float`, `int`, …); the checker rejects it with a rename
  message.
- Extension methods (#108): `impl str { fn shout(self) -> str { ... } }`
  adds a method to an existing type; `impl Point { ... }` in a
  file not defining Point is an extension impl. Extendable:
  structs (any file), `str`, arrays (`[T]`/concrete), generic
  structs (`impl Box<T>`), `int`/`float`/`bool` — not
  opaque/enum/union/tuple, and an extension cannot make a type
  implement a trait. The receiver is an ordinary first
  parameter named `self` (bare or typed); no `mut self`. A
  real method always wins: duplicating its name+signature is
  an error, two same-identity extensions error naming both
  files, and same-name different-signature coexists under
  exact-match overloading (ambiguity errors). An extension is
  visible only in its defining file and files that directly
  import it.
- Operator overloading (#109): named methods in `impl`, no
  new syntax — `impl Vec2 { fn add(self, other: Vec2) -> Vec2
  { ... } }` makes `a + b` call `a.add(b)`. Mapping: `+`
  add, `-` sub, `*` mul, `/` div, `%` rem, unary `-` neg,
  `==` eq (must return `bool`; `!=` is not eq), ordering
  `< <= > >=` only through one `cmp` returning `int`.
  Structs only (own or extension impl, import visibility
  applies); built-in scalar/`str`/array meanings cannot be
  redefined, and opaque/enum/union/tuple operators are
  errors. Exact match on (left type, operator, right type),
  so `vec + vec` and `vec + int` coexist; ambiguity errors,
  no implicit conversions, no commuted form (`2 * vec`
  errors). `a += b` desugars to `a = a + b` (likewise
  `-= *= /= %=`); `&&`/`||` are never overloadable.
- Trait default methods (#110): a trait method with a body
  is a default — `trait Shape { fn area(self) -> int;
  fn label(self) -> str { return self.name(); } }` — and an
  impl only writes what differs. An exact-signature impl
  method overrides the default; a mismatched signature is
  an error, not an overload. Defaults may call sibling
  trait methods (required or default) and ordinary
  functions. An inherent method wins over a default; two
  traits defaulting the same method for one struct with no
  override is an ambiguity error naming both. Structs
  only; no generic traits/bounds in v1.
- Struct embedding (#111): `struct Admin { embed User;
  level: int }` stores a `User` field named by its type —
  the literal is `Admin { User: User { ... }, level: 1 }`
  (no flattened form) and `a.User.name` always works.
  `User`'s fields and methods are promoted transitively
  (`a.name`, `a.greet()` resolve to the explicit path at
  check time; layout/ownership/move/drop are exactly a
  named field's). An outer declaration wins over a
  promoted one; two embeds promoting the same name with
  no outer declaration is an ambiguity error naming both
  embedded types (use the explicit path). Embedding does
  not confer the embedded struct's trait impls — write an
  explicit delegating impl. Named non-generic structs
  only; cycles, primitives, `str`, arrays and generic
  structs are named checker errors.
- Types: `int` (64-bit), `float` (64-bit), `bool`, `str`,
  `[T]` arrays (nesting works: `[[int]]`), structs, enums,
  generic `fn f<T>(...)` and `struct S<T> { ... }`.
- Conditions must be `bool`; there is no truthiness.
  `&&`/`||` short-circuit; `!` is logical not.
- Integer `/` truncates (`7 / 2` is `3`), `%` is int-only.
  Arithmetic needs matching operand types, except `str + str`
  concatenation. `"n=" + 3` is an error — there is no
  int-to-string builtin; print the pieces separately
  (`println("n =", 3)`) or build the string yourself.
- Strings: `==`/`!=` compare contents; there is **no `<`
  ordering** — use `str_compare(a, b) -> int` (negative/0/
  positive). `s[i]` is a 1-character string (byte index);
  strings are immutable (`s[i] = ...` is an error).
- `println(a, b)` prints space-separated values plus a
  newline; `print` adds nothing. **Arrays and structs cannot
  be printed** (`cannot print a value of type [int]`) — print
  elements/fields. Floats print with C `%.6g`: `1.0 / 3.0`
  prints `0.333333`, `1000000.0` prints `1e+06`.
- `assert(cond, "message")` — the message is required.
  `fail("message")` prints to stderr and exits 1.
- Empty array literals need an annotation:
  `let mut xs: [int] = [];`.
- `push(xs, v)` appends, but growth is copy-on-write: aliases
  and callers do not see a pushed array grow (their `len` is
  unchanged), except through a declared `mut` parameter,
  which writes through to the caller. Push on the owning
  `let mut` variable, or return the array. Index assignment
  `xs[i] = v` **is** shared through aliases and parameters.
- Value-returning builtins are expressions, not statements:
  `write_file(path, text);` alone is an error — bind it:
  `let ok: bool = write_file(path, text);`.
- `read_file(path)` aborts if the file cannot be read; guard
  with `file_exists(path)`. `read_line()` strips the newline
  and returns `""` at EOF. `parse_int(s)` aborts on
  non-integer input.

## Examples

Hello, variables, casts. Note `3 as float` prints as `3`
(the `%.6g` rule):

```qasida
// expect: Hello, Qasida!
// expect: teju 5 3.14159 true
// expect: 3 3
fn main() -> int {
    println("Hello, Qasida!");
    let name: str = "teju";
    let mut count: int = 0;
    count = count + 5;
    let pi: float = 3.14159;
    println(name, count, pi, count > 0);
    println(3 as float, 3.9 as int);
    return 0;
}
```

Functions: parameters are immutable, so copy before
mutating. Generics and lambdas exist:

```qasida
// expect: 0
// expect: 3 s
// expect: 42
fn countdown(n: int) -> int {
    let mut left: int = n;
    while left > 0 {
        left = left - 1;
    }
    return left;
}

fn ident<T>(x: T) -> T {
    return x;
}

fn main() -> int {
    println(countdown(5));
    println(ident(3), ident("s"));
    let double_it = fn(x: int) -> int {
        return x * 2;
    };
    println(double_it(21));
    return 0;
}
```

Default arguments, named arguments, and variadic parameters
(top-level functions only in v1 — methods and lambdas reject
all three; a variadic pack is an ordinary `[T]` inside the
body, and passing an array as the pack is a named error):

```qasida
// expect: hi!
// expect: hi?
// expect: 6 0
fn greet(name: str, punct: str = "!") -> str {
    return name + punct;
}

fn sum(nums: ...int) -> int {
    let mut total: int = 0;
    for n in nums {
        total = total + n;
    }
    return total;
}

fn main() -> int {
    println(greet(name: "hi"));
    println(greet("hi", "?"));
    println(sum(1, 2, 3), sum());
    return 0;
}
```

Control flow: `for v in array`, `for i in range(n)`,
`while`, `break`, `continue`, `if` / `else if` / `else`.
`boom` is never called — `&&`/`||` short-circuit:

```qasida
// expect: total = 7
// expect: false true true
fn boom() -> bool {
    println("boom");
    return true;
}

fn main() -> int {
    let mut total: int = 0;
    for i in range(6) {
        if i == 3 {
            continue;
        }
        if i == 5 {
            break;
        }
        total = total + i;
    }
    println("total =", total);
    let a: bool = false && boom();
    let b: bool = true || boom();
    println(a, b, !a);
    return 0;
}
```

Arrays: print elements, never the array itself:

```qasida
// expect: 1
// expect: 2
// expect: 3
// expect: 4
// expect: len = 4 last = 4
// expect: 7
fn main() -> int {
    let mut xs: [int] = [1, 2, 3];
    push(xs, 4);
    for v in xs {
        println(v);
    }
    println("len =", len(xs), "last =", xs[3]);
    let mut ys: [int] = [];
    push(ys, 7);
    println(ys[0]);
    return 0;
}
```

Strings and string builtins (`split`, `join`, `substr`,
`trim`, `starts_with`, `ends_with`):

```qasida
// expect: b a 6
// expect: hello world
// expect: -1 true
// expect: 3 b a-b-c
// expect: ell hi true true
fn main() -> int {
    let s: str = "banana";
    println(s[0], s[1], len(s));
    println("hello" + " " + "world");
    println(str_compare("a", "b"), "a" == "a");
    let parts: [str] = split("a,b,c", ",");
    println(len(parts), parts[1], join(parts, "-"));
    println(substr("hello", 1, 3), trim("  hi  "), starts_with("hello", "he"), ends_with("hello", "lo"));
    return 0;
}
```

Structs and methods. Every field must be supplied exactly
once in a literal; field assignment needs a `let mut`
variable; a method's receiver is its first parameter:

```qasida
// expect: 3 4 25
// expect: 6 52
struct Point {
    x: int;
    y: int;
}

impl Point {
    fn norm2(p: Point) -> int {
        return p.x * p.x + p.y * p.y;
    }
}

fn main() -> int {
    let p: Point = Point { x: 3, y: 4 };
    println(p.x, p.y, p.norm2());
    let mut q: Point = Point { x: 3, y: 4 };
    q.x = 6;
    println(q.x, q.norm2());
    return 0;
}
```

Extension methods reuse `impl` on an existing type; the
extension is visible only where its defining file is
directly imported:

```qasida
// expect: hi!
// expect: 42
// expect: 7
impl str {
    fn shout(self: str) -> str {
        return self + "!";
    }
}

impl int {
    fn double(self: int) -> int {
        return self * 2;
    }
}

impl [T] {
    fn first_or(self: [T], d: T) -> T {
        if len(self) > 0 {
            return self[0];
        }
        return d;
    }
}

fn main() -> int {
    println("hi".shout());
    println(21.double());
    println([7, 8].first_or(0));
    return 0;
}
```

Operator overloading is named methods in `impl`; `a + b`
calls `a.add(b)`, ordering goes through `cmp`:

```qasida
// expect: 4 6
// expect: 11 12
// expect: true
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

    fn cmp(self: Vec2, other: Vec2) -> int {
        let a = self.x + self.y;
        let b = other.x + other.y;
        if a < b {
            return -1;
        }
        if a > b {
            return 1;
        }
        return 0;
    }
}

fn main() -> int {
    let a = Vec2 { x: 1, y: 2 };
    let b = Vec2 { x: 3, y: 4 };
    let c = a + b;
    println(c.x, c.y);
    let d = a + 10;
    println(d.x, d.y);
    println(a < b);
    return 0;
}
```

Struct embedding is composition without inheritance;
promoted fields/methods resolve to the explicit path:

```qasida
// expect: hi jayant
// expect: 7
struct User {
    name: str;
    id: int;
}

struct Admin {
    embed User;
    level: int;
}

impl User {
    fn greet(self: User) -> str {
        return "hi " + self.name;
    }
}

fn main() -> int {
    let a = Admin { User: User { name: "jayant", id: 7 }, level: 1 };
    println(a.greet());
    println(a.id);
    return 0;
}
```

Enums and `match`. Cover every variant or add a `_` arm;
the compiler names missing variants. Payload variants bind
with `Variant(v)`:

```qasida
// expect: 27
// expect: 16
// expect: 0
enum Shape { Circle(int), Square(int), Dot }

fn rough_area(s: Shape) -> int {
    let mut out: int = 0;
    match s {
        Circle(r) => {
            out = 3 * r * r;
        }
        Square(side) => {
            out = side * side;
        }
        Dot => {
            out = 0;
        }
    }
    return out;
}

fn main() -> int {
    println(rough_area(Circle(3)));
    println(rough_area(Square(4)));
    println(rough_area(Dot()));
    return 0;
}
```

Errors without exceptions: `Result<T, E>` from
`import "result.fg";` is a struct with `ok`/`value`/`error`
fields (the unused field holds a dummy — there is no null).
`expr?` unwraps an ok value or returns the error from the
enclosing function, which must also return a `Result`:

```qasida
// expect: true 5
// expect: false odd
// expect: 99
import "result.fg";

fn half(n: int) -> Result<int, str> {
    if n % 2 != 0 {
        return Result { ok: false, value: 0, error: "odd" };
    }
    return Result { ok: true, value: n / 2, error: "" };
}

fn quarter(n: int) -> Result<int, str> {
    let h: int = half(n)?;
    return half(h);
}

fn main() -> int {
    let r: Result<int, str> = quarter(20);
    println(r.ok, r.value);
    let b: Result<int, str> = quarter(6);
    println(b.ok, b.error);
    println(result_value_or(b, 99));
    return 0;
}
```

`Option<T>` (`import "option.fg";`) is the same idea for
absence: fields `present`/`value`, helpers `opt_some(v)` and
`opt_value_or(o, fallback)`; write none as
`Option { present: false, value: 0 }` with a dummy value.

Contracts and effect levels. Clause order is pinned:
`requires`, then `ensures`, then `effect`, each at most once,
between the return type and the body:

```qasida-fragment
fn name(args) -> T
    requires <caller promise>
    ensures <promise about result>
    effect total
{
    ...
}
```

```qasida
// expect: 20
// expect: 10
// expect: hello agent
fn at(xs: [int], i: int) -> int
    requires i >= 0 && i < len(xs)
    ensures result == xs[i]
    effect total
{
    return xs[i];
}

fn clamp(x: int, lo: int, hi: int) -> int
    effect total
{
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
{
    println("hello " + name);
}

fn main() -> int {
    let xs: [int] = [10, 20, 30];
    println(at(xs, 1));
    println(clamp(99, 0, 10));
    greet("agent");
    return 0;
}
```

Contract rules that matter:

- `requires` is the caller's promise, checked at entry in
  safe mode; breaking it blames the caller
  (`caller broke requires of at (...) at file:line`).
  `ensures` is the callee's promise about `result`, checked
  at every return; breaking it blames the callee. `result`
  exists only inside `ensures`; `ensures` on a void function
  is an error.
- Clause expressions are pure: parameters, `result` (in
  `ensures`), literals, arithmetic, comparisons, `len(...)`,
  field/index reads. No calls. Inside `ensures` only,
  `old(expr)` snapshots expr's entry value so `result` can
  be promised against it (`ensures result == old(len(xs)) + 1`).
  Snapshot-safe types only in v1 (scalars and structs of
  scalars): `old(xs)` on an array, `old(s)` on a string and
  structs containing them are named rejections — snapshot
  `old(len(xs))`, `old(xs[i])` or `old(a.balance)` instead.
  `old()` in `requires`/the body, `old(result)` and nested
  `old(old(x))` are named errors; fast mode strips
  snapshots with the contract checks.

```qasida
// expect: 4
// expect: 4
fn grow(mut xs: [int], v: int) -> int
    ensures result == old(len(xs)) + 1
{
    push(xs, v);
    return len(xs);
}

fn main() -> int {
    let xs: [int] = [10, 20, 30];
    println(grow(xs, 40));
    println(len(xs));
    return 0;
}
```
- A struct may carry one `invariant` clause after its
  fields: a pure bool expression over the fields by bare
  name (`result` is not available; generic structs reject
  it by name in v1). It is checked at construction and
  after field/index-through-field mutation, blaming the
  site that broke it (`invariant of Account broken (...)
  at file:line`); `try_call` does not catch it. The prover
  uses it as a fact inside functions taking the struct.
  `--dump-contracts` lists struct invariant sites too.
  Fast mode strips the checks; big32/WASM/CUDA reject
  reachable invariant structs by name.

```qasida
// expect: 70
// expect: 50
struct Account {
    balance: int;
    cap: int;
    invariant balance >= 0 && balance <= cap;
}

fn main() -> int {
    let mut acct: Account = Account { balance: 50, cap: 100 };
    acct.balance = 70;
    println(acct.balance);
    acct.balance = acct.balance - 20;
    println(acct.balance);
    return 0;
}
```
- A small prover discharges sites it can prove from
  literals, guards, and the caller's own contract, and
  elides the bounds/division checks a clause proves.
  `check --dump-contracts` lists proved vs runtime sites.
  Everything unproved is still runtime-checked in safe mode.
- Top-level functions only in v1: methods, closures, nested
  and extern functions reject contract/effect clauses by
  name. big32/WASM/CUDA reject reachable contracted
  functions by name instead of dropping clauses silently.
- A kept contract proves only the promise that was written.
  This is a checked promise, not a verified language.

Effect levels: every function has an inferred level —
`total` (never panics, no IO, no spawn/extern/indirect call,
terminates: no `while`, no recursion) < `never_panics` (no
panic reachable; IO, loops, recursion allowed) <
`unconfined` (anything may happen; the default when a panic
source is unproved). Inference only widens. Declaring a
stronger level than inferred is a checker error naming the
declared vs inferred level and the first witness; declaring
weaker is allowed. A file may open with `effect total;`
(or `never_panics` / `unconfined`), among the imports and
before the first declaration: every top-level non-extern
function defined in that file is held to the level as if
it carried the clause, unless it declares its own level
or opts out with `effect partial` (not a level; an error
without a file default). An IO `main` under a `total`
default must opt out. Defaults never leak across imports.
Methods, externs and generator functions are exempt and
inferred-only. `check --dump-effects` lists every
function as `fn name: level (source)` — source is
`declared`, `file-default`, `opt-out` or `inferred`,
methods as `Struct__method` — byte-identically in both
compilers. Levels are erased at runtime, still enforced
by the checker in fast mode, and describe safe-mode
semantics in both modes; ambient out-of-memory/stack-
overflow are outside the ladder. Declarations are
top-level only in v1; methods are inferred and dumped
but cannot declare.

```qasida
// expect: 10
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

Assurance levels state how much evidence stands behind a
function's promises: `checked` (type-checks, safe-mode
runtime checks only — every compiling function qualifies,
so it is a floor, not a promise) < `contracted` (carries
a `requires`/`ensures` clause, runtime residue allowed) <
`proved` (contracted, plus a governing `total` or
`never_panics` effect promise, plus zero runtime residue
at counted contract sites with at least one counted site
per clause present, plus no uncounted call shape —
`spawn`, `try_call`, bare fn-value reference — reaching
it in this program). Declare with an `assurance` clause
after any `effect` clause, or for a whole file with
`assurance contracted;` at the top (among the imports,
before the first declaration) with `assurance partial`
as the per-function opt-out; defaults never leak across
imports, and methods/externs/generators are exempt and
dump as undeclared. A declaration the evidence does not
meet is a checker error naming the first witness;
declaring weaker is allowed. `check --dump-assurance`
lists level, source, and evidence counts byte-identically
in both compilers. Erased at runtime, still enforced in
fast mode. `proved` is program-relative: a new caller
that cannot prove the `requires` breaks it in that
program, so never declare `proved` in a library (stdlib
adoption is `contracted` only). The names are Qasida's
own, not SPARK's Bronze/Silver/Gold/Platinum — do not
claim SPARK guarantees for them.

Capability effects state which IO a function may do:
every function has an inferred set over `clock`,
`console`, `file`, `machine`, `net`, `process` (no
`env`/`random` — no such builtin), the union over its
builtins and callees. Unknown callees (extern, indirect,
`try_call`, unknown-receiver method) widen to all six,
never silently capability-free; `spawn` joins `process`
plus the spawned function's set. Declare a ceiling with
a `capabilities` clause after any `effect` clause and
before any `assurance` clause (`capabilities none` or a
comma list), or for a whole file with
`capabilities none;` at the top with
`capabilities partial` as the per-function opt-out;
defaults never leak across imports, methods/externs/
generators are exempt and inferred-only. A declared set
narrower than inferred is a checker error naming the
first missing capability and a witness chain
(`f -> g -> read_file at 3:5`); wider is allowed.
`check --dump-capabilities` lists inferred sets with
governing ceilings byte-identically in both compilers.
Erased at runtime, still enforced in fast mode. `total`
implies the empty set; `never_panics` constrains panics,
not capabilities; a ceiling is a compile-time promise,
not a sandbox (domains only, not files/hosts or
read-vs-write).

Counterexample errors: an assurance `proved` residue
error or a default argument provably violating `requires`
ends with values where the interval prover can construct
them — certain `counterexample: i = 5, len(xs) = 2`
(every atom exact-known, clause false on those values),
labelled `possible counterexample: x = 10 (consistent
with the known facts; the prover cannot rule it out)`
(may not be reachable; do not report it as a failing
call), or `no counterexample found; not proved` (bounded
search, not a proof). Runtime contract/invariant blame
carries the clause atoms' actual values in brackets
(`[i = 5, len(xs) = 3]`): ints/bools/floats in full,
arrays as `len(...)` only, strings truncated to 32 chars
with total length, index-read atoms not shown. Fast mode
strips checks and values together.

```qasida
// expect: hello world
// expect: 10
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

```qasida
// expect: 20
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

File IO. Bind `write_file`'s result; guard `read_file`:

```qasida
// expect: wrote ok
// expect: read: hello from Qasida
// expect: true
fn main() -> int {
    let path: str = "agent_skill_example.txt";
    let ok: bool = write_file(path, "hello from Qasida");
    if ok {
        println("wrote ok");
    } else {
        println("write failed");
    }
    if file_exists(path) {
        let content: str = read_file(path);
        println("read:", content);
    }
    println(file_exists(path));
    return 0;
}
```

Standard input, `parse_int`, `assert` with its required
message, and `read_line` returning `""` at EOF:

```qasida
// stdin: 41
// expect: 42
// expect: true
fn main() -> int {
    let line: str = read_line();
    let n: int = parse_int(line);
    assert(n == 41, "expected 41");
    println(n + 1);
    let eof: str = read_line();
    println(eof == "");
    return 0;
}
```

`fail` ends the program: stderr message, exit code 1.
Safe-mode runtime failures (integer overflow, division by
zero, index out of bounds, unreadable file, broken contract)
abort the same readable way instead of wrapping or crashing:

```qasida
// expect: before
// expect-exit: 1
// expect-stderr-contains: boom
fn main() -> int {
    println("before");
    fail("boom");
    return 0;
}
```

Structured concurrency exists (`spawn` a void function
taking 0 or 1 `int` argument; a `scope` block joins its
tasks at the closing brace). Output order between workers
is not guaranteed, so this is a fragment, not a pinned
example:

```qasida-fragment
scope {
    spawn worker(1);
    spawn worker(2);
}
println("after scope");
```

## Modes

Safe mode is the default: checked integer arithmetic,
bounds-checked indexing, and runtime contract checks,
aborting with a readable message. Fast mode
(`--mode fast`) is an explicit opt-in for hot code already
validated in safe mode: unchecked arithmetic/indexing, and
contract checks are stripped entirely — promises are
trusted, not checked. Effect levels are compile-time only
and unchanged by mode. Never validate in fast mode first.

## Standard library and specs

Stdlib modules live in `forge_lang/stdlib/*.fg` and are
imported by file name: `import "result.fg";`. Before writing
a helper, check whether a module already provides it; before
calling one, read its signature in the source, or load the
callable surface of any module as JSON with
`python3 forge.py signatures <module>` (`--all` for every
module). The contracted surface — signatures, `requires`/`ensures`,
declared/inferred effect levels, declared assurance
levels, and invariant structs,
readable without the bodies — is generated into
`specs/stdlib.md`. Do not hand-edit that file: after
changing any contracted stdlib function or invariant
struct, regenerate with `python3 tools/gen_specs.py`
(`--check` verifies); `tests/test_specs_v1.py` byte-compares
and fails on drift. Functions without contracts are not
listed there; their inferred levels come from
`check --dump-effects` on the module.

## Working in this repo (verified checkpoints)

Land one item at a time to a verified checkpoint; report
numbers only from real runs, never estimated. The bar for a
language/stdlib change:

1. Its own test passes under **both** compilers (hosted
   default and `--python`; scrub `QASIDA_COMPILER` so a
   "hosted" run really uses the hosted driver). The two
   compilers are kept in lockstep — a disagreement is a bug.
2. ASan clean for the changed surface, `fmt` idempotent on
   touched `.fg` files.
3. Corpus and regression sets pass; the full suite passes
   apart from its known-fail set (name the fails you saw,
   rerun flakes, do not silently absorb a new failure).
4. If you changed a contracted stdlib function, regenerate
   `specs/stdlib.md` in the same change.
5. Push selectively: only the files the change owns, parent
   re-verified immediately before pushing, no force. Never
   push a whole local tree over the remote.

Honest status, so you do not overclaim: the Top-500 catalog
stands at HAVE 428/500; contracts, effect levels,
assurance levels, defaults, named arguments, and variadic
parameters are v1,
top-level-only features with the named rejections above;
big32/WASM reject contracted functions (and several other
features) by name; the hosted compiler's stdlib-import
resolution is cwd-relative (warning at the top). When a
feature is missing, say so and name the limit instead of
inventing syntax.
