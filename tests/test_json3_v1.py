"""Top-500 json3: JSON \\u escapes + duplicate-key detection
(tests/test_json3_v1.py). forge_lang/stdlib/json3.fg extends json2.fg:
\\uXXXX decodes for 0x0020-0x007E via a 95-char lookup table, anything
else fails; j3_has_dup / j3_dup_keys / j3_get_all expose duplicate keys
(first match still wins in j2_get). Every expected value was
hand-computed before the first Qasida run. Each case runs under BOTH
compilers (hosted default and QASIDA_COMPILER=python) and must match.
fmt is run on TEMP COPIES only (forge.py fmt strips // comments), and
the real files are verified byte-identical afterwards.
"""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

ENV_HOSTED = {k: v for k, v in os.environ.items()
              if k != "QASIDA_COMPILER"}
ENV_PY = dict(os.environ, QASIDA_COMPILER="python")

IMP = 'import "json3.fg";\n'

DEMO_EXPECTED = ("A ~\n7\ntrue\na\nx\n2\n1\n3\n2\n1\n2\nfalse\n0\n"
                 "{\"a\":1,\"b\":{\"x\":1,\"x\":2},\"a\":3}\n")

# (name, program, expected stdout) — must run clean under both compilers.
OK_CASES = [
    ("\\u endpoints and middle: ! A ~",
     IMP + "fn main() -> int {\n"
     "  let p: JParse = j3_parse(\"\\\"\\\\u0021\\\\u0041\\\\u007E\\\"\");\n"
     "  println(j2_str(p.doc, p.root));\n"
     "  return 0;\n}\n",
     "!A~\n"),
    ("\\u0022 quote and \\u005C backslash decode, generate re-escapes",
     IMP + "fn main() -> int {\n"
     "  let p: JParse = j3_parse(\"\\\"\\\\u0022\\\\u005C\\\"\");\n"
     "  println(j2_generate(p.doc, p.root));\n"
     "  return 0;\n}\n",
     '"\\"\\\\"\n'),
    ("mixed text, \\u and standard escapes in one string",
     IMP + "fn main() -> int {\n"
     "  let p: JParse = j3_parse(\"\\\"a\\\\u0042c\\\\n\\\\u007E\\\"\");\n"
     "  println(j2_str(p.doc, p.root));\n"
     "  return 0;\n}\n",
     "aBc\n~\n"),
    ("standard escapes round-trip exactly like j2",
     IMP + "fn main() -> int {\n"
     "  let p: JParse = j3_parse(\"\\\"a\\\\\\\"b\\\\\\\\c\\\\/d\\\\ne\\\\tf\\\\rg\\\"\");\n"
     "  println(j2_generate(p.doc, p.root));\n"
     "  return 0;\n}\n",
     '"a\\"b\\\\c/d\\ne\\tf\\rg"\n'),
    ("duplicate key in a nested object only",
     IMP + "fn main() -> int {\n"
     "  let p: JParse = j3_parse(\"{\\\"o\\\": {\\\"k\\\": 1, \\\"k\\\": 2}}\");\n"
     "  let d: JDoc = p.doc;\n"
     "  println(j3_has_dup(d));\n"
     "  let ks: [str] = j3_dup_keys(d);\n"
     "  println(ks[0]);\n"
     "  let o: int = j2_get(d, p.root, \"o\");\n"
     "  let ids: [int] = j3_get_all(d, o, \"k\");\n"
     "  println(len(ids));\n"
     "  for id in ids {\n"
     "    println(j2_num(d, id));\n"
     "  }\n"
     "  return 0;\n}\n",
     "true\nk\n2\n1\n2\n"),
    ("triple duplicate: one key listed once, all three values found",
     IMP + "fn main() -> int {\n"
     "  let p: JParse = j3_parse(\"{\\\"a\\\": 1, \\\"a\\\": 2, \\\"a\\\": 3}\");\n"
     "  let d: JDoc = p.doc;\n"
     "  println(j3_has_dup(d));\n"
     "  println(len(j3_dup_keys(d)));\n"
     "  let ks: [str] = j3_dup_keys(d);\n"
     "  println(ks[0]);\n"
     "  let ids: [int] = j3_get_all(d, p.root, \"a\");\n"
     "  println(len(ids));\n"
     "  for id in ids {\n"
     "    println(j2_num(d, id));\n"
     "  }\n"
     "  return 0;\n}\n",
     "true\n1\na\n3\n1\n2\n3\n"),
    ("no dups incl. empty object/array; missing key gives empty list",
     IMP + "fn main() -> int {\n"
     "  let p: JParse = j3_parse(\"{\\\"a\\\": {}, \\\"b\\\": []}\");\n"
     "  let d: JDoc = p.doc;\n"
     "  println(j3_has_dup(d));\n"
     "  println(len(j3_dup_keys(d)));\n"
     "  println(len(j3_get_all(d, p.root, \"zz\")));\n"
     "  return 0;\n}\n",
     "false\n0\n0\n"),
    ("j3_parse matches j2 on plain JSON (round-trip generate)",
     IMP + "fn main() -> int {\n"
     "  let p: JParse = j3_parse(\"{\\\"name\\\": \\\"Ada\\\", \\\"age\\\": 36, \\\"pi\\\": 3.14, \\\"ok\\\": true, \\\"tags\\\": [\\\"a\\\", \\\"b\\\"], \\\"none\\\": null}\");\n"
     "  println(j2_generate(p.doc, p.root));\n"
     "  return 0;\n}\n",
     '{"name":"Ada","age":36,"pi":3.14,"ok":true,"tags":["a","b"],"none":null}\n'),
]

