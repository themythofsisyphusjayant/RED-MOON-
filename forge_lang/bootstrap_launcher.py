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
"""

import hashlib
import os
import platform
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


def cached_binary(name):
    """Build (once, content-keyed) and return the tool binary."""
    fg = os.path.join(HERE, "tools_qasida", f"{name}.fg")
    with open(fg, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()[:16]
    target = os.path.join(cache_dir(), f"{name}-{digest}")
    if os.path.isfile(target) and os.access(target, os.X_OK):
        return target
    tmp = f"{target}.tmp{os.getpid()}"
    hosted = _hosted_bin()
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
