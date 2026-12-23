"""Top-500 #322 extension: semver prerelease + unions + wildcards v1
(tests/test_semver3_v1.py).

forge_lang/stdlib/semver3.fg extends semver.fg / semver2.fg past the
documented v1 limits: prerelease identifiers and build metadata,
full precedence including prerelease (build metadata ignored),
"||" unions and "1.x" / "1.2.x" / "1.*" wildcards.

Every expected value was hand-computed from semver 2.0.0 section 11
before the first Qasida run — in particular the canonical chain
1.0.0-alpha < 1.0.0-alpha.1 < 1.0.0-alpha.beta < 1.0.0-beta <
1.0.0-beta.2 < 1.0.0-beta.11 < 1.0.0-rc.1 < 1.0.0 (numeric 2 < 11,
not lexical; numeric identifiers sort before alphanumeric ones).

fmt note: `forge.py fmt` strips ALL `//` comments, so this test
formats TEMPORARY copies of the new files (never the real ones)
and checks the formatted copy is --check clean and differs from
the original only in comment lines.
"""

import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

ENV_HOSTED = {k: v for k, v in os.environ.items()
              if k != "QASIDA_COMPILER"}
ENV_PYTHON = dict(os.environ, QASIDA_COMPILER="python")
COMPILERS = [("hosted", ENV_HOSTED), ("python", ENV_PYTHON)]

IMP = 'import "semver3.fg";\n'

DEMO_EXPECTED = (
    "pre 1.2.3-alpha.1+build.5:\n"
    "alpha\n1\n"
    "build 1.2.3-alpha.1+build.5:\n"
    "build.5\n"
    "pre-len 1.2.3:\n0\n"
    "build 1.2.3:\n[]\n"
    "cmp-pre alpha vs release:\n-1\n"
    "cmp 1.2.3-alpha vs 1.2.3:\n-1\n"
    "chain:\n-1\n-1\n-1\n-1\n-1\n-1\n-1\n"
    "build ignored 1.0.0+build vs 1.0.0:\n0\n"
    "union 1.5.0:\ntrue\n"
    "union 2.5.0:\nfalse\n"
    "union 3.1.0:\ntrue\n"
    "wildcard 1.2.9 vs 1.2.x:\ntrue\n"
    "wildcard 1.3.0 vs 1.2.x:\nfalse\n"
    "wildcard 1.9.9 vs 1.x:\ntrue\n"
    "wildcard 2.0.0 vs 1.x:\nfalse\n"
)

# (name, program, expected stdout) — must run clean under both compilers.
OK_CASES = [
    ("prerelease parse incl. spec example",
     IMP + "fn main() {\n"
     "  for part in sv3_parse_prerelease(\"1.0.0-x.7.z.92\") {\n"
     "    println(part);\n"
     "  }\n"
     "  for part in sv3_parse_prerelease(\"1.0.0-alpha+001\") {\n"
     "    println(part);\n"
     "  }\n"
     "  println(len(sv3_parse_prerelease(\"1.0.0\")));\n}\n",
     "x\n7\nz\n92\nalpha\n0\n"),
    ("build parse incl. hyphenated build",
     IMP + "fn main() {\n"
     "  println(sv3_parse_build(\"1.0.0+21AF26D3-117B344092BD\"));\n"
     "  println(sv3_parse_build(\"1.0.0-alpha+001\"));\n"
     "  println(\"[\" + sv3_parse_build(\"1.0.0\") + \"]\");\n}\n",
     "21AF26D3-117B344092BD\n001\n[]\n"),
    ("cmp_pre rules: empty, numeric, prefix",
     IMP + "fn main() {\n"
     "  println(sv3_cmp_pre(\"\", \"\"));\n"
     "  println(sv3_cmp_pre(\"\", \"alpha\"));\n"
     "  println(sv3_cmp_pre(\"beta.2\", \"beta.11\"));\n"
     "  println(sv3_cmp_pre(\"1\", \"alpha\"));\n"
     "  println(sv3_cmp_pre(\"alpha\", \"1\"));\n"
     "  println(sv3_cmp_pre(\"alpha.1\", \"alpha\"));\n"
     "  println(sv3_cmp_pre(\"alpha\", \"alpha\"));\n}\n",
     "0\n1\n-1\n-1\n1\n1\n0\n"),
    ("compare: core precedence, v prefix, build ignored",
     IMP + "fn main() {\n"
     "  println(sv3_compare(\"2.0.0\", \"1.9.9\"));\n"
     "  println(sv3_compare(\"1.0.0\", \"1.0.0\"));\n"
     "  println(sv3_compare(\"v1.2.3\", \"1.2.3\"));\n"
     "  println(sv3_compare(\"1.0.0-alpha+001\", \"1.0.0-alpha\"));\n"
     "  println(sv3_compare(\"1.0.0-rc.1\", \"1.0.0-beta.11\"));\n"
     "  println(sv3_compare(\"1.0.0-alpha\", \"1.0.0-alpha.1\"));\n}\n",
     "1\n0\n0\n0\n1\n-1\n"),
    ("union: prerelease branch, bare branches, 3-part branch",
     IMP + "fn main() {\n"
     "  println(sv3_satisfies_union(\"1.0.0-alpha\", \">=1.0.0-alpha <1.0.0\"));\n"
     "  println(sv3_satisfies_union(\"1.0.0-beta\", \">=1.0.0-alpha <1.0.0\"));\n"
     "  println(sv3_satisfies_union(\"1.0.0\", \">=1.0.0-alpha <1.0.0\"));\n"
     "  println(sv3_satisfies_union(\"1.2.3\", \"1.2.3 || 2.0.0\"));\n"
     "  println(sv3_satisfies_union(\"2.0.1\", \"1.2.3 || 2.0.0\"));\n"
     "  println(sv3_satisfies_union(\"1.5.0\", \">=1.0.0 <2.0.0 <=1.5.0\"));\n"
     "  println(sv3_satisfies_union(\"1.6.0\", \">=1.0.0 <2.0.0 <=1.5.0\"));\n}\n",
     "true\ntrue\nfalse\ntrue\nfalse\ntrue\nfalse\n"),
    ("wildcard forms incl. star and major-only",
     IMP + "fn main() {\n"
     "  println(sv3_satisfies_wildcard(\"1.2.3\", \"1.*\"));\n"
     "  println(sv3_satisfies_wildcard(\"1.2.3\", \"1.2.*\"));\n"
     "  println(sv3_satisfies_wildcard(\"1.2.3\", \"2.x\"));\n"
     "  println(sv3_satisfies_wildcard(\"1.2.3\", \"1.2.3\"));\n"
     "  println(sv3_satisfies_wildcard(\"1.2.4\", \"1.2.3\"));\n"
     "  println(sv3_satisfies_wildcard(\"1.2.3\", \"1\"));\n"
     "  println(sv3_satisfies_wildcard(\"0.5.0\", \"x\"));\n}\n",
     "true\ntrue\nfalse\ntrue\nfalse\ntrue\ntrue\n"),
]


