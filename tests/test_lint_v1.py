"""Own test: `qasida lint` + pkg init ergonomics slice.

Seeded file flags W001/W003/W004/W005/W006, clean file passes,
JSON shape, --fix safe edits only, [lint] allow config, W002
suppressed for library files, dispatch routes lint to the
Python launcher for the Qasida implementation
(forge_lang/tools_qasida/lint.fg),
and pkg init creates AGENTS.md / test skeleton / README stub,
supports --lib, and refuses to overwrite existing files.

Run: python3 tests/test_lint_v1.py
"""

import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from forge_lang.dispatch import DEFERRED_COMMANDS, _decide
from forge_lang.pkg import cmd_init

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


SEEDED = '''import "result.fg";
import "option.fg";
fn helper(x: int) -> Result<int, str> {
    return Result { ok: true, value: x, error: "" };
}
fn main() -> int {
    let unused_v = 3;
    let mut never_written = 4;
    let x = 1;
    if true { let x = 2; println(x); }
    helper(1);
    write_file("a.txt", "b");
    println(x, never_written);
    return 0;
}
'''

CLEAN = '''import "result.fg";
fn helper(x: int) -> Result<int, str> {
    return Result { ok: true, value: x, error: "" };
}
fn main() -> int {
    let r = helper(1);
    let ok: bool = write_file("a.txt", "b");
    if r.ok && ok { println(r.value); }
    return 0;
}
'''


def run_cli(*args, cwd=REPO):
    return subprocess.run(
        [sys.executable, os.path.join(REPO, "forge.py"), *args],
        cwd=cwd, capture_output=True, text=True, check=False)


def lint_json(source, *extra):
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "prog.fg")
        with open(path, "w", encoding="utf-8") as f:
            f.write(source)
        proc = run_cli("lint", "--json", *extra, path)
        return json.loads(proc.stdout)["findings"]


def main():
    seeded = lint_json(SEEDED)
    codes = {f["code"] for f in seeded}
    check("seeded flags W001/W003/W004/W005/W006",
          {"W001", "W003", "W004", "W005", "W006"} <= codes,
          str(sorted(codes)))
    check("every finding carries a hint",
          all(f["hint"] for f in seeded))
    check("clean file passes", lint_json(CLEAN) == [],
          str(lint_json(CLEAN)))
    check("W002 suppressed for library file (no main)",
          lint_json("fn helper(x: int) -> int { return x; }\n")
          == [])
    check("allow suppresses a rule",
          "W005" not in {f["code"] for f in
                         lint_json(SEEDED, "--allow", "W005")})
    check("dispatch routes lint to the Qasida launcher",
          "lint" in DEFERRED_COMMANDS
          and _decide(["lint", "x.fg"])[0] == "python"
          and os.path.isfile(os.path.join(
              REPO, "forge_lang", "tools_qasida", "lint.fg")))

    with tempfile.TemporaryDirectory() as tmp:
        seeded = os.path.join(tmp, "seeded.fg")
        with open(seeded, "w", encoding="utf-8") as f:
            f.write(SEEDED)
        proc = run_cli("lint", "--json", seeded)
        payload = json.loads(proc.stdout)
        check("json exit 1 on findings", proc.returncode == 1)
        check("json shape",
              payload["ok"] is False
              and payload["finding_count"] == len(payload["findings"])
              and payload["files"] == [seeded]
              and all(set(d) >= {"code", "severity", "message",
                                 "file", "line", "col", "hint",
                                 "suggested_edits"}
                      for d in payload["findings"]),
              proc.stdout[:400])
        check("json codes cover seeded rules",
              {"W001", "W003", "W004", "W005", "W006"}
              <= {d["code"] for d in payload["findings"]})

        clean = os.path.join(tmp, "clean.fg")
        with open(clean, "w", encoding="utf-8") as f:
            f.write(CLEAN)
        proc = run_cli("lint", clean)
        check("clean cli exit 0", proc.returncode == 0,
              proc.stdout + proc.stderr)

        proc = run_cli("lint", "--fix", "--json", seeded)
        payload = json.loads(proc.stdout)
        with open(seeded, encoding="utf-8") as f:
            fixed = f.read()
        check("--fix applies safe edits only",
              payload["fixed_count"] == 2
              and "_unused_v" in fixed
              and 'import "option.fg"' not in fixed
              and "helper(1);" in fixed,
              fixed)
        check("--fix leaves hint-only findings",
              {d["code"] for d in payload["findings"]}
              == {"W004", "W005", "W006"},
              str(payload["findings"]))

        # [lint] allow in forge.toml suppresses configured rules.
        with open(os.path.join(tmp, "forge.toml"), "w",
                  encoding="utf-8") as f:
            f.write('[package]\nname = "t"\n\n[lint]\n'
                    'allow = "W004, W005, W006"\n')
        proc = run_cli("lint", "--json", seeded)
        payload = json.loads(proc.stdout)
        check("[lint] allow config honoured",
              payload["ok"] is True and payload["finding_count"] == 0,
              proc.stdout[:300])

    with tempfile.TemporaryDirectory() as tmp:
        pkg = os.path.join(tmp, "demo")
        os.makedirs(pkg)
        check("pkg init succeeds", cmd_init(pkg, "demo") == 0)
        for rel in ("forge.toml", "src/main.fg",
                    "tests/test_main.fg", "tests/smoke.fg",
                    "README.md", "AGENTS.md", ".gitignore"):
            check(f"pkg init creates {rel}",
                  os.path.isfile(os.path.join(pkg, rel)))
        with open(os.path.join(pkg, "AGENTS.md"),
                  encoding="utf-8") as f:
            agents = f.read()
        check("AGENTS.md names build/test/lint commands",
              "qasida pkg test" in agents
              and "qasida lint" in agents)
        with open(os.path.join(pkg, "forge.toml"),
                  encoding="utf-8") as f:
            check("forge.toml carries [lint] section",
                  "[lint]" in f.read())
        check("pkg init rerun refuses overwrite",
              cmd_init(pkg, "demo") == 1)

    with tempfile.TemporaryDirectory() as tmp:
        # Pre-existing src/main.fg without forge.toml must survive.
        os.makedirs(os.path.join(tmp, "src"))
        main_fg = os.path.join(tmp, "src", "main.fg")
        with open(main_fg, "w", encoding="utf-8") as f:
            f.write("// mine\n")
        check("pkg init refuses to clobber src/main.fg",
              cmd_init(tmp, "demo") == 1)
        with open(main_fg, encoding="utf-8") as f:
            check("existing main.fg untouched", f.read() == "// mine\n")
        check("refused init writes nothing else",
              not os.path.exists(os.path.join(tmp, "forge.toml")))

    with tempfile.TemporaryDirectory() as tmp:
        proc = run_cli("pkg", "init", "libdemo", "--lib", cwd=tmp)
        check("pkg init --lib succeeds", proc.returncode == 0,
              proc.stdout + proc.stderr)
        check("--lib creates src/lib.fg, no main.fg",
              os.path.isfile(os.path.join(tmp, "src", "lib.fg"))
              and not os.path.exists(
                  os.path.join(tmp, "src", "main.fg")))
        check("--lib still creates AGENTS.md + test skeleton",
              os.path.isfile(os.path.join(tmp, "AGENTS.md"))
              and os.path.isfile(
                  os.path.join(tmp, "tests", "test_main.fg")))

    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
