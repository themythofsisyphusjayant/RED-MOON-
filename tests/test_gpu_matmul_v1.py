#!/usr/bin/env python3
"""Own test for the Qasida GPU backend, Phase 1 (`parallel for` matmul).

What is pinned here (DESIGN.md Phase 1):
- `parallel for` parses as a contextual keyword (plain `parallel`
  as an identifier still works) and the demo checks + runs
  natively (Python compiler) with the known result 19 22 43 50.
- `qasida emit-cuda` produces a real .cu (kernels + host code),
  NOT the old canned program: the .cu has a __global__ kernel
  with the right signature, a <<<blocks, 256>>> launch, and
  EVERY cuda* call wrapped in FORGE_CUDA_CHECK.
- The emitted .cu, run through the CPU stub simulator
  (tools/simulate_cu.py), is BIT-EXACT vs a pure-Python f64
  reference computed in the same summation order (%.17g per
  element) for n=2, n=64 and n=256. A tolerance gate would hide
  real bugs, so there is none: the strings must match exactly.
- The v1 subset is enforced with NAMED errors: every rejected
  construct inside a `parallel for` body fails `check` with the
  exact message the design pins.
- The hosted compiler does NOT parse `parallel for` in v1
  (Python-only, like big32/WASM) — pinned as a failing check,
  not silently skipped.

What this test does NOT prove (the pending hardware gate):
that nvcc accepts the .cu or that a real T4 executes it. The
simulator replaces the CUDA runtime with host calls and the
<<<>>> launch with serial thread loops — it proves the emitted
LOGIC is right. The Kaggle run (see
~/workspace/goals/qasida-on-gpu/PHASE1_LAUNCH.md) is the gate
that proves the toolchain + hardware path.

Run: python3 tests/test_gpu_matmul_v1.py
Exit 0 iff every case passes.
"""
import os
import re
import subprocess
import sys
import tempfile

REPO = os.path.expanduser("~/workspace/forge-v2")
FORGE = os.path.join(REPO, "forge.py")
SIMULATE = os.path.join(REPO, "tools", "simulate_cu.py")
DEMO = os.path.join(REPO, "examples", "gpu_matmul_demo.fg")

# ------------------------------------------------------------------
# Programs.
# ------------------------------------------------------------------

DEMO_EXPECTED = "19\n22\n43\n50\n"


def _lcg_values(count, seed):
    """Deterministic values in [-1, 1), multiples of 0.001 (so the
    Qasida literal round-trips to the exact same f64)."""
    out = []
    x = seed
    for _ in range(count):
        x = (1103515245 * x + 12345) % (1 << 31)
        out.append(((x % 2000) - 1000) / 1000.0)
    return out


def _fmt_floats(vals):
    return ", ".join(repr(v) for v in vals)


def _gen_matmul_prog(n, seed):
    """Square n x n matmul via `parallel for`, printing every
    element of C (one per line)."""
    a = _lcg_values(n * n, seed)
    b = _lcg_values(n * n, seed + 7)
    return """fn main() -> int {
    let n = %d;
    let a = [%s];
    let b = [%s];
    let mut out = [%s];
    parallel for idx in 0..(n * n) {
        let r = idx / n;
        let c = idx %% n;
        let mut s = 0.0;
        for k in 0..n {
            s = s + a[r * n + k] * b[k * n + c];
        }
        out[idx] = s;
    }
    for i in 0..(n * n) {
        println(out[i]);
    }
    return 0;
}
""" % (n, _fmt_floats(a), _fmt_floats(b),
       _fmt_floats([0.0] * (n * n)))


def _py_matmul(a, b, n):
    """Pure-Python f64 reference, same per-element summation order
    as the kernel (k = 0..n-1, left-to-right accumulation)."""
    out = []
    for r in range(n):
        for c in range(n):
            s = 0.0
            for k in range(n):
                s = s + a[r * n + k] * b[k * n + c]
            out.append(s)
    return out


