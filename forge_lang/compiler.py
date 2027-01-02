"""Qasida compiler driver: source -> imports -> checked AST -> C -> binary."""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

from . import ast_nodes as A
from .checker import check
from .codegen import generate
from .errors import ForgeError
from .infer import infer_types
from .parser import parse


def _cc():
    """C compiler binary for native builds. Override with QASIDA_CC
    (e.g. a cross compiler); the default is "cc" and is unchanged."""
    return os.environ.get("QASIDA_CC", "cc")


def load_program(path, seen=None, _source=None):
    """Parse a file and recursively resolve its imports into one Program.

    `seen` is a true visited set, not just the current path:
    a file already included through another import branch is
    skipped instead of included twice. Before this change the
    set was cleared on return (`seen.remove`), so diamond
    imports (nn.fg + tensor_autograd.fg both pulling in
    tensor.fg) duplicated every struct and function and
    failed with "duplicate struct 'Tensor'". That forced
    every library to avoid shared imports and made libraries
    uncombinable — the single biggest ecosystem blocker.
    Circular imports now resolve to an empty contribution
    for the repeated file; the checker's duplicate-name
    errors still catch two DIFFERENT files defining the
    same name, which is a real conflict, not dedup's job.
    """
    if seen is None:
        seen = set()
    real = os.path.realpath(path)
    if real in seen:
        return A.Program([], [], [], [])
    seen.add(real)
    if _source is None:
        with open(path, "r", encoding="utf-8") as f:
            source = f.read()
    else:
        source = _source
    prog = parse(source)
    # Stamp this file's own functions with their source
    # file (imports are merged below, after stamping,
    # so each function keeps its own file). This is
    # what makes --debug #line directives correct
    # across files instead of misattributing stdlib
    # code to the main file.
    for fn in prog.funcs:
        fn.file = real
    for idf in (prog.impls or []):
        idf.file = real
        for m in idf.methods:
            m.file = real
    # Top-500 #110: a default method body lives in the
    # trait's file (extension visibility inside it).
    for td in (prog.traits or []):
        td.file = real
    # Top-500 #108: defining-file stamps for structs (an
    # inherent impl in another file is an extension impl)
    # and the direct import edges extension visibility
    # is decided from.
    for sd in (prog.structs or []):
        sd.file = real
    import_edges = []
    base = os.path.dirname(real)
    all_funcs = list(prog.funcs)
    all_structs = list(prog.structs or [])
    all_enums = list(prog.enums or [])
    all_traits = list(prog.traits or [])
    all_impls = list(prog.impls or [])
    all_aliases = list(prog.aliases or [])
    all_newtypes = list(prog.newtypes or [])
    for imp in prog.imports:
        # Stdlib lookup: in-package forge_lang/stdlib/ (works both
        # from a checkout and from an installed wheel).
        candidates = [
            os.path.join(base, imp),
            os.path.join(os.getcwd(), imp),
            os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "stdlib", os.path.basename(imp)),
        ]
        found = next((c for c in candidates if os.path.exists(c)), None)
        if found is None:
            raise ForgeError(f"import not found: {imp} (looked in {base} and stdlib)")
        import_edges.append((real, os.path.realpath(found)))
        sub = load_program(found, seen)
        import_edges.extend(getattr(sub, "import_edges", None) or [])
        all_funcs.extend(sub.funcs)
        all_structs.extend(sub.structs or [])
        all_enums.extend(sub.enums or [])
        all_traits.extend(sub.traits or [])
        all_impls.extend(sub.impls or [])
        all_aliases.extend(sub.aliases or [])
        all_newtypes.extend(sub.newtypes or [])
    return A.Program([], all_funcs, all_structs, all_enums,
                     all_traits, all_impls, all_aliases, all_newtypes,
                     import_edges=import_edges)


