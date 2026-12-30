"""Own test: shared bootstrap launcher for Qasida tools.

Seeds the content-keyed cache with fake executables and checks
lint/daemon resolve through the shared helper without building,
plus cache-dir env handling. Real build/run parity is covered
unchanged by test_lint_qasida_v1.py / test_daemon_qasida_v1.py.

Run: python3 tests/test_bootstrap_launcher_v1.py
"""

import hashlib
import os
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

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


def main():
    with tempfile.TemporaryDirectory() as cache:
        os.environ["QASIDA_CACHE_DIR"] = cache
        from forge_lang import bootstrap_launcher as bl
        from forge_lang.daemon import _cache_bin as daemon_bin
        from forge_lang.lint import _cache_bin as lint_bin

        check("cache_dir honours QASIDA_CACHE_DIR",
              bl.cache_dir() == cache)
        check("stdlib path exists", os.path.isdir(bl.STDLIB))
        check("CLI prefix runs forge_lang.cli",
              "forge_lang.cli" in bl.CLI[2])
        bl.raise_stack()
        check("raise_stack does not raise", True)
        for name, fn in (("lint", lint_bin), ("daemon", daemon_bin)):
            fg = os.path.join(REPO, "forge_lang", "tools_qasida",
                              f"{name}.fg")
            with open(fg, "rb") as f:
                digest = hashlib.sha256(f.read()).hexdigest()[:16]
            seeded = os.path.join(cache, f"{name}-{digest}")
            with open(seeded, "w") as f:
                f.write("#!/bin/sh\nexit 0\n")
            os.chmod(seeded, 0o755)
            check(f"{name} cache hit via shared helper",
                  fn() == seeded and bl.cached_binary(name) == seeded)
        try:
            bl.cached_binary("no_such_tool_xyz")
            check("missing tool raises", False)
        except OSError:
            check("missing tool raises", True)
    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
