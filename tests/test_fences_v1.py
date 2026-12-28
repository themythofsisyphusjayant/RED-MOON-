#!/usr/bin/env python3
"""Top-500 #83: memory barriers / fences (all-A: single fence(),
allowed everywhere, WASM documented no-op).

- Native: fence() emits `__atomic_thread_fence(__ATOMIC_SEQ_CST);`
  (a GCC builtin — no header, works freestanding too) and the built
  binary runs and exits 42, hosted and freestanding, both compilers.
  Emits are byte-identical hosted vs python.
- big32: fence() emits the plain `fence` instruction in the .s
  (0x0FF0000F — the encoding already exists in the big32 assembler
  from #81), and the model run executes past it to poke "OK" to
  UART (the model treats fence as a NOP — no caches, single hart).
- spawn: fence() inside a spawned thread compiles and runs (the
  hosted-thread case that motivates allowing fence() everywhere);
  a scope joins the workers, main exits 42. Only the exit code is
  asserted (println interleaving in threaded tests is the known
  flaky pattern).
- WASM: documented no-op — a wasm build succeeds, and a direct API
  probe pins that a program with fence() generates byte-identical
  wasm to the same program without it (fence emits nothing).
- Rejections (both compilers unless noted): fence(1) is rejected
  ("takes no arguments"); fence() as a value is rejected
  ("can only be used as a statement"). fence() in a generic fn
  body is accepted in both modes (no freestanding gate to leak —
  unlike asm(), there is nothing for the pre-existing generic-body
  re-check gap to hide).
- fmt: --check passes and a rewrite is idempotent on fence code.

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

HOSTED_PROG = """fn main() -> int {
    fence();
    let mut x = 0;
    x = x + 1;
    fence();
    return 40 + x + 1;
}
"""

FREESTANDING_PROG = """fn main() -> int {
    fence();
    return 42;
}
"""

FENCE_BIG32_PROG = """fn main() {
    fence();
    fence();
    poke32(268435456, 79);
    poke32(268435456, 75);
}
"""

SPAWN_PROG = """fn worker(n: int) {
    fence();
    println("worker done", n);
}

