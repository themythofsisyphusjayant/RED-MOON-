#!/usr/bin/env python3
"""Library-track day 22 Dec 2026 — own test.

Covers the verifiable behaviour of the day's 10 items:
 1. Atomic print (single printf) — see test_atomic_print_v1.py;
    here: multi-type println output is byte-exact both compilers.
 2. tuple_c_name single definition — tuple program runs; the
    name is imported once in codegen.py (no shadowing re-import).
 3. loopproof swallowed-exception audit — a proof scan that
    records elisions then raises must roll ALL of them back
    (proof failure => runtime checks stay), at both the
    _scan_guarded level and the analyze_program() per-function level;
    QASIDA_STRICT_PROOFS=1 re-raises.
 4-7,10. subprocess check=False / zip strict / F401 / B023 /
    B904 — pinned by Ruff being clean for those codes (checked
    in CI tools job); here: the compiler still compiles+runs.
 8. forge_join cursor+memcpy — join of many pieces, empty and
    single-element arrays, exact output both compilers.
 9. Complexity ratchet — script passes on the recorded baseline.

Run: python3 tests/test_library_day_20261222.py
"""
import os
import subprocess
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]
FAILURES = []


def check(label, cond, detail=""):
    if cond:
        print(f"PASS {label}")
    else:
        FAILURES.append(label)
        print(f"FAIL {label} {detail}")


# --- 3. loopproof rollback -------------------------------------
from forge_lang import loopproof  # noqa: E402

# CI runs this step with QASIDA_STRICT_PROOFS=1; the rollback checks
# below exercise the non-strict path, so clear it (restored after).
_saved_strict = os.environ.pop("QASIDA_STRICT_PROOFS", None)

covered, guards, plain, idx_guards = {1}, {7: ["g0"]}, {2}, {3: "ig0"}


def bad_scan():
    covered.add(99)
    guards.setdefault(7, []).append("g-partial")
    guards[8] = ["g-new"]
    plain.add(98)
    idx_guards[97] = "ig-partial"
    raise RuntimeError("proof exploded mid-scan")


loopproof._scan_guarded("test", bad_scan, covered, guards, plain, idx_guards)
check("scan rollback covered", covered == {1}, repr(covered))
check("scan rollback guards", guards == {7: ["g0"]}, repr(guards))
check("scan rollback plain", plain == {2}, repr(plain))
check("scan rollback idx_guards", idx_guards == {3: "ig0"},
      repr(idx_guards))

os.environ["QASIDA_STRICT_PROOFS"] = "1"
try:
    loopproof._scan_guarded("test", bad_scan, covered, guards, plain, idx_guards)
    check("debug re-raise", False, "no exception propagated")
except RuntimeError:
    check("debug re-raise", True)
finally:
    del os.environ["QASIDA_STRICT_PROOFS"]

# analyze(): a function whose analysis adds elisions then raises
# contributes nothing.
orig = loopproof._analyze_block


def exploding_block(stmts, env, covered, guards, plain, idx_guards,
                    loops=None, loop_runs=None):
    covered.add(12345)
    plain.add(12346)
    guards[1] = ["partial guard"]
    raise RuntimeError("boom")


loopproof._analyze_block = exploding_block
try:
    fn = types.SimpleNamespace(
        is_extern=False, params=[],
        body=types.SimpleNamespace(stmts=[]))
    prog = types.SimpleNamespace(funcs=[fn], impls=[])
    cov, grd, pln, idxg = loopproof.analyze_program(prog)
finally:
    loopproof._analyze_block = orig
check("analyze rollback", cov == set() and grd == {} and pln == set()
      and idxg == {}, f"{cov} {grd} {pln} {idxg}")

if _saved_strict is not None:
    os.environ["QASIDA_STRICT_PROOFS"] = _saved_strict

# --- 2. tuple_c_name single import -----------------------------
src = open(os.path.join(ROOT, "forge_lang", "codegen.py"),
           encoding="utf-8").read()
imports = [ln for ln in src.splitlines()
           if "tuple_c_name" in ln and "import" in ln
           and not ln.lstrip().startswith("#")]
check("tuple_c_name one import", len(imports) == 1, repr(imports))

# --- 1+8. program output, both compilers -----------------------
PROG = """fn main() -> int {
    let parts: [str] = ["a", "bb", "ccc", "dddd"];
    println(join(parts, "-"));
    let empty: [str] = [];
    println("empty=[" + join(empty, "-") + "]");
    let one: [str] = ["solo"];
    println(join(one, "-"));
    let mut many: [str] = [];
    let mut i: int = 0;
    while i < 200 {
        push(many, "x");
        i = i + 1;
    }
    println(len(join(many, ",")));
    println("types", 42, 1.5, true, "end");
    print("no-newline", 7);
    println();
    let pair: (int, str) = (7, "seven");
    println(pair.0, pair.1);
    return 0;
}
"""
EXPECTED = ("a-bb-ccc-dddd\nempty=[]\nsolo\n399\n"
            "types 42 1.5 true end\nno-newline 7\n7 seven\n")
with tempfile.TemporaryDirectory() as td:
    path = os.path.join(td, "libday.fg")
    with open(path, "w", encoding="utf-8") as f:
        f.write(PROG)
    for label, extra in (("hosted", []), ("python", ["--python"])):
        r = subprocess.run(FORGE + extra + ["run", path],
                           capture_output=True, text=True, cwd=ROOT,
                           check=False)
        check(f"program {label}", r.returncode == 0
              and r.stdout == EXPECTED,
              f"rc={r.returncode} out={r.stdout!r} err={r.stderr[:200]!r}")

# --- 9. complexity ratchet --------------------------------------
r = subprocess.run([sys.executable,
                    os.path.join(ROOT, "tools", "complexity_ratchet.py")],
                   capture_output=True, text=True, cwd=ROOT, check=False)
# Ruff may be absent outside the tools venv/CI; rc=2 is that case.
check("complexity ratchet", r.returncode in (0, 2),
      f"rc={r.returncode} {r.stdout} {r.stderr}")

print("ALL PASS" if not FAILURES else f"FAILURES: {FAILURES}")
sys.exit(1 if FAILURES else 0)
