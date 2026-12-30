#!/usr/bin/env python3
"""Installed `qasida` entry point — hosted-first dispatch (3.0.0).

Ships the hosted compiler in the wheel: the prebuilt Linux-x86_64
binary lives at forge_lang/bin/qasida-hosted (package data, copied
from the repo's bin/qasida-hosted — same bytes, verified by md5 at
release time). The dispatch rule lives in forge_lang/dispatch.py,
shared with forge.py: invocations on the hosted CLI's proven surface
exec the hosted binary; everything else runs the Python compiler
(forge_lang.cli, the reference and fallback).

Platform: the bundled binary is Linux x86_64 only. On any other
platform (or when the binary is missing/not executable) this falls
back to the Python compiler — the installed command always works,
it just compiles with Python there.

Environment (same as forge.py):
    QASIDA_COMPILER=python   force the Python compiler
    QASIDA_HOSTED_BIN=<path> use a different hosted binary
    QASIDA_DISPATCH_LOG=<file> append one line per invocation
        ("hosted|python <reason> <argv...>")
    qasida --python <cmd> ...  (--python must come first)
"""
import os
import platform
import sys

from .dispatch import (
    _decide,
    _hosted_argv,
    _log_dispatch,
    _run_hosted_plain_check,
)

_BUNDLED_BIN = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "bin", "qasida-hosted")



def _hosted_bin():
    return os.environ.get("QASIDA_HOSTED_BIN") or _BUNDLED_BIN


def _run_python(argv, reason):
    from forge_lang.cli import main as py_main
    return py_main(argv)


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    # --python must come first: anywhere else it would be a subcommand
    # flag or a program arg, and Python's own argparse owns it there.
    if argv and argv[0] == "--python":
        argv = argv[1:]
        _log_dispatch("python", "--python flag", argv)
        return _run_python(argv, "--python flag")
    if os.environ.get("QASIDA_COMPILER") == "python":
        _log_dispatch("python", "QASIDA_COMPILER=python", argv)
        return _run_python(argv, "QASIDA_COMPILER=python")
    route, reason = _decide(argv)
    _log_dispatch(route, reason, argv)
    if route == "python":
        return _run_python(argv, reason)
    # Hosted route: Linux x86_64 only; anything else uses Python.
    if sys.platform != "linux" or platform.machine() not in ("x86_64", "AMD64"):
        _log_dispatch("python", "hosted binary is Linux x86_64 only", argv)
        return _run_python(argv, "non-Linux platform")
    hosted = _hosted_bin()
    if not os.path.isfile(hosted):
        print(f"qasida: warning: hosted compiler not found at {hosted}; "
              "using Python fallback", file=sys.stderr)
        _log_dispatch("python", "hosted binary missing", argv)
        return _run_python(argv, "hosted binary missing")
    if not os.access(hosted, os.X_OK):
        try:
            os.chmod(hosted, 0o755)  # nosec B103 — executable compiler binary
        except OSError:
            pass
    if not os.access(hosted, os.X_OK):
        print(f"qasida: warning: hosted compiler at {hosted} is not executable; "
              "using Python fallback", file=sys.stderr)
        _log_dispatch("python", "hosted binary not executable", argv)
        return _run_python(argv, "hosted binary not executable")
    # Raise the stack for the hosted compiler, exactly like the
    # repo shim (forge.py). Without this the installed command
    # segfaulted (exit 139) on ordinary programs whose checker
    # recursion exceeds the default 8 MB stack, while
    # `python3 forge.py` compiled them fine. For `run` the
    # original limit is passed through so the spawned program
    # does not inherit the raise.
    hosted_argv = _hosted_argv(argv)
    # Plain check: hosted first, rich multi-error diagnostics
    # only when the hosted checker rejects the file (dispatch.py).
    rich_rc = _run_hosted_plain_check(hosted, argv, hosted_argv)
    if rich_rc is not None:
        return rich_rc
    os.execv(hosted, [hosted] + hosted_argv)
    return 1  # execv only returns on failure


if __name__ == "__main__":
    raise SystemExit(main())