fn main() -> int {
    scope {
        spawn worker(1);
        spawn worker(2);
    }
    fence();
    return 42;
}
"""

GEN_PROG = """fn id<T>(x: T) -> T {
    fence();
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
    td = tempfile.mkdtemp(prefix="fence83-")

    print("native hosted (both compilers)")
    path = write_prog(td, HOSTED_PROG, "hosted.fg")
    emits = {}
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["emit", path], ROOT)
        ok = (r.returncode == 0
              and "__atomic_thread_fence(__ATOMIC_SEQ_CST);" in r.stdout)
        check(f"hosted emit has atomic fence ({mode})", ok,
              f"rc={r.returncode} err={r.stderr.strip()[:100]!r}")
        emits[mode] = r.stdout if r.returncode == 0 else ""
        out = os.path.join(td, f"hosted_{mode}")
        r = run(FORGE + prefix + ["build", path, "-o", out], ROOT)
        ok = r.returncode == 0
        rc = None
        if ok:
            rr = run([out], td, timeout=30)
            rc = rr.returncode
            ok = rc == 42
        check(f"hosted build+run exits 42 ({mode})", ok,
              f"build_rc={r.returncode} run_rc={rc} "
              f"err={r.stderr.strip()[:100]!r}")
    check("hosted emit byte-identical hosted vs python",
          emits["hosted"] and emits["hosted"] == emits["python"])

    print("native freestanding (both compilers)")
    path = write_prog(td, FREESTANDING_PROG, "free.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["emit", path, "--freestanding"], ROOT)
        check(f"freestanding emit has atomic fence ({mode})",
              r.returncode == 0
              and "__atomic_thread_fence(__ATOMIC_SEQ_CST);" in r.stdout,
              f"rc={r.returncode} err={r.stderr.strip()[:100]!r}")
        out = os.path.join(td, f"free_{mode}")
        r = run(FORGE + prefix + ["build", path, "--freestanding",
                                   "-o", out], ROOT)
        ok = r.returncode == 0
        rc = None
        if ok:
            rr = run([out], td, timeout=30)
            rc = rr.returncode
            ok = rc == 42
        check(f"freestanding build+run exits 42 ({mode})", ok,
              f"build_rc={r.returncode} run_rc={rc} "
              f"err={r.stderr.strip()[:100]!r}")

    print("big32 fence (python only)")
    path = write_prog(td, FENCE_BIG32_PROG, "fence32.fg")
    out = os.path.join(td, "fence32")
    r = run(FORGE + ["--python", "build", path, "--target", "big32",
                     "--freestanding", "-o", out], ROOT)
    spath = out + ".s"
    hexpath = out + ".hex"
    check("big32 freestanding builds", r.returncode == 0,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
    if r.returncode == 0 and os.path.exists(spath):
        with open(spath, encoding="utf-8") as sf:
            s = sf.read()
        fence_count = s.count("    fence\n")
        check(".s contains 'fence' twice", fence_count == 2,
              f"count={fence_count}")
    if r.returncode == 0 and os.path.exists(hexpath):
        with open(hexpath, encoding="utf-8") as hf:
            words = {w.strip().lower() for w in hf if w.strip()}
        check(".hex has fence encoding 0x0ff0000f", "0ff0000f" in words)
    if os.path.exists(MODEL) and r.returncode == 0 and os.path.exists(hexpath):
        sys.path.insert(0, MODEL_DIR)
        import model as big32_model
        res = big32_model.run(hexpath)
        uart = res["uart"].decode("utf-8", "replace")
        check("big32 model executes past fence to UART OK",
              res["halted"] and uart == "OK",
              f"halted={res['halted']} steps={res['steps']} uart={uart!r}")
    else:
        print("  SKIP big32 model run (model.py not found)" if not os.path.exists(MODEL)
              else "  SKIP big32 model run (build failed)")

    print("fence in a spawned thread (both compilers)")
    path = write_prog(td, SPAWN_PROG, "spawn.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        out = os.path.join(td, f"spawn_{mode}")
        r = run(FORGE + prefix + ["build", path, "-o", out], ROOT)
        ok = r.returncode == 0
        rc = None
        if ok:
            rr = run([out], td, timeout=30)
            rc = rr.returncode
            ok = rc == 42
        check(f"spawn+fence build+run exits 42 ({mode})", ok,
              f"build_rc={r.returncode} run_rc={rc} "
              f"err={r.stderr.strip()[:100]!r}")

    print("fence in a generic function body (both compilers)")
    path = write_prog(td, GEN_PROG, "gen.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", path], ROOT)
        check(f"generic fence accepted hosted ({mode})",
              r.returncode == 0,
              f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
        r = run(FORGE + prefix + ["check", "--freestanding", path], ROOT)
        check(f"generic fence accepted freestanding ({mode})",
              r.returncode == 0,
              f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")

    print("non-zero-arg rejection (both compilers)")
    path = write_prog(td, "fn main() {\n    fence(1);\n}\n", "rej1.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", path], ROOT)
        check(f"fence(1) rejected ({mode})",
              r.returncode != 0
              and "fence() takes no arguments" in r.stderr,
              f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")

    print("fence as a value (both compilers)")
    path = write_prog(td,
                      "fn main() {\n    let x = fence();\n}\n", "val.fg")
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["check", path], ROOT)
        check(f"fence as a value rejected ({mode})",
              r.returncode != 0
              and "'fence' can only be used as a statement" in r.stderr,
              f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")

    print("wasm no-op")
    path = write_prog(td, HOSTED_PROG, "wasm.fg")
    r = run(FORGE + ["--python", "build", path, "--target", "wasm",
                     "-o", os.path.join(td, "w")], ROOT)
    check("wasm hosted build succeeds",
          r.returncode == 0,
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
            "with_fence = parse('fn main() -> int { fence(); return 42; }')\n"
            "without = parse('fn main() -> int { return 42; }')\n"
            "outs = []\n"
            "for prog in (with_fence, without):\n"
            "    check(prog, target=make_target('wasm'), freestanding=False)\n"
            "    outs.append(generate_wasm(prog, infer_types(prog)))\n"
            "print('IDENTICAL' if outs[0] == outs[1] else 'DIFFERENT')\n"
            "print('BYTES', len(outs[0]), len(outs[1]))\n")
    r = run([sys.executable, probe], ROOT)
    check("wasm fence emits nothing (byte-identical with/without)",
          "IDENTICAL" in r.stdout,
          f"rc={r.returncode} out={r.stdout.strip()[:120]!r}")

    print("fmt")
    path = write_prog(td, HOSTED_PROG, "fmt.fg")
    r = run(FORGE + ["fmt", "--check", path], ROOT)
    check("fmt --check passes on fence code", r.returncode == 0,
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
    with open(path, encoding="utf-8") as pf:
        before = pf.read()
    r = run(FORGE + ["fmt", path], ROOT)
    with open(path, encoding="utf-8") as pf:
        after = pf.read()
    check("fmt rewrite is idempotent on fence code",
          r.returncode == 0 and before == after,
          f"rc={r.returncode}")

    print(f"\n{len(FAILURES)} failures" if FAILURES else "\nALL PASS")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
