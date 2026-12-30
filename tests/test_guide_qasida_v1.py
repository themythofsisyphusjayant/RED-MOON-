"""Own test: Qasida guide implementation parity.

The guide text and stdlib count live in
forge_lang/tools_qasida/guide.fg; this is the minimal harness
exception. It pins the exact guide bytes (sha256 with the live
module count normalised back to {n}), the 73-line one-screen shape, the
load-bearing needles, the live stdlib count, CLI dispatch
equality, and runs tests/guide_parity.fg (Qasida-side).

Run: python3 tests/test_guide_qasida_v1.py
"""

import hashlib
import os
import re
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from forge_lang.guide import _cache_bin, guide_text

PASS = 0
FAIL = 0

# sha256 of the guide text with "(<n> modules" normalised to
# "({n} modules" (needs/provide Services section with env
# and the Result front doors included; 73 lines since the
# typed-fails/concurrency additions, re-pinned 31 Dec 2026).
GUIDE_SHA256 = ("7a9db7db9dca012af6f926c41d9e0c6dc920e26f"
                "be8e01270725126ec50acd7b")


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS {name}")
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def main():
    text = guide_text()
    lines = text.rstrip("\n").split("\n")
    check("guide exactly 73 lines", len(lines) == 73,
          f"{len(lines)} lines")
    check("guide ends with single newline",
          text.endswith("\n") and not text.endswith("\n\n"))
    norm = re.sub(r"\(\d+ modules", "({n} modules", text)
    digest = hashlib.sha256(norm.encode()).hexdigest()
    check("guide exact bytes (count normalised)",
          digest == GUIDE_SHA256, digest)
    for needle in ("No null", "Immutable by default", "requires",
                   "capabilities", "signatures", "@derive(Json",
                   "never validate", "[bool]", "0..n", "range(n)",
                   "materializes", "needs { fs",
                   "provide { fs: memfs }", "env_get over getenv()"):
        check(f"guide names {needle!r}", needle in text)
    stdlib = os.path.join(REPO, "forge_lang", "stdlib")
    n = sum(1 for f in os.listdir(stdlib) if f.endswith(".fg"))
    check("guide stdlib count is live",
          f"({n} modules in forge_lang/stdlib/)" in text,
          f"expected {n}")

    # The Python side is a launcher only: no guide text in it.
    with open(os.path.join(REPO, "forge_lang", "guide.py"),
              encoding="utf-8") as f:
        launcher = f.read()
    check("launcher holds no guide text",
          "No null" not in launcher
          and "tools_qasida/guide.fg" in launcher)
    check("guide.fg shipped as package data path exists",
          os.path.isfile(os.path.join(
              REPO, "forge_lang", "tools_qasida", "guide.fg")))

    # CLI through dispatch prints the identical text.
    env = dict(os.environ)
    env.pop("QASIDA_COMPILER", None)
    r = subprocess.run(
        [sys.executable, os.path.join(REPO, "forge.py"), "guide"],
        cwd=REPO, capture_output=True, text=True, check=False,
        env=env)
    check("guide via dispatch rc0", r.returncode == 0,
          r.stderr[:200])
    check("guide via dispatch same text", r.stdout == text)

    # Qasida-side parity test.
    with tempfile.TemporaryDirectory() as tmp:
        proc = subprocess.run(
            [sys.executable, os.path.join(REPO, "forge.py"),
             "--python", "run",
             os.path.join(REPO, "tests", "guide_parity.fg"),
             "--", _cache_bin(), stdlib, tmp],
            cwd=REPO, capture_output=True, text=True, check=False)
        check("guide_parity.fg passes", proc.returncode == 0,
              proc.stdout[-500:] + proc.stderr[-500:])

    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
