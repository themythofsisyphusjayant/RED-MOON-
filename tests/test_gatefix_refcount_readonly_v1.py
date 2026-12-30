"""Gate-fix slice A (30 Dec 2026 wave gate 3): three failures.

1. Clean-room 742/743: stdlib cow.fg rejected by the hosted
   checker -- ``refcount() needs an array, got readonly [int]``
   in cow_is_shared (non-mut Cow param binds readonly, deep
   readonly makes c.data a readonly [int]). refcount() is a
   read-only observation like len(): the Python checker already
   accepts a readonly array (elem_type strips readonly); the
   hosted checker (examples/selfhost_check.fg) did not. Pinned
   here on both compilers: readonly array param, readonly
   struct field, the real cow.fg import, and the negative
   controls (readonly struct and int still rejected).
2. Launcher argv 15/17: dispatch._hosted_argv inserts the
   hidden --stdlib-dir flag after core subcommands. That is
   intentional and correct (cross-platform stdlib resolution;
   test_stdlib_dir_v1.py pins it end to end) -- the stale
   expectation lived in test_hosted_stack_launcher_v1.py, now
   updated. Pinned here too: exact hidden-flag shape, and
   program args after the file are never touched.
3. CI mypy: diagnostics.py reused the except-block name `e`
   as a loop variable (mypy misc). The renamed loop is
   exercised functionally here (multi-error recovery on a
   file with imports); mypy itself gates in CI.

Python test harness (named exception to .fg-default): it must
drive both compiler binaries and import dispatch/diagnostics
directly, like the existing tests/test_*_v1.py harness files.
Run: python3 tests/test_gatefix_refcount_readonly_v1.py
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

HOSTED = os.path.join(ROOT, "bin", "qasida-hosted")
if not os.path.exists(HOSTED):
    HOSTED = os.path.join(ROOT, "forge_lang", "bin", "qasida-hosted")

OK_CASES = [
    ("readonly array param",
     ("fn probe(xs: [int]) -> int {\n"
     "    if refcount(xs) > 0 { return 1; }\n"
     "    return 0;\n"
     "}\n"
     "fn main() -> int { println(probe([1, 2])); return 0; }\n"),
     "1\n"),
    ("readonly struct field",
     ("struct Box { data: [int]; }\n"
     "fn probe(b: Box) -> int {\n"
     "    if refcount(b.data) > 0 { return 1; }\n"
     "    return 0;\n"
     "}\n"
     "fn main() -> int {\n"
     "    println(probe(Box { data: [1, 2] }));\n"
     "    return 0;\n"
     "}\n"),
     "1\n"),
    ("cow.fg import",
     ("import \"cow.fg\";\n"
     "fn main() -> int {\n"
     "    let c = cow_new([1, 2]);\n"
     "    let d = c;\n"
     "    let e = cow_set(d, 0, 99);\n"
     "    println(cow_get(c, 0));\n"
     "    println(cow_get(e, 0));\n"
     "    if cow_is_shared(c) { println(1); } else { println(0); }\n"
     "    let f = cowf_new([1.5]);\n"
     "    if cowf_is_shared(f) { println(1); } else { println(0); }\n"
     "    return 0;\n"
     "}\n"),
     None),  # shared-ness value is compiler-count dependent
]

ERR_CASES = [
    ("readonly struct rejected",
     ("struct Box { data: [int]; }\n"
     "fn probe(b: Box) -> int { return refcount(b); }\n"
     "fn main() -> int { return probe(Box { data: [1] }); }\n"),
     "refcount() needs an array"),
    ("int rejected",
     "fn main() -> int { println(refcount(5)); return 0; }\n",
     "refcount() needs an array"),
]


def run(args):
    return subprocess.run(args, cwd=ROOT, capture_output=True,
                          text=True, check=False, timeout=180)


def main():
    failures = []
    passed = 0

    def check(name, ok, detail=""):
        nonlocal passed
        print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
        if ok:
            passed += 1
        else:
            failures.append(name)

    with tempfile.TemporaryDirectory() as td:
        for name, prog, want in OK_CASES:
            p = os.path.join(td, "ok.fg")
            with open(p, "w", encoding="utf-8") as f:
                f.write(prog)
            for label, cmd in (
                    ("hosted", [HOSTED, "run", p]),
                    ("python", [sys.executable,
                                os.path.join(ROOT, "forge.py"),
                                "--python", "run", p])):
                r = run(cmd)
                ok = r.returncode == 0 and (want is None
                                            or r.stdout == want)
                if want is None:
                    # COW isolation value is not pinned here:
                    # mut-inout semantics (landed after this
                    # slice) changed cow_set caller visibility;
                    # test_cow_v1 owns that contract. This test
                    # pins that cow.fg checks/runs and the
                    # written value reads back as 99.
                    lines = r.stdout.splitlines()
                    ok = ok and len(lines) == 4 and lines[1] == "99"
                check(f"{name} ({label})", ok,
                      f"rc={r.returncode} out={r.stdout!r} "
                      f"err={r.stderr.strip()[:160]!r}")
        for name, prog, frag in ERR_CASES:
            p = os.path.join(td, "err.fg")
            with open(p, "w", encoding="utf-8") as f:
                f.write(prog)
            for label, cmd in (
                    ("hosted", [HOSTED, "check", p]),
                    ("python", [sys.executable,
                                os.path.join(ROOT, "forge.py"),
                                "--python", "check", p])):
                r = run(cmd)
                check(f"{name} ({label})",
                      r.returncode != 0
                      and frag in (r.stderr + r.stdout),
                      f"rc={r.returncode} "
                      f"err={r.stderr.strip()[:160]!r}")

        # 3. Diagnostics multi-error recovery with imports
        # (the loop whose variable mypy rejected).
        bad = os.path.join(td, "bad.fg")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("import \"cow.fg\";\n"
                    "fn main() -> int {\n"
                    "    let a: int = \"x\";\n"
                    "    let b: int = true;\n"
                    "    return a + b;\n"
                    "}\n")
        from forge_lang.diagnostics import collect_file_diagnostics
        _src, res = collect_file_diagnostics(bad, all_sites=True)
        lines = sorted(e.line for e in res["errors"])
        check("diagnostics recovers both errors with imports",
              lines == [3, 4], f"lines={lines}")

    # 2. Hidden-flag argv shape; program args untouched.
    from forge_lang import dispatch as D
    stdlib = D._stdlib_dir()
    hidden = ["--stdlib-dir", stdlib] if stdlib else []
    check("check argv hidden flags exact",
          D._hosted_argv(["check", "x.fg"])
          == ["check"] + hidden + ["x.fg"])
    argv = D._hosted_argv(["run", "x.fg", "--stdlib-dir", "arg"])
    check("run program args untouched",
          argv[:1 + len(hidden)] == ["run"] + hidden
          and argv[-3:] == ["x.fg", "--stdlib-dir", "arg"],
          f"argv={argv!r}")
    check("bare --version gets no hidden flags",
          D._hosted_argv(["--version"]) == ["--version"])

    if failures:
        print(f"FAIL: {len(failures)} failure(s), {passed} passed")
        return 1
    print(f"PASS: gatefix refcount/readonly {passed}/{passed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
