#!/usr/bin/env python3
"""Counterexample errors v1.

Static: when a clause is not proved where proof is required
(assurance `proved` residue) or is provably false as written
(default argument vs requires), the error shows concrete
values where the interval prover can construct them —
certain (`counterexample: i = 5, len(xs) = 2`, every atom
exact-known and the clause false on those values), possible
(`possible counterexample: ... (consistent with the known
facts; the prover cannot rule it out)`, values consistent
with every known fact but not exact-known, may not be
reachable), or the honest `no counterexample found; not
proved`. Values are never fabricated: every shown
assignment is re-evaluated against the clause in this test.

Runtime: contract/invariant blame carries the clause atoms'
actual values — ints/bools/floats in full, arrays as
len(...) only (never dumped), strings as the first 32
chars with "..." and the total length when longer. Fast
mode strips checks and values together.

Both compilers must agree byte-identically on messages and
emitted C. Exits 0 only if every check passes.
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]
FAILURES = []

# (label, program, exact stderr, clause lambda over shown
# values or None) — static checker errors.
STATIC_CASES = [
    ("assurance residue, certain counterexample",
     ("fn at(xs: [int], i: int) -> int\n"
     "    requires i >= 0 && i < len(xs)\n"
     "    effect total\n    assurance proved\n"
     "{\n    return xs[i];\n}\nfn main() -> int {\n"
     "    let xs: [int] = [1, 2];\n    println(at(xs, 5));\n"
     "    return 0;\n}\n"),
     ("qasida: error: 1:1: function 'at' declares assurance "
     "proved but 1 requires call site is runtime-checked "
     "(witness: requires PROVED at 0 call sites, RUNTIME at "
     "1); counterexample: i = 5, len(xs) = 2\n"),
     lambda v: v["i"] >= 0 and v["i"] < v["len(xs)"]),
    ("assurance residue, possible counterexample",
     ("fn f(x: int) -> int\n    ensures result >= 0\n"
     "    assurance proved\n{\n    return x;\n}\n"
     "fn main() -> int { println(f(1)); return 0; }\n"),
     ("qasida: error: 1:1: function 'f' declares assurance "
     "proved but 1 ensures return site is runtime-checked "
     "(witness: ensures PROVED at 0 return sites, RUNTIME "
     "at 1); possible counterexample: result = -1 "
     "(consistent with the known facts; the prover cannot "
     "rule it out)\n"),
     lambda v: v["result"] >= 0),
    ("possible counterexample respects guard facts",
     ("fn f(x: int) -> int\n"
     "    requires x > 0 && x < 10\n"
     "    effect total\n    assurance proved\n"
     "{\n    return x;\n}\n"
     "fn g(y: int) -> int {\n"
     "    if y > 3 {\n        return f(y);\n    }\n"
     "    return 0;\n}\n"
     "fn main() -> int { println(g(5)); return 0; }\n"),
     ("qasida: error: 1:1: function 'f' declares assurance "
     "proved but 1 requires call site is runtime-checked "
     "(witness: requires PROVED at 0 call sites, RUNTIME at "
     "1); possible counterexample: x = 10 (consistent with "
     "the known facts; the prover cannot rule it out)\n"),
     lambda v: v["x"] > 0 and v["x"] < 10),
    ("assurance residue, no counterexample found",
     ("fn f(x: int) -> int\n"
     "    ensures result * result >= 0\n"
     "    assurance proved\n{\n    return x;\n}\n"
     "fn main() -> int { println(f(1)); return 0; }\n"),
     ("qasida: error: 1:1: function 'f' declares assurance "
     "proved but 1 ensures return site is runtime-checked "
     "(witness: ensures PROVED at 0 return sites, RUNTIME "
     "at 1); no counterexample found; not proved\n"),
     None),
    ("float clause, no counterexample found",
     ("fn f(x: float) -> float\n"
     "    ensures result >= 0.0\n"
     "    assurance proved\n{\n    return x;\n}\n"
     "fn main() -> int { println(f(1.5)); return 0; }\n"),
     ("qasida: error: 1:1: function 'f' declares assurance "
     "proved but 1 ensures return site is runtime-checked "
     "(witness: ensures PROVED at 0 return sites, RUNTIME "
     "at 1); no counterexample found; not proved\n"),
     None),
    ("default argument, certain counterexample",
     ("fn f(x: int = -1) -> int\n    requires x > 0\n"
     "{\n    return x;\n}\nfn main() -> int { return f(); }\n"),
     ("qasida: error: 1:1: default argument violates "
     "requires of 'f' (x > 0); counterexample: x = -1\n"),
     lambda v: v["x"] > 0),
    ("default argument, bool counterexample",
     ("fn f(b: bool = false) -> int\n    requires b\n"
     "{\n    return 1;\n}\nfn main() -> int { return f(); }\n"),
     ("qasida: error: 1:1: default argument violates "
     "requires of 'f' (b); counterexample: b = false\n"),
     lambda v: v["b"]),
]

# (label, program, exact stderr) — runtime blame, safe mode.
RUNTIME_CASES = [
    ("requires blame values",
     ("fn at(xs: [int], i: int) -> int\n"
     "    requires i >= 0 && i < len(xs)\n"
     "{\n    return xs[i];\n}\nfn main() -> int {\n"
     "    let xs: [int] = [10, 20, 30];\n"
     "    println(at(xs, 5));\n    return 0;\n}\n"),
     ("qasida: runtime error: contract failed: caller broke "
     "requires of at (i >= 0 && i < len(xs)) at prog.fg:8 "
     "[i = 5, len(xs) = 3]\n")),
    ("ensures blame values",
     ("fn bad(x: int) -> int\n    ensures result > x\n"
     "{\n    return x;\n}\nfn main() -> int {\n"
     "    println(bad(1));\n    return 0;\n}\n"),
     ("qasida: runtime error: contract failed: bad broke "
     "its ensures (result > x) [result = 1, x = 1]\n")),
    ("old() blame values",
     ("fn f(x: int) -> int\n"
     "    ensures result == old(x) + 1\n"
     "{\n    return x;\n}\nfn main() -> int {\n"
     "    println(f(3));\n    return 0;\n}\n"),
     ("qasida: runtime error: contract failed: f broke its "
     "ensures (result == old(x) + 1) "
     "[result = 3, old(x) = 3]\n")),
    ("invariant blame values (field assignment)",
     ("struct Account {\n    balance: int;\n    cap: int;\n"
     "    invariant balance >= 0 && balance <= cap;\n}\n"
     "fn main() -> int {\n"
     "    let mut a: Account = Account { balance: 50, "
     "cap: 100 };\n    a.balance = 0 - 5;\n"
     "    println(a.balance);\n    return 0;\n}\n"),
     ("qasida: runtime error: contract failed: invariant "
     "of Account broken (balance >= 0 && balance <= cap) "
     "at prog.fg:8 [balance = -5, cap = 100]\n")),
    ("invariant blame values (construction)",
     ("struct Account {\n    balance: int;\n    cap: int;\n"
     "    invariant balance >= 0 && balance <= cap;\n}\n"
     "fn main() -> int {\n"
     "    let a: Account = Account { balance: 0 - 1, "
     "cap: 100 };\n    println(a.balance);\n"
     "    return 0;\n}\n"),
     ("qasida: runtime error: contract failed: invariant "
     "of Account broken (balance >= 0 && balance <= cap) "
     "at prog.fg:7 [balance = -1, cap = 100]\n")),
    ("string truncation (32 chars + length)",
     ("fn f(s: str) -> int\n    requires s == \"ok\"\n"
     "{\n    return len(s);\n}\nfn main() -> int {\n"
     "    println(f(\"abcdefghijklmnopqrstuvwxyz0123456789"
     "ABCDEFGHIJ\"));\n    return 0;\n}\n"),
     ("qasida: runtime error: contract failed: caller broke "
     "requires of f (s == \"ok\") at prog.fg:7 "
     "[s = \"abcdefghijklmnopqrstuvwxyz012345...\" "
     "(len 46)]\n")),
    ("array shown as length only",
     ("fn f(xs: [int]) -> int\n    requires len(xs) > 10\n"
     "{\n    return xs[0];\n}\nfn main() -> int {\n"
     "    println(f([111, 222, 333]));\n    return 0;\n}\n"),
     ("qasida: runtime error: contract failed: caller broke "
     "requires of f (len(xs) > 10) at prog.fg:7 "
     "[len(xs) = 3]\n")),
    ("bool and float blame values",
     ("fn f(s: str, b: bool, x: float) -> int\n"
     "    requires len(s) < 4 && b && x > 2.5\n"
     "{\n    return len(s);\n}\nfn main() -> int {\n"
     "    println(f(\"hello\", false, 1.5));\n"
     "    return 0;\n}\n"),
     ("qasida: runtime error: contract failed: caller broke "
     "requires of f (len(s) < 4 && b && x > 2.5) at "
     "prog.fg:7 [len(s) = 5, b = false, x = 1.5]\n")),
    ("clause fault reports values, index atom not shown",
     ("fn f(xs: [int], i: int) -> int\n"
     "    requires xs[i] > 0\n"
     "{\n    return xs[0];\n}\nfn main() -> int {\n"
     "    let xs: [int] = [10];\n"
     "    println(f(xs, 5));\n    return 0;\n}\n"),
     ("qasida: runtime error: contract failed: caller broke "
     "requires of f (xs[i] > 0) at prog.fg:8 [i = 5]\n")),
]

FAST_PROG = ("fn f(x: int) -> int\n    requires x > 0\n"
             "{\n    return x;\n}\nfn main() -> int {\n"
             "    println(f(0 - 1));\n    return 0;\n}\n")
FAST_SAFE_ERR = ("qasida: runtime error: contract failed: "
                 "caller broke requires of f (x > 0) at "
                 "prog.fg:7 [x = -1]\n")

DEMO_EXPECTED = "20\n"


def run(args, cwd, timeout=180):
    env = dict(os.environ)
    env.pop("QASIDA_COMPILER", None)
    return subprocess.run(args, cwd=cwd, capture_output=True,
                          text=True, env=env, timeout=timeout, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        FAILURES.append(name)
    return ok


def write_prog(d, prog, name="prog.fg"):
    path = os.path.join(d, name)
    with open(path, "w") as f:
        f.write(prog)
    return path


def shown_values(stderr):
    """Parse `counterexample: a = 1, len(xs) = 2` values."""
    m = re.search(r"(?:possible )?counterexample: (.+?)(?: "
                  r"\(consistent|\n)", stderr)
    if not m:
        return None
    out = {}
    for part in m.group(1).split(", "):
        label, _, raw = part.partition(" = ")
        if raw == "true":
            out[label] = True
        elif raw == "false":
            out[label] = False
        else:
            out[label] = int(raw)
    return out


def main():
    td = tempfile.mkdtemp(prefix="counterexamples-v1-")
    demo = os.path.join(ROOT, "examples",
                        "counterexample_demo.fg")

    print("demo program (both compilers)")
    emits = {}
    for mode, prefix in (("hosted", []),
                         ("python", ["--python"])):
        r = run(FORGE + prefix + ["run", demo], ROOT)
        check(f"demo run output ({mode})",
              r.returncode == 0 and r.stdout == DEMO_EXPECTED,
              f"rc={r.returncode} out={r.stdout[:80]!r} "
              f"err={r.stderr.strip()[:160]!r}")
        r = run(FORGE + prefix + ["emit", demo], ROOT)
        check(f"demo emit ok ({mode})", r.returncode == 0,
              f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
        emits[mode] = r.stdout if r.returncode == 0 else ""
    check("demo emit byte-identical hosted vs python",
          bool(emits["hosted"])
          and emits["hosted"] == emits["python"])

    print("static counterexamples (both compilers, exact message)")
    for label, prog, expected, clause in STATIC_CASES:
        path = write_prog(td, prog)
        # Plain check renders rich diagnostics (30 Dec 2026):
        # the exact message text is pinned inside the friendly
        # format (code headline, location, snippet, caret,
        # hint, explain pointer), byte-identical across the
        # default hosted dispatch and the Python path. The
        # one-line form stays available via
        # QASIDA_RICH_DIAGNOSTICS=0 (test_plain_check_rich_v1).
        message = expected.removeprefix("qasida: error: 1:1: ").strip()
        errs = {}
        for mode, prefix in (("hosted", []),
                             ("python", ["--python"])):
            r = run(FORGE + prefix + ["check", path], ROOT)
            errs[mode] = r.stderr
            check(f"{label} ({mode})",
                  r.returncode != 0
                  and message in r.stderr
                  and r.stderr.startswith("error[E")
                  and f"--> {path}:1:1" in r.stderr
                  and "^" in r.stderr and "hint:" in r.stderr
                  and "for details" in r.stderr,
                  f"rc={r.returncode} err={r.stderr[:240]!r}")
        check(f"{label} byte-identical",
              errs["hosted"] == errs["python"])
        if clause is not None:
            values = shown_values(expected)
            check(f"{label}: shown values violate the clause",
                  values is not None and not clause(values),
                  f"values={values}")

    print("runtime blame values (both compilers, exact)")
    for label, prog, expected in RUNTIME_CASES:
        path = write_prog(td, prog)
        errs = {}
        for mode, prefix in (("hosted", []),
                             ("python", ["--python"])):
            r = run(FORGE + prefix + ["run", path], ROOT)
            errs[mode] = r.stderr
            check(f"{label} ({mode})",
                  r.returncode != 0 and r.stderr == expected,
                  f"rc={r.returncode} err={r.stderr[:240]!r}")
        check(f"{label} byte-identical",
              errs["hosted"] == errs["python"] == expected)

    print("emitted C byte-identical for a blame program")
    path = write_prog(td, RUNTIME_CASES[0][1])
    emits = {}
    for mode, prefix in (("hosted", []),
                         ("python", ["--python"])):
        r = run(FORGE + prefix + ["emit", path], ROOT)
        emits[mode] = r.stdout if r.returncode == 0 else ""
        check(f"blame emit ok ({mode})", r.returncode == 0,
              f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
    check("blame emit byte-identical hosted vs python",
          bool(emits["hosted"])
          and emits["hosted"] == emits["python"]
          and "forge_blame_int" in emits["hosted"])

    print("fast mode strips checks and values")
    path = write_prog(td, FAST_PROG)
    for mode, prefix in (("hosted", []),
                         ("python", ["--python"])):
        r = run(FORGE + prefix + ["run", path], ROOT)
        check(f"safe mode blame ({mode})",
              r.returncode != 0 and r.stderr == FAST_SAFE_ERR,
              f"rc={r.returncode} err={r.stderr[:200]!r}")
        r = run(FORGE + prefix + ["run", "--mode", "fast",
                                  path], ROOT)
        check(f"fast mode no check ({mode})",
              r.returncode == 0 and r.stdout == "-1\n",
              f"rc={r.returncode} out={r.stdout[:80]!r} "
              f"err={r.stderr.strip()[:120]!r}")

    if FAILURES:
        print(f"FAIL: {len(FAILURES)} check(s): {FAILURES}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
