"""Opt-in Phase 2 Fat-Strings emitter (`--fat-strings`).

Lowers a safe subset of Qasida programs directly to standalone C11 backed by
`forge_lang/runtime/fstr.h` (`QasFStr`: 24 bytes, 22-byte inline SSO, zero
heap allocations for short strings, O(1) length, embedded-NUL safety, and
zero-copy slice views).

Unsupported constructs raise a named `ForgeError` rather than silently
falling back to NUL-terminated `char*`.
"""

import os

from . import ast_nodes as A
from .checker import make_target
from .compiler import load_program
from .errors import ForgeError

_FSTR_H = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runtime", "fstr.h")

_PRELUDE = """#include <stdbool.h>
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#if defined(__GNUC__) || defined(__clang__)
#define QAS_MAYBE_UNUSED __attribute__((unused))
#else
#define QAS_MAYBE_UNUSED
#endif

static QAS_MAYBE_UNUSED QasFStr qas_fstr_concat_val(QasFStr a, QasFStr b) {
    size_t na = qas_fstr_len(a);
    size_t nb = qas_fstr_len(b);
    QasFStr out = qas_fstr_empty();
    if (na > 0) qas_fstr_push_bytes(&out, qas_fstr_data(&a), na);
    if (nb > 0) qas_fstr_push_bytes(&out, qas_fstr_data(&b), nb);
    return out;
}

static QAS_MAYBE_UNUSED QasFStr qas_fstr_substr_val(QasFStr s, long long start, long long count) {
    size_t n = qas_fstr_len(s);
    if (start < 0 || count < 0 || (size_t)start > n || (size_t)count > n - (size_t)start) {
        fprintf(stderr, "qasida: runtime error: substr out of bounds\\n");
        exit(1);
    }
    return qas_fstr_from_bytes(qas_fstr_data(&s) + (size_t)start, (size_t)count);
}

static QAS_MAYBE_UNUSED void qas_fstr_print_one(QasFStr s) {
    size_t n = qas_fstr_len(s);
    if (n > 0) (void)fwrite(qas_fstr_data(&s), 1, n, stdout);
}

static QAS_MAYBE_UNUSED long long qas_fstr_add_i64(long long a, long long b) {
    long long r = 0;
    if (__builtin_add_overflow(a, b, &r)) {
        fprintf(stderr, "qasida: runtime error: integer overflow\\n");
        exit(1);
    }
    return r;
}

static QAS_MAYBE_UNUSED long long qas_fstr_sub_i64(long long a, long long b) {
    long long r = 0;
    if (__builtin_sub_overflow(a, b, &r)) {
        fprintf(stderr, "qasida: runtime error: integer overflow\\n");
        exit(1);
    }
    return r;
}

static QAS_MAYBE_UNUSED long long qas_fstr_mul_i64(long long a, long long b) {
    long long r = 0;
    if (__builtin_mul_overflow(a, b, &r)) {
        fprintf(stderr, "qasida: runtime error: integer overflow\\n");
        exit(1);
    }
    return r;
}

static QAS_MAYBE_UNUSED long long qas_fstr_div_i64(long long a, long long b) {
    if (b == 0) {
        fprintf(stderr, "qasida: runtime error: division by zero\\n");
        exit(1);
    }
    if (a == INT64_MIN && b == -1) {
        fprintf(stderr, "qasida: runtime error: integer overflow\\n");
        exit(1);
    }
    return a / b;
}

static QAS_MAYBE_UNUSED long long qas_fstr_mod_i64(long long a, long long b) {
    if (b == 0) {
        fprintf(stderr, "qasida: runtime error: modulo by zero\\n");
        exit(1);
    }
    if (a == INT64_MIN && b == -1) {
        fprintf(stderr, "qasida: runtime error: integer overflow\\n");
        exit(1);
    }
    return a % b;
}

static QAS_MAYBE_UNUSED long long qas_fstr_len_drop(QasFStr s) {
    long long n = (long long)qas_fstr_len(s);
    qas_fstr_free(&s);
    return n;
}
"""

