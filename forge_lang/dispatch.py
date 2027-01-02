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

Plain `check` diagnostics (30 Dec 2026): the hosted checker exits
on its first error with a one-line message, while the Python
diagnostics pipeline collects every error site and renders it
richly (code, location, snippet, caret, hint, explain pointer).
Plain check therefore runs hosted first -- a clean file, dump
flags, argparse errors, and a missing file keep their exact
hosted behaviour and speed -- and only when the hosted checker
rejects the file does dispatch collect and render the rich
diagnostics, falling back to the hosted one-liner verbatim when
collection finds nothing (a hosted-only error). This is a Python
dispatch-layer exception by necessity: the hosted binary cannot
collect all errors without a checker rewrite (its fail sites exit
the process), and routing plain check wholly to Python would
lose the hosted success path. QASIDA_RICH_DIAGNOSTICS=0 restores
the one-line hosted error for scripts that pin it.
"""
import os

CORE_COMMANDS = ("check", "emit", "run", "build")
DEFERRED_COMMANDS = ("fmt", "doc", "lsp", "mcp", "graph", "verify", "repl", "pkg", "test", "stack",
                     "emit-big32", "emit-cuda", "emit-wasm", "expand",
                     # Blood steal (26 Dec 2026): guide,
                     # signatures, replay, and modelcheck
                     # are implemented in Qasida
                     # (tools_qasida/guide.fg,
                     # signatures.fg, replay.fg,
                     # modelcheck.fg); dispatch routes to
                     # the thin Python launcher/handler.
                     "guide", "signatures", "modelcheck", "replay",
                     # WIT component encoding and the WIT
                     # world manifest/check are implemented
                     # in Qasida (tools_qasida/wit_component.fg,
                     # wit.fg); dispatch routes to the thin
                     # Python handlers.
                     "wit-component", "wit",
                     # Diagnostics slice (30 Dec 2026): explain
                     # is implemented in Qasida
                     # (tools_qasida/releasekit.fg); dispatch
                     # routes to the thin Python handler.
                     "explain",
                     # Lint is implemented in Qasida
                     # (tools_qasida/lint.fg); dispatch routes to
                     # the thin Python launcher that builds/runs it.
                     "lint",
                     # Daemon is implemented in Qasida
                     # (tools_qasida/daemon.fg); dispatch routes to
                     # the thin Python launcher that builds/runs it.
                     "daemon")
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
    if cmd == "emit" and tok == "--fat-strings":
        return True
    if cmd not in ("build", "run"):
        return False
    return (
        tok in ("--blas", "--fat-strings", "--sandbox", "--sandbox-caps", "-l", "--link", "-L", "--lib-dir", "-I", "--include-dir")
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
    # S2 untrusted gate is Python-only (hosted deferred);
    # seal/verify-seal are Qasida (tools_qasida/seal.fg)
    # and fixpoint/sign-key are Qasida
    # (tools_qasida/releasekit.fg), both behind CLI
    # handlers. Hosted rejects all of them; before
    # slice 4 --fixpoint routed to the hosted checker,
    # so fixpoint was reachable only via --python.
    if cmd == "check" and tok.split("=", 1)[0] in (
            "--untrusted", "--seal", "--verify-seal",
            "--fixpoint", "--sign-key"):
        return ("python", (f"{tok.split('=', 1)[0]} "
                "(deferred in hosted)")), _flag_value(argv, i)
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
                                  "--apply-fixes", "--incremental",
                                  "--minimize"):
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


def _raise_hosted_stack():
    """Best-effort RLIMIT_STACK raise for the hosted compiler child.

    The hosted compiler's recursive checker/codegen frames need more
    than the default 8 MB main-thread stack on ordinary programs
    (e.g. an operator expression inside a loop nested in a block
    inside a loop segfaults at 8 MB, exit 139, and passes at
    16 MB). Both entry points execv into the hosted binary, so
    raising the soft limit here — before execv — raises it for the
    compiler itself, and only for compiler invocations (never for
    user programs built by it). Only ever raises, never lowers;
    capped by the hard limit; any failure is silently ignored and
    the execv still proceeds. Size via QASIDA_HOSTED_STACK_MB
    (default 64).

    Returns the ORIGINAL soft limit in KB when this function
    actually raised it, else None. The caller passes it to the
    hosted driver as the hidden flag --orig-stack-kb so `run` can
    reset the program's soft limit to the value the shell had (the
    raise must not leak into user programs, giving them a 64 MB
    stack). "Unlimited" or "already big enough" returns None
    (nothing leaked, no flag needed).

    This lives here, shared, because forge.py had it and
    launcher.py did not: the installed `qasida` command segfaulted
    on programs the repo shim compiled fine (found by the external
    validation kit, 27 Dec 2026).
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
    except (ValueError, OSError, ImportError):
        return None
    return None