# (name, program, expected stderr substring) — must fail under both.
FAIL_CASES = [
    ("\\u00E9 out of range fails",
     IMP + "fn main() -> int {\n"
     "  let p: JParse = j3_parse(\"\\\"\\\\u00E9\\\"\");\n"
     "  println(\"unreached\");\n"
     "  return 0;\n}\n",
     "out of range"),
    ("\\u001F control char fails",
     IMP + "fn main() -> int {\n"
     "  let p: JParse = j3_parse(\"\\\"\\\\u001F\\\"\");\n"
     "  println(\"unreached\");\n"
     "  return 0;\n}\n",
     "out of range"),
    ("surrogate \\uD83D fails (no surrogate pairs in v1)",
     IMP + "fn main() -> int {\n"
     "  let p: JParse = j3_parse(\"\\\"\\\\uD83D\\\"\");\n"
     "  println(\"unreached\");\n"
     "  return 0;\n}\n",
     "out of range"),
    ("\\b still fails, matching j2 (no \\b/\\f in v1)",
     IMP + "fn main() -> int {\n"
     "  let p: JParse = j3_parse(\"\\\"a\\\\bb\\\"\");\n"
     "  println(\"unreached\");\n"
     "  return 0;\n}\n",
     "bad escape"),
    ("short \\u escape fails",
     IMP + "fn main() -> int {\n"
     "  let p: JParse = j3_parse(\"\\\"\\\\u04\\\"\");\n"
     "  println(\"unreached\");\n"
     "  return 0;\n}\n",
     "short"),
]


def run(args, cwd, env):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=env, check=False)


