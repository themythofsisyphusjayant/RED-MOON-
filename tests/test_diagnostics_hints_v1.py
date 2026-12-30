"""Own test: diagnostics hints/fixes slice (30 Dec 2026).

Per-code default hints, E303/E402 classification, friendly plain
check with all error sites, JSON hint + suggested_edits shape,
--apply-fixes round-trips (immutable, readonly, typo), ambiguity
refusal, and explain coverage for every emitted code.
"""

import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from forge_lang.diagnostics import collect_diagnostics, suggested_fix
from forge_lang.dispatch import DEFERRED_COMMANDS
from forge_lang.errors import DEFAULT_HINTS, ForgeError
from forge_lang.releasekit import explain, known_codes

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS {name}")
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def run_cli(*args):
    return subprocess.run(
        [sys.executable, os.path.join(REPO, "forge.py"), *args],
        cwd=REPO, capture_output=True, text=True, check=False)


def write(td, name, text):
    path = os.path.join(td, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


IMMUTABLE = ("fn main() -> int {\n    let x: int = 1;\n"
             "    x = 2;\n    return x;\n}\n")
READONLY = ("fn f(xs: [int]) -> int {\n    xs[0] = 9;\n"
            "    return xs[0];\n}\n"
            "fn main() -> int {\n    let mut a: [int] = [1];\n"
            "    return f(a);\n}\n")
TYPE_ERR = ("fn main() -> int {\n    let x: int = \"hi\";\n"
            "    return x;\n}\n")
UNKNOWN = ("fn main() -> int {\n    let count: int = 2;\n"
           "    println(coutn);\n    return count;\n}\n")
ARITY = ("fn g(a: int) -> int { return a; }\n"
         "fn main() -> int { return g(1, 2); }\n")
STALE = ("fn helper(x: int) -> int { return x + 1; }\n"
         "fn main() -> int {\n    println(oldname(2));\n"
         "    println(oldname(3));\n    println(oldname(4));\n"
         "    return 0;\n}\n")


def main():
    # Every code has a default hint and an explanation.
    check("hint table covers explain table",
          set(known_codes()) <= set(DEFAULT_HINTS),
          str(set(known_codes()) - set(DEFAULT_HINTS)))
    for code in known_codes():
        text = explain(code)
        check(f"explain {code}", bool(text) and "Fix:" in text)
    check("explain in dispatch deferred", "explain" in DEFERRED_COMMANDS)

    # Classification + hint exactness per common error.
    cases = [
        ("immutable", IMMUTABLE, "E303", "let mut"),
        ("readonly", READONLY, "E402", "parameter mut"),
        ("type", TYPE_ERR, "E301", "expected type"),
        ("unknown", UNKNOWN, "E201", "Did you mean 'count'?"),
        ("arity", ARITY, "E302", "declared number of arguments"),
    ]
    for name, src, code, hint_part in cases:
        errs = collect_diagnostics(src, all_sites=True)["errors"]
        check(f"{name} code+hint",
              len(errs) == 1 and errs[0].code == code
              and errs[0].hint and hint_part in errs[0].hint,
              str([(e.code, e.hint) for e in errs]))
    # Explicit site hint wins over the table.
    e = ForgeError("undefined variable 'x'", 1, 1, hint="custom")
    check("explicit hint wins", e.hint == "custom")

    # Suggested edits: shape + kinds; type/arity get none.
    for name, src, kind in [("immutable", IMMUTABLE, "immutable-let-mut"),
                            ("readonly", READONLY, "readonly-mut-param"),
                            ("unknown", UNKNOWN, "did-you-mean")]:
        err = collect_diagnostics(src, all_sites=True)["errors"][0]
        fix = suggested_fix(err, src)
        check(f"{name} suggested edit shape",
              fix is not None and fix["kind"] == kind
              and set(fix) == {"line", "col", "old", "new", "kind"},
              str(fix))
    for name, src in [("type", TYPE_ERR), ("arity", ARITY)]:
        err = collect_diagnostics(src, all_sites=True)["errors"][0]
        check(f"{name} no unsafe edit", suggested_fix(err, src) is None)

    # Ambiguous immutable (two declarations) -> no edit.
    amb = ("fn main() -> int {\n    let x: int = 1;\n"
           "    if true { let x: int = 2; println(x); }\n"
           "    x = 3;\n    return x;\n}\n")
    errs = collect_diagnostics(amb, all_sites=True)["errors"]
    check("ambiguous immutable gets no edit",
          bool(errs) and suggested_fix(errs[0], amb) is None,
          str([(e.code, e.message) for e in errs]))

    # Refactoring cascade: all 3 stale sites, minimized keeps 1.
    errs = collect_diagnostics(STALE, all_sites=True)["errors"]
    check("refactor reports all 3 stale sites",
          [e.line for e in errs] == [3, 4, 5],
          str([(e.code, e.line) for e in errs]))
    check("minimized still collapses repeats",
          len(collect_diagnostics(STALE)["errors"]) == 1)

    with tempfile.TemporaryDirectory() as td:
        # Plain Python check: friendly, code+location+snippet+hint.
        path = write(td, "imm.fg", IMMUTABLE)
        proc = run_cli("--python", "check", path)
        check("plain check friendly + exit 1",
              proc.returncode == 1 and "error[E303]" in proc.stderr
              and f"{path}:3:" in proc.stderr and "x = 2;" in proc.stderr
              and "^" in proc.stderr and "hint:" in proc.stderr
              and "explain E303" in proc.stderr,
              proc.stdout + proc.stderr)
        ok = write(td, "ok.fg", "fn main() -> int { return 0; }\n")
        proc = run_cli("--python", "check", ok)
        check("plain check ok exit 0",
              proc.returncode == 0 and "ok: no errors" in proc.stdout,
              proc.stdout + proc.stderr)
        stale = write(td, "stale.fg", STALE)
        proc = run_cli("--python", "check", stale)
        check("plain check all stale sites",
              proc.returncode == 1
              and proc.stderr.count("error[E202]") == 3,
              proc.stderr)
        # JSON: schema keys unchanged, hint non-null, edits present.
        proc = run_cli("check", "--error-format", "json", path)
        data = json.loads(proc.stdout)
        diag = data["diagnostics"][0]
        check("json hint + suggested_edits",
              proc.returncode == 1 and diag["code"] == "E303"
              and diag["hint"] and diag["suggested_edits"][0]["new"]
              == "let mut"
              and set(diag) == {"code", "severity", "message", "file",
                                "line", "col", "end_line", "end_col",
                                "hint", "suggested_edits"},
              proc.stdout)
        # --apply-fixes round-trips: immutable, readonly, typo.
        for name, src, fixed_part in [
                ("immutable", IMMUTABLE, "let mut x"),
                ("readonly", READONLY, "fn f(mut xs:"),
                ("typo", UNKNOWN, "println(count);")]:
            p = write(td, f"fix_{name}.fg", src)
            proc = run_cli("check", "--apply-fixes", p)
            with open(p, encoding="utf-8") as f:
                after = f.read()
            check(f"apply-fixes {name} round-trip",
                  proc.returncode == 0 and "applied 1 fix" in proc.stdout
                  and fixed_part in after
                  and "ok: no errors" in proc.stdout,
                  proc.stdout + proc.stderr + after)
        # Explain CLI for the previously missing codes.
        for code in ("E801", "W001", "W002"):
            proc = run_cli("explain", code)
            check(f"cli explain {code}",
                  proc.returncode == 0 and code in proc.stdout,
                  proc.stdout + proc.stderr)

    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
