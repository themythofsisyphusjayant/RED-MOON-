"""WASM component-model binary encoding for WIT worlds (#285).

Encodes a parsed WIT world (forge_lang/wit.py) as a component
binary carrying the component *type* of the world: a type
section with one function type per export plus a component
type whose export declarations reference them. Byte layout
follows the WebAssembly component-model binary format:

  preamble   00 61 73 6d 0d 00 01 00   (\\0asm, version 13, layer 1)
  section    id:byte  size:u32-leb  contents
  type sect  id 7, vec(deftype)
  functype   0x40 vec(name valtype) result
  result     0x00 valtype | 0x01 vec(name valtype)   (named/void)
  comptype   0x41 vec(compdecl)
  exportdecl 0x04 name sort typeidx     (sort: func = 0x01)
  name       vec(byte) utf-8
  prim valtypes: bool 0x7f, s8 0x7e, u8 0x7d, s16 0x7c,
    u16 0x7b, s32 0x7a, u32 0x79, s64 0x78, u64 0x77,
    f32 0x76, f64 0x75, char 0x74, string 0x73

Scope (named limit): this encodes and validates the component
type (the interface contract). It does not lift a core module
into a runnable component (canonical ABI lift/lower + core
module section); that needs a component runtime to verify
against, which is not available here. decode_component_type()
is the validator: it parses the bytes back and rejects
anything malformed, so encoder output is round-trip checked.
"""

from .errors import ForgeError
from .wit import parse_wit

PRIM = {
    "bool": 0x7F, "s8": 0x7E, "u8": 0x7D, "s16": 0x7C,
    "u16": 0x7B, "s32": 0x7A, "u32": 0x79, "s64": 0x78,
    "u64": 0x77, "f32": 0x76, "f64": 0x75, "char": 0x74,
    "string": 0x73,
}
PRIM_BY_CODE = {v: k for k, v in PRIM.items()}
PREAMBLE = bytes([0x00, 0x61, 0x73, 0x6D, 0x0D, 0x00, 0x01, 0x00])
SECTION_TYPE = 7
SORT_FUNC = 0x01


def _leb(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _name(s):
    raw = s.encode("utf-8")
    return _leb(len(raw)) + raw


def _valtype(wt, fn_name):
    if wt.name in PRIM and not wt.args:
        return bytes([PRIM[wt.name]])
    raise ForgeError(
        f"component encoding: type {wt!r} in '{fn_name}' is not a"
        " primitive component type (list/option/result/record"
        " encoding is not in v1)")


def _functype(func):
    params = b"".join(_name(pname) + _valtype(ptype, func.name)
                      for pname, ptype in func.params)
    if func.ret is None:
        result = b"\x01\x00"  # named results: empty vec (void)
    else:
        result = b"\x00" + _valtype(func.ret, func.name)
    return b"\x40" + _leb(len(func.params)) + params + result


def encode_world(world):
    """WitWorld -> component binary bytes (type section only)."""
    if world.imports:
        raise ForgeError(
            "component encoding: world imports are not in v1"
            f" (first import: {world.imports[0].name})")
    deftypes = [_functype(f) for f in world.exports]
    decls = b"".join(
        b"\x04" + _name(f.name) + bytes([SORT_FUNC]) + _leb(i)
        for i, f in enumerate(world.exports))
    comptype = b"\x41" + _leb(len(world.exports)) + decls
    deftypes.append(comptype)
    section_body = _leb(len(deftypes)) + b"".join(deftypes)
    section = bytes([SECTION_TYPE]) + _leb(len(section_body)) \
        + section_body
    return PREAMBLE + section


def encode_wit_text(wit_text):
    """Parse WIT text and encode its world as component bytes."""
    return encode_world(parse_wit(wit_text))


class _Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def byte(self):
        if self.pos >= len(self.data):
            raise ForgeError("component decode: unexpected end")
        b = self.data[self.pos]
        self.pos += 1
        return b

    def leb(self):
        result = 0
        shift = 0
        while True:
            b = self.byte()
            result |= (b & 0x7F) << shift
            if not b & 0x80:
                return result
            shift += 7
            if shift > 35:
                raise ForgeError("component decode: LEB too long")

    def name(self):
        n = self.leb()
        raw = self.data[self.pos:self.pos + n]
        if len(raw) != n:
            raise ForgeError("component decode: truncated name")
        self.pos += n
        return raw.decode("utf-8")


def _decode_valtype(reader):
    code = reader.byte()
    if code not in PRIM_BY_CODE:
        raise ForgeError(
            f"component decode: unknown valtype 0x{code:02x}")
    return PRIM_BY_CODE[code]


def decode_component_type(data):
    """Validate component bytes; return [(name, params, ret)].

    params is [(name, type)], ret is a type name or None.
    Raises ForgeError on any malformed byte.
    """
    if data[:8] != PREAMBLE:
        raise ForgeError("component decode: bad preamble"
                         " (not a component binary)")
    reader = _Reader(data)
    reader.pos = 8
    functypes = []
    exports = []
    while reader.pos < len(data):
        section_id = reader.byte()
        size = reader.leb()
        end = reader.pos + size
        if end > len(data):
            raise ForgeError("component decode: section overruns file")
        if section_id != SECTION_TYPE:
            raise ForgeError(
                f"component decode: unsupported section {section_id}")
        count = reader.leb()
        for _ in range(count):
            tag = reader.byte()
            if tag == 0x40:  # functype
                params = []
                for _ in range(reader.leb()):
                    pname = reader.name()
                    params.append((pname, _decode_valtype(reader)))
                result_tag = reader.byte()
                if result_tag == 0x00:
                    ret = _decode_valtype(reader)
                elif result_tag == 0x01:
                    named = reader.leb()
                    if named != 0:
                        raise ForgeError(
                            "component decode: named results"
                            " not in v1")
                    ret = None
                else:
                    raise ForgeError(
                        "component decode: bad result tag"
                        f" 0x{result_tag:02x}")
                functypes.append((params, ret))
            elif tag == 0x41:  # comptype
                for _ in range(reader.leb()):
                    decl = reader.byte()
                    if decl != 0x04:
                        raise ForgeError(
                            "component decode: unsupported"
                            f" compdecl 0x{decl:02x}")
                    ename = reader.name()
                    sort = reader.byte()
                    if sort != SORT_FUNC:
                        raise ForgeError(
                            "component decode: unsupported"
                            f" sort 0x{sort:02x}")
                    typeidx = reader.leb()
                    if typeidx >= len(functypes):
                        raise ForgeError(
                            "component decode: export typeidx"
                            " out of range")
                    params, ret = functypes[typeidx]
                    exports.append((ename, params, ret))
            else:
                raise ForgeError(
                    f"component decode: unsupported deftype"
                    f" 0x{tag:02x}")
        if reader.pos != end:
            raise ForgeError(
                "component decode: section size mismatch")
    return exports
