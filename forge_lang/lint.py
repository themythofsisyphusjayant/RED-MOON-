"""`qasida lint` launcher (the named Python exception).

The lint implementation itself is Qasida:
``forge_lang/tools_qasida/lint.fg`` holds rules W001-W006, the
``[lint] allow`` config, ``--fix`` edits, human/JSON output, and
exit codes. This module contains no lint logic; it only builds
and caches that program (with the hosted compiler when present,
else the Python compiler as a bootstrap) and forwards argv.
Dispatch therefore still routes ``lint`` to Python, which
immediately runs the Qasida implementation.
"""

import hashlib
import os
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_LINT_FG = os.path.join(_HERE, "tools_qasida", "lint.fg")
_STDLIB = os.path.join(_HERE, "stdlib")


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


def _cache_bin():
    with open(_LINT_FG, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()[:16]
    cache = os.environ.get("QASIDA_CACHE_DIR") or os.path.join(
        os.path.expanduser("~"), ".cache", "qasida")
    os.makedirs(cache, exist_ok=True)
    target = os.path.join(cache, f"lint-{digest}")
    if os.path.isfile(target) and os.access(target, os.X_OK):
        return target
    tmp = f"{target}.tmp{os.getpid()}"
    hosted = _hosted_bin()
    if hosted:
        cmd = [hosted, "build", _LINT_FG, "-o", tmp]
    else:
        # Bootstrap exception: no hosted binary on this platform,
        # so the Python compiler builds the Qasida lint program.
        cmd = [sys.executable, "-c",
               "import sys; from forge_lang.cli import main; "
               "raise SystemExit(main(sys.argv[1:]))",
               "build", _LINT_FG, "-o", tmp]
    _raise_stack()
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          check=False)
    if proc.returncode != 0 or not os.path.isfile(tmp):
        sys.stderr.write(proc.stdout)
        sys.stderr.write(proc.stderr)
        raise OSError("failed to build the Qasida lint program "
                      f"({_LINT_FG})")
    os.chmod(tmp, 0o755)
    os.replace(tmp, target)
    return target


def run_lint(files, json_output=False, fix=False, allow=(),
             library=False):
    """Run the Qasida lint implementation; return its exit code."""
    try:
        binary = _cache_bin()
    except OSError as e:
        print(f"qasida lint: {e}", file=sys.stderr)
        return 1
    cmd = [binary, "--stdlib", _STDLIB, "--cwd", os.getcwd()]
    if json_output:
        cmd.append("--json")
    if fix:
        cmd.append("--fix")
    if library:
        cmd.append("--lib")
    for code in allow:
        cmd += ["--allow", code]
    cmd += ["--", *files]
    _raise_stack()
    return subprocess.run(cmd, check=False).returncode
