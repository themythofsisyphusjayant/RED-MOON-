"""Own test: selective test running v1 (`qasida test --selective`).

Checked existing first: incremental check caching
(forge_lang/cache.py) and the binary build cache existed, but
`qasida test` ran the whole suite with no selection. This adds
Blood-style selective running: skip unchanged cached passes,
or run only tests affected by --changed paths, falling back
to every test for core/unknown changes.

Everything runs against a temp mini-repo fixture; the real
suite is never executed here.
"""

import json
import os
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from forge_lang.selective_tests import (
    core_fingerprint,
    extract_dependencies,
    load_cache,
    plan_tests,
    selective_main,
    test_fingerprint,
)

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


def write(root, rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def marker_test(module):
    return (
        "import os\n"
        f"PROG = 'import \"{module}.fg\";\\n'\n"
        "with open(os.path.join(os.getcwd(), "
        f"'marker_{module}.txt'), 'a') as fh:\n"
        "    fh.write('ran\\n')\n"
        "print('ok')\n"
    )


def marker_lines(root, module):
    path = os.path.join(root, f"marker_{module}.txt")
    if not os.path.exists(path):
        return 0
    with open(path, encoding="utf-8") as fh:
        return len(fh.read().splitlines())


def actions(plan):
    return {entry["test"]: entry["action"] for entry in plan}


def main():
    with tempfile.TemporaryDirectory() as root:
        write(root, "forge.py", "# fixture shim\n")
        write(root, "pyproject.toml", "[project]\nname = 'fixture'\n")
        write(root, "forge_lang/__init__.py", "")
        write(root, "forge_lang/lexer.py", "# core fixture\n")
        write(root, "forge_lang/toolmod.py", "VALUE = 1\n")
        write(root, "forge_lang/stdlib/alpha.fg",
              "fn alpha_value() -> int { return 1; }\n")
        write(root, "forge_lang/stdlib/beta.fg",
              "fn beta_value() -> int { return 2; }\n")
        write(root, "forge_lang/stdlib/gamma.fg",
              'import "alpha.fg";\n'
              "fn gamma_value() -> int { return alpha_value(); }\n")
        write(root, "tests/run_tests.py", "# fixture suite\n")
        write(root, "tests/test_alpha_v1.py", marker_test("alpha"))
        write(root, "tests/test_beta_v1.py", marker_test("beta"))
        write(root, "tests/test_gamma_v1.py", marker_test("gamma"))
        write(root, "tests/test_fail_v1.py",
              "import os\n"
              "with open(os.path.join(os.getcwd(), "
              "'marker_fail.txt'), 'a') as fh:\n"
              "    fh.write('ran\\n')\n"
              "raise SystemExit(1)\n")
        write(root, "tests/test_glob_v1.py",
              "import glob\n"
              "print(len(glob.glob('forge_lang/stdlib/*.fg')))\n")
        # Converted Qasida test: discovered and planned
        # like a .py test (execution goes through
        # `qasida test <file.fg>` on the real repo; the
        # fixture has no real forge.py to execute it).
        write(root, "tests/test_delta_v1.fg",
              'import "forge_lang/tools_qasida/'
              'migtest_harness.fg";\n'
              'fn test_delta_v1() -> bool { return true; }\n'
              '# case program: import "alpha.fg";\n')
        write(root, "tests/test_tool_v1.py",
              "import os\nimport sys\n"
              "sys.path.insert(0, os.getcwd())\n"
              "from forge_lang.toolmod import VALUE\n"
              "assert VALUE == 1\nprint('ok')\n")
        cache = os.path.join(root, "cache.json")
        lines = []

        # Cache mode: first run executes, second skips unchanged.
        code = selective_main(root, patterns=["alpha"],
                              cache_path=cache, emit=lines.append)
        check("first cache run passes", code == 0, str(lines))
        check("first cache run executed",
              marker_lines(root, "alpha") == 1)
        lines.clear()
        code = selective_main(root, patterns=["alpha"],
                              cache_path=cache, emit=lines.append)
        check("second cache run passes", code == 0, str(lines))
        check("unchanged cached pass skipped",
              marker_lines(root, "alpha") == 1
              and any("SKIP" in line for line in lines), str(lines))

        # --list executes nothing (marker proof).
        lines.clear()
        code = selective_main(root, patterns=["beta"], list_only=True,
                              cache_path=cache, emit=lines.append)
        check("list mode rc0", code == 0)
        check("list mode executed nothing",
              marker_lines(root, "beta") == 0
              and any(line.startswith("RUN") for line in lines),
              str(lines))

        # Changed stdlib module: only dependents (incl. transitive
        # gamma -> alpha, and the stdlib-globbing test).
        plan = plan_tests(
            root, changed=["forge_lang/stdlib/alpha.fg"])
        got = actions(plan)
        check("changed alpha selects alpha test",
              got["tests/test_alpha_v1.py"] == "run", str(got))
        check("changed alpha selects transitive gamma test",
              got["tests/test_gamma_v1.py"] == "run", str(got))
        check("changed alpha selects stdlib glob test",
              got["tests/test_glob_v1.py"] == "run", str(got))
        check("changed alpha skips beta test",
              got["tests/test_beta_v1.py"] == "skip", str(got))
        check("changed alpha selects converted fg test",
              got["tests/test_delta_v1.fg"] == "run", str(got))
        check("changed alpha skips tool test",
              got["tests/test_tool_v1.py"] == "skip", str(got))

        # Changed leaf tooling module: only its importer.
        plan = plan_tests(root, changed=["forge_lang/toolmod.py"])
        got = actions(plan)
        check("changed toolmod selects importer only",
              got["tests/test_tool_v1.py"] == "run"
              and got["tests/test_alpha_v1.py"] == "skip", str(got))

        # Changed test file selects itself.
        plan = plan_tests(root, changed=["tests/test_beta_v1.py"])
        got = actions(plan)
        check("changed test selects itself only",
              got["tests/test_beta_v1.py"] == "run"
              and got["tests/test_alpha_v1.py"] == "skip", str(got))

        # Core change and unknown path select everything.
        for label, changed in (
                ("core", ["forge_lang/lexer.py"]),
                ("unknown", ["docs/whatever.md"]),
                ("ci", [".github/workflows/ci.yml"])):
            plan = plan_tests(root, changed=changed)
            check(f"changed {label} selects all",
                  all(entry["action"] == "run" for entry in plan)
                  and len(plan) == 7, str(actions(plan)))

        plan = plan_tests(
            root, changed=["tests/test_delta_v1.fg"])
        got = actions(plan)
        check("changed fg test selects itself only",
              got["tests/test_delta_v1.fg"] == "run"
              and got["tests/test_alpha_v1.py"] == "skip",
              str(got))
        plan = plan_tests(root, patterns=["delta"], cache={})
        check("pattern selects converted fg test",
              [e["test"] for e in plan]
              == ["tests/test_delta_v1.fg"], str(plan))

        # Pattern filter: substring and glob forms.
        plan = plan_tests(root, patterns=["beta"], cache={})
        check("substring pattern filters",
              [e["test"] for e in plan] == ["tests/test_beta_v1.py"],
              str(plan))
        plan = plan_tests(root, patterns=["test_a*"], cache={})
        check("glob pattern filters",
              [e["test"] for e in plan] == ["tests/test_alpha_v1.py"],
              str(plan))

        # Failed test is never cached: it reruns.
        lines.clear()
        code = selective_main(root, patterns=["fail"],
                              cache_path=cache, emit=lines.append)
        check("failing test rc1", code == 1, str(lines))
        code = selective_main(root, patterns=["fail"],
                              cache_path=cache, emit=lines.append)
        check("failed test reruns (not cached)",
              code == 1 and marker_lines(root, "fail") == 2)
        check("failed test absent from cache",
              "tests/test_fail_v1.py" not in load_cache(cache, root))

        # Fingerprint changes when a dependency changes, and the
        # cached pass is invalidated.
        info = extract_dependencies(root, "tests/test_alpha_v1.py")
        before = test_fingerprint(root, "tests/test_alpha_v1.py",
                                  info, core_fingerprint(root))
        write(root, "forge_lang/stdlib/alpha.fg",
              "fn alpha_value() -> int { return 10; }\n")
        after = test_fingerprint(root, "tests/test_alpha_v1.py",
                                 info, core_fingerprint(root))
        check("fingerprint changes with dependency", before != after)
        plan = plan_tests(root, patterns=["alpha"],
                          cache=load_cache(cache, root))
        check("changed dependency invalidates cached pass",
              plan[0]["action"] == "run"
              and plan[0]["reason"] == "fingerprint changed",
              str(plan))

        # Corrupt cache falls back to running, never crash-skips.
        with open(cache, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        check("corrupt cache loads empty", load_cache(cache, root) == {})
        lines.clear()
        code = selective_main(root, patterns=["alpha"],
                              cache_path=cache, emit=lines.append)
        check("corrupt cache reruns test",
              code == 0 and marker_lines(root, "alpha") == 2,
              str(lines))

        # JSON plan is machine-readable.
        lines.clear()
        code = selective_main(
            root, changed=["forge_lang/stdlib/beta.fg"],
            list_only=True, as_json=True, cache_path=cache,
            emit=lines.append)
        data = json.loads("\n".join(lines))
        beta = [e for e in data["plan"]
                if e["test"] == "tests/test_beta_v1.py"]
        check("json plan shape",
              code == 0 and beta and beta[0]["action"] == "run",
              str(data)[:200])

    print(f"selective tests v1: {PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
