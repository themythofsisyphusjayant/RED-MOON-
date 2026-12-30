"""Shared constants and helpers for Qasida Checker (extracted from checker.py)."""

import difflib

from .readonly import is_readonly, readonly_inner

SCALARS = {"int", "float", "bool", "str", "range",
           "i8", "i16", "i32", "u8", "u16", "u32", "u64", "never"}


C_KEYWORDS = {"auto", "case", "char", "const", "continue", "default",
              "do", "double", "float", "goto", "inline", "int", "long",
              "register", "restrict", "short", "signed", "sizeof",
              "static", "switch", "typedef", "union", "unsigned",
              "void", "volatile", "_Bool", "_Complex", "_Imaginary"}


STMT_BUILTINS = {"print", "println", "push", "reserve", "pin", "fail", "assert", "poke32",
                 "mmap_set", "mmap_close", "mmap_set32",
                 "csr_write", "csr_set", "csr_clear",
                 "fail_compile", "eprintln", "asm", "fence"}


EXPR_BUILTINS = {"len", "range", "fill", "char_at", "clock_micros", "panicked_tasks", "last_errno", "try_read_file", "try_read_bytes", "sqrt", "exp", "log", "sin", "cos", "tan", "pow", "abs",
                 "wrapping_add", "wrapping_sub", "wrapping_mul", "wrapping_neg",
                 "read_file", "read_line", "write_file", "read_bytes", "write_bytes",
                 "file_exists", "args", "getenv", "parse_int", "parse_float",
                 "run_command", "run_command_argv",
                 "try_alloc",
                 "try_call",
                 "split", "join", "substr", "trim", "starts_with", "ends_with",
                 "http_get", "http_listen", "http_accept", "http_read_request",
                 "http_respond", "http_respond_status", "http_close",
                 "alloc_count", "free_count",
                 "parallel_dot", "parallel_matmul",
                 "arr_alloc_count", "arr_free_count", "refcount",
                 "weak_new", "weak_upgrade", "move",
                 "mmap_open", "mmap_get", "mmap_grow", "mmap_get32",
                 "peek32", "csr_read", "ecall", "ecall3", "sbi_call", "sbi_last_value",
                 "mkdir", "readdir", "try_readdir", "rename", "symlink",
                 "readlink", "try_readlink", "chmod", "chown",
                 "stat_mode", "stat_uid", "stat_gid", "is_dir",
                 "str_compare",
                 "atomic_new", "atomic_load", "atomic_store", "atomic_fetch_add", "atomic_cas", "atomic_free", "chan_new", "chan_send", "chan_try_send", "chan_recv", "chan_try_recv", "chan_close", "chan_len", "chan_free", "det_gate_begin", "det_yield", "det_gate_end",
                 "spawn_task", "join_task", "task_done", "schan_new", "schan_send", "schan_try_send", "schan_recv", "schan_try_recv", "schan_close", "schan_len", "schan_free", "tchan_new", "tchan_send", "tchan_try_send", "tchan_recv", "tchan_try_recv", "tchan_close", "tchan_len", "tchan_free"}


BUILTINS = STMT_BUILTINS | EXPR_BUILTINS


def suggest(name, candidates):
    """A "Did you mean ...?" suffix, or "" when nothing is close."""
    m = difflib.get_close_matches(name, sorted(candidates), n=1, cutoff=0.6)
    return f". Did you mean '{m[0]}'?" if m else ""


def cast_hint(got, want):
    """A conversion hint for int/float mismatches, or ""."""
    if got == "int" and want == "float":
        return "; convert the value with 'value as float'"
    if got == "float" and want == "int":
        return "; convert the value with 'value as int' (truncates)"
    return ""


def elem_type(arr_type, is_struct=None, deepen=None):
    from .sizedarrays import is_sized_array, sized_elem
    if is_readonly(arr_type):
        et = elem_type(readonly_inner(arr_type), is_struct, deepen)
        if deepen is not None:
            return deepen(et) if et is not None else None
        # Deep: an element array or struct retrieved from a
        # readonly view is itself a readonly view, so neither
        # xs[0][0] = v nor bs[0].xs[0] = v can write through
        # a non-mut param. is_struct separates struct element
        # types from enum/scalar ones (readonly Color is not
        # a type); without it only arrays deepen.
        if et is not None and (et.startswith("[") and et.endswith("]")
                               or (is_struct is not None
                                   and is_struct(et))):
            return "readonly " + et
        return et
    if is_sized_array(arr_type):
        return sized_elem(arr_type)
    return arr_type[1:-1] if arr_type.startswith("[") else None


