"""Own test: first-run tool compile caching.

Pins the ergonomics contract of forge_lang/bootstrap_launcher:
the cache key covers the tool source and the compiler identity
(editing either misses and rebuilds), a fresh cache installs
the shipped prebuilt pkg/lint/guide/user_tests/selective
binaries only when the
manifest verifies against the current source, compiler, and
binary hashes (any mismatch falls back to compiling), and a
second invocation from another working directory reuses the
cached binary with identical output. Dispatch routes for the
three commands are unchanged.

Run: python3 tests/test_tool_cache_v1.py
"""

import hashlib
import json
import os
import platform
import subprocess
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


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def main():
    from forge_lang import bootstrap_launcher as bl
    from forge_lang.dispatch import _decide

    linux64 = (sys.platform == "linux"
               and platform.machine() in ("x86_64", "AMD64"))

    # Dispatch parity: lint/pkg/guide stay Python-deferred.
    for argv in (["lint", "x.fg"], ["pkg", "init", "demo"],
                 ["guide"]):
        check(f"dispatch {argv[0]} deferred to python",
              _decide(argv)[0] == "python", str(_decide(argv)))

    # Shipped manifest verifies against this tree. If a tool
    # source or the hosted compiler changes, this fails until
    # bin/tools is rebuilt (recipe in docs/COMPILE_TIME.md),
    # which is what keeps first runs fast instead of silently
    # falling back to a minute-long compile.
    shipped = os.path.join(REPO, "forge_lang", "bin", "tools")
    with open(os.path.join(shipped, "manifest.json")) as f:
        manifest = json.load(f)
    check("manifest platform", manifest["platform"]
          == "linux-x86_64")
    for name in ("pkg", "lint", "guide", "user_tests",
                 "selective"):
        entry = manifest["tools"][name]
        src = os.path.join(REPO, "forge_lang", "tools_qasida",
                           f"{name}.fg")
        check(f"{name} manifest source hash current",
              entry["source_sha256"] == sha(src))
        check(f"{name} manifest compiler id current",
              entry["compiler_id"] == bl.compiler_id())
        check(f"{name} manifest binary hash current",
              entry["binary_sha256"]
              == sha(os.path.join(shipped, name)))

    with tempfile.TemporaryDirectory() as cache:
        os.environ["QASIDA_CACHE_DIR"] = cache
        os.environ.pop("QASIDA_NO_SHIPPED_TOOLS", None)
        os.environ.pop("QASIDA_SHIPPED_TOOLS_DIR", None)

        # Fresh cache: guide installs the shipped binary
        # byte-for-byte instead of compiling (Linux x86_64);
        # elsewhere it compiles, which this test does not pay
        # for, so only the key shape is checked there.
        target = bl.cache_target("guide")
        check("cache target inside cache dir",
              os.path.dirname(target) == cache)
        if linux64:
            got = bl.cached_binary("guide")
            check("fresh cache installs shipped guide",
                  got == target
                  and sha(got) == sha(os.path.join(
                      shipped, "guide")))
            stamp = os.stat(got)
            again = bl.cached_binary("guide")
            check("second call hits cache untouched",
                  again == got
                  and os.stat(again).st_ino == stamp.st_ino
                  and os.stat(again).st_mtime_ns
                  == stamp.st_mtime_ns)

            # Cross-cwd reuse with identical output through
            # the real CLI dispatch.
            outs = []
            for sub in ("a", "b"):
                cwd = os.path.join(cache, sub)
                os.makedirs(cwd)
                env = dict(os.environ, QASIDA_CACHE_DIR=cache)
                proc = subprocess.run(
                    [sys.executable,
                     os.path.join(REPO, "forge.py"), "guide"],
                    cwd=cwd, env=env, capture_output=True, check=False,
                    text=True, timeout=120)
                outs.append((proc.returncode, proc.stdout))
            check("guide identical output from two cwds",
                  outs[0] == outs[1] and outs[0][0] == 0
                  and len(outs[0][1]) > 1000)
            check("cache file untouched by second cwd run",
                  os.stat(target).st_mtime_ns
                  == stamp.st_mtime_ns)

    # Key invalidation and manifest-mismatch fallback, on a
    # fake tree so no real source is mutated and no compile
    # is paid for.
    with tempfile.TemporaryDirectory() as td:
        fake = os.path.join(td, "forge_lang")
        os.makedirs(os.path.join(fake, "tools_qasida"))
        os.makedirs(os.path.join(fake, "bin", "tools"))
        src = os.path.join(fake, "tools_qasida", "guide.fg")
        with open(src, "w") as f:
            f.write("fn main() -> int { return 0; }\n")
        fake_hosted = os.path.join(td, "qasida-hosted")
        with open(fake_hosted, "wb") as f:
            f.write(b"compiler v1")
        shipped_bin = os.path.join(fake, "bin", "tools",
                                   "guide")
        with open(shipped_bin, "w") as f:
            f.write("#!/bin/sh\necho shipped\n")
        os.chmod(shipped_bin, 0o755)

        old_here = bl.HERE
        old_env = {k: os.environ.get(k) for k in
                   ("QASIDA_CACHE_DIR", "QASIDA_HOSTED_BIN",
                    "QASIDA_SHIPPED_TOOLS_DIR",
                    "QASIDA_NO_SHIPPED_TOOLS", "QASIDA_COMPILER")}
        try:
            bl.HERE = fake
            os.environ["QASIDA_CACHE_DIR"] = os.path.join(
                td, "cache")
            os.environ["QASIDA_HOSTED_BIN"] = fake_hosted
            os.environ.pop("QASIDA_SHIPPED_TOOLS_DIR", None)
            os.environ.pop("QASIDA_NO_SHIPPED_TOOLS", None)
            os.environ.pop("QASIDA_COMPILER", None)

            entry = {"source_sha256": sha(src),
                     "compiler_id": bl.compiler_id(),
                     "binary_sha256": sha(shipped_bin)}
            manifest_path = os.path.join(
                fake, "bin", "tools", "manifest.json")

            def write_manifest(e):
                with open(manifest_path, "w") as f:
                    json.dump({"format": 1,
                               "platform": "linux-x86_64",
                               "tools": {"guide": e}}, f)

            target = bl.cache_target("guide")
            write_manifest(entry)
            if linux64:
                check("verified manifest installs shipped",
                      bl._install_shipped(
                          "guide", target, fake_hosted)
                      and read_text(target)
                      == "#!/bin/sh\necho shipped\n")
                os.unlink(target)
                for field in ("source_sha256", "compiler_id",
                              "binary_sha256"):
                    bad = dict(entry, **{field: "0" * 64})
                    write_manifest(bad)
                    check(f"manifest {field} mismatch refuses",
                          not bl._install_shipped(
                              "guide", target, fake_hosted)
                          and not os.path.exists(target))
                write_manifest(entry)
                os.environ["QASIDA_NO_SHIPPED_TOOLS"] = "1"
                check("opt-out env refuses shipped",
                      not bl._install_shipped(
                          "guide", target, fake_hosted))
                os.environ.pop("QASIDA_NO_SHIPPED_TOOLS")

            # Source touch invalidates the key.
            with open(src, "a") as f:
                f.write("// touched\n")
            check("source touch changes cache target",
                  bl.cache_target("guide") != target)
            target2 = bl.cache_target("guide")
            # Compiler upgrade invalidates the key.
            with open(fake_hosted, "wb") as f:
                f.write(b"compiler v2")
            check("compiler change changes cache target",
                  bl.cache_target("guide") != target2)
        finally:
            bl.HERE = old_here
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
