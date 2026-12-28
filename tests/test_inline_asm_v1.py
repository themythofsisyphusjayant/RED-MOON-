#!/usr/bin/env python3
"""Top-500 #81: inline assembly blocks (all-A: builtin-statement form,
string-literal only, freestanding-only).

- Native: asm("nop") emits `__asm__ volatile ("nop" ::: "memory")`
  (the syscall-wrapper pattern, with a "memory" clobber so the
  compiler cannot move memory accesses across it — a fence must
  order) and the built freestanding binary runs and exits 42.
  A multi-line literal emits one C-escaped line ("nop\\nnop").
- big32: asm("fence") / asm("fence.i") / asm("wfi") /
  asm("sfence.vma") emit raw lines in the .s, assemble (the
  big32 assembler gained the four encodings for this slice:
  fence 0x0FF0000F, fence.i 0x0000100F, wfi 0x10500073,
  sfence.vma 0x12000073), and the model run executes past them
  (the model treats them as NOPs — no caches, single hart) to
  poke "OK" to UART. The .hex words pin the encodings exactly.
- Rejections (both compilers unless noted): hosted programs
  reject asm ("freestanding-only"); a non-literal argument is
  rejected ("takes exactly one string literal"); asm as a value
  is rejected ("can only be used as a statement"); asm inside a
  generic function body is checked at instantiation in Python
  (rejected hosted, accepted freestanding). The HOSTED checker
  itself never re-checks generic template bodies at all
  (PRE-EXISTING gap, probe-verified: println inside a generic fn
  is accepted by hosted `check --freestanding` while Python
  rejects it) — but hosted `check` still rejects generic-asm,
  because the hosted check command runs the FULL pipeline
  (check + infer + codegen, and caches the C), so the CODEGEN
  freestanding guard fires there too, with the same named error
  (location-less, since it comes from codegen's fail(), not the
  checker's fail_at()). The test pins both layers exactly as
  they behave; fixing the generic-body re-check is a follow-up
  slice, not #81.
- WASM: a hosted wasm build hits the checker gate; a freestanding
  wasm build is refused by the CLI ("freestanding is not
  supported for wasm"); the WASM codegen branch itself is pinned
  by a direct API probe (the CLI refuses wasm+freestanding
  before codegen, so the branch is defense-in-depth).
- fmt: --check passes and a rewrite is idempotent on asm code.

big32 runs under the Python compiler only (emit-big32 and
build --target big32 are deferred to Python); the checker/native
parts run under BOTH compilers. QASIDA_COMPILER is scrubbed in
run() so a "hosted" run really uses the hosted driver.

Exits 0 only if every check passes. Prints one PASS/FAIL line
per check.
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]
MODEL_DIR = os.environ.get(
    "BIG32_TOOLS_DIR",
    os.path.join(os.path.dirname(ROOT), "big32", "tools"))
MODEL = os.path.join(MODEL_DIR, "model.py")

FAILURES = []

NOP_PROG = """fn main() -> int {
    asm("nop");
    return 42;
}
"""

MULTI_PROG = """fn main() -> int {
    asm("nop\\nnop");
    return 42;
}
"""

FENCE_PROG = """fn main() {
    asm("fence");
    asm("fence.i");
    asm("wfi");
    asm("sfence.vma");
    poke32(268435456, 79);
    poke32(268435456, 75);
}
"""

GEN_PROG = """fn id<T>(x: T) -> T {
    asm("nop");
    return x;
}

