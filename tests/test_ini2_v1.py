"""Top-500 ini2 extension: last-wins lookup, typed getters, section/key
listing (tests/test_ini2_v1.py). Library in forge_lang/stdlib/ini2.fg,
built on ini.fg (Ini, ini_parse). Every expected value was hand-computed
before the first Qasida run; the demo expected output was verified by hand
against ini.fg's storage (keys stored as "section.key", top-level keys
bare, first occurrence wins in ini_get).

NOTE on fmt: `forge.py fmt` strips ALL `//` comments, so it must never run
on forge_lang/stdlib/ini2.fg in place (its header documents the API).
The fmt checks below therefore run on a temp copy and assert the copy is
fmt-stable and differs from the original only by stripped comments.
examples/ini2_demo.fg has no comments and is checked in place.
"""

import hashlib
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

ENV_PY = dict(os.environ, QASIDA_COMPILER="python")
ENV_HOSTED = {k: v for k, v in os.environ.items()
              if k != "QASIDA_COMPILER"}

IMP = 'import "ini2.fg";\n'

DEMO_EXPECTED = ("first port:\n8080\nlast port:\n9090\nint port:\n9090\n"
                 "int db port:\n5432\nint missing:\n42\nint garbage:\n7\n"
                 "float ratio:\n2.25\nfloat missing:\n0.5\nfloat garbage:\n9.5\n"
                 "bool debug:\ntrue\nbool enabled:\nfalse\nbool missing:\ntrue\n"
                 "bool garbage:\nfalse\nsections:\napp\ndb\napp keys:\nname\n"
                 "port\ndebug\nratio\nbadint\ndb keys:\nhost\nport\nenabled\n"
                 "top keys:\ntitle\n")