def compile_source(source, mode="safe", freestanding=False,
                   no_bounds_checks=False, no_overflow_checks=False):
    from .checker import make_target
    program = parse(source)
    check(program, freestanding=freestanding,
          target=make_target("native", mode=mode, freestanding=freestanding))
    types = infer_types(program)
    return generate(program, types, mode=mode, freestanding=freestanding,
                    no_bounds_checks=no_bounds_checks,
                    no_overflow_checks=no_overflow_checks), program


def compile_file(path, mode="safe", require_main=True, debug=False, freestanding=False,
                 no_bounds_checks=False, no_overflow_checks=False, dump_error_sets=False,
                 target="native", dump_tail_calls=False, dump_contracts=False,
                 dump_effects=False, dump_assurance=False,
                 dump_capabilities=False):
    # #47 backtraces: debug builds need the native preamble
    # (stderr + the shadow stack), which freestanding has not got.
    if debug and freestanding:
        raise ForgeError("--debug is not supported with --freestanding")
    from .checker import make_target
    program = load_program(path)
    check(program, require_main=require_main, freestanding=freestanding,
          dump_error_sets=dump_error_sets,
          dump_tail_calls=dump_tail_calls,
          dump_contracts=dump_contracts,
          dump_effects=dump_effects,
          dump_assurance=dump_assurance,
          dump_capabilities=dump_capabilities,
          target=make_target(target, mode=mode, debug=debug,
                             freestanding=freestanding))
    if os.environ.get("QASIDA_CONST_FOLD") == "1":
        # Top-500 #410: opt-in constant folding (default emit
        # stays byte-identical to the hosted compiler).
        from .constfold import fold_constants
        fold_constants(program)
    types = infer_types(program)
    return generate(program, types, mode=mode, debug=debug, freestanding=freestanding,
                    no_bounds_checks=no_bounds_checks,
                    no_overflow_checks=no_overflow_checks), program


# The --blas shim replaces the runtime's forge_parallel_matmul
# definition (located by signature, replaced through its
# closing brace at column 0) with the CBLAS version below.
# It must NOT match the whole body text: a body edit in the
# runtime (the perf slice added `forge_ever_spawned = 1;`)
# silently turned --blas into a no-op that still linked BLAS
# and dropped the undersized-matrix bounds check. If the
# signature is absent the shim now fails loudly instead.
_BLAS_MATMUL_SIG = (
    "static ForgeFloatArray forge_parallel_matmul"
    "(ForgeFloatArray a, ForgeFloatArray b, long long n) {\n"
)

_BLAS_MATMUL_SHIM = (
    "extern void cblas_dgemm(int Order, int TransA, int TransB, int M, int N, int K,\n"
    "                        double alpha, const double *A, int lda,\n"
    "                        const double *B, int ldb, double beta, double *C, int ldc);\n"
    "static ForgeFloatArray forge_parallel_matmul(ForgeFloatArray a, ForgeFloatArray b, long long n) {\n"
    "    if (n < 0 || n > 2147483647LL) forge_fail(\"parallel_matmul: invalid dimension\", FORGE_FAIL_BOUNDS);\n"
    "    long long sz = n * n;\n"
    "    if (a.len < sz || b.len < sz) forge_fail(\"parallel_matmul: matrix smaller than n*n\", FORGE_FAIL_BOUNDS);\n"
    "    ForgeFloatArray out;\n"
    "    out.len = sz; out.cap = sz;\n"
    "    out.data = (double *)malloc(sizeof(double) * (size_t)(sz > 0 ? sz : 1));\n"
    "    if (!out.data) forge_fail(\"out of memory\", FORGE_FAIL_OOM);\n"
    "    out.ref = forge_arr_ref_new();\n"
    "    if (n == 0) return out;\n"
    "    /* CblasRowMajor=101, CblasNoTrans=111 */\n"
    "    cblas_dgemm(101, 111, 111, (int)n, (int)n, (int)n, 1.0, a.data, (int)n, b.data, (int)n, 0.0, out.data, (int)n);\n"
    "    return out;\n"
    "}"
)


