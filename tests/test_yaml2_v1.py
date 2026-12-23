"""Top-500 #222 extension: YAML flow style v1 (tests/test_yaml2_v1.py).
Flow collections in forge_lang/stdlib/yaml2.fg, built on yaml.fg's
flat ordered (dotted-path, raw-value) YamlDoc: "[a, b]" becomes
key[0]/key[1], "{k: v}" becomes key.k, one level of nesting is
supported ("a: {b: [1, 2]}" -> a.b[0]/a.b[1]), and plain block
lines are handled by yml_parse so mixed documents work. Empty
flow keeps the key with value "[]" / "{}" and yields no indexed
entries. Every expected value was hand-computed before the first
Qasida run. NOTE: `forge.py fmt` strips ALL `//` comments, so the
fmt checks below run on temp copies only and verify fmt changes
nothing but comments; the real files are never formatted in place.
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

IMP = 'import "yaml2.fg";\n'

DEMO_EXPECTED = ("fast\nsmall\nwith space\n1\n2\n1\n2\nqasida\n3\nsmall\n"
                 "1\n[]\n{}\n0\n3\nfast\nsmall\nwith space\npoint.x\n"
                 "point.y\n")

# (name, program, expected stdout) — must run clean under BOTH compilers.
OK_CASES = [
    ("flow list: single-quoted items, comma inside quotes does not split",
     IMP + "fn main() {\n"
     "  let doc: YamlDoc = y2_parse_flow(\"tags: ['a', 'b c', \\\"d,e\\\"]\");\n"
     "  println(\"[\" + yml_get(doc, \"tags[0]\") + \"]\");\n"
     "  println(\"[\" + yml_get(doc, \"tags[1]\") + \"]\");\n"
     "  println(\"[\" + yml_get(doc, \"tags[2]\") + \"]\");\n}\n",
     "[a]\n[b c]\n[d,e]\n"),
    ("flow map of int and bool",
     IMP + "fn main() {\n"
     "  let doc: YamlDoc = y2_parse_flow(\"cfg: {port: 8080, debug: true}\");\n"
     "  println(yml_get_int(doc, \"cfg.port\"));\n"
     "  println(yml_get_bool(doc, \"cfg.debug\"));\n"
     "  println(yml_get(doc, \"cfg.port\"));\n}\n",
     "8080\ntrue\n8080\n"),
    ("nested flow: map-of-list and list-of-maps",
     IMP + "fn main() {\n"
     "  let d1: YamlDoc = y2_parse_flow(\"a: {b: [1, 2]}\");\n"
     "  println(yml_get(d1, \"a.b[0]\"));\n"
     "  println(yml_get(d1, \"a.b[1]\"));\n"
     "  println(len(y2_get_list(d1, \"a.b\")));\n"
     "  let d2: YamlDoc = y2_parse_flow(\"rows: [{x: 1}, {x: 2}]\");\n"
     "  println(yml_get(d2, \"rows[0].x\"));\n"
     "  println(yml_get(d2, \"rows[1].x\"));\n}\n",
     "1\n2\n2\n1\n2\n"),
    ("mixed block + flow, indented flow under a block map",
     IMP + "fn main() {\n"
     "  let doc: YamlDoc = y2_parse_flow(\"name: qasida\\nserver:\\n  host: localhost\\n  tags: [a, b]\\nversion: 3\");\n"
     "  println(yml_get(doc, \"name\"));\n"
     "  println(yml_get(doc, \"server.host\"));\n"
     "  println(yml_get(doc, \"server.tags[0]\"));\n"
     "  println(yml_get(doc, \"server.tags[1]\"));\n"
     "  println(yml_get_int(doc, \"version\"));\n}\n",
     "qasida\nlocalhost\na\nb\n3\n"),
    ("empty flow collections keep the key, yield no entries",
     IMP + "fn main() {\n"
     "  let doc: YamlDoc = y2_parse_flow(\"empty_list: []\\nempty_map: {}\");\n"
     "  println(yml_get(doc, \"empty_list\"));\n"
     "  println(yml_get(doc, \"empty_map\"));\n"
     "  println(len(y2_get_list(doc, \"empty_list\")));\n"
     "  println(len(y2_get_map_keys(doc, \"empty_map\")));\n"
     "  println(\"[\" + yml_get(doc, \"nope\") + \"]\");\n}\n",
     "[]\n{}\n0\n0\n[]\n"),
    ("y2_get_list order, missing key is []",
     IMP + "fn main() {\n"
     "  let doc: YamlDoc = y2_parse_flow(\"tags: [z, y, x]\");\n"
     "  let items: [str] = y2_get_list(doc, \"tags\");\n"
     "  println(len(items));\n"
     "  for s in items {\n"
     "    println(s);\n"
     "  }\n"
     "  println(len(y2_get_list(doc, \"nope\")));\n}\n",
     "3\nz\ny\nx\n0\n"),
    ("y2_get_map_keys lists direct sub-keys only",
     IMP + "fn main() {\n"
     "  let doc: YamlDoc = y2_parse_flow(\"point: {x: 1, y: 2}\\na: {b: [1, 2]}\");\n"
     "  let keys: [str] = y2_get_map_keys(doc, \"point\");\n"
     "  println(len(keys));\n"
     "  for s in keys {\n"
     "    println(s);\n"
     "  }\n"
     "  println(len(y2_get_map_keys(doc, \"a\")));\n}\n",
     "2\npoint.x\npoint.y\n0\n"),
    ("block list of flow maps",
     IMP + "fn main() {\n"
     "  let doc: YamlDoc = y2_parse_flow(\"items:\\n  - {a: 1}\\n  - {a: 2}\");\n"
     "  println(yml_get(doc, \"items[0].a\"));\n"
     "  println(yml_get(doc, \"items[1].a\"));\n}\n",
     "1\n2\n"),
    ("comma and colon inside quoted flow items",
     IMP + "fn main() {\n"
     "  let doc: YamlDoc = y2_parse_flow(\"tags: [\\\"a, b\\\", \\\"c: d\\\"]\");\n"
     "  println(yml_get(doc, \"tags[0]\"));\n"
     "  println(yml_get(doc, \"tags[1]\"));\n}\n",
     "a, b\nc: d\n"),
    ("single-quote escape and plain scalars pass through",
     IMP + "fn main() {\n"
     "  let doc: YamlDoc = y2_parse_flow(\"name: 'it''s'\\ncount: 5\");\n"
     "  println(yml_get(doc, \"name\"));\n"
     "  println(yml_get_int(doc, \"count\"));\n}\n",
     "it's\n5\n"),
    ("flow map nested under a block key",
     IMP + "fn main() {\n"
     "  let doc: YamlDoc = y2_parse_flow(\"outer:\\n  inner: {xs: [7, 8]}\");\n"
     "  println(yml_get(doc, \"outer.inner.xs[0]\"));\n"
     "  println(yml_get(doc, \"outer.inner.xs[1]\"));\n}\n",
     "7\n8\n"),
    ("y2_get_list on a flow map key is empty",
     IMP + "fn main() {\n"
     "  let doc: YamlDoc = y2_parse_flow(\"point: {x: 1, y: 2}\");\n"
     "  println(len(y2_get_list(doc, \"point\")));\n"
     "  println(yml_get(doc, \"point.x\"));\n}\n",
     "0\n1\n"),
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


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "yaml2_demo.fg")
    for label, env in (("hosted", ENV_HOSTED), ("python", ENV_PY)):
        r = run([sys.executable, os.path.join(ROOT, "forge.py"), "run",
                 demo], ROOT, env)
        if not check(f"yaml2 demo ({label})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"yaml2 demo ({label})")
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
                ok = r.returncode == 0 and r.stdout == expected
                if not ok:
                    check(f"{name} ({label})", False,
                          f"(rc={r.returncode} out={r.stdout!r} "
                          f"err={r.stderr[:200]!r})")
                    failures.append(f"{name} ({label})")
                    break
            else:
                check(name, True)
        finally:
            os.unlink(path)
    # fmt: run on temp copies only (fmt strips // comments, so the real
    # files are never formatted in place). The formatted copy must pass
    # fmt --check and differ from the original in comments only.
    for rel in ("forge_lang/stdlib/yaml2.fg", "examples/yaml2_demo.fg"):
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
        c_path = os.path.join(td, "yaml2.c")
        bin_path = os.path.join(td, "yaml2_asan")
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
