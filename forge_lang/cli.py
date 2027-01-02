"""Qasida compiler CLI — the real entry point.

Installed as the `qasida` command ([project.scripts] in
pyproject.toml); `forge.py` at the repo root is a thin shim
that calls this module's main(). Also runnable directly:
`python3 forge_lang/cli.py run examples/qasida_demo.fg`.

Usage:
    qasida run examples/qasida_demo.fg
    qasida --version
    qasida check <file.fg> [--mode safe|fast] [--target native|big32|wasm] [--error-format text|json]
    qasida build <file.fg> [-o out] [--mode safe|fast] [--keep-c out.c]
    qasida run   <file.fg> [--mode safe|fast] [-- program args...]
    qasida emit  <file.fg> [--mode safe|fast]
    qasida graph <file.fg> [--mode safe|fast] [--target native|big32|wasm|cuda] [--json]
    qasida stack <file.fg> [--mode safe|fast] [--limit N]
    qasida test
    qasida test --selective [PATTERN ...] [--changed PATH ...] [--list] [--json]
    qasida test <file.fg> [--json] [--seed N] [--trials N] [--lo N] [--hi N]
                 [--replay TOKEN] [--no-cache]  (test_*/prop_* in a user program)
    qasida fmt <file.fg> [--check]
    qasida lint <file.fg>... [--json] [--fix] [--allow W005] [--lib]
    qasida lsp
    qasida daemon   (JSON-lines check server; warm incremental checks)
    qasida mcp
    qasida repl
    qasida pkg <init|add|build|run|test|list> ...
Safe mode (default): checked int arithmetic + bounds-checked indexing,
-O2 -march=native (use --portable to omit -march=native when shipping
the binary to another machine — a native binary uses this machine's
newest instructions and may not run elsewhere).
Fast mode: unchecked, -O3 -march=native, for microsecond-latency work.
Contract clauses (requires/ensures) are checked at runtime in safe
mode; fast mode strips them — promises are trusted, not checked.
Effect clauses (effect total/never_panics/unconfined) are checked
against inference at compile time and erased at runtime.
Assurance clauses (assurance checked/contracted/proved) are checked
against the contract/effect evidence at compile time and erased too.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile

# Repo root in a checkout (forge_lang/ lives directly under it);
# site-packages when installed as a wheel (no checkout markers there).
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, REPO_ROOT)

from forge_lang import __version__ as VERSION
from forge_lang.errors import ForgeError

# forge_lang.compiler is imported lazily inside the commands that
# need it (perf slice, 30 Dec 2026): importing it pulls in the
# whole compiler (~16k lines), which made `check --incremental`
# pay full compiler startup before the diagnostics cache was even
# consulted -- a cache hit was slower than a plain hosted check.
# With lazy imports an incremental hit loads only argparse +
# diagnostics.

# Single source of truth: forge_lang/__init__.py:__version__.


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv in (["--version"], ["-V"], ["version"]):
        print(f"Qasida {VERSION}")
        return 0
    parser = argparse.ArgumentParser(prog="qasida", description="Qasida compiler")
    parser.add_argument("--version", action="version", version=f"Qasida {VERSION}")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("check", "emit"):
        p = sub.add_parser(name)
        p.add_argument("file")
        p.add_argument("--mode", choices=["safe", "fast"], default="safe")
        p.add_argument("--freestanding", action="store_true",
                       help="build without libc/OS: no files, sockets, threads, "
                            "clock, print, or strings/arrays (freestanding v1)")
        if name == "check":
            # Top-500 #50: print inferred error sets to stderr.
            p.add_argument("--dump-error-sets", action="store_true",
                           help="print inferred error sets to stderr after checking")
            # Top-500 #78: print tail calls to stderr.
            p.add_argument("--dump-tail-calls", action="store_true",
                           help="print tail calls to stderr after checking")
            # Contracts v1: print proved/runtime contract sites.
            p.add_argument("--dump-contracts", action="store_true",
                           help="print contract proof sites to stderr after checking")
            # Effect levels: print inferred levels to stderr.
            p.add_argument("--dump-effects", action="store_true",
                           help="print inferred effect levels to stderr after checking")
            # Assurance levels: print declared levels + evidence.
            p.add_argument("--dump-assurance", action="store_true",
                           help="print assurance levels to stderr after checking")
            # Capability effects: print inferred sets + ceilings.
            p.add_argument("--dump-capabilities", action="store_true",
                           help="print capability sets to stderr after checking")
            # S1 capability diff: flag authority growth vs an
            # older version of the program (review artifact).
            p.add_argument("--capability-diff", metavar="OLD",
                           default=None,
                           help="flag if this file's authority grew "
                                "vs OLD (exit 1 on growth)")
            # S2 untrusted gate: prompt-injection taint check.
            # Blood steal: refinement literal check.
            p.add_argument("--refinements", action="store_true",
                           help="flag literal bindings violating "
                                "`type T = int where ...` (exit 1)")
            p.add_argument("--untrusted", action="store_true",
                           help="flag if untrusted data reaches a "
                                "consequential sink without "
                                "endorse(...) (exit 1 on reach)")
            p.add_argument("--seal", action="store_true",
                           help="write FILE.seal tamper-evident digest")
            p.add_argument("--verify-seal", action="store_true",
                           help="verify FILE.seal + ELF W^X audit "
                                "(exit 1 on tamper/violation)")
            p.add_argument("--sign-key", metavar="KEYFILE", default=None,
                           help="with --seal: HMAC-sign FILE.sig; with "
                                "--verify-seal: verify the signature")
            p.add_argument("--fixpoint", metavar="OTHER", default=None,
                           help="byte-identical compare FILE vs OTHER "
                                "(stage2/stage3 fixpoint, exit 1 on diff)")
            # Top-500 #70: the target `comptime if` resolves
            # against (default native, like `build`).
            p.add_argument("--target", choices=["native", "big32", "wasm", "cuda"],
                           default="native",
                           help="check against this target's facts "
                                "(comptime if resolution)")
            p.add_argument("--error-format", choices=["text", "json"],
                           default="text",
                           help="diagnostic output format (default: text)")
            # Diagnostics tooling: #346 warnings, #349 minimized
            # friendly errors, #350 --fix, #359 incremental cache.
            p.add_argument("--warnings", action="store_true",
                           help="show warning-level diagnostics "
                                "(unused variable/function)")
            p.add_argument("-Werror", action="store_true",
                           help="treat warnings as errors (implies "
                                "--warnings)")
            p.add_argument("--fix", "--apply-fixes", action="store_true",
                           dest="fix",
                           help="apply safe auto-fixes (did-you-mean "
                                "renames, unused-variable '_', "
                                "immutable 'let mut', readonly "
                                "'mut' parameter) in place, then "
                                "re-check")
            p.add_argument("--incremental", action="store_true",
                           help="reuse cached diagnostics for an "
                                "unchanged file (content-hash cache)")
            p.add_argument("--def-incremental", action="store_true",
                           help="definition-addressed incremental check "
                                "(recheck only changed functions and callers)")
            p.add_argument("--minimize", action="store_true",
                           help="show only the primary, non-cascade "
                                "diagnostics in friendly format")
        if name == "emit":
            # Fix 1 B0 measurement toggles: hidden (help=SUPPRESS),
            # NOT on `check` (DESIGN.md §5).
            p.add_argument("--no-bounds-checks", action="store_true",
                           help=argparse.SUPPRESS)
            p.add_argument("--no-overflow-checks", action="store_true",
                           help=argparse.SUPPRESS)
            p.add_argument("--fat-strings", action="store_true",
                           help="opt-in Phase 2 24-byte SSO NUL-safe string backend (fstr.h)")
    p = sub.add_parser("run")
    p.add_argument("file")
    p.add_argument("--mode", choices=["safe", "fast"], default="safe")
    p.add_argument("--portable", action="store_true",
                   help="build a portable binary: omit -march=native "
                        "(safe default is native; use this when shipping "
                        "the binary to another machine)")
    p.add_argument("--no-bounds-checks", action="store_true",
                   help=argparse.SUPPRESS)
    p.add_argument("--no-overflow-checks", action="store_true",
                   help=argparse.SUPPRESS)
    p.add_argument("-l", "--link", dest="link_libs", action="append", default=[],
                   help="link against a C library (e.g. -l blas)")
    p.add_argument("-L", "--lib-dir", dest="lib_dirs", action="append", default=[],
                   help="add a C library search directory")
    p.add_argument("-I", "--include-dir", dest="include_dirs", action="append", default=[],
                   help="add a C header search directory")
    p.add_argument("--blas", action="store_true",
                   help="accelerate parallel_matmul via system CBLAS (cblas_dgemm)")
    p.add_argument("--fat-strings", action="store_true",
                   help="opt-in Phase 2 24-byte SSO NUL-safe string backend (fstr.h)")
    p.add_argument("--sandbox", action="store_true",
                   help="enforce declared/inferred capabilities via Linux Landlock/seccomp-BPF")
    p.add_argument("--sandbox-caps", default=None,
                   help="explicit comma-separated OS sandbox capability ceiling (e.g. console,file or none)")
    p.add_argument("program_args", nargs=argparse.REMAINDER, default=[])
    p = sub.add_parser("expand")
    p.add_argument("file")
    p = sub.add_parser("explain")
    p.add_argument("code", help="compiler error code, e.g. E201")
    # Blood steal (26 Dec 2026): one-screen guide + machine-readable
    # stdlib signatures, agent-first like `blood guide` / signature
    # files. Both are implemented in Qasida
    # (tools_qasida/guide.fg, signatures.fg).
    sub.add_parser("guide", help="print the language rules on one screen")
    p = sub.add_parser("signatures",
                       help="machine-readable stdlib signatures (JSON)")
    p.add_argument("module", nargs="?", default=None,
                   help="stdlib module name (result / result.fg) or .fg path")
    p.add_argument("--all", action="store_true",
                   help="every stdlib module")
    p.add_argument("--list", action="store_true",
                   help="module names only")
    # Blood steals v2: finite model checking + proptest replay.
    p = sub.add_parser("modelcheck",
                       help="explore all reachable states of a JSON spec")
    p.add_argument("file", help="model spec JSON (vars/actions/invariant)")
    p = sub.add_parser("replay",
                       help="reproduce a proptest failure from its token")
    p.add_argument("token", nargs="?", default=None)
    p.add_argument("--make", nargs=5, type=int, default=None,
                   metavar=("SEED", "COUNT", "LO", "HI", "MINIMAL"),
                   help="print a replay token for a failing run")
    # WASM component-type encoding for a WIT world, in Qasida
    # (tools_qasida/wit_component.fg).
    p = sub.add_parser("wit-component",
                       help="encode a WIT world as component-type "
                            "bytes, or decode/validate them")
    p.add_argument("action", choices=["encode", "decode"],
                   help="encode a .wit file, or decode a component "
                        "binary and list its exports")
    p.add_argument("file", help="WIT world file (encode) or "
                                "component binary (decode)")
    p.add_argument("-o", "--output", default=None,
                   help="encode output path (default: FILE with "
                        ".wit replaced by .component.wasm)")
    # WIT world manifest / interface check, in Qasida
    # (tools_qasida/wit.fg). The --wit build check
    # forwards to the same program from compiler.py.
    p = sub.add_parser("wit",
                       help="print a WIT world manifest, or "
                            "check a program function list "
                            "(stdin) against the world")
    p.add_argument("action", choices=["manifest", "check"],
                   help="manifest prints the world as JSON; "
                        "check reads tab-separated program "
                        "functions from stdin")
    p.add_argument("file", help="WIT world file")
    p = sub.add_parser(
        "test",
        help="run the test suite (full suite by default; "
             "--selective skips unchanged cached passes, or with "
             "--changed runs only tests affected by those paths), "
             "or run test_*/prop_* functions in a user .fg file")
    p.add_argument("patterns", nargs="*", metavar="PATTERN",
                   help="a .fg file runs its test_*/prop_* "
                        "functions; otherwise selective mode "
                        "substring/glob filters on test file names")
    p.add_argument("--selective", action="store_true",
                   help="run only tests with no unchanged cached "
                        "pass (first run runs everything uncached)")
    p.add_argument("--changed", action="append", default=[],
                   metavar="PATH",
                   help="selective mode: run only tests affected "
                        "by this changed path (repeatable; core or "
                        "unknown paths select every test)")
    p.add_argument("--list", action="store_true", dest="list_only",
                   help="selective mode: print the run/skip plan, "
                        "execute nothing")
    p.add_argument("--json", action="store_true",
                   help="selective mode: machine-readable plan/result")
    p.add_argument("--cache", default=None, metavar="PATH",
                   help="selective pass-cache file (default "
                        "~/.cache/qasida/selective-tests.json, or "
                        "$QASIDA_TEST_CACHE)")
    p.add_argument("--timeout", type=float, default=None,
                   metavar="SECONDS",
                   help="per-test timeout (selective and .fg modes)")
    p.add_argument("--seed", type=int, default=17,
                   help=".fg mode: property-test seed (default 17)")
    p.add_argument("--trials", type=int, default=200,
                   help=".fg mode: property trials (default 200)")
    p.add_argument("--lo", type=int, default=0,
                   help=".fg mode: property range low (default 0)")
    p.add_argument("--hi", type=int, default=1000,
                   help=".fg mode: property range high (default 1000)")
    p.add_argument("--replay", default=None, metavar="TOKEN",
                   help=".fg mode: reproduce a property failure "
                        "from its replay token")
    p.add_argument("--no-cache", action="store_true",
                   help=".fg mode: do not use the selective "
                        "pass cache")
    p = sub.add_parser("lint",
                       help="ergonomics lints: unused variable/import, "
                            "discarded Result/bool, shadowing, "
                            "mut-never-written (exit 1 on findings)")
    p.add_argument("files", nargs="+", metavar="FILE")
    p.add_argument("--json", action="store_true",
                   help="machine-readable findings")
    p.add_argument("--fix", action="store_true",
                   help="apply safe fixes (unused-variable '_', "
                        "unused-import removal), then re-lint")
    p.add_argument("--allow", action="append", default=[],
                   metavar="CODE",
                   help="allow a lint code, e.g. --allow W005 "
                        "(repeatable; also [lint] allow in forge.toml)")
    p.add_argument("--lib", action="store_true",
                   help="library file: suppress unused-function "
                        "(W002) findings")
    p = sub.add_parser("fmt")
    p.add_argument("file")
    p.add_argument("--check", action="store_true")
    p = sub.add_parser("doc")
    p.add_argument("file")
    p.add_argument("--format", choices=["md", "json"], default="md",
                   help="output format (default: md)")
    p = sub.add_parser("graph")
    p.add_argument("file")
    p.add_argument("--mode", choices=["safe", "fast"], default="safe")
    p.add_argument("--target", choices=["native", "big32", "wasm", "cuda"],
                   default="native")
    p.add_argument("--json", action="store_true", default=True,
                   help="emit semantic program graph as JSON (default)")
    p = sub.add_parser("verify")
    p.add_argument("file")
    p.add_argument("--fuzz", action="store_true",
                   help="run native property-based fuzz harnesses derived from contracts")
    p.add_argument("--smt", action="store_true",
                   help="enable opt-in Z3 SMT escalation when z3-solver is installed")
    p.add_argument("--smt-domain", choices=["mathematical_int", "bv64"],
                   default="mathematical_int",
                   help="Z3 integer domain (default: mathematical_int; bv64 catches int64 wraparound)")
    p.add_argument("--trials", type=int, default=64,
                   help="fuzz trials per contracted function (default: 64)")
    p.add_argument("--seed", type=int, default=1337,
                   help="deterministic seed for contract fuzzing (default: 1337)")
    p.add_argument("--proof-report", choices=["text", "json"], default="text",
                   help="proof report output format (default: text)")
    sub.add_parser("lsp")
    sub.add_parser("daemon", help="persistent JSON-lines check server "
                   "(warm incremental checks over stdin/stdout)")
    sub.add_parser("mcp")
    sub.add_parser("repl")
    p = sub.add_parser("pkg")
    p.add_argument("pkg_args", nargs=argparse.REMAINDER, default=[])
    p = sub.add_parser("build")
    p.add_argument("file")
    p.add_argument("--mode", choices=["safe", "fast"], default="safe")
    p.add_argument("--freestanding", action="store_true",
                   help="build without libc/OS: no files, sockets, threads, "
                        "clock, print, or strings/arrays (freestanding v1)")
    p.add_argument("--portable", action="store_true",
                   help="build a portable binary: omit -march=native "
                        "(safe default is native; use this when shipping "
                        "the binary to another machine)")
    p.add_argument("--target", choices=["native", "big32", "wasm", "cuda"], default="native")
    p.add_argument("--stack-top", default=None,
                   help="big32 only: initial sp value (decimal or 0x hex); "
                        "default 65532, the model flat-memory top. SOC2 "
                        "builds pass a RAM address such as 0x800F0000.")
    p.add_argument("-o", "--output", default=None)
    p.add_argument("--keep-c", default=None)
    p.add_argument("--wit", default=None,
                   help="WIT world file to check against (requires --target wasm)")
    p.add_argument("--debug", action="store_true",
                   help="emit #line directives + compile with -g so gdb steps through .fg source")
    p.add_argument("--no-bounds-checks", action="store_true",
                   help=argparse.SUPPRESS)
    p.add_argument("--no-overflow-checks", action="store_true",
                   help=argparse.SUPPRESS)
    p.add_argument("-l", "--link", dest="link_libs", action="append", default=[],
                   help="link against a C library (e.g. -l blas)")
    p.add_argument("-L", "--lib-dir", dest="lib_dirs", action="append", default=[],
                   help="add a C library search directory")
    p.add_argument("-I", "--include-dir", dest="include_dirs", action="append", default=[],
                   help="add a C header search directory")
    p.add_argument("--blas", action="store_true",
                   help="accelerate parallel_matmul via system CBLAS (cblas_dgemm)")
    p.add_argument("--sandbox", action="store_true",
                   help="enforce declared/inferred capabilities via Linux Landlock/seccomp-BPF")
    p.add_argument("--sandbox-caps", default=None,
                   help="explicit comma-separated OS sandbox capability ceiling (e.g. console,file or none)")
    p.add_argument("--shared", action="store_true",
                   help="build a shared library (.so) for Python ctypes, no main required")
    p = sub.add_parser("emit-big32")
    p.add_argument("file")
    p = sub.add_parser("emit-cuda")
    p.add_argument("file")
    p.add_argument("-o", "--output", default=None)
    p = sub.add_parser("emit-wasm")
    p.add_argument("file")
    p.add_argument("-o", "--output", default=None)
    p.add_argument("--wit", default=None,
                   help="WIT world file to check against")
    p = sub.add_parser("stack")
    p.add_argument("file")
    p.add_argument("--mode", choices=["safe", "fast"], default="safe")
    p.add_argument("--limit", type=int, default=2048,
                   help="warn when a frame exceeds this many bytes "
                        "(default 2048, the kernel frame budget)")
    p.add_argument("--freestanding", action="store_true",
                   help="measure the freestanding build (no libc/OS)")

    args = parser.parse_args(argv)
    try:
        return _dispatch_cmd(args)
    except ForgeError as e:
        print(f"qasida: error: {e}", file=sys.stderr)
        return 1
    except FileNotFoundError as e:
        # The missing file is usually the .fg source (compile_file
        # opens it); for file-less subcommands report the OS name
        # instead of crashing on a missing args.file.
        missing = getattr(args, "file", None) or e.filename or "file"
        print(f"qasida: error: file not found: {missing}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"qasida: error: {e}", file=sys.stderr)
        return 1


def _cmd_build(args):
    if getattr(args, "wit", None) and args.target != "wasm":
        raise ForgeError("--wit requires --target wasm")
    if args.debug and args.target != "native":
        raise ForgeError("--debug is only supported for native builds")
    if args.target == "big32":
        from forge_lang.compiler import compile_file_rv
        stack_top = (int(args.stack_top, 0)
                     if getattr(args, "stack_top", None) else None)
        asm, _ = compile_file_rv(args.file, freestanding=args.freestanding,
                                 stack_top=stack_top)
        out = args.output or os.path.splitext(args.file)[0]
        if out.endswith(".hex"):
            out = out[:-4]
        elif out.endswith(".s"):
            out = out[:-2]
        s_path = out + ".s"
        hex_path = out + ".hex"
        with open(s_path, "w", encoding="utf-8") as f:
            f.write(asm)
        # Assemble with big32's assembler if a checkout is available.
        candidates = []
        if os.environ.get("BIG32_DIR"):
            candidates.append(os.path.join(os.environ["BIG32_DIR"], "tools", "asm.py"))
        candidates.append(os.path.join(os.path.dirname(REPO_ROOT), "big32", "tools", "asm.py"))
        candidates.append(os.path.expanduser("~/workspace/big32/tools/asm.py"))
        asm_tool = next((c for c in candidates if os.path.exists(c)), None)
        if asm_tool is None:
            print(f"built big32 assembly: {s_path} (big32 assembler not found; "
                  "set BIG32_DIR to assemble to .hex)")
            return 0
        proc = subprocess.run([sys.executable, asm_tool, s_path, hex_path],
                              capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise ForgeError(f"big32 assembler failed:\n{proc.stdout}{proc.stderr}")
        print(f"built big32: {s_path} + {hex_path}")
        return 0
    if args.target == "wasm":
        if args.freestanding:
            raise ForgeError("freestanding is not supported for wasm "
                             "(WASM is always hosted)")
        from forge_lang.compiler import compile_file_wasm
        wasm, _ = compile_file_wasm(args.file, wit_path=args.wit)
        out = args.output or (os.path.splitext(args.file)[0] + ".wasm")
        with open(out, "wb") as f:
            f.write(wasm)
        print(f"built wasm: {out} ({len(wasm)} bytes)")
        return 0
    if args.target == "cuda":
        # GPU backend (Phase 1): emit the .cu and invoke nvcc.
        # On a machine without nvcc (this VM) build_cuda writes
        # the .cu and raises a named error — the .cu is the
        # artifact that goes to Kaggle.
        from forge_lang.compiler import build_cuda
        out = args.output or os.path.splitext(args.file)[0]
        build_cuda(args.file, out, mode=args.mode,
                   keep_cu=getattr(args, "keep_c", None))
        print(f"built cuda: {out} (+ {out}.cu) (needs a CUDA GPU to run)")
        return 0
    if args.shared:
        return _build_shared_cmd(args)
    from forge_lang.compiler import build
    out = args.output or os.path.splitext(args.file)[0]
    build(args.file, out, mode=args.mode, keep_c=args.keep_c,
          debug=args.debug, freestanding=args.freestanding,
          no_bounds_checks=args.no_bounds_checks,
          no_overflow_checks=args.no_overflow_checks,
          portable=args.portable,
          link_libs=args.link_libs, lib_dirs=args.lib_dirs,
          include_dirs=args.include_dirs, blas=args.blas,
          sandbox=args.sandbox, sandbox_caps=args.sandbox_caps)
    print(f"built: {out} (mode={args.mode}"
          f"{', freestanding' if args.freestanding else ''}"
          f"{', no-bounds-checks' if args.no_bounds_checks else ''}"
          f"{', no-overflow-checks' if args.no_overflow_checks else ''}"
          f"{', portable' if args.portable else ''}"
          f"{', blas' if args.blas else ''}"
          f"{', sandbox' if args.sandbox else ''})")
    return 0


def _build_shared_cmd(args):
    if args.debug:
        raise ForgeError("--debug is not supported with --shared")
    if args.sandbox:
        raise ForgeError("--sandbox is not supported with --shared")
    from forge_lang.compiler import build_shared
    out = args.output or (os.path.splitext(args.file)[0] + ".so")
    build_shared(args.file, out, mode=args.mode, portable=args.portable,
                 link_libs=args.link_libs, lib_dirs=args.lib_dirs,
                 include_dirs=args.include_dirs, blas=args.blas)
    print(f"built shared library: {out} (mode={args.mode}"
          f"{', portable' if args.portable else ''}"
          f"{', blas' if args.blas else ''})")
    return 0


def _cmd_run(args):
    from forge_lang.compiler import (
        _apply_blas_shim,
        _cc_flags,
        _compile_c,
        compile_file,
    )
    if getattr(args, "fat_strings", False):
        from forge_lang.fat_strings import compile_file_fat_strings
        c_source = compile_file_fat_strings(args.file, mode=args.mode)
    else:
        c_source, _ = compile_file(args.file, mode=args.mode,
                                   no_bounds_checks=args.no_bounds_checks,
                                   no_overflow_checks=args.no_overflow_checks)
    if args.blas or os.environ.get("QASIDA_BLAS") == "1":
        c_source = _apply_blas_shim(c_source)
    if args.sandbox:
        from forge_lang.sandbox import (
            apply_sandbox_shim,
            effective_sandbox_caps,
            parse_sandbox_caps,
        )
        caps = (parse_sandbox_caps(args.sandbox_caps) if args.sandbox_caps is not None
                else effective_sandbox_caps(args.file, mode=args.mode))
        c_source = apply_sandbox_shim(c_source, caps)
    with tempfile.TemporaryDirectory(prefix="forge2_run_") as td:
        c_path = os.path.join(td, "prog.c")
        exe = os.path.join(td, "prog")
        with open(c_path, "w", encoding="utf-8") as f:
            f.write(c_source)
        # Share _cc_flags and _compile_c with compiler.build() so `run`
        # and `build` never drift on warnings, OpenSSL fallback, or errors.
        flags = _cc_flags(args.mode, portable=args.portable)
        _compile_c(flags, exe, c_path,
                   link_libs=args.link_libs, lib_dirs=args.lib_dirs,
                   include_dirs=args.include_dirs, blas=args.blas)
        prog_args = list(args.program_args)
        if prog_args and prog_args[0] == "--":
            prog_args = prog_args[1:]
        proc = subprocess.run([exe] + prog_args, check=False)
        return proc.returncode


def _json_error_payload(file_path, diagnostics):
    return {
        "ok": len(diagnostics) == 0,
        "file": file_path,
        "error_count": len(diagnostics),
        "diagnostics": diagnostics,
    }


def _cmd_lint(args):
    # The implementation is Qasida (tools_qasida/lint.fg);
    # forge_lang.lint is only its launcher.
    from forge_lang.lint import run_lint
    return run_lint(args.files, json_output=args.json,
                    fix=args.fix, allow=args.allow,
                    library=args.lib)


def _cmd_guide(args):
    from forge_lang.guide import guide_text
    print(guide_text(), end="")
    return 0


def _cmd_signatures(args):
    # The implementation is Qasida
    # (tools_qasida/signatures.fg); this handler only
    # forwards the stdlib path, the working directory,
    # and the parsed flags through the shared bootstrap
    # launcher, as guide/lint/daemon/replay/seal/
    # modelcheck/releasekit do. The old
    # forge_lang/signatures.py is deleted (forge_lang
    # Qasida migration slice 5).
    from forge_lang.bootstrap_launcher import STDLIB, cached_binary, raise_stack
    try:
        binary = cached_binary("signatures")
    except OSError as e:
        print(f"qasida signatures: {e}", file=sys.stderr)
        return 1
    cmd = [binary, "--stdlib", STDLIB,
           "--cwd", os.getcwd()]
    if args.list:
        cmd.append("--list")
    if args.all:
        cmd.append("--all")
    if args.module is not None:
        cmd += ["--module", args.module]
    raise_stack()
    return subprocess.run(cmd, check=False).returncode


def _run_releasekit(argv):
    # The implementation is Qasida
    # (tools_qasida/releasekit.fg); these handlers only
    # forward argv through the shared bootstrap
    # launcher, as guide/lint/daemon/replay/seal do.
    # The old forge_lang/releasekit.py is deleted
    # (forge_lang Qasida migration slice 4).
    from forge_lang.bootstrap_launcher import cached_binary, raise_stack
    try:
        binary = cached_binary("releasekit")
    except OSError as e:
        print(f"qasida releasekit: {e}", file=sys.stderr)
        return 1
    raise_stack()
    return subprocess.run([binary, *argv],
                          check=False).returncode


def _cmd_explain(args):
    return _run_releasekit(["explain", args.code])


def _diag_dicts(errors, warnings, source, file_path):
    """JSON diagnostic dicts, enriched with safe-fix edits (#350)."""
    from forge_lang.diagnostics import suggested_fix

    def enrich(diags):
        out = []
        for e in diags:
            d = e.to_dict(file_path)
            fix = suggested_fix(e, source)
            if fix:
                d["suggested_edits"] = [fix]
            out.append(d)
        return out

    return enrich(errors), enrich(warnings)


def _cmd_check_diagnostics(args):
    """Diagnostics pipeline: #346/#349/#350/#357/#359/#360.

    Used when any diagnostics flag is present or JSON output is
    requested; plain text `check` keeps the compile_file path.
    """
    from forge_lang.diagnostics import (
        apply_fixes,
        cached_file_diagnostics,
        collect_file_diagnostics,
        format_diagnostic,
    )

    werror = getattr(args, "Werror", False)
    if getattr(args, "incremental", False) and not getattr(args, "fix", False):
        payload, hit = cached_file_diagnostics(
            args.file, mode=args.mode, target=args.target,
            freestanding=args.freestanding, werror=werror)
        print(f"incremental: cache {'hit' if hit else 'miss'} "
              f"for {args.file}", file=sys.stderr)
        errors, warnings = payload["errors"], payload["warnings"]
        if args.error_format == "json":
            print(json.dumps({
                "ok": not errors and not (werror and warnings),
                "file": args.file, "error_count": len(errors),
                "warning_count": len(warnings),
                "diagnostics": errors, "warnings": warnings,
                "cache_hit": hit}, indent=2))
        else:
            with open(args.file, encoding="utf-8") as f:
                source = f.read()
            for d in errors + warnings:
                err = ForgeError(d["message"], d["line"], d["col"],
                                 code=d["code"], severity=d["severity"],
                                 hint=d.get("hint"))
                print(format_diagnostic(err, source, args.file),
                      file=sys.stderr)
            if not errors and not (werror and warnings):
                print("ok: no errors")
        return 1 if errors or (werror and warnings) else 0

    all_sites = not getattr(args, "minimize", False)
    source, result = collect_file_diagnostics(
        args.file, mode=args.mode, target=args.target,
        freestanding=args.freestanding, all_sites=all_sites)
    errors, warnings = result["errors"], result["warnings"]
    if getattr(args, "fix", False):
        fixed, applied = apply_fixes(source, errors + warnings)
        for fix in applied:
            print(f"fix: {args.file}:{fix['line']}: "
                  f"{fix['old']} -> {fix['new']} ({fix['kind']})")
        if applied:
            with open(args.file, "w", encoding="utf-8") as f:
                f.write(fixed)
            print(f"fix: applied {len(applied)} fix(es); re-checking")
            source, result = collect_file_diagnostics(
                args.file, mode=args.mode, target=args.target,
                freestanding=args.freestanding, all_sites=all_sites)
            errors, warnings = result["errors"], result["warnings"]
        else:
            print("fix: no safe fixes to apply")
    if args.error_format == "json":
        err_dicts, warn_dicts = _diag_dicts(errors, warnings, source,
                                            args.file)
        print(json.dumps({
            "ok": not errors and not (werror and warnings),
            "file": args.file, "error_count": len(errors),
            "warning_count": len(warnings),
            "diagnostics": err_dicts, "warnings": warn_dicts}, indent=2))
    else:
        for e in errors + warnings:
            print(format_diagnostic(e, source, args.file), file=sys.stderr)
        if not errors and not (werror and warnings):
            print("ok: no errors")
    return 1 if errors or (werror and warnings) else 0


def _cmd_expand(args):
    from forge_lang.diagnostics import expand_file
    print(expand_file(args.file), end="")
    return 0


def _cmd_check_def_incremental(args):
    from forge_lang.def_store import check_file_def_incremental

    res = check_file_def_incremental(
        args.file, mode=args.mode, target=args.target,
        freestanding=args.freestanding,
    )
    print(
        f"def-store: checked {res['rechecked']}/{res['total']} fns "
        f"({res['cached']} cached) in {res['elapsed_ms']:.1f}ms",
        file=sys.stderr,
    )
    if args.error_format == "json":
        print(json.dumps({
            "ok": res["ok"],
            "file": args.file,
            "error_count": len(res["errors"]),
            "diagnostics": res["errors"],
            "rechecked": res["rechecked"],
            "cached": res["cached"],
            "total": res["total"],
            "elapsed_ms": round(res["elapsed_ms"], 2),
        }, indent=2))
    elif res["ok"]:
        print("ok: no errors")
    else:
        for e in res["errors"]:
            print(f"qasida: error: {e['line']}:{e['col']}: {e['message']}",
                  file=sys.stderr)
    return 0 if res["ok"] else 1


def _cmd_check_gates(args):
    """Refinements / untrusted gates; None when neither flag is set."""
    if getattr(args, "refinements", False):
        from forge_lang.refine import check_refinements
        with open(args.file) as fh:
            violations, decls = check_refinements(fh.read())
        for line in violations:
            print(line, file=sys.stderr)
        if not violations:
            print(f"refinements: OK ({len(decls)} declared)")
        return 1 if violations else 0
    if getattr(args, "untrusted", False):
        from forge_lang.untrusted import check_untrusted
        flagged, lines = check_untrusted(args.file)
        for line in lines:
            print(line, file=sys.stderr if flagged else sys.stdout)
        return 1 if flagged else 0
    return None


def _cmd_check_seal(args, mode):
    # The implementation is Qasida (tools_qasida/seal.fg);
    # this handler only forwards argv through the shared
    # bootstrap launcher, as guide/lint/daemon/replay do.
    # The old forge_lang/seal.py is deleted (forge_lang
    # Qasida migration slice 2).
    from forge_lang.bootstrap_launcher import cached_binary, raise_stack
    try:
        binary = cached_binary("seal")
    except OSError as e:
        print(f"qasida seal: {e}", file=sys.stderr)
        return 1
    raise_stack()
    return subprocess.run([binary, mode, args.file],
                          check=False).returncode


def _cmd_check_releasekit(args):
    if getattr(args, "fixpoint", None):
        return _run_releasekit(
            ["fixpoint", args.file, args.fixpoint])
    if getattr(args, "seal", False) and getattr(args, "sign_key", None):
        return _run_releasekit(
            ["sign", args.file, args.sign_key])
    if getattr(args, "verify_seal", False) and getattr(args, "sign_key", None):
        return _run_releasekit(
            ["verify-signed", args.file, args.sign_key])
    if getattr(args, "seal", False):
        return _cmd_check_seal(args, "--seal")
    if getattr(args, "verify_seal", False):
        return _cmd_check_seal(args, "--verify")
    if getattr(args, "capability_diff", None):
        from forge_lang.capdiff import capability_diff
        flagged, lines = capability_diff(args.capability_diff, args.file)
        for line in lines:
            print(line, file=sys.stderr if flagged else sys.stdout)
        return 1 if flagged else 0
    return None


def _cmd_check(args):
    releasekit = _cmd_check_releasekit(args)
    if releasekit is not None:
        return releasekit
    gate = _cmd_check_gates(args)
    if gate is not None:
        return gate
    if getattr(args, "def_incremental", False):
        return _cmd_check_def_incremental(args)
    diag_flags = any(getattr(args, name, False) for name in
                     ("warnings", "Werror", "fix", "incremental",
                      "minimize"))
    if diag_flags or args.error_format == "json":
        try:
            return _cmd_check_diagnostics(args)
        except FileNotFoundError:
            if args.error_format == "json":
                err = ForgeError(f"file not found: {args.file}", code="E001")
                print(json.dumps(_json_error_payload(
                    args.file, [err.to_dict(args.file)]), indent=2))
                return 1
            raise
    # Plain text check (Python path): friendly Elm-style
    # diagnostics for every error site (snippet + caret + hint),
    # then the full compile_file pass so codegen-level errors
    # and dump flags keep their exact behaviour. Default
    # dispatch renders the same rich diagnostics after a hosted
    # rejection (dispatch.py _run_hosted_plain_check).
    dump_flags = any(getattr(args, name, False) for name in
                     ("dump_error_sets", "dump_tail_calls",
                      "dump_contracts", "dump_effects",
                      "dump_assurance", "dump_capabilities"))
    if not dump_flags:
        from forge_lang.diagnostics import collect_file_diagnostics, format_diagnostic
        try:
            source, result = collect_file_diagnostics(
                args.file, mode=args.mode, target=args.target,
                freestanding=args.freestanding, all_sites=True)
        except FileNotFoundError:
            err = ForgeError(f"file not found: {args.file}", code="E001")
            print(format_diagnostic(err, "", args.file),
                  file=sys.stderr)
            return 1
        if result["errors"]:
            for e in result["errors"]:
                print(format_diagnostic(e, source, args.file),
                      file=sys.stderr)
            return 1
    from forge_lang.compiler import compile_file
    try:
        compile_file(args.file, mode=args.mode,
                     freestanding=args.freestanding,
                     dump_error_sets=args.dump_error_sets,
                     dump_tail_calls=args.dump_tail_calls,
                     dump_contracts=args.dump_contracts,
                     dump_effects=args.dump_effects,
                     dump_assurance=args.dump_assurance,
                     dump_capabilities=args.dump_capabilities,
                     target=args.target)
    except ForgeError as e:
        if dump_flags:
            raise
        try:
            with open(args.file, encoding="utf-8") as f:
                source = f.read()
        except OSError:
            source = ""
        from forge_lang.diagnostics import format_diagnostic
        print(format_diagnostic(e, source, args.file), file=sys.stderr)
        return 1
    print("ok: no errors")
    return 0


def _cmd_fmt(args):
    from forge_lang.pretty import format_file
    formatted = format_file(args.file)
    with open(args.file, encoding="utf-8") as f:
        original = f.read()
    if args.check:
        if formatted == original:
            print(f"ok: {args.file} is formatted")
            return 0
        print(f"would reformat: {args.file}")
        return 1
    with open(args.file, "w", encoding="utf-8") as f:
        f.write(formatted)
    print(f"formatted: {args.file}")
    return 0


def _cmd_doc(args):
    from forge_lang.docgen import docs_for_file
    print(docs_for_file(args.file, fmt=args.format), end="")
    return 0


def _cmd_graph(args):
    from forge_lang.graph import graph_for_file
    print(graph_for_file(args.file, mode=args.mode, target=args.target), end="")
    return 0


def _cmd_lsp(_args):
    from forge_lang.lsp import serve
    return serve()


def _cmd_daemon(_args):
    from forge_lang.daemon import serve
    return serve()


def _cmd_mcp(_args):
    from forge_lang.mcp_server import serve
    return serve()


def _cmd_repl(_args):
    from forge_lang.repl import repl_loop
    return repl_loop()


def _cmd_pkg(args):
    from forge_lang.pkg import dispatch
    # pkg runs test programs as `python3 <this file> run <path>`,
    # which works both from a checkout and from an installed wheel.
    return dispatch(list(args.pkg_args), os.path.abspath(__file__), os.getcwd())


def _cmd_emit(args):
    if getattr(args, "fat_strings", False):
        from forge_lang.fat_strings import compile_file_fat_strings
        print(compile_file_fat_strings(args.file, mode=args.mode))
        return 0
    from forge_lang.compiler import compile_file
    c_source, _ = compile_file(args.file, mode=args.mode, freestanding=args.freestanding,
                               no_bounds_checks=args.no_bounds_checks,
                               no_overflow_checks=args.no_overflow_checks)
    print(c_source)
    return 0


def _cmd_stack(args):
    from forge_lang.stackusage import format_report, measure
    report = measure(args.file, mode=args.mode, limit=args.limit,
                     freestanding=args.freestanding)
    print(format_report(report), end="")
    return 0


def _cmd_emit_big32(args):
    from forge_lang.compiler import compile_file_rv
    asm, _ = compile_file_rv(args.file)
    print(asm, end="")
    return 0


def _cmd_emit_cuda(args):
    # GPU backend (Phase 1): the real AST-walking generator (codegen_cuda).
    from forge_lang.compiler import compile_file_cuda
    cuda, _ = compile_file_cuda(args.file)
    out = args.output or (os.path.splitext(args.file)[0] + ".cu")
    with open(out, "w", encoding="utf-8") as f:
        f.write(cuda)
    print(f"built cuda: {out} ({len(cuda)} bytes) — needs a CUDA GPU + nvcc to run")
    return 0


def _cmd_emit_wasm(args):
    from forge_lang.compiler import compile_file_wasm
    wasm, _ = compile_file_wasm(args.file, wit_path=args.wit)
    out = args.output or (os.path.splitext(args.file)[0] + ".wasm")
    with open(out, "wb") as f:
        f.write(wasm)
    print(f"built wasm: {out} ({len(wasm)} bytes)")
    return 0


def _cmd_test(args):
    fg_files = [p for p in args.patterns if p.endswith(".fg")]
    if fg_files:
        if len(fg_files) != len(args.patterns):
            raise ForgeError("qasida test: cannot mix .fg files "
                             "with selective test patterns")
        if args.selective or args.changed:
            raise ForgeError("qasida test: --selective/--changed "
                             "apply to the repo suite, not a .fg file")
        from forge_lang.user_tests import run_user_tests
        code = 0
        for path in fg_files:
            code = run_user_tests(
                path, REPO_ROOT, seed=args.seed, trials=args.trials,
                lo=args.lo, hi=args.hi, as_json=args.json,
                cache_path=args.cache,
                use_cache=not args.no_cache,
                timeout=args.timeout, replay_token=args.replay,
                list_only=args.list_only) or code
        return code
    if args.replay or args.no_cache:
        raise ForgeError("qasida test: --replay/--no-cache need "
                         "a .fg file")
    suite = os.path.join(REPO_ROOT, "tests", "run_tests.py")
    if not os.path.exists(suite):
        raise ForgeError("the test suite ships only with a source checkout "
                         "(clone https://github.com/themythofsisyphusjayant/RED-MOON-)")
    selective = (args.selective or args.patterns or args.changed
                 or args.list_only or args.json or args.cache
                 or args.timeout is not None)
    if not selective:
        proc = subprocess.run([sys.executable, suite], cwd=REPO_ROOT,
                              check=False)
        return proc.returncode
    from forge_lang.selective_tests import selective_main
    return selective_main(
        REPO_ROOT,
        patterns=args.patterns,
        changed=args.changed if args.changed else None,
        list_only=args.list_only,
        as_json=args.json,
        cache_path=args.cache,
        timeout=args.timeout)


def _cmd_verify(args):
    from forge_lang.verify import format_verify_report, verify_file
    report = verify_file(
        args.file,
        fuzz=args.fuzz,
        smt=args.smt,
        smt_domain=args.smt_domain,
        trials=args.trials,
        seed=args.seed,
    )
    print(format_verify_report(report, fmt=args.proof_report), end="")
    return 0 if report["ok"] else 1


def _cmd_modelcheck(args):
    # The implementation is Qasida
    # (tools_qasida/modelcheck.fg); this handler only
    # forwards argv through the shared bootstrap
    # launcher, as guide/lint/daemon/replay/seal do.
    # The old forge_lang/modelcheck.py is deleted
    # (forge_lang Qasida migration slice 3).
    from forge_lang.bootstrap_launcher import cached_binary, raise_stack
    try:
        binary = cached_binary("modelcheck")
    except OSError as e:
        print(f"qasida modelcheck: {e}", file=sys.stderr)
        return 1
    raise_stack()
    return subprocess.run([binary, args.file],
                          check=False).returncode


def _cmd_replay(args):
    # The implementation is Qasida (tools_qasida/replay.fg);
    # this handler only forwards argv through the shared
    # bootstrap launcher, as guide/lint/daemon do. The old
    # forge_lang/replay_token.py is deleted (forge_lang
    # Qasida migration slice 1).
    from forge_lang.bootstrap_launcher import cached_binary, raise_stack
    try:
        binary = cached_binary("replay")
    except OSError as e:
        print(f"qasida replay: {e}", file=sys.stderr)
        return 1
    if args.make:
        cmd = [binary, "--make",
               *[str(n) for n in args.make]]
    elif args.token:
        cmd = [binary, args.token]
    else:
        cmd = [binary]
    raise_stack()
    return subprocess.run(cmd, check=False).returncode


def _cmd_wit_component(args):
    # The implementation is Qasida
    # (tools_qasida/wit_component.fg); this handler only
    # forwards argv through the shared bootstrap
    # launcher, as guide/lint/daemon/replay/seal/
    # modelcheck/releasekit/signatures do. The old
    # forge_lang/wit_component.py is deleted (forge_lang
    # Qasida migration slice 6).
    from forge_lang.bootstrap_launcher import cached_binary, raise_stack
    try:
        binary = cached_binary("wit_component")
    except OSError as e:
        print(f"qasida wit-component: {e}", file=sys.stderr)
        return 1
    if args.action == "encode":
        out = args.output
        if out is None:
            out = args.file[:-4] + ".component.wasm" \
                if args.file.endswith(".wit") \
                else args.file + ".component.wasm"
        cmd = [binary, "encode", args.file, out]
    else:
        cmd = [binary, "decode", args.file]
    raise_stack()
    return subprocess.run(cmd, check=False).returncode


def _cmd_wit(args):
    # The implementation is Qasida
    # (tools_qasida/wit.fg); this handler only forwards
    # argv through the shared bootstrap launcher, as
    # guide/lint/daemon/replay/seal/modelcheck/
    # releasekit/signatures/wit-component do. The old
    # forge_lang/wit.py is deleted (forge_lang Qasida
    # migration slice 7). For check, stdin (the program
    # function list) is inherited.
    from forge_lang.bootstrap_launcher import cached_binary, raise_stack
    try:
        binary = cached_binary("wit")
    except OSError as e:
        print(f"qasida wit: {e}", file=sys.stderr)
        return 1
    raise_stack()
    return subprocess.run(
        [binary, args.action, args.file],
        check=False).returncode


_CMD_HANDLERS = {
    "fmt": _cmd_fmt,
    "doc": _cmd_doc,
    "graph": _cmd_graph,
    "verify": _cmd_verify,
    "lsp": _cmd_lsp,
    "daemon": _cmd_daemon,
    "mcp": _cmd_mcp,
    "repl": _cmd_repl,
    "pkg": _cmd_pkg,
    "check": _cmd_check,
    "expand": _cmd_expand,
    "explain": _cmd_explain,
    "guide": _cmd_guide,
    "lint": _cmd_lint,
    "signatures": _cmd_signatures,
    "modelcheck": _cmd_modelcheck,
    "replay": _cmd_replay,
    "wit-component": _cmd_wit_component,
    "wit": _cmd_wit,
    "emit": _cmd_emit,
    "stack": _cmd_stack,
    "emit-big32": _cmd_emit_big32,
    "emit-cuda": _cmd_emit_cuda,
    "emit-wasm": _cmd_emit_wasm,
    "build": _cmd_build,
    "test": _cmd_test,
    "run": _cmd_run,
}


def _dispatch_cmd(args):
    handler = _CMD_HANDLERS.get(args.cmd)
    if handler is None:
        raise ForgeError(f"unknown command: {args.cmd}")
    return handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
