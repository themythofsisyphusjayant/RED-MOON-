"""Bootstrap parity check (audit item E): the Python compiler and
the hosted compiler must emit byte-identical C for the same programs.
The hosted binary embeds the C runtime header (and its own codegen)
at build time, so ANY change to forge_lang/runtime/*.h or to the
emitter changes Python output immediately but hosted output only
after the binary is rebuilt — this check is the tripwire that
forces the rebuild.

Default mode (CI): emit the 7-program corpus with the Python
compiler (`forge.py --python emit`) and with the SHIPPED hosted
binary (`forge.py emit`), byte-compare each. No rebuild; a mismatch
means "the hosted binary is stale — rebuild it" (see --rebuild).

  --rebuild: rebuild the hosted binary first
    (`forge.py --python emit examples/selfhost_cli.fg`, then cc -O1
    — -O2 OOM-kills on a 6 GB machine, per the 2.4.0 release notes),
    install it at bin/qasida-hosted and forge_lang/bin/qasida-hosted
    (byte-identical copies), then run the emit comparison.
    This is a release-time step, not a CI step: it takes ~20 minutes
    and needs a quiet tree.

The 7-program corpus is explicit here (it was never recorded
anywhere else): hello2 (arrays/loops/floats), weak_demo (weak refs),
scope_demo (spawn/scope), fib_demo (recursion), strings_demo
(strings), generic_enums_demo (generic enums), zipenum_demo (enums).

Usage:
  python3 tools/bootstrap_check.py [--rebuild] [--keep-c DIR]
Exit 0 when all 7 programs are byte-identical, 1 otherwise.
"""
import argparse
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORGE = os.path.join(ROOT, "forge.py")
HOSTED_BIN = os.path.join(ROOT, "bin", "qasida-hosted")
WHEEL_BIN = os.path.join(ROOT, "forge_lang", "bin", "qasida-hosted")

CORPUS = [
    "examples/hello2.fg",
    "examples/weak_demo.fg",
    "examples/scope_demo.fg",
    "examples/fib_demo.fg",
    "examples/strings_demo.fg",
    "examples/generic_enums_demo.fg",
    "examples/zipenum_demo.fg",
]


def run(args, timeout=600):
    r = subprocess.run(args, cwd=ROOT, capture_output=True, text=True,
                       timeout=timeout, check=False)
    return r


def emit(program, use_python, out_path):
    # `emit` prints the C to stdout (it takes no -o flag).
    args = [sys.executable, FORGE]
    if use_python:
        args.append("--python")
    args += ["emit", program]
    r = run(args)
    if r.returncode == 0:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(r.stdout)
    return r


def rebuild():
    print("rebuilding hosted binary from examples/selfhost_cli.fg ...")
    c_path = os.path.join(tempfile.gettempdir(), "qasida-hosted.c")
    r = run([sys.executable, FORGE, "--python", "emit",
             "examples/selfhost_cli.fg"], timeout=1800)
    if r.returncode != 0:
        print(f"FAIL: emit selfhost_cli.fg:\n{r.stderr[-2000:]}")
        return False
    with open(c_path, "w", encoding="utf-8") as f:
        f.write(r.stdout)
    # -O1, not -O2: cc1 -O2 OOM-kills on a 6 GB machine (2.4.0 notes).
    cc = subprocess.run(
        ["cc", "-O1", "-std=gnu11", "-pthread", "-o", HOSTED_BIN,
         c_path, "-lm", "-lssl", "-lcrypto"],
        capture_output=True, text=True, timeout=1800, check=False)
    if cc.returncode != 0:
        print(f"FAIL: cc -O1 hosted binary:\n{cc.stderr[-2000:]}")
        return False
    import shutil
    shutil.copyfile(HOSTED_BIN, WHEEL_BIN)
    shutil.rmtree("/tmp/qasida_cache", ignore_errors=True)
    print("hosted binary rebuilt and installed at bin/ and forge_lang/bin/ (cleared /tmp/qasida_cache)")
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description="Bootstrap parity check")
    ap.add_argument("--rebuild", action="store_true",
                    help="rebuild the hosted binary first (release step)")
    ap.add_argument("--keep-c", default=None,
                    help="keep emitted C files in DIR for inspection")
    args = ap.parse_args(argv)
    if args.rebuild and not rebuild():
        return 1
    if not os.path.isfile(HOSTED_BIN):
        print(f"FAIL: hosted binary missing at {HOSTED_BIN}")
        return 1
    keep = args.keep_c
    td = keep or tempfile.mkdtemp(prefix="bootstrap_")
    if keep:
        os.makedirs(keep, exist_ok=True)
    failures = []
    for prog in CORPUS:
        base = os.path.basename(prog).replace(".fg", "")
        py_c = os.path.join(td, base + ".py.c")
        ho_c = os.path.join(td, base + ".ho.c")
        rp = emit(prog, True, py_c)
        if rp.returncode != 0:
            failures.append(f"{prog}: python emit failed: {rp.stderr[-500:]}")
            print(f"  FAIL {prog}: python emit failed")
            continue
        rh = emit(prog, False, ho_c)
        if rh.returncode != 0:
            failures.append(f"{prog}: hosted emit failed: {rh.stderr[-500:]}")
            print(f"  FAIL {prog}: hosted emit failed")
            continue
        with open(py_c, encoding="utf-8") as fp:
            py = fp.read()
        with open(ho_c, encoding="utf-8") as fh:
            ho = fh.read()
        if py == ho:
            print(f"  PASS {prog} ({len(py)} bytes, identical)")
        else:
            # Report the first differing line for triage.
            pl, hl = py.splitlines(), ho.splitlines()
            first = next((i for i, (a, b) in enumerate(zip(pl, hl)) if a != b),
                         min(len(pl), len(hl)))
            failures.append(f"{prog}: emit differs at line {first + 1}")
            print(f"  FAIL {prog}: emit differs at line {first + 1} "
                  f"(python {len(py)} bytes, hosted {len(ho)} bytes)")
    if failures:
        print(f"FAIL: bootstrap parity {len(CORPUS) - len(failures)}/"
              f"{len(CORPUS)} identical")
        for f in failures:
            print(f"  - {f}")
        print("If the only difference is the runtime header, the hosted "
              "binary is stale: re-run with --rebuild.")
        return 1
    print(f"PASS: bootstrap emit {len(CORPUS)}/{len(CORPUS)} byte-identical")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
