# DESIGN — Top-500 #107 Overloading by arity and type (6 Dec 2026)

## Status
Draft brief for Jayant's pick, prepared 6 Dec 2026 by the
forge-production-pipeline run. NOT built: which signatures may
share a name, how a call picks one, and how overloads are
mangled in emitted C are semantic decisions — this brief
recommends one shape (all A, below) and names the forks. #104
default arguments, #105 named arguments and #106 variadic
functions have all landed (3, 5 and 6 Dec 2026); #107 is the
next queue head after them (#85 supervisor CSRs needs the SBI
handover first, #94 full SBI call set needs the a6-carrying
ecall builtin). No design word from Jayant exists for #107 as
of this brief. The 6 Dec daily-ten record notes no Top-500
library-feasible GAP item remains — the 66 GAP items are all
language features, compiler work, or blocked.

## The catalog line
107. Overloading by arity and type (Java/C++) — [GAP] One
name, several signatures.

## Ground facts (checked 6 Dec, in the tree as it stands)
- Today one name holds ONE function: `self.funcs` is a
  `dict[str, FuncDef]` and a second definition is a checker
  error, `duplicate function 'X'` (forge_lang/checker.py:1181);
  redefining a builtin is a separate named error (:1183).
  The stdlib documents this: `godef.fg` says "one definition
  per name wins (no overloads)".
- Call resolution today is by name only: `check_call`
  (checker.py:4790) looks the callee up by name (builtins,
  enum variants, `self.funcs[name]`), then arity/type-checks
  that ONE signature. There is no candidate set anywhere.
- Generic instantiation already mangles: `first<T>` called at
  `int` becomes a concrete function named `first_int`
  (`fn.name + "_" + "_".join(mangle_type(binding))`,
  checker.py `instantiate_func`). ANY overload mangling must
  prove it cannot collide with this scheme.
- Methods already mangle differently: `Struct__method`
  (double underscore, forge_lang/traits.py `mangle`).
- The hosted checker carries per-function parallel arrays
  (`func_names` / `func_sigs` / `func_pnames` /
  `func_defaults` / `func_variadic`, examples/selfhost_check.fg
  :86–106, lookup by linear scan at :2147); an overload set
  needs a group table or a mangled-name table there, not a
  longer parallel array.
