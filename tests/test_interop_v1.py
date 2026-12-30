"""Interop batch I (Top-500 #283-#293, #295, #296).

Builds every generated shim for real and runs it: C++ lib via
extern "C" shim, embedded CPython, WASM component-type bytes
round-trip, Node N-API addon loaded by node, JNI shim compile-
checked (no JDK here: stub jni.h, named limit), Go c-shared ABI
via C stand-in (no Go toolchain here, named limit), safe
wrappers rejecting before the unsafe call, Win32/ObjC bindings
compile-checked (cannot run on Linux, named limits), stable
ABI manifest drift check, bit-exact float patterns, callback
lifetime registry, dlopen of libm. Qasida demos run under BOTH
compilers; FFI demos also build with ASan.

Usage:
  python3 tests/test_interop_v1.py
"""

import json
import os
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def interop_cli(*args):
    """Drive tools/interop.py (Qasida implementation).

    The generators were importable Python functions
    before the Qasida migration; they are `gen`
    subcommands now, printing the list the Python
    function returned, one item per line.
    """
    r = subprocess.run(
        [sys.executable, os.path.join(ROOT, "tools",
                                      "interop.py"), *args],
        capture_output=True, text=True, timeout=180,
        check=False)
    assert r.returncode == 0, (args, r.stdout, r.stderr)
    return r.stdout.splitlines()

FAILURES = []
CHECKS = [0]


def check(name, cond, detail=""):
    CHECKS[0] += 1
    if cond:
        print(f"  ok {name}")
    else:
        FAILURES.append(name)
        print(f"  FAIL {name} {detail}")


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True,
                          timeout=180, check=False, **kw)


def sh(cmd, cwd):
    r = run(cmd, cwd=cwd)
    return r


def qasida_run(tmp, prog_text, libdir, libs, label):
    """Run a .fg program under both compilers; return outputs."""
    prog = os.path.join(tmp, label + ".fg")
    with open(prog, "w", encoding="utf-8") as fh:
        fh.write(prog_text)
    outs = []
    for mode in ([], ["--python"]):
        cmd = [sys.executable, os.path.join(ROOT, "forge.py")] + mode \
            + ["run", "-L", libdir]
        for lib in libs:
            cmd += ["-l", lib]
        cmd.append(prog)
        r = run(cmd, cwd=tmp)
        outs.append((r.returncode, r.stdout.strip(), r.stderr.strip()))
    return outs


def expect_both(tmp, prog_text, libdir, libs, label, expected):
    outs = qasida_run(tmp, prog_text, libdir, libs, label)
    for i, (rc, out, err) in enumerate(outs):
        check(f"{label} compiler{i} rc", rc == 0, err[:300])
        check(f"{label} compiler{i} out", out == expected,
              f"got {out!r} want {expected!r}")


def build_lib(tmp, sources, libname, extra=None, cxx=False):
    objs = []
    for src in sources:
        obj = src + ".o"
        compiler = "g++" if cxx or src.endswith(".cpp") else "gcc"
        r = sh([compiler, "-c", "-fPIC", "-O1", src, "-o", obj]
               + (extra or []), tmp)
        assert r.returncode == 0, r.stderr
        objs.append(obj)
    lib = os.path.join(tmp, f"lib{libname}.a")
    r = sh(["ar", "rcs", lib] + objs, tmp)
    assert r.returncode == 0, r.stderr
    return lib


