#!/usr/bin/env python3
"""Cross-platform stdlib resolution via hidden --stdlib-dir.

Dispatch (forge_lang/dispatch.py) passes the package stdlib dir —
or the QASIDA_STDLIB override — to the hosted binary, whose
import_resolve tries user-local candidates first, then
--stdlib-dir, then the cwd-relative and /proc/self/exe fallbacks.
This is the macOS/Windows route (no /proc/self/exe there); the
tests exercise it directly so it is proven on Linux too:

1. hosted binary + --stdlib-dir imports provide.fg from a random
   cwd (no local copy, cwd has no forge_lang/stdlib);
2. QASIDA_STDLIB override through forge.py dispatch (hosted route
   asserted via QASIDA_DISPATCH_LOG) resolves from the override;
3. a user-local provide.fg beside the program shadows the
   override (local imports win);
4. a missing import is a clear "import not found" error;
5. the program-cache fingerprint records the stdlib dir (|sd=).
"""

import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOSTED = os.path.join(ROOT, "bin", "qasida-hosted")
FORGE = os.path.join(ROOT, "forge.py")
PKG_STDLIB = os.path.join(ROOT, "forge_lang", "stdlib")

PROVIDE_PROG = (
    'import "provide.fg";\n'
    "fn main() -> int {\n"
    "    let mut fs: MemFs = memfs_new();\n"
    '    fs = memfs_write(fs, "k", "v42");\n'
    '    println(memfs_read(fs, "k"));\n'
    "    return 0;\n"
    "}\n"
)
MARKER_PROG = (
    'import "provide.fg";\n'
    "fn main() -> int {\n"
    "    println(provide_marker());\n"
    "    return 0;\n"
    "}\n"
)


def write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def run(args, cwd, env=None):
    full_env = dict(os.environ)
    full_env.pop("QASIDA_STDLIB", None)
    if env:
        full_env.update(env)
    return subprocess.run(args, cwd=cwd, env=full_env,
                          capture_output=True, text=True, check=False)


def main() -> None:
    assert os.path.isfile(HOSTED), f"hosted binary missing: {HOSTED}"
    with tempfile.TemporaryDirectory() as td:
        # 1. Hosted + --stdlib-dir from a random cwd.
        prog = os.path.join(td, "uses_provide.fg")
        write(prog, PROVIDE_PROG)
        r = run([HOSTED, "run", "--stdlib-dir", PKG_STDLIB, prog], cwd=td)
        assert r.returncode == 0, f"rc={r.returncode} stderr={r.stderr}"
        assert r.stdout.strip() == "v42", repr(r.stdout)

        # 2. QASIDA_STDLIB override through dispatch (hosted route).
        override = os.path.join(td, "override_stdlib")
        os.makedirs(override)
        write(os.path.join(override, "provide.fg"),
              "fn provide_marker() -> int { return 777; }\n")
        marker = os.path.join(td, "uses_marker.fg")
        write(marker, MARKER_PROG)
        log = os.path.join(td, "dispatch.log")
        r = run([sys.executable, FORGE, "run", marker], cwd=td,
                env={"QASIDA_STDLIB": override,
                     "QASIDA_DISPATCH_LOG": log})
        assert r.returncode == 0, f"rc={r.returncode} stderr={r.stderr}"
        assert r.stdout.strip() == "777", repr(r.stdout)
        with open(log, encoding="utf-8") as f:
            assert "\thosted\t" in "\t" + f.read().replace("\n", "\t"), \
                "override run did not take the hosted route"

        # 3. User-local provide.fg shadows the override.
        shadow_dir = os.path.join(td, "shadow")
        os.makedirs(shadow_dir)
        write(os.path.join(shadow_dir, "provide.fg"),
              "fn provide_marker() -> int { return 111; }\n")
        shadow_prog = os.path.join(shadow_dir, "uses_marker.fg")
        write(shadow_prog, MARKER_PROG)
        r = run([sys.executable, FORGE, "run", shadow_prog], cwd=td,
                env={"QASIDA_STDLIB": override})
        assert r.returncode == 0, f"rc={r.returncode} stderr={r.stderr}"
        assert r.stdout.strip() == "111", repr(r.stdout)

        # 4. Missing import: clear error, nonzero exit.
        missing = os.path.join(td, "uses_missing.fg")
        write(missing, 'import "nope_missing_xyz.fg";\n'
                       "fn main() -> int { return 0; }\n")
        empty = os.path.join(td, "empty_stdlib")
        os.makedirs(empty)
        r = run([HOSTED, "run", "--stdlib-dir", empty, missing], cwd=td)
        assert r.returncode != 0, f"rc=0 stdout={r.stdout!r}"
        assert "import not found: nope_missing_xyz.fg" in r.stderr, \
            repr(r.stderr)

        # 5. Cache fingerprint records the stdlib dir.
        r = run([HOSTED, "emit", "--stdlib-dir", PKG_STDLIB, prog], cwd=td)
        assert r.returncode == 0, f"rc={r.returncode} stderr={r.stderr}"
        manifest = "/tmp/qasida_cache/m_" + prog.replace("/", "_")[:80] \
            + ".manifest"
        assert os.path.isfile(manifest), f"manifest missing: {manifest}"
        with open(manifest, encoding="utf-8") as f:
            body = f.read()
        assert "|sd=" + PKG_STDLIB + "|" in body, body[:400]
    print("stdlib_dir_v1: PASS (hosted --stdlib-dir, QASIDA_STDLIB "
          "override, local shadowing, missing-import error, "
          "fingerprint |sd=)")


if __name__ == "__main__":
    main()
