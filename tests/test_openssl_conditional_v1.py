#!/usr/bin/env python3
"""OpenSSL only when used (external review, 28 Dec 2026).

Hello world failed on fresh Ubuntu: generated C included
<openssl/ssl.h> unconditionally though README asks only for
Python + a C compiler. The driver must compile hello with
-DFORGE_NO_OPENSSL and no -lssl, and only link OpenSSL when
the program calls http_get.
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAIL = []


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        FAIL.append(name)


def run_with_cc_log(td, src):
    prog = os.path.join(td, "prog.fg")
    with open(prog, "w") as f:
        f.write(src)
    log = os.path.join(td, "cc.log")
    if os.path.exists(log):
        os.remove(log)
    wrap = os.path.join(td, "ccwrap.sh")
    with open(wrap, "w") as f:
        f.write(f'#!/bin/sh\necho "$@" >> {log}\nexec cc "$@"\n')
    os.chmod(wrap, 0o755)
    env = dict(os.environ, QASIDA_CC=wrap, QASIDA_NO_BIN_CACHE="1")
    env.pop("QASIDA_NO_OPENSSL", None)
    env.pop("QASIDA_HAVE_OPENSSL", None)
    r = subprocess.run([sys.executable, os.path.join(ROOT, "forge.py"),
                        "--python", "run", prog],
                       cwd=ROOT, capture_output=True, text=True,
                       env=env, timeout=180, check=False)
    args = ""
    if os.path.exists(log):
        with open(log) as f:
            args = f.read()
    return r, args


def main():
    with tempfile.TemporaryDirectory() as td:
        r, args = run_with_cc_log(
            td, 'fn main() -> int { println("hello"); return 0; }\n')
        check("hello runs", r.returncode == 0
              and "hello" in r.stdout, f"rc={r.returncode}")
        check("hello compiles without OpenSSL",
              "-DFORGE_NO_OPENSSL" in args and "-lssl" not in args,
              args.strip()[:160])
        r, args = run_with_cc_log(
            td, 'fn main() -> int { println(len(http_get('
                '"http://127.0.0.1:9/"))); return 0; }\n')
        check("http_get program attempts OpenSSL link",
              "-lssl" in args, args.strip()[:160])
    print("FAIL" if FAIL else "ALL PASS")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
