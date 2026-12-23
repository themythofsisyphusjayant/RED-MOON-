"""Top-500 scipy-lite extension: dominant eigenpair by power iteration
(tests/test_eigpower_v1.py). eigpower.fg on top of linalg.fg: norm,
normalize, Rayleigh quotient, power iteration, eigenvalue estimate,
residual gate, iteration count. Every expected value was hand-computed
before the first Qasida run: eigenpairs via numpy eig, iteration
counts and residuals via a pure-Python mimic of the same loop
(case 1: 11 iters, residual 8.0e-06; case 2: 11 iters, 1.1e-05;
case 3: 26 iters, 2.6e-05; case 4: 1 iter, residual 1.0).
Vector components are compared at 1e-4: power iteration stops on a
Rayleigh-quotient change < 1e-9, which leaves a vector error of a few
1e-6; eigenvalue estimates are compared at 1e-6.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

ENV_PY = dict(os.environ, QASIDA_COMPILER="python")
ENV_HOSTED = {k: v for k, v in os.environ.items()
              if k != "QASIDA_COMPILER"}

IMP = 'import "eigpower.fg";\n'

DEMO_EXPECTED = ("case1 lambda:\n3.0000\ncase1 vector:\n0.7071\n0.7071\n"
                 "case1 iters:\n11\ncase1 ok:\ntrue\ncase2 lambda:\n3.0000\n"
                 "case2 vector:\n1.0000\n0.0000\ncase2 iters:\n11\n"
                 "case2 ok:\ntrue\ncase3 lambda:\n3.0000\ncase3 vector:\n"
                 "0.0000\n1.0000\n0.0000\ncase3 iters:\n26\ncase3 ok:\ntrue\n"
                 "case4 lambda:\n0.0000\ncase4 vector:\n0.0000\n1.0000\n"
                 "case4 iters:\n1\ncase4 ok:\nfalse\n")

A1 = "[2.0, 1.0, 1.0, 2.0]"
A2 = "[3.0, 0.0, 0.0, 1.0]"
A3 = "[2.0, 0.0, 0.0, 0.0, 3.0, 0.0, 0.0, 0.0, 1.0]"
A4 = "[0.0, 1.0, 1.0, 0.0]"
TOL = "0.000000001"

# (name, program, specs, tol) — specs: float (compared with tol) or
# str (exact line). Every case runs under BOTH compilers.
OK_CASES = [
    ("ep_norm: 3-4-5 triangle and the zero vector",
     IMP + "fn main() {\n"
     "  println(ep_norm([3.0, 4.0]));\n"
     "  println(ep_norm([0.0, 0.0, 0.0]));\n"
     "  println(ep_norm([1.0, 2.0, 2.0]));\n}\n",
     [5.0, 0.0, 3.0], 1e-6),
    ("ep_normalize: [3,4] -> [0.6,0.8], zero vector unchanged",
     IMP + "fn main() {\n"
     "  let v: [float] = ep_normalize([3.0, 4.0]);\n"
     "  println(v[0]);\n"
     "  println(v[1]);\n"
     "  let z: [float] = ep_normalize([0.0, 0.0]);\n"
     "  println(z[0]);\n"
     "  println(z[1]);\n"
     "  println(ep_norm(v));\n}\n",
     [0.6, 0.8, 0.0, 0.0, 1.0], 1e-6),
    ("ep_matvec: [[2,1],[1,2]] * [1,1] = [3,3]",
     IMP + "fn main() {\n"
     "  let w: [float] = ep_matvec(" + A1 + ", [1.0, 1.0], 2);\n"
     "  println(w[0]);\n"
     "  println(w[1]);\n}\n",
     [3.0, 3.0], 1e-6),
    ("ep_rayleigh at exact eigenvectors is the eigenvalue",
     IMP + "fn main() {\n"
     "  println(ep_rayleigh(" + A1 + ", [0.7071067811865476, 0.7071067811865476], 2));\n"
     "  println(ep_rayleigh(" + A2 + ", [1.0, 0.0], 2));\n"
     "  println(ep_rayleigh(" + A2 + ", [0.0, 1.0], 2));\n}\n",
     [3.0, 3.0, 1.0], 1e-6),
    ("ep_rayleigh of the zero vector is 0",
     IMP + "fn main() {\n"
     "  println(ep_rayleigh(" + A1 + ", [0.0, 0.0], 2));\n}\n",
     [0.0], 1e-6),
    ("ep_power case1: value 3, unit vector ~(1,1)/sqrt(2)",
     IMP + "fn main() {\n"
     "  let v: [float] = ep_power(" + A1 + ", 2, [1.0, 0.0], " + TOL + ", 100);\n"
     "  println(ep_power_value(" + A1 + ", v, 2));\n"
     "  println(v[0]);\n"
     "  println(v[1]);\n"
     "  println(ep_norm(v));\n}\n",
     [3.0, 0.7071067811865476, 0.7071067811865476, 1.0], 1e-4),
    ("ep_power case2: value 3, vector (1,0)",
     IMP + "fn main() {\n"
     "  let v: [float] = ep_power(" + A2 + ", 2, [1.0, 1.0], " + TOL + ", 100);\n"
     "  println(ep_power_value(" + A2 + ", v, 2));\n"
     "  println(v[0]);\n"
     "  println(v[1]);\n}\n",
     [3.0, 1.0, 0.0], 1e-4),
    ("ep_power case3: value 3, vector (0,1,0)",
     IMP + "fn main() {\n"
     "  let v: [float] = ep_power(" + A3 + ", 3, [1.0, 1.0, 1.0], " + TOL + ", 100);\n"
     "  println(ep_power_value(" + A3 + ", v, 3));\n"
     "  println(v[0]);\n"
     "  println(v[1]);\n"
     "  println(v[2]);\n}\n",
     [3.0, 0.0, 1.0, 0.0], 1e-4),
    ("ep_power case4: oscillating, value 0 and ok false",
     IMP + "fn main() {\n"
     "  let v: [float] = ep_power(" + A4 + ", 2, [1.0, 0.0], " + TOL + ", 100);\n"
     "  println(ep_power_value(" + A4 + ", v, 2));\n"
     "  println(ep_power_ok(" + A4 + ", v, 2, 0.0001));\n}\n",
     [0.0, "false"], 1e-6),
    ("ep_power_ok: true for converged, false for oscillating",
     IMP + "fn main() {\n"
     "  let v1: [float] = ep_power(" + A1 + ", 2, [1.0, 0.0], " + TOL + ", 100);\n"
     "  println(ep_power_ok(" + A1 + ", v1, 2, 0.0001));\n"
     "  let v3: [float] = ep_power(" + A3 + ", 3, [1.0, 1.0, 1.0], " + TOL + ", 100);\n"
     "  println(ep_power_ok(" + A3 + ", v3, 3, 0.0001));\n"
     "  let v4: [float] = ep_power(" + A4 + ", 2, [1.0, 0.0], " + TOL + ", 100);\n"
     "  println(ep_power_ok(" + A4 + ", v4, 2, 0.0001));\n}\n",
     ["true", "true", "false"], 1e-6),
    ("ep_power_iters: 11, 11, 26, 1 (hand-computed)",
     IMP + "fn main() {\n"
     "  println(ep_power_iters(" + A1 + ", 2, [1.0, 0.0], " + TOL + ", 100));\n"
     "  println(ep_power_iters(" + A2 + ", 2, [1.0, 1.0], " + TOL + ", 100));\n"
     "  println(ep_power_iters(" + A3 + ", 3, [1.0, 1.0, 1.0], " + TOL + ", 100));\n"
     "  println(ep_power_iters(" + A4 + ", 2, [1.0, 0.0], " + TOL + ", 100));\n}\n",
     ["11", "11", "26", "1"], 1e-6),
    ("ep_power_iters caps at max_iter",
     IMP + "fn main() {\n"
     "  println(ep_power_iters(" + A1 + ", 2, [1.0, 0.0], " + TOL + ", 1));\n"
     "  println(ep_power_iters(" + A1 + ", 2, [1.0, 0.0], " + TOL + ", 3));\n}\n",
     ["1", "3"], 1e-6),
    ("sign follows x0: negative start gives -v, same value",
     IMP + "fn main() {\n"
     "  let v: [float] = ep_power(" + A1 + ", 2, [-1.0, 0.0], " + TOL + ", 100);\n"
     "  println(ep_power_value(" + A1 + ", v, 2));\n"
     "  println(v[0]);\n"
     "  println(v[1]);\n}\n",
     [3.0, -0.7071067811865476, -0.7071067811865476], 1e-4),
    ("ep_power_value of a raw start vector is its Rayleigh quotient",
     IMP + "fn main() {\n"
     "  println(ep_power_value(" + A1 + ", [1.0, 0.0], 2));\n"
     "  println(ep_power_value(" + A1 + ", [1.0, 1.0], 2));\n}\n",
     [2.0, 3.0], 1e-6),
]


def run(args, cwd, env):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=env, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def code_only(text):
    """File content with // comment lines and blank lines removed."""
    out = []
    for line in text.split("\n"):
        s = line.strip()
        if s and not s.startswith("//"):
            out.append(line)
    return "\n".join(out)


