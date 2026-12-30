#!/usr/bin/env python3
"""Diagnostics hint quality v1 (31 Dec 2026).

The frozen-battery retest found diagnostics tied with Blood
but capped by hint quality: fails/effects/derive/field errors
classified E000 with the generic 'read the message' hint and
empty suggested_edits, and a mut-exclusivity error classified
E302 (arity) with the arity hint. This test pins the fix:
specific codes (E205 field, E403 exclusivity, E504 fails,
E505 needs/provide, E506 derive), hints naming the exact
variant/service/field, safe suggested edits where the edit is
unambiguous (fails add-variant, needs add-service, derive /
field typo rename), no edit where it is not (which overlapping
argument to copy, a derive/field name with no close match),
identical plain and JSON diagnostics, --apply-fixes
round-trips, and qasida explain coverage for the new codes.
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]
FAILURES = []
CHECKS = [0]


def check(label, cond, detail=""):
    CHECKS[0] += 1
    if cond:
        print(f"PASS {label}")
    else:
        FAILURES.append(label)
        print(f"FAIL {label} {detail}")


def run_check(source, args=()):
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "case.fg")
        with open(path, "w", encoding="utf-8") as f:
            f.write(source)
        r = subprocess.run(FORGE + ["check", *args, path],
                           capture_output=True, text=True,
                           timeout=300, check=False)
        fixed = None
        if "--apply-fixes" in args:
            with open(path, encoding="utf-8") as f:
                fixed = f.read()
        return r, fixed


def plain_and_json(label, source, code, hint, edits):
    r, _ = run_check(source)
    plain = r.stderr + r.stdout
    check(f"{label}: plain code+hint",
          r.returncode == 1 and f"error[{code}]:" in plain
          and f"hint: {hint}" in plain
          and f"run `qasida explain {code}`" in plain,
          plain[:400])
    r, _ = run_check(source, ("--error-format", "json"))
    try:
        diags = json.loads(r.stdout)["diagnostics"]
    except (ValueError, KeyError):
        diags = []
    check(f"{label}: json code+hint+edits",
          len(diags) == 1 and diags[0]["code"] == code
          and diags[0]["hint"] == hint
          and diags[0]["suggested_edits"] == edits,
          r.stdout[:600])


def apply_roundtrip(label, source, fixed_line):
    r, fixed = run_check(source, ("--apply-fixes",))
    check(f"{label}: apply-fixes round-trip",
          r.returncode == 0 and "ok: no errors" in r.stdout
          and fixed is not None and fixed_line in fixed,
          (r.stdout + r.stderr)[:400])


EXCLUSIVE = (
    "fn f(mut xs: [int], ys: [int]) -> int {\n"
    "    push(xs, ys[0]);\n    return len(xs);\n}\n"
    "fn main() -> int {\n"
    "    let mut a: [int] = [1, 2];\n"
    "    println(f(a, a));\n    return 0;\n}\n")
FAILS = (
    'import "result.fg";\n'
    "enum LoadError { NotFound, Other }\n"
    "fn leaf(x: int) -> Result<int, LoadError>"
    " fails { NotFound } {\n"
    "    if x == 0 {\n"
    "        return Result { ok: false, value: 0,"
    " error: NotFound };\n    }\n"
    "    return Result { ok: true, value: x, error: Other };\n"
    "}\n"
    "fn mid(x: int) -> Result<int, LoadError> fails { Other } {\n"
    "    let v: int = leaf(x)?;\n"
    "    return Result { ok: true, value: v * 2,"
    " error: Other };\n}\n"
    "fn main() -> int {\n"
    "    let r: Result<int, LoadError> = mid(0);\n"
    "    println(r.ok);\n    return 0;\n}\n")
NEEDS = (
    'import "provide.fg";\n'
    'fn mode() -> str needs { env }'
    ' { return env_get("DIAG3_MODE"); }\n'
    "fn caller() -> str { return mode(); }\n"
    "fn main() -> int { println(caller()); return 0; }\n")
DERIVE_BOGUS = (
    "@derive(Bogus)\nstruct P { x: int; }\n"
    "fn main() -> int { println(1); return 0; }\n")
DERIVE_TYPO = (
    "@derive(Jsonn, Eq)\nstruct P { x: int; }\n"
    "fn main() -> int { println(1); return 0; }\n")
FIELD = (
    "struct Item { id: int; title: str; }\n"
    "fn main() -> int {\n"
    '    let it: Item = Item { id: 1, title: "x" };\n'
    "    println(it.name);\n    return 0;\n}\n")
FIELD_TYPO = (
    "struct Item { id: int; title: str; }\n"
    "fn main() -> int {\n"
    '    let it: Item = Item { id: 1, titel: "x" };\n'
    "    println(it.title);\n    return 0;\n}\n")
FIELD_MISSING = (
    "struct Item { id: int; title: str; }\n"
    "fn main() -> int {\n"
    "    let it: Item = Item { id: 1 };\n"
    "    println(it.id);\n    return 0;\n}\n")


def main():
    plain_and_json(
        "exclusivity", EXCLUSIVE, "E403",
        "pass a copy of 'a' for one of the overlapping "
        "arguments (copy_arr(...) for an array, with "
        "import \"copy.fg\"), or use separate variables; "
        "a mut parameter may not alias another argument", [])
    plain_and_json(
        "fails", FAILS, "E504",
        "add 'NotFound' to the fails { ... } clause on "
        "'mid', or handle that error before returning",
        [{"line": 9, "col": 49, "old": " Other ",
          "new": " Other, NotFound ",
          "kind": "fails-add-variant"}])
    apply_roundtrip("fails", FAILS,
                    "fails { Other, NotFound }")
    plain_and_json(
        "needs", NEEDS, "E505",
        "declare needs { env } on 'caller' to propagate "
        "the service, or wrap the call in provide "
        "{ env: ... } { ... } to supply it here",
        [{"line": 3, "col": 20, "old": "{",
          "new": "needs { env } {",
          "kind": "needs-add-service"}])
    apply_roundtrip(
        "needs", NEEDS,
        "fn caller() -> str needs { env } { return mode(); }")
    plain_and_json(
        "derive unknown", DERIVE_BOGUS, "E506",
        "replace 'Bogus' with one of the supported derives: "
        "Json, Eq, Debug, Cli (check the spelling)", [])
    plain_and_json(
        "derive typo", DERIVE_TYPO, "E506",
        "replace 'Jsonn' with one of the supported derives: "
        "Json, Eq, Debug, Cli (check the spelling)",
        [{"line": 1, "col": 9, "old": "Jsonn", "new": "Json",
          "kind": "derive-rename"}])
    apply_roundtrip("derive typo", DERIVE_TYPO,
                    "@derive(Json, Eq)")
    plain_and_json(
        "field unknown", FIELD, "E205",
        "check the spelling of 'name' against the fields "
        "declared on struct 'Item', or add that field to "
        "the struct", [])
    plain_and_json(
        "field typo", FIELD_TYPO, "E205",
        "check the spelling of 'titel' against the fields "
        "declared on struct 'Item', or add that field to "
        "the struct",
        [{"line": 3, "col": 34, "old": "titel",
          "new": "title", "kind": "field-rename"}])
    apply_roundtrip("field typo", FIELD_TYPO, 'title: "x"')
    plain_and_json(
        "field missing", FIELD_MISSING, "E205",
        "add the missing field(s) title to the struct "
        "literal, with a value of the declared type", [])

    for code, title in (("E205", "unknown or missing field"),
                        ("E403", "mut parameter exclusivity"),
                        ("E504", "fails clause violation"),
                        ("E505", "unprovided service"),
                        ("E506", "derive/attribute error")):
        r = subprocess.run(FORGE + ["explain", code],
                           capture_output=True, text=True,
                           timeout=300, check=False)
        check(f"explain {code}",
              r.returncode == 0
              and r.stdout.startswith(f"{code}: {title}"),
              r.stdout[:200])

    # Classification edges: the specific families win over the
    # generic duplicate/arity rules, which keep their codes.
    from forge_lang.diagnostics import suggested_fix
    from forge_lang.errors import ForgeError, classify_error_code
    cases = [
        ("duplicate derive 'Eq'", "E506"),
        ("duplicate service 'env' in needs clause in v1",
         "E505"),
        (("unknown service 'net' in needs clause "
          "(expected fs, clock, stdio, or env)"), "E505"),
        (("fails clause on 'f' names 'Nope', which is not a "
          "variant of LoadError"), "E504"),
        (("unknown attribute '@deriv' "
          "(only @derive(...) is supported)"), "E506"),
        ("'add' takes 2 argument(s), got 1", "E302"),
        ("duplicate function 'f'", "E203"),
        ("struct 'Item' has no field 'name'", "E205"),
    ]
    for message, code in cases:
        check(f"classify {message[:32]}",
              classify_error_code(message) == code,
              classify_error_code(message))
    check("fails non-variant hint",
          ForgeError(cases[3][0]).hint ==
          "fix the spelling of 'Nope' or remove it from the "
          "fails clause on 'f'; it is not a variant of "
          "LoadError")

    # Suggested-edit ambiguity refusals and set-add forms.
    src = ("fn caller() -> str needs { fs } { return \"\"; }\n"
           "fn main() -> int { return 0; }\n")
    err = ForgeError(
        "call to 'mode' needs service 'env': declare needs "
        "{ env } on 'caller' or wrap the call in provide "
        "{ env: ... } { ... }", 1, 1)
    check("needs existing-set edit",
          suggested_fix(err, src) ==
          {"line": 1, "col": 27, "old": " fs ",
           "new": " fs, env ", "kind": "needs-add-service"},
          str(suggested_fix(err, src)))
    err_main = ForgeError(
        "call to 'mode' needs service 'env': declare needs "
        "{ env } on 'main' or wrap the call in provide "
        "{ env: ... } { ... }", 1, 1)
    check("needs main refusal",
          suggested_fix(err_main, src) is None)
    dup_src = ("struct Item { id: int; title: str; }\n"
               "fn main() -> int {\n"
               "    let it: Item = Item { id: 1, "
               "title: \"x\", titel: \"y\" };\n"
               "    return it.id;\n}\n")
    err_field = ForgeError(
        "struct 'Item' has no field 'titel'", 3, 49)
    check("field duplicate-rename refusal",
          suggested_fix(err_field, dup_src) is None,
          str(suggested_fix(err_field, dup_src)))
    err_derive = ForgeError(
        "unknown derive 'Jsonn' (supported: Json, Eq, "
        "Debug, Cli)", 1, 9)
    check("derive already-present refusal",
          suggested_fix(err_derive,
                        "@derive(Jsonn, Json)\n") is None)

    print(f"{CHECKS[0] - len(FAILURES)}/{CHECKS[0]} PASS")
    if FAILURES:
        print("FAILURES:", FAILURES)
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
