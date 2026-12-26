"""Own test: Blood steals v2 (26 Dec 2026).

Provide fakes (stdlib/provide.fg: MemFs/PvClock/PvStdio/PvEnv/
PvHttp), proptest replay tokens (forge_lang/replay_token.py +
`qasida replay`), finite model checking (forge_lang/modelcheck.py
+ `qasida modelcheck`, shortest counterexample), refinement
types (forge_lang/refine.py + `check --refinements` literal scan
+ stdlib/refine.fg runtime check). Checked existing first:
faketime/proptest/replay/loom existed partial, not rebuilt.
"""

import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS {name}")
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def run_cli(*args):
    env = dict(os.environ)
    env.pop("QASIDA_COMPILER", None)
    return subprocess.run(
        [sys.executable, os.path.join(REPO, "forge.py")] + list(args),
        cwd=REPO, capture_output=True, text=True, check=False, env=env)


def main():
    # Model checking: airlock bad -> shortest path, good -> proof.
    from forge_lang.modelcheck import modelcheck
    bad = {"vars": {"inner": False, "outer": False},
           "actions": [
               {"name": "open_inner", "guard": "not inner",
                "set": {"inner": True}},
               {"name": "open_outer", "guard": "not outer",
                "set": {"outer": True}}],
           "invariant": "not (inner and outer)"}
    r = modelcheck(bad)
    check("modelcheck bad fails", r["ok"] is False)
    check("modelcheck shortest path",
          [s["action"] for s in r["counterexample"]]
          == [None, "open_inner", "open_outer"])
    good = {"vars": {"inner": False, "outer": False},
            "actions": [
                {"name": "open_inner",
                 "guard": "not inner and not outer",
                 "set": {"inner": True}},
                {"name": "close_inner", "guard": "inner",
                 "set": {"inner": False}},
                {"name": "open_outer",
                 "guard": "not outer and not inner",
                 "set": {"outer": True}},
                {"name": "close_outer", "guard": "outer",
                 "set": {"outer": False}}],
            "invariant": "not (inner and outer)"}
    r = modelcheck(good)
    check("modelcheck good holds", r["ok"] is True and r["states"] == 3)
    try:
        modelcheck({"vars": {"x": 0}, "actions": [],
                    "invariant": "__import__('os')"})
        check("modelcheck rejects calls", False)
    except ValueError:
        check("modelcheck rejects calls", True)
    with tempfile.NamedTemporaryFile(
            "w", suffix=".json", delete=False) as fh:
        json.dump(bad, fh)
        spec_path = fh.name
    r = run_cli("modelcheck", spec_path)
    check("modelcheck CLI exit 1 + path",
          r.returncode == 1 and "open_outer" in r.stdout, r.stdout)

    # Replay token roundtrip, cases match proptest LCG.
    from forge_lang.replay_token import (make_token, parse_token,
                                         replay_cases)
    token = make_token(7, 535, 0, 1000, 1)
    check("replay token shape",
          token == "qasida-replay:v1:seed=7:count=535:lo=0:hi=1000:minimal=1")
    check("replay token parse", parse_token(token)["minimal"] == 1)
    check("replay cases deterministic",
          replay_cases(7, 5, 0, 1000) == [232, 445, 597, 791, 599])
    r = run_cli("replay", "--make", "7", "535", "0", "1000", "1")
    check("replay CLI make", r.stdout.strip() == token, r.stdout)
    r = run_cli("replay", token)
    check("replay CLI run",
          r.returncode == 0 and "minimal failing case = 1" in r.stdout)

    # Refinements: bad literal flagged, good + non-literal pass.
    from forge_lang.refine import check_refinements
    src = ("// type Month = int where self >= 1 && self <= 12\n"
           "fn main() -> int { let m: Month = 13; "
           "let ok: Month = 6; return m; }\n")
    violations, decls = check_refinements(src)
    check("refine decl found", "Month" in decls)
    check("refine bad literal flagged",
          len(violations) == 1 and "13" in violations[0], str(violations))
    with tempfile.NamedTemporaryFile(
            "w", suffix=".fg", delete=False) as fh:
        fh.write(src)
        ref_path = fh.name
    r = run_cli("--python", "check", "--refinements", ref_path)
    check("refine CLI exit 1", r.returncode == 1, r.stdout + r.stderr)

    # Provide fakes + refine runtime, compiled and run.
    demo = ('import "provide.fg";\nimport "refine.fg";\n'
            "fn main() -> int {\n"
            "    let mut fs: MemFs = memfs_new();\n"
            '    fs = memfs_write(fs, "a.txt", "hello");\n'
            '    fs = memfs_write(fs, "a.txt", "world");\n'
            '    print(memfs_read(fs, "a.txt"));\n'
            "    print(memfs_count(fs));\n"
            "    print(pvclock_now(pvclock_advance("
            "pvclock_fixed(100), 50)));\n"
            '    let env: PvEnv = pvenv_set(pvenv_test(), "MODE", "test");\n'
            '    print(pvenv_get(env, "MODE"));\n'
            '    let h: PvHttp = pvhttp_route(pvhttp_loopback(),'
            ' "/ping", "pong");\n'
            '    print(pvhttp_call(h, "/ping"));\n'
            '    print(pvhttp_call(h, "/nope"));\n'
            "    print(refine_check(1, 12, 6));\n"
            "    print(refine_check(1, 12, 13));\n"
            "    return 0;\n}\n")
    with tempfile.NamedTemporaryFile(
            "w", suffix=".fg", delete=False, dir=REPO) as fh:
        fh.write(demo)
        demo_path = fh.name
    r = run_cli("--python", "run", demo_path)
    check("provide+refine run",
          r.returncode == 0
          and r.stdout == "world1150testpong4046-1",
          repr(r.stdout) + r.stderr[:300])

    print(f"{PASS}/{PASS + FAIL} PASS")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
