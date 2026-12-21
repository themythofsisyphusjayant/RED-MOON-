# Threat model — Qasida

Written 21 Dec 2026, against RED-MOON- main `1e4c66f5`
(file-level effect defaults); assurance levels added the
same day against `6f4672c1` (threat model), capability
effects against `fec3e078` (assurance levels),
counterexample errors against `3cd52e90` (capability
effects). This document
states what
Qasida's safety machinery does and does not guarantee, what
you have to trust for those guarantees to mean anything, and
the known holes, named. It is the honest companion to the
contracts / effect-levels work (contracts `36a1eb53`,
effects `e0584c4b`, specs separation `3bb8ae17`, agent skill
`c78f0a8e`, fast compile `27df13cf`, invariants `541eb73e`,
old/new `48f847d1`, file-level effects `1e4c66f5`, this
document `6f4672c1`, assurance levels `fec3e078`).

Plain version first: **Qasida is a checked-promise language,
not a verified language.** In safe mode (the default) the
promises you write — `requires` / `ensures` contracts,
struct `invariant` clauses, effect levels, assurance
levels, capability ceilings — are enforced:
proved at compile time where a small prover can prove them,
runtime-checked with blame everywhere else. Nothing here is
a proof assistant, there are no dependent types, and the
backend is not verified. If you need a guarantee against
malicious or untrusted code, this is not that tool (see
Non-goals).

## What is guaranteed (safe mode, native backend)

- **Checked arithmetic and indexing.** Integer overflow,
  division/modulo by zero (including the `INT_MIN / -1`
  corner at runtime), and out-of-bounds indexing abort with
  a readable message instead of wrapping or crashing.
  Explicit `wrapping_add` / `wrapping_sub` / `wrapping_mul`
  / `wrapping_neg` builtins are the opt-out, and they never
  fail.
- **Contracts are enforced, with blame.** A `requires`
  clause that is not proved at a call site is checked at
  runtime; failure blames the caller and names the clause
  and the call site. An unproved `ensures` clause is
  checked at return; failure blames the callee. `old(expr)`
  inside `ensures` snapshots a snapshot-safe entry value
  (scalars, and structs/tuples/enums made only of those;
  e.g. `old(len(xs))`). A fault while evaluating a clause
  itself (index out of bounds, division, overflow) reports
  as that contract's failure. Contract failures are not
  caught by `try_call`.
- **Struct invariants are enforced at the boundary.** An
  `invariant` clause inside a struct is checked at
  struct-literal construction, after field assignment, and
  after index assignment through a field, in safe mode,
  with the same blame shape. Whole-value copies need no
  re-check (valid by induction) — subject to the named
  holes below.
- **The prover only elides what it proves.** A small
  difference-constraint prover discharges contract,
  invariant, bounds, and division sites it can prove from
  literals, guards, caller contracts, and invariant facts,
  and elides exactly those checks. Everything unproved
  stays runtime-checked in safe mode. `--dump-contracts`
  lists proved vs runtime sites so the split is auditable,
  not asserted.
- **Effect levels are checked at compile time.** Every
  function has an inferred level on the ladder
  `total < never_panics < unconfined` (`total`: no panic,
  no IO, no spawn/extern/indirect call, terminates;
  `never_panics`: no panic reachable; `unconfined`:
  anything, and the default when a panic source is
  unproved). Inference only widens. Declaring a stronger
  level than inferred — per function, or for a whole file
  with a top-of-file `effect total;` default — is a checker
  error naming the first witness. Levels are erased at
  runtime; they describe safe-mode semantics in both modes.
  Ambient out-of-memory and stack overflow are outside the
  ladder: a `total` function can still die of those.
- **Assurance levels are checked against the evidence.**
  A function (or a whole file, with `assurance <level>;`)
  may declare `checked < contracted < proved`.
  `checked` claims only type-checking plus safe-mode
  runtime checks — every compiling function qualifies, so
  it is a floor, not a promise. `contracted` requires a
  `requires`/`ensures` clause, runtime-checked wherever
  the prover does not discharge it; residue is allowed.
  `proved` additionally requires a governing
  `total`/`never_panics` effect promise, zero runtime
  residue at counted contract sites (at least one counted
  site per clause present — no vacuous proof), and no
  uncounted call shape (`spawn`, `try_call`, bare
  fn-value reference) reaching it in this program. A
  declaration the evidence does not meet is a checker
  error naming the first witness; `--dump-assurance`
  prints each level with its evidence counts. The names
  are Qasida's own, deliberately not SPARK's
  Bronze/Silver/Gold/Platinum: the guarantees are narrower
  and must not borrow SPARK's authority. Levels are
  erased at runtime and still enforced by the checker in
  fast mode.