- Qasida has NO implicit numeric conversions (deliberately
  NOT taking) and no subtyping — so overload resolution never
  needs a "best conversion" ranking. But there ARE existing
  coercions that can make two overloads match one call (see
  F2): int literals adapt to an expected fixed-width type
  (#9), a mutable array coerces to a `readonly` view (#13),
  a value wraps into a union member (#7), `never` coerces to
  any type (#14). Resolution must say what happens when more
  than one overload matches through those.

## F1 — What may overload (A: arity and/or parameter types, exact match only)
- Two functions may share a name when their parameter lists
  differ in arity, or in the TYPE of at least one parameter
  position. Same arity + same parameter types = the existing
  `duplicate function` error, unchanged. The return type is
  NOT part of an overload's identity in v1: `f(x: int) -> int`
  and `f(x: int) -> str` is a duplicate, not an overload
  (the call site cannot disambiguate a return type, and
  Qasida has no return-type-directed call syntax).
- Matching is EXACT on parameter types, after the #104/#105/
  #106 call-shape resolution (defaults filled, named args
  resolved, variadic pack bundled). No ranking, no "closest
  match": if exactly one overload matches exactly, it wins;
  if none matches, the error lists the candidates (see F7);
  if two or more match, it is an ambiguity error (see F2) —
  never a silent pick of the first definition.
- FORK B (arity only, Java-style "same name, different arg
  count", types must still match exactly per position): REJECTED
  as the recommendation — it is F1-A with an artificial
  restriction, and the motivating cases in the stdlib are
  type-differentiated (`add(int, int)` vs `add(float,
  float)`, `print`-style helpers), not just arity. The
  ambiguity machinery is the same either way; restricting to
  arity buys nothing.
- FORK C (subtype/best-match ranking, C++/Java style):
  REJECTED — Qasida has no subtyping to rank over, and
  inventing a ranking (e.g. int beats i64) would be a new
  implicit-conversion rule by another name.

## F2 — Ambiguity (A: any call matching two overloads through a coercion is an error)
- The exact-match rule keeps most calls unambiguous. The
  remaining ambiguity source is the existing coercions: an
  int literal adapts to `int` AND to `i32`/`i64`/`u8`…; a
  `[int]` coerces to `readonly [int]`; a value wraps into a
  union member; a `never` value fits anywhere. If a call
  matches two overloads ONLY because of such a coercion, it
  is a checker error naming both candidates and the
  coercion ("call to 'f' is ambiguous: f(int) -> int and
  f(i32) -> int both match argument 1 (literal 5)").
- The caller disambiguates with an explicit cast or a typed
  let (`let x: i32 = 5; f(x)`), or by naming the overload
  through its argument types — there is NO call-site
  overload-selection syntax in v1 (no `f<int>(…)` call
  spelling; generic call syntax stays as it is).
- FORK B (specificity ranking: prefer the overload needing
  the fewest/least coercions): NOT recommended in v1 — it
  reintroduces a ranking the language deliberately avoids,
  and the ranking would need its own design (is literal→i32
  "closer" than literal→int? no principled answer). Named as
  a v2 fork if real code ever needs it.
- Probe before building: enumerate the coercions in the
  checker (`check_call` + the literal-adaptation sites) and
  confirm the F2 list is complete — a coercion the brief
  missed becomes a silent-pick bug.

## F3 — Interaction with #104 defaults, #105 named args, #106 variadic (A: resolve the call shape first, then match)
- Defaults: `f(a: int)` and `f(a: int, b: int = 0)` BOTH match
  the call `f(1)` after default-filling — that is an
  ambiguity error under F2, not a "more specific wins"
  rule. The builder must NOT special-case it: two overloads
  whose filled arities coincide are ambiguous at every call
  that reaches both. (This is the sharpest edge of the
  feature; the own test pins it.)
- Named args: named resolution runs against EACH candidate's
  parameter names; a call matches an overload only if its
  named args all resolve to that overload's params (unknown
  name = no match for that overload, not a global error).
  A call that matches one overload by name and another by
  position is ambiguous unless exactly one survives.
- Variadic: a variadic overload `f(xs: ...int)` matches any
  call with 0..n int args; a fixed overload `f(a: int)` and
  a variadic `f(xs: ...int)` both match `f(1)` — ambiguity
  error under F2. A call with an array argument does NOT
  match a variadic pack (per #106: passing an array where a
  pack is expected is a named error), so `f([1, 2])` matches
  only the `[int]` overload, if one exists.
- FORK B (defaults/variadic prefer the fixed form): REJECTED
  — same ranking objection as F2-B, and it would make
  `f(1)` silently pick `f(a: int)` over `f(a: int, b: int =
  0)` while `f(1, 2)` picks the other, which reads as
  spooky action. Ambiguity errors are honest; the caller
  adds a cast or a second argument.

## F4 — Generics (A: a generic overload participates like any other; instantiation names must not collide)
- A generic function may be one overload among others:
  `fn first<T>(xs: [T]) -> T` and `fn first(x: int) -> int`
  coexist; a call `first([1, 2])` matches the generic (T
  binds to int) AND the concrete overload — ambiguity error
  under F2 unless the caller disambiguates. No
  "concrete beats generic" ranking in v1 (same objection as
  F2-B).
- PROBE (must settle before building): the mangling scheme.
  Generic instantiation already produces `first_int` for
  `first<T>` at int. If overloads mangle as `f_int`, a
  generic instantiation and an overload of the same name
  collide in emitted C. The builder must pick a scheme that
  cannot collide with either generic instantiation mangling
  (`name_T…`) or method mangling (`Struct__method`) — e.g.
  a distinct overload prefix/marker — and prove it with a
  probe program that defines both a generic overload and a
  same-named concrete overload. If no clean scheme exists,
  generic + concrete same-name overloads are a named v1
  rejection instead.
- Generic-vs-generic overloads (`f<T>(x: T)` vs `f<T>(x:
  [T])`) follow the same exact-match rule after binding;
  a call where T cannot bind for one candidate simply does
  not match that candidate.

## F5 — Scope (A: top-level fn only in v1, mirroring #104/#105/#106)
- Supported: top-level `fn` definitions (generic per F4).
- NOT in v1 (named rejections, same family as #104–#106):
  - methods (impl): overloading `Point__add` needs a
    per-struct overload table on the hosted side and a
    dispatch rule for `p.add(…)`; named v2. (Note: two impl
    blocks defining the same method name on the same struct
    stay the existing duplicate error.)
  - lambdas / nested fns: one binding per name in a block
    (the #77 rule) — a second nested fn of the same name in
    one block stays the duplicate error.
  - extern fns: one C symbol per name; a second extern of
    the same name stays the duplicate error.
  - trait method signatures: one signature per trait method
    name in v1; a trait with two same-name methods is a
    duplicate, not an overload set.
  - fn-type values / indirect calls: a fn type is one
    signature; assigning two overloads to one fn-typed
    variable is a type error (which overload? unanswerable
    without a selection spelling — named v2).
  - builtins: single signatures, never overloaded; a user fn
    sharing a builtin's name stays the existing "cannot be
    redefined" error.
  - enum variant construction: single payload per variant,
    unchanged.
  - `main`: no arguments, no overloads; a second `main`
    stays the duplicate error.

## F6 — Lowering (A: each overload becomes one distinctly-mangled C function; call sites rewrite to the chosen mangled name)
- The checker picks the overload; codegen never chooses.
  Each overload is emitted as its own C function under a
  mangled name derived from its parameter types (scheme per
  the F4 probe); the call site emits a call to exactly that
  mangled name. No C++ overloading, no runtime dispatch, no
  `va_list` in emitted code.
- The mangled name must be stable across compilers: the
  Python and hosted codegen must compute the identical
  mangled name from the same signature (the bootstrap
  byte-identity gate catches any drift).
- fmt: overload definitions format like ordinary fns; call
  sites need no fmt change (they look like ordinary calls).
- big32 / WASM: overloads work wherever plain functions +
  the parameter types work — the own test's backend cases
  pin this (same shape as the #104–#106 backend coverage);
  a backend that rejects a parameter type rejects that
  overload with its existing named error.

## F7 — Checker representation
- Python: `self.funcs` becomes an overload group — a
  `dict[str, list[FuncDef]]` (or a name → group object) —
  and the duplicate check becomes "same name AND same
  parameter-type list". `check_call`'s user-fn path becomes
  candidate filtering: shape-resolve the call (#104/#105/
  #106) against each candidate, keep the exact matches,
  then 0 → "no overload of 'f' matches (int, str);
  candidates: f(int) -> int, f(str, str) -> str", 1 → that
  overload, 2+ → the F2 ambiguity error naming the
  candidates. The chosen overload's identity must reach
  codegen (the resolved mangled name, or the chosen FuncDef
  — the #105/#106 lesson: the hosted checker's check_expr
  returns no node, so codegen re-resolves from the tables;
  the overload choice must be carried in a table the same
  way, e.g. a mangled-name table parallel to func_names).
- Hosted: `collect_defs` gains the overload grouping
  alongside `func_names` / `func_sigs` / `func_defaults` /
  `func_variadic`; the user-fn call path in check_expr does
  the same candidate filtering. The builder must probe
  whether the hosted parser can carry two FuncDefs of one
  name through `collect_defs` without the current
  duplicate-name path firing first.
- Error messages: every overload error names the full
  candidate list with signatures, never just "no matching
  function". The `duplicate function` message stays for the
  same-signature case.

## F8 — Tests (own test tests/test_overload_v1.py)
- OK cases (x2 compilers): two overloads differing by arity
  (`greet()` / `greet(name: str)`); differing by parameter
  type (`add(int, int)` vs `add(float, float)` vs
  `add(str, str)`); three-way overload; overload chosen by
  second-argument type; overloads with struct params;
  overload returning different types used in context;
  generic overload + concrete overload where the call
  matches only one; overloads called from inside another
  fn; demo exact output both compilers + parity.
- Error cases (x2): duplicate same-signature definitions
  (existing message, unchanged); no overload matches (error
  lists candidates); ambiguity via int-literal adaptation
  (`f(int)` vs `f(i32)`, call `f(5)` — pinned per F2);
  ambiguity via defaults (`f(a: int)` vs `f(a: int, b:
  int = 0)`, call `f(1)` — pinned per F3); ambiguity via
  variadic (`f(a: int)` vs `f(xs: ...int)`, call `f(1)` —
  pinned per F3); named arg matching no overload's params;
  overload in a method / lambda / extern / trait (named
  rejections per F5); generic + concrete collision if the
  F4 probe lands on rejection.
- Demos: examples/overload_demo.fg — arithmetic `add`
  overloads + a greeting overload; the demo must show a
  call resolving by type, not just by arity.
- fmt: overloaded definitions survive `fmt` + `fmt --check`
  unchanged.
- Target: ~35 checks, ALL PASS both compilers.

## F9 — Gates (standard slice gates)
Own test ALL PASS both compilers; bootstrap 7/7 byte-identical;
parity 124/124; corpus 99/99; regression 62/62; fuzz sets ALL
PASS; full suite both modes PASS (flake-only per verdict
rules); ASan program-side leak-clean + compiler-side == #106
re-baselined table (612/36, 7440/295, 12300/472, 12398/478),
zero growth; fmt idempotent; bench no regression. Clear
/tmp/qasida_cache/ before every emit gate. Never run two
hosted-binary builds concurrently.

## F10 — Push
Selective push via the git-database API pattern only (never
full-tree push_forge.py). Allowlist: the compiler files touched
(Python + hosted .fg), tests/test_overload_v1.py,
examples/overload_demo.fg, docs/TOP_500_FEATURES.md,
docs/TOP_500_PROGRESS.md, CHANGELOG.md. Binaries ONLY if the
bootstrap rebuild produced a new one and it is 7/7-verified
(#81/#83/#104/#105/#106 precedent: binaries ship in the slice
push). Verify the new ref + raw blob read-back before
reporting. HAVE 428 -> 429/500.

## Open items / v2
- Specificity ranking (F2-B / F3-B) if real code ever needs
  silent disambiguation — needs its own design, not a
  quiet default.
- Overloaded methods (per-struct overload tables) and
  overloaded trait methods.
- Call-site overload selection syntax (`f<int>(…)` or a
  cast-to-fn-type) so a fn-typed variable can hold one
  overload.
- Overloading by return type (needs return-type-directed
  call syntax; conflicts with the v1 identity rule).
- Spread / named-supply of variadic packs interacting with
  overloads (the #106 v2 items, revisited once overloads
  exist).
