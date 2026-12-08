# DESIGN — Top-500 #106 Variadic functions (5 Dec 2026)

> **Outcome (added 8 Dec 2026):** LANDED 6 Dec 2026 on Jayant's all-A
> pick — Go-style typed trailing `...T`, exactly one variadic
> parameter, must be last, callee sees `[T]`; generic variadic works
> in v1. Commits 86c9d21b + dfc14067. Own test 37/37 on both
> compilers, bootstrap 7/7 x2. The brief below is preserved as
> written on 5 Dec, before the pick.

## Status
Draft brief for Jayant's pick, prepared 5 Dec 2026 by the
forge-production-pipeline run. NOT built: the call-site shape, the
type model for the variadic pack, and the lowering are semantic
decisions — this brief recommends one shape (all A, below) and
names the forks. #104 default arguments and #105 named arguments
landed (3 Dec and 5 Dec 2026); #106 is the next queue head after
them. No design word from Jayant exists for #106 as of this brief.

## The catalog line
106. Variadic functions (C/Go) — [GAP] printf-style variable
arguments. The motivation is printf-style calls; the slice is the
language mechanism. There is no `printf` / `format` builtin in
Qasida today (checked 5 Dec: no such builtin in forge_lang/
checker.py), so a real formatting builtin is separate work, NOT
part of #106 — v1 proves the mechanism with Qasida-level demos
(see F8).

## F1 — Syntax (A: trailing `...T`, Go-style, typed)
```qasida
fn sum(nums: ...int) -> int { ... }
sum()            // nums = []
sum(1)           // nums = [1]
sum(1, 2, 3)     // nums = [1, 2, 3]

fn log(level: str, parts: ...str) -> int { ... }
log("info", "boot", "ok")
```
- Exactly ONE variadic parameter per function, and it MUST be the
  last parameter. A second `...` param, or a `...` param that is
  not last, is a checker error: "variadic parameter must be the
  last parameter" / "only one variadic parameter is allowed".