- **Capability ceilings are checked at compile time.**
  Every function has an inferred capability set over six
  IO domains (`clock`, `console`, `file`, `machine`,
  `net`, `process`), the union over its direct builtins
  and its callees; unknown callee shapes (extern,
  indirect, `try_call`, unknown-receiver method) widen
  to all six, and `spawn` joins `process` plus the
  spawned function's set. Declaring a narrower set than
  inferred — per function, or for a whole file with a
  top-of-file `capabilities <set>;` default — is a
  checker error naming the first missing capability and
  a witness chain to the builtin that exercises it.
  `total` implies the empty set; `never_panics`
  constrains panics, not capabilities. Ceilings are
  erased at runtime and still enforced by the checker in
  fast mode; they describe safe-mode semantics.
- **Counterexample errors show values, honestly labelled.**
  An assurance `proved` residue error or a default
  argument provably violating `requires` carries concrete
  values where the interval prover can construct them: a
  certain `counterexample:` (every atom exact-known at
  the site, clause false on those values), a labelled
  `possible counterexample:` (consistent with every known
  fact, may not be reachable — it is a statement about
  the prover's knowledge, not about the program), or
  `no counterexample found; not proved` from the bounded
  search. Values are never fabricated: a shown assignment
  is evaluated against the clause before printing.
  Runtime contract/invariant blame carries the clause
  atoms' actual values (ints/bools/floats in full, arrays
  as `len(...)` only, strings truncated to 32 chars with
  their length). That is a disclosure surface: blame
  output can contain user data (a string prefix, numbers)
  wherever stderr is logged — treat contract-failure logs
  accordingly. Fast mode strips checks and values.
- **No null, no implicit conversion, immutable by
  default.** If a program type-checks, its types mean what
  they say; absence is `Option` / `Result`, casts are
  explicit, parameters and `let` bindings do not mutate.

## What is NOT guaranteed

- **No proof assistant, no dependent types, no verified
  backend.** Unlike Rattle (the inspiration for the
  contracts work), Qasida does not prove contracts down to
  the executable bytes. The frontend (lexer, parser,
  checker, inference, prover) and the code generators are
  trusted, ordinary, unverified software. A compiler bug
  can silently break any guarantee above; the defence is
  testing (below), not proof.
- **A contract proves only the promise that was written.**
  An unwritten property is unchecked. A wrong clause is
  enforced wrongly. Contracts are v1 and top-level only:
  methods, closures, nested functions, and extern functions
  reject contract/effect clauses by name, so code in those
  shapes carries no written promise (methods are still
  effect-inferred and dumped).
- **`proved` is program-relative, not a property of the
  function text.** It claims that in the program being
  checked, every counted contract site is discharged at
  compile time and no semantic panic is reachable under
  the precondition. Adding a caller that cannot prove the
  `requires`, or a `spawn`/`try_call`/fn-value use, breaks
  the declaration in that program — by design, with a
  witness. It says nothing about callers outside the
  program (a future caller breaking `requires` still meets
  the runtime entry check; elision is per proved site,
  never deletion), nothing about whether the clause is
  the right property, and it does not count invariant
  residue. For that reason no stdlib function declares
  `proved`: a library cannot control its callers'
  evidence. Stdlib adoption is `contracted` only.
- **Fast mode trusts promises.** `--mode fast` is an
  explicit opt-in for hot code already validated in safe
  mode: unchecked arithmetic/indexing, and contract and
  invariant checks are stripped entirely. A broken promise
  in fast mode is undefined behaviour in the C sense, not a
  readable abort. Effect levels are still enforced by the
  checker in fast mode (they are compile-time), but they
  describe safe-mode semantics. Never validate in fast mode
  first.
