"""Hosted-compiler stack raise parity (validation-kit segfaults).

Root cause (27 Dec 2026): the hosted compiler's recursive checker
frames need more than the default 8 MB main-thread stack on
ordinary programs — e.g. an operator expression inside a loop
nested in a block inside a loop, bubble sort, a sieve. At 8 MB
the hosted binary segfaults (exit 139, no diagnostic); at 16 MB
the same programs pass. The repo shim (forge.py) raised
RLIMIT_STACK to 64 MB before exec'ing the hosted binary, but the
installed entry point (forge_lang/launcher.py, the pip `qasida`
command) did not, so pip users crashed on programs the repo shim
compiled fine. The raise now lives once in forge_lang/dispatch.py
and both entry points use it.

This test pins:
  1. Both entry points share the same _raise_hosted_stack /
     _hosted_argv function objects (no second copy to drift).
  2. _hosted_argv inserts the hidden --stdlib-dir flag right
     after every core subcommand (intentional: cross-platform
     stdlib resolution for the hosted binary, which has no
     getenv and off Linux no /proc/self/exe -- dispatch.py
     _stdlib_dir, pinned end to end by test_stdlib_dir_v1.py),
     and --orig-stack-kb only for `run` and only when a raise
     actually happened. Neither flag may reach program args.
  3. End to end: under an 8 MB soft stack limit (hard limit left
     alone, like a normal shell), the launcher entry point runs
     the three validation-kit repros and minimal variants to the
     expected output. Before the fix these exited 139.
  4. The Python compiler agrees on the same programs.

Hermetic except for the hosted binary already in the repo and
/tmp/qasida_cache (cleared per case so a cache hit cannot mask a
crash). Run: python3 tests/test_hosted_stack_launcher_v1.py
"""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from forge_lang import dispatch as D
from forge_lang import launcher as L

_spec = importlib.util.spec_from_file_location(
    "forge_shim", os.path.join(ROOT, "forge.py"))
forge = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(forge)

CASES = {
    # The three validation-kit repros (validation/known_failures/).
    "hosted_nested_range_bound.fg": "7 19 42",
    "hosted_computed_index_assign.fg": "2 8",
    "hosted_sieve_flags.fg": "15",
}

VARIANTS = {
    # Minimal shape: operator expression in loop > block > loop.
    "op_expr_nested.fg": (
        ("fn main() -> int {\n"
        "    for p in range(2) {\n"
        "        {\n"
        "            for m in range(2) {\n"
        "                println(1 + 2);\n"
        "            }\n"
        "        }\n"
        "    }\n"
        "    return 0;\n"
        "}\n"),
        "3\n3\n3\n3",
    ),
    # Self-assignment accumulator in loop > if > loop.
    "accum_nested.fg": (
        ("fn main() -> int {\n"
        "    let mut s: int = 0;\n"
        "    for p in range(3) {\n"
        "        if p >= 0 {\n"
        "            for m in range(4) {\n"
        "                s = s + 1;\n"
        "            }\n"
        "        }\n"
        "    }\n"
        "    println(s);\n"
        "    return 0;\n"
        "}\n"),
        "12",
    ),
}


def _limit_stack_8mb():
    import resource
    _soft, hard = resource.getrlimit(resource.RLIMIT_STACK)
    resource.setrlimit(resource.RLIMIT_STACK, (8 * 1024 * 1024, hard))


def _run_launcher(path):
    shutil.rmtree("/tmp/qasida_cache", ignore_errors=True)
    code = ("from forge_lang.launcher import main; "
            "raise SystemExit(main())")
    return subprocess.run(
        [sys.executable, "-c", code, "run", path],
        check=False, capture_output=True, text=True, timeout=120, cwd=ROOT,
        preexec_fn=_limit_stack_8mb if sys.platform == "linux" else None)


def _run_python(path):
    return subprocess.run(
        [sys.executable, os.path.join(ROOT, "forge.py"),
         "--python", "run", path],
        check=False, capture_output=True, text=True, timeout=120, cwd=ROOT)


def main():
    failures = []
    passed = 0

    # 1. Shared function objects, not copies.
    if forge._hosted_argv is not D._hosted_argv:
        failures.append("forge.py _hosted_argv is not dispatch._hosted_argv")
    else:
        passed += 1
    if L._hosted_argv is not D._hosted_argv:
        failures.append("launcher.py _hosted_argv is not dispatch._hosted_argv")
    else:
        passed += 1
    if not callable(D._raise_hosted_stack):
        failures.append("dispatch._raise_hosted_stack missing")
    else:
        passed += 1
    # Neither entry point may grow its own copy of the raise.
    for path in ("forge.py", os.path.join("forge_lang", "launcher.py")):
        with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
            if "def _raise_hosted_stack" in fh.read():
                failures.append(f"{path} defines its own stack raise")
            else:
                passed += 1

    # 2. Hidden-flag insertion rule (unit level). --stdlib-dir
    # insertion is intentional and correct (see docstring pin
    # 2): exactly ["--stdlib-dir", D._stdlib_dir()] right after
    # the subcommand when a stdlib dir resolves, nothing else;
    # check never gets --orig-stack-kb. For run the stack flag
    # may also appear (only when a raise actually happened --
    # the test process stack is whatever the shell gave us, so
    # accept its presence or absence, but pin its position and
    # that program args stay last, untouched).
    stdlib = D._stdlib_dir()
    hidden = ["--stdlib-dir", stdlib] if stdlib else []
    argv = D._hosted_argv(["check", "x.fg"])
    if argv != ["check"] + hidden + ["x.fg"]:
        failures.append(f"check argv mutated: {argv!r}")
    else:
        passed += 1
    argv = D._hosted_argv(["run", "x.fg", "arg"])
    rest = argv[1 + len(hidden):]
    if argv[:1 + len(hidden)] != ["run"] + hidden:
        failures.append(f"run argv flag wrong: {argv!r}")
    elif rest == ["x.fg", "arg"] or (len(rest) == 4 and rest[0] == "--orig-stack-kb"
          and rest[1].isdigit() and rest[2:] == ["x.fg", "arg"]):
        passed += 1
    else:
        failures.append(f"run argv shape wrong: {argv!r}")

    # 3 + 4. End to end at 8 MB soft limit, launcher + Python agree.
    with tempfile.TemporaryDirectory() as tmp:
        paths = {}
        for name, want in CASES.items():
            paths[name] = (
                os.path.join(ROOT, "validation", "known_failures", name),
                want)
        for name, (src, want) in VARIANTS.items():
            p = os.path.join(tmp, name)
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(src)
            paths[name] = (p, want)
        for name in sorted(paths):
            path, want = paths[name]
            proc = _run_launcher(path)
            got = proc.stdout.strip()
            if proc.returncode != 0 or got != want:
                failures.append(
                    f"launcher {name}: exit={proc.returncode} "
                    f"stdout={got!r} want={want!r} "
                    f"stderr={proc.stderr.strip()[:200]!r}")
            else:
                passed += 1
            proc = _run_python(path)
            got = proc.stdout.strip()
            if proc.returncode != 0 or got != want:
                failures.append(
                    f"python {name}: exit={proc.returncode} "
                    f"stdout={got!r} want={want!r}")
            else:
                passed += 1

    if failures:
        print(f"FAIL: {len(failures)} failure(s), {passed} passed")
        for f in failures:
            print(f"  - {f}")
        return 1
    print(f"PASS: hosted stack launcher {passed}/{passed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
