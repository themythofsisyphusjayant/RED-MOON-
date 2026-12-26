#!/usr/bin/env python3
"""Reader for Qasida kernel core dumps (Top-500 #390).

Parses the QCD1 format written by forge_lang/stdlib/coredump.fg:
magic, version, cause, pc, sp, registers, memory regions, and a
trailing byte-sum checksum (verified; a corrupt dump is an error,
never a partial print).

Usage: python3 tools/read_coredump.py <dump.qcd>
"""
import struct
import sys


def parse(data: bytes) -> dict:
    if len(data) < 4 + 4 * 6:
        raise ValueError("core dump too short")
    if data[:4] != b"QCD1":
        raise ValueError(f"bad magic {data[:4]!r}, expected QCD1")
    stored = struct.unpack_from("<I", data, len(data) - 4)[0]
    actual = sum(data[:-4]) % (1 << 32)
    if stored != actual:
        raise ValueError(
            f"checksum mismatch: stored {stored:#010x}, computed {actual:#010x}")
    off = 4

    def u32() -> int:
        nonlocal off
        if off + 4 > len(data) - 4:
            raise ValueError("core dump truncated")
        v = struct.unpack_from("<I", data, off)[0]
        off += 4
        return v

    version, cause, pc, sp = u32(), u32(), u32(), u32()
    if version != 1:
        raise ValueError(f"unsupported core dump version {version}")
    regs = [u32() for _ in range(u32())]
    regions = []
    for _ in range(u32()):
        base, length = u32(), u32()
        if off + length > len(data) - 4:
            raise ValueError("core dump truncated in region data")
        regions.append((base, data[off:off + length]))
        off += length
    if off != len(data) - 4:
        raise ValueError("core dump has trailing garbage")
    return {"version": version, "cause": cause, "pc": pc, "sp": sp,
            "regs": regs, "regions": regions}


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    with open(argv[1], "rb") as f:
        dump = parse(f.read())
    print(f"cause={dump['cause']} pc={dump['pc']:#x} sp={dump['sp']:#x}")
    for i, v in enumerate(dump["regs"]):
        print(f"reg[{i}]={v:#x}")
    for base, blob in dump["regions"]:
        print(f"region base={base:#x} len={len(blob)} "
              f"head={blob[:16].hex()}")
    print("checksum ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
