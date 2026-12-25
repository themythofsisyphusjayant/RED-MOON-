"""Tamper-evident artifact seal + W^X audit (ALTRON steal, v1).

`qasida check --seal FILE` writes FILE.seal (SHA-256 + size).
`qasida check --verify-seal FILE` recomputes and compares in
constant time; any 1-bit change fails. For ELF binaries it also
audits program headers: no PT_LOAD segment may be both writable
and executable (W^X). Pure stdlib, no key management — this is
integrity evidence, not a signature.
"""
import hashlib
import hmac
import os
import struct


def _digest(path):
    h = hashlib.sha256()
    size = 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def wx_violations(path):
    """Return list of RWX PT_LOAD segment indexes (ELF32/64, LE/BE)."""
    with open(path, "rb") as f:
        head = f.read(64)
    if len(head) < 52 or head[:4] != b"\x7fELF":
        return None  # not ELF
    is64 = head[4] == 2
    endian = "<" if head[5] == 1 else ">"
    if is64:
        phoff = struct.unpack(endian + "Q", head[32:40])[0]
        phentsize, phnum = struct.unpack(endian + "HH", head[54:58])
    else:
        phoff = struct.unpack(endian + "I", head[28:32])[0]
        phentsize, phnum = struct.unpack(endian + "HH", head[42:46])
    bad = []
    with open(path, "rb") as f:
        for i in range(phnum):
            f.seek(phoff + i * phentsize)
            ph = f.read(phentsize)
            if len(ph) < 8:
                break
            p_type = struct.unpack(endian + "I", ph[0:4])[0]
            if p_type != 1:  # PT_LOAD
                continue
            flags = struct.unpack(
                endian + "I", ph[4:8] if is64 else ph[24:28])[0]
            if flags & 0x2 and flags & 0x1:  # PF_W | PF_X
                bad.append(i)
    return bad


def seal(path):
    digest, size = _digest(path)
    with open(path + ".seal", "w") as f:
        f.write(f"sha256={digest}\nsize={size}\n")
    return [f"sealed: {path} size={size} sha256={digest[:16]}..."]


def verify(path):
    lines, ok = [], True
    digest, size = _digest(path)
    lines.append(f"size={size} sha256={digest[:16]}...")
    seal_path = path + ".seal"
    if os.path.exists(seal_path):
        with open(seal_path) as f:
            want = dict(
                line.split("=", 1) for line in
                f.read().strip().splitlines() if "=" in line)
        match = hmac.compare_digest(want.get("sha256", ""), digest) \
            and want.get("size") == str(size)
        lines.append("seal: VERIFIED" if match else "seal: TAMPERED")
        ok = ok and match
    else:
        lines.append("seal: none (run --seal first)")
    bad = wx_violations(path)
    if bad is None:
        lines.append("wx: n/a (not ELF)")
    elif bad:
        lines.append(f"wx: VIOLATION RWX PT_LOAD segments {bad}")
        ok = False
    else:
        lines.append("wx: ok (no writable+executable PT_LOAD)")
    return ok, lines