def _stdlib_dir():
    """Package stdlib directory for the hosted compiler, or None.

    QASIDA_STDLIB (when set and non-empty) overrides the in-package
    forge_lang/stdlib directory. The hosted binary has no getenv
    and, off Linux, no /proc/self/exe to locate itself with, so
    dispatch hands it the directory explicitly via the hidden
    --stdlib-dir flag. An override is passed through even when it
    does not exist (the hosted driver then falls back to its
    cwd-relative candidates and reports a missing import clearly);
    the package directory is only passed when it exists.
    """
    override = os.environ.get("QASIDA_STDLIB")
    if override:
        return override
    pkg = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stdlib")
    return pkg if os.path.isdir(pkg) else None


def _plain_check_args(argv):
    """Parse an eligible plain `check` argv, else None.

    Eligible: exactly one file plus only --mode safe|fast,
    --freestanding, and --target native. Anything else (dump
    flags, --help, unknown flags, extra positionals, "--") stays
    on the direct hosted exec path with its exact output.
    Returns {"file", "mode", "freestanding", "target"}.
    """
    if not argv or argv[0] != "check":
        return None
    if os.environ.get("QASIDA_RICH_DIAGNOSTICS") == "0":
        return None
    parsed = {"file": None, "mode": "safe",
              "freestanding": False, "target": "native"}
    i = 1
    while i < len(argv):
        tok = argv[i]
        if tok == "--freestanding":
            parsed["freestanding"] = True
            i += 1
        elif tok == "--mode" or tok.startswith("--mode="):
            val, i = _mode_value(argv, i)
            if val not in ("safe", "fast"):
                return None
            parsed["mode"] = val
        elif tok == "--target" or tok.startswith("--target="):
            val, i = _target_value(argv, i)
            if val != "native":
                return None
            parsed["target"] = val
        elif tok.startswith("-") or parsed["file"] is not None:
            return None
        else:
            parsed["file"] = tok
            i += 1
    if parsed["file"] is None:
        return None
    return parsed


def _run_hosted_plain_check(hosted, argv, hosted_argv):
    """Run plain `check` hosted-first with rich errors on failure.

    Returns the exit code, or None when argv is not an eligible
    plain check (the caller then execs the hosted binary as
    before). Hosted stdout is replayed verbatim; hosted stderr
    is replayed verbatim except for a checker rejection (exit 1,
    "qasida: error: ..."), which is replaced by the rich
    multi-error rendering when collection finds errors.
    """
    parsed = _plain_check_args(argv)
    if parsed is None:
        return None
    import subprocess
    import sys

    proc = subprocess.run([hosted] + list(hosted_argv),
                          capture_output=True, text=True, check=False)
    if proc.stdout:
        sys.stdout.write(proc.stdout)
    rc = proc.returncode
    if rc < 0:  # signal death: match the shell's 128+signal
        rc = 128 - rc
    if proc.returncode != 1 \
            or not proc.stderr.startswith("qasida: error:"):
        if proc.stderr:
            sys.stderr.write(proc.stderr)
        return rc
    try:
        from .diagnostics import collect_file_diagnostics, format_diagnostic
        source, result = collect_file_diagnostics(
            parsed["file"], mode=parsed["mode"],
            target=parsed["target"],
            freestanding=parsed["freestanding"], all_sites=True)
        errors = result["errors"]
    except Exception:  # noqa: BLE001 - fall back to hosted text
        errors = []
    if not errors:
        sys.stderr.write(proc.stderr)
        return 1
    for error in errors:
        print(format_diagnostic(error, source, parsed["file"]),
              file=sys.stderr)
    return 1


def _hosted_argv(argv):
    """Raise the stack for the hosted compiler and return argv.

    For core commands, inserts the hidden --stdlib-dir flag right
    after the subcommand (before the file, so the hosted driver's
    flag parser consumes it and it never reaches the program's
    args): cross-platform stdlib resolution for the hosted binary
    (macOS/Windows have no /proc/self/exe fallback). For `run`,
    also inserts the hidden --orig-stack-kb flag when the raise
    actually happened, so the spawned program runs under the
    shell's original limit. Bare header forms (--version, --help,
    unknown subcommands) get no flags: they resolve no imports.
    """
    orig_kb = _raise_hosted_stack()
    argv = list(argv)
    if not argv or argv[0] not in CORE_COMMANDS:
        return argv
    hidden = []
    stdlib_dir = _stdlib_dir()
    if stdlib_dir:
        hidden += ["--stdlib-dir", stdlib_dir]
    if argv[0] == "run" and orig_kb is not None:
        hidden += ["--orig-stack-kb", str(orig_kb)]
    return [argv[0]] + hidden + argv[1:]
