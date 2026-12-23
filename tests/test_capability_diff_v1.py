#!/usr/bin/env python3
"""S1 capability diff: flag patches where authority grows.

Falsifiable bar (QASIDA_UPDATE_PLAN.md): 20 seeded patches,
10 widening authority (file/net/process/console/clock/machine,
direct, transitive, ceiling-only, new-function) must flag
10/10; 10 non-widening (pure edit, narrowing, removal, pure
new function, rename-free refactor) must flag 0.
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]
FAILURES = []

BASE = """fn helper(x: int) -> int {
    return x + 1;
}
fn main() -> int {
    println(helper(1));
    return 0;
}
"""

WIDENING = [
    ("direct file read", BASE.replace(
        "return x + 1;", "println(read_file(\"x\"));\n    return x + 1;")),
    ("direct net", BASE.replace(
        "return x + 1;", "println(http_get(\"http://x\"));\n    return x + 1;")),
    ("direct process", BASE.replace(
        "return x + 1;", "println(run_command(\"ls\"));\n    return x + 1;")),
    ("direct clock", BASE.replace(
        "return x + 1;", "println(clock_micros());\n    return x + 1;")),
    ("transitive via new callee", BASE.replace(
        "fn main", "fn load() -> str {\n    return read_file(\"x\");\n}\nfn main")
        .replace("return x + 1;", "println(load());\n    return x + 1;")),
    ("new IO function", BASE + "\nfn load() -> str {\n"
     "    return read_file(\"x\");\n}\n"),
    ("ceiling widened unused", BASE.replace(
        "fn helper(x: int) -> int {",
        "fn helper(x: int) -> int\n    capabilities file\n{")),
    ("file default widened", "capabilities console, file;\n" + BASE.replace(
        "fn main() -> int {", "fn main() -> int\n    capabilities partial\n{")),
    ("spawn adds process", BASE.replace(
        "fn main", "fn worker(n: int) {\n    println(n);\n}\nfn main")
        .replace("return x + 1;", "spawn worker(1);\n    return x + 1;")),
    ("extern adds all", "extern fn puts(s: str) -> int;\n" + BASE.replace(
        "return x + 1;", "println(puts(\"x\"));\n    return x + 1;")),
]

CLEAN = [
    ("identical", BASE),
    ("pure arithmetic edit", BASE.replace("x + 1", "x + 2")),
    ("pure new function", BASE + "\nfn sq(x: int) -> int {\n"
     "    return x * x;\n}\n"),
    ("comment only", "// hi\n" + BASE),
    ("extra pure local", BASE.replace(
        "return x + 1;", "let y: int = x + 1;\n    return y;")),
    ("narrowing ceiling added", BASE.replace(
        "fn helper(x: int) -> int {",
        "fn helper(x: int) -> int\n    capabilities none\n{")),
    ("removed helper inlined",
     "fn main() -> int {\n    println(2);\n    return 0;\n}\n"),
    ("string literal change", BASE.replace("helper(1)", "helper(2)")),
    ("pure branch added", BASE.replace(
        "return x + 1;",
        "if x > 0 {\n        return x + 1;\n    }\n    return 0;")),
    ("console already held", BASE.replace(
        "println(helper(1));", "println(helper(1));\n    println(2);")),
]


def run_diff(td, old_src, new_src):
    old = os.path.join(td, "old.fg")
    new = os.path.join(td, "new.fg")
    with open(old, "w") as f:
        f.write(old_src)
    with open(new, "w") as f:
        f.write(new_src)
    env = dict(os.environ)
    env.pop("QASIDA_COMPILER", None)
    return subprocess.run(
        FORGE + ["check", "--capability-diff", old, new],
        cwd=ROOT, capture_output=True, text=True, env=env,
        timeout=120, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        FAILURES.append(name)


def main():
    td = tempfile.mkdtemp(prefix="capdiff-v1-")
    flagged = 0
    for name, src in WIDENING:
        old = BASE
        if name == "file default widened":
            old = "capabilities console;\n" + BASE.replace(
                "fn main() -> int {",
                "fn main() -> int\n    capabilities partial\n{")
        r = run_diff(td, old, src)
        ok = r.returncode == 1 and "authority grew" in r.stderr
        flagged += ok
        check(f"widening flagged: {name}", ok,
              f"rc={r.returncode} err={r.stderr.strip()[:160]!r}")
    clean = 0
    for name, src in CLEAN:
        r = run_diff(td, BASE, src)
        ok = r.returncode == 0 and "no authority growth" in r.stdout
        clean += ok
        check(f"clean not flagged: {name}", ok,
              f"rc={r.returncode} out={r.stdout.strip()[:120]!r} "
              f"err={r.stderr.strip()[:120]!r}")
    check("falsifiable bar 10/10 widening, 0 false flags",
          flagged == 10 and clean == 10,
          f"flagged={flagged}/10 clean={clean}/10")
    print()
    if FAILURES:
        print(f"FAIL: {len(FAILURES)} check(s) failed")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
