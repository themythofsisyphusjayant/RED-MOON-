#!/usr/bin/env python3
"""Self-append peephole (25 Dec 2026): s = s + x / s += x lowers to
forge_str_append_inplace (realloc) in both compilers; semantics
unchanged incl. alias s = s + s and fresh-rhs freeing."""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = '''
fn shout() -> str { return "HEY"; }
fn main() {
    let mut s = "";
    let mut i = 0;
    while i < 20000 { s = s + "abcdefghij"; i = i + 1; }
    println(len(s));
    let mut t = "ab";
    t = t + t;
    println(t);
    t += shout();
    println(t);
    let mut u = "x";
    u += u + "y";
    println(u);
}
'''
fails = []
with tempfile.TemporaryDirectory() as d:
    src = os.path.join(d, "t.fg"); open(src, "w").write(SRC)
    for env_name, env in [("hosted", {}), ("python", {"QASIDA_COMPILER": "python"})]:
        out = os.path.join(d, "bin_" + env_name)
        e = dict(os.environ, **env)
        r = subprocess.run([sys.executable, os.path.join(ROOT, "forge.py"),
                            "build", src, "-o", out],
                           capture_output=True, text=True, env=e)
        if r.returncode != 0:
            fails.append(f"{env_name} build: {r.stderr[-300:]}"); continue
        r = subprocess.run([out], capture_output=True, text=True)
        if r.stdout != "200000\nabab\nababHEY\nxxy\n":
            fails.append(f"{env_name} output: {r.stdout!r}")
    # Python emit must contain the peephole
    r = subprocess.run([sys.executable, os.path.join(ROOT, "forge.py"),
                        "--python", "emit", src], capture_output=True, text=True)
    if "forge_str_append_inplace(&s" not in r.stdout:
        fails.append("python emit missing append_inplace")
print("FAIL", fails) if fails else print("ALL PASS")
sys.exit(1 if fails else 0)
