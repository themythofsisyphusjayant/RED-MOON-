"""Shared trait helpers: method name mangling and the
trait-signature type scan shared by the find_* type
collectors (opaques, unions, tuples, ...).

An impl method `m` on struct `S` compiles as an ordinary function
named `S__m`, with the receiver as its first parameter. A method
call `value.m(args)` becomes a call to `S__m(value, args)`.
"""


def mangle(struct, method):
    return f"{struct}__{method}"


def scan_trait_types(program, add, walk_block):
    """Feed every trait method's parameter/return types to
    add(), and walk default-method bodies (Top-500 #110)
    with walk_block, like impl method bodies."""
    for td in getattr(program, "traits", None) or []:
        for (_name, params, ret, _line, _col, body, _hs) in \
                getattr(td, "methods", []) or []:
            for _pn, pt in params:
                add(pt)
            add(ret)
            if body is not None:
                walk_block(body)
