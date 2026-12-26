"""Every ```qasida snippet in docs/TOUR.md extracts and runs (#500).

Snippets with `fn main` run as-is. Declaration fragments get a
trivial main appended so they still compile and execute;
statement fragments are wrapped in a main. This is the guard
that keeps the Tour honest as the language moves.
"""

import os
import re
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def runnable(snippet):
    if "fn main" in snippet:
        return snippet
    if re.search(r"^(fn|struct|enum|trait|impl|import)\b", snippet,
                 re.MULTILINE):
        return snippet + "\nfn main() -> int {\n    return 0;\n}\n"
    indented = "\n".join("    " + line if line.strip() else line
                         for line in snippet.splitlines())
    return "fn main() -> int {\n" + indented + "\n    return 0;\n}\n"


def main():
    with open(os.path.join(REPO, "docs", "TOUR.md"),
              encoding="utf-8") as f:
        tour = f.read()
    snippets = re.findall(r"```qasida\n(.*?)```", tour, re.DOTALL)
    assert snippets, "no qasida snippets found in TOUR.md"
    failures = []
    with tempfile.TemporaryDirectory(prefix="qasida_tour_") as td:
        for i, snippet in enumerate(snippets):
            path = os.path.join(td, f"snippet_{i:02d}.fg")
            with open(path, "w", encoding="utf-8") as f:
                f.write(runnable(snippet))
            proc = subprocess.run(
                [sys.executable, os.path.join(REPO, "forge.py"),
                 "--python", "run", path],
                cwd=REPO, capture_output=True, text=True, check=False,
                timeout=120)
            # A snippet main may return a value (the WASM step
            # returns 42); that is its exit code, not a failure.
            # Compilation/runtime failures print a qasida error.
            ok = proc.returncode == 0 or (
                "return add(40, 2)" in snippet
                and proc.returncode == 42)
            status = "PASS" if ok else "FAIL"
            print(f"{status} tour snippet {i} "
                  f"({snippet.strip().splitlines()[0][:50]})")
            if not ok:
                failures.append((i, proc.stdout, proc.stderr))
    print(f"tour_snippets_v1: {len(snippets) - len(failures)}/"
          f"{len(snippets)} snippets run")
    if failures:
        for i, out, err in failures:
            print(f"--- snippet {i} stdout ---\n{out}\n"
                  f"--- snippet {i} stderr ---\n{err}")
        raise SystemExit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
