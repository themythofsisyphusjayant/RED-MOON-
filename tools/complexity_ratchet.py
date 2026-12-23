#!/usr/bin/env python3
"""Complexity ratchet (22 Dec 2026 library day, tools review).

161 functions exceed cyclomatic complexity 10 (worst: check_call
262, gen_expr 257, gen_stmt 228); a big-bang refactor is unsafe, so
CI caps growth instead: this script fails only when a function NOT
in the baseline exceeds 20, or a baselined function's complexity
grows past its recorded value. Shrinking is always fine; re-record
with --update after a deliberate refactor.

Baseline: tools/complexity_baseline.json, keyed "file::function"
(max complexity when a name repeats in one file), generated from
`ruff check forge.py forge_lang --select C901`.

Usage: python3 tools/complexity_ratchet.py [--update]
Exit 0 = no growth, 1 = ratchet violation, 2 = ruff unavailable.
"""
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASELINE = os.path.join(ROOT, "tools", "complexity_baseline.json")
NEW_FUNCTION_CAP = 20
MSG_RE = re.compile(r"`([^`]+)` is too complex \((\d+) > \d+\)")


def current_complexities():
    ruff = os.environ.get("RUFF") or shutil.which("ruff")
    if not ruff:
        venv = os.path.expanduser(
            "~/workspace/code-review-platform/.venv-tools/bin/ruff")
        ruff = venv if os.path.isfile(venv) else None
    if not ruff:
        print("complexity ratchet: ruff not found "
              "(pip install ruff, or set RUFF=/path/to/ruff)")
        return None
    r = subprocess.run(
        [ruff, "check", "forge.py", "forge_lang", "--select", "C901",
         "--output-format", "json"],
        cwd=ROOT, capture_output=True, text=True, check=False)
    try:
        findings = json.loads(r.stdout or "[]")
    except ValueError:
        print(f"complexity ratchet: unparsable ruff output:\n{r.stdout[:500]}")
        return None
    out = {}
    for f in findings:
        m = MSG_RE.search(f.get("message", ""))
        if not m:
            continue
        rel = os.path.relpath(f["filename"], ROOT)
        key = f"{rel}::{m.group(1)}"
        out[key] = max(out.get(key, 0), int(m.group(2)))
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    current = current_complexities()
    if current is None:
        return 2
    if "--update" in argv:
        with open(BASELINE, "w", encoding="utf-8") as fh:
            json.dump(dict(sorted(current.items())), fh, indent=1)
            fh.write("\n")
        print(f"complexity baseline updated: {len(current)} functions "
              f"-> {os.path.relpath(BASELINE, ROOT)}")
        return 0
    with open(BASELINE, encoding="utf-8") as fh:
        baseline = json.load(fh)
    violations = []
    for key, cx in sorted(current.items()):
        if key in baseline:
            if cx > baseline[key]:
                violations.append(
                    f"{key}: complexity grew {baseline[key]} -> {cx}")
        elif cx > NEW_FUNCTION_CAP:
            violations.append(
                f"{key}: new function complexity {cx} > cap "
                f"{NEW_FUNCTION_CAP}")
    shrunk = [k for k in baseline
              if k not in current or current[k] < baseline[k]]
    if violations:
        print("FAIL: complexity ratchet violations:")
        for v in violations:
            print(f"  - {v}")
        return 1
    print(f"PASS: complexity ratchet ({len(current)} functions over "
          f"threshold, {len(baseline)} baselined, {len(shrunk)} shrunk/"
          f"gone, no growth, no new function over {NEW_FUNCTION_CAP})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
