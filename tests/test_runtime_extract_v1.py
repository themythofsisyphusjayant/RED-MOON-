"""Runtime extraction parity (audit items 8 + H): the C runtime used
to live as embedded strings in forge_lang/codegen.py; it now lives in
forge_lang/runtime/*.h and codegen.py loads it at import.

Pins three things:
  (a) the loaded HEADER / FREESTANDING_HEADER equal the .h files
      byte for byte (no drift between the loader and the files);
  (b) generated C for a native and a freestanding program starts with
      the corresponding header (the compiler really emits it);
  (c) the hosted compiler's generated header file
      (examples/selfhost_codegen_header.fg, produced by
      ~/workspace/blackmoon-iso/gen_codegen_header.py) decodes to the
      same two strings — the two compilers share one runtime copy,
      so a future edit to a .h file must be followed by re-running
      the generator, and this test catches a forgotten regeneration.

Hermetic: no network, no binaries run. Run:
  python3 tests/test_runtime_extract_v1.py
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from forge_lang import codegen
from forge_lang.compiler import compile_file


def _unescape_qasida(lit):
    """Inverse of gen_codegen_header.py's escape_qasida."""
    out = []
    i = 0
    while i < len(lit):
        ch = lit[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        nxt = lit[i + 1]
        out.append({"n": "\n", "t": "\t", "r": "\r",
                    "\\": "\\", '"': '"', "0": "\0"}[nxt])
        i += 2
    return "".join(out)


def _fg_string(path, fn_name):
    with open(path, encoding="utf-8") as f:
        src = f.read()
    m = re.search(rf"fn {fn_name}\(\) -> str \{{\s*return \"((?:\\.|[^\"\\])*)\";\s*\}}", src, re.DOTALL)
    assert m, f"{fn_name} not found in {path}"
    return _unescape_qasida(m.group(1))


def main():
    failures = []
    rt = os.path.join(ROOT, "forge_lang", "runtime")
    with open(os.path.join(rt, "native.h"), encoding="utf-8") as f:
        native = f.read()
    with open(os.path.join(rt, "freestanding.h"), encoding="utf-8") as f:
        freestanding = f.read()
    if codegen.HEADER != native:
        failures.append("codegen.HEADER != forge_lang/runtime/native.h")
    if codegen.FREESTANDING_HEADER != freestanding:
        failures.append("codegen.FREESTANDING_HEADER != "
                        "forge_lang/runtime/freestanding.h")
    c_src, _ = compile_file(os.path.join(ROOT, "examples", "hello2.fg"))
    # The generator prepends a `#define FORGE_DEBUG 0` line before the
    # header; the header itself must appear verbatim.
    if native not in c_src:
        failures.append("generated native C does not contain HEADER verbatim")
    # Freestanding compile needs a heap-free program; use a temp file.
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".fg", delete=False,
                                     dir="/tmp") as f:
        f.write("fn main() { let x = 41; let y = x + 1; let z = y * 2; }\n")
        fs_path = f.name
    try:
        fs_c, _ = compile_file(fs_path, freestanding=True)
    finally:
        os.unlink(fs_path)
    if freestanding not in fs_c:
        failures.append("generated freestanding C does not contain "
                        "FREESTANDING_HEADER verbatim")
    hosted = os.path.join(ROOT, "examples", "selfhost_codegen_header.fg")
    if _fg_string(hosted, "cg_header") != native:
        failures.append("hosted cg_header() != runtime/native.h "
                        "(re-run gen_codegen_header.py)")
    if _fg_string(hosted, "cg_freestanding_header") != freestanding:
        failures.append("hosted cg_freestanding_header() != "
                        "runtime/freestanding.h (re-run gen_codegen_header.py)")
    import hashlib
    want_hh = hashlib.sha256((native + "\0" + freestanding).encode("utf-8")).hexdigest()[:16]
    if _fg_string(hosted, "cg_header_hash") != want_hh:
        failures.append("hosted cg_header_hash() != sha256(native.h + freestanding.h)[:16]")
    if failures:
        print(f"FAIL: {len(failures)} failure(s)")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("PASS: runtime extraction parity (loader == .h files == "
          "generated C == hosted header + sha256 hash)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