def md5(path):
    with open(path, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def run_fg(path, env):
    return run([sys.executable, os.path.join(ROOT, "forge.py"),
                "run", path], ROOT, env)


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "json3_demo.fg")
    lib = os.path.join(ROOT, "forge_lang", "stdlib", "json3.fg")
    before = {demo: md5(demo), lib: md5(lib)}
    # Demo under both compilers; stdout must be byte-identical.
    demo_md5 = {}
    demo_ok = True
    for label, env in (("hosted", ENV_HOSTED), ("python", ENV_PY)):
        r = run_fg(demo, env)
        demo_md5[label] = hashlib.md5(r.stdout.encode()).hexdigest()
        if not (r.returncode == 0 and r.stdout == DEMO_EXPECTED):
            demo_ok = False
            print(f"  demo {label}: rc={r.returncode} "
                  f"out={r.stdout!r} err={r.stderr[:200]!r}")
    if demo_md5["hosted"] != demo_md5["python"]:
        demo_ok = False
    if not check("json3 demo (both compilers, byte-identical)",
                 demo_ok,
                 f"(md5 hosted={demo_md5['hosted']} "
                 f"python={demo_md5['python']})"):
        failures.append("json3 demo")
    for name, prog, expected in OK_CASES:
        with tempfile.NamedTemporaryFile("w", suffix=".fg", delete=False,
                                        dir=ROOT) as f:
            f.write(prog)
            path = f.name
        try:
            ok = True
            for label, env in (("hosted", ENV_HOSTED), ("python", ENV_PY)):
                r = run_fg(path, env)
                if not (r.returncode == 0 and r.stdout == expected):
                    ok = False
                    print(f"  {name} [{label}]: rc={r.returncode} "
                          f"out={r.stdout!r} err={r.stderr[:200]!r}")
            if not check(name, ok):
                failures.append(name)
        finally:
            os.unlink(path)
    for name, prog, needle in FAIL_CASES:
        with tempfile.NamedTemporaryFile("w", suffix=".fg", delete=False,
                                        dir=ROOT) as f:
            f.write(prog)
            path = f.name
        try:
            ok = True
            for label, env in (("hosted", ENV_HOSTED), ("python", ENV_PY)):
                r = run_fg(path, env)
                if r.returncode == 0 or needle not in r.stderr:
                    ok = False
                    print(f"  {name} [{label}]: rc={r.returncode} "
                          f"out={r.stdout!r} err={r.stderr[:200]!r}")
            if not check(name, ok):
                failures.append(name)
        finally:
            os.unlink(path)
    # fmt idempotent on TEMP COPIES only (fmt strips // comments).
    for rel in ("forge_lang/stdlib/json3.fg", "examples/json3_demo.fg"):
        p = os.path.join(ROOT, rel)
        with tempfile.TemporaryDirectory() as td:
            copy = os.path.join(td, os.path.basename(p))
            shutil.copy(p, copy)
            rf = run([sys.executable, os.path.join(ROOT, "forge.py"),
                      "fmt", copy], ROOT, ENV_HOSTED)
            if not check(f"fmt runs ({rel})", rf.returncode == 0,
                         rf.stderr.strip()):
                failures.append(f"fmt runs ({rel})")
                continue
            m1 = md5(copy)
            rf2 = run([sys.executable, os.path.join(ROOT, "forge.py"),
                       "fmt", copy], ROOT, ENV_HOSTED)
            ok = rf2.returncode == 0 and md5(copy) == m1
            rf3 = run([sys.executable, os.path.join(ROOT, "forge.py"),
                       "fmt", "--check", copy], ROOT, ENV_HOSTED)
            ok = ok and rf3.returncode == 0
            if not check(f"fmt idempotent ({rel})", ok,
                         rf3.stderr.strip()):
                failures.append(f"fmt idempotent ({rel})")
    # Real files must be byte-identical to before the test ran.
    after = {demo: md5(demo), lib: md5(lib)}
    if not check("real .fg files byte-identical (no in-place fmt)",
                 after == before):
        failures.append("real files unchanged")
    # ASan: the demo runs clean.
    with tempfile.TemporaryDirectory() as td:
        c_path = os.path.join(td, "json3.c")
        bin_path = os.path.join(td, "json3_asan")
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
    print(f"ALL PASS ({1 + len(OK_CASES) + len(FAIL_CASES) + 4 + 1 + 1} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