def _apply_blas_shim(c_source):
    """Replace forge_parallel_matmul with a CBLAS dgemm implementation when --blas is enabled.

    Raises ForgeError if the runtime definition cannot be
    located: silently keeping the threaded implementation
    would make --blas a no-op and drop its bounds check.
    """
    start = c_source.find(_BLAS_MATMUL_SIG)
    if start < 0:
        raise ForgeError(
            "--blas: forge_parallel_matmul definition not found "
            "in the emitted C; the CBLAS shim cannot be applied")
    end = c_source.find("\n}\n", start)
    if end < 0:
        raise ForgeError(
            "--blas: forge_parallel_matmul definition is not "
            "terminated; the CBLAS shim cannot be applied")
    return c_source[:start] + _BLAS_MATMUL_SHIM + c_source[end + 2:]


def _blas_link_args():
    """Return linker arguments for system CBLAS (OpenBLAS or reference BLAS)."""
    for candidate in (
        "/lib/x86_64-linux-gnu/libopenblas.so.0",
        "/usr/lib/x86_64-linux-gnu/libopenblas.so.0",
        "/lib/x86_64-linux-gnu/libblas.so.3",
        "/usr/lib/x86_64-linux-gnu/libblas.so.3",
        "/usr/lib64/libopenblas.so.0",
        "/usr/lib64/libblas.so.3",
    ):
        if os.path.exists(candidate):
            return [candidate]
    return ["-lblas"]


def _build_cc_link_args(flags, *, freestanding, include_dirs, lib_dirs,
                        link_libs, use_blas, mingw, have_ssl, no_ssl):
    """Build normalized C compiler flags, standard libs, and extra link args."""
    out_flags = list(flags)
    for inc in include_dirs:
        out_flags.extend(["-I", inc])
    if not freestanding:
        if no_ssl:
            out_flags.append("-DFORGE_NO_OPENSSL")
        elif have_ssl and mingw:
            out_flags.append("-DFORGE_HAVE_OPENSSL")
    libs = ["-lm", "-lws2_32"] if mingw else ["-lm"]
    extra_link = []
    for ld in lib_dirs:
        extra_link.extend(["-L", ld])
    extra_link.extend(f"-l{lib}" for lib in link_libs)
    if use_blas and not freestanding:
        extra_link.extend(_blas_link_args())
    return out_flags, libs, extra_link


