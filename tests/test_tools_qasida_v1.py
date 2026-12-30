"""Own test: tools/ Qasida migration parity.

gen_font, simulate_cuda, rebase_soc2, read_coredump,
make_static_registry, gen_specs, check_stdlib,
bootstrap_check, bench_compile, simulate_cu, fuzz,
interop, monomorph_dump, constfold_dump,
dist_train_demo, forge_py, and complexity_ratchet are
implemented in Qasida (forge_lang/tools_qasida/*.fg);
the tools/*.py files are thin launchers (the named
Python exception). This is the minimal harness
exception: it pins the exact pre-migration outputs
(captured from the Python implementations), the
launcher-only shape, and runs tests/tools_parity.fg
(Qasida-side).

Run: python3 tests/test_tools_qasida_v1.py
"""

import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from forge_lang.bootstrap_launcher import cached_binary

PASS = 0
FAIL = 0

TOOLS = ["gen_font", "simulate_cuda", "rebase_soc2",
         "read_coredump", "make_static_registry",
         "gen_specs", "check_stdlib",
         "bootstrap_check", "bench_compile",
         "simulate_cu", "fuzz", "interop",
         "monomorph_dump", "constfold_dump",
         "dist_train_demo", "forge_py",
         "complexity_ratchet"]

# sha256 of the pre-migration `python3 tools/gen_font.py`
# stdout (1463 lines, 17805 bytes).
GEN_FONT_SHA256 = ("6893a2d64ad5aa62c95c4e930bd7b26c3634402465"
                   "b288b101b38616d09bec96")

SIMULATE_CUDA_OUT = (
    "cuda dot = 70.0\n"
    "cuda matmul = 19.0 22.0 43.0 50.0\n"
    "cuda embedding = 1.0 0.0 0.0 1.0 1.0 0.0\n"
    "cuda layernorm = 0.9999800005999799 "
    "-0.9999800005999799 -0.9999800005999799 "
    "0.9999800005999799 0.9999800005999799 "
    "-0.9999800005999799\n"
    "cuda attention = 1.0 0.0 0.3302384506733431 "
    "0.6697615493266569 0.8022241853595719 "
    "0.1977758146404282\n"
    "cuda half matmul = 19.0 22.0 43.0 50.0\n"
    "cuda simulation ok — algorithm matches "
    "serial/CPU results\n")


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS {name}")
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def run_tool(name, args, cwd=REPO, env=None):
    return subprocess.run(
        [sys.executable, os.path.join(REPO, "tools",
                                      name + ".py"), *args],
        cwd=cwd, env=env, capture_output=True, text=True,
        check=False)