- The `...T` spelling is a parameter-type suffix: `...` followed
  by a type. No new keyword, no new token (`...` does not occur
  anywhere in Qasida syntax today — verified by grep over
  forge_lang/*.py, 5 Dec — so claiming it breaks nothing that
  parses now).
- FORK B (C-style, untyped `...`): `fn printf(fmt: str, ...)` with
  untyped trailing args read via va_list. REJECTED as the
  recommendation: untyped args need runtime type tags to be safe,
  which is dynamic typing by another name — and dynamic typing is
  on the deliberately-NOT-taking list. If Jayant ever wants true
  C-style varargs, that is a separate slice with its own safety
  argument, not a v1 fork of this one.
- FORK C (`args: [T]` sugar only, no new syntax): callers pass an
  explicit array literal. REJECTED: that already works today
  (`sum([1, 2, 3])` with a `[int]` param), so it adds nothing —
  #106's value is the call-site sugar + the callee-side array
  view.

## F2 — Type model (A: inside the body the variadic parameter IS a `[T]` array)
- The callee sees the variadic parameter as an ordinary `[T]`
  array: `len(nums)`, indexing, iteration, `push` all work
  exactly as on any array parameter. No new value kind, no new
  runtime representation.
- The caller passes 0..n values of type `T`, each type-checked
  against `T` individually. An argument of the wrong element
  type is a checker error naming the position ("argument 3 of
  'sum' has type str, expected int").
- A heterogeneous printf is NOT expressible with typed `...T`
  in v1: `log("info", "boot", 42)` does not type-check if the
  pack is `...str`. The printf-style demo therefore formats
  values to strings at the call site (see F8). A future
  `...any`-style tagged pack would need a sum type for the pack
  — named here as a v2 fork, not built in v1.
- Generic variadic fns (`fn first<T>(xs: ...T) -> T`) are a
  PROBE, not an assumption: T must bind from the extra args (or
  from the empty case, where there is nothing to bind from —
  `first()` with no args has no T, so it must be a checker
  error naming the unbound type parameter). The builder probes
  this before promising it; if it does not fall out of the
  existing generic machinery, generic variadic is a named v1
  rejection ("generic variadic functions are not supported
  in v1").

## F3 — Call-site shape (A: values passed individually, no spread in v1)
- Extra arguments are written as ordinary comma-separated values
  after the fixed params. No marker at the call site: the call
  looks exactly like a call with more positional arguments.
- Spread (`sum(xs...)` to unpack an existing array) is NOT in v1
  — a named v2 item. Passing an array where a pack is expected
  is a type error in v1 (the array is one `[T]` value, not T
  values); the error names this ("cannot pass an array as a
  variadic pack in v1 — pass the elements, or use a [T]
  parameter").
- Interaction with #105 named arguments: a variadic parameter
  may NOT be supplied by name in v1 (checker error: "cannot
  supply variadic parameter 'nums' by name in v1"). Named args
  for the FIXED params of a variadic fn work as in #105 — but a
  positional arg (including a variadic element) after a named
  arg is still the #105 error, so variadic elements must come
  before any named arg in the call.

## F4 — Interaction with #104 defaults (A: variadic is last, defaults fill from the left)
- A defaulted parameter may appear before the variadic param:
  `fn f(a: int = 1, rest: ...int)`. Calls resolve left to
  right: fixed params take positional values first (defaults
  fill any fixed param with no value, as in #104), and the
  remaining values form the pack. `f()` → a=1, rest=[].
  `f(2, 3, 4)` → a=2, rest=[3, 4]. `f(2)` → a=2, rest=[].
- A variadic parameter itself may NOT have a default (checker
  error: "variadic parameter 'nums' cannot have a default
  argument" — it is already optional by being empty).
- Non-trailing-defaults rule (#104) is unchanged: a defaulted
  fixed param before a non-defaulted fixed param is still the
  #104 error; the variadic param does not change that rule.
- Arity errors keep the #104 message family: a call with fewer
  values than the REQUIRED fixed params reports "takes at
  least R argument(s), got K" (R = required fixed params; there
  is no upper bound once a pack exists).

## F5 — Lowering (A: source-level sugar over an array literal; NO C `...` in emitted code)
- The checker resolves a variadic call to full positional arity
  before emission: the pack becomes ONE array-literal argument
  of type `[T]` (empty literal for zero extra args), and the
  emitted C function takes a plain `[T]` array parameter — the
  same array-parameter type the compilers already pass today.
  Named-ness and pack-ness exist only in the source and in the
  checker; the emitted C never sees `...`, and no C `va_list`
  is ever generated. This is the #104/#105 "fill before
  emission" shape, extended by one step.
- Probe before building: HOW does the resolved pack reach
  codegen? #105 established Option B — the hosted checker's
  check_expr returns no node, so the checker cannot stamp an
  order on the Call node; codegen re-resolves from `func_params`
  + `func_defaults` at emission. Variadic needs the same path
  plus one new fact: which parameter (if any) is variadic and
  its element type. The hosted checker will need a new table
  entry alongside `func_pnames` / `func_sigs` / `func_defaults`
  (e.g. a variadic marker per function), and the Python checker
  needs the same on the FuncDef. The builder must probe whether
  the hosted parser can encode `...T` in the param list (a new
  Node kind or a flag on the existing param encoding) before
  writing codegen.
- big32 / WASM / CUDA: the lowering is an array literal at the
  call site, so variadic calls work wherever array literals +
  array parameters work — the own test's backend cases pin
  this (same shape as the #104/#105 backend coverage).

## F6 — Scope (A: top-level fn only in v1, mirroring #104/#105)
- Supported: top-level `fn` definitions (generic per the F2
  probe).
- NOT in v1 (named rejections, same family as #104/#105):
  - lambdas / nested fns: "variadic parameters are not
    supported in lambdas in v1".
  - methods (impl): "variadic parameters are not supported in
    methods in v1".
  - extern fns: rejected (an extern C varargs signature would
    be the FORK B unsafety; not in v1).
  - trait method signatures: rejected.
  - fn-type values / indirect calls: a fn type carries no
    variadic marker in v1, so calling one with extra args is
    an arity error, not a pack.
  - builtins: no declared variadic parameter in the checker —
    a builtin never takes a pack in v1.
  - enum variant construction: single payload — unchanged.
  - `try_call` callees: unchanged — try_call's v1 arity 0-or-1
    rule stands.

## F7 — Checker representation
- Python: `check_call`'s user-fn path gains the pack step after
  the #105 resolution: split args into fixed positional +
  named + pack elements; resolve names against `fn.params`
  (#105); the remaining positional values after the fixed
  params are type-checked against the pack element type and
  bundled into the resolved arg list as one array literal.
  Def-time work: the parser records the variadic marker on the
  FuncDef (and the checker validates "last + only one" at
  definition time, so the error points at the definition, not
  at a call).
- Hosted: `collect_defs` gains the variadic marker alongside
  `func_pnames` / `func_sigs` / `func_defaults`; the user-fn
  call path in check_expr reads it for the pack step. The
  resolved pack must reach codegen — see the F5 probe.

## F8 — Tests (own test tests/test_variadic_v1.py)
- OK cases (x2 compilers): zero extra args (`sum()` → 0);
  one / many extra args; pack visible as an array in the body
  (len, index, iterate, push); fixed params + pack mixed
  (`log("info", "boot", "ok")`); pack of strings; pack of a
  struct type; variadic fn called from inside another fn;
  defaults + variadic (`f()` / `f(2, 3, 4)` per F4); named
  args for fixed params of a variadic fn (before any pack
  element); demo exact output both compilers + parity.
- Error cases (x2): wrong element type (position named);
  too few fixed args ("at least R"); variadic param not last;
  two variadic params; default on a variadic param; named
  supply of the variadic param; positional after named with a
  pack present; array passed as the pack; variadic in a
  lambda / method / extern (named rejections); generic
  variadic with no args (unbound T) — or the named rejection
  if the F2 probe fails.
- Demos: examples/variadic_demo.fg — `sum` + a printf-style
  `log(level, parts: ...str)` that joins the parts; the
  printf-style case is caller-formatted strings, per F2.
- fmt: a `...T` parameter survives `fmt` + `fmt --check`
  unchanged (call sites need no fmt change — they look like
  ordinary multi-arg calls).
- Target: ~35 checks, ALL PASS both compilers.

## F9 — Gates (standard slice gates)
Own test ALL PASS both compilers; bootstrap 7/7 byte-identical;
parity 124/124; corpus 99/99; regression 62/62; fuzz sets ALL
PASS; full suite both modes PASS (flake-only per verdict rules);
ASan program-side leak-clean + compiler-side == #105 table
(612/36, 7412/294, 12244/470, 12342/476), zero growth; fmt
idempotent; bench no regression. Clear /tmp/qasida_cache/ before
every emit gate. Never run two hosted-binary builds concurrently.

## F10 — Push
Selective push via the git-database API pattern only (never
full-tree push_forge.py). Allowlist: the compiler files touched
(Python + hosted .fg), tests/test_variadic_v1.py,
examples/variadic_demo.fg, docs/TOP_500_FEATURES.md,
docs/TOP_500_PROGRESS.md, CHANGELOG.md. Binaries ONLY if the
bootstrap rebuild produced a new one and it is 7/7-verified
(#81/#83/#104/#105 precedent: binaries ship in the slice push).
Verify the new ref + raw blob read-back before reporting.
HAVE 427 -> 428/500.

## Open items / v2
- Spread (`f(xs...)`) to unpack an existing array into a pack.
- Named supply of the variadic parameter (`f(nums: 1, 2)` — needs
  a call-site spelling decision).
- Generic variadic, if the F2 probe fails in v1.
- A real `printf`-style formatting builtin on top of the
  mechanism (needs a format-string mini-language + a decision
  on how non-string values are formatted — separate slice).
- Heterogeneous packs (`...any`-style tagged pack) — needs a sum
  type for the pack; conflicts with the no-dynamic-typing
  direction unless done as an explicit tagged union.
- Variadic methods / lambdas / extern C varargs (FORK B safety
  argument required first).