- **No sandboxing.** A Qasida program runs with the full
  privileges of the process that launched it. File IO,
  sockets/HTTP, environment, and process builtins are
  unconfined unless the program itself refrains; an
  `unconfined` effect level is a description, not a cage.
  Capability ceilings are compile-time declarations
  checked against inference, not runtime enforcement:
  they name IO domains, not which files or hosts, not
  read-vs-write (no split in v1), and ambient runtime
  counters (`alloc_count`, `last_errno`,
  `panicked_tasks`) are outside the set by definition.
  There is no `env` or `random` capability because no
  such builtin exists — but `http_get` reads proxy
  environment variables internally (counted under
  `net`), and FFI/fast mode can do anything the
  declaration did not foresee, which is exactly why an
  unknown callee widens inference to all six. No claim
  that running untrusted Qasida source is safe — the
  compiler itself reads files, runs `cc`, and writes
  binaries.
- **No data-race-freedom claim.** `spawn` / `scope`
  structured concurrency exists (spawn a void function
  taking 0 or 1 `int` argument; `scope` joins at the
  closing brace); output order between workers is not
  guaranteed, index assignment is shared through aliases,
  and no claim is made that concurrent mutation is race
  free. Treat shared mutable state across spawned tasks as
  your problem.
- **Escape hatches are trusted, not checked.** `extern`
  (FFI) functions infer `unconfined`, cannot carry
  contracts, and their results are trusted — including
  struct values, which bypass invariant checks (below).
  Inline asm is freestanding-only; hosted programs reject
  it with a named error. Freestanding builtins
  (`peek32` / `poke32`, CSR access, `ecall`) are raw
  machine access by design. None of these have an
  `unsafe`-block audit story; there is no unsafe marker to
  grep for, because the boundary is the declaration itself.

## Trusted base

Everything below must be correct for the guarantees above
to hold. This is the whole list, as far as we know it:

1. **The Python reference compiler** (`forge_lang/*.py`:
   lexer, parser, checker, inference, contracts/effects
   analysis, C codegen, big32/WASM/CUDA codegen, driver).
   It is the fallback (`--python`) and the parity reference.
2. **The hosted self-hosted compiler** (Qasida sources in
   `examples/selfhost_*.fg`, shipped as the prebuilt
   `bin/qasida-hosted`, byte-identical copy in
   `forge_lang/bin/`). It is the default. The two compilers
   are kept in lockstep: a hosted emit that disagrees with
   the Python emit is a bug, not a difference of opinion.
   Dispatch (`forge_lang/dispatch.py`) routes fast-mode
   emit/run/build and big32/WASM targets to Python, because
   hosted codegen is safe-mode/native only; a missing
   hosted binary warns and falls back to Python.
3. **Bootstrap 7/7 emit identity.** The hosted compiler
   emits byte-identical C to the Python compiler on the
   seven bootstrap sources, re-verified at every slice
   landing named above. What that proves: the two
   implementations agree, byte for byte, on those inputs,
   so a whole class of "hosted silently diverges" bugs is
   excluded there. What it does **not** prove: that either
   compiler is correct. Both can share a bug (they are
   ports of each other), agreement on seven sources is not
   agreement on all programs, and identity of emitted C
   says nothing about whether the C means what the source
   meant.
4. **The C compiler and the emitted C.** Native builds go
   Qasida → C → `cc` (`-std=gnu11 -pthread`, `-lm`, and
   `-lssl -lcrypto` when available; `QASIDA_CC` selects the
   compiler). Safe mode builds `-O2 -march=native`, fast
   mode `-O3 -march=native`; `--portable` omits
   `-march=native`. A `cc` miscompilation, or undefined
   behaviour in emitted C that `cc` exploits, breaks
   everything downstream. The shipped hosted binary itself
   is built `cc -O1` with `_FORTIFY_SOURCE` disabled (the
   fortified wrappers roughly doubled large-file check
   time; see `docs/COMPILE_TIME.md`) — the same effective
   setting as the previous `-O0` binary, so no hardening
   was removed relative to that status quo, but it is a
   deliberate trade worth naming here.
