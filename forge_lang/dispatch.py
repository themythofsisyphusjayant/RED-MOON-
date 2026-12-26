"""Shared hosted-first dispatch rule (single source of truth).

Both entry points use this module: the repo shim (forge.py, run as
``python3 forge.py``) and the installed command (forge_lang/launcher.py,
shipped in the wheel). They MUST agree on every argv shape — the two
copies drifted before (launcher.py routed ``build --debug`` to Python
and ``check --target`` to hosted, while forge.py did the opposite),
so the rule lives here exactly once and tests/test_dispatch_parity_v1.py
pins the agreement.

The decision is made BEFORE importing the compiler, so the hosted path
never imports Python compiler code. This module imports only stdlib
(``os``); importing it runs forge_lang/__init__ (just ``__version__``).

Dispatch rule (decided from a live probe of 60+ argv shapes, Python
forge.py vs the hosted binary; probe script at
~/workspace/blackmoon-iso/switchover/probes/probe_argv.py, ported to
tests/test_dispatch_parity_v1.py):
  hosted: [], --version, -V, version, -h, --help (bare forms);
      an unknown subcommand alone or with --help; check/emit/run/build
      using only hosted-supported flags (--mode safe, --freestanding,
      -o/--output, --keep-c, --target native, --stack-top on build,
      -h/--help); program args after the file / "--" for run are
      never inspected.
  python: any -V/--version token inside a core-command argv (the five
      known argparse corners: "-V extra", "-V check", "--bogus" alone,
      "check --version", "stack --limit --help"); --mode fast for
      emit/run/build (the hosted codegen is SAFE-ONLY — fast under
      hosted would silently change checked-arithmetic semantics;
      check --mode fast stays hosted); build/check --target big32|wasm,
      --debug, --shared, --wit; the deferred subcommands fmt/doc/lsp/
      repl/pkg/test/stack/emit-big32/emit-cuda/emit-wasm (except their
      bare --help forms, which are parity-proven).
  A missing hosted binary warns on stderr and falls back to Python
  (never silently). Temp-.c-path differences in cc stderr are NORM
  (they differ between two Python runs too).
"""
import os

CORE_COMMANDS = ("check", "emit", "run", "build")
DEFERRED_COMMANDS = ("fmt", "doc", "lsp", "mcp", "graph", "verify", "repl", "pkg", "test", "stack",
                     "emit-big32", "emit-cuda", "emit-wasm", "expand",
                     # Blood steal (26 Dec 2026): guide + signatures are
                     # Python-only tooling in v1, hosted deferred.
                     "guide", "signatures", "modelcheck", "replay")
ALL_COMMANDS = CORE_COMMANDS + DEFERRED_COMMANDS


def _log_dispatch(route, reason, argv):
    path = os.environ.get("QASIDA_DISPATCH_LOG")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write("{}\t{}\t{}\n".format(route, reason, " ".join(argv)))
    except OSError:
        pass


def _mode_value(argv, i):
    """Value of a --mode flag at position i (separate or = form)."""
    tok = argv[i]
    if tok.startswith("--mode="):
        return tok[len("--mode="):], i + 1
    if i + 1 < len(argv):
        return argv[i + 1], i + 2
    return "", i + 1


def _flag_value(argv, i):
    """Index after a value-taking flag at position i (separate or = form)."""
    tok = argv[i]
    if "=" in tok:
        return i + 1
    return i + 2 if i + 1 < len(argv) else i + 1


def _is_ffi_or_blas_flag(cmd, tok):
    if cmd not in ("build", "run"):
        return False
    return (
        tok in ("--blas", "--sandbox", "--sandbox-caps", "-l", "--link", "-L", "--lib-dir", "-I", "--include-dir")
        or tok.startswith(("--link=", "--lib-dir=", "--include-dir=", "--sandbox-caps="))
        or (tok.startswith(("-l", "-L", "-I")) and len(tok) > 2)
    )


def _target_value(argv, i):
    tok = argv[i]
    if tok.startswith("--target="):
        return tok[len("--target="):], i + 1
    if i + 1 < len(argv):
        return argv[i + 1], i + 2
    return "", i + 1


