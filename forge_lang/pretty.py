"""Qasida formatter (qasida fmt).

Parses a .fg file and re-emits it in canonical style: 4-space
indentation, one space around binary operators, `else if` chains
kept as chains, struct literals on one line. The output is
idempotent: formatting formatted code gives the same text.
Only the language constructs in SPEC_V2.md are supported; a file
that does not parse is left untouched and the parse error is
reported by the caller.
"""
from . import ast_nodes as A
from .errors import ForgeError
from .lexer import tokenize
from .parser import Parser

PREC = {"||": 1, "&&": 2, "|": 3, "^": 4, "&": 5,
        "==": 6, "!=": 6,
        "<": 7, "<=": 7, ">": 7, ">=": 7,
        "<<": 8, ">>": 8,
        "+": 9, "-": 9, "*": 10, "/": 10, "%": 10}


def escape_str(value):
    out = []
    for ch in value:
        mapping = {"\n": "\\n", "\t": "\\t", "\r": "\\r",
                   "\\": "\\\\", '"': '\\"', "\0": "\\0"}
        out.append(mapping.get(ch, ch))
    return '"' + "".join(out) + '"'


def expr_prec(expr):
    if isinstance(expr, A.BinOp):
        return PREC[expr.op]
    if isinstance(expr, A.NamedExpr):
        # Top-500 #72: `:=` is the loosest operator.
        return 0
    return 99


def _fmt_lambda(expr):
    # Lambda (Top-500 #101): the body formats multi-line,
    # relative to indent 0 — Formatter.emit pads every line
    # of a multi-line statement text, so nesting composes.
    params = fmt_params(expr.params)
    ret = f" -> {expr.ret}" if expr.ret != "void" else ""
    if getattr(expr, "capabilities", None) is not None:
        ret += (" capabilities " + ", ".join(expr.capabilities)
                if expr.capabilities
                else " capabilities none")
    if getattr(expr, "needs", None):
        ret += " needs { " + ", ".join(expr.needs) + " }"
    if getattr(expr, "fails", None) is not None:
        ret += (" fails { " + ", ".join(expr.fails) + " }"
                if expr.fails else " fails {}")
    if not expr.body.stmts:
        return f"fn({params}){ret} {{}}"
    sub = Formatter()
    sub.fmt_block(expr.body, 1)
    lines = [f"fn({params}){ret} {{"]
    lines.extend(sub.lines)
    lines.append("}")
    return "\n".join(lines)