def main():
    # Launcher-only shape: logic needles live in .fg,
    # not in the Python launchers.
    needles = {
        "gen_font": "glyph_capK",
        "simulate_cuda": "cuda_dot",
        "rebase_soc2": "2147483648",
        "read_coredump": "checksum mismatch",
        "make_static_registry": "hashlib",
        "complexity_ratchet": "is too complex",
        "gen_specs": "specs drift",
        "check_stdlib": "stdlib check:",
        "bootstrap_check": "examples/hello2.fg",
        "bench_compile": "total timed runs",
        "simulate_cu": "_forge_g",
        "fuzz": "fuzz done",
        "interop": "cb_trampoline",
        "monomorph_dump": "total instantiations",
        "constfold_dump": "folded: ",
        "dist_train_demo": "ALL PASS",
        "forge_py": "ForgeIntArray",
    }
    for name in TOOLS:
        with open(os.path.join(REPO, "tools", name + ".py"),
                  encoding="utf-8") as f:
            launcher = f.read()
        check(f"{name} launcher holds no tool logic",
              needles[name] not in launcher
              and f"tools_qasida/{name}.fg" in launcher)
        check(f"{name}.fg shipped as package data path exists",
              os.path.isfile(os.path.join(
                  REPO, "forge_lang", "tools_qasida",
                  name + ".fg")))

    with tempfile.TemporaryDirectory() as td:
        # gen_font: exact bytes, stdout and file modes.
        r = run_tool("gen_font", [])
        digest = hashlib.sha256(r.stdout.encode()).hexdigest()
        check("gen_font exact bytes",
              r.returncode == 0 and digest == GEN_FONT_SHA256,
              f"rc={r.returncode} sha={digest} {r.stderr[:200]}")
        font_path = os.path.join(td, "font.fg")
        r = run_tool("gen_font", [font_path])
        with open(font_path, encoding="utf-8") as f:
            font_file = f.read()
        check("gen_font file mode",
              r.returncode == 0
              and r.stdout == f"wrote {font_path}: 47 glyphs\n"
              and hashlib.sha256(
                  font_file.encode()).hexdigest()
              == GEN_FONT_SHA256, r.stdout + r.stderr[:200])

        # simulate_cuda: exact demo output.
        r = run_tool("simulate_cuda", [])
        check("simulate_cuda exact output",
              r.returncode == 0
              and r.stdout == SIMULATE_CUDA_OUT,
              f"rc={r.returncode} out={r.stdout!r} "
              f"err={r.stderr[:200]}")

        # rebase_soc2: report, file, --check, usage.
        kernel = os.path.join(td, "kernel.fg")
        with open(kernel, "w", encoding="utf-8") as f:
            f.write("let a: int = 65500; // 40000\n"
                    "let b: int = 32767;\n"
                    "let c: int = 32768;\n"
                    "let x40000y: int = 40000;\n")
        rebased = os.path.join(td, "rebased.fg")
        r = run_tool("rebase_soc2", [kernel, rebased])
        check("rebase_soc2 report",
              r.returncode == 0 and r.stdout == (
                  f"  {kernel}:1: 65500 -> 2147549148\n"
                  f"  {kernel}:3: 32768 -> 2147516416\n"
                  f"  {kernel}:4: 40000 -> 2147523648\n"
                  "3 literal(s) shifted by +0x80000000\n"
                  f"wrote {rebased}\n"),
              f"rc={r.returncode} out={r.stdout!r}")
        with open(rebased, encoding="utf-8") as f:
            rebased_text = f.read()
        check("rebase_soc2 file",
              rebased_text == (
                  "// GENERATED by tools/rebase_soc2.py from "
                  f"{kernel} — do not hand-edit; "
                  "edit the source and regenerate.\n"
                  "let a: int = 2147549148; // 40000\n"
                  "let b: int = 32767;\n"
                  "let c: int = 2147516416;\n"
                  "let x40000y: int = 2147523648;\n"),
              repr(rebased_text))
        never = os.path.join(td, "never.fg")
        r = run_tool("rebase_soc2",
                     ["--check", kernel, never])
        check("rebase_soc2 --check writes nothing",
              r.returncode == 0 and not os.path.exists(never)
              and "3 literal(s) shifted" in r.stdout,
              f"rc={r.returncode} out={r.stdout!r}")
        r = run_tool("rebase_soc2", [])
        check("rebase_soc2 usage exit 2",
              r.returncode == 2
              and r.stdout.startswith(
                  "Rebase a freestanding big32 kernel")
              and r.stdout.endswith(
                  "the source stays the version of record.\n\n"),
              f"rc={r.returncode} out={r.stdout[:120]!r}")

        # read_coredump: exact report, usage, corrupt.
        body = (b"QCD1"
                + struct.pack("<IIII", 1, 11, 0x1234, 0x8000)
                + struct.pack("<I", 4)
                + struct.pack("<IIII", 0, 1, 0x12345678,
                              0xDEADBEEF)
                + struct.pack("<I", 2)
                + struct.pack("<II", 0x1000, 20)
                + bytes(range(20))
                + struct.pack("<II", 0x2000, 3) + b"abc")
        dump_path = os.path.join(td, "dump.qcd")
        with open(dump_path, "wb") as f:
            f.write(body + struct.pack(
                "<I", sum(body) % (1 << 32)))
        r = run_tool("read_coredump", [dump_path])
        check("read_coredump exact report",
              r.returncode == 0 and r.stdout == (
                  "cause=11 pc=0x1234 sp=0x8000\n"
                  "reg[0]=0x0\nreg[1]=0x1\n"
                  "reg[2]=0x12345678\nreg[3]=0xdeadbeef\n"
                  "region base=0x1000 len=20 "
                  "head=000102030405060708090a0b0c0d0e0f\n"
                  "region base=0x2000 len=3 head=616263\n"
                  "checksum ok\n"),
              f"rc={r.returncode} out={r.stdout!r}")
        r = run_tool("read_coredump", [])
        check("read_coredump usage exit 2",
              r.returncode == 2 and r.stdout == (
                  "Reader for Qasida kernel core dumps "
                  "(Top-500 #390).\n\n"
                  "Parses the QCD1 format written by "
                  "forge_lang/stdlib/coredump.fg:\n"
                  "magic, version, cause, pc, sp, registers, "
                  "memory regions, and a\n"
                  "trailing byte-sum checksum (verified; a "
                  "corrupt dump is an error,\n"
                  "never a partial print).\n\n"
                  "Usage: python3 tools/read_coredump.py "
                  "<dump.qcd>\n\n"),
              f"rc={r.returncode} out={r.stdout[:120]!r}")
        bad = bytearray(body)
        bad[10] ^= 0xFF
        bad_path = os.path.join(td, "bad.qcd")
        with open(bad_path, "wb") as f:
            f.write(bytes(bad) + struct.pack(
                "<I", sum(body) % (1 << 32)))
        r = run_tool("read_coredump", [bad_path])
        check("read_coredump corrupt rejected",
              r.returncode == 1 and r.stderr.startswith(
                  "ValueError: checksum mismatch: stored "),
              f"rc={r.returncode} err={r.stderr[:200]!r}")

        # make_static_registry: exact manifest + tree.
        reg = os.path.join(td, "reg")
        for rel, text in [
                ("demo/0.1.0/src/lib.fg",
                 "fn lib() -> int { return 1; }\n"),
                ("demo/0.1.0/src/util.fg",
                 "fn util() -> int { return 2; }\n"),
                ("aaa/2.0/src/a.fg",
                 "fn a() -> int { return 3; }\n"),
                ("aaa/1.0/src/.keep", "")]:
            path = os.path.join(reg, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        with open(os.path.join(reg, "README.txt"), "w",
                  encoding="utf-8") as f:
            f.write("not a dir\n")
        static_out = os.path.join(td, "static_out")
        r = run_tool("make_static_registry", [reg, static_out])
        check("make_static_registry report",
              r.returncode == 0 and r.stdout == (
                  f"static registry: 2 package(s) in "
                  f"{static_out}\n"),
              f"rc={r.returncode} out={r.stdout!r} "
              f"err={r.stderr[:200]}")
        with open(os.path.join(static_out, "packages.json"),
                  encoding="utf-8") as f:
            manifest = f.read()
        want = {"packages": [
            {"name": "aaa", "versions": ["1.0", "2.0"],
             "files": {"1.0": [".keep"], "2.0": ["a.fg"]},
             "hashes": {
                 "1.0": {".keep": hashlib.sha256(
                     b"").hexdigest()},
                 "2.0": {"a.fg": hashlib.sha256(
                     b"fn a() -> int { return 3; }\n"
                 ).hexdigest()}}},
            {"name": "demo", "versions": ["0.1.0"],
             "files": {"0.1.0": ["lib.fg", "util.fg"]},
             "hashes": {"0.1.0": {
                 "lib.fg": hashlib.sha256(
                     b"fn lib() -> int { return 1; }\n"
                 ).hexdigest(),
                 "util.fg": hashlib.sha256(
                     b"fn util() -> int { return 2; }\n"
                 ).hexdigest()}}}]}
        check("make_static_registry exact manifest",
              manifest == json.dumps(want, indent=2),
              manifest[:400])
        check("make_static_registry copied files",
              os.path.isfile(os.path.join(
                  static_out, "packages", "demo", "0.1.0",
                  "lib.fg"))
              and os.path.isfile(os.path.join(
                  static_out, "packages", "aaa", "1.0",
                  ".keep")))
        # Rerun over an existing output dir (rmtree path).
        r = run_tool("make_static_registry", [reg, static_out])
        check("make_static_registry rerun replaces output",
              r.returncode == 0, r.stderr[:200])
        r = run_tool("make_static_registry", [])
        check("make_static_registry usage exit 1",
              r.returncode == 1 and r.stderr == (
                  "usage: make_static_registry.py "
                  "<local_registry_dir> <output_dir>\n"),
              f"rc={r.returncode} err={r.stderr!r}")

        # complexity_ratchet with a fake ruff: violation,
        # --update exact baseline, PASS, ruff missing.
        # The launcher resolves the repo root from its own
        # location, so run a copy of the launcher layout:
        # instead point RUFF at the fake and use the real
        # root only for the missing-ruff case; for the
        # fake-root cases invoke the Qasida binary through
        # the same internal argv the launcher forwards.
        fake_root = os.path.join(td, "root")
        os.makedirs(os.path.join(fake_root, "tools"))
        baseline = os.path.join(
            fake_root, "tools", "complexity_baseline.json")
        with open(baseline, "w", encoding="utf-8") as f:
            json.dump({"forge.py::big": 20}, f, indent=1)
            f.write("\n")
        findings = [
            {"filename": os.path.join(fake_root, "forge.py"),
             "message": "`big` is too complex (25 > 10)"},
            {"filename": os.path.join(
                fake_root, "forge_lang", "x.py"),
             "message": "`small` is too complex (11 > 10)"},
            {"filename": os.path.join(fake_root, "forge.py"),
             "message": "`big` is too complex (23 > 10)"}]
        fake_ruff = os.path.join(td, "ruff")
        with open(fake_ruff, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\ncat <<'JSON'\n"
                    + json.dumps(findings) + "\nJSON\n")
        os.chmod(fake_ruff, 0o755)
        binary = cached_binary("complexity_ratchet")
        tmp_json = os.path.join(td, "ruff-out.json")

        def run_ratchet(user_args, ruff_env=fake_ruff,
                        path_env="", home=td):
            return subprocess.run(
                [binary, "--root", fake_root,
                 "--ruff-env", ruff_env, "--path", path_env,
                 "--home", home, "--tmp", tmp_json,
                 "--", *user_args],
                capture_output=True, text=True, check=False)

        r = run_ratchet([])
        check("complexity_ratchet violation exact",
              r.returncode == 1 and r.stdout == (
                  "FAIL: complexity ratchet violations:\n"
                  "  - forge.py::big: complexity grew "
                  "20 -> 25\n"),
              f"rc={r.returncode} out={r.stdout!r}")
        r = run_ratchet(["--update"])
        with open(baseline, encoding="utf-8") as f:
            baseline_text = f.read()
        check("complexity_ratchet --update exact",
              r.returncode == 0 and r.stdout == (
                  "complexity baseline updated: 2 functions "
                  "-> tools/complexity_baseline.json\n")
              and baseline_text == json.dumps(
                  {"forge.py::big": 25,
                   "forge_lang/x.py::small": 11},
                  indent=1, sort_keys=True) + "\n",
              f"rc={r.returncode} out={r.stdout!r} "
              f"baseline={baseline_text!r}")
        r = run_ratchet([])
        check("complexity_ratchet PASS exact",
              r.returncode == 0 and r.stdout == (
                  "PASS: complexity ratchet (2 functions over "
                  "threshold, 2 baselined, 0 shrunk/gone, "
                  "no growth, no new function over 20)\n"),
              f"rc={r.returncode} out={r.stdout!r}")
        r = run_ratchet([], ruff_env="", path_env="/nonexistent")
        check("complexity_ratchet ruff missing exit 2",
              r.returncode == 2 and r.stdout == (
                  "complexity ratchet: ruff not found "
                  "(pip install ruff, or set "
                  "RUFF=/path/to/ruff)\n"),
              f"rc={r.returncode} out={r.stdout!r}")


        # gen_specs / check_stdlib: synthetic stdlib.
        # Exact counts, clause rendering, inferred
        # levels, unknown for a non-standalone module,
        # drift messages, and check counts/failure shape
        # (the full-tree byte parity is pinned by
        # tests/test_specs_v1.py and CI's
        # gen_specs --check + check_stdlib step).
        syn = os.path.join(td, "synthetic")
        os.makedirs(syn)
        with open(os.path.join(syn, "synth.fg"), "w",
                  encoding="utf-8") as f:
            f.write(
                "capabilities console;\n"
                "fn greet(name: str) -> void\n"
                "    effect never_panics\n"
                "{\n"
                "    println(\"hello\", name);\n"
                "}\n"
                "fn at<T>(xs: [T], i: int) -> T\n"
                "    requires i >= 0 && i < len(xs)\n"
                "    effect total\n"
                "    capabilities partial\n"
                "{\n"
                "    return xs[i];\n"
                "}\n"
                "struct Box {\n"
                "    v: int;\n"
                "    invariant v >= 0;\n"
                "}\n")
        with open(os.path.join(syn, "broken.fg"), "w",
                  encoding="utf-8") as f:
            f.write(
                "fn needs_import(x: int) -> int\n"
                "    requires x > 0\n"
                "{\n"
                "    return undefined_helper(x);\n"
                "}\n")
        r = run_tool("gen_specs",
                     ["--stdout", "--stdlib-dir", syn])
        check("gen_specs synthetic counts",
              r.returncode == 0
              and "3 contracted/declared function(s) in "
                  "2 module(s); 1 invariant struct(s)."
                  in r.stdout,
              f"rc={r.returncode} {r.stderr[:200]}")
        check("gen_specs synthetic clauses/levels",
              "fn at<T>(xs: [T], i: int) -> T" in r.stdout
              and "requires i >= 0 && i < len(xs)"
                  in r.stdout
              and "capabilities partial" in r.stdout
              and "Declared capabilities: `console` "
                  "(file default)" in r.stdout
              and "Inferred effect: `never_panics`"
                  in r.stdout
              and "Inferred effect: `total`" in r.stdout
              and "Inferred effect: unknown" in r.stdout
              and "invariant v >= 0;" in r.stdout,
              r.stdout[-600:])
        syn_specs = os.path.join(td, "specs", "stdlib.md")
        r = run_tool("gen_specs",
                     ["--stdlib-dir", syn,
                      "--specs-path", syn_specs])
        check("gen_specs write mode exact message",
              r.returncode == 0
              and r.stdout == f"wrote {syn_specs} "
                  "(3 function entries, "
                  "1 invariant structs)\n",
              f"rc={r.returncode} out={r.stdout!r}")
        r = run_tool("gen_specs",
                     ["--check", "--stdlib-dir", syn,
                      "--specs-path", syn_specs])
        check("gen_specs --check up to date exact",
              r.returncode == 0
              and r.stdout == "specs up to date\n",
              f"rc={r.returncode} out={r.stdout!r}")
        with open(syn_specs, encoding="utf-8") as f:
            syn_text = f.read()
        with open(syn_specs, "w", encoding="utf-8") as f:
            f.write(syn_text.replace("requires i >= 0",
                                     "requires i > 0", 1))
        r = run_tool("gen_specs",
                     ["--check", "--stdlib-dir", syn,
                      "--specs-path", syn_specs])
        check("gen_specs --check drift exact shape",
              r.returncode == 1
              and "specs drift at line " in r.stdout
              and "committed:     requires i > 0"
                  in r.stdout
              and "generated:     requires i >= 0"
                  in r.stdout,
              f"rc={r.returncode} out={r.stdout!r}")
        r = run_tool("check_stdlib",
                     ["--stdlib-dir", syn])
        check("check_stdlib synthetic count/failure",
              r.returncode == 1
              and r.stdout.startswith(
                  "stdlib check: 1/2 passed\n"
                  "  FAIL broken.fg: "),
              f"rc={r.returncode} out={r.stdout!r}")
        good = os.path.join(td, "good")
        os.makedirs(good)
        with open(os.path.join(good, "a.fg"), "w",
                  encoding="utf-8") as f:
            f.write("fn a() -> int { return 1; }\n")
        with open(os.path.join(good, "b.fg"), "w",
                  encoding="utf-8") as f:
            f.write("fn main() -> int { return 0; }\n")
        r = run_tool("check_stdlib",
                     ["--stdlib-dir", good])
        check("check_stdlib synthetic all-pass exact",
              r.returncode == 0
              and r.stdout == "stdlib check: 2/2 passed\n",
              f"rc={r.returncode} out={r.stdout!r}")

        # bootstrap_check / bench_compile /
        # simulate_cu: exact help text (argparse
        # output pinned), simulate_cu exact run and
        # error shapes, bench_compile machine/table/
        # JSON shape on a one-cell run (timings and
        # load vary, so shape not bytes), and exact
        # missing-program failure. The full bootstrap
        # corpus comparison is CI's own step
        # (tools/bootstrap_check.py); here its help
        # and usage-error shapes are pinned.
        r = run_tool("bootstrap_check", ["--help"])
        check("bootstrap_check help exact",
              r.returncode == 0 and r.stdout == (
                  "usage: bootstrap_check.py [-h] "
                  "[--rebuild] [--keep-c KEEP_C]\n\n"
                  "Bootstrap parity check\n\noptions:\n"
                  "  -h, --help       show this help "
                  "message and exit\n"
                  "  --rebuild        rebuild the "
                  "hosted binary first (release step)\n"
                  "  --keep-c KEEP_C  keep emitted C "
                  "files in DIR for inspection\n"),
              f"rc={r.returncode} out={r.stdout!r}")
        r = run_tool("bootstrap_check", ["--bogus"])
        check("bootstrap_check usage exit 2",
              r.returncode == 2
              and "unrecognized arguments: --bogus"
                  in r.stderr,
              f"rc={r.returncode} err={r.stderr!r}")
        cu = os.path.join(td, "fixture.cu")
        with open(cu, "w", encoding="utf-8") as f:
            f.write(
                "#include <cuda_runtime.h>\n"
                "#include <stdio.h>\n"
                "__global__ void add_kernel(float* x, "
                "float v) { int i = threadIdx.x + "
                "blockIdx.x * blockDim.x; "
                "x[i] = x[i] + v; }\n"
                "int main() { float x[4] = "
                "{1.0f, 2.0f, 3.0f, 4.0f}; "
                "float* d = x; "
                "add_kernel<<<2, 2>>>(d, 10.0f); "
                "printf(\"%g %g %g %g\\n\", x[0], "
                "x[1], x[2], x[3]); return 0; }\n")
        r = run_tool("simulate_cu", [cu])
        check("simulate_cu exact output",
              r.returncode == 0
              and r.stdout == "11 12 13 14\n"
              and r.stderr == "",
              f"rc={r.returncode} out={r.stdout!r} "
              f"err={r.stderr[:200]!r}")
        bad_cu = os.path.join(td, "bad.cu")
        with open(bad_cu, "w", encoding="utf-8") as f:
            f.write("#include <stdio.h>\n"
                    "int main() { return 0; }\n")
        r = run_tool("simulate_cu", [bad_cu])
        check("simulate_cu missing include rejected",
              r.returncode == 1 and r.stderr == (
                  f"ValueError: {bad_cu} does not "
                  "include <cuda_runtime.h>\n"),
              f"rc={r.returncode} err={r.stderr!r}")
        r = run_tool("simulate_cu", [])
        check("simulate_cu usage exit 2",
              r.returncode == 2
              and "arguments are required: cu"
                  in r.stderr,
              f"rc={r.returncode} err={r.stderr!r}")
        r = run_tool("bench_compile",
                     ["--programs", "nope.fg"])
        check("bench_compile missing program exact",
              r.returncode == 1
              and r.stderr == "missing program: "
                  "nope.fg\n",
              f"rc={r.returncode} err={r.stderr!r}")
        bench_json = os.path.join(td, "bench.json")
        r = run_tool("bench_compile",
                     ["--reps", "1", "--programs",
                      "examples/hello2.fg", "--modes",
                      "check", "--compilers", "hosted",
                      "--json", bench_json])
        bench_doc = {}
        if os.path.isfile(bench_json):
            with open(bench_json, encoding="utf-8") as f:
                bench_doc = json.load(f)
        check("bench_compile one-cell shape",
              r.returncode == 0
              and r.stdout.startswith("machine: {")
              and "\ncells: 2  reps: 1  total timed "
                  "runs: 2\n" in r.stdout
              and "| examples/hello2.fg | hosted | "
                  "check | cold |" in r.stdout
              and "| examples/hello2.fg | hosted | "
                  "check | warm |" in r.stdout
              and list(bench_doc.get("machine", {}))
                  == ["platform", "python", "nproc",
                      "mem_total_kb", "loadavg", "cc"]
              and bench_doc.get("reps") == 1
              and [row["cache"]
                   for row in bench_doc.get("rows", [])]
                  == ["cold", "warm"]
              and all(row["n"] == 1
                      and row["median_s"]
                          == row["samples_s"][0]
                      for row in bench_doc["rows"])
              and bench_doc.get("failures") == [],
              f"rc={r.returncode} out={r.stdout!r} "
              f"doc={bench_doc!r}")

        # fuzz: exact help text (argparse output
        # pinned), seeded generation + classification
        # smoke, determinism of the seed sequence,
        # compare-hosted differential, and the
        # timeout failure shape. The PRNG is a seeded
        # xorshift, not Python's Mersenne Twister, so
        # the seed-to-program sequence differs from
        # the Python original's while the generator
        # structure, option weights, literal pools,
        # and coverage shapes are preserved; exact
        # historical seed programs are not pinned.
        r = run_tool("fuzz", ["--help"])
        check("fuzz help exact",
              r.returncode == 0 and r.stdout == (
                  "usage: fuzz.py [-h] [--seeds SEEDS] "
                  "[--start START] "
                  "[--timeout TIMEOUT]\n"
                  "               [--save-corpus "
                  "SAVE_CORPUS] [--keep-programs "
                  "KEEP_PROGRAMS]\n"
                  "               [--compare-hosted]\n"
                  "\nQasida fuzzer\n\noptions:\n"
                  "  -h, --help            show this "
                  "help message and exit\n"
                  "  --seeds SEEDS\n"
                  "  --start START\n"
                  "  --timeout TIMEOUT\n"
                  "  --save-corpus SAVE_CORPUS\n"
                  "                        also copy "
                  "failing programs here\n"
                  "  --keep-programs KEEP_PROGRAMS\n"
                  "                        keep every "
                  "generated program here\n"
                  "  --compare-hosted      also "
                  "compare hosted vs Python run "
                  "output (differential\n"
                  "                        oracle; "
                  "Python is the reference)\n"),
              f"rc={r.returncode} out={r.stdout!r}")
        r = run_tool("fuzz", ["--bogus"])
        check("fuzz usage exit 2",
              r.returncode == 2
              and "unrecognized arguments: --bogus"
                  in r.stderr,
              f"rc={r.returncode} err={r.stderr!r}")
        keep1 = os.path.join(td, "fuzz_keep1")
        r = run_tool("fuzz", ["--seeds", "2",
                              "--start", "0",
                              "--keep-programs", keep1])
        kept = []
        for seed in (0, 1):
            path = os.path.join(keep1,
                                f"fuzz_{seed}.fg")
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as f:
                    kept.append(f.read())
        check("fuzz smoke exact summary",
              r.returncode == 0
              and r.stdout == ("seeds: 2 (start 0)\n"
                               "  OK: 2\n"
                               "no failures\n")
              and len(kept) == 2
              and all("fn main() -> int {" in prog
                      and 'println("fuzz done");'
                      in prog for prog in kept)
              and kept[0] != kept[1],
              f"rc={r.returncode} out={r.stdout!r} "
              f"err={r.stderr[:200]!r}")
        keep2 = os.path.join(td, "fuzz_keep2")
        r = run_tool("fuzz", ["--seeds", "2",
                              "--start", "0",
                              "--keep-programs", keep2])
        kept2 = []
        for seed in (0, 1):
            path = os.path.join(keep2,
                                f"fuzz_{seed}.fg")
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as f:
                    kept2.append(f.read())
        check("fuzz seed sequence deterministic",
              r.returncode == 0 and kept2 == kept,
              f"rc={r.returncode} out={r.stdout!r}")
        r = run_tool("fuzz", ["--seeds", "1",
                              "--start", "0",
                              "--compare-hosted"])
        check("fuzz compare-hosted smoke",
              r.returncode == 0
              and r.stdout == ("seeds: 1 (start 0)\n"
                               "  OK: 1\n"
                               "no failures\n"),
              f"rc={r.returncode} out={r.stdout!r} "
              f"err={r.stderr[:200]!r}")
        corpus = os.path.join(td, "fuzz_corpus")
        r = run_tool("fuzz", ["--seeds", "1",
                              "--start", "0",
                              "--timeout", "0",
                              "--save-corpus", corpus])
        check("fuzz timeout crash shape + corpus",
              r.returncode == 1
              and r.stdout.startswith(
                  "seeds: 1 (start 0)\n  CRASH: 1\n"
                  "failures: 1 (showing first 10)\n"
                  "  seed 0 CRASH: "
                  + os.path.join(corpus,
                                 "fuzz_0.fg") + "\n"
                  "    check phase: timed out "
                  "after 0s\n")
              and os.path.isfile(os.path.join(
                  corpus, "fuzz_0.fg")),
              f"rc={r.returncode} out={r.stdout!r} "
              f"err={r.stderr[:200]!r}")


        # interop: exact usage doc, shim generation
        # bytes (sha256 captured from the Python
        # original for these signatures), manglers,
        # and the ABI manifest/checker.
        r = run_tool("interop", [])
        check("interop usage exact bytes",
              r.returncode == 2
              and hashlib.sha256(
                  r.stdout.encode()).hexdigest()
              == ("4c402bfad47e0aa9d7ea52ab1dac64b2a4"
                  "beacbf77cd73a8221d54a7e249a539"),
              f"rc={r.returncode} out={r.stdout[:120]!r}")
        idir = os.path.join(td, "interop")
        os.makedirs(idir)
        gen_cases = [
            ["gen", "cpp", idir + "/cpp", "demo", "Calc",
             "add=calc_add(a:int,b:int)->int",
             "scale=calc_scale(x:float)->float",
             "reset=calc_reset()->void",
             "label=calc_label(s:str,flag:bool)->str"],
            ["gen", "python", idir + "/py"],
            ["gen", "dlopen", idir + "/dl"],
            ["gen", "callbacks", idir + "/cb",
             "my_cb=1", "zero_cb=0", "pair_cb=2"],
            ["gen", "floatbits", idir + "/fb"],
            ["gen", "napi", idir + "/node", "qasida_demo",
             "add=napi_add_impl(a:int,b:int)->int",
             "half=napi_half_impl(x:float)->float",
             "zero=napi_zero_impl()->int"],
            ["gen", "jni", idir + "/jni", "dev.qasida",
             "Native",
             "add=jni_add_impl(a:int,b:int)->int",
             "greet=jni_greet_impl(name:str)->int",
             "noop=jni_noop_impl()->void",
             "ratio=jni_ratio_impl(x:float)->float"],
            ["gen", "jni-stub", idir + "/jni"],
            ["gen", "go", idir + "/go",
             "go_add(a:int,b:int)->int",
             "go_noop()->void", "go_name(s:str)->str",
             "go_half(x:float)->float"],
            ["gen", "safewrap", idir + "/safe",
             ("bounded_copy=raw_copy(dst:str,src:str,"
             "cap:int)->int"),
             "checked_int=raw_twice(x:int)->int",
             "checked_int=plain(s:str)->float"],
            ["gen", "win32", idir + "/win32"],
            ["gen", "objc", idir + "/objc", "QasidaDemo",
             "answer=objc_answer()->int",
             "doubleIt=objc_double(x:int)->int",
             "greet=objc_greet(name:str)->str"],
        ]
        gen_ok = True
        gen_detail = ""
        for args in gen_cases:
            r = run_tool("interop", args)
            if r.returncode != 0:
                gen_ok = False
                gen_detail = f"{args} {r.stderr[:200]!r}"
        check("interop gen all kinds exit 0", gen_ok,
              gen_detail)
        shim_sha = {
            "cpp/shim.h": ("9825cc64fd89242011b51ed066513f2a"
                "39a0f1fe68ffc418f8efb684df3bec11"),
            "cpp/shim.cpp": ("7338fd8fdf92270504e35f863a93c4be"
                "2112ea9a762a681e319733dbc0432048"),
            "py/pybridge.c": ("a754c5b2aa643b45a1f0a7e554ebc8b5"
                "e47a9c6ae360b2a6d7d2f36e044e37db"),
            "dl/dlbridge.c": ("6d36997787f3f744e2d4da78be879c58"
                "d1c2ae5d42747357fb88bbe98b37e2b4"),
            "cb/callbacks.c": ("a5b0964e3bb1c625b8c13f016224fb9f"
                "19bbadc57e81f24703cfe3f3f9675813"),
            "fb/floatbits.c": ("f23c9c3cf6dcd4a75ab0935f5922d843"
                "33fefcb0c88f8ceb5a7be60c25aa0f47"),
            "node/addon.c": ("8c7a17a690c48858038f58d15db027d5"
                "29b570caa0d25ca2cf793cbcf35dbdf7"),
            "jni/jni.h": ("cdc30149025ebf0ecb089fae40e8d71e"
                "b57221cba73d85ab7b58943de48003d3"),
            "jni/jni_shim.c": ("620844823d67f6d01828cd2cc4475d4c"
                "885b13d66be31ea92eac9ded65986410"),
            "jni/dev/qasida/Native.java": ("c5907592633cada48b8b64c48305b2c6"
                "29808e6404b41e563f13b0b92dfbdd6d"),
            "go/gowrap.go": ("1817396cd1445aeb64909461cd84ce14"
                "8f1d64c55ba40926d440d85cb361560c"),
            "go/gowrap.fg": ("bd4e977e9af97adca22b1de6831561b1"
                "1a30b86499c1e5117faab90161843d82"),
            "go/BUILD.txt": ("6c9177be26197a55ff4649d1032a38d7"
                "fd99cb258adc85273100dff4f10666a8"),
            "safe/safewrap.fg": ("e102258646b6e2247e30dfcb332cec4b"
                "fcdf46d177db9ffb88dd71418a7bad50"),
            "win32/win32.fg": ("5ef5b034e80bfce40dbaecc80e3028b6"
                "d291ce84b1f1392e8cf77355ce811227"),
            "win32/win32_shim.c": ("9f9a7b78348e7c0a033f1ac43d47e61d"
                "5c743e961a73ce5a7563225bd9cf37ec"),
            "objc/objc_shim.m": ("c2486f46a797b12a6ff015d4d240336a"
                "6d3d2446ebfb0eac5334462af35ec32d"),
            "objc/objc.fg": ("8a9f0c6c5fc2ce7dadcbf582e4af1021"
                "25570ded8a605a8eca00c8c7e0bc7947"),
        }
        bad_shims = []
        for rel, want in shim_sha.items():
            with open(os.path.join(idir, rel), "rb") as f:
                got = hashlib.sha256(f.read()).hexdigest()
            if got != want:
                bad_shims.append(rel)
        check("interop shim bytes exact", not bad_shims,
              repr(bad_shims))
        r = run_tool("interop", ["mangle", "demo",
                                 "Calc", "add",
                                 "int", "int"])
        check("interop mangle exact",
              r.returncode == 0
              and r.stdout == "_ZN4demo4Calc3addEii\n",
              f"rc={r.returncode} out={r.stdout!r}")
        r = run_tool("interop",
                     ["gen", "napi", idir + "/bad", "mod",
                      "f=impl(s:str)->int"])
        check("interop napi unsupported type",
              r.returncode == 1
              and r.stderr == ("interop: napi: "
                               "unsupported type "
                               "'str'\n"),
              f"rc={r.returncode} err={r.stderr!r}")
        for ver, body in (("v1", ("int alpha(int x) "
                           "{ return x; }\n"
                           "int beta(int x) "
                           "{ return x + 1; }\n")),
                          ("v2", ("int alpha(int x) "
                           "{ return x; }\n"
                           "int gamma2(int x) "
                           "{ return x + 2; }\n"))):
            src = os.path.join(idir, ver + ".c")
            with open(src, "w", encoding="utf-8") as f:
                f.write(body)
            subprocess.run(
                ["gcc", "-shared", "-fPIC", src, "-o",
                 os.path.join(idir,
                              f"libdemo_{ver}.so")],
                check=True, capture_output=True)
        r = run_tool("interop",
                     ["abi-manifest",
                      os.path.join(idir, "libdemo_v1.so"),
                      "demo", "1.0"])
        manifest_text = (
            '{\n  "name": "demo",\n'
            '  "version": "1.0",\n'
            '  "symbols": [\n    "alpha",\n'
            '    "beta"\n  ]\n}\n')
        check("interop abi-manifest exact",
              r.returncode == 0
              and r.stdout == manifest_text,
              f"rc={r.returncode} out={r.stdout!r}")
        mpath = os.path.join(idir, "manifest.json")
        with open(mpath, "w", encoding="utf-8") as f:
            f.write(manifest_text)
        r = run_tool("interop",
                     ["abi-check", mpath,
                      os.path.join(idir, "libdemo_v2.so")])
        check("interop abi-check break exact",
              r.returncode == 1
              and r.stdout == (
                  '{\n  "removed": [\n    "beta"\n'
                  '  ],\n  "added": [\n'
                  '    "gamma2"\n  ],\n'
                  '  "version": "1.0"\n}\n'),
              f"rc={r.returncode} out={r.stdout!r}")


        # monomorph_dump: exact report and usage.
        r = run_tool("monomorph_dump", [os.path.join(
            REPO, "examples", "generics_demo.fg")])
        check("monomorph_dump exact report",
              r.returncode == 0 and r.stdout == (
                  "template fn identity<T> -> 2 "
                  "instantiation(s)\n"
                  "  identity_int(x: int) -> int\n"
                  "  identity_str(x: str) -> str\n"
                  "template fn first<T> -> 1 "
                  "instantiation(s)\n"
                  "  first_float(xs: [float]) -> float\n"
                  "template struct Pair<T, U> -> 1 "
                  "instantiation(s)\n"
                  "  struct Pair_int_str { first: int, "
                  "second: str }\n"
                  "total instantiations: 4\n"),
              f"rc={r.returncode} out={r.stdout!r} "
              f"err={r.stderr[:200]}")
        r = run_tool("monomorph_dump", [])
        check("monomorph_dump usage exit 2",
              r.returncode == 2 and r.stdout == (
                  "Monomorphization dump (Top-500 #407).\n"
                  "\n"
                  "Qasida generics are monomorphized: the "
                  "checker appends one\n"
                  "concrete function/struct per "
                  "instantiation (identity_int,\n"
                  "identity_str, Pair_int_str, ...) and "
                  "codegen emits each as an\n"
                  "ordinary specialized definition \u2014 "
                  "no boxing, no dictionary\n"
                  "passing, no runtime type dispatch. "
                  "This tool proves it for a\n"
                  "program: it checks the program and "
                  "lists every generic template\n"
                  "with the concrete instantiations the "
                  "checker produced.\n"
                  "\n"
                  "Usage: python3 tools/monomorph_dump.py "
                  "<program.fg>\n\n"),
              f"rc={r.returncode} out={r.stdout[:120]!r}")
        mono_prog = os.path.join(td, "mono.fg")
        with open(mono_prog, "w", encoding="utf-8") as f:
            f.write("fn sink<T>(x: T) { println(x); }\n"
                    "fn wrap<T>(b: [T]) -> [T] "
                    "{ return b; }\n"
                    "fn main() { sink(1); "
                    "println(wrap([\"t\"])); }\n")
        r = run_tool("monomorph_dump", [mono_prog])
        check("monomorph_dump void and array types",
              r.returncode == 0 and r.stdout == (
                  "template fn sink<T> -> 1 "
                  "instantiation(s)\n"
                  "  sink_int(x: int) -> void\n"
                  "template fn wrap<T> -> 1 "
                  "instantiation(s)\n"
                  "  wrap_str(b: [str]) -> [str]\n"
                  "total instantiations: 2\n"),
              f"rc={r.returncode} out={r.stdout!r}")

        # constfold_dump: exact counts and usage,
        # including the original walk quirks
        # (struct-literal fields and match arms are
        # not folded) and the no-fold overflow /
        # div-by-zero / shift / non-finite rules.
        r = run_tool("constfold_dump", [os.path.join(
            REPO, "examples", "constfold_demo.fg")])
        check("constfold_dump demo count",
              r.returncode == 0
              and r.stdout == "folded: 8\n",
              f"rc={r.returncode} out={r.stdout!r}")
        r = run_tool("constfold_dump", [])
        check("constfold_dump usage exit 2",
              r.returncode == 2 and r.stdout == (
                  "Constant-folding dump (Top-500 "
                  "#410).\n\n"
                  "Checks a program, runs "
                  "forge_lang.constfold.fold_constants, "
                  "and\n"
                  "reports how many constant expressions "
                  "were evaluated at compile\n"
                  "time. With QASIDA_CONST_FOLD=1 the "
                  "same pass runs inside\n"
                  "compile_file before codegen.\n\n"
                  "Usage: python3 "
                  "tools/constfold_dump.py "
                  "<program.fg>\n\n"),
              f"rc={r.returncode} out={r.stdout[:120]!r}")
        fold_prog = os.path.join(td, "fold.fg")
        with open(fold_prog, "w", encoding="utf-8") as f:
            f.write(
                "struct P { x: int; y: int; }\n"
                "fn main() {\n"
                "    let xs: [int] = [1 + 2, 3 * 4];\n"
                "    let p: P = P { x: 5 - 2, "
                "y: 6 / 2 };\n"
                "    match xs[0] {\n"
                "        3 => { println(4 + 5); }\n"
                "        _ => { println(6 + 7); }\n"
                "    }\n"
                "    let a: int = "
                "9223372036854775807 + 1;\n"
                "    let b: int = 10 / 0;\n"
                "    let c: bool = false && "
                "(1 + 2 == 3);\n"
                "    println(xs, p.x, a, b, c);\n"
                "}\n")
        r = run_tool("constfold_dump", [fold_prog])
        check("constfold_dump quirks and no-fold rules",
              r.returncode == 0
              and r.stdout == "folded: 5\n",
              f"rc={r.returncode} out={r.stdout!r} "
              f"err={r.stderr[:200]}")

        # dist_train_demo: exact loss/params lines at
        # several round counts (bit-exact float
        # transport), and the invalid-rounds error.
        for rounds, want, want_rc in (
                ("0", ("workers=2 rounds=0 loss 179.5000 "
                 "-> 179.500000 params w=0.0000 "
                 "b=0.0000\nFAILED\n"), 1),
                ("1", ("workers=2 rounds=1 loss 179.5000 "
                 "-> 121.052500 params w=5.6000 "
                 "b=1.1500\nFAILED\n"), 1),
                ("10", ("workers=2 rounds=10 loss 179.5000 "
                 "-> 3.512039 params w=2.6279 "
                 "b=0.6333\nFAILED\n"), 1),
                (None, ("workers=2 rounds=200 loss "
                 "179.5000 -> 0.000000 params w=3.0002 "
                 "b=0.9989\nALL PASS\n"), 0)):
            args = [] if rounds is None else [
                "--rounds", rounds]
            r = run_tool("dist_train_demo", args)
            check(f"dist_train_demo rounds={rounds} exact",
                  r.returncode == want_rc
                  and r.stdout == want,
                  f"rc={r.returncode} out={r.stdout!r} "
                  f"err={r.stderr[:200]}")
        r = run_tool("dist_train_demo",
                     ["--rounds", "many"])
        check("dist_train_demo invalid rounds",
              r.returncode == 1 and r.stdout == ""
              and r.stderr == (
                  "dist_train_demo: invalid --rounds "
                  "value: many\n"),
              f"rc={r.returncode} err={r.stderr!r}")

        # forge_py: generated module byte-identical to
        # the pre-migration file (sha256), script
        # no-op, and the import surface against built
        # shared libraries.
        gen_out = os.path.join(td, "forge_py_gen.py")
        r = run_tool("forge_py", ["gen", gen_out])
        with open(gen_out, "rb") as f:
            gen_sha = hashlib.sha256(f.read()).hexdigest()
        check("forge_py generated module exact",
              r.returncode == 0 and r.stdout == ""
              and gen_sha == (
                  "96fbd93ab5f931d5751a409ad639ae8f"
                  "9c2c0ec5367e570ddcb6137b6d5b2837"),
              f"rc={r.returncode} sha={gen_sha}")
        r = run_tool("forge_py", [])
        check("forge_py script no-op",
              r.returncode == 0 and r.stdout == ""
              and r.stderr == "",
              f"rc={r.returncode} out={r.stdout!r}")
        lib1 = os.path.join(td, "libforge.so")
        lib2 = os.path.join(td, "libforge2.so")
        for src_name, out_path in (
                ("lib.fg", lib1), ("lib2.fg", lib2)):
            subprocess.run(
                [sys.executable,
                 os.path.join(REPO, "forge.py"), "build",
                 "--shared",
                 os.path.join(REPO, "examples",
                              "py_interop", src_name),
                 "-o", out_path],
                cwd=REPO, capture_output=True, text=True,
                check=True)
        import ctypes as _ctypes

        from tools.forge_py import ForgeLib
        flib = ForgeLib(lib1)
        flib2 = ForgeLib(lib2)

        class _Point(_ctypes.Structure):
            _fields_ = [("x", _ctypes.c_longlong),
                        ("y", _ctypes.c_longlong)]

        check("forge_py import surface calls",
              flib.call_int("add", 40, 2) == 42
              and flib.call_bool("is_even", 4) is True
              and flib.call_bool("is_even", 5) is False
              and flib2.call_int_array(
                  "sum_arr", [1, 2, 3]) == 6
              and flib2.call_int_array_out(
                  "double_arr", [1, 2, 3]) == [2, 4, 6]
              and flib2.call_struct(
                  "point_sum", _Point, _Point(3, 4)) == 7)
        try:
            ForgeLib(os.path.join(td, "missing.so"))
            missing_raised = False
        except FileNotFoundError:
            missing_raised = True
        check("forge_py missing library raises",
              missing_raised)

        # Qasida-side parity program.
        bin_dir = os.path.join(td, "bin")
        os.makedirs(bin_dir)
        for name in TOOLS[:-1]:
            os.symlink(cached_binary(name),
                       os.path.join(bin_dir, name))
        proc = subprocess.run(
            [sys.executable, os.path.join(REPO, "forge.py"),
             "run", os.path.join(REPO, "tests",
                                 "tools_parity.fg"),
             "--", bin_dir, td, REPO, sys.executable],
            cwd=REPO, capture_output=True, text=True,
            check=False)
        check("tools_parity.fg passes",
              proc.returncode == 0
              and "tools_parity: all passed" in proc.stdout,
              proc.stdout[-800:] + proc.stderr[-400:])

    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