5. **The runtime preamble** (`forge_lang/runtime/native.h`,
   `freestanding.h`): refcounting and copy-on-write array
   growth, checked-arithmetic helpers, bounds checks, and
   `forge_fail`, the single abort path for runtime faults
   and contract blame. A refcount or COW bug here is a
   memory-safety bug in every program. Program-side ASan
   runs are leak-clean on the demo/contract surfaces under
   both compilers; compiler-side ASan coverage is
   incomplete (Known holes).
6. **The Step-6 emitted-C cache** (`/tmp/qasida_cache`,
   hosted compiler). Cache keys carry a version + epoch
   literal (currently `step6h`, bumped on any hosted
   compiler change) plus flags and file fingerprints. A
   stale epoch can serve C emitted by an older compiler;
   the epoch bump rule and stale-cache probes in the slice
   tests are the mitigation, and clearing
   `/tmp/qasida_cache/` after a compiler rebuild is the
   manual backstop. The cache does not cache binaries.
7. **The standard library** (`forge_lang/stdlib/*.fg`,
   imported by file name). Stdlib code is ordinary Qasida:
   it gets exactly the checks its own contracts, invariants,
   and effect levels state, no more. The contracted surface
   is generated into `specs/stdlib.md` by
   `tools/gen_specs.py`; `tests/test_specs_v1.py`
   regenerates and byte-compares, so the published specs
   cannot silently drift from the source. Functions without
   contracts are not listed there and carry no written
   promise.
8. **The push apparatus.** Landings go through a selective
   GitHub-API allowlist push: only the files the change
   owns, parent commit re-verified immediately before
   pushing, `force=False`, fresh-ref re-read and raw-blob
   read-back after. A whole local tree is never pushed over
   the remote. If that process (or the GitHub account
   behind it) is compromised, the repo contents are not
   trustworthy regardless of anything in this document.
9. **Hosted binary portability.** The wheel ships a
   prebuilt hosted compiler for Linux x86_64 only
   (`pyproject.toml`); it is a dynamically linked ELF, so it
   needs a compatible glibc. Nothing in the tree or docs
   records an AVX-512 (or other raised-ISA) requirement for
   that binary, and its recorded build recipe
   (`docs/COMPILE_TIME.md`) passes no `-march` flag — but
   that is absence of evidence, not a portability proof,
   and no portable rebuild is currently published or
   verified. On other platforms the Python compiler is the
   path. Separately, **user programs** built with the
   default flags use `-march=native` in both modes, so a
   binary built on one CPU may not run on an older one;
   ship release binaries with `--portable`.
10. **The other backends are subsets with named
    rejections.** big32 (RISC-V assembly), WASM, and CUDA
    do not silently drop promises: a reachable contracted
    function or invariant struct is a named checker
    rejection on all three. Beyond that, their guarantees
    are weaker than native safe mode — WASM and big32
    integer arithmetic wraps on overflow (documented in
    `forge_lang/codegen_wasm.py` / `codegen_rv.py` and
    `docs/TOUR.md`), WASM traps on division by zero and
    out-of-bounds indexing instead of aborting readably,
    and several language features are rejected by name
    there. Freestanding native builds do runtime-check
    contracts and invariants.

## Known holes (verified current at `1e4c66f5`)

Named honestly; a hole listed here is a hole we know about,
not a hole we have fixed. Where a slice summary is the
source, its commit is cited.

1. **Compiler-side ASan table incomplete.** Program-side
   ASan is leak-clean under both compilers on the checked
   surfaces, but compiler-side ASan runs on the large
   self-hosted sources time out on both binaries and are
   not claimed clean (contracts `36a1eb53`, effects
   `e0584c4b`; later slices did not rerun it, same
   precedent). Memory bugs in the compiler itself, on
   large inputs, are therefore less excluded than memory
   bugs in compiled programs.
2. **Hosted generic gaps.** Pre-existing hosted-compiler
   inference gaps around generics (e.g. a generic
   `println` call with a string/array-literal argument,
   contracts slice `36a1eb53`). The Python compiler is the
   reference; where they disagree, that is a bug, but the
   disagreement surface is real.
3. **Hosted stdlib imports are cwd-relative.** The Python
   compiler finds the stdlib relative to its own package
   from anywhere; the hosted compiler looks for
   `forge_lang/stdlib/` (or `stdlib/`) relative to the
   current directory, so stdlib imports fail outside the
   repo tree. Run from the repo root, or use `--python`
   (agent skill `c78f0a8e`, warning at the top of
   `skills/qasida/SKILL.md`).
