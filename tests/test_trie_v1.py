"""Prefix tree over lowercase a-z words v1 (tests/test_trie_v1.py).
Pure Qasida in forge_lang/stdlib/trie.fg: array-backed nodes (26
child slots per node, -1 for absent), the word itself stored at its
terminal node; insert / lookup / prefix count / prefix words
(collected by DFS in a-z order, so results are alphabetical).
v1 limits: lowercase a-z only (insert fails on anything else);
no deletion.
All expected values were hand-computed before the first Qasida run; the demo
output was cross-checked against the independent Python replica in
~/workspace/blackmoon-iso/daily-20261205/replica_libs05.py.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "trie.fg";\n'

DEMO_EXPECTED = '1\n0\n1\n2\n2\ncar\ncard\ncat\ndog\ndoor\n'

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [('app is a prefix of apple and apply', 'import "trie.fg";\nfn main() {\n  let mut t: Trie = trie_new();\n  t = trie_insert(t, "apple");\n  t = trie_insert(t, "app");\n  t = trie_insert(t, "apply");\n  if trie_has(t, "app") { println(1); } else { println(0); }\n  if trie_has(t, "appl") { println(1); } else { println(0); }\n  println(trie_count_prefix(t, "app"));\n  let w: [str] = trie_words_with_prefix(t, "app");\n  println(len(w));\n  println(w[0]);\n  println(w[2]);\n}\n', '1\n0\n3\n3\napp\napply\n'), ('one word, missing prefix is empty', 'import "trie.fg";\nfn main() {\n  let mut t: Trie = trie_new();\n  t = trie_insert(t, "zebra");\n  if trie_has(t, "zebra") { println(1); } else { println(0); }\n  println(trie_count_prefix(t, "ze"));\n  let w: [str] = trie_words_with_prefix(t, "x");\n  println(len(w));\n}\n', '1\n1\n0\n'), ('empty trie has nothing', 'import "trie.fg";\nfn main() {\n  let t: Trie = trie_new();\n  if trie_has(t, "a") { println(1); } else { println(0); }\n  println(trie_count_prefix(t, "a"));\n}\n', '0\n0\n')]

# The trie API reports some errors by fail().
FAIL_CASES = [('empty word fails', 'import "trie.fg";\nfn main() {\n  let mut t: Trie = trie_new();\n  t = trie_insert(t, "");\n  println(trie_count_prefix(t, "a"));\n}\n'), ('uppercase fails', 'import "trie.fg";\nfn main() {\n  let mut t: Trie = trie_new();\n  t = trie_insert(t, "Abc");\n  println(trie_count_prefix(t, "a"));\n}\n')]

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "trie_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"trie demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"trie demo ({mode})")
    if not check("trie demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("trie demo parity")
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
    for rel in ("forge_lang/stdlib/trie.fg", "examples/trie_demo.fg"):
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
        c_path = os.path.join(td, "trie.c")
        bin_path = os.path.join(td, "trie_asan")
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