fn main() -> int {
    let y = id(5);
    return y;
}
"""


def run(args, cwd, timeout=120):
    env = dict(os.environ)
    env.pop("QASIDA_COMPILER", None)
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=env, timeout=timeout, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        FAILURES.append(name)
    return ok


def write_prog(d, prog, name="prog.fg"):
    path = os.path.join(d, name)
    with open(path, "w") as f:
        f.write(prog)
    return path


def main():
    td = tempfile.mkdtemp(prefix="asm81-")

    print("native passthrough (both compilers)")
    path = write_prog(td, NOP_PROG, "nop.fg")
    emits = {}
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["emit", path, "--freestanding"], ROOT)
        ok = (r.returncode == 0
              and '__asm__ volatile ("nop" ::: "memory");' in r.stdout)
        check(f"native emit has __asm__ volatile ({mode})", ok,
              f"rc={r.returncode} err={r.stderr.strip()[:100]!r}")
        emits[mode] = r.stdout if r.returncode == 0 else ""
        out = os.path.join(td, f"nop_{mode}")
        r = run(FORGE + prefix + ["build", path, "--freestanding",
                                   "-o", out], ROOT)
        ok = r.returncode == 0
        rc = None
        if ok:
            rr = run([out], td, timeout=30)
            rc = rr.returncode
            ok = rc == 42
        check(f"native freestanding build+run exits 42 ({mode})", ok,
              f"build_rc={r.returncode} run_rc={rc} "
              f"err={r.stderr.strip()[:100]!r}")
    check("native emit byte-identical hosted vs python",
          emits["hosted"] and emits["hosted"] == emits["python"])

    print("multi-line literal (both compilers)")
    path = write_prog(td, MULTI_PROG, "multi.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["emit", path, "--freestanding"], ROOT)
        check(f"multi-line asm escapes to one C string ({mode})",
              r.returncode == 0
              and '__asm__ volatile ("nop\\nnop" ::: "memory");' in r.stdout,
              f"rc={r.returncode} err={r.stderr.strip()[:100]!r}")

    print("big32 fence (python only)")
    path = write_prog(td, FENCE_PROG, "fence.fg")
    out = os.path.join(td, "fence")
    r = run(FORGE + ["--python", "build", path, "--target", "big32",
                     "--freestanding", "-o", out], ROOT)
    spath = out + ".s"
    hexpath = out + ".hex"
    check("big32 freestanding builds", r.returncode == 0,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
    if r.returncode == 0 and os.path.exists(spath):
        with open(spath, encoding="utf-8") as sf:
            s = sf.read()
        for ins in ("fence", "fence.i", "wfi", "sfence.vma"):
            check(f".s contains '{ins}'", f"    {ins}\n" in s)
    if r.returncode == 0 and os.path.exists(hexpath):
        with open(hexpath, encoding="utf-8") as hf:
            words = {w.strip().lower() for w in hf if w.strip()}
        for ins, word in (("fence", "0ff0000f"), ("fence.i", "0000100f"),
                          ("wfi", "10500073"), ("sfence.vma", "12000073")):
            check(f".hex has {ins} encoding 0x{word}", word in words)
    if os.path.exists(MODEL) and r.returncode == 0 and os.path.exists(hexpath):
        sys.path.insert(0, MODEL_DIR)
        import model as big32_model
        res = big32_model.run(hexpath)
        uart = res["uart"].decode("utf-8", "replace")
        check("big32 model executes past fence* to UART OK",
              res["halted"] and uart == "OK",
              f"halted={res['halted']} steps={res['steps']} uart={uart!r}")
    else:
        print("  SKIP big32 model run (model.py not found)" if not os.path.exists(MODEL)
              else "  SKIP big32 model run (build failed)")

    print("hosted rejection (both compilers)")
    path = write_prog(td, NOP_PROG, "hosted.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", path], ROOT)
        check(f"hosted asm rejected ({mode})",
              r.returncode != 0
              and "asm() is a freestanding-only builtin" in r.stderr,
              f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")

    print("non-literal rejection (both compilers)")
    cases = [
        ("asm() no args",
         "fn main() {\n    asm();\n}\n"),
        ("asm() two args",
         "fn main() {\n    asm(\"nop\", \"nop\");\n}\n"),
        ("asm() int arg",
         "fn main() {\n    asm(1);\n}\n"),
        ("asm() str variable",
         "fn f(s: str) {\n    asm(s);\n}\n\nfn main() -> int {\n    f(\"nop\");\n    return 0;\n}\n"),
    ]
    for tag, prog in cases:
        path = write_prog(td, prog, "rej.fg")
        for mode, prefix in (("hosted", []), ("python", ["--python"])):
            r = run(FORGE + prefix + ["check", "--freestanding", path], ROOT)
            check(f"{tag} rejected ({mode})",
                  r.returncode != 0
                  and "asm() takes exactly one string literal" in r.stderr,
                  f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")

    print("asm as a value (both compilers)")
    path = write_prog(td,
                      "fn main() {\n    let x = asm(\"nop\");\n}\n", "val.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", "--freestanding", path], ROOT)
        check(f"asm as a value rejected ({mode})",
              r.returncode != 0
              and "'asm' can only be used as a statement" in r.stderr,
              f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")

    print("asm in a generic function body")
    path = write_prog(td, GEN_PROG, "gen.fg")
    # Python: the checker re-checks generic bodies at instantiation,
    # so the freestanding gate fires at check time.
    for mode, prefix in (("python", ["--python"]),):
        r = run(FORGE + prefix + ["check", path], ROOT)
        check(f"generic asm rejected at check ({mode})",
              r.returncode != 0
              and "asm() is a freestanding-only builtin" in r.stderr,
              f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
        r = run(FORGE + prefix + ["check", "--freestanding", path], ROOT)
        check(f"generic asm accepted freestanding ({mode})",
              r.returncode == 0,
              f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
    # Hosted: the checker never re-checks generic template bodies
    # (pre-existing gap — the same one that lets println through in
    # freestanding generic fns), but the hosted `check` command runs
    # the full pipeline (check + infer + codegen, and caches the C),
    # so the codegen freestanding guard fires there too — same named
    # error, location-less (codegen's fail(), not fail_at()).
    r = run(FORGE + ["check", path], ROOT)
    check("generic asm rejected at check (hosted, via codegen phase)",
          r.returncode != 0
          and "asm() is a freestanding-only builtin" in r.stderr,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
    r = run(FORGE + ["emit", path], ROOT)
    check("generic asm rejected at emit (hosted, codegen guard)",
          r.returncode != 0
          and "asm() is a freestanding-only builtin" in r.stderr,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
    r = run(FORGE + ["emit", path, "--freestanding"], ROOT)
    check("generic asm emits freestanding (hosted)",
          r.returncode == 0
          and '__asm__ volatile ("nop" ::: "memory");' in r.stdout,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")

    print("wasm rejection")
    path = write_prog(td, NOP_PROG, "wasm.fg")
    r = run(FORGE + ["--python", "build", path, "--target", "wasm",
                     "-o", os.path.join(td, "w")], ROOT)
    check("wasm hosted build hits the freestanding gate",
          r.returncode != 0
          and "asm() is a freestanding-only builtin" in r.stderr,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
    r = run(FORGE + ["--python", "build", path, "--target", "wasm",
                     "--freestanding", "-o", os.path.join(td, "w2")], ROOT)
    check("wasm freestanding build refused by the CLI",
          r.returncode != 0
          and "freestanding is not supported for wasm" in r.stderr,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
    probe = os.path.join(td, "wasm_probe.py")
    with open(probe, "w") as f:
        f.write(
            "import sys\n"
            f"sys.path.insert(0, {ROOT!r})\n"
            "from forge_lang.parser import parse\n"
            "from forge_lang.checker import check, make_target\n"
            "from forge_lang.infer import infer_types\n"
            "from forge_lang.codegen_wasm import generate_wasm\n"
            f"prog = parse(open({path!r}).read())\n"
            "check(prog, target=make_target('wasm'), freestanding=True)\n"
            "types = infer_types(prog)\n"
            "try:\n"
            "    generate_wasm(prog, types)\n"
            "    print('NO ERROR')\n"
            "except Exception as e:\n"
            "    print('ERROR: ' + str(e))\n")
    r = run([sys.executable, probe], ROOT)
    check("wasm codegen branch fires (direct API probe)",
          "ERROR: wasm: asm() needs inline assembly" in r.stdout,
          f"rc={r.returncode} out={r.stdout.strip()[:120]!r}")

    print("fmt")
    path = write_prog(td, FENCE_PROG, "fmt.fg")
    r = run(FORGE + ["fmt", "--check", path], ROOT)
    check("fmt --check passes on asm code", r.returncode == 0,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
    with open(path, encoding="utf-8") as pf:
        before = pf.read()
    r = run(FORGE + ["fmt", path], ROOT)
    with open(path, encoding="utf-8") as pf:
        after = pf.read()
    check("fmt rewrite is idempotent on asm code",
          r.returncode == 0 and before == after,
          f"rc={r.returncode}")

    print(f"\n{len(FAILURES)} failures" if FAILURES else "\nALL PASS")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