def _compile_c(flags, output_path, c_path, *, freestanding=False,
               print_warnings=False, link_libs=(), lib_dirs=(),
               include_dirs=(), blas=False):
    """Invoke the C compiler with shared OpenSSL fallback and error reporting."""
    cc_bin = _cc()
    have_ssl = os.environ.get("QASIDA_HAVE_OPENSSL") == "1"
    no_ssl = os.environ.get("QASIDA_NO_OPENSSL") == "1"
    if not freestanding and not have_ssl and not no_ssl:
        # OpenSSL only when the program can reach TLS: the runtime
        # header defines forge_http_get once; a user call site is a
        # second occurrence. Hello world on a fresh Ubuntu (no
        # libssl-dev) must build with just Python + a C compiler
        # (external review, 28 Dec 2026).
        try:
            with open(c_path, encoding="utf-8",
                      errors="replace") as f:
                c_text = f.read()
        except OSError:
            c_text = ""
        if c_text.count("forge_http_get(") <= 1:
            no_ssl = True
    flags, libs, extra_link = _build_cc_link_args(
        flags, freestanding=freestanding, include_dirs=include_dirs,
        lib_dirs=lib_dirs, link_libs=link_libs,
        use_blas=blas or os.environ.get("QASIDA_BLAS") == "1",
        mingw="mingw" in cc_bin, have_ssl=have_ssl, no_ssl=no_ssl,
    )
    base_cmd = flags + ["-o", output_path, c_path]
    # A missing cc binary is a configuration error, not a
    # traceback: say which compiler was looked for (audit item 9).
    try:
        if freestanding:
            result = subprocess.run(base_cmd + extra_link,
                                    capture_output=True, text=True, check=False)
        elif no_ssl:
            result = subprocess.run(base_cmd + libs + extra_link,
                                    capture_output=True, text=True, check=False)
        else:
            ssl_args = libs + ["-lssl", "-lcrypto"] + extra_link
            result = subprocess.run(base_cmd + ssl_args,
                                    capture_output=True, text=True, check=False)
            if (result.returncode != 0 and not have_ssl
                    and ("cannot find -lssl" in result.stderr
                         or "openssl/ssl.h" in result.stderr
                         or "openssl/err.h" in result.stderr)):
                # Missing headers OR libs: retry with the TLS path
                # compiled out (https_get then fails readably at
                # runtime instead of breaking the whole build).
                retry_cmd = (flags + ["-DFORGE_NO_OPENSSL", "-o",
                                      output_path, c_path]
                             + libs + extra_link)
                result = subprocess.run(retry_cmd,
                                        capture_output=True, text=True, check=False)
    except FileNotFoundError as err:
        raise ForgeError(
            f"C compiler '{cc_bin}' not found (set QASIDA_CC to your compiler)"
        ) from err
    if result.returncode != 0:
        # Fix 3: no silent fallback when cc rejects -march=native
        # (e.g. a cross compiler or TinyCC). Name the remedy.
        msg = f"C compiler failed:\n{result.stderr}"
        if "march" in result.stderr:
            msg += ("\n(if your compiler does not support -march=native, "
                    "retry with --portable)")
        raise ForgeError(msg)
    if print_warnings and result.stderr.strip():
        print(result.stderr, file=sys.stderr)
    return result


def build_shared(source_path, output_path, mode="safe", portable=False,
                 link_libs=(), lib_dirs=(), include_dirs=(), blas=False):
    """Compile a Qasida library (no main required) to a .so for Python ctypes."""
    c_source, _ = compile_file(source_path, mode=mode, require_main=False)
    if blas or os.environ.get("QASIDA_BLAS") == "1":
        c_source = _apply_blas_shim(c_source)
    fd, c_path = tempfile.mkstemp(suffix=".c", prefix="forge2_")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(c_source)
        # Fix 3: a .so is a shipped binary like any other, so it
        # follows build() for the flags — via the shared _cc_flags
        # helper (audit item 10), pinned to "safe": the -O level
        # stays -O2 in both modes (this fix does not change it).
        flags = _cc_flags("safe", portable=portable) + ["-shared", "-fPIC"]
        _compile_c(flags, output_path, c_path,
                   link_libs=link_libs, lib_dirs=lib_dirs,
                   include_dirs=include_dirs, blas=blas)
    finally:
        try:
            os.unlink(c_path)
        except OSError:
            pass
    return output_path


_ERRNO_BUILTINS = ("last_errno", "try_read_file", "try_read_bytes")


def _reject_errno_builtins(program, target):
    """Named big32/WASM rejection for the errno builtins (#46).

    Runs before backend codegen: importing result.fg (which
    try_read_file requires) also brings in Result<float, str>
    and try_parse_int, whose generic backend rejections used
    to fire first and mask the named builtin error
    (test_errcode_v1). Only functions defined in the main
    file are scanned, so an unused stdlib wrapper does not
    reject a program that never calls these builtins.
    """
    import dataclasses

    def walk(node):
        if isinstance(node, A.Call) and node.name in _ERRNO_BUILTINS:
            if target == "big32":
                raise ForgeError(
                    f"builtin {node.name}() is not supported on big32 (v1)")
            if node.name == "last_errno":
                raise ForgeError(
                    "wasm: last_errno() needs errno, "
                    "which WASM does not expose")
            raise ForgeError(
                f"wasm: {node.name}() needs the hosted filesystem, "
                "which WASM does not expose")
        if dataclasses.is_dataclass(node):
            for f in dataclasses.fields(node):
                walk(getattr(node, f.name))
        elif isinstance(node, (list, tuple)):
            for item in node:
                walk(item)

    main_file = None
    for fn in program.funcs:
        if fn.name == "main":
            main_file = getattr(fn, "file", None)
    for fn in program.funcs:
        if main_file is None or getattr(fn, "file", None) == main_file:
            walk(fn)
    for impl in program.impls or []:
        if main_file is None or getattr(impl, "file", None) == main_file:
            walk(impl)