_CTYPES = {"int": "long long", "bool": "bool", "str": "QasFStr", "void": "void"}
_ARITH_OPS = {
    "+": "qas_fstr_add_i64",
    "-": "qas_fstr_sub_i64",
    "*": "qas_fstr_mul_i64",
    "/": "qas_fstr_div_i64",
    "%": "qas_fstr_mod_i64",
}
_CMP_OPS = {"==", "!=", "<", "<=", ">", ">="}
_LOGIC_OPS = {"&&", "||"}


def _c_bytes_literal(value):
    raw = value.encode("utf-8")
    out = []
    for b in raw:
        if b == 0:
            out.append("\\000")
        elif b == 10:
            out.append("\\n")
        elif b == 13:
            out.append("\\r")
        elif b == 9:
            out.append("\\t")
        elif b == 92:
            out.append("\\\\")
        elif b == 34:
            out.append('\\"')
        elif 32 <= b <= 126:
            out.append(chr(b))
        else:
            out.append(f"\\{b:03o}")
    return '"' + "".join(out) + '"', len(raw)


def _ctype(t, line=0, col=0):
    if t not in _CTYPES:
        raise ForgeError(f"--fat-strings v2 does not support type '{t}' yet", line, col)
    return _CTYPES[t]


class _FatGen:
    def __init__(self, program, types):
        self.program = program
        self.types = types
        self.lines = []
        self.indent = 0
        self.fn_rets = {fn.name: fn.ret for fn in program.funcs}
        self.locals = []
        self.str_vars = set()
        self.loop_depths = []

    def _emit(self, text):
        self.lines.append("    " * self.indent + text)

    def _etype(self, expr):
        return self.types.get(id(expr), "")

    def _push_scope(self):
        self.locals.append([])

    def _pop_scope(self, skip_var=None):
        frame = self.locals.pop()
        for nm in reversed(frame):
            if nm != skip_var:
                self._emit(f"qas_fstr_free(&{nm});")
                self.str_vars.discard(nm)

    def _emit_cleanup_to(self, depth, skip_var=None):
        for frame in reversed(self.locals[depth:]):
            for nm in reversed(frame):
                if nm != skip_var:
                    self._emit(f"qas_fstr_free(&{nm});")

    def _emit_all_cleanup(self, skip_var=None):
        self._emit_cleanup_to(0, skip_var=skip_var)

    def _gen_expr(self, expr):
        if isinstance(expr, A.IntLit):
            return f"{expr.value}LL"
        if isinstance(expr, A.BoolLit):
            return "true" if expr.value else "false"
        if isinstance(expr, A.StrLit):
            lit, nbytes = _c_bytes_literal(expr.value)
            return f"qas_fstr_from_bytes({lit}, {nbytes}u)"
        if isinstance(expr, A.Var):
            return expr.name
        if isinstance(expr, A.UnaryOp):
            return self._gen_unary(expr)
        if isinstance(expr, A.BinOp):
            return self._gen_binop(expr)
        if isinstance(expr, A.Call):
            return self._gen_call(expr)
        raise ForgeError(f"--fat-strings v2 does not support expr {type(expr).__name__}",
                         getattr(expr, "line", 0), getattr(expr, "col", 0))

    def _gen_unary(self, expr):
        inner = self._gen_expr(expr.expr)
        if expr.op == "!":
            return f"(!({inner}))"
        if expr.op == "-":
            return f"qas_fstr_sub_i64(0LL, {inner})"
        raise ForgeError(f"--fat-strings v2 does not support unary '{expr.op}'", expr.line, expr.col)

    def _gen_binop(self, expr):
        lt = self._etype(expr.left)
        lc = self._gen_expr(expr.left)
        rc = self._gen_expr(expr.right)
        if lt == "str" and expr.op == "+":
            return f"qas_fstr_concat_val({lc}, {rc})"
        if lt == "str" and expr.op in ("==", "!="):
            cmp_expr = f"(qas_fstr_eq(&({lc}), &({rc})) != 0)"
            return cmp_expr if expr.op == "==" else f"(!{cmp_expr})"
        if expr.op in _ARITH_OPS:
            return f"{_ARITH_OPS[expr.op]}({lc}, {rc})"
        if expr.op in _CMP_OPS or expr.op in _LOGIC_OPS:
            return f"(({lc}) {expr.op} ({rc}))"
        raise ForgeError(f"--fat-strings v2 does not support operator '{expr.op}' on '{lt}'",
                         expr.line, expr.col)

    def _gen_call(self, expr):
        if expr.name == "len" and len(expr.args) == 1:
            arg = expr.args[0]
            if isinstance(arg, A.Var):
                return f"((long long)qas_fstr_len({self._gen_expr(arg)}))"
            return f"qas_fstr_len_drop({self._gen_expr(arg)})"
        if expr.name == "substr" and len(expr.args) == 3:
            s = self._gen_expr(expr.args[0])
            lo = self._gen_expr(expr.args[1])
            cnt = self._gen_expr(expr.args[2])
            return f"qas_fstr_substr_val({s}, {lo}, {cnt})"
        if expr.name == "fstr_heap_allocs" and len(expr.args) == 0:
            return "((long long)qas_fstr_heap_allocs)"
        if expr.name in self.fn_rets:
            args_c = ", ".join(self._gen_expr(a) for a in expr.args)
            return f"{expr.name}({args_c})"
        raise ForgeError(f"--fat-strings v2 does not support call '{expr.name}()'",
                         expr.line, expr.col)

    def _emit_print(self, call, newline):
        for i, arg in enumerate(call.args):
            if i > 0:
                self._emit('putchar(\' \');')
            at = self._etype(arg)
            ac = self._gen_expr(arg)
            if at == "str":
                if isinstance(arg, A.Var):
                    self._emit(f"qas_fstr_print_one({ac});")
                else:
                    self._emit(f"{{ QasFStr _ps = {ac}; qas_fstr_print_one(_ps); qas_fstr_free(&_ps); }}")
            elif at == "int":
                self._emit(f'printf("%lld", (long long)({ac}));')
            elif at == "bool":
                self._emit(f'fputs(({ac}) ? "true" : "false", stdout);')
            else:
                raise ForgeError(f"--fat-strings v2 cannot print type '{at}'", call.line, call.col)
        if newline:
            self._emit("putchar('\\n');")

    def _gen_stmt(self, stmt):
        if isinstance(stmt, A.Let):
            t = _ctype(self._etype(stmt.expr) if stmt.ann is None else stmt.ann, stmt.line, stmt.col)
            self._emit(f"{t} {stmt.name} = {self._gen_expr(stmt.expr)};")
            if t == "QasFStr":
                self.locals[-1].append(stmt.name)
                self.str_vars.add(stmt.name)
            return
        if isinstance(stmt, A.Assign):
            if stmt.name in self.str_vars:
                self._emit(f"{{ QasFStr _nv = {self._gen_expr(stmt.expr)}; qas_fstr_free(&{stmt.name}); {stmt.name} = _nv; }}")
            else:
                self._emit(f"{stmt.name} = {self._gen_expr(stmt.expr)};")
            return
        if isinstance(stmt, A.ExprStmt):
            if isinstance(stmt.expr, A.Call) and stmt.expr.name in ("print", "println"):
                self._emit_print(stmt.expr, stmt.expr.name == "println")
                return
            self._emit(f"(void)({self._gen_expr(stmt.expr)});")
            return
        if isinstance(stmt, A.Return):
            self._gen_return(stmt)
            return
        if isinstance(stmt, A.If):
            self._gen_if(stmt)
            return
        if isinstance(stmt, A.While):
            self._emit(f"while ({self._gen_expr(stmt.cond)}) {{")
            self.indent += 1
            self.loop_depths.append(len(self.locals))
            self._push_scope()
            for s in stmt.body.stmts:
                self._gen_stmt(s)
            self._pop_scope()
            self.loop_depths.pop()
            self.indent -= 1
            self._emit("}")
            return
        if isinstance(stmt, A.For) and isinstance(stmt.expr, A.RangeLit):
            self._gen_for_range(stmt)
            return
        if isinstance(stmt, A.Break):
            self._emit_cleanup_to(self.loop_depths[-1])
            self._emit("break;")
            return
        if isinstance(stmt, A.Continue):
            self._emit_cleanup_to(self.loop_depths[-1])
            self._emit("continue;")
            return
        raise ForgeError(f"--fat-strings v2 does not support stmt {type(stmt).__name__}",
                         getattr(stmt, "line", 0), getattr(stmt, "col", 0))

    def _gen_for_range(self, stmt):
        rng = stmt.expr
        lo = self._gen_expr(rng.start)
        hi = self._gen_expr(rng.end)
        self._emit(f"{{ long long _fhi = {hi}; for (long long {stmt.name} = {lo}; {stmt.name} < _fhi; {stmt.name}++) {{")
        self.indent += 1
        self.loop_depths.append(len(self.locals))
        self._push_scope()
        for s in stmt.body.stmts:
            self._gen_stmt(s)
        self._pop_scope()
        self.loop_depths.pop()
        self.indent -= 1
        self._emit("} }")

    def _gen_return(self, stmt):
        if stmt.expr is None:
            self._emit_all_cleanup()
            self._emit("return;")
            return
        skip = stmt.expr.name if isinstance(stmt.expr, A.Var) else None
        if skip is not None and self._etype(stmt.expr) == "str":
            self._emit_all_cleanup(skip_var=skip)
            self._emit(f"return {skip};")
            return
        rt = _ctype(self._etype(stmt.expr), stmt.line, stmt.col)
        self._emit(f"{rt} _ret = {self._gen_expr(stmt.expr)};")
        self._emit_all_cleanup()
        self._emit("return _ret;")

    def _gen_if(self, stmt):
        self._emit(f"if ({self._gen_expr(stmt.cond)}) {{")
        self.indent += 1
        self._push_scope()
        for s in stmt.then.stmts:
            self._gen_stmt(s)
        self._pop_scope()
        self.indent -= 1
        if stmt.els is not None:
            self._emit("} else {")
            self.indent += 1
            self._push_scope()
            for s in stmt.els.stmts:
                self._gen_stmt(s)
            self._pop_scope()
            self.indent -= 1
        self._emit("}")

    def emit(self):
        if (self.program.structs or self.program.enums
                or getattr(self.program, "extern_fns", None)):
            raise ForgeError("--fat-strings v2 supports scalar/str functions only (no structs/enums/externs yet)")
        with open(_FSTR_H, encoding="utf-8") as f:
            fstr_hdr = f.read()
        self.lines.append(fstr_hdr)
        self.lines.append(_PRELUDE)
        for fn in self.program.funcs:
            cname = "main" if fn.name == "main" else fn.name
            rt = "int" if fn.name == "main" else _ctype(fn.ret, fn.line, fn.col)
            params = ", ".join(f"{_ctype(pt, fn.line, fn.col)} {pn}" for pn, pt in fn.params)
            self.lines.append(f"{rt} {cname}({params or 'void'});")
        self.lines.append("")
        for fn in self.program.funcs:
            cname = "main" if fn.name == "main" else fn.name
            rt = "int" if fn.name == "main" else _ctype(fn.ret, fn.line, fn.col)
            params = ", ".join(f"{_ctype(pt, fn.line, fn.col)} {pn}" for pn, pt in fn.params)
            self._emit(f"{rt} {cname}({params or 'void'}) {{")
            self.indent += 1
            self._push_scope()
            for s in fn.body.stmts:
                self._gen_stmt(s)
            self._pop_scope()
            self.indent -= 1
            self._emit("}")
        return "\n".join(self.lines) + "\n"


def compile_file_fat_strings(path, mode="safe"):
    """Compile a Qasida file to standalone C11 backed by `QasFStr` (24B SSO, NUL-safe)."""
    from .checker import check
    from .infer import infer_types
    program = load_program(path)
    tgt = make_target("native", mode=mode, freestanding=False)
    check(program, target=tgt)
    types = infer_types(program)
    return _FatGen(program, types).emit()
