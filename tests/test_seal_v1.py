import os
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from forge_lang.seal import seal, verify, wx_violations

passed = failed = 0


def check(name, cond):
    global passed, failed
    if cond:
        passed += 1
    else:
        failed += 1
        print("FAIL", name)


with tempfile.TemporaryDirectory() as d:
    p = os.path.join(d, "art.bin")
    with open(p, "wb") as f:
        f.write(b"hello qasida" * 100)
    seal(p)
    ok, lines = verify(p)
    check("verify clean", ok and any("VERIFIED" in x for x in lines))
    with open(p, "rb") as f:
        data = bytearray(f.read())
    data[0] ^= 1  # 1-bit tamper
    with open(p, "wb") as f:
        f.write(data)
    ok, lines = verify(p)
    check("1-bit tamper caught", not ok and any("TAMPERED" in x for x in lines))
    check("non-ELF wx n/a", wx_violations(p) is None)

    # Synthetic ELF64 with one RWX PT_LOAD
    elf = bytearray(64 + 56)
    elf[:4] = b"\x7fELF"
    elf[4], elf[5] = 2, 1
    struct.pack_into("<Q", elf, 32, 64)       # phoff
    struct.pack_into("<HH", elf, 54, 56, 1)   # phentsize, phnum
    struct.pack_into("<II", elf, 64, 1, 7)    # PT_LOAD, RWX
    ep = os.path.join(d, "bad.elf")
    with open(ep, "wb") as f:
        f.write(elf)
    check("RWX detected", wx_violations(ep) == [0])
    struct.pack_into("<II", elf, 64, 1, 5)    # R+X only
    with open(ep, "wb") as f:
        f.write(elf)
    check("RX clean", wx_violations(ep) == [])

    # CLI end-to-end
    root = os.path.join(os.path.dirname(__file__), "..")
    r = subprocess.run([sys.executable, "-m", "forge_lang.cli", "check",
                        "--seal", ep], cwd=root, capture_output=True, text=True, check=False)
    check("cli seal", r.returncode == 0)
    r = subprocess.run([sys.executable, "-m", "forge_lang.cli", "check",
                        "--verify-seal", ep], cwd=root,
                       capture_output=True, text=True, check=False)
    check("cli verify", r.returncode == 0 and "VERIFIED" in r.stdout)

print(f"{passed}/{passed + failed} passed")
sys.exit(1 if failed else 0)
