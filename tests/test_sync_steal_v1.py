"""Sync-steal v1: signed seal, explain, fixpoint, region, hotpatch."""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from forge_lang.releasekit import (
    explain,
    fixpoint_compare,
    known_codes,
    sign,
    verify_signed,
)

FAIL = []


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        FAIL.append(name)


def main():
    with tempfile.TemporaryDirectory() as td:
        art = os.path.join(td, "app.bin")
        with open(art, "wb") as f:
            f.write(b"qasida-release-bytes")
        sign(art, b"test-key")
        ok, _ = verify_signed(art, b"test-key")
        check("signed verify", ok)
        ok, _ = verify_signed(art, b"wrong-key")
        check("wrong key rejected", not ok)
        with open(art, "r+b") as f:
            f.seek(0)
            f.write(b"Q")
        ok, lines = verify_signed(art, b"test-key")
        check("1-byte tamper rejected", not ok and "INVALID" in lines[-1])
        # fixpoint
        a, b, c = (os.path.join(td, n) for n in "abc")
        for p, data in ((a, b"stage"), (b, b"stage"), (c, b"stagf")):
            with open(p, "wb") as f:
                f.write(data)
        ok, _ = fixpoint_compare(a, b)
        check("fixpoint identical", ok)
        ok, lines = fixpoint_compare(a, c)
        check("fixpoint diff offset", not ok and "byte 4" in lines[-1],
              lines[-1])
    check("explain E201", "undefined variable" in (explain("E201") or ""))
    check("explain lowercase", explain("e102") is not None)
    check("explain unknown", explain("E999") is None)
    check("explain covers codes", len(known_codes()) >= 18)
    # CLI explain + signed seal + fixpoint, via forge.py if present
    forge = os.path.join(ROOT, "forge.py")
    if os.path.exists(forge):
        r = subprocess.run([sys.executable, forge, "explain", "E201"],
                           cwd=ROOT, capture_output=True, text=True, check=False)
        check("cli explain", r.returncode == 0
              and "undefined variable" in r.stdout, r.stderr.strip())
        r = subprocess.run([sys.executable, forge, "explain", "E999"],
                           cwd=ROOT, capture_output=True, text=True, check=False)
        check("cli explain unknown exits 1", r.returncode == 1)
    # region + hotpatch programs under the compiler
    prog = os.path.join(tempfile.mkdtemp(), "sync_demo.fg")
    with open(prog, "w") as f:
        f.write('import "region.fg";\nimport "hotpatch.fg";\n'
                "fn main() {\n"
                "  let mut r = region_new();\n"
                "  let a = region_alloc(r, 42); r = a.1;\n"
                "  println(region_get(r, a.0));\n"
                "  r = region_close(r);\n"
                "  println(region_get(r, a.0));\n"
                "  println(region_valid(r, a.0));\n"
                "  let p = hp_new(\"fix\", 3, 4, 777);\n"
                "  println(hp_apply(3, p, 777));\n"
                "  println(hp_apply(3, p, 999));\n"
                "  println(hp_apply(2, p, 777));\n"
                "  println(hp_rollback(4, p));\n"
                "}\n")
    if os.path.exists(forge):
        r = subprocess.run([sys.executable, forge, "run", prog],
                           cwd=ROOT, capture_output=True, text=True, check=False)
        check("region+hotpatch run",
              r.returncode == 0
              and r.stdout == "42\n-1\nfalse\n4\n3\n2\n3\n",
              repr(r.stdout) + r.stderr.strip()[-200:])
    if FAIL:
        print(f"FAILED: {FAIL}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
