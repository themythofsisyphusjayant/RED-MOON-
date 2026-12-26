#!/usr/bin/env python3
"""Top-500 batch Y (systems/perf) own test.

Covers #21 GC pause control, #28 COW value semantics, #32
allocator-aware map, #85 supervisor CSRs, #94 full SBI set,
#180 strict floats, #390 core dumps, #397 perf counters,
#398 tracing probes, #407 monomorphization dump, #410 constant
folding, #417 zero-cost abstractions, #420 binary cache,
#438 distributed training, #439 CUDA math codegen, #452 TLS
certificate + hostname verification.

.fg demos run under BOTH compilers with exact stdout; native
demos also run under ASan. Exit 0 iff ALL PASS.
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

FAILURES = []


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        FAILURES.append(name)
    return ok


def run(args, cwd=ROOT, env=None, timeout=180):
    full_env = dict(os.environ)
    if env:
        full_env.update(env)
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          check=False, env=full_env, timeout=timeout)


def forge(mode, *args, env=None):
    cmd = [sys.executable, os.path.join(ROOT, "forge.py")]
    if mode == "python":
        cmd.append("--python")
    return run(cmd + list(args), env=env)


DEMOS = {
    "gc_pause_demo.fg": "5\n1\n0\n5\n3\n2\ntrue\ntrue\n1\n",
    "cow_value_demo.fg": "true\n2\n3\n3\n1\n99\n1.5\n9.5\n77\n",
    "amap_demo.fg": "true\n2\ntrue\n3\n2\nfalse\n2\ntrue\n11\n",
    "coredump_demo.fg": "true\n72\n81\n",
    "disttrain_demo.fg": "true\ntrue\ntrue\ntrue\n",
    "traceprobe_demo.fg": "true\n1\n0\n2\n2\n-1\n",
    "constfold_demo.fg": "14\n6\n6.25\ntrue\n",
    "zerocost_demo.fg": "true\n4799685\ntrue\n",
}


def test_demos_both_compilers():
    for demo, expected in DEMOS.items():
        path = os.path.join(ROOT, "examples", demo)
        for mode in ("python", "hosted"):
            r = forge(mode, "run", path)
            check(f"{demo} {mode}", r.returncode == 0
                  and r.stdout == expected,
                  repr(r.stdout) + r.stderr.strip()[-200:])


def test_asan():
    from forge_lang.compiler import compile_file
    with tempfile.TemporaryDirectory() as td:
        for demo in ("gc_pause_demo.fg", "cow_value_demo.fg", "amap_demo.fg"):
            c_source, _ = compile_file(os.path.join(ROOT, "examples", demo))
            c_path = os.path.join(td, demo + ".c")
            exe = os.path.join(td, demo + ".bin")
            with open(c_path, "w", encoding="utf-8") as f:
                f.write(c_source)
            r = run(["cc", "-O1", "-g", "-fsanitize=address",
                     "-std=gnu11", "-pthread", "-o", exe, c_path,
                     "-lm", "-lssl", "-lcrypto"])
            if not check(f"asan build {demo}", r.returncode == 0,
                         r.stderr.strip()[-200:]):
                continue
            r = run([exe], env={"ASAN_OPTIONS": "detect_leaks=1"})
            check(f"asan run {demo}", r.returncode == 0
                  and r.stdout == DEMOS[demo],
                  r.stderr.strip()[-300:])


def test_gc_threshold():
    prog = (
        'import "gc.fg";\n'
        "fn main() {\n"
        "    let mut g = gc_new(3);\n"
        "    let a = gc_alloc(g); g = a.1;\n"
        "    let b = gc_alloc(g); g = b.1;\n"
        "    let c = gc_alloc(g); g = c.1;\n"
        "    g = gc_link(g, a.0, b.0);\n"
        "    g = gc_link(g, b.0, a.0);\n"
        "    g = gc_add_root(g, c.0);\n"
        "    let r = gc_maybe_collect(g); g = r.1;\n"
        "    println(r.0);\n"
        "    println(gc_alive_count(g));\n"
        "    println(gc_max_pause_micros(g) >= gc_last_pause_micros(g));\n"
        "}\n")
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "gc_threshold.fg")
        with open(path, "w", encoding="utf-8") as f:
            f.write(prog)
        for mode in ("python", "hosted"):
            r = forge(mode, "run", path)
            check(f"gc threshold {mode}",
                  r.stdout == "2\n1\ntrue\n", repr(r.stdout))


def test_csr_sbi_emit():
    r = forge("python", "emit-big32",
              os.path.join(ROOT, "examples", "riscv_csr_demo.fg"))
    out = r.stdout + r.stderr
    # emit-big32 writes the .s next to the source or stdout
    # depending on flags; read whichever happened.
    asm = out
    s_path = os.path.join(ROOT, "examples", "riscv_csr_demo.s")
    if os.path.exists(s_path):
        with open(s_path, encoding="utf-8") as f:
            asm = f.read()
        os.unlink(s_path)
    for needle in ("csrr", "256", "261", "322", "384", "csrw", "csrs"):
        check(f"csr emit has {needle}", needle in asm)
    if True:
        r = forge("python", "emit-big32",
                  os.path.join(ROOT, "examples", "sbi_demo.fg"))
        asm = r.stdout
        check("sbi emit ecall", "ecall" in asm, r.stderr.strip()[-200:])
        check("sbi emit a7 eid", "mv a7," in asm)
        check("sbi emit a6 fid", "mv a6," in asm)
        check("sbi emit sbiret store", "sw a1," in asm)
    # Native target rejects by name.
    r = forge("python", "emit",
              os.path.join(ROOT, "examples", "sbi_demo.fg"))
    check("sbi native named rejection", r.returncode != 0
          and "big32 target only" in r.stderr, r.stderr.strip()[-200:])


def test_float_strict():
    from forge_lang.compiler import _cc_flags
    os.environ["QASIDA_STRICT_FLOAT"] = "1"
    try:
        flags = _cc_flags("safe")
    finally:
        del os.environ["QASIDA_STRICT_FLOAT"]
    check("strict float flags", "-ffp-contract=off" in flags
          and "-fno-fast-math" in flags, " ".join(flags))
    demo = os.path.join(ROOT, "examples", "float_strict_demo.fg")
    r = forge("python", "run", demo, env={"QASIDA_STRICT_FLOAT": "1"})
    a = 0.1 + 0.2
    b = a * 3.0 - 0.9
    c = b / 7.0 + 1.0 / 3.0
    want = int(c * 1e12) % 1000000007
    check("strict float native bits", r.returncode == want % 256,
          f"rc={r.returncode} want={want}")
    with tempfile.TemporaryDirectory() as td:
        wasm = os.path.join(td, "float_strict.wasm")
        r = forge("python", "emit-wasm",
                  os.path.join(ROOT, "examples", "wasm",
                               "float_strict.fg"), "-o", wasm)
        if check("wasm emit", r.returncode == 0, r.stderr.strip()[-200:]):
            r = run(["node", os.path.join(ROOT, "tools", "run_wasm.mjs"),
                     wasm])
            check("wasm float bits match native",
                  r.stdout.strip() == str(want), repr(r.stdout))


def test_coredump_reader():
    forge("python", "run", os.path.join(ROOT, "examples",
                                        "coredump_demo.fg"))
    r = run([sys.executable, os.path.join(ROOT, "tools",
                                          "read_coredump.py"),
             "/tmp/qasida_coredump_demo.qcd"])
    check("coredump reader", r.returncode == 0
          and "cause=11" in r.stdout and "checksum ok" in r.stdout
          and "reg[3]=0x12345678" in r.stdout, r.stdout + r.stderr)
    with tempfile.TemporaryDirectory() as td:
        bad = os.path.join(td, "bad.qcd")
        with open("/tmp/qasida_coredump_demo.qcd", "rb") as f:
            data = bytearray(f.read())
        data[10] ^= 0xFF
        with open(bad, "wb") as f:
            f.write(data)
        r = run([sys.executable, os.path.join(ROOT, "tools",
                                              "read_coredump.py"), bad])
        check("coredump corrupt rejected", r.returncode != 0)


def test_perf_and_probe():
    with tempfile.TemporaryDirectory() as td:
        exe = os.path.join(td, "qasida_perf")
        r = run(["cc", "-O2", "-Wall", "-Wextra", "-o", exe,
                 os.path.join(ROOT, "tools", "qasida_perf.c")])
        if check("perf build", r.returncode == 0, r.stderr.strip()[-200:]):
            r = run([exe, "20000000"])
            check("perf counters or named fallback",
                  r.returncode == 0 and ("source=perf_event_open" in r.stdout
                                         or "fallback=software" in r.stdout),
                  r.stdout.strip())
            print("   perf:", r.stdout.strip().splitlines()[-1])
        src = os.path.join(td, "probe_demo.c")
        with open(src, "w", encoding="utf-8") as f:
            f.write('#include "qasida_probe.h"\n#include <stdio.h>\n'
                    'int main(void){ QASIDA_PROBE(qasida, tick);'
                    ' printf("ran\\n"); return 0; }\n')
        exe2 = os.path.join(td, "probe_demo")
        r = run(["cc", "-O2", "-I", os.path.join(ROOT, "tools"),
                 "-o", exe2, src])
        if check("probe build", r.returncode == 0, r.stderr.strip()[-200:]):
            r = run([exe2])
            check("probe runs", r.stdout == "ran\n")
            r = run(["readelf", "-n", exe2])
            check("usdt note present", "stapsdt" in r.stdout
                  and "qasida" in r.stdout and "tick" in r.stdout)


def test_monomorph_constfold():
    r = run([sys.executable, os.path.join(ROOT, "tools",
                                          "monomorph_dump.py"),
             os.path.join(ROOT, "examples", "generics_demo.fg")])
    check("monomorph dump", "identity_int" in r.stdout
          and "identity_str" in r.stdout
          and "Pair_int_str" in r.stdout
          and "total instantiations: 4" in r.stdout, r.stdout)
    r = run([sys.executable, os.path.join(ROOT, "tools",
                                          "constfold_dump.py"),
             os.path.join(ROOT, "examples", "constfold_demo.fg")])
    check("constfold dump", r.stdout.strip() == "folded: 8", r.stdout)
    r = forge("python", "emit",
              os.path.join(ROOT, "examples", "constfold_demo.fg"),
              env={"QASIDA_CONST_FOLD": "1"})
    check("constfold emit folded literals",
          "long long a = 14LL;" in r.stdout
          and "double c = 6.25;" in r.stdout)
    # Overflow / div-by-zero must NOT fold (runtime keeps failure).
    prog = ("fn main() {\n"
            "    let x: int = 9223372036854775807 + 1;\n"
            "    println(x);\n}\n")
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "overflow.fg")
        with open(path, "w", encoding="utf-8") as f:
            f.write(prog)
        r = run([sys.executable, os.path.join(ROOT, "tools",
                                              "constfold_dump.py"), path])
        check("constfold keeps overflow", r.stdout.strip() == "folded: 0",
              r.stdout + r.stderr)


def test_zerocost():
    r = forge("python", "emit",
              os.path.join(ROOT, "examples", "zerocost_demo.fg"))
    check("generic monomorphized direct call",
          "sum_generic_int" in r.stdout)
    prog = (
        "fn sum_generic<T>(xs: [T], zero: T) -> T {\n"
        "    let mut total: T = zero;\n"
        "    let mut i: int = 0;\n"
        "    while i < len(xs) { total = total + xs[i]; i = i + 1; }\n"
        "    return total;\n}\n"
        "fn sum_hand(xs: [int], zero: int) -> int {\n"
        "    let mut total: int = zero;\n"
        "    let mut i: int = 0;\n"
        "    while i < len(xs) { total = total + xs[i]; i = i + 1; }\n"
        "    return total;\n}\n"
        "fn main() {\n"
        "    let mut xs: [int] = [];\n"
        "    let mut i: int = 0;\n"
        "    while i < 50000 { push(xs, i % 97); i = i + 1; }\n"
        "    let t0: int = clock_micros();\n"
        "    let mut hand: int = 0;\n"
        "    let mut rep: int = 0;\n"
        "    while rep < 40 { hand = hand + sum_hand(xs, 0);"
        " rep = rep + 1; }\n"
        "    let t1: int = clock_micros();\n"
        "    let mut generic: int = 0;\n"
        "    rep = 0;\n"
        "    while rep < 40 { generic = generic + sum_generic(xs, 0);"
        " rep = rep + 1; }\n"
        "    let t2: int = clock_micros();\n"
        "    println(hand == generic);\n"
        "    println(t1 - t0);\n"
        "    println(t2 - t1);\n}\n")
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "zerocost_bench.fg")
        with open(path, "w", encoding="utf-8") as f:
            f.write(prog)
        r = forge("python", "run", path)
        lines = r.stdout.strip().splitlines()
        ok = len(lines) == 3 and lines[0] == "true"
        if ok:
            hand_us, gen_us = int(lines[1]), int(lines[2])
            print(f"   zerocost hand={hand_us}us generic={gen_us}us")
            ok = gen_us < max(hand_us * 3, hand_us + 5000)
        check("zerocost perf parity", ok, repr(r.stdout))


def test_binary_cache():
    import time
    with tempfile.TemporaryDirectory() as td:
        cache = os.path.join(td, "cache")
        exe = os.path.join(td, "hello_bin")
        env = {"QASIDA_BIN_CACHE_DIR": cache}
        demo = os.path.join(ROOT, "examples", "hello2.fg")
        t0 = time.time()
        r1 = forge("python", "build", demo, "-o", exe, env=env)
        t1 = time.time()
        with open(exe, "rb") as f:
            first = f.read()
        r2 = forge("python", "build", demo, "-o", exe, env=env)
        t2 = time.time()
        with open(exe, "rb") as f:
            second = f.read()
        cached = os.path.isdir(cache) and len(os.listdir(cache)) == 1
        print(f"   build cold={int((t1-t0)*1000)}ms "
              f"cached={int((t2-t1)*1000)}ms")
        check("binary cache hit identical",
              r1.returncode == 0 and r2.returncode == 0 and cached
              and first == second)
        check("binary cache faster", (t2 - t1) < (t1 - t0))


def test_dist_train():
    r = run([sys.executable, os.path.join(ROOT, "tools",
                                          "dist_train_demo.py")],
            timeout=120)
    check("dist train 2 workers", r.returncode == 0
          and "workers=2" in r.stdout and "ALL PASS" in r.stdout,
          r.stdout + r.stderr)


def test_cuda_math():
    r = forge("python", "run",
              os.path.join(ROOT, "examples", "cuda_math_demo.fg"))
    check("cuda math native reference", r.stdout == "4\n6\n8\n10\n",
          repr(r.stdout) + r.stderr.strip()[-200:])
    with tempfile.TemporaryDirectory() as td:
        cu = os.path.join(td, "cuda_math.cu")
        r = forge("python", "emit-cuda",
                  os.path.join(ROOT, "examples", "cuda_math_demo.fg"),
                  "-o", cu)
        src = ""
        if os.path.exists(cu):
            with open(cu, encoding="utf-8") as f:
                src = f.read()
        check("cuda emit device math", "sqrt(xs[i])" in src
              and "pow(xs[i]" in src and "__global__" in src,
              r.stderr.strip()[-200:])
        r = run([sys.executable, os.path.join(ROOT, "tools",
                                              "simulate_cu.py"), cu])
        check("cuda simulated output matches native",
              r.stdout == "4\n6\n8\n10\n", repr(r.stdout) + r.stderr[-200:])


def test_tls_verify():
    import http.server
    import ssl
    import threading

    with tempfile.TemporaryDirectory() as td:
        def sh(*args):
            r = run(list(args), cwd=td)
            assert r.returncode == 0, (args, r.stderr)
        # Local CA + server cert for localhost only.
        sh("openssl", "req", "-x509", "-newkey", "rsa:2048",
           "-keyout", "ca.key", "-out", "ca.crt", "-days", "2",
           "-nodes", "-subj", "/CN=Qasida Test CA")
        sh("openssl", "req", "-newkey", "rsa:2048", "-keyout",
           "srv.key", "-out", "srv.csr", "-nodes",
           "-subj", "/CN=localhost")
        with open(os.path.join(td, "ext.cnf"), "w", encoding="utf-8") as f:
            f.write("subjectAltName=DNS:localhost\n")
        sh("openssl", "x509", "-req", "-in", "srv.csr", "-CA",
           "ca.crt", "-CAkey", "ca.key", "-CAcreateserial",
           "-out", "srv.crt", "-days", "2", "-extfile", "ext.cnf")
        # Self-signed server cert (untrusted chain).
        sh("openssl", "req", "-x509", "-newkey", "rsa:2048",
           "-keyout", "self.key", "-out", "self.crt", "-days", "2",
           "-nodes", "-subj", "/CN=localhost",
           "-addext", "subjectAltName=DNS:localhost")

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = b"tls-ok"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        def serve(cert, key):
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(os.path.join(td, cert),
                                os.path.join(td, key))
            srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
            srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
            threading.Thread(target=srv.serve_forever,
                             daemon=True).start()
            return srv, srv.server_address[1]

        good_srv, good_port = serve("srv.crt", "srv.key")
        self_srv, self_port = serve("self.crt", "self.key")
        try:
            prog = os.path.join(td, "tls_get.fg")
            with open(prog, "w", encoding="utf-8") as f:
                f.write("fn main() {\n"
                        "    let a = args();\n"
                        "    println(http_get(a[0]));\n}\n")
            exe = os.path.join(td, "tls_get")
            r = forge("python", "build", prog, "-o", exe)
            if not check("tls program builds", r.returncode == 0,
                         r.stderr.strip()[-300:]):
                return
            env = {"SSL_CERT_FILE": os.path.join(td, "ca.crt"),
                   "https_proxy": "", "HTTPS_PROXY": "",
                   "http_proxy": "", "HTTP_PROXY": "",
                   "no_proxy": "localhost,127.0.0.1"}
            r = run([exe, f"https://localhost:{good_port}/"], env=env)
            check("tls valid chain+hostname accepted",
                  r.returncode == 0 and r.stdout.strip() == "tls-ok",
                  repr(r.stdout) + r.stderr.strip()[-200:])
            r = run([exe, f"https://127.0.0.1:{good_port}/"], env=env)
            check("tls wrong hostname rejected", r.returncode != 0,
                  repr(r.stdout) + r.stderr.strip()[-200:])
            r = run([exe, f"https://localhost:{self_port}/"], env=env)
            check("tls self-signed rejected", r.returncode != 0,
                  repr(r.stdout) + r.stderr.strip()[-200:])
        finally:
            good_srv.shutdown()
            self_srv.shutdown()


def main():
    test_demos_both_compilers()
    test_asan()
    test_gc_threshold()
    test_csr_sbi_emit()
    test_float_strict()
    test_coredump_reader()
    test_perf_and_probe()
    test_monomorph_constfold()
    test_zerocost()
    test_binary_cache()
    test_dist_train()
    test_cuda_math()
    test_tls_verify()
    if FAILURES:
        print(f"FAILED: {FAILURES}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