def fmt_expr(expr, parent_prec=0):
    if isinstance(expr, A.IntLit):
        return str(expr.value)
    if isinstance(expr, A.FloatLit):
        # Keep a decimal point so the value stays a float literal.
        s = repr(float(expr.value))
        return s if "." in s or "e" in s else s + ".0"
    if isinstance(expr, A.StrLit):
        return escape_str(expr.value)
    if isinstance(expr, A.BoolLit):
        return "true" if expr.value else "false"
    if isinstance(expr, A.Var):
        return expr.name
    if isinstance(expr, A.ArrayLit):
        return "[" + ", ".join(fmt_expr(e) for e in expr.elems) + "]"
    if isinstance(expr, A.TupleLit):
        return "(" + ", ".join(fmt_expr(e) for e in expr.elems) + ")"
    if isinstance(expr, A.StructLit):
        inner = ", ".join(f"{f}: {fmt_expr(e)}" for f, e in expr.fields)
        return f"{expr.name} {{ {inner} }}" if inner else f"{expr.name} {{}}"
    if isinstance(expr, A.FieldAccess):
        return f"{fmt_expr(expr.base, 99)}.{expr.field}"
    if isinstance(expr, A.TupleIndex):
        return f"{fmt_expr(expr.base, 99)}.{expr.index}"
    if isinstance(expr, A.RangeLit):
        return f"{fmt_expr(expr.start, 99)}..{fmt_expr(expr.end, 99)}"
    if isinstance(expr, A.Spread):
        return f"...{fmt_expr(expr.expr, 99)}"
    if isinstance(expr, A.NamedArg):
        # Top-500 #105: a named argument prints `name: value`
        # with the same ": " the struct-literal printer uses.
        return f"{expr.name}: {fmt_expr(expr.expr)}"
    if isinstance(expr, A.MethodCall):
        return (f"{fmt_expr(expr.base, 99)}.{expr.method}"
                f"({', '.join(fmt_expr(a) for a in expr.args)})")
    if isinstance(expr, A.Index):
        return f"{fmt_expr(expr.base, 99)}[{fmt_expr(expr.index)}]"
    if isinstance(expr, A.Cast):
        return f"{fmt_expr(expr.expr, 99)} as {expr.target}"
    if isinstance(expr, A.UnaryOp):
        return f"{expr.op}{fmt_expr(expr.expr, 99)}"
    if isinstance(expr, A.BinOp):
        p = PREC[expr.op]
        left = fmt_expr(expr.left, p)
        # Right operand needs parens at equal precedence too: for
        # non-associative ops (int division, float rounding, checked
        # overflow) a * (b / c) is not a * b / c.
        right = fmt_expr(expr.right, p + 1)
        text = f"{left} {expr.op} {right}"
        return f"({text})" if p < parent_prec else text
    if isinstance(expr, A.Call):
        return f"{expr.name}({', '.join(fmt_expr(a) for a in expr.args)})"
    if isinstance(expr, A.IndirectCall):
        # handlers[i](x) — the callee is an expression, not a name
        # (Top-500 #103).
        return (f"{fmt_expr(expr.callee, 99)}"
                f"({', '.join(fmt_expr(a) for a in expr.args)})")
    if isinstance(expr, A.Try):
        return f"{fmt_expr(expr.expr, 99)}?"
    if isinstance(expr, A.NamedExpr):
        # Top-500 #72: `:=` is the loosest operator, so fmt
        # ALWAYS parenthesises a walrus — load-bearing, not
        # cosmetic: `x := f() > 0` would re-parse as
        # `x := (f() > 0)`, a different program.
        return f"({expr.name} := {fmt_expr(expr.expr)})"
    if isinstance(expr, A.Lambda):
        return _fmt_lambda(expr)
    raise ForgeError(f"formatter: unsupported expression {type(expr).__name__}")


def fmt_params(params, defaults=None, variadic=-1):
    """Top-500 #104: `name: type` per param, `name: type = <default>`
    for a defaulted one (the default formats via fmt_expr).
    Top-500 #106: the variadic parameter formats as
    `name: ...T` (the stored type is the array "[T]"; one
    bracket pair is stripped back to the element type)."""
    parts = []
    for i, (n, t) in enumerate(params):
        if i == variadic:
            elem = t[1:-1] if t.startswith("[") and t.endswith("]") else t
            parts.append(f"{n}: ...{elem}")
            continue
        d = defaults[i] if defaults and i < len(defaults) else None
        if t.startswith("mut "):
            n, t = f"mut {n}", t[4:]
        if d is None:
            parts.append(f"{n}: {t}")
        else:
            parts.append(f"{n}: {t} = {fmt_expr(d)}")
    return ", ".join(parts)