# (name, program, expected error substring) — every case must fail
# `forge.py --python check` with rc != 0 and the substring in stderr.
NEG_CASES = [
    ("neg_str", """fn main() -> int {
    let a = [1.0, 2.0];
    let mut out = [0.0, 0.0];
    parallel for i in 0..2 {
        let s = "hi";
        out[i] = a[i];
    }
    return 0;
}
""", "string literals are not supported inside 'parallel for' in v1"),
    ("neg_call", """fn dbl(x: float) -> float { return x * 2.0; }
fn main() -> int {
    let a = [1.0, 2.0];
    let mut out = [0.0, 0.0];
    parallel for i in 0..2 {
        out[i] = dbl(a[i]);
    }
    return 0;
}
""", "function calls are not supported inside 'parallel for' in v1"),
    ("neg_print", """fn main() -> int {
    let a = [1.0, 2.0];
    let mut out = [0.0, 0.0];
    parallel for i in 0..2 {
        println(a[i]);
        out[i] = a[i];
    }
    return 0;
}
""", "function calls are not supported inside 'parallel for' in v1"),
    ("neg_spawn", """fn work() -> int { return 1; }
fn main() -> int {
    let a = [1.0, 2.0];
    let mut out = [0.0, 0.0];
    parallel for i in 0..2 {
        spawn work();
        out[i] = a[i];
    }
    return 0;
}
""", "spawn is not supported inside 'parallel for' in v1"),
    ("neg_arraylit", """fn main() -> int {
    let mut out = [0.0, 0.0];
    parallel for i in 0..2 {
        let t = [1.0, 2.0];
        out[i] = t[i];
    }
    return 0;
}
""", "array literals (heap allocation) are not supported inside 'parallel for' in v1"),
    ("neg_nested", """fn main() -> int {
    let a = [1.0, 2.0];
    let mut out = [0.0, 0.0];
    parallel for i in 0..2 {
        parallel for j in 0..2 {
            out[i] = a[j];
        }
    }
    return 0;
}
""", "nested 'parallel for' is not supported in v1"),
    ("neg_outer_write", """fn main() -> int {
    let a = [1.0, 2.0];
    let mut total = 0.0;
    parallel for i in 0..2 {
        total = total + a[i];
    }
    println(total);
    return 0;
}
""", "parallel for body must not write to 'total'"),
    ("neg_break", """fn main() -> int {
    let a = [1.0, 2.0];
    let mut out = [0.0, 0.0];
    outer: parallel for i in 0..2 {
        if a[i] > 1.5 { break outer; }
        out[i] = a[i];
    }
    return 0;
}
""", "break cannot target a 'parallel for' loop in v1"),
    ("neg_non_range", """fn main() -> int {
    let a = [1.0, 2.0];
    let mut out = [0.0, 0.0];
    parallel for x in a {
        out[0] = x;
    }
    return 0;
}
""", "parallel for needs a range (0..n) in v1"),
    ("neg_return", """fn main() -> int {
    let a = [1.0, 2.0];
    let mut out = [0.0, 0.0];
    parallel for i in 0..2 {
        return 1;
    }
    return 0;
}
""", "return is not supported inside 'parallel for' in v1"),
    ("neg_lambda", """fn main() -> int {
    let a = [1.0, 2.0];
    let mut out = [0.0, 0.0];
    parallel for i in 0..2 {
        let f = fn(x: float) -> float { return x; };
        out[i] = f(a[i]);
    }
    return 0;
}
""", "closures are not supported inside 'parallel for' in v1"),
    ("neg_field", """struct P { x: float, y: float }
fn main() -> int {
    let p = P { x: 1.0, y: 2.0 };
    let mut out = [0.0, 0.0];
    parallel for i in 0..2 {
        out[i] = p.x;
    }
    return 0;
}
""", "struct field access is not supported inside 'parallel for' in v1"),
    ("neg_generator", """fn g() -> Generator<int> {
    parallel for i in 0..2 {
        yield i;
    }
}
fn main() -> int {
    return 0;
}
""", "parallel for is not supported inside a generator function in v1"),
    ("neg_structlit", """struct P { x: float, y: float }
fn main() -> int {
    let mut out = [0.0, 0.0];
    parallel for i in 0..2 {
        let p = P { x: 1.0, y: 2.0 };
        out[i] = p.x;
    }
    return 0;
}
""", "structs and tuples are not supported inside 'parallel for' in v1"),
]


