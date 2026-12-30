"""`qasida daemon` launcher (the named Python exception).

The daemon implementation itself is Qasida:
``forge_lang/tools_qasida/daemon.fg`` holds the JSON-lines
protocol (ready/check/ping/shutdown, bad-JSON survival),
request validation, the in-memory LRU cache with content-key
invalidation, hit/miss accounting, and response shaping. This
module contains no daemon logic; it only builds and caches
that program (with the hosted compiler when present, else the
Python compiler as a bootstrap) and forwards stdin/stdout.
Dispatch therefore still routes ``daemon`` to Python, which
immediately runs the Qasida implementation.

On an in-memory cache miss the Qasida daemon delegates the
check itself to one ``check --incremental --error-format
json`` invocation (the argv prefix forwarded below), which
consults the on-disk diagnostics cache and produces the exact
diagnostics payload; warm hits spawn nothing.
"""

import hashlib
import os
import subprocess
import sys

from . import __version__ as VERSION

_HERE = os.path.dirname(os.path.abspath(__file__))
_DAEMON_FG = os.path.join(_HERE, "tools_qasida", "daemon.fg")


def _hosted_bin():
    env = os.environ.get("QASIDA_HOSTED_BIN")
    if env:
        return env
    bundled = os.path.join(_HERE, "bin", "qasida-hosted")
    if os.path.isfile(bundled):
        return bundled
    repo = os.path.join(os.path.dirname(_HERE), "bin",
                        "qasida-hosted")
    return repo if os.path.isfile(repo) else None


def _raise_stack():
    # The hosted compiler needs a large stack for a program this
    # size; children inherit the raised limit.
    try:
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_STACK)
        want = 256 * 1024 * 1024
        if soft < want:
            resource.setrlimit(
                resource.RLIMIT_STACK,
                (want if hard == resource.RLIM_INFINITY
                 else min(want, hard), hard))
    except (ImportError, OSError, ValueError):
        pass


def _cache_dir():
    cache = os.environ.get("QASIDA_CACHE_DIR") or os.path.join(
        os.path.expanduser("~"), ".cache", "qasida")
    os.makedirs(cache, exist_ok=True)
    return cache


def _cache_bin():
    with open(_DAEMON_FG, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()[:16]
    target = os.path.join(_cache_dir(), f"daemon-{digest}")
    if os.path.isfile(target) and os.access(target, os.X_OK):
        return target
    tmp = f"{target}.tmp{os.getpid()}"
    hosted = _hosted_bin()
    if hosted:
        cmd = [hosted, "build", _DAEMON_FG, "-o", tmp]
    else:
        # Bootstrap exception: no hosted binary on this platform,
        # so the Python compiler builds the Qasida daemon program.
        cmd = [sys.executable, "-c",
               "import sys; from forge_lang.cli import main; "
               "raise SystemExit(main(sys.argv[1:]))",
               "build", _DAEMON_FG, "-o", tmp]
    _raise_stack()
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          check=False)
    if proc.returncode != 0 or not os.path.isfile(tmp):
        sys.stderr.write(proc.stdout)
        sys.stderr.write(proc.stderr)
        raise OSError("failed to build the Qasida daemon program "
                      f"({_DAEMON_FG})")
    os.chmod(tmp, 0o755)
    os.replace(tmp, target)
    return target


def serve(stdin=None, stdout=None):
    """Run the Qasida daemon; return its exit code (0 on
    shutdown/EOF)."""
    try:
        binary = _cache_bin()
    except OSError as e:
        print(f"qasida daemon: {e}", file=sys.stderr)
        return 1
    tmp = os.path.join(_cache_dir(),
                       f"daemon-cold-{os.getpid()}.json")
    cmd = [binary, "--version", VERSION, "--cwd", os.getcwd(),
           "--tmp", tmp, "--stdout", "/dev/stdout", "--",
           sys.executable, "-c",
           "import sys; from forge_lang.cli import main; "
           "raise SystemExit(main(sys.argv[1:]))",
           "check", "--incremental", "--error-format", "json"]
    _raise_stack()
    try:
        return subprocess.run(cmd, stdin=stdin, stdout=stdout,
                              check=False).returncode
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
