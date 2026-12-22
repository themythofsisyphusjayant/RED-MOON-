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


STMT_BUILTINS = {"print", "println", "push", "pin", "fail", "assert", "poke32",
                 "mmap_set", "mmap_close", "mmap_set32",
                 "csr_write", "csr_set", "csr_clear",
                 "fail_compile", "eprintln", "asm", "fence"}


EXPR_BUILTINS = {"len", "range", "clock_micros", "panicked_tasks", "last_errno", "try_read_file", "try_read_bytes", "sqrt", "exp", "log", "sin", "cos", "tan", "pow", "abs",
                 "wrapping_add", "wrapping_sub", "wrapping_mul", "wrapping_neg",
                 "read_file", "read_line", "write_file", "read_bytes", "write_bytes",
                 "file_exists", "args", "parse_int", "parse_float",
                 "run_command",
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
                 "peek32", "csr_read", "ecall", "ecall3",
                 "mkdir", "readdir", "try_readdir", "rename", "symlink",
                 "readlink", "try_readlink", "chmod", "chown",
                 "stat_mode", "stat_uid", "stat_gid", "is_dir",
                 "str_compare"}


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


def elem_type(arr_type):
    from .sizedarrays import is_sized_array, sized_elem
    if is_readonly(arr_type):
        return elem_type(readonly_inner(arr_type))
    if is_sized_array(arr_type):
        return sized_elem(arr_type)
    return arr_type[1:-1] if arr_type.startswith("[") else None


