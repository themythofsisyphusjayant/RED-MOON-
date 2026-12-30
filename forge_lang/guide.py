"""`qasida guide`: the language rules on one screen.

Blood (Anomaly) steal, 26 Dec 2026: Blood ships a `blood guide`
command that prints the language rules on one screen so a human
or an agent can load the whole surface without reading a book.
Qasida already had the long form (`skills/qasida/SKILL.md`,
`docs/TOUR.md`, `docs/BOOK.md`); this is the short form. Every
rule below is stated in SKILL.md and pinned there by runnable
examples; tests/test_blood_steals_v1.py pins that this text
stays one screen and keeps naming the load-bearing rules, so
the guide cannot silently rot into a stub.
"""

GUIDE = """\
Qasida guide -- the rules on one screen (long form: skills/qasida/SKILL.md)

Run/check:  qasida run prog.fg | qasida check prog.fg | qasida fmt prog.fg
            qasida check --error-format json prog.fg   (all errors, E-codes, hints, suggested_edits)
            qasida check --incremental|--apply-fixes prog.fg; qasida daemon (warm JSON-lines checks)
            qasida graph --json prog.fg                (contracts/effects/calls)
            qasida signatures result.fg | qasida explain E201 | qasida lint prog.fg [--json] [--fix] [--allow W005] [--lib] (W001-W006)
            qasida test --selective [--changed P ...]  (skip unchanged passes)
            qasida test prog.fg [--json] [--replay T]  (test_*/prop_*; shrink+cache)
            --python first = Python compiler; default = hosted (self-hosted).

Core:       fn main() -> int { ... return 0; }  Semicolons required.
            No null, no implicit conversion (write `1 as float`).
            Immutable by default: `let` and parameters cannot be
            reassigned; copy into `let mut` to change a value.
            Conditions must be bool; no truthiness. && / || short-circuit.
            int is 64-bit, `/` truncates, `%` is int-only.
            Strings: == compares contents, no `<` (use str_compare),
            s[i] is a 1-char string, strings are immutable.
            println(a, b) space-separates; arrays/structs cannot print.
            No int-to-string builtin: println("n =", 3), not "n=" + 3.
            Empty array literal needs a type: let mut xs: [int] = [];
            push(xs, v) is copy-on-write; xs[i] = v is shared.
            Value builtins are expressions: let ok: bool = write_file(p, t);
            assert(cond, "message") -- message required. fail("msg") exits 1.
            Safe mode (default) checks arithmetic/bounds/contracts;
            --mode fast trusts promises, never validate in fast first.

Perf:       Flag arrays are [bool], not [int]: one byte per flag
            instead of eight (5M sieve = 5 MB, cache-resident).
            let mut seen: [bool] = []; push(seen, true); seen[i] = false;
            `for i in 0..n` is lazy; range(n) materializes [int] 0..n-1
            -- use it to pre-size: let mut xs: [int] = range(n);
            then xs[i] = v in place instead of n push() calls.

Types:      int float bool str [T] structs enums generics fn f<T>(...)
            struct Point { x: int; y: int; }  Point { x: 3, y: 4 }
            impl Point { fn norm2(p: Point) -> int { ... } }
            enum Shape { Circle(int), Dot } + match (cover every variant).
            Absence/errors: Option<T> / Result<T, E>, `expr?` propagates.
            Overloading, extension/operator methods, trait defaults,
            struct embedding exist; exact-match, ambiguity is an error.

Promises:   requires = caller's promise, ensures = callee's promise about
            `result`; effect total|never_panics|unconfined; capabilities
            clock|console|file|machine|net|process; fails { Variant, ... }
            on Result<T, E> (declared set must cover the inferred error
            set); assurance checked|contracted|proved. Clause order pinned:
            requires, ensures, effect, capabilities, fails, assurance.
            Declaring stronger than inferred is an error naming the
            witness. Dump: check --dump-contracts/-effects/-capabilities/
            -assurance; --capability-diff OLD NEW; --untrusted.
Concurrency: scope { spawn worker(arg); } joins tasks at `}` (worker:
            void, 0/1 int arg). Shared state = int handles: atomic_new/
            load/store/fetch_add/cas/free; bounded chan_new/send/recv
            (blocking), try_send/try_recv ([v] or []), close/len/free;
            free after join. Replay: det_gate_begin(seed, parties) +
            det_yield(id)-bracketed chunks + det_gate_end().

Stdlib:     import "result.fg";  ({n} modules in forge_lang/stdlib/)
            Before writing a helper, check `qasida signatures <module>`
            or specs/stdlib.md. Derive: import "srcgen.fg";
            sg_derive_all_text -> Name_to_json/from_json (Result, named
            errors, nested/array), eq/debug, try_from_cli (strict).
            JSON: json.fg json_get_num/int/str/bool (+ *_path) ->
            Result<T, str>, named errors; json_get deprecated.
Limits:     contracts/effects/assurance are top-level-only in v1;
            big32/WASM/CUDA reject some features by name; hosted stdlib
            imports resolve relative to cwd (repo root or --python).
            Missing feature: say so, name the limit, invent no syntax.
"""


def guide_text():
    import os
    stdlib = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "stdlib")
    try:
        n = sum(1 for f in os.listdir(stdlib) if f.endswith(".fg"))
    except OSError:
        n = 0
    return GUIDE.replace("{n}", str(n))
