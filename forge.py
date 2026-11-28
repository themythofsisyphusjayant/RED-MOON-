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
from forge_lang.dispatch import _decide, _log_dispatch  # noqa: E402



def _hosted_bin():
    return os.environ.get("QASIDA_HOSTED_BIN") or HOSTED_DEFAULT


def _raise_hosted_stack():
    """Best-effort RLIMIT_STACK raise for the hosted compiler child.

    Fix 1 B1-FIX (secondary): the hosted binary's codegen recursion
    runs close to the default 8 MB stack (the B1 binary peaked at
    8976 KB compiling the check wrapper, the pre-B1 binary at
    8148 KB). forge.py execv's into the hosted binary, so raising
    the soft limit here — before execv — raises it for the compiler
    itself, and only for compiler invocations (never for user
    programs built by it). Only ever raises, never lowers; capped
    by the hard limit; any failure is silently ignored and the
    execv still proceeds. Size via QASIDA_HOSTED_STACK_MB
    (default 64).

    Top-500 #78 (F6-A): returns the ORIGINAL soft limit in KB when
    this function actually raised it, else None. The caller passes
    it to the hosted driver as the hidden flag --orig-stack-kb so
    `run` can reset the program's soft limit to the value the
    shell had (the raise used to leak into user programs, giving
    them a 64 MB stack). "Unlimited" or "already big enough"
    returns None (nothing leaked, no flag needed).
    """
    try:
        want_mb = int(os.environ.get("QASIDA_HOSTED_STACK_MB", "64"))
    except ValueError:
        want_mb = 64
    if want_mb <= 0:
        return None
    try:
        import resource
        want = want_mb * 1024 * 1024
        soft, hard = resource.getrlimit(resource.RLIMIT_STACK)
        if soft == resource.RLIM_INFINITY or soft >= want:
            return None
        new_soft = want if hard == resource.RLIM_INFINITY \
            else min(want, hard)
        if new_soft > soft:
            resource.setrlimit(resource.RLIMIT_STACK,
                               (new_soft, hard))
            return soft // 1024 if soft > 0 else None
    except (ValueError, OSError):
        return None
    return None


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
        print("qasida: warning: hosted compiler not found at %s; "
              "using Python fallback" % hosted, file=sys.stderr)
        _log_dispatch("python", "hosted binary missing", argv)
        return _run_python(argv, "hosted binary missing")
    orig_kb = _raise_hosted_stack()
    # Top-500 #78 (F6-A): when the raise above actually raised the
    # soft limit, `run` must reset the user program's limit to the
    # value the shell had — pass the original soft limit as the
    # hidden flag --orig-stack-kb (after `run`, before the file, so
    # the hosted driver's flag parser consumes it and it never
    # reaches the program's args). Only for `run`, only when a
    # raise happened; direct invocation of the hosted binary (no
    # flag) keeps the old behaviour.
    if argv and argv[0] == "run" and orig_kb is not None:
        argv = [argv[0], "--orig-stack-kb", str(orig_kb)] + argv[1:]
    os.execv(hosted, [hosted] + argv)
    return 1  # execv only returns on failure


def _run_python(argv, reason):
    sys.path.insert(0, REPO_ROOT)
    from forge_lang.cli import main as py_main  # noqa: E402
    from forge_lang import __version__ as VERSION  # noqa: E402
    # VERSION stays importable from here (forge_lang/__init__.py
    # __version__ is the single source of truth).
    _ = VERSION
    return py_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