# (name, program, expected stdout) — must run clean under BOTH compilers.
OK_CASES = [
    ("last-wins incl. top-level key and missing key",
     IMP + "fn main() {\n"
     "  let cfg: Ini = ini_parse(\"mode = fast\\n[a]\\nx = 1\\nx = 2\\n[b]\\nx = 9\\n\");\n"
     "  println(i2_get_last(cfg, \"\", \"mode\"));\n"
     "  println(i2_get_last(cfg, \"a\", \"x\"));\n"
     "  println(i2_get_last(cfg, \"b\", \"x\"));\n"
     "  println(\"[\" + i2_get_last(cfg, \"a\", \"nope\") + \"]\");\n"
     "  println(\"[\" + i2_get_last(cfg, \"zz\", \"x\") + \"]\");\n}\n",
     "fast\n2\n9\n[]\n[]\n"),
    ("int getter: signs, leading zeros, garbage, empty, float text",
     IMP + "fn main() {\n"
     "  let cfg: Ini = ini_parse(\"[n]\\na = -42\\nb = +7\\nc = 007\\nd = 12x\\ne = \\nf = 3.5\\n\");\n"
     "  println(i2_get_int(cfg, \"n\", \"a\", 0));\n"
     "  println(i2_get_int(cfg, \"n\", \"b\", 0));\n"
     "  println(i2_get_int(cfg, \"n\", \"c\", 0));\n"
     "  println(i2_get_int(cfg, \"n\", \"d\", 99));\n"
     "  println(i2_get_int(cfg, \"n\", \"e\", 99));\n"
     "  println(i2_get_int(cfg, \"n\", \"f\", 99));\n"
     "  println(i2_get_int(cfg, \"n\", \"zz\", 99));\n}\n",
     "-42\n7\n7\n99\n99\n99\n99\n"),
    ("float getter: exponent, .5, 1., bad spellings, plain int",
     IMP + "fn main() {\n"
     "  let cfg: Ini = ini_parse(\"[n]\\na = 1.5e3\\nb = .5\\nc = 1.\\nd = 1.2.3\\ne = nan\\nf = -2.5\\ng = 10\\n\");\n"
     "  println(i2_get_float(cfg, \"n\", \"a\", 0.0));\n"
     "  println(i2_get_float(cfg, \"n\", \"b\", 0.0));\n"
     "  println(i2_get_float(cfg, \"n\", \"c\", 0.0));\n"
     "  println(i2_get_float(cfg, \"n\", \"d\", 8.5));\n"
     "  println(i2_get_float(cfg, \"n\", \"e\", 8.5));\n"
     "  println(i2_get_float(cfg, \"n\", \"f\", 0.0));\n"
     "  println(i2_get_float(cfg, \"n\", \"g\", 0.0));\n}\n",
     "1500\n0.5\n1\n8.5\n8.5\n-2.5\n10\n"),
    ("bool getter: all spellings, garbage and missing take default",
     IMP + "fn main() {\n"
     "  let cfg: Ini = ini_parse(\"[b]\\nt1 = TRUE\\nt2 = Yes\\nt3 = ON\\nt4 = 1\\nf1 = FALSE\\nf2 = No\\nf3 = OFF\\nf4 = 0\\ng = maybe\\n\");\n"
     "  println(i2_get_bool(cfg, \"b\", \"t1\", false));\n"
     "  println(i2_get_bool(cfg, \"b\", \"t2\", false));\n"
     "  println(i2_get_bool(cfg, \"b\", \"t3\", false));\n"
     "  println(i2_get_bool(cfg, \"b\", \"t4\", false));\n"
     "  println(i2_get_bool(cfg, \"b\", \"f1\", true));\n"
     "  println(i2_get_bool(cfg, \"b\", \"f2\", true));\n"
     "  println(i2_get_bool(cfg, \"b\", \"f3\", true));\n"
     "  println(i2_get_bool(cfg, \"b\", \"f4\", true));\n"
     "  println(i2_get_bool(cfg, \"b\", \"g\", true));\n"
     "  println(i2_get_bool(cfg, \"b\", \"g\", false));\n"
     "  println(i2_get_bool(cfg, \"b\", \"zz\", true));\n}\n",
     "true\ntrue\ntrue\ntrue\nfalse\nfalse\nfalse\nfalse\ntrue\nfalse\ntrue\n"),
    ("sections: first-seen order, deduped, dotted section; keys deduped",
     IMP + "fn main() {\n"
     "  let cfg: Ini = ini_parse(\"[app]\\na = 1\\n[db]\\nb = 2\\n[app]\\nc = 3\\n[a.b]\\nd = 4\\n[db]\\ne = 5\\n\");\n"
     "  for s in i2_sections(cfg) {\n"
     "    println(s);\n"
     "  }\n"
     "  println(\"--\");\n"
     "  for k in i2_keys_in(cfg, \"app\") {\n"
     "    println(k);\n"
     "  }\n"
     "  println(\"--\");\n"
     "  for k in i2_keys_in(cfg, \"a.b\") {\n"
     "    println(k);\n"
     "  }\n"
     "  println(\"--\");\n"
     "  println(len(i2_keys_in(cfg, \"zz\")));\n"
     "  println(len(i2_sections(cfg)));\n}\n",
     "app\ndb\na.b\n--\na\nc\n--\nd\n--\n0\n3\n"),
    ("empty doc and top-level keys",
     IMP + "fn main() {\n"
     "  let cfg: Ini = ini_parse(\"\");\n"
     "  println(\"[\" + i2_get_last(cfg, \"a\", \"x\") + \"]\");\n"
     "  println(i2_get_int(cfg, \"a\", \"x\", 5));\n"
     "  println(i2_get_float(cfg, \"a\", \"x\", 2.5));\n"
     "  println(i2_get_bool(cfg, \"a\", \"x\", true));\n"
     "  println(len(i2_sections(cfg)));\n"
     "  println(len(i2_keys_in(cfg, \"a\")));\n"
     "  let cfg2: Ini = ini_parse(\"k1 = v\\nk2 = w\\n[s]\\nk1 = x\\n\");\n"
     "  for k in i2_keys_in(cfg2, \"\") {\n"
     "    println(k);\n"
     "  }\n"
     "  println(len(i2_keys_in(cfg2, \"s\")));\n}\n",
     "[]\n5\n2.5\ntrue\n0\n0\nk1\nk2\n1\n"),
]


