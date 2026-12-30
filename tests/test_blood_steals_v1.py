"""Own test: Blood steals (26 Dec 2026).

Checked existing first: incremental check (#359), the agent
skill file (skills/qasida/SKILL.md) and capability effects
already existed, so they were not rebuilt. Taken from Blood
(Anomaly, agent-first systems language): `qasida guide`
(one-screen rules), `qasida signatures` (machine-readable
stdlib signature index, all modules not just contracted ones),
and derive codegen in srcgen.fg (JSON/Eq/Debug/CLI generating
real compilable code; derive.fg was registry-only).
"""

import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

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


def run_cli(*args, python=True):
    env = dict(os.environ)
    env.pop("QASIDA_COMPILER", None)
    cmd = [sys.executable, os.path.join(REPO, "forge.py")]
    if python:
        cmd.append("--python")
    return subprocess.run(cmd + list(args), cwd=REPO,
                          capture_output=True, text=True,
                          check=False, env=env)


def main():
    # Guide: one screen, names the load-bearing rules, CLI works
    # through dispatch (not only --python).
    from forge_lang.guide import guide_text
    text = guide_text()
    lines = text.rstrip("\n").split("\n")
    check("guide one screen", 30 <= len(lines) <= 70, f"{len(lines)} lines")
    for needle in ("No null", "Immutable by default", "requires",
                   "capabilities", "signatures", "srcgen",
                   "never validate",
                   # Perf idioms (30 Dec 2026 slice): [bool] flags,
                   # lazy 0..n vs materializing range(n).
                   "[bool]", "0..n", "range(n)", "materializes"):
        check(f"guide names {needle!r}", needle in text)
    r = run_cli("guide", python=False)
    check("guide via dispatch rc0", r.returncode == 0, r.stderr[:200])
    check("guide via dispatch same text", r.stdout == text)

    # Dispatch: guide/signatures are Python-only tooling.
    from forge_lang.dispatch import _decide
    check("dispatch guide python", _decide(["guide"])[0] == "python")
    check("dispatch signatures python",
          _decide(["signatures", "result"])[0] == "python")

    # Signatures: one module, list, all, unknown, determinism.
    r = run_cli("signatures", "result", python=False)
    check("signatures result rc0", r.returncode == 0, r.stderr[:200])
    data = json.loads(r.stdout)
    check("signatures result fn",
          data["functions"] == [
              "fn result_value_or<T, E>(r: Result<T, E>, fallback: T) -> T"],
          str(data["functions"]))
    check("signatures result struct",
          data["structs"][0]["signature"] ==
          "struct Result<T, E> { ok: bool; value: T; error: E }")
    r2 = run_cli("signatures", "result.fg", python=False)
    check("signatures deterministic + .fg form", r2.stdout == r.stdout)
    r = run_cli("signatures", "--list", python=False)
    mods = json.loads(r.stdout)["modules"]
    check("signatures list has result/srcgen",
          "result.fg" in mods and "srcgen.fg" in mods and len(mods) > 100)
    r = run_cli("signatures", "nosuchmodule", python=False)
    check("signatures unknown rc1", r.returncode == 1)
    from forge_lang.signatures import all_signatures
    all_data = all_signatures()
    check("signatures all modules parse",
          all_data["errors"] == [] and
          len(all_data["modules"]) == len(mods),
          str(all_data["errors"][:2]))
    n_fns = sum(len(m["functions"]) for m in all_data["modules"])
    check("signatures all function count", n_fns > 1000, str(n_fns))
    srcgen = next(m for m in all_data["modules"]
                  if m["module"] == "srcgen.fg")
    check("signatures see derive generators",
          any("sg_derive_all_text" in f for f in srcgen["functions"]))

    # Derive codegen: generate, compile and run the generated
    # code under BOTH compilers, exact stdout.
    gen = (
        'import "srcgen.fg";\n'
        "fn main() -> int {\n"
        '    let fields: [str] = ["x:int", "name:str", '
        '"ratio:float", "ok:bool"];\n'
        "    println(sg_derive_supported(fields));\n"
        '    println(sg_derive_supported(["p:Point"]));\n'
        '    println(sg_derive_supported(["p:[Point]"]));\n'
        '    print(sg_derive_all_text("Point", fields));\n'
        "    return 0;\n}\n")
    with tempfile.TemporaryDirectory() as td:
        gen_path = os.path.join(td, "gen.fg")
        with open(gen_path, "w", encoding="utf-8") as f:
            f.write(gen)
        r = run_cli("run", gen_path)
        check("derive generator runs", r.returncode == 0, r.stderr[:300])
        out_lines = r.stdout.split("\n")
        check("derive supported true/false",
              out_lines[0] == "true" and out_lines[1] == "true"
              and out_lines[2] == "false",
              r.stdout[:100])
        body = "\n".join(out_lines[3:])
        use = ("struct Point { x: int; name: str; ratio: float; "
               "ok: bool; }\n" + body +
               "fn main() -> int {\n"
               '    let p: Point = Point { x: -3, name: "a\\"b", '
               "ratio: 1.5, ok: true };\n"
               "    println(Point_to_json(p));\n"
               "    println(Point_debug(p));\n"
               "    println(Point_eq(p, p));\n"
               "    println(Point_cli_help());\n"
               '    let q: Point = Point_from_cli(["--x", "7", '
               '"--name", "jay", "--ratio", "2.25", "--ok", "true"]);\n'
               "    println(Point_to_json(q));\n"
               '    let bad: Result<Point, str> = '
               'Point_try_from_cli(["--bogus", "1"]);\n'
               "    println(bad.error);\n"
               '    let s: Point = Point_from_cli(["-x", "9"]);\n'
               "    println(Point_debug(s));\n"
               "    return 0;\n}\n")
        use_path = os.path.join(td, "use.fg")
        with open(use_path, "w", encoding="utf-8") as f:
            f.write(use)
        expected = (
            '{"x": -3, "name": "a\\"b", "ratio": 1.5, "ok": true}\n'
            'Point { x: -3, name: "a\\"b", ratio: 1.5, ok: true }\n'
            "true\n"
            "--x <int> (-x)\n--name <str> (-n)\n"
            "--ratio <float> (-r)\n--ok <bool> (-o)\n"
            '{"x": 7, "name": "jay", "ratio": 2.25, "ok": true}\n'
            "Point_from_cli: unknown flag '--bogus'\n"
            'Point { x: 9, name: "", ratio: 0.0, ok: false }\n')
        for label, py in (("python", True), ("hosted", False)):
            r = run_cli("run", use_path, python=py)
            check(f"derive generated runs {label}",
                  r.returncode == 0 and r.stdout == expected,
                  f"rc={r.returncode} out={r.stdout!r} err={r.stderr[:200]}")

    # fmt idempotent on the touched .fg file (copy, never in place
    # here so a fmt surprise cannot rewrite the stdlib silently).
    with tempfile.TemporaryDirectory() as td:
        copy = os.path.join(td, "srcgen.fg")
        with open(os.path.join(REPO, "forge_lang", "stdlib",
                               "srcgen.fg"), encoding="utf-8") as f:
            src = f.read()
        with open(copy, "w", encoding="utf-8") as f:
            f.write(src)
        r = run_cli("fmt", copy)
        with open(copy, encoding="utf-8") as f:
            once = f.read()
        r = run_cli("fmt", copy)
        with open(copy, encoding="utf-8") as f:
            twice = f.read()
        check("srcgen fmt idempotent", once == twice)

    print(f"{PASS}/{PASS + FAIL} PASS")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