def _decide_core_token(cmd, argv, i):
    """Evaluate one token in the flag region of a core command.

    Returns (result_tuple_or_None, next_index).
    """
    tok = argv[i]
    if tok in ("-V", "--version"):
        return ("python", f"version flag inside {cmd}"), i + 1
    # S1 capability diff is Python-only (hosted deferred).
    if cmd == "check" and (tok == "--capability-diff"
                           or tok.startswith("--capability-diff=")):
        return ("python", "--capability-diff (deferred in hosted)"), i + 1
    # S2 untrusted gate is Python-only (hosted deferred).
    if cmd == "check" and tok == "--untrusted":
        return ("python", "--untrusted (deferred in hosted)"), i + 1
    if tok == "--mode" or tok.startswith("--mode="):
        val, nxt = _mode_value(argv, i)
        if val == "fast" and cmd != "check":
            return ("python", f"--mode fast ({cmd} is safe-only in hosted)"), nxt
        return None, nxt
    if cmd in ("build", "check") and tok.startswith("--target"):
        val, nxt = _target_value(argv, i)
        if val and val != "native":
            return ("python", f"--target {val}"), nxt
        return None, nxt
    if cmd == "build" and (tok in ("--shared", "--wit") or tok.startswith("--wit=")):
        return ("python", f"{tok.split('=', 1)[0]} (deferred in hosted)"), i + 1
    if cmd == "check" and (tok == "--error-format" or tok.startswith("--error-format=")):
        return ("python", "--error-format (Python-only)"), _flag_value(argv, i)
    # Diagnostics tooling (#346/#349/#350/#359) is Python-only in v1.
    if cmd == "check" and tok in ("-Werror", "--warnings", "--fix",
                                  "--incremental", "--minimize"):
        return ("python", f"{tok} diagnostics (Python-only)"), i + 1
    if _is_ffi_or_blas_flag(cmd, tok):
        return ("python", f"{tok} (FFI/BLAS flag, Python-only)"), i + 1
    if tok in ("-o", "--output", "--keep-c", "--wit", "--stack-top"):
        return None, _flag_value(argv, i)
    return None, i + 1


def _decide_core(argv):
    """Dispatch for argv[0] in check/emit/run/build.

    Scans only the flag region (before "--"; for run, before the first
    positional — everything after the file is a program arg). Returns
    ("hosted", reason) or ("python", reason).
    """
    cmd = argv[0]
    i = 1
    while i < len(argv):
        tok = argv[i]
        if tok == "--" or (cmd == "run" and not tok.startswith("-")):
            break
        hit, i = _decide_core_token(cmd, argv, i)
        if hit is not None:
            return hit
    return "hosted", f"core {cmd}"


def _decide_header_form(argv):
    """Handle bare --version, -V, version, -h, --help, and leading flags."""
    first = argv[0]
    if first == "--version":
        return "hosted", "--version"
    if first == "-V":
        return ("hosted", "bare -V") if len(argv) == 1 else ("python", "-V with trailing args (argparse corner)")
    if first == "version":
        if len(argv) == 1:
            return "hosted", "bare version"
        if len(argv) == 2 and argv[1] in ("-h", "--help"):
            return "hosted", "version --help"
        return "python", "version with trailing args"
    if first in ("-h", "--help"):
        return "hosted", "top-level help"
    if first.startswith("-"):
        return "python", "unknown top-level flag (argparse corner)"
    return None


def _decide(argv):
    """Return ("hosted", reason) or ("python", reason) for argv."""
    if not argv:
        return "hosted", "no-args"
    header = _decide_header_form(argv)
    if header is not None:
        return header
    first = argv[0]
    if first in CORE_COMMANDS:
        if first in ("build", "run") and os.environ.get("QASIDA_BLAS") == "1":
            return "python", "QASIDA_BLAS=1 (Python-only)"
        return _decide_core(argv)
    if first in DEFERRED_COMMANDS:
        if len(argv) == 2 and argv[1] in ("-h", "--help"):
            return "hosted", f"{first} --help"
        return "python", f"{first} deferred in hosted"
    if len(argv) == 1:
        return "hosted", "unknown subcommand"
    if len(argv) == 2 and argv[1] in ("-h", "--help"):
        return "hosted", "unknown subcommand --help"
    return "python", "unknown subcommand with extra args"