class Formatter:
    def __init__(self):
        self.lines = []

    def emit(self, indent, text=""):
        if not text:
            self.lines.append("")
            return
        # A multi-line text (a lambda body) gets the indent on
        # every line, not just the first, so nested lambdas
        # compose at the right depth (Top-500 #101).
        pad = "    " * indent
        self.lines.append("\n".join(pad + line if line else ""
                                    for line in text.split("\n")))

    def _fmt_trait(self, td):
        self.emit(0, f"trait {td.name} {{")
        for i, (mname, params, ret, _ml, _mc, body,
                has_self) in enumerate(td.methods):
            ps = ", ".join(
                f"mut {n}: {t[4:]}" if t.startswith("mut ")
                else f"{n}: {t}" for n, t in params)
            if has_self:
                ps = "self" + (", " + ps if ps else "")
            rs = f" -> {ret}" if ret != "void" else ""
            if body is None:
                self.emit(1, f"fn {mname}({ps}){rs};")
            else:
                # Top-500 #110: default method body.
                self.emit(1, f"fn {mname}({ps}){rs} {{")
                self.fmt_block(body, 2)
                self.emit(1, "}")
                if i < len(td.methods) - 1:
                    self.emit(1)
        self.emit(0, "}")
        self.emit(0)

    def _fmt_clauses(self, fn):
        # One clause per line, indented, fixed order
        # (requires, ensures, effect, capabilities, fails,
        # assurance), between signature and body.
        if fn.requires is not None:
            self.emit(1, f"requires {fmt_expr(fn.requires)}")
        if fn.ensures is not None:
            self.emit(1, f"ensures {fmt_expr(fn.ensures)}")
        if getattr(fn, "effect", None) is not None:
            self.emit(1, f"effect {fn.effect}")
        if getattr(fn, "capabilities", None) is not None:
            caps = fn.capabilities
            if caps == "partial":
                shown = "partial"
            elif caps:
                shown = ", ".join(caps)
            else:
                shown = "none"
            self.emit(1, f"capabilities {shown}")
        if getattr(fn, "needs", None) is not None:
            self.emit(1, "needs { " + ", ".join(fn.needs) + " }")
        if getattr(fn, "fails", None) is not None:
            self.emit(1, "fails { " + ", ".join(fn.fails) + " }"
                      if fn.fails else "fails {}")
        if getattr(fn, "row_var", None) is not None:
            self.emit(1, f"row {fn.row_var}")
        if getattr(fn, "assurance", None) is not None:
            self.emit(1, f"assurance {fn.assurance}")

    def fmt_program(self, prog):
        if getattr(prog, "effect_default", None) is not None \
                or getattr(prog, "capabilities_default", None) \
                is not None \
                or getattr(prog, "assurance_default", None) is not None:
            # File-level effect/capabilities/assurance
            # defaults: canonical position is the first
            # lines, before the imports (effect, then
            # capabilities, then assurance).
            if getattr(prog, "effect_default", None) is not None:
                self.emit(0, f"effect {prog.effect_default};")
            if getattr(prog, "capabilities_default", None) \
                    is not None:
                caps = prog.capabilities_default
                shown = ", ".join(caps) if caps else "none"
                self.emit(0, f"capabilities {shown};")
            if getattr(prog, "assurance_default", None) is not None:
                self.emit(0, f"assurance {prog.assurance_default};")
            if prog.imports or prog.structs or prog.funcs \
                    or prog.enums or prog.traits or prog.impls \
                    or prog.aliases or prog.newtypes:
                self.emit(0)
        for imp in prog.imports:
            self.emit(0, f'import {escape_str(imp)};')
        if prog.imports and (prog.structs or prog.funcs or prog.enums):
            self.emit(0)
        for sd in (prog.structs or []):
            tp = f"<{', '.join(sd.type_params)}>" if getattr(sd, "type_params", None) else ""
            self.emit(0, f"struct {sd.name}{tp} {{")
            embeds = set(getattr(sd, "embeds", None) or [])
            for fname, ftype in sd.fields:
                if fname in embeds and fname == ftype:
                    # Top-500 #111: an embed prints as written,
                    # not as the type-named field it stores.
                    self.emit(1, f"embed {ftype};")
                else:
                    self.emit(1, f"{fname}: {ftype};")
            if getattr(sd, "invariant", None) is not None:
                # Invariants v1: one clause line after the fields.
                self.emit(1, f"invariant {fmt_expr(sd.invariant)};")
            self.emit(0, "}")
            self.emit(0)
        for ed in (prog.enums or []):
            tp = f"<{', '.join(ed.type_params)}>" if getattr(ed, "type_params", None) else ""
            payloads = getattr(ed, "variant_payloads", None) or {}
            parts = []
            for v in ed.variants:
                pt = payloads.get(v)
                parts.append(f"{v}({pt})" if pt is not None else v)
            self.emit(0, f"enum {ed.name}{tp} {{ {', '.join(parts)} }}")
            self.emit(0)
        for td in (getattr(prog, "traits", None) or []):
            self._fmt_trait(td)
        for idf in (getattr(prog, "impls", None) or []):
            head = (f"impl {idf.trait} for {idf.struct} {{"
                    if idf.trait is not None else f"impl {idf.struct} {{")
            self.emit(0, head)
            for i, fn in enumerate(idf.methods):
                params = fmt_params(fn.params)
                ret = f" -> {fn.ret}" if fn.ret != "void" else ""
                self.emit(1, f"fn {fn.name}({params}){ret} {{")
                self.fmt_block(fn.body, 2)
                self.emit(1, "}")
                if i < len(idf.methods) - 1:
                    self.emit(1)
            self.emit(0, "}")
            self.emit(0)
        for ad in (getattr(prog, "aliases", None) or []):
            # Refinement types v1: keep the predicate, or fmt
            # would silently drop the check it declares.
            refine = getattr(ad, "refine", None)
            pred = ""
            if refine:
                pred = " where " + " && ".join(
                    f"self {op} {bound}" for op, bound in refine)
            self.emit(0, f"type {ad.name} = {ad.target}{pred};")
            self.emit(0)
        for nd in (getattr(prog, "newtypes", None) or []):
            self.emit(0, f"newtype {nd.name} = {nd.target};")
            self.emit(0)
        for i, fn in enumerate(prog.funcs):
            params = fmt_params(fn.params, getattr(fn, "defaults", None),
                                getattr(fn, "variadic", -1))
            ret = f" -> {fn.ret}" if fn.ret != "void" else ""
            tp_items = list(getattr(fn, "type_params", None) or []) + [
                f"row {r}" for r in (
                    getattr(fn, "row_params", None) or [])]
            tp = f"<{', '.join(tp_items)}>" if tp_items else ""
            if getattr(fn, "is_extern", False):
                self.emit(0, f"extern fn {fn.name}({params}){ret};")
            elif any(getattr(fn, a, None) is not None for a in
                     ("requires", "ensures", "effect",
                      "capabilities", "needs", "fails",
                      "row_var", "assurance")):
                # Contracts v1 + effect/capability/fails/
                # assurance levels: one clause per line,
                # indented, fixed order (requires, ensures,
                # effect, capabilities, fails, assurance),
                # between the
                # signature and the body.
                self.emit(0, f"fn {fn.name}{tp}({params}){ret}")
                self._fmt_clauses(fn)
                self.emit(0, "{")
                self.fmt_block(fn.body, 1)
                self.emit(0, "}")
            else:
                self.emit(0, f"fn {fn.name}{tp}({params}){ret} {{")
                self.fmt_block(fn.body, 1)
                self.emit(0, "}")
            if i < len(prog.funcs) - 1:
                self.emit(0)
        # Trim trailing blank lines, keep one final newline.
        while self.lines and self.lines[-1] == "":
            self.lines.pop()
        return "\n".join(self.lines) + "\n"

    def fmt_block(self, block, indent):
        for stmt in block.stmts:
            self.fmt_stmt(stmt, indent)

    def _fmt_assign(self, stmt, indent):
        # #109: keep the compound spelling (expr is the
        # desugared BinOp; its right side is the rhs).
        if isinstance(stmt, A.Assign):
            target = stmt.name
        elif isinstance(stmt, A.IndexAssign):
            target = fmt_expr(stmt.base)
        else:
            target = fmt_expr(stmt.target)
        op = getattr(stmt, "op", "")
        if op:
            self.emit(indent, f"{target} {op} "
                              f"{fmt_expr(stmt.expr.right)};")
            return
        self.emit(indent, f"{target} = {fmt_expr(stmt.expr)};")

    def _fmt_match(self, stmt, indent):
        self.emit(indent, f"match {fmt_expr(stmt.expr)} {{")
        for pat, body in stmt.arms:
            pat_text = A.pattern_text(pat)
            if pat.kind == "variant" and pat.binding:
                pat_text = f"{pat_text}({pat.binding})"
            self.emit(indent + 1, f"{pat_text} => {{")
            self.fmt_block(body, indent + 2)
            self.emit(indent + 1, "}")
        self.emit(indent, "}")

    def fmt_stmt(self, stmt, indent):
        if isinstance(stmt, A.Block):
            self.emit(indent, "{")
            self.fmt_block(stmt, indent + 1)
            self.emit(indent, "}")
            return
        if isinstance(stmt, A.Provide):
            binds = ", ".join(
                f"{kind}: {fmt_expr(expr)}"
                for kind, expr in stmt.bindings)
            self.emit(indent, f"provide {{ {binds} }} {{")
            self.fmt_block(stmt.body, indent + 1)
            self.emit(indent, "}")
            return
        if isinstance(stmt, A.Let):
            mut = " mut" if stmt.mutable else ""
            ann = f": {stmt.ann}" if stmt.ann else ""
            self.emit(indent, f"let{mut} {stmt.name}{ann} = {fmt_expr(stmt.expr)};")
            return
        if isinstance(stmt, (A.Assign, A.IndexAssign, A.FieldAssign)):
            self._fmt_assign(stmt, indent)
            return
        if isinstance(stmt, A.Match):
            self._fmt_match(stmt, indent)
            return
        if isinstance(stmt, A.Spawn):
            self.emit(indent, f"spawn {fmt_expr(stmt.call)};")
            return
        if isinstance(stmt, A.Defer):
            self.emit(indent, f"defer {fmt_expr(stmt.call)};")
            return
        if isinstance(stmt, A.Scope):
            self.emit(indent, "scope {")
            self.fmt_block(stmt.body, indent + 1)
            self.emit(indent, "}")
            return
        if isinstance(stmt, A.ComptimeIf):
            # Top-500 #70: canonical `comptime if <pred> {` with
            # the predicate printed precedence-aware (no redundant
            # parentheses); `else comptime if` chains like `else if`.
            self.emit(indent, f"comptime if {A.pred_text(stmt.pred)} {{")
            self.fmt_block(stmt.then, indent + 1)
            if stmt.els is None:
                self.emit(indent, "}")
            elif len(stmt.els.stmts) == 1 and isinstance(stmt.els.stmts[0], A.ComptimeIf):
                inner = stmt.els.stmts[0]
                self.emit(indent, f"}} else comptime if {A.pred_text(inner.pred)} {{")
                self.fmt_block(inner.then, indent + 1)
                if inner.els is not None:
                    self.fmt_comptime_else(inner.els, indent)
                else:
                    self.emit(indent, "}")
            else:
                self.emit(indent, "} else {")
                self.fmt_block(stmt.els, indent + 1)
                self.emit(indent, "}")
            return
        if isinstance(stmt, A.If):
            self.emit(indent, f"if {fmt_expr(stmt.cond)} {{")
            self.fmt_block(stmt.then, indent + 1)
            if stmt.els is None:
                self.emit(indent, "}")
            elif len(stmt.els.stmts) == 1 and isinstance(stmt.els.stmts[0], A.If):
                # else-if chain: emit '} else if ... {' as its own line,
                # then the inner then-block, then the chain tail.
                inner = stmt.els.stmts[0]
                self.emit(indent, f"}} else if {fmt_expr(inner.cond)} {{")
                self.fmt_block(inner.then, indent + 1)
                if inner.els is not None:
                    self.fmt_else(inner.els, indent)
                else:
                    self.emit(indent, "}")
            else:
                self.emit(indent, "} else {")
                self.fmt_block(stmt.els, indent + 1)
                self.emit(indent, "}")
            return
        if isinstance(stmt, A.While):
            # Top-500 #62: the label prefix round-trips on its own
            # line head (`outer: while ... {`).
            prefix = f"{stmt.label}: " if getattr(stmt, "label", None) is not None else ""
            self.emit(indent, f"{prefix}while {fmt_expr(stmt.cond)} {{")
            self.fmt_block(stmt.body, indent + 1)
            self.emit(indent, "}")
            return
        if isinstance(stmt, A.ParallelFor):
            # GPU backend (Phase 1): checked BEFORE the For branch
            # (ParallelFor subclasses For) so `fmt` keeps `parallel`.
            prefix = f"{stmt.label}: " if getattr(stmt, "label", None) is not None else ""
            self.emit(indent, f"{prefix}parallel for {stmt.name} in {fmt_expr(stmt.expr)} {{")
            self.fmt_block(stmt.body, indent + 1)
            self.emit(indent, "}")
            return
        if isinstance(stmt, A.For):
            prefix = f"{stmt.label}: " if getattr(stmt, "label", None) is not None else ""
            self.emit(indent, f"{prefix}for {stmt.name} in {fmt_expr(stmt.expr)} {{")
            self.fmt_block(stmt.body, indent + 1)
            self.emit(indent, "}")
            return
        if isinstance(stmt, A.Break):
            label = f" {stmt.label}" if getattr(stmt, "label", None) is not None else ""
            self.emit(indent, f"break{label};")
            return
        if isinstance(stmt, A.Continue):
            label = f" {stmt.label}" if getattr(stmt, "label", None) is not None else ""
            self.emit(indent, f"continue{label};")
            return
        if isinstance(stmt, A.Return):
            if stmt.expr is None:
                self.emit(indent, "return;")
            else:
                self.emit(indent, f"return {fmt_expr(stmt.expr)};")
            return
        if isinstance(stmt, A.Yield):
            # Top-500 #74: `yield <expr>;` — same shape as return.
            self.emit(indent, f"yield {fmt_expr(stmt.expr)};")
            return
        if isinstance(stmt, A.NestedFn):
            # Top-500 #77: `fn name(params) -> Ret { ... }` — the
            # return type ALWAYS prints, even `-> void`: the
            # parser requires `-> Ret` on a nested fn, so
            # dropping it would not re-parse (unlike top-level
            # fns, where `-> void` is optional).
            params = fmt_params(stmt.params)
            tp = f"<{', '.join(stmt.type_params)}>" if getattr(stmt, "type_params", None) else ""
            self.emit(indent, f"fn {stmt.name}{tp}({params}) -> {stmt.ret} {{")
            self.fmt_block(stmt.body, indent + 1)
            self.emit(indent, "}")
            return
        if isinstance(stmt, A.ExprStmt):
            self.emit(indent, f"{fmt_expr(stmt.expr)};")
            return
        raise ForgeError(f"formatter: unsupported statement {type(stmt).__name__}")

    def fmt_comptime_else(self, els, indent):
        # Top-500 #70: the tail of an `else comptime if` chain.
        if len(els.stmts) == 1 and isinstance(els.stmts[0], A.ComptimeIf):
            inner = els.stmts[0]
            self.emit(indent, f"}} else comptime if {A.pred_text(inner.pred)} {{")
            self.fmt_block(inner.then, indent + 1)
            if inner.els is not None:
                self.fmt_comptime_else(inner.els, indent)
            else:
                self.emit(indent, "}")
        else:
            self.emit(indent, "} else {")
            self.fmt_block(els, indent + 1)
            self.emit(indent, "}")

    def fmt_else(self, els, indent):
        # Used for the tail of an else-if chain.
        if len(els.stmts) == 1 and isinstance(els.stmts[0], A.If):
            inner = els.stmts[0]
            self.emit(indent, f"}} else if {fmt_expr(inner.cond)} {{")
            self.fmt_block(inner.then, indent + 1)
            if inner.els is not None:
                self.fmt_else(inner.els, indent)
            else:
                self.emit(indent, "}")
        else:
            self.emit(indent, "} else {")
            self.fmt_block(els, indent + 1)
            self.emit(indent, "}")


def format_source(source):
    # Batch M: fmt prints the expanded core form of
    # macro/module/const syntax (identity otherwise).
    from .expand import expand_source

    prog = Parser(tokenize(expand_source(source))).parse_program()
    return Formatter().fmt_program(prog)


def format_file(path):
    with open(path, encoding="utf-8") as f:
        return format_source(f.read())