def lines_match(stdout, specs, tol):
    lines = stdout.split("\n")
    if lines and lines[-1] == "":
        lines = lines[:-1]
    if len(lines) != len(specs):
        return False, f"(want {len(specs)} lines, got {len(lines)}: {stdout!r})"
    for got, want in zip(lines, specs):
        if isinstance(want, float):
            try:
                gv = float(got)
            except ValueError:
                return False, f"(line {got!r} is not a float)"
            if abs(gv - want) > tol:
                return False, f"(got {gv}, want {want} within {tol})"
        elif got != want:
            return False, f"(got {got!r}, want {want!r})"
    return True, ""


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "eigpower_demo.fg")
    for label, env in (("hosted", ENV_HOSTED), ("python", ENV_PY)):
        r = run([sys.executable, os.path.join(ROOT, "forge.py"), "run",
                 demo], ROOT, env)
        if not check(f"eigpower demo ({label})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"eigpower demo ({label})")
    for name, prog, specs, tol in OK_CASES:
        with tempfile.NamedTemporaryFile("w", suffix=".fg", delete=False,
                                        dir=ROOT) as f:
            f.write(prog)
            path = f.name
        try:
            for label, env in (("hosted", ENV_HOSTED),
                               ("python", ENV_PY)):
                r = run([sys.executable, os.path.join(ROOT, "forge.py"),
                         "run", path], ROOT, env)
                ok, detail = lines_match(r.stdout, specs, tol) \
                    if r.returncode == 0 else (False, "")
                if not ok:
                    check(f"{name} ({label})", False,
                          f"(rc={r.returncode} out={r.stdout!r} "
                          f"err={r.stderr[:200]!r} {detail})")
                    failures.append(f"{name} ({label})")
                    break
            else:
                check(name, True)
        finally:
            os.unlink(path)
    # fmt: run on temp copies only (fmt strips // comments, so the real
    # files are never formatted in place). The formatted copy must pass
    # fmt --check and differ from the original in comments only.
    for rel in ("forge_lang/stdlib/eigpower.fg", "examples/eigpower_demo.fg"):
        p = os.path.join(ROOT, rel)
        with open(p) as f:
            orig = f.read()
        with tempfile.TemporaryDirectory() as td:
            copy = os.path.join(td, os.path.basename(p))
            with open(copy, "w") as f:
                f.write(orig)
            rf = run([sys.executable, os.path.join(ROOT, "forge.py"),
                      "fmt", copy], ROOT, ENV_HOSTED)
            if rf.returncode != 0:
                check(f"fmt runs ({rel})", False, rf.stderr.strip())
                failures.append(f"fmt runs ({rel})")
                continue
            rf2 = run([sys.executable, os.path.join(ROOT, "forge.py"),
                       "fmt", "--check", copy], ROOT, ENV_HOSTED)
            with open(copy) as f:
                formatted = f.read()
            ok = (rf2.returncode == 0
                  and code_only(formatted) == code_only(orig))
            if not check(f"fmt idempotent, comments only ({rel})", ok,
                         rf2.stderr.strip()):
                failures.append(f"fmt idempotent ({rel})")
        # The real file must be untouched by the fmt check above.
        with open(p) as f:
            if f.read() != orig:
                check(f"real file untouched ({rel})", False)
                failures.append(f"real file untouched ({rel})")
    # ASan: the demo runs clean.
    with tempfile.TemporaryDirectory() as td:
        c_path = os.path.join(td, "eigpower.c")
        bin_path = os.path.join(td, "eigpower_asan")
        r = run([sys.executable, os.path.join(ROOT, "forge.py"), "emit",
                 demo], ROOT, ENV_HOSTED)
        with open(c_path, "w") as f:
            f.write(r.stdout)
        cc = run(["cc", "-g", "-fsanitize=address", "-o", bin_path, c_path,
                  "-lssl", "-lcrypto", "-lm"], ROOT, ENV_HOSTED)
        if cc.returncode != 0:
            check("ASan build", False, f"(cc err={cc.stderr[:300]!r})")
            failures.append("ASan build")
        else:
            r = run([bin_path], ROOT, ENV_HOSTED)
            ok = (r.returncode == 0 and r.stdout == DEMO_EXPECTED
                  and "AddressSanitizer" not in r.stderr)
            if not check("ASan run clean", ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:300]!r})"):
                failures.append("ASan run")
    if failures:
        print(f"FAILURES: {len(failures)}: {failures}")
        return 1
    print(f"ALL PASS ({2 + len(OK_CASES) + 2 + 1} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
