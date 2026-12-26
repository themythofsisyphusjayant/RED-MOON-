"""Constant-folding optimizer pass (Top-500 #410).

Evaluates constant expressions at compile time: integer/float/
bool literal arithmetic, comparisons, logic, unary minus/not,
and literal casts. The pass is semantics-preserving by
construction — it folds only when the runtime result is certain:

- integer results must fit in i64 (checked arithmetic would
  otherwise fail at runtime; that failure must not move to
  compile time, so overflowing expressions are left alone);
- division/modulo by zero and INT_MIN / -1 are left alone
  (runtime keeps its named failure);
- float results must be finite (no folded inf/NaN literals);
- operator-overloaded nodes (checker-stamped `resolved`) are
  never folded — they are method calls, not arithmetic;
- short-circuit folds (`false && x`, `true || x`) only drop the
  side that would never evaluate.

Opt-in via QASIDA_CONST_FOLD=1 in the Python compiler driver
(compile_file), so default emit stays byte-identical to the
hosted compiler until the hosted mirror lands. Returns the
number of expressions folded, for dump/test proof.
"""
import dataclasses
import math

from . import ast_nodes as A

_I64_MIN = -(1 << 63)
_I64_MAX = (1 << 63) - 1


def _fits(v):
    return _I64_MIN <= v <= _I64_MAX


def _fold_binop(node):
    if getattr(node, "resolved", None):
        return None
    op, left, right = node.op, node.left, node.right
    # Short-circuit: the dropped side never evaluates.
    if op in ("&&", "and") and isinstance(left, A.BoolLit):
        return A.BoolLit(False, node.line, node.col) if not left.value else right
    if op in ("||", "or") and isinstance(left, A.BoolLit):
        return A.BoolLit(True, node.line, node.col) if left.value else right
    if isinstance(left, A.IntLit) and isinstance(right, A.IntLit):
        a, b = left.value, right.value
        if op in ("+", "-", "*"):
            v = {"+" : a + b, "-": a - b, "*": a * b}[op]
            return A.IntLit(v, node.line, node.col) if _fits(v) else None
        if op in ("/", "%"):
            if b == 0 or (a == _I64_MIN and b == -1):
                return None
            q = abs(a) // abs(b)
            if (a < 0) != (b < 0):
                q = -q
            v = q if op == "/" else a - q * b
            return A.IntLit(v, node.line, node.col)
        if op in ("<<", ">>"):
            if not 0 <= b < 64:
                return None
            v = a << b if op == "<<" else a >> b
            return A.IntLit(v, node.line, node.col) if _fits(v) else None
        if op in ("==", "!=", "<", "<=", ">", ">="):
            v = {"==": a == b, "!=": a != b, "<": a < b,
                 "<=": a <= b, ">": a > b, ">=": a >= b}[op]
            return A.BoolLit(v, node.line, node.col)
        return None
    if isinstance(left, A.FloatLit) and isinstance(right, A.FloatLit):
        a, b = left.value, right.value
        if op in ("+", "-", "*", "/"):
            if op == "/" and b == 0.0:
                return None
            v = {"+" : a + b, "-": a - b, "*": a * b, "/": a / b}[op]
            if not math.isfinite(v):
                return None
            return A.FloatLit(v, node.line, node.col)
        if op in ("==", "!=", "<", "<=", ">", ">="):
            v = {"==": a == b, "!=": a != b, "<": a < b,
                 "<=": a <= b, ">": a > b, ">=": a >= b}[op]
            return A.BoolLit(v, node.line, node.col)
        return None
    if isinstance(left, A.BoolLit) and isinstance(right, A.BoolLit):
        if op in ("&&", "and"):
            return A.BoolLit(left.value and right.value,
                             node.line, node.col)
        if op in ("||", "or"):
            return A.BoolLit(left.value or right.value,
                             node.line, node.col)
        if op in ("==", "!="):
            v = left.value == right.value
            return A.BoolLit(v if op == "==" else not v,
                             node.line, node.col)
    if isinstance(left, A.StrLit) and isinstance(right, A.StrLit):
        if op == "+":
            return A.StrLit(left.value + right.value,
                            node.line, node.col)
        if op in ("==", "!="):
            v = left.value == right.value
            return A.BoolLit(v if op == "==" else not v,
                             node.line, node.col)
    return None


def _fold_unary(node):
    if getattr(node, "resolved", None):
        return None
    inner = node.expr
    if node.op == "-" and isinstance(inner, A.IntLit):
        v = -inner.value
        return A.IntLit(v, node.line, node.col) if _fits(v) else None
    if node.op == "-" and isinstance(inner, A.FloatLit):
        return A.FloatLit(-inner.value, node.line, node.col)
    if node.op == "!" and isinstance(inner, A.BoolLit):
        return A.BoolLit(not inner.value, node.line, node.col)
    return None


def _fold_cast(node):
    inner = node.expr
    if node.target == "float" and isinstance(inner, A.IntLit):
        return A.FloatLit(float(inner.value), node.line, node.col)
    if node.target == "int" and isinstance(inner, A.FloatLit):
        if not math.isfinite(inner.value):
            return None
        v = int(inner.value)
        return A.IntLit(v, node.line, node.col) if _fits(v) else None
    return None


class _Folder:
    def __init__(self):
        self.count = 0

    def walk(self, node):
        if isinstance(node, list):
            return [self.walk(v) for v in node]
        if not dataclasses.is_dataclass(node):
            return node
        for field in dataclasses.fields(node):
            value = getattr(node, field.name)
            if isinstance(value, list) or dataclasses.is_dataclass(value):
                setattr(node, field.name, self.walk(value))
        folded = None
        if isinstance(node, A.BinOp):
            folded = _fold_binop(node)
        elif isinstance(node, A.UnaryOp):
            folded = _fold_unary(node)
        elif isinstance(node, A.Cast):
            folded = _fold_cast(node)
        if folded is not None and folded is not node:
            self.count += 1
            return folded
        return node


def fold_constants(program):
    """Fold constant expressions in place; return the fold count."""
    folder = _Folder()
    folder.walk(program)
    return folder.count