def compile_file_rv(path, freestanding=False, stack_top=None):
    """Forge source -> big32 RISC-V assembly (no C, no x86)."""
    from .checker import make_target
    from .codegen_rv import generate_rv
    program = load_program(path)
    check(program, freestanding=freestanding,
          target=make_target("big32", freestanding=freestanding))
    _reject_errno_builtins(program, "big32")
    types = infer_types(program)
    return generate_rv(program, types, stack_top=stack_top), program


def _check_wit_world(wit_path, funcs):
    """Forward the --wit world check to tools_qasida/wit.fg.

    Thin subprocess protocol only (forge_lang Qasida
    migration slice 7): the Qasida program parses the
    world and checks it; this side only serialises the
    program functions (name, generic flag, return type,
    parameter types; tab-separated, one per line) to its
    stdin and turns its one-line error back into the
    ForgeError the CLI prints. A missing or directory
    WIT path raises the same OSError the old in-process
    open() raised, before any subprocess runs.
    """
    if os.path.isdir(wit_path):
        raise IsADirectoryError(21, "Is a directory", wit_path)
    if not os.path.exists(wit_path):
        raise FileNotFoundError(
            2, "No such file or directory", wit_path)
    from .bootstrap_launcher import cached_binary, raise_stack
    lines = ["\t".join(
        [fn.name,
         "1" if getattr(fn, "type_params", None) else "0",
         fn.ret, *[pt for _pn, pt in fn.params]])
        for fn in funcs]
    try:
        binary = cached_binary("wit")
    except OSError as e:
        raise ForgeError(str(e)) from e
    raise_stack()
    proc = subprocess.run(
        [binary, "check", wit_path],
        input="\n".join(lines) + ("\n" if lines else ""),
        capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        msg = proc.stderr.rstrip("\n")
        msg = msg.removeprefix("qasida: error: ")
        raise ForgeError(msg or "wit check failed")


def compile_file_wasm(path, wit_path=None):
    """Forge source -> WebAssembly binary (subset, see codegen_wasm).

    With wit_path, the program is checked against the WIT world in
    that file before code generation: the world is the interface
    contract, and any mismatch fails the build.
    """
    from .checker import make_target
    from .codegen_wasm import generate_wasm
    program = load_program(path)
    check(program, target=make_target("wasm"))
    _reject_errno_builtins(program, "wasm")
    types = infer_types(program)
    if wit_path is not None:
        _check_wit_world(wit_path, program.funcs)
    return generate_wasm(program, types), program


def compile_file_cuda(path, mode="safe", freestanding=False):
    """Forge source -> CUDA (.cu) for the GPU backend (Phase 1).

    Same pipeline as the other backends (load -> check with the
    cuda target -> infer -> generate), but the generator is
    codegen_cuda, which walks the AST and emits kernels + host
    code. The .cu is NOT compiled here (this VM has no nvcc);
    build_cuda below invokes nvcc where one exists.
    """
    from .checker import make_target
    from .codegen_cuda import generate_cuda
    program = load_program(path)
    check(program, freestanding=freestanding,
          target=make_target("cuda", mode=mode, freestanding=freestanding))
    types = infer_types(program)
    return generate_cuda(program, types), program


def _nvcc():
    """nvcc binary for CUDA builds. Override with QASIDA_NVCC."""
    return os.environ.get("QASIDA_NVCC", "nvcc")


def build_cuda(source_path, output_path, mode="safe", keep_cu=None):
    """Compile a Qasida program to a GPU binary via nvcc.

    Writes the .cu next to the binary (<output>.cu, or keep_cu when
    given) and invokes nvcc with -fmad=false (bit-exact results vs
    the CPU reference — no fused multiply-add) and the proven
    multi-arch -gencode set (sm_75/80/89; the Kaggle T4 is
    sm_75). sm_60 was dropped 29 Nov 2026: CUDA 13.0 (the Kaggle
    image's nvcc since late Nov 2026) no longer supports
    compute_60, and the v1 hardware run failed on it. Raises a
    named ForgeError when nvcc is missing (this VM has none; the
    .cu is built on Kaggle instead).
    """
    cu_source, _ = compile_file_cuda(source_path, mode=mode)
    cu_path = keep_cu or (output_path + ".cu")
    with open(cu_path, "w", encoding="utf-8") as f:
        f.write(cu_source)
    flags = [_nvcc(), "-O2", "-fmad=false",
             "-gencode", "arch=compute_75,code=sm_75",
             "-gencode", "arch=compute_80,code=sm_80",
             "-gencode", "arch=compute_89,code=sm_89"]
    try:
        result = subprocess.run(flags + ["-o", output_path, cu_path],
                                capture_output=True, text=True, check=False)
    except FileNotFoundError as err:
        raise ForgeError(
            f"nvcc not found (looked for '{_nvcc()}'; set QASIDA_NVCC to its path). "
            "This machine has no CUDA toolchain — the .cu was still written "
            f"to {cu_path}; build it on a machine with a CUDA GPU (e.g. Kaggle) "
            f"with: nvcc -O2 -fmad=false {cu_path} -o {output_path}") from err
    if result.returncode != 0:
        raise ForgeError(f"nvcc failed:\n{result.stdout}{result.stderr}")
    if result.stderr.strip():
        print(result.stderr, file=sys.stderr)
    return output_path


def _is_mingw():
    """True when the selected C compiler targets Windows (MinGW)."""
    return "mingw" in _cc()


def _cc_flags(mode, portable=False):
    # The generated header defines every builtin helper; unused ones
    # are expected, so silence that one warning (other -Wall warnings
    # still show).
    # Fix 3: -march=native is the default in BOTH modes (safe gains it;
    # fast already had it). --portable omits it. -march=native is
    # wrong for a cross-compiled binary: it describes the build
    # machine, not the target — so MinGW never gets it, in either
    # mode (the fast-mode carve-out, extended to safe by Fix 3).
    march = [] if (portable or _is_mingw()) else ["-march=native"]
    # Top-500 #180: deterministic float mode. QASIDA_STRICT_FLOAT=1
    # pins strict IEEE evaluation — no FMA contraction, no
    # fast-math reassociation — so native results match the WASM
    # backend's f64 semantics bit for bit. (CUDA already builds
    # with -fmad=false for the same reason.)
    strict = (["-ffp-contract=off", "-fno-fast-math",
               "-fno-unsafe-math-optimizations"]
              if os.environ.get("QASIDA_STRICT_FLOAT") == "1" else [])
    if mode == "fast":
        return [_cc(), "-O3"] + march + strict + ["-std=gnu11", "-Wall", "-Wno-unused-function", "-pthread"]
    return [_cc(), "-O2"] + march + strict + ["-std=gnu11", "-Wall", "-Wextra", "-Wno-unused-function", "-pthread"]


def build(source_path, output_path, mode="safe", keep_c=None, debug=False, freestanding=False,
          no_bounds_checks=False, no_overflow_checks=False, portable=False,
          link_libs=(), lib_dirs=(), include_dirs=(), blas=False, sandbox=False,
          sandbox_caps=None):
    if sandbox and freestanding:
        raise ForgeError("--sandbox is not supported with --freestanding")
    c_source, _ = compile_file(source_path, mode=mode, debug=debug, freestanding=freestanding,
                               no_bounds_checks=no_bounds_checks,
                               no_overflow_checks=no_overflow_checks)
    if (blas or os.environ.get("QASIDA_BLAS") == "1") and not freestanding:
        c_source = _apply_blas_shim(c_source)
    if sandbox:
        from .sandbox import (
            apply_sandbox_shim,
            effective_sandbox_caps,
            parse_sandbox_caps,
        )
        caps = (parse_sandbox_caps(sandbox_caps) if sandbox_caps is not None
                else effective_sandbox_caps(source_path, mode=mode))
        c_source = apply_sandbox_shim(c_source, caps)
    if keep_c:
        with open(keep_c, "w", encoding="utf-8") as f:
            f.write(c_source)
        c_path = keep_c
        cleanup = False
    else:
        fd, c_path = tempfile.mkstemp(suffix=".c", prefix="forge2_")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(c_source)
        cleanup = True
    try:
        # HTTPS needs OpenSSL; if the machine lacks libssl, retry
        # without it (programs that never call http_get still link,
        # because the unused SSL helper is optimised away). On MinGW,
        # Winsock needs -lws2_32, and OpenSSL is off by default in the
        # generated C (QASIDA_HAVE_OPENSSL=1 opts back in).
        # Freestanding: no libc at all, so no -pthread, no -lm, no
        # SSL libs — just -nostdlib. The _start asm is x86_64 Linux
        # only, so freestanding native refuses MinGW outright.
        if freestanding and _is_mingw():
            raise ForgeError("freestanding native is only supported for x86_64 Linux "
                             "(the _start entry uses the Linux exit_group syscall)")
        flags = _cc_flags(mode, portable=portable) + (["-g"] if debug else [])
        if freestanding:
            # -ffreestanding: no libc, so GCC must not emit implicit
            # libc calls (it otherwise rewrites a strlen-shaped loop
            # in the crash-dump header into a strlen() call, which
            # cannot link under -nostdlib). -nostdlib is the link
            # half; -ffreestanding is the compile half.
            flags = [f for f in flags if f != "-pthread"] + ["-nostdlib", "-ffreestanding"]
        # Top-500 #420: binary cache. A repeat build of identical
        # emitted C with identical flags copies the cached binary
        # instead of paying cc again (the COMPILE_TIME.md T3 wall:
        # warm emit ~36 ms, warm build ~383 ms, mostly cc).
        # Keyed on the full C source + flags + link environment;
        # skipped for freestanding/debug/external-link builds and
        # with QASIDA_NO_BIN_CACHE=1.
        cache_path = None
        if (not freestanding and not debug and not link_libs
                and not lib_dirs and not include_dirs
                and os.environ.get("QASIDA_NO_BIN_CACHE") != "1"):
            key_src = "\0".join(
                [c_source, " ".join(flags), str(blas),
                 os.environ.get("QASIDA_HAVE_OPENSSL", ""),
                 os.environ.get("QASIDA_NO_OPENSSL", ""),
                 os.environ.get("QASIDA_BLAS", "")])
            digest = hashlib.sha256(key_src.encode()).hexdigest()
            cache_dir = os.environ.get(
                "QASIDA_BIN_CACHE_DIR",
                os.path.join(os.path.expanduser("~"), ".cache",
                             "qasida", "bin"))
            cache_path = os.path.join(cache_dir, digest)
            if os.path.isfile(cache_path):
                shutil.copyfile(cache_path, output_path)
                os.chmod(output_path, 0o755)
                return output_path
        _compile_c(flags, output_path, c_path,
                   freestanding=freestanding, print_warnings=True,
                   link_libs=link_libs, lib_dirs=lib_dirs,
                   include_dirs=include_dirs, blas=blas)
        if cache_path is not None:
            try:
                os.makedirs(os.path.dirname(cache_path), exist_ok=True)
                shutil.copyfile(output_path, cache_path)
            except OSError:
                pass  # cache is an optimisation, never a failure
    finally:
        if cleanup:
            try:
                os.unlink(c_path)
            except OSError:
                pass
    return output_path