# Top-500 #107: overloading by arity and parameter types
# (all-A design). Exact-match only after #104 defaults, #105
# named args and #106 variadic packing are resolved per
# candidate; a call matching two candidates through an
# existing coercion (int-literal adaptation, readonly view,
# union wrap, never, empty-array hole) is an ambiguity error,
# never a silent first pick. Return type is not part of an
# overload's identity. Each overload definition is renamed
# to a distinctly mangled name at collect time and the
# checker rewrites each call to the chosen mangled name
# (the generic-instantiation precedent), so infer/codegen
# and every downstream table see unique names.
#
# Mangling: __qasida_ovl__<enc(name)>__<ntparams>__<nparams>
# followed by one __p<enc(type)> segment per parameter
# (__v<enc(elem-array-type)> for the variadic parameter).
# enc() escapes every non-alphanumeric character as
# _<letter> (or _x<hex>), so it is injective, contains no
# "__", and never contains "_" followed by a non-escape
# letter. Type parameters are normalised by position
# ($0, $1, ...) before encoding, so f<T>(x: T) and
# f<U>(x: U) are the same overload identity (a duplicate).
# Collision proof: the marker "qasida_ovl" is reserved --
# any function or struct name containing it is a named
# checker error -- so no user function, generic
# instantiation (name_T...: building the prefix would need
# a base name containing the marker) or method mangling
# (Struct__method: likewise) can produce an overload name.
# A generic overload's instantiation appends
# __inst__<bindings> instead of _<bindings>: "inst" is not
# a valid parameter segment (segments start p/v), so an
# instantiation name is never a concrete overload name.
OVL_PREFIX = "__qasida_ovl__"
_OVL_ESCAPES = {"_": "_u", "[": "_a", "]": "_z", "<": "_l",
                ">": "_g", ",": "_c", " ": "_s", "(": "_p",
                ")": "_q", "-": "_m", ";": "_n", "|": "_v",
                ".": "_d", "?": "_w", "$": "_y", "*": "_t"}


def _ovl_enc(text):
    out = []
    for ch in text:
        if ch.isalnum():
            out.append(ch)
        elif ch in _OVL_ESCAPES:
            out.append(_OVL_ESCAPES[ch])
        else:
            out.append(f"_x{ord(ch):02x}")
    return "".join(out)


def _ovl_norm_type(t, tparams):
    """Type spelling with type params replaced by $index."""
    if not tparams:
        return t
    out = []
    i = 0
    while i < len(t):
        if t[i].isalnum() or t[i] == "_":
            j = i
            while j < len(t) and (t[j].isalnum() or t[j] == "_"):
                j += 1
            tok = t[i:j]
            out.append(f"${tparams.index(tok)}" if tok in tparams else tok)
            i = j
        else:
            out.append(t[i])
            i += 1
    return "".join(out)


def _ovl_identity(fn):
    """Overload identity: (type-param count, parameter types
    with a variadic marker). Return type excluded (F1)."""
    tparams = list(getattr(fn, "type_params", None) or [])
    variadic = getattr(fn, "variadic", -1)
    return (len(tparams),
            tuple(("..." if i == variadic else "")
                  + _ovl_norm_type(pt, tparams)
                  for i, (_pn, pt) in enumerate(fn.params)))


def _ovl_mangle(name, fn):
    tparams = list(getattr(fn, "type_params", None) or [])
    variadic = getattr(fn, "variadic", -1)
    parts = [OVL_PREFIX + _ovl_enc(name), str(len(tparams)),
             str(len(fn.params))]
    for i, (_pn, pt) in enumerate(fn.params):
        seg = ("v" if i == variadic else "p") + _ovl_enc(
            _ovl_norm_type(pt, tparams))
        parts.append(seg)
    return "__".join(parts)