4. **Division corner stays runtime-checked.** A
   `requires b != 0` clause alone does not elide the
   division check: `forge_div` is kept for the
   `INT_MIN / -1` overflow corner unless that corner is
   also proved (contracts `36a1eb53`). This is a
   performance limit, not a soundness hole — the runtime
   check still aborts correctly — but "proved" in a dump
   does not mean "check-free" for division.
5. **Invariant holes.** Values returned from extern/FFI
   code are trusted and not invariant-checked. Mutating a
   shared array through a field (`push(a.items, x)`) is
   not checked in v1; the next construction or field
   assignment re-checks. Index-assignment invariant sites
   are always runtime-checked in v1, multi-field invariant
   field-assignment sites mostly stay runtime, and a site
   whose root type the analysis cannot derive still gets a
   codegen runtime check but is not counted in
   `--dump-contracts` (invariants `541eb73e`). Generic
   structs reject invariants by name in v1.
6. **`old()` is snapshot-safe types only.** `old()` of an
   array, string, map/set, function, union, opaque, range,
   generic type parameter, or any struct/tuple/enum
   containing those is a named rejection, because a shallow
   snapshot would alias mutable state and lie (probe
   verified, old/new `48f847d1`). Use `old(len(xs))` /
   `old(xs[i])` / `old(s.field)` shapes instead. Generic
   `old()` is rejected with the rest. The prover seeds only
   `old(p) == p` for scalar parameters; other `old()` terms
   are runtime-checked, not proved.
7. **Methods are exempt from file defaults and cannot
   carry contracts.** File-level effect, assurance and
   capabilities defaults govern top-level non-extern
   functions only;
   methods, externs, closures, and generator functions
   are inferred/undeclared-only (file effects `1e4c66f5`;
   assurance and capability levels follow the same scope).
   A method-heavy
   module under `effect total;`,
   `assurance contracted;` or `capabilities none;`
   therefore has its methods
   described by inference in the dump, not held to the
   file's promise.
8. **`try_call` returning a struct fails C compilation.**
   Pre-existing, verified with a plain struct, with or
   without invariants (invariants `541eb73e`). It fails
   loudly at the `cc` step rather than silently, but it is
   a hole in the surface.
9. **Duplicate function names: hosted falls through to a
   C error.** The Python checker errors cleanly on a
   duplicate definition; the hosted compiler lets it reach
   the C compiler, which reports it in C terms (agent skill
   `c78f0a8e`: one definition per name, no overloading).
   Still true as documented in the skill; not re-probed for
   this document.
10. **Safe-mode arithmetic wraps on WASM and big32.** The
    checked-arithmetic guarantee is a native-backend
    guarantee. WASM and big32 wrap on integer overflow by
    design (see Trusted base, item 10). Contracts and
    invariants are named rejections there rather than
    dropped, but plain arithmetic is not checked.
11. **Suite known-fail set (7).** At the file-effects
    landing (`1e4c66f5`) both suites stood at 234/242 with
    the same 7 known fails and no others:
    `test_checked_casts_v1`, `test_opaques_v1`,
    `test_read_line_v1`, `test_readonly_v1`,
    `test_sizedarrays_v1`, `test_sizedunif_fix`, and
    `test_top500_batch1`. (Spawn-output interleaving flakes
    in `run_tests.py` / `threads_refcount` pass on rerun and
    are not in the set.) A green claim for Qasida means
    "green apart from these seven, named" until they are
    fixed or removed.
12. **Documentation staleness is a real failure mode.**
    Two instances were fixed alongside this document,
    both probe-verified in the agent-skill slice
    (`c78f0a8e`): `SPEC_V2.md` said arrays are "shared by
    reference" without the copy-on-write push semantics
    (aliases and callers do not see `push` growth; index
    assignment is shared), and `docs/TOUR.md` said there is
    no `continue` (there is). Assume other prose can lag
    the compiler the same way; the skill's examples are
    machine-checked, most prose is not.

## Environment assumptions

- **Platform.** Linux x86_64 is the verified platform.
  Windows cross-compiles via MinGW-w64 but the resulting
  binaries have not been run-verified; macOS is not
  verified (no machine/SDK; OpenSSL is the known blocker).
  See `docs/PLATFORMS.md` — nothing there claims a binary
  that was not built.
