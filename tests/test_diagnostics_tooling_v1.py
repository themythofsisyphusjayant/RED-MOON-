"""Own test: diagnostics tooling batch (#346/#349/#350/#357/#358/#359/#360)."""

import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from forge_lang.diagnostics import (
    apply_fixes,
    cached_file_diagnostics,
    collect_diagnostics,
    expand_file,
    format_diagnostic,
    minimize,
)
from forge_lang.errors import ForgeError
from forge_lang.lsp import diagnostics_for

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


def run_cli(*args, env=None):
    full_env = dict(os.environ)
    if env:
        full_env.update(env)
    return subprocess.run(
        [sys.executable, os.path.join(REPO, "forge.py"), "--python", *args],
        cwd=REPO, capture_output=True, text=True, check=False, env=full_env)


def write(td, name, text):
    path = os.path.join(td, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def main():
    # #346 warnings vs errors: unused variable warns, does not error.
    src = ("fn main() -> int {\n    let unused_x: int = 1;\n"
           "    println(42);\n    return 0;\n}\n")
    result = collect_diagnostics(src)
    check("346 unused var is warning not error",
          not result["errors"] and len(result["warnings"]) == 1
          and result["warnings"][0].code == "W001"
          and result["warnings"][0].severity == "warning", str(result))
    src_ok = src.replace("unused_x", "_unused_x")
    check("346 underscore opt-out silences warning",
          not collect_diagnostics(src_ok)["warnings"])
    with tempfile.TemporaryDirectory() as td:
        path = write(td, "warn.fg", src)
        proc = run_cli("check", "--warnings", path)
        check("346 check --warnings exits 0 with warning",
              proc.returncode == 0 and "warning[W001]" in proc.stderr
              and "ok: no errors" in proc.stdout,
              proc.stdout + proc.stderr)
        proc = run_cli("check", "-Werror", path)
        check("346 -Werror promotes warning to failure",
              proc.returncode == 1 and "warning[W001]" in proc.stderr,
              proc.stdout + proc.stderr)
        proc = run_cli("check", "--warnings",
                       os.path.join(REPO, "examples",
                                    "diagnostics_demo.fg"))
        check("346 demo warns but passes",
              proc.returncode == 0 and "unused_total" in proc.stderr,
              proc.stdout + proc.stderr)

    # #349 minimization: duplicates/cascades collapse, primary first.
    dup = [ForgeError("undefined variable 'x'", 3, 5),
           ForgeError("undefined variable 'x'", 3, 5),
           ForgeError("undefined variable 'x'", 7, 5),
           ForgeError("a Forge program must define fn main()", 0, 0),
           ForgeError("type mismatch here", 3, 9)]
    minimized = minimize(dup)
    check("349 minimized set drops dup/cascade/repeat",
          len(minimized) == 2 and minimized[0].line == 3, str(minimized))
    multi = ("fn main() -> int {\n    println(nope);\n"
             "    println(nope);\n    println(alsono);\n"
             "    return 0;\n}\n")
    result = collect_diagnostics(multi)
    check("349 multi-error program shows minimized set",
          len(result["errors"]) == 2, str(result["errors"]))
    friendly = format_diagnostic(result["errors"][0], multi, "multi.fg")
    check("349 friendly format has snippet/caret/hint path",
          "error[E201]" in friendly and "println(nope)" in friendly
          and "^" in friendly and "explain E201" in friendly, friendly)

    # #350 auto-fix: did-you-mean rename + unused '_', idempotent.
    typo = ("fn main() -> int {\n    let count: int = 2;\n"
            "    println(coutn);\n    return 0;\n}\n")
    result = collect_diagnostics(typo)
    fixed, applied = apply_fixes(typo, result["errors"] + result["warnings"])
    check("350 did-you-mean fix applied safely",
          "println(count);" in fixed and len(applied) == 1
          and not collect_diagnostics(fixed)["errors"], fixed)
    again, applied2 = apply_fixes(
        fixed, collect_diagnostics(fixed)["errors"]
        + collect_diagnostics(fixed)["warnings"])
    check("350 fix is idempotent", again == fixed and not applied2)
    with tempfile.TemporaryDirectory() as td:
        path = write(td, "typo.fg", typo)
        proc = run_cli("check", "--fix", path)
        with open(path, encoding="utf-8") as f:
            after = f.read()
        check("350 CLI --fix rewrites file and passes",
              proc.returncode == 0 and "coutn -> count" in proc.stdout
              and "println(count);" in after, proc.stdout + proc.stderr)
        proc = run_cli("check", "--error-format", "json",
                       write(td, "typo2.fg", typo))
        data = json.loads(proc.stdout)
        check("350 JSON carries suggested_edits",
              data["diagnostics"][0]["suggested_edits"][0]["new"] == "count",
              proc.stdout)

    # #357 comptime evaluation errors at compile time with location.
    for name, body in (
            ("div zero", "let x: int = 10 / 0;\n    return x;"),
            ("mod zero", "let x: int = 10 % (2 - 2);\n    return x;"),
            ("bad shift", "let x: int = 1 << 64;\n    return x;"),
            ("const index", "let x: int = [1, 2][5];\n    return x;")):
        prog = f"fn main() -> int {{\n    {body}\n}}\n"
        result = collect_diagnostics(prog)
        check(f"357 comptime {name} is compile-time E801",
              len(result["errors"]) == 1
              and result["errors"][0].code == "E801"
              and result["errors"][0].line == 2, str(result["errors"]))
    runtime = ("fn main() -> int {\n    let y: int = 0;\n"
               "    println(10 / y);\n    return 0;\n}\n")
    check("357 non-constant division keeps runtime check",
          not collect_diagnostics(runtime)["errors"])

    # #358 expansion view: embedding promotion + trait defaults.
    expanded = expand_file(os.path.join(
        REPO, "examples", "struct_embedding_demo.fg"))
    check("358 expand shows explicit embedded paths",
          "a.User.name" in expanded and "desugared view" in expanded,
          expanded[:400])
    expanded = expand_file(os.path.join(
        REPO, "examples", "trait_defaults_demo.fg"))
    check("358 expand materialises trait defaults",
          "fn Rect__label" in expanded, expanded[:400])
    with tempfile.TemporaryDirectory() as td:
        path = write(td, "emb.fg",
                     "struct Base { id: int; }\n"
                     "struct User { embed Base; name: str; }\n"
                     "fn main() -> int {\n"
                     "    let u: User = User { Base: Base { id: 1 }, "
                     "name: \"x\" };\n"
                     "    println(u.id);\n    return 0;\n}\n")
        proc = run_cli("expand", path)
        check("358 CLI expand command",
              proc.returncode == 0 and "u.Base.id" in proc.stdout,
              proc.stdout + proc.stderr)

    # #359 incremental cache: hit on unchanged, invalidate on change.
    with tempfile.TemporaryDirectory() as td:
        cache_env = {"QASIDA_DIAG_CACHE": os.path.join(td, "cache")}
        path = write(td, "inc.fg",
                     "fn main() -> int {\n    println(nope);\n"
                     "    return 0;\n}\n")
        os.environ.update(cache_env)
        try:
            first, hit1 = cached_file_diagnostics(path)
            second, hit2 = cached_file_diagnostics(path)
            write(td, "inc.fg",
                  "fn main() -> int {\n    println(1);\n    return 0;\n}\n")
            third, hit3 = cached_file_diagnostics(path)
        finally:
            os.environ.pop("QASIDA_DIAG_CACHE", None)
        check("359 second run reuses cache, edit invalidates",
              not hit1 and hit2 and not hit3
              and first == second and len(first["errors"]) == 1
              and not third["errors"],
              f"{hit1} {hit2} {hit3} {first} {third}")
        proc1 = run_cli("check", "--incremental", path, env=cache_env)
        proc2 = run_cli("check", "--incremental", path, env=cache_env)
        check("359 CLI --incremental reports hit",
              "cache miss" in proc1.stderr or "cache hit" in proc1.stderr,
              proc1.stderr)
        check("359 CLI second --incremental is a hit",
              "cache hit" in proc2.stderr and proc2.returncode == 0,
              proc2.stdout + proc2.stderr)

    # #360 recovery: multiple independent parse + semantic errors, LSP.
    parse_src = ("fn main() -> int {\n    let a: int = ;\n"
                 "    let b: int = ;\n    return 0;\n}\n")
    result = collect_diagnostics(parse_src)
    check("360 parser recovers past first syntax error",
          len(result["errors"]) == 2
          and [e.line for e in result["errors"]] == [2, 3],
          str(result["errors"]))
    diags = diagnostics_for(multi, "file:///tmp/diag_tooling_probe.fg")
    errors = [d for d in diags if d["severity"] == 1]
    check("360 LSP publishes multiple diagnostics",
          len(errors) == 2 and all(d["code"] == "E201" for d in errors),
          str(diags))
    diags = diagnostics_for(src, "file:///tmp/diag_tooling_warn.fg")
    check("360 LSP warning severity 2",
          len(diags) == 1 and diags[0]["severity"] == 2
          and diags[0]["code"] == "W001", str(diags))

    print(f"diagnostics_tooling_v1: {PASS} passed, {FAIL} failed")
    if FAIL:
        raise SystemExit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