def run(args, cwd, env):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=env, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def strip_comments(path):
    with open(path) as f:
        # fmt strips // comments and the blank line after a header
        # block; neither is code, so both are ignored here.
        return [ln for ln in f
                if not ln.lstrip().startswith("//") and ln.strip() != ""]


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "semver3_demo.fg")
    for cname, env in COMPILERS:
        r = run([sys.executable, os.path.join(ROOT, "forge.py"), "run",
                 demo], ROOT, env)
        if not check(f"semver3 demo ({cname})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"semver3 demo ({cname})")
    for name, prog, expected in OK_CASES:
        for cname, env in COMPILERS:
            with tempfile.NamedTemporaryFile("w", suffix=".fg",
                                            delete=False, dir=ROOT) as f:
                f.write(prog)
                path = f.name
            try:
                r = run([sys.executable, os.path.join(ROOT, "forge.py"),
                         "run", path], ROOT, env)
                ok = r.returncode == 0 and r.stdout == expected
                if not check(f"{name} ({cname})", ok,
                             f"(rc={r.returncode} out={r.stdout!r} "
                             f"err={r.stderr[:200]!r})"):
                    failures.append(f"{name} ({cname})")
            finally:
                os.unlink(path)
    # fmt idempotent on temp copies of both new files (fmt strips //
    # comments, so the real files keep their headers; the copy must
    # be --check clean and differ only in comment lines).
    for rel in ("forge_lang/stdlib/semver3.fg", "examples/semver3_demo.fg"):
        with tempfile.TemporaryDirectory() as td:
            copy = os.path.join(td, os.path.basename(rel))
            shutil.copy(os.path.join(ROOT, rel), copy)
            rf = run([sys.executable, os.path.join(ROOT, "forge.py"),
                      "fmt", copy], ROOT, ENV_HOSTED)
            if not check(f"fmt runs ({rel})", rf.returncode == 0,
                         rf.stderr.strip()):
                failures.append(f"fmt runs ({rel})")
                continue
            rf2 = run([sys.executable, os.path.join(ROOT, "forge.py"),
                       "fmt", "--check", copy], ROOT, ENV_HOSTED)
            if not check(f"fmt idempotent ({rel})", rf2.returncode == 0,
                         rf2.stderr.strip()):
                failures.append(f"fmt idempotent ({rel})")
                continue
            before = strip_comments(os.path.join(ROOT, rel))
            after = strip_comments(copy)
            if not check(f"fmt code unchanged ({rel})", before == after):
                failures.append(f"fmt code unchanged ({rel})")
    # ASan: the demo runs clean.
    with tempfile.TemporaryDirectory() as td:
        c_path = os.path.join(td, "semver3.c")
        bin_path = os.path.join(td, "semver3_asan")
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
                  and "ERROR: AddressSanitizer" not in r.stderr)
            if not check("ASan run clean", ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:300]!r})"):
                failures.append("ASan run")
    if failures:
        print(f"FAILURES: {len(failures)}: {failures}")
        return 1
    total = 2 + 2 * len(OK_CASES) + 6 + 1
    print(f"ALL PASS ({total} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