def _clear_cache():
    subprocess.run(["rm", "-rf", "/tmp/qasida_cache"], capture_output=True)


def _run(cmd, cwd=REPO, timeout=600):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                          timeout=timeout)


def _write_prog(tmpdir, name, program):
    path = os.path.join(tmpdir, name + ".fg")
    with open(path, "w") as f:
        f.write(program)
    return path


def _emit(prog_path, cu_path):
    _clear_cache()
    r = _run(["python3", FORGE, "--python", "emit-cuda", prog_path,
              "-o", cu_path])
    if r.returncode != 0:
        return None, r.stderr
    with open(cu_path) as f:
        return f.read(), ""


def _simulate(cu_path):
    r = _run(["python3", SIMULATE, cu_path], timeout=900)
    return r.returncode, r.stdout, r.stderr


def _native_run(prog_path):
    _clear_cache()
    r = _run(["python3", FORGE, "--python", "run", prog_path], timeout=900)
    return r.returncode, r.stdout, r.stderr


def main():
    failures = []
    total = 0

    def check(name, ok, detail=""):
        nonlocal total
        total += 1
        if ok:
            print("PASS %s" % name)
        else:
            print("FAIL %s %s" % (name, detail))
            failures.append(name)

    tmpdir = tempfile.mkdtemp(prefix="gpu_matmul_test_")

    # ---- structure of the emitted .cu (demo) ----
    cu, err = _emit(DEMO, os.path.join(tmpdir, "demo.cu"))
    check("emit_demo_ok", cu is not None, err[-300:] if err else "")
    if cu is not None:
        check("cu_has_kernel_sig",
              "__global__ void __forge_kernel_0(" in cu)
        check("cu_launch_config",
              re.search(r"__forge_kernel_0<<<\S+, 256>>>", cu) is not None)
        check("cu_bound_check",
              "if (idx >= __forge_end_0) return;" in cu)
        check("cu_all_cuda_calls_checked",
              len(re.findall(r"cuda(Malloc|Memcpy|Free|GetLastError|"
                             r"DeviceSynchronize)\(", cu)) ==
              len(re.findall(r"FORGE_CUDA_CHECK\(cuda(Malloc|Memcpy|Free|"
                             r"GetLastError|DeviceSynchronize)\(", cu)) and
              "cudaMalloc(" in cu,
              "some cuda* call is not wrapped in FORGE_CUDA_CHECK")
        check("cu_has_sync_checks",
              "FORGE_CUDA_CHECK(cudaGetLastError());" in cu and
              "FORGE_CUDA_CHECK(cudaDeviceSynchronize());" in cu)
        check("cu_no_canned_program",
              "forge_dot_kernel" not in cu and
              "forge_cuda_dot" not in cu and
              "parallel_dot" not in cu)
        check("cu_f64_kernel",
              "const double *a" in cu and "double *out" in cu)

    # ---- n=2: known case, native + simulated, exact ----
    rc, out, err = _native_run(DEMO)
    check("n2_native", rc == 0 and out == DEMO_EXPECTED,
          "rc=%d out=%r err=%s" % (rc, out, err[-200:]))
    if cu is not None:
        rc, out, err = _simulate(os.path.join(tmpdir, "demo.cu"))
        check("n2_simulated", rc == 0 and out == DEMO_EXPECTED,
              "rc=%d out=%r err=%s" % (rc, out, err[-200:]))

    # ---- n=64 and n=256: bit-exact vs the Python f64 reference ----
    for n, seed in ((64, 12345), (256, 999)):
        prog = _gen_matmul_prog(n, seed)
        path = _write_prog(tmpdir, "matmul_%d" % n, prog)
        a = _lcg_values(n * n, seed)
        b = _lcg_values(n * n, seed + 7)
        ref = _py_matmul(a, b, n)
        ref17 = "".join("%.17g\n" % v for v in ref)
        ref6 = "".join("%.6g\n" % v for v in ref)
        cu_n, err = _emit(path, os.path.join(tmpdir, "matmul_%d.cu" % n))
        check("n%d_emit_ok" % n, cu_n is not None,
              err[-300:] if err else "")
        if cu_n is not None:
            rc, out, err = _simulate(
                os.path.join(tmpdir, "matmul_%d.cu" % n))
            check("n%d_simulated_bitexact" % n, rc == 0 and out == ref17,
                  "rc=%d len(out)=%d len(ref)=%d err=%s"
                  % (rc, len(out), len(ref17), err[-200:]))
        rc, out, err = _native_run(path)
        check("n%d_native_6g" % n, rc == 0 and out == ref6,
              "rc=%d len(out)=%d len(ref)=%d err=%s"
              % (rc, len(out), len(ref6), err[-200:]))

    # ---- named errors for every rejected construct ----
    for name, prog, substr in NEG_CASES:
        path = _write_prog(tmpdir, name, prog)
        _clear_cache()
        r = _run(["python3", FORGE, "--python", "check", path])
        check(name, r.returncode != 0 and substr in r.stderr,
              "rc=%d stderr=%r" % (r.returncode, r.stderr[-200:]))

    # ---- hosted compiler cannot parse `parallel for` in v1 ----
    # Force the hosted dispatch explicitly: the suite runs this
    # test with QASIDA_COMPILER=python in the environment, and a
    # bare `forge.py check` would then run the PYTHON compiler
    # (which accepts `parallel for`) instead of the hosted one.
    _clear_cache()
    env = dict(os.environ)
    env["QASIDA_COMPILER"] = "hosted"
    r = subprocess.run(["python3", FORGE, "check", DEMO], cwd=REPO,
                       capture_output=True, text=True, env=env)
    check("hosted_rejects_parallel_for", r.returncode != 0,
          "rc=%d (hosted must fail on parallel for in v1)" % r.returncode)

    # ---- `build --target cuda` without nvcc: .cu written, named error ----
    out_bin = os.path.join(tmpdir, "demo_gpu")
    _clear_cache()
    r = _run(["python3", FORGE, "--python", "build", "--target", "cuda",
              DEMO, "-o", out_bin])
    check("build_cuda_no_nvcc_rc",
          r.returncode != 0 and "nvcc not found" in r.stderr,
          "rc=%d stderr=%r" % (r.returncode, r.stderr[-200:]))
    check("build_cuda_no_nvcc_cu_written",
          os.path.exists(out_bin + ".cu") and
          "__forge_kernel_0" in open(out_bin + ".cu").read())

    # ---- fmt round-trip: `parallel for` survives the formatter ----
    fmt_copy = os.path.join(tmpdir, "demo_fmt.fg")
    with open(DEMO) as f:
        src = f.read()
    with open(fmt_copy, "w") as f:
        f.write(src)
    _clear_cache()
    r = _run(["python3", FORGE, "--python", "fmt", fmt_copy])
    with open(fmt_copy) as f:
        formatted = f.read()
    check("fmt_keeps_parallel_for",
          r.returncode == 0 and "parallel for idx in" in formatted,
          "rc=%d" % r.returncode)

    print("---")
    print("%d/%d passed" % (total - len(failures), total))
    if failures:
        print("FAILURES: %s" % ", ".join(failures))
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
