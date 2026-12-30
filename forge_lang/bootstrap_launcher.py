"""Shared bootstrap launcher for Qasida-implemented tools.

The named Python exception, kept as small as possible: no tool
logic, only locate/build/cache a ``tools_qasida/<name>.fg``
program (hosted compiler when present and runnable, else the
Python compiler as bootstrap) for a thin per-tool launcher to
forward to. The bundled hosted binary is Linux x86_64 only
(same rule as forge_lang/launcher.py): on any other platform,
or when it cannot be executed at all, the Python compiler
builds the tool instead.
Future Qasida tools (e.g. selective tests) reuse this instead
of duplicating build/cache logic in Python.

First-run cost: compiling a tool from source takes tens of
seconds (the hosted compiler's emit plus ``cc -O2`` on the
generated C), so the cache is content-keyed and shared across
invocations and working directories, and the everyday tools
(``pkg``, ``lint``, ``guide``, plus ``user_tests`` and
``selective`` behind ``qasida test``) also ship as prebuilt
Linux x86_64 binaries under ``bin/tools/``. A shipped binary
is installed into the cache only when its manifest entry
matches the current tool source, the current compiler, and
the shipped file's own hash; any mismatch falls back to
compiling from source, so a stale shipment can never run.
Set ``QASIDA_NO_SHIPPED_TOOLS=1`` to always compile.
"""

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
STDLIB = os.path.join(HERE, "stdlib")
CLI = [sys.executable, "-c",  # argv prefix running the Python CLI
       ("import sys; from forge_lang.cli import main; "
        "raise SystemExit(main(sys.argv[1:]))")]


def _hosted_bin():
    if os.environ.get("QASIDA_COMPILER") == "python":
        return None
    env = os.environ.get("QASIDA_HOSTED_BIN")
    if env:
        return env
    if (sys.platform != "linux"
            or platform.machine() not in ("x86_64", "AMD64")):
        return None
    for cand in (os.path.join(HERE, "bin", "qasida-hosted"),
                 os.path.join(os.path.dirname(HERE), "bin",
                              "qasida-hosted")):
        if os.path.isfile(cand):
            return cand
    return None


def raise_stack():
    # Hosted compiler needs a large stack; children inherit it.
    try:
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_STACK)
        want = 256 * 1024 * 1024
        if soft < want:
            resource.setrlimit(resource.RLIMIT_STACK, (
                want if hard == resource.RLIM_INFINITY
                else min(want, hard), hard))
    except (ImportError, OSError, ValueError):
        pass


def cache_dir():
    cache = os.environ.get("QASIDA_CACHE_DIR") or os.path.join(
        os.path.expanduser("~"), ".cache", "qasida")
    os.makedirs(cache, exist_ok=True)
    return cache


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def compiler_id(hosted=None):
    """Content identity of the compiler that would build a tool.

    The hosted binary is identified by its own hash; the Python
    bootstrap compiler by the hash of its front end, code
    generators, and C runtime headers. Either way, upgrading
    the compiler changes the id and therefore every tool cache
    key, so a binary built by an older compiler is never
    reused after an upgrade.
    """
    if hosted is None:
        hosted = _hosted_bin()
    if hosted and os.path.isfile(hosted):
        return "hosted:" + _sha256_file(hosted)
    digest = hashlib.sha256()
    names = ["__init__.py", "lexer.py", "parser.py", "checker.py",
             "compiler.py", "codegen.py", "codegen_expr.py",
             "codegen_stmt.py"]
    runtime = os.path.join(HERE, "runtime")
    if os.path.isdir(runtime):
        names += [os.path.join("runtime", n)
                  for n in sorted(os.listdir(runtime))
                  if n.endswith(".h")]
    for name in names:
        path = os.path.join(HERE, name)
        if os.path.isfile(path):
            digest.update(name.encode())
            digest.update(b"\0")
            with open(path, "rb") as f:
                digest.update(f.read())
            digest.update(b"\0")
    return "python:" + digest.hexdigest()


def _tool_source(name):
    return os.path.join(HERE, "tools_qasida", f"{name}.fg")


def cache_target(name, hosted=None):
    """Cache path for a tool, without building anything.

    Keyed on the tool source and the compiler identity, so
    editing the source or upgrading the compiler misses the
    cache and rebuilds; an unchanged pair hits across
    invocations and working directories.
    """
    with open(_tool_source(name), "rb") as f:
        source = f.read()
    digest = hashlib.sha256(
        source + b"\0" + compiler_id(hosted).encode()
    ).hexdigest()[:16]
    return os.path.join(cache_dir(), f"{name}-{digest}")


def _shipped_dir():
    return (os.environ.get("QASIDA_SHIPPED_TOOLS_DIR")
            or os.path.join(HERE, "bin", "tools"))


def _install_shipped(name, target, hosted):
    """Install a shipped prebuilt tool into the cache.

    Returns True only when the platform matches and the
    manifest entry verifies against the current tool source,
    the current compiler, and the shipped binary itself.
    Every other outcome returns False and the caller compiles
    from source; a shipped binary is an optimisation, never
    a failure and never trusted unverified.
    """
    if os.environ.get("QASIDA_NO_SHIPPED_TOOLS") == "1":
        return False
    if (sys.platform != "linux"
            or platform.machine() not in ("x86_64", "AMD64")):
        return False
    shipped_dir = _shipped_dir()
    binary = os.path.join(shipped_dir, name)
    try:
        with open(os.path.join(shipped_dir, "manifest.json"),
                  encoding="utf-8") as f:
            entry = json.load(f)["tools"][name]
        if entry["source_sha256"] != _sha256_file(
                _tool_source(name)):
            return False
        if entry["compiler_id"] != compiler_id(hosted):
            return False
        if entry["binary_sha256"] != _sha256_file(binary):
            return False
        tmp = f"{target}.tmp{os.getpid()}"
        shutil.copyfile(binary, tmp)
        os.chmod(tmp, 0o755)
        os.replace(tmp, target)
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return True


def cached_binary(name):
    """Build (once, content-keyed) and return the tool binary."""
    fg = _tool_source(name)
    hosted = _hosted_bin()
    target = cache_target(name, hosted)
    if os.path.isfile(target) and os.access(target, os.X_OK):
        return target
    if _install_shipped(name, target, hosted):
        return target
    tmp = f"{target}.tmp{os.getpid()}"
    raise_stack()
    proc = None
    if hosted:
        try:
            proc = subprocess.run(
                [hosted, "build", fg, "-o", tmp],
                capture_output=True, text=True, check=False)
        except OSError:
            # Present but not executable here (wrong OS/arch):
            # fall through to the Python bootstrap build. A
            # hosted build that runs and fails (rc != 0) is a
            # real failure and is reported below, not retried.
            proc = None
    if proc is None:
        proc = subprocess.run(
            [*CLI, "build", fg, "-o", tmp],
            capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not os.path.isfile(tmp):
        sys.stderr.write(proc.stdout)
        sys.stderr.write(proc.stderr)
        raise OSError(f"failed to build the Qasida {name} "
                      f"program ({fg})")
    os.chmod(tmp, 0o755)
    os.replace(tmp, target)
    return target
