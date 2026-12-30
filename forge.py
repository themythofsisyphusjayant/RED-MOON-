#!/usr/bin/env python3
"""Qasida compiler CLI — thin shim with hosted-first dispatch.

SWITCH-OVER (11 Nov 2026, SELFHOST_PLAN.md section 6): the hosted
Qasida compiler (bin/qasida-hosted, built from examples/selfhost_cli.fg)
is the DEFAULT compiler. This shim dispatches each invocation to the
hosted binary when the invocation is on the hosted CLI's proven
surface, and to the Python compiler (forge_lang, the reference and
fallback) otherwise. The dispatch decision is made BEFORE importing
forge_lang, so the hosted path never imports Python.

Fallback (Python compiler, end to end):
    python3 forge.py --python <cmd> ...   (--python must come first)
    QASIDA_COMPILER=python python3 forge.py <cmd> ...
Other environment:
    QASIDA_COMPILER=hosted   explicit hosted-first dispatch (the default)
    QASIDA_HOSTED_BIN=<path> use a different hosted binary
    QASIDA_DISPATCH_LOG=<file> append one line per invocation
        ("hosted|python <reason> <argv...>") for verification.

Dispatch rule: forge_lang/dispatch.py (single source of truth,
shared with the installed `qasida` entry point). A missing hosted
binary warns on stderr and falls back to Python (never silently).
"""
import os
import sys

REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
HOSTED_DEFAULT = os.path.join(REPO_ROOT, "bin", "qasida-hosted")

# Shared dispatch rule (forge_lang/dispatch.py). This is the only
# import before main() runs, and it pulls in just forge_lang/__init__
# (__version__) + stdlib, never the compiler.
sys.path.insert(0, REPO_ROOT)
from forge_lang.dispatch import (
    _decide,
    _hosted_argv,
    _log_dispatch,
    _run_hosted_plain_check,
)


def _hosted_bin():
    return os.environ.get("QASIDA_HOSTED_BIN") or HOSTED_DEFAULT


def main():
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
    hosted = _hosted_bin()
    if not (os.path.isfile(hosted) and os.access(hosted, os.X_OK)):
        print(f"qasida: warning: hosted compiler not found at {hosted}; "
              "using Python fallback", file=sys.stderr)
        _log_dispatch("python", "hosted binary missing", argv)
        return _run_python(argv, "hosted binary missing")
    # Raise the stack for the hosted compiler (shared with the
    # installed launcher; see dispatch._raise_hosted_stack) and,
    # for `run`, pass the original limit through so the spawned
    # program does not inherit the raise.
    hosted_argv = _hosted_argv(argv)
    # Plain check: hosted first, rich multi-error diagnostics
    # only when the hosted checker rejects the file (dispatch.py).
    rich_rc = _run_hosted_plain_check(hosted, argv, hosted_argv)
    if rich_rc is not None:
        return rich_rc
    os.execv(hosted, [hosted] + hosted_argv)
    return 1  # execv only returns on failure


def _run_python(argv, reason):
    sys.path.insert(0, REPO_ROOT)
    from forge_lang import __version__ as VERSION
    from forge_lang.cli import main as py_main
    # VERSION stays importable from here (forge_lang/__init__.py
    # __version__ is the single source of truth).
    _ = VERSION
    return py_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