- **A C compiler must exist.** Native `run` / `build`
  shell out to `cc` (or `QASIDA_CC`). No `cc`, no native
  binary; `check` and the WASM/big32 emitters do not need
  one. OpenSSL headers/libraries are optional: without
  them, HTTPS compiles to a stub that fails at runtime
  with a clear message.
- **Python 3.10+** for the reference compiler and the
  launcher, per `pyproject.toml`.
- **The filesystem and network are as trustworthy as the
  process.** Imports are files; the cache lives in
  `/tmp/qasida_cache`; programs can read and write whatever
  the invoking user can. Nothing here defends against a
  hostile local environment, a tampered stdlib, or a
  tampered cache directory.
- **Resource limits are the OS's.** No claim is made about
  stack depth, allocation failure beyond a readable OOM
  abort, or compile-time resource use on adversarial
  source. Large files are the known compile-time weak spot
  (`docs/COMPILE_TIME.md`).

## How to verify claims yourself

- `python3 forge.py check --dump-contracts prog.fg` —
  proved vs runtime contract/invariant sites.
- `python3 forge.py check --dump-effects prog.fg` — every
  function's inferred level and governing source
  (`declared` / `file-default` / `opt-out` / `inferred`).
- `python3 forge.py check --dump-assurance prog.fg` — every
  function's declared assurance level and source, with
  the contract-site counts and inferred effect level the
  claim stands on.
- `python3 forge.py check --dump-capabilities prog.fg` —
  every function's inferred capability set and governing
  ceiling (`declared` / `file-default` / `opt-out` /
  `inferred`).
- `python3 forge.py --python check prog.fg` — the same
  check through the reference compiler; dumps are
  byte-identical between compilers, and a disagreement is
  a bug worth reporting.
- `python3 tools/gen_specs.py --check` and
  `tests/test_specs_v1.py` — the published stdlib specs
  match the source, byte for byte.
- The slice tests name their surfaces:
  `tests/test_contracts_v1.py`, `test_effects_v1.py`,
  `test_invariants_v1.py`, `test_oldnew_v1.py`,
  `test_file_effects_v1.py`, `test_assurance_v1.py`,
  `test_capabilities_v1.py`,
  `test_agent_skill_v1.py`
  (extracts and runs every skill example under both
  compilers). Each landed green under both compilers at
  its commit, cited at the top of this document.
- Bootstrap: the hosted compiler's emits on the seven
  bootstrap sources are byte-identical to the Python
  compiler's, re-verified per landing. Corpus 99/99,
  regression 62/62, fuzz 96/96 at the batch-2 landings.
- Compile-time numbers: `tools/bench_compile.py`, baseline
  and methodology in `docs/COMPILE_TIME.md`. Targets there
  are labelled targets; do not quote them as results.
- Report a hole the way the slices do: smallest program,
  both compilers (`forge.py` and `forge.py --python`),
  safe mode first, exact output. A disagreement between
  the two compilers, a proved site that fails at runtime,
  or a runtime check that should have fired and did not,
  are the highest-value reports.

## Non-goals

- **Not for verifying untrusted or malicious code.** No
  sandbox, no capability confinement, no proof assistant,
  no verified backend. Do not run Qasida source you do not
  trust, and do not accept a contract as evidence about
  code you have not read.
- **Not security audited.** No external audit, no CVE
  process, no hardening claim. The hosted binary's
  fortify-off build and `-march=native` defaults are
  documented above precisely because they are trades, not
  oversights — but they are trades a security review would
  flag.
- **Not a Rust/Go replacement, kernel language, browser
  language, or ML-ecosystem rival** (README). The Top-500
  catalog stands at HAVE 428/500; contracts, effect
  levels and assurance levels are positioning and safety
  work, not catalog
  items, and this document does not move that count.
- **Not finished.** v1 limits above (top-level-only
  clauses, snapshot-safe `old()`, method exemption, the
  seven known suite fails) are the current shape, stated
  so they can be argued with, not discovered.

If a claim in this document and the compiler disagree, the
compiler's behaviour is the fact and this document is the
bug — file it that way.
