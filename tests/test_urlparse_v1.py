"""Fragment-aware URL parsing v1 (tests/test_urlparse_v1.py). Pure
Qasida in forge_lang/stdlib/urlparse.fg: builds on url.fg (which
owns scheme/host/port/path/query parsing, build, encode and
decode without fragments) and adds the fragment, query pairs as
a flat [key, value, ...] list, and query-string encoding from
pairs. v1 limits: query values must not contain '=' (split takes
the first segment), no userinfo.
All expected values were hand-computed before the first Qasida run; the demo
output was cross-checked against the independent Python replica in
~/workspace/blackmoon-iso/daily-20261206/replica_libs06.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "urlparse.fg";\n'

DEMO_EXPECTED = 'https\nexample.com\n8080\n/a/b\nx=1&y=hello%20world\nsec-2\n4\nhello%20world\nhello world\nq=a%20b&n=2\nhttps://example.com:8080/a/b?x=1&y=hello%20world#sec-2\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('no fragment, no port, round-trip build', 'import "urlparse.fg";\nfn main() {\n  let p: UrlParts = up_parse("http://x.test/p?q=1");\n  println(p.scheme);\n  println(p.host);\n  println(p.port);\n  println(p.path);\n  println(p.query);\n  println(up_fragment(p));\n  println(up_build(p));\n}\n', 'http\nx.test\n0\n/p\nq=1\n\nhttp://x.test/p?q=1\n'), ('no query or fragment at all', 'import "urlparse.fg";\nfn main() {\n  let p: UrlParts = up_parse("https://h.test/a/b");\n  println(p.scheme);\n  println(p.host);\n  println(p.port);\n  println(p.path);\n  println(len(up_query_pairs(p.query)));\n  println(up_build(p));\n}\n', 'https\nh.test\n0\n/a/b\n0\nhttps://h.test/a/b\n'), ('empty query string encodes empty; bare keys get empty values', 'import "urlparse.fg";\nfn main() {\n  println(len(up_encode_query([])));\n  println(len(up_query_pairs("k=")));\n  println(up_query_get(up_query_pairs("k="), "k"));\n  println(len(up_query_pairs("flag")));\n}\n', '0\n2\n\n2\n')]

# The urlparse API reports some errors by fail() (or the compiler
# rejects the program); the check is only that the run fails.
FAIL_CASES = [('odd pair list fails to encode', 'import "urlparse.fg";\nfn main() {\n  println(up_encode_query(["only"]));\n}\n'), ('three-element pair list fails to encode', 'import "urlparse.fg";\nfn main() {\n  println(up_encode_query(["a", "b", "c"]));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "urlparse_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"urlparse demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"urlparse demo ({mode})")
    if not check("urlparse demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("urlparse demo parity")
    for name, prog, expected in OK_CASES:
        for mode, prefix in MODES:
            with tempfile.NamedTemporaryFile("w", suffix=".fg",
                                            delete=False, dir=ROOT) as f:
                f.write(prog)
                path = f.name
            try:
                r = run([sys.executable, os.path.join(ROOT, "forge.py")] +
                        prefix + ["run", path], ROOT)
                ok = r.returncode == 0 and r.stdout == expected
                if not check(f"{name} ({mode})", ok,
                             f"(rc={r.returncode} out={r.stdout!r} "
                             f"err={r.stderr[:200]!r})"):
                    failures.append(f"{name} ({mode})")
            finally:
                os.unlink(path)
    for name, prog in FAIL_CASES:
        for mode, prefix in MODES:
            with tempfile.NamedTemporaryFile("w", suffix=".fg",
                                            delete=False, dir=ROOT) as f:
                f.write(prog)
                path = f.name
            try:
                r = run([sys.executable, os.path.join(ROOT, "forge.py")] +
                        prefix + ["run", path], ROOT)
                ok = r.returncode != 0
                if not check(f"{name} ({mode})", ok,
                             f"(rc={r.returncode} out={r.stdout!r} "
                             f"err={r.stderr[:200]!r})"):
                    failures.append(f"{name} ({mode})")
            finally:
                os.unlink(path)
    # fmt idempotent on both new files.
    for rel in ("forge_lang/stdlib/urlparse.fg", "examples/urlparse_demo.fg"):
        p = os.path.join(ROOT, rel)
        rf = run([sys.executable, os.path.join(ROOT, "forge.py"),
                  "fmt", p], ROOT)
        if not check(f"fmt runs ({rel})", rf.returncode == 0,
                     rf.stderr.strip()):
            failures.append(f"fmt runs ({rel})")
            continue
        rf2 = run([sys.executable, os.path.join(ROOT, "forge.py"),
                   "fmt", "--check", p], ROOT)
        if not check(f"fmt idempotent ({rel})", rf2.returncode == 0,
                     rf2.stderr.strip()):
            failures.append(f"fmt idempotent ({rel})")
    # ASan: the demo runs clean.
    with tempfile.TemporaryDirectory() as td:
        c_path = os.path.join(td, "urlparse.c")
        bin_path = os.path.join(td, "urlparse_asan")
        r = run([sys.executable, os.path.join(ROOT, "forge.py"), "emit",
                 demo], ROOT)
        with open(c_path, "w") as f:
            f.write(r.stdout)
        cc = run(["cc", "-g", "-fsanitize=address", "-o", bin_path, c_path,
                  "-lssl", "-lcrypto", "-lm"], ROOT)
        if cc.returncode != 0:
            check("ASan build", False, f"(cc err={cc.stderr[:300]!r})")
            failures.append("ASan build")
        else:
            r = run([bin_path], ROOT)
            ok = (r.returncode == 0 and r.stdout == DEMO_EXPECTED
                  and "ERROR" not in r.stderr)
            if not check("ASan run clean", ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:300]!r})"):
                failures.append("ASan run")
    if failures:
        print(f"FAILURES: {len(failures)}: {failures}")
        return 1
    total = 18
    print(f"ALL PASS ({total} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