def run(args, cwd, env):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          env=env, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    nchecks = 0
    demo = os.path.join(ROOT, "examples", "ini2_demo.fg")
    for label, env in (("hosted", ENV_HOSTED), ("python", ENV_PY)):
        r = run([sys.executable, os.path.join(ROOT, "forge.py"), "run",
                 demo], ROOT, env)
        nchecks += 1
        if not check(f"ini2 demo ({label})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"ini2 demo ({label})")
    for name, prog, expected in OK_CASES:
        with tempfile.NamedTemporaryFile("w", suffix=".fg", delete=False,
                                        dir=ROOT) as f:
            f.write(prog)
            path = f.name
        try:
            for label, env in (("hosted", ENV_HOSTED),
                               ("python", ENV_PY)):
                r = run([sys.executable, os.path.join(ROOT, "forge.py"),
                         "run", path], ROOT, env)
                nchecks += 1
                if not check(f"{name} ({label})",
                             r.returncode == 0 and r.stdout == expected,
                             f"(rc={r.returncode} out={r.stdout!r} "
                             f"err={r.stderr[:200]!r})"):
                    failures.append(f"{name} ({label})")
        finally:
            os.unlink(path)
    # fmt: demo (no comments) checked in place; library checked on a
    # temp copy because fmt strips its // header comments.
    lib = os.path.join(ROOT, "forge_lang/stdlib/ini2.fg")
    with open(lib, "rb") as f:
        lib_before = f.read()
    lib_md5_before = hashlib.md5(lib_before).hexdigest()
    rf = run([sys.executable, os.path.join(ROOT, "forge.py"), "fmt",
              "--check", demo], ROOT, ENV_HOSTED)
    nchecks += 1
    if not check("fmt --check (ini2_demo.fg)", rf.returncode == 0,
                 rf.stderr.strip()):
        failures.append("fmt --check (ini2_demo.fg)")
    with tempfile.NamedTemporaryFile("w", suffix=".fg", delete=False,
                                    dir=ROOT) as f:
        f.write(lib_before.decode())
        copy_path = f.name
    try:
        rf = run([sys.executable, os.path.join(ROOT, "forge.py"), "fmt",
                  copy_path], ROOT, ENV_HOSTED)
        nchecks += 1
        if not check("fmt runs (ini2.fg copy)", rf.returncode == 0,
                     rf.stderr.strip()):
            failures.append("fmt runs (ini2.fg copy)")
        else:
            rf2 = run([sys.executable, os.path.join(ROOT, "forge.py"),
                       "fmt", "--check", copy_path], ROOT, ENV_HOSTED)
            nchecks += 1
            if not check("fmt idempotent (ini2.fg copy)",
                         rf2.returncode == 0, rf2.stderr.strip()):
                failures.append("fmt idempotent (ini2.fg copy)")
            with open(copy_path, "rb") as f:
                formatted = f.read().decode()
            stripped = "\n".join(
                ln for ln in lib_before.decode().split("\n")
                if not ln.startswith("//")).lstrip("\n")
            nchecks += 1
            if not check("fmt changes only comments (ini2.fg)",
                         formatted == stripped,
                         "(formatted copy differs from comment-stripped "
                         "original)"):
                failures.append("fmt changes only comments (ini2.fg)")
    finally:
        os.unlink(copy_path)
    with open(lib, "rb") as f:
        lib_after = f.read()
    nchecks += 1
    if not check("ini2.fg byte-identical after fmt checks",
                 lib_after == lib_before and
                 hashlib.md5(lib_after).hexdigest() == lib_md5_before):
        failures.append("ini2.fg byte-identical after fmt checks")
    # ASan: the demo runs clean.
    with tempfile.TemporaryDirectory() as td:
        c_path = os.path.join(td, "ini2.c")
        bin_path = os.path.join(td, "ini2_asan")
        r = run([sys.executable, os.path.join(ROOT, "forge.py"), "emit",
                 demo], ROOT, ENV_HOSTED)
        with open(c_path, "w") as f:
            f.write(r.stdout)
        cc = run(["cc", "-g", "-fsanitize=address", "-o", bin_path, c_path,
                  "-lssl", "-lcrypto", "-lm"], ROOT, ENV_HOSTED)
        nchecks += 1
        if cc.returncode != 0:
            check("ASan build", False, f"(cc err={cc.stderr[:300]!r})")
            failures.append("ASan build")
        else:
            check("ASan build", True)
            r = run([bin_path], ROOT, ENV_HOSTED)
            nchecks += 1
            ok = (r.returncode == 0 and r.stdout == DEMO_EXPECTED and
                  "ERROR: AddressSanitizer" not in r.stderr)
            if not check("ASan run clean", ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:300]!r})"):
                failures.append("ASan run")
    if failures:
        print(f"FAILURES: {len(failures)}: {failures}")
        return 1
    print(f"ALL PASS ({nchecks} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
