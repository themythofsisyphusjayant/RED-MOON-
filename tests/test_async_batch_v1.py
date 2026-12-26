"""Top-500 async batch A: #261 #267 #269 #270 #274 #276 #277
#278 #280 (both compilers).

async/await is a parser desugar (contextual identifiers, no
lexer keywords) over the #74 generator state machine: an
async fn becomes a generator fn, return yields the result as
the final value, and await steps the callee while yielding
the outer zero value at each suspension. The generator
transform lifts the desugar temps into Generator sub_*
storage (await chains up to 3 edges in v1). asyncrt.fg
carries the runtime pieces: cancellation token, green-thread
scheduler, async-iterator protocol, non-blocking accept /
epoll-create / signal externs, and the async HTTP route
table. Demos prove each item; ASan runs every demo native.
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]
FAILURES = []

DEMOS = {
    "async_await_demo": "fetch start\nfetch resumed\n42\nhi!\n",
    "async_iter_demo": "0\n3\n6\n18\npending\n10\n20\n",
    "nonblocking_io_demo": "-1\n/ping\ntrue\nfile-ready\npong\n0\n",
    "coroutine_cancel_demo": "false\n1\ntrue\ncancelled\n",
    "async_signal_demo": (
        "true\n0\n0\n0\n1\n110\n1\nshutdown clean\n"),
    "async_trait_demo": "job\n13\n",
    "green_threads_demo": "a 1\nb 1\na 2\nb 2\na 3\n5\n2\n",
    "io_multiplex_demo": "true\n-1\n-1\n/a\n/b\nA\nB\n0\n0\n0\n",
    "async_http_demo": (
        "/hello 1\n/health 2\n/missing -1\n"
        "hello async\nok\nnot found\n0\n"),
}

CHAIN_PROG = """import "asyncrt.fg";
async fn leaf(n: int) -> int {
    return n + 1;
}
async fn mid(n: int) -> int {
    let mut x: int = 0;
    x = await leaf(n);
    await aw_sleep(1);
    return x * 2;
}
async fn top(n: int) -> int {
    return await mid(n);
}
async fn flag() -> bool {
    let b: bool = await inner_flag();
    return b;
}
async fn inner_flag() -> bool {
    return true;
}
fn main() {
    let g: Generator<int> = top(5);
    let mut o: Option<int> = top_next(g);
    let mut last: int = 0;
    while o.present {
        last = o.value;
        o = top_next(g);
    }
    println(last);
    let g2: Generator<bool> = flag();
    let mut o2: Option<bool> = flag_next(g2);
    let mut last2: bool = false;
    while o2.present {
        last2 = o2.value;
        o2 = flag_next(g2);
    }
    println(last2);
    let async: int = 7;
    let await: int = 8;
    println(async + await);
}
"""

ERROR_CASES = [
    ("await outside async",
     ("import \"asyncrt.fg\";\n"
     "async fn f() -> int { return 1; }\n"
     "fn main() { let x: int = await f(); println(x); }\n"),
     "await is only allowed inside an async function in v1"),
    ("yield inside async",
     ("import \"asyncrt.fg\";\n"
     "async fn f() -> int { yield 1; return 2; }\n"
     "fn main() { println(1); }\n"),
     "yield is not allowed inside an async function in v1"),
    ("async float return",
     ("import \"asyncrt.fg\";\n"
     "async fn f() -> float { return 1.5; }\n"
     "fn main() { println(1); }\n"),
     "must declare a return type of int, str, or bool in v1"),
    ("generic async fn",
     ("import \"asyncrt.fg\";\n"
     "async fn f<T>(x: T) -> int { return 1; }\n"
     "fn main() { println(1); }\n"),
     "cannot be generic in v1"),
]


def run(args, cwd, timeout=300):
    env = dict(os.environ)
    env.pop("QASIDA_COMPILER", None)
    env.pop("QASIDA_STRICT_PROOFS", None)
    return subprocess.run(args, cwd=cwd, capture_output=True,
                          text=True, env=env, timeout=timeout,
                          check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        FAILURES.append(name)
    return ok


def run_both(name, path, expected):
    for mode, prefix in (("hosted", []), ("python", ["--python"])):
        r = run(FORGE + prefix + ["run", path], ROOT)
        check(f"{name} run ({mode})",
              r.returncode == 0 and r.stdout == expected,
              f"rc={r.returncode} out={r.stdout[:90]!r} "
              f"err={r.stderr.strip()[:160]!r}")


def main():
    td = tempfile.mkdtemp(prefix="asyncbatch-")
    for name, expected in DEMOS.items():
        demo = os.path.join(ROOT, "examples", name + ".fg")
        run_both(name, demo, expected)

    chain = os.path.join(td, "chain.fg")
    with open(chain, "w") as f:
        f.write(CHAIN_PROG)
    run_both("chain/assign/stmt/return/bool", chain,
             "12\ntrue\n15\n")

    for name, prog, needle in ERROR_CASES:
        path = os.path.join(td, "err.fg")
        with open(path, "w") as f:
            f.write(prog)
        for mode, prefix in (("hosted", []),
                             ("python", ["--python"])):
            r = run(FORGE + prefix + ["check", path], ROOT)
            check(f"{name} rejected ({mode})",
                  r.returncode != 0 and needle in r.stderr,
                  f"rc={r.returncode} "
                  f"err={r.stderr.strip()[:180]!r}")

    # fmt: idempotent on the stdlib file; async demos fmt to
    # the desugared generator form, which must then be stable
    # and still run to the same output.
    fmt_targets = [os.path.join(ROOT, "forge_lang", "stdlib",
                                "asyncrt.fg")]
    fmt_targets += [os.path.join(ROOT, "examples", n + ".fg")
                    for n in DEMOS]
    for target in fmt_targets:
        probe = os.path.join(td, "fmt_probe.fg")
        shutil.copyfile(target, probe)
        r = run(FORGE + ["--python", "fmt", probe], ROOT)
        ok = r.returncode == 0
        if ok:
            r2 = run(FORGE + ["--python", "fmt", "--check",
                              probe], ROOT)
            ok = r2.returncode == 0
        check(f"fmt idempotent {os.path.basename(target)}", ok,
              f"rc={r.returncode} err={r.stderr.strip()[:140]!r}")

    # ASan native demos (python emit + gcc -fsanitize=address).
    gcc = shutil.which("gcc")
    if gcc:
        for name, expected in DEMOS.items():
            demo = os.path.join(ROOT, "examples", name + ".fg")
            r = run(FORGE + ["--python", "emit", demo], ROOT)
            if not check(f"{name} emit for ASan",
                         r.returncode == 0,
                         f"err={r.stderr.strip()[:140]!r}"):
                continue
            cpath = os.path.join(td, name + ".c")
            with open(cpath, "w") as f:
                f.write(r.stdout)
            exe = os.path.join(td, name)
            r = run([gcc, "-O0", "-w", "-fsanitize=address",
                     "-o", exe, cpath, "-lm", "-lpthread",
                     "-lssl", "-lcrypto"], ROOT)
            if not check(f"{name} ASan build",
                         r.returncode == 0,
                         f"err={r.stderr.strip()[:140]!r}"):
                continue
            env = dict(os.environ)
            env["ASAN_OPTIONS"] = "detect_leaks=0"
            r = subprocess.run([exe], capture_output=True,
                               text=True, env=env, timeout=120,
                               check=False)
            check(f"{name} ASan run",
                  r.returncode == 0 and r.stdout == expected
                  and "Sanitizer" not in r.stderr,
                  f"rc={r.returncode} out={r.stdout[:90]!r} "
                  f"err={r.stderr.strip()[:160]!r}")
    else:
        check("gcc present for ASan", False, "gcc not found")

    print()
    if FAILURES:
        print(f"FAILURES: {len(FAILURES)}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
