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


def _parallel_build_hosted(c_path, out_bin, jobs=4):
    """Split monolithic emitted C into balanced TUs and compile
    with -O1. TU count is decoupled from worker count: at least
    8 smaller TUs, so a low worker cap (memory) still gets
    small translation units instead of 2 huge ones that OOM
    cc -O1 on a 6 GB machine (28 Dec 2026 rebuild)."""
    from concurrent.futures import ThreadPoolExecutor
    with open(c_path, encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines(keepends=True)
    split_idx = next(
        i for i in range(min(6000, len(lines)), len(lines))
        if lines[i] and lines[i][0] not in " \t}#/*" and not lines[i].startswith("static ")
        and lines[i].endswith("{\n") and "(" in lines[i]
    )
    with tempfile.TemporaryDirectory(prefix="qasida_tu_") as td:
        hdr_out = []
        for ln in lines[:split_idx]:
            if (ln.startswith("static ") and not ln.startswith("static inline")
                    and "(" not in ln.split("=")[0] and ";" in ln
                    and ("=" in ln or "[" in ln)):
                decl = ln.split("=", 1)[0].rstrip() if "=" in ln else ln.rstrip().rstrip(";")
                decl = decl.replace("static ", "extern ", 1) + ";\n"
                defn = ln.replace("static ", "", 1)
                hdr_out.append(f"#ifdef FORGE_DEFINE_GLOBALS\n{defn}#else\n{decl}#endif\n")
            else:
                hdr_out.append(ln)
        with open(os.path.join(td, "common.h"), "w", encoding="utf-8") as f:
            f.writelines(hdr_out)
        chunks, cur = [], []
        for ln in lines[split_idx:]:
            if (cur and ln and ln[0] not in " \t}#/*" and not ln.startswith("static ")
                    and ln.endswith("{\n") and "(" in ln):
                chunks.append(cur)
                cur = []
            cur.append(ln)
        if cur:
            chunks.append(cur)
        n_tu = max(8, jobs * 2)
        bins = [[] for _ in range(n_tu)]
        sizes = [0] * n_tu
        ranked = sorted(((sum(len(x) for x in c), c) for c in chunks), key=lambda t: t[0], reverse=True)
        for sz, c in ranked:
            k = min(range(n_tu), key=lambda i: sizes[i])
            bins[k].extend(c)
            sizes[k] += sz
        tu_paths = []
        for k in range(n_tu):
            tp = os.path.join(td, f"tu_{k}.c")
            with open(tp, "w", encoding="utf-8") as f:
                f.write('#include "common.h"\n')
                f.writelines(bins[k])
            tu_paths.append((k, tp, os.path.join(td, f"tu_{k}.o")))

        def _compile(item):
            k, tp, op = item
            cmd = ["cc", "-O1", "-std=gnu11", "-pthread", f"-I{td}"]
            if k == 0:
                cmd.append("-DFORGE_DEFINE_GLOBALS")
            cmd += ["-c", tp, "-o", op]
            return subprocess.run(cmd, capture_output=True, text=True, timeout=1800, check=False)  # per-TU cc can exceed 600s under load (28 Dec 2026)

        with ThreadPoolExecutor(max_workers=jobs) as ex:
            results = list(ex.map(_compile, tu_paths))
        for res in results:
            if res.returncode != 0:
                return res
        objs = [op for _, _, op in tu_paths]
        return subprocess.run(
            ["cc", "-O1", "-std=gnu11", "-pthread", "-o", out_bin, *objs, "-lm", "-lssl", "-lcrypto"],
            capture_output=True, text=True, timeout=1800, check=False,
        )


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
    # Parallel 4-TU -O1 build: ~3.5 min instead of >10 min single-threaded.
    # QASIDA_REBUILD_JOBS caps parallel cc: 4x -O1 OOM-kills on
    # a 6 GB machine (28 Dec 2026 rebuild).
    jobs = max(1, min(4, os.cpu_count() or 1,
                      int(os.environ.get("QASIDA_REBUILD_JOBS", "4"))))
    # Always the split-TU build, even at jobs=1: the monolithic
    # single-TU cc -O1 needs ~3 GB and OOMs beside other work.
    cc = _parallel_build_hosted(c_path, HOSTED_BIN, jobs=jobs)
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
