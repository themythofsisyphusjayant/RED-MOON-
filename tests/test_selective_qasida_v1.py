"""Own test: selective tests Qasida implementation parity.

The implementation lives in forge_lang/tools_qasida/selective.fg;
forge_lang/selective_tests.py is only a launcher. Parity rule:
selection may run MORE than the old Python implementation,
never fewer. The real-repo checks pin the pre-migration oracle
run sets (captured 30 Dec 2026) as subsets of the new run sets
for representative changed paths. Fixture checks cover the
superset extraction cases, cache version 2, timeout, and JSON.
Runs tests/selective_parity.fg (Qasida-side).

Run: python3 tests/test_selective_qasida_v1.py
"""

import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from forge_lang.selective_tests import (
    _cache_bin,
    default_cache_path,
    extract_dependencies,
    load_cache,
    plan_tests,
    save_cache,
    selective_main,
)

PASS = 0
FAIL = 0

# Pre-migration oracle run sets (subset assertions).
ORACLE = {
    "forge_lang/stdlib/crc32.fg": {
        "tests/test_assurance_v1.py",
        "tests/test_capabilities_v1.py",
        "tests/test_crc32_v1.py",
        "tests/test_file_effects_v1.py",
        "tests/test_guide_qasida_v1.py",
        "tests/test_specs_v1.py",
    },
    "forge_lang/lint.py": {
        "tests/test_bootstrap_launcher_v1.py",
        "tests/test_lint_qasida_v1.py",
    },
}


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


def run_set(plan):
    return {e["test"] for e in plan if e["action"] == "run"}


def main():
    # Launcher holds no selective logic.
    with open(os.path.join(REPO, "forge_lang",
                           "selective_tests.py"),
              encoding="utf-8") as f:
        launcher = f.read()
    check("launcher forwards to selective.fg",
          "tools_qasida/selective.fg" in launcher
          and "extract_dependencies" in launcher)
    check("launcher has no extraction logic",
          "ast.parse" not in launcher
          and "CORE_FILES" not in launcher)
    check("selective.fg exists as package data path",
          os.path.isfile(os.path.join(
              REPO, "forge_lang", "tools_qasida",
              "selective.fg")))

    # Real-repo oracle superset for representative changes.
    for changed, oracle in ORACLE.items():
        got = run_set(plan_tests(REPO, changed=[changed]))
        check(f"changed {changed} superset of oracle",
              oracle <= got, f"missing {sorted(oracle - got)}")
    for changed in ("forge_lang/lexer.py", "docs/whatever.md",
                    "forge_lang/tools_qasida/selective.fg",
                    "forge_lang/selective_tests.py"):
        plan = plan_tests(REPO, changed=[changed])
        check(f"changed {changed} selects all",
              plan and all(e["action"] == "run" for e in plan))

    with tempfile.TemporaryDirectory() as root:
        write(root, "forge.py", "# fixture\n")
        write(root, "pyproject.toml", "[project]\n")
        write(root, "forge_lang/__init__.py", "")
        write(root, "forge_lang/lexer.py", "# core\n")
        write(root, "forge_lang/toolmod.py", "VALUE = 1\n")
        write(root, "forge_lang/stdlib/alpha.fg",
              "fn a() -> int { return 1; }\n")
        write(root, "tests/run_tests.py", "# suite\n")
        # Superset extraction: from-import, join-glob, concat,
        # comment path, dynamic dotted name.
        write(root, "tests/test_mix_v1.py",
              "import glob, os\n"
              "from forge_lang import toolmod\n"
              "# see forge_lang/stdlib/alpha.fg\n"
              "X = glob.glob(os.path.join(\n"
              "    ROOT, 'forge_lang', 'stdlib', '*.fg'))\n"
              "Y = 'forge_lang/' + 'toolmod.py'\n"
              "print(toolmod.VALUE)\n")
        info = extract_dependencies(root, "tests/test_mix_v1.py")
        check("extract from-import dep",
              "forge_lang/toolmod.py" in info["deps"], str(info))
        check("extract comment stdlib dep",
              "forge_lang/stdlib/alpha.fg" in info["deps"],
              str(info))
        check("extract join glob scope",
              "stdlib" in info["scopes"], str(info))
        check("extract invokes_core conservative",
              info["invokes_core"] is True)
        plan = plan_tests(
            root, changed=["forge_lang/stdlib/alpha.fg"])
        check("changed alpha selects mix test",
              run_set(plan) == {"tests/test_mix_v1.py"},
              str(plan))

        # Cache v2 roundtrip preserves other roots; a v1 entry
        # never skips (fingerprint composition changed).
        cache = os.path.join(root, "cache.json")
        with open(cache, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "roots": {
                "/other": {"tests": {
                    "tests/test_x.py": {
                        "fingerprint": "abc",
                        "passed_at": 1}}}}}, fh)
        save_cache(cache, root,
                   {"tests/test_mix_v1.py": "fp1",
                    "user-test:prog.fg": "fp2"})
        with open(cache, encoding="utf-8") as fh:
            data = json.load(fh)
        check("cache version bumped to 2",
              data.get("version") == 2, str(data)[:200])
        check("cache preserves other root",
              data["roots"]["/other"]["tests"]
              ["tests/test_x.py"]["fingerprint"] == "abc")
        check("load_cache roundtrip",
              load_cache(cache, root).get(
                  "tests/test_mix_v1.py") == "fp1")
        save_cache(cache, root, {"tests/test_mix_v1.py": None})
        check("save_cache delete removes entry",
              "tests/test_mix_v1.py"
              not in load_cache(cache, root))

        # Timeout: status timeout, rc1, never cached.
        write(root, "tests/test_slow_v1.py",
              "import time\ntime.sleep(30)\n")
        lines = []
        code = selective_main(root, patterns=["slow"],
                              cache_path=cache, timeout=0.2,
                              emit=lines.append)
        check("timeout rc1", code == 1, str(lines))
        check("timeout reported",
              any("timed out" in line for line in lines),
              str(lines))
        check("timeout not cached",
              "tests/test_slow_v1.py"
              not in load_cache(cache, root))

        # JSON results shape.
        write(root, "tests/test_ok_v1.py", "print('ok')\n")
        lines.clear()
        code = selective_main(root, patterns=["ok_v1"],
                              changed=["tests/test_ok_v1.py"],
                              as_json=True, cache_path=cache,
                              emit=lines.append)
        results = json.loads("\n".join(lines))["results"]
        check("json results passed",
              code == 0 and results
              and results[0]["status"] == "passed",
              str(results)[:200])

        # Qasida-side parity test against the binary directly.
        proc = subprocess.run(
            [sys.executable, os.path.join(REPO, "forge.py"),
             "--python", "run",
             os.path.join(REPO, "tests", "selective_parity.fg"),
             "--", _cache_bin(), root, sys.executable],
            cwd=REPO, capture_output=True, text=True, check=False)
        check("selective_parity.fg passes",
              proc.returncode == 0,
              proc.stdout[-500:] + proc.stderr[-500:])

    # Default cache path honours the env override (forwarded).
    old = os.environ.get("QASIDA_TEST_CACHE")
    os.environ["QASIDA_TEST_CACHE"] = "/tmp/sel-cache-x.json"
    try:
        check("default cache env override",
              default_cache_path() == "/tmp/sel-cache-x.json")
    finally:
        if old is None:
            os.environ.pop("QASIDA_TEST_CACHE", None)
        else:
            os.environ["QASIDA_TEST_CACHE"] = old

    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