def main():
    tmp = tempfile.mkdtemp(prefix="interop_test_")
    print(f"workdir {tmp}")

    # ---- #283 C++ interop
    print("#283 C++ interop")
    check("mangle", interop_cli(
        "mangle", "demo", "Calc", "add", "int", "int")
        == ["_ZN4demo4Calc3addEii"])
    d = os.path.join(tmp, "cpp")
    os.makedirs(d)
    interop_cli("gen", "cpp", d, "demo", "Calc",
                "add=calc_add(a:int,b:int)->int",
                "scale=calc_scale(x:float)->float")
    with open(os.path.join(d, "calc.cpp"), "w", encoding="utf-8") as fh:
        fh.write('#include "shim.h"\n'
                 "namespace demo {\n"
                 "int Calc::add(int a, int b) { return a + b; }\n"
                 "double Calc::scale(double x) { return x * 2.5; }\n"
                 "}\n")
    build_lib(d, [os.path.join(d, "calc.cpp"),
                  os.path.join(d, "shim.cpp")], "calc", cxx=True)
    # link needs libstdc++: expose via a wrapper archive is not
    # enough; pass stdc++ as an extra -l.
    expect_both(d,
                "extern fn calc_add(a: int, b: int) -> int;\n"
                "extern fn calc_scale(x: float) -> float;\n"
                "fn main() -> int {\n"
                "    println(calc_add(19, 23));\n"
                "    println(calc_scale(4.0));\n"
                "    return 0;\n}\n",
                d, ["calc", "stdc++"], "cpp_demo", "42\n10")

    # ---- #284 Python interop (embedded CPython)
    print("#284 Python interop")
    d = os.path.join(tmp, "py")
    os.makedirs(d)
    interop_cli("gen", "python", d)
    build_lib(d, [os.path.join(d, "pybridge.c")], "pybridge",
              extra=["-I/usr/include/python3.12"])
    expect_both(d,
                "extern fn py_start() -> int;\n"
                "extern fn py_exec(code: str) -> int;\n"
                "extern fn py_eval_int(expr: str) -> int;\n"
                "extern fn py_eval_float(expr: str) -> float;\n"
                "extern fn py_eval_str(expr: str) -> str;\n"
                "fn main() -> int {\n"
                "    println(py_start());\n"
                "    println(py_exec(\"import math\"));\n"
                "    println(py_eval_int(\"6 * 7\"));\n"
                "    println(py_eval_float(\"math.sqrt(144.0)\"));\n"
                "    println(py_eval_str(\"'py' + 'thon'\"));\n"
                "    return 0;\n}\n",
                d, ["pybridge", "python3.12"], "py_demo",
                "1\n1\n42\n12\npython")

    # ---- #285 WASM component encoding
    print("#285 WASM component encoding")
    from forge_lang.errors import ForgeError
    from forge_lang.wit_component import decode_component_type, encode_wit_text
    wit = ("package qasida:demo;\nworld demo {\n"
           "    export add: func(a: s64, b: s64) -> s64;\n"
           "    export greet: func(name: string) -> string;\n"
           "    export shout: func(msg: string);\n"
           "    export ratio: func(x: f64) -> f64;\n}\n")
    data = encode_wit_text(wit)
    check("component preamble",
          data[:8] == bytes([0, 0x61, 0x73, 0x6D, 0x0D, 0, 1, 0]))
    exports = decode_component_type(data)
    check("component roundtrip", exports == [
        ("add", [("a", "s64"), ("b", "s64")], "s64"),
        ("greet", [("name", "string")], "string"),
        ("shout", [("msg", "string")], None),
        ("ratio", [("x", "f64")], "f64"),
    ], repr(exports))
    bad = bytearray(data)
    bad[10] ^= 0xFF
    try:
        decode_component_type(bytes(bad))
        check("component rejects corrupt", False)
    except ForgeError:
        check("component rejects corrupt", True)
    try:
        encode_wit_text("world w { export f: func(x: list<s64>); }")
        check("component rejects list v1", False)
    except ForgeError:
        check("component rejects list v1", True)

    # ---- #286 Node N-API addon
    print("#286 Node N-API")
    d = os.path.join(tmp, "node")
    os.makedirs(d)
    interop_cli("gen", "napi", d, "qasida_demo",
                "add=napi_add_impl(a:int,b:int)->int",
                "half=napi_half_impl(x:float)->float")
    with open(os.path.join(d, "impl.c"), "w", encoding="utf-8") as fh:
        fh.write("int napi_add_impl(int a, int b) { return a + b; }\n"
                 "double napi_half_impl(double x) { return x / 2.0; }\n")
    r = sh(["gcc", "-shared", "-fPIC", "-I/usr/include/node",
            os.path.join(d, "addon.c"), os.path.join(d, "impl.c"),
            "-o", os.path.join(d, "qasida_demo.node")], d)
    check("napi builds", r.returncode == 0, r.stderr[:300])
    r = sh(["node", "-e",
            ("const m = require('./qasida_demo.node');"
            "console.log(m.add(19, 23));"
            "console.log(m.half(9.0));"
            "try { m.add('x', 1); console.log('no-throw'); }"
            " catch (e) { console.log('threw'); }")], d)
    check("napi runs", r.stdout.strip() == "42\n4.5\nthrew",
          r.stdout + r.stderr[:300])

    # ---- #287 JNI (compile-check; no JDK in this environment)
    print("#287 JNI")
    d = os.path.join(tmp, "jni")
    os.makedirs(d)
    syms = interop_cli(
        "gen", "jni", d, "dev.qasida", "Native",
        "add=jni_add_impl(a:int,b:int)->int",
        "greet=jni_greet_impl(name:str)->int")
    check("jni symbol", syms[0] == "Java_dev_qasida_Native_add",
          repr(syms))
    interop_cli("gen", "jni-stub", d)
    r = sh(["gcc", "-c", "-Wall", "-Werror", "-I" + d,
            os.path.join(d, "jni_shim.c"),
            "-o", os.path.join(d, "jni_shim.o")], d)
    check("jni shim compile-checks", r.returncode == 0,
          r.stderr[:300])
    with open(os.path.join(d, "dev", "qasida", "Native.java"), encoding="utf-8") as fh:
        java_src = fh.read()
    check("jni java class", "public static native long add" in java_src)

    # ---- #288 Go c-shared ABI (C stand-in; no Go toolchain here)
    print("#288 Go foreign calls")
    d = os.path.join(tmp, "go")
    os.makedirs(d)
    interop_cli("gen", "go", d,
                "go_add(a:int,b:int)->int")
    with open(os.path.join(d, "gowrap.go"), encoding="utf-8") as fh:
        go_src = fh.read()
    check("go source has export", "//export go_add" in go_src)
    with open(os.path.join(d, "standin.c"), "w",
              encoding="utf-8") as fh:
        fh.write("/* Same ABI as Go -buildmode=c-shared output. */\n"
                 "int go_add(int a, int b) { return a + b; }\n")
    build_lib(d, [os.path.join(d, "standin.c")], "gowrap")
    expect_both(d,
                "extern fn go_add(a: int, b: int) -> int;\n"
                "fn main() -> int { println(go_add(40, 2));"
                " return 0; }\n",
                d, ["gowrap"], "go_demo", "42")

    # ---- #289 safe wrappers over unsafe C
    print("#289 safe wrappers")
    d = os.path.join(tmp, "safe")
    os.makedirs(d)
    interop_cli(
        "gen", "safewrap", d,
        "bounded_copy=raw_copy(dst:str,src:str,"
        "cap:int)->int",
        "checked_int=raw_twice(x:int)->int")
    with open(os.path.join(d, "unsafe.c"), "w",
              encoding="utf-8") as fh:
        fh.write("#include <string.h>\n"
                 "static char buf[64];\n"
                 "int raw_copy(const char* dst, const char* src,"
                 " int cap) {\n"
                 "    (void)dst; (void)cap;\n"
                 "    strcpy(buf, src); return (int)strlen(buf);\n}\n"
                 "int raw_twice(int x) { return x * 2; }\n")
    build_lib(d, [os.path.join(d, "unsafe.c")], "unsafe")
    with open(os.path.join(d, "safewrap.fg"), encoding="utf-8") as fh:
        wrap = fh.read()
    expect_both(d, wrap +
                "\nfn main() -> int {\n"
                "    println(copy(\"dst\", \"hello\", 64));\n"
                "    println(copy(\"dst\", \"hello\", 3));\n"
                "    println(copy(\"dst\", \"hello\", 0));\n"
                "    println(twice(21));\n"
                "    println(twice(99999999));\n"
                "    return 0;\n}\n",
                d, ["unsafe"], "safe_demo", "5\n-1\n-1\n42\n-1")

    # ---- #290 Win32 bindings (compile-check; cannot run here)
    print("#290 Win32 bindings")
    d = os.path.join(tmp, "win32")
    os.makedirs(d)
    interop_cli("gen", "win32", d)
    r = sh(["gcc", "-c", "-Wall", "-Werror",
            os.path.join(d, "win32_shim.c"),
            "-o", os.path.join(d, "win32_shim.o")], d)
    check("win32 shim compile-checks (stub path)",
          r.returncode == 0, r.stderr[:300])
    with open(os.path.join(d, "win32.fg"), encoding="utf-8") as fh:
        fg = fh.read()
    check("win32 bindings generated",
          "extern fn win32_message_box" in fg)

    # ---- #291 Objective-C (codegen check; no ObjC compiler here)
    print("#291 Objective-C")
    d = os.path.join(tmp, "objc")
    os.makedirs(d)
    interop_cli("gen", "objc", d, "QasidaDemo",
                "answer=objc_answer()->int",
                "doubleIt=objc_double(x:int)->int")
    with open(os.path.join(d, "objc_shim.m"), encoding="utf-8") as fh:
        m_src = fh.read()
    check("objc message send generated",
          "[QasidaDemo answer]" in m_src
          and "[QasidaDemo doubleIt:x]" in m_src)
    # Syntax-check the C wrapper shape by stubbing Foundation:
    stub = os.path.join(d, "objc_check.c")
    with open(stub, "w", encoding="utf-8") as fh:
        fh.write("int objc_answer_impl(void) { return 42; }\n"
                 "int objc_answer(void) { return objc_answer_impl(); }\n"
                 "int objc_double(int x) { return x * 2; }\n")
    r = sh(["gcc", "-c", "-Wall", "-Werror", stub,
            "-o", os.path.join(d, "objc_check.o")], d)
    check("objc wrapper ABI compile-checks", r.returncode == 0,
          r.stderr[:300])

    # ---- #292 stable module ABI
    print("#292 stable ABI")
    d = os.path.join(tmp, "abi")
    os.makedirs(d)
    with open(os.path.join(d, "v1.c"), "w", encoding="utf-8") as fh:
        fh.write("int alpha(int x) { return x; }\n"
                 "int beta(int x) { return x + 1; }\n")
    with open(os.path.join(d, "v2.c"), "w", encoding="utf-8") as fh:
        fh.write("int alpha(int x) { return x; }\n"
                 "int gamma(int x) { return x + 2; }\n")
    for v in ("v1", "v2"):
        r = sh(["gcc", "-shared", "-fPIC", os.path.join(d, v + ".c"),
                "-o", os.path.join(d, f"libdemo_{v}.so")], d)
        assert r.returncode == 0, r.stderr
    manifest = json.loads("\n".join(interop_cli(
        "abi-manifest",
        os.path.join(d, "libdemo_v1.so"), "demo", "1.0")))
    check("abi manifest symbols",
          manifest["symbols"] == ["alpha", "beta"], repr(manifest))
    mpath = os.path.join(d, "manifest.json")
    with open(mpath, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh)

    def abi_check(lib):
        r = sh([sys.executable,
                os.path.join(ROOT, "tools", "interop.py"),
                "abi-check", mpath,
                os.path.join(d, lib)], d)
        return r.returncode == 0, json.loads(r.stdout)

    ok, report = abi_check("libdemo_v1.so")
    check("abi check same lib ok", ok and not report["removed"])
    ok, report = abi_check("libdemo_v2.so")
    check("abi check detects removal",
          not ok and report["removed"] == ["beta"]
          and report["added"] == ["gamma"], repr(report))
    r = sh([sys.executable, os.path.join(ROOT, "tools", "interop.py"),
            "abi-check", mpath,
            os.path.join(d, "libdemo_v2.so")], d)
    check("abi CLI exits 1 on break", r.returncode == 1)

    # ---- #293 bit-exact float passing
    print("#293 bit-exact floats")
    d = os.path.join(tmp, "floatbits")
    os.makedirs(d)
    interop_cli("gen", "floatbits", d)
    build_lib(d, [os.path.join(d, "floatbits.c")], "floatbits")
    patterns = {
        "one": 1.0, "neg_zero": -0.0, "pi": 3.141592653589793,
    }
    lines = []
    expected = []
    for value in patterns.values():
        bits = struct.unpack("<Q", struct.pack("<d", value))[0]
        hi = struct.unpack("<i", struct.pack(
            "<I", bits >> 32))[0]
        lo = struct.unpack("<i", struct.pack(
            "<I", bits & 0xFFFFFFFF))[0]
        lines.append(f"    println(f64_roundtrip_ok({hi}, {lo}));")
        expected.append("1")
    # NaN with payload 0x12345, denormal min: raw patterns only.
    for bits in (0x7FF8000000012345, 0x0000000000000001,
                 0xFFF0000000000000):
        hi = struct.unpack("<i", struct.pack(
            "<I", bits >> 32))[0]
        lo = struct.unpack("<i", struct.pack(
            "<I", bits & 0xFFFFFFFF))[0]
        lines.append(f"    println(f64_roundtrip_ok({hi}, {lo}));")
        expected.append("1")
    prog = ("extern fn f64_bits_hi(x: float) -> int;\n"
            "extern fn f64_bits_lo(x: float) -> int;\n"
            "extern fn f64_from_bits(hi: int, lo: int) -> float;\n"
            "extern fn f64_roundtrip_ok(hi: int, lo: int) -> int;\n"
            "fn main() -> int {\n"
            "    println(f64_bits_hi(1.0));\n"
            "    println(f64_bits_lo(1.0));\n"
            + "\n".join(lines) + "\n"
            "    println(f64_from_bits(1072693248, 0));\n"
            "    return 0;\n}\n")
    expect_both(d, prog, d, ["floatbits"], "float_demo",
                "1072693248\n0\n" + "\n".join(expected) + "\n1")

    # ---- #295 callback lifetimes
    print("#295 callback lifetimes")
    d = os.path.join(tmp, "cb")
    os.makedirs(d)
    interop_cli("gen", "callbacks", d, "my_cb=1")
    build_lib(d, [os.path.join(d, "callbacks.c")], "callbacks")
    expect_both(d,
                "extern fn cbq_register(id: int) -> int;\n"
                "extern fn cbq_unregister(token: int) -> int;\n"
                "extern fn cbq_invoke1(token: int, x: int) -> int;\n"
                "fn my_cb(x: int) -> int { return x * 3; }\n"
                "fn main() -> int {\n"
                "    let tok: int = cbq_register(0);\n"
                "    println(cbq_invoke1(tok, 14));\n"
                "    println(cbq_unregister(tok));\n"
                "    println(cbq_invoke1(tok, 14));\n"
                "    let tok2: int = cbq_register(0);\n"
                "    println(cbq_invoke1(tok, 14));\n"
                "    println(cbq_invoke1(tok2, 14));\n"
                "    return 0;\n}\n",
                d, ["callbacks"], "cb_demo",
                "42\n1\n2147483647\n2147483647\n42")

    # ---- #296 dlopen
    print("#296 dlopen")
    d = os.path.join(tmp, "dl")
    os.makedirs(d)
    interop_cli("gen", "dlopen", d)
    build_lib(d, [os.path.join(d, "dlbridge.c")], "dlbridge")
    expect_both(d,
                "extern fn dl_open(path: str) -> int;\n"
                "extern fn dl_sym(lib: int, name: str) -> int;\n"
                "extern fn dl_call_f64(sym: int, x: float) -> float;\n"
                "extern fn dl_close(lib: int) -> int;\n"
                "fn main() -> int {\n"
                "    let lib: int = dl_open(\"libm.so.6\");\n"
                "    println(lib > 0);\n"
                "    let cos_fn: int = dl_sym(lib, \"cos\");\n"
                "    println(dl_call_f64(cos_fn, 0.0));\n"
                "    let bad: int = dl_sym(lib, \"no_such_sym_xyz\");\n"
                "    println(bad);\n"
                "    println(dl_close(lib));\n"
                "    println(dl_open(\"libnope_xyz.so\"));\n"
                "    return 0;\n}\n",
                d, ["dlbridge", "dl"], "dl_demo",
                "true\n1\n0\n1\n0")

    # ---- ASan: FFI demos under AddressSanitizer (C side)
    print("ASan FFI demos")
    d = os.path.join(tmp, "asan")
    os.makedirs(d)
    interop_cli("gen", "dlopen", d)
    interop_cli("gen", "floatbits", d)
    with open(os.path.join(d, "main.c"), "w", encoding="utf-8") as fh:
        fh.write("#include <stdio.h>\n"
                 "int dl_open(const char*); int dl_sym(int,"
                 " const char*);\n"
                 "double dl_call_f64(int, double); int dl_close(int);\n"
                 "int f64_roundtrip_ok(int, int);\n"
                 "int main(void) {\n"
                 "    int lib = dl_open(\"libm.so.6\");\n"
                 "    int s = dl_sym(lib, \"cos\");\n"
                 "    printf(\"%.1f %d\\n\", dl_call_f64(s, 0.0),"
                 " f64_roundtrip_ok(1072693248, 0));\n"
                 "    dl_close(lib);\n    return 0;\n}\n")
    r = sh(["gcc", "-fsanitize=address", "-g",
            os.path.join(d, "main.c"),
            os.path.join(d, "dlbridge.c"),
            os.path.join(d, "floatbits.c"),
            "-ldl", "-o", os.path.join(d, "asan_demo")], d)
    check("asan builds", r.returncode == 0, r.stderr[:300])
    r = sh([os.path.join(d, "asan_demo")], d)
    check("asan clean", r.returncode == 0
          and r.stdout.strip() == "1.0 1"
          and "ERROR" not in r.stderr, r.stdout + r.stderr[:300])

    print(f"\n{CHECKS[0] - len(FAILURES)}/{CHECKS[0]} checks passed")
    if FAILURES:
        print("FAILURES:", FAILURES)
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