def _ovl_sig(name, fn):
    """Full candidate signature for overload errors (F7)."""
    tparams = list(getattr(fn, "type_params", None) or [])
    variadic = getattr(fn, "variadic", -1)
    params = []
    for i, (pn, pt) in enumerate(fn.params):
        if i == variadic:
            elem = pt[1:-1] if pt.startswith("[") and pt.endswith("]") else pt
            params.append(f"{pn}: ...{elem}")
        else:
            params.append(f"{pn}: {pt}")
    generic = ("<" + ", ".join(tparams) + ">") if tparams else ""
    return f"{name}{generic}({', '.join(params)}) -> {fn.ret}"


def _ovl_candidates(name, group):
    return "; ".join(_ovl_sig(name, fn) for fn in group)



# Top-500 #108: extension methods (all-A design). An
# extension method compiles as an ordinary function under
# __qasida_ext__<enc(receiver pattern)>__<enc(name)>__
# <ntparams>__<nparams> followed by one __p<enc(type)>
# segment per parameter (receiver first), reusing the
# #107 enc()/normalisation (type params by position $0,
# $1, ...), so the identity is injective. Collision
# proof: the marker "qasida_ext" is reserved -- any
# function or struct name containing it is a named
# checker error, exactly like "qasida_ovl" -- so no user
# function, generic instantiation (name_T...), method
# mangling (Struct__method: building the prefix would
# need a struct name containing the marker) or overload
# name (__qasida_ovl__..., a different marker) can
# produce an extension name. A generic extension's
# instantiation appends __inst__<bindings> (the #107
# rule): "inst" is not a valid __p parameter segment,
# so an instantiation name is never a concrete
# extension name.
EXT_PREFIX = "__qasida_ext__"


def _ext_identity(receiver, name, fn):
    """Extension identity: (receiver pattern, name,
    parameter types after the receiver), type params
    normalised by position. Return type excluded (the
    #107 rule). Two extensions with one identity are a
    duplicate-definition error naming both files."""
    tparams = list(getattr(fn, "type_params", None) or [])
    return (_ovl_norm_type(receiver, tparams), name,
            tuple(_ovl_norm_type(pt, tparams)
                  for _pn, pt in fn.params[1:]))


def _ext_mangle(receiver, name, fn):
    tparams = list(getattr(fn, "type_params", None) or [])
    parts = [EXT_PREFIX + _ovl_enc(_ovl_norm_type(receiver, tparams)),
             _ovl_enc(name), str(len(tparams)), str(len(fn.params))]
    for _pn, pt in fn.params:
        parts.append("p" + _ovl_enc(_ovl_norm_type(pt, tparams)))
    return "__".join(parts)


def _ext_sig(receiver, name, fn):
    """Candidate signature for extension errors, in the
    form the user wrote: impl [T] fn first_or(self, d: T)
    -> T, with the receiver shown as `self`."""
    params = ["self"] + [f"{pn}: {pt}" for pn, pt in fn.params[1:]]
    return (f"impl {receiver} fn {name}"
            f"({', '.join(params)}) -> {fn.ret}")


# Top-500 #109: operator overloading (all-A design). Named
# methods inside impl, no new syntax: `a + b` desugars to the
# method call a.add(b), resolved exact-match on (left type,
# operator, right type) under the #107/#108 rules (real
# method or visible extension impl, ambiguity is an error
# naming both, never a silent pick, no implicit conversions,
# no automatic commuted form). Structs only in v1: built-in
# scalar/str/array operator meanings are fixed and an
# operator-named method on a non-struct receiver is a named
# checker error. Ordering desugars through one cmp method
# returning int; equality through eq returning bool ("!="
# is not eq). Compound assignment is parser desugar to
# `a = a + b`, so it exists exactly when the base operator
# does. Mangling reuses the method/extension mangling: a
# lone real operator method is Struct__add; overloaded real
# operator methods (add(Vec2) beside add(int)) and extension
# operator methods use the __qasida_ext__... scheme.
OPERATOR_METHODS = {"+": "add", "-": "sub", "*": "mul",
                    "/": "div", "%": "rem", "==": "eq",
                    "!=": "eq", "<": "cmp", "<=": "cmp",
                    ">": "cmp", ">=": "cmp"}
# Operator method name -> parameters after the receiver.
OPERATOR_ARITY = {"add": 1, "sub": 1, "mul": 1, "div": 1,
                  "rem": 1, "eq": 1, "cmp": 1, "neg": 0}
