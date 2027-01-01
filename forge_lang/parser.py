"""Recursive-descent parser for Qasida.

Precedence: || -> && -> == != -> < <= > >= -> + - -> * / % -> unary -> postfix -> primary
Postfix: indexing a[i], cast expr as float
"""

from typing import ClassVar

from . import ast_nodes as A
from .errors import ForgeError
from .lexer import tokenize

# Top-500 #70 (comptime if): the fixed predicate set. Valued atoms
# compare a compile-time fact against one of the listed values;
# bare atoms are booleans. Anything else is a named error (§4.5).
PRED_VALUES = {
    "target": ("native", "big32", "wasm"),
    "arch": ("x86_64", "riscv32", "wasm32"),
    "os": ("linux", "none", "wasm"),
    "mode": ("safe", "fast"),
}
PRED_NOUNS = {
    "target": "a target",
    "arch": "an architecture",
    "os": "an OS",
    "mode": "a mode",
}
PRED_NAMES = ("target", "arch", "os", "mode", "debug", "freestanding")

_BIN_PREC = {
    "||": 1,
    "&&": 2,
    "|": 3,
    "^": 4,
    "&": 5,
    "==": 6, "!=": 6,
    "<": 7, "<=": 7, ">": 7, ">=": 7,
    "<<": 8, ">>": 8,
    "+": 9, "-": 9,
    "*": 10, "/": 10, "%": 10,
}
_POSTFIX_OPS = frozenset(("(", "?", "[", "."))
_CONTRACT_KWS = frozenset((
    "requires", "ensures", "invariant", "effect", "capabilities", "assurance",
))


def _check_contract_context(context, kw):
    """Validate placement/context for contract, effect, capability, fails, and assurance clauses."""
    if context == "placement":
        noun = kw.value if kw.value in ("effect", "capabilities", "fails", "needs", "assurance", "row") else "requires/ensures"
        raise ForgeError(
            f"{noun} clauses belong between a function's return type and its body",
            kw.line, kw.col)
    if kw.value in ("effect", "capabilities", "fails", "needs", "assurance", "row"):
        if context == "lambdas" and kw.value in (
                "needs", "fails", "capabilities"):
            return
        raise ForgeError(
            f"{kw.value} clauses are not supported in {context} in v1",
            kw.line, kw.col)
    if context != "methods":
        raise ForgeError(
            f"contracts are not supported in {context} in v1",
            kw.line, kw.col)


class Parser:
    def __init__(self, tokens):
        self.toks = tokens
        self.pos = 0
        self._last = len(tokens) - 1
        # Top-500 #261: return type of the enclosing async fn
        # (None outside one); async/await are contextual
        # identifiers, never lexer keywords.
        self.async_ret = None
        self.async_counter = 0

    def _at_ident(self, v, k=0):
        t = self.peek(k)
        return t.kind == "IDENT" and t.value == v

    def _await_ahead(self, k=0):
        # `await name(` only: a variable named await keeps
        # parsing as before everywhere else.
        return (self._at_ident("await", k)
                and self.peek(k + 1).kind == "IDENT"
                and self.peek(k + 2).kind == "OP"
                and self.peek(k + 2).value == "(")

    def _async_zero(self, line, col):
        if self.async_ret == "str":
            return A.StrLit("", line, col)
        if self.async_ret == "bool":
            return A.BoolLit(False, line, col)
        return A.IntLit(0, line, col)

    def _async_seq(self, stmts):
        blk = A.Block(stmts)
        blk.async_seq = True
        return blk

    def _await_seq(self, call, line, col, target):
        # Desugar (Top-500 #261): step the callee generator;
        # every yielded value but the last is a suspension
        # marker (discarded), the last is the result. The
        # outer fn yields its zero value at each suspension,
        # so a scheduler/awaiter interleaves cooperatively.
        if not isinstance(call, A.Call):
            raise ForgeError(
                "await needs a direct async function call in v1 "
                "(await name(args))", line, col)
        self.async_counter += 1
        n = self.async_counter
        g = f"__awg{n}"
        r = f"__awr{n}"
        o = f"__awo{n}"
        nxt = call.name + "_next"
        stmts = [
            A.Let(g, False, None, call, line, col),
            A.Let(r, True, None,
                  A.FieldAccess(A.Var(g, line, col), "cur",
                                line, col), line, col),
            A.Let(o, True, None,
                  A.Call(nxt, [A.Var(g, line, col)], line, col),
                  line, col),
            A.While(
                A.FieldAccess(A.Var(o, line, col), "present",
                              line, col),
                A.Block([
                    A.Assign(r, A.FieldAccess(
                        A.Var(o, line, col), "value", line, col),
                        line, col),
                    A.Yield(self._async_zero(line, col),
                            line, col),
                    A.Assign(o, A.Call(
                        nxt, [A.Var(g, line, col)], line, col),
                        line, col),
                ]), line, col),
        ]
        if target is None:
            pass
        elif target[0] == "let":
            stmts.append(A.Let(target[1], target[2], target[3],
                               A.Var(r, line, col), line, col))
        elif target[0] == "assign":
            stmts.append(A.Assign(target[1],
                                  A.Var(r, line, col), line, col))
        elif target[0] == "return":
            stmts.append(A.Yield(A.Var(r, line, col), line, col))
            stmts.append(A.Return(None, line, col))
        return self._async_seq(stmts)

    def peek(self, k=0):
        idx = self.pos + k
        if idx >= self._last:
            return self.toks[self._last]
        return self.toks[idx]

    def next(self):
        tok = self.toks[self.pos]
        if tok.kind != "EOF":
            self.pos += 1
        return tok

    def at_op(self, v):
        t = self.peek()
        return t.kind == "OP" and t.value == v

    def at_kw(self, v):
        t = self.peek()
        return t.kind == "KEYWORD" and t.value == v

    def looks_like_struct_lit(self):
        # Current token is "{". A struct literal is "{" IDENT ":" ...
        # or "{" "}". This lookahead is essential: without it,
        # `for v in xs {` would be misread as a struct literal for xs.
        if not self.at_op("{"):
            return False
        nxt = self.peek(1)
        if nxt.kind == "OP" and nxt.value == "}":
            return True
        after = self.peek(2)
        return (nxt.kind == "IDENT" and after.kind == "OP" and after.value == ":")

    def expect_op(self, v):
        t = self.peek()
        if not (t.kind == "OP" and t.value == v):
            raise ForgeError(f"expected '{v}', got {self._d(t)}", t.line, t.col)
        return self.next()

    def expect_kw(self, v):
        t = self.peek()
        if not (t.kind == "KEYWORD" and t.value == v):
            raise ForgeError(f"expected '{v}', got {self._d(t)}", t.line, t.col)
        return self.next()

    def expect_ident(self):
        t = self.peek()
        if t.kind != "IDENT":
            raise ForgeError(f"expected a name, got {self._d(t)}", t.line, t.col)
        return self.next()

    # -- syntax-sugar batch (Top-500 #481-#495) helpers --
    # No lexer change: |> ?. ?? ... are detected from the
    # existing tokens (| + >, ? + ., ? + ?, .. + .), exactly
    # like the variadic `...T` parameter (#106).

    def _at_two_ops(self, a, b):
        t, u = self.peek(), self.peek(1)
        return (t.kind == "OP" and t.value == a
                and u.kind == "OP" and u.value == b)

    def _fresh_name(self, base):
        """A generated binding name that appears nowhere in
        the source token stream, so a desugar temporary can
        never capture or shadow a user name."""
        # The token-position suffix makes each desugar site's
        # temporary unique (two destructures in one scope must
        # not rebind one name at different types); the scan
        # then bumps past any user name that collides. The
        # self-hosted parser mirrors this exactly, so both
        # generate the same names and emit identical C.
        used = {t.value for t in self.toks if t.kind == "IDENT"}
        i = self.pos
        name = f"__qasida_{base}_{i}"
        while name in used:
            i += 1
            name = f"__qasida_{base}_{i}"
        return name

    def expect_stmt_semi(self):
        """Top-500 #489: a statement semicolon is optional
        before `}` or at a line break. Same-line statements
        still need it, so `a() b()` stays an error and no
        ambiguity is introduced: expression continuation
        operators and postfix chains still continue across
        lines exactly as before (#493)."""
        if self.at_op(";"):
            self.next()
            return
        if self.at_op("}"):
            return
        prev = self.toks[self.pos - 1] if self.pos > 0 else self.peek()
        if self.peek().line > prev.line:
            return
        self.expect_op(";")

    def _apply_tail(self, body, ret, ret_omitted=False):
        """Top-500 #487: a tail expression (no semicolon,
        directly before `}`) in a non-void function/lambda
        body is the implicit return value. In a void body it
        stays an expression statement (#489). Additive only:
        explicit `return` is unchanged, and a non-void body
        whose last statement is not a tail expression still
        hits the checker's missing-return error."""
        if body.stmts and isinstance(body.stmts[-1], A.ExprStmt) \
                and body.stmts[-1].tail:
            last = body.stmts[-1]
            if ret != "void" or ret_omitted:
                body.stmts[-1] = A.Return(last.expr, last.line,
                                          last.col)
            else:
                last.tail = False
        return body

    def _repos(self, node, line, col, seq):
        """Give generated nodes (at the desugar operator's
        exact position) unique negative columns. The hosted
        infer pass keys types by (fn, line, col), so generated
        nodes sharing one position would overwrite each
        other's types; user operand nodes keep their real
        positions. Columns never reach emitted C."""
        import dataclasses
        if dataclasses.is_dataclass(node):
            if getattr(node, "line", None) == line and \
                    getattr(node, "col", None) == col:
                node.col = -(col * 10000 + seq[0])
                seq[0] += 1
            for f in dataclasses.fields(node):
                self._repos(getattr(node, f.name), line, col, seq)
        elif isinstance(node, (list, tuple)):
            for item in node:
                self._repos(item, line, col, seq)
        return node

    def _iife(self, stmts, line, col):
        """An immediately-invoked lambda with an omitted
        return type (inferred by the checker from its
        returns): the desugar target for #482/#483/#485/
        #488, so no new checker/codegen node is needed and
        both compilers inherit the semantics."""
        lam = A.Lambda([], "void", A.Block(stmts), line, col,
                       ret_omitted=True)
        return self._repos(
            A.IndirectCall(lam, [], line, col), line, col, [0])

    def _reject_walrus(self, expr, what):
        """A walrus inside a desugared operand would bind
        inside the generated lambda, not in the enclosing
        scope -- reject it by name instead of silently
        changing its meaning (nested lambdas excluded)."""
        if isinstance(expr, A.NamedExpr):
            raise ForgeError(
                f"walrus (:=) inside {what} is not supported "
                f"in v1 (bind it in a let first)",
                expr.line, expr.col)
        if isinstance(expr, A.Lambda):
            return
        for v in vars(expr).values():
            if isinstance(v, list):
                for item in v:
                    if hasattr(item, "__dict__"):
                        self._reject_walrus(item, what)
            elif hasattr(v, "__dict__"):
                self._reject_walrus(v, what)

    def parse_comptime_pred(self):
        """Parse a comptime-if predicate (Top-500 #70): `||` -> `&&`
        -> `!` -> atom. Atoms are the fixed set only — a call, a
        variable, or any other expression fails here with a named
        error (arbitrary comptime expressions need #462)."""
        return self._parse_comptime_or()

    def _parse_comptime_or(self):
        left = self._parse_comptime_and()
        while self.at_op("||"):
            op = self.next()
            right = self._parse_comptime_and()
            left = A.Pred("or", "", None, [left, right], op.line, op.col)
        return left

    def _parse_comptime_and(self):
        left = self._parse_comptime_not()
        while self.at_op("&&"):
            op = self.next()
            right = self._parse_comptime_not()
            left = A.Pred("and", "", None, [left, right], op.line, op.col)
        return left

    def _parse_comptime_not(self):
        if self.at_op("!"):
            op = self.next()
            operand = self._parse_comptime_not()
            return A.Pred("not", "", None, [operand], op.line, op.col)
        return self._parse_comptime_atom()

    def _parse_comptime_atom(self):
        t = self.peek()
        if self.at_op("("):
            self.next()
            pred = self.parse_comptime_pred()
            self.expect_op(")")
            return pred
        if t.kind != "IDENT":
            raise ForgeError(
                "comptime if needs a target predicate; arbitrary "
                "expressions need comptime evaluation (#462)",
                t.line, t.col)
        self.next()
        name = t.value
        if name in ("debug", "freestanding"):
            if self.at_op("==") or self.at_op("!="):
                raise ForgeError(
                    f"comptime predicate '{name}' takes no value; "
                    f"write '{name}' or '!{name}'",
                    t.line, t.col)
            return A.Pred(name, "", None, None, t.line, t.col)
        if name not in PRED_VALUES:
            raise ForgeError(
                f"comptime condition uses unknown predicate '{name}'; "
                f"allowed: {', '.join(PRED_NAMES)}",
                t.line, t.col)
        if not (self.at_op("==") or self.at_op("!=")):
            first = PRED_VALUES[name][0]
            raise ForgeError(
                f"comptime predicate '{name}' needs a comparison, "
                f"e.g. {name} == \"{first}\"",
                t.line, t.col)
        op = self.next()
        v = self.peek()
        if v.kind != "STR":
            first = PRED_VALUES[name][0]
            raise ForgeError(
                f"comptime predicate '{name}' needs a string value, "
                f"e.g. {name} == \"{first}\"",
                v.line, v.col)
        self.next()
        allowed = PRED_VALUES[name]
        if v.value not in allowed:
            raise ForgeError(
                f"comptime {name} \"{v.value}\" is not "
                f"{PRED_NOUNS[name]}; allowed: {', '.join(allowed)}",
                v.line, v.col)
        return A.Pred(name, op.value, v.value, None, t.line, t.col)

    def parse_pattern(self):
        """Parse one match-arm pattern (Top-500 #69: value patterns).

        v1 shapes: `_` (wildcard), an identifier (enum variant or
        union member name), an int literal (optionally `-` + INT),
        a bool literal, a string literal, or a struct pattern
        `Name { field: <pattern>, ... }` where each field pattern
        is a literal, a binding, or `_`. Float, range, tuple/array
        and type patterns, `|` alternation and guards are not in
        v1 and fail here with a named error.
        """
        t = self.peek()
        if t.kind == "INT":
            self.next()
            return A.Pattern("lit_int", t.value, None, None, t.line, t.col)
        if t.kind == "STR":
            self.next()
            return A.Pattern("lit_str", t.value, None, None, t.line, t.col)
        if t.kind == "FLOAT":
            raise ForgeError("float literal patterns are not supported in v1",
                             t.line, t.col)
        if t.kind == "OP" and t.value == "-":
            self.next()
            n = self.peek()
            if n.kind != "INT":
                raise ForgeError(f"expected an integer literal after '-', got {self._d(n)}",
                                 n.line, n.col)
            self.next()
            return A.Pattern("lit_int", -n.value, None, None, t.line, t.col)
        if t.kind == "KEYWORD" and t.value in ("true", "false"):
            self.next()
            return A.Pattern("lit_bool", t.value == "true", None, None, t.line, t.col)
        if t.kind != "IDENT":
            raise ForgeError(f"expected a pattern, got {self._d(t)}", t.line, t.col)
        self.next()
        if t.value == "_":
            return A.Pattern("wildcard", "", None, None, t.line, t.col)
        if self.at_op("{"):
            return self.parse_struct_pattern(t)
        return A.Pattern("variant", t.value, None, None, t.line, t.col)

    def parse_struct_pattern(self, name_tok):
        """Parse the `{ field: <pattern>, ... }` tail of a struct
        pattern after its name (Top-500 #69). Field patterns are
        literals, bindings, or `_`; nested struct patterns are not
        in v1."""
        self.next()  # consume "{"
        fields = []
        seen = set()
        if self.at_op("}"):
            self.next()
            return A.Pattern("struct", name_tok.value, fields, None,
                             name_tok.line, name_tok.col)
        while True:
            ft = self.peek()
            if ft.kind != "IDENT" or ft.value == "_":
                raise ForgeError(f"expected a field name in a struct pattern, got {self._d(ft)}",
                                 ft.line, ft.col)
            self.next()
            if ft.value in seen:
                raise ForgeError(f"duplicate field '{ft.value}' in a struct pattern",
                                 ft.line, ft.col)
            seen.add(ft.value)
            self.expect_op(":")
            fp = self.parse_field_pattern()
            fields.append((ft.value, fp))
            if self.at_op(","):
                self.next()
                continue
            self.expect_op("}")
            break
        return A.Pattern("struct", name_tok.value, fields, None,
                         name_tok.line, name_tok.col)

    def parse_field_pattern(self):
        """Parse one field pattern inside a struct pattern (Top-500
        #69): an int/bool/string literal, a binding identifier, or
        `_`. Nested struct patterns are not in v1."""
        t = self.peek()
        if t.kind == "INT":
            self.next()
            return A.Pattern("lit_int", t.value, None, None, t.line, t.col)
        if t.kind == "STR":
            self.next()
            return A.Pattern("lit_str", t.value, None, None, t.line, t.col)
        if t.kind == "FLOAT":
            raise ForgeError("float literal patterns are not supported in v1",
                             t.line, t.col)
        if t.kind == "OP" and t.value == "-":
            self.next()
            n = self.peek()
            if n.kind != "INT":
                raise ForgeError(f"expected an integer literal after '-', got {self._d(n)}",
                                 n.line, n.col)
            self.next()
            return A.Pattern("lit_int", -n.value, None, None, t.line, t.col)
        if t.kind == "KEYWORD" and t.value in ("true", "false"):
            self.next()
            return A.Pattern("lit_bool", t.value == "true", None, None, t.line, t.col)
        if t.kind == "IDENT":
            self.next()
            if t.value == "_":
                return A.Pattern("wildcard", "", None, None, t.line, t.col)
            if self.at_op("{"):
                raise ForgeError("nested struct patterns are not supported in v1",
                                 t.line, t.col)
            return A.Pattern("binding", t.value, None, None, t.line, t.col)
        raise ForgeError(f"expected a pattern, got {self._d(t)}", t.line, t.col)

    @staticmethod
    def _d(tok):
        return "end of file" if tok.kind == "EOF" else repr(tok.value)

    # Capability effects: the six IO domains, canonical
    # order (mirrors CAPABILITIES in effects.py).
    CAPABILITY_NAMES = ("clock", "console", "file",
                        "machine", "net", "process")

    def parse_capability_list(self, directive=False):
        """Capability effects: parse the set after a
        `capabilities` clause/directive keyword: `none`,
        `partial` (clause only; the directive caller turns
        it into the named opt-out error), or a comma list
        of domain names. Returns a list in canonical order
        ([] for none) or "partial"."""
        noun = ("file capabilities default" if directive
                else "capabilities clause")
        tok = self.peek()
        if tok.kind != "IDENT":
            raise ForgeError(
                "capabilities clause needs a capability list "
                "(clock, console, file, machine, net, or "
                "process, or none, or partial to opt out of "
                "a file capabilities default)",
                tok.line, tok.col)
        names = []
        while True:
            tok = self.peek()
            if tok.kind != "IDENT":
                raise ForgeError(
                    f"{noun} needs a capability name after ','",
                    tok.line, tok.col)
            self.next()
            if tok.value in ("none", "partial"):
                if names or (self.peek().kind == "OP"
                             and self.peek().value == ","):
                    if tok.value == "partial":
                        raise ForgeError(
                            "capabilities partial is a "
                            "per-function opt-out from a file "
                            "capabilities default and cannot "
                            "be combined with other "
                            "capabilities",
                            tok.line, tok.col)
                    raise ForgeError(
                        "capabilities none cannot be "
                        "combined with other capabilities",
                        tok.line, tok.col)
                return "partial" if tok.value == "partial" else []
            if tok.value not in self.CAPABILITY_NAMES:
                expected = ("clock, console, file, machine, "
                            "net, process, or none"
                            if directive else
                            "clock, console, file, machine, "
                            "net, process, none, or partial")
                raise ForgeError(
                    f"unknown capability '{tok.value}' "
                    f"(expected {expected})",
                    tok.line, tok.col)
            if tok.value in names:
                raise ForgeError(
                    f"duplicate capability '{tok.value}' "
                    f"in {noun} in v1",
                    tok.line, tok.col)
            names.append(tok.value)
            if self.peek().kind == "OP" \
                    and self.peek().value == ",":
                self.next()
                continue
            break
        return [c for c in self.CAPABILITY_NAMES if c in names]

    def _capabilities_directive_ahead(self):
        """True when the tokens ahead spell a file
        capabilities directive: `capabilities IDENT
        (, IDENT)* ;` (the semicolon distinguishes it from
        a misplaced clause, which keeps the placement
        error)."""
        if not self.at_kw("capabilities"):
            return False
        i = 1
        if self.peek(i).kind != "IDENT":
            return False
        i += 1
        while self.peek(i).kind == "OP" \
                and self.peek(i).value == ",":
            if self.peek(i + 1).kind != "IDENT":
                return False
            i += 2
        return self.peek(i).kind == "OP" \
            and self.peek(i).value == ";"

    def _at_fails_clause(self):
        # Typed fails: `fails` is a contextual keyword only in
        # clause position (`fails { ... }` between the return
        # type and the body), so `let mut fails = 0;` keeps
        # working everywhere else.
        return (self._at_ident("fails")
                and self.peek(1).kind == "OP"
                and self.peek(1).value == "{")

    def parse_fails_set(self):
        """Typed fails: parse `{ Variant, ... }` after the
        `fails` clause keyword. Returns variant names in
        written order ([] for `fails {}`)."""
        tok = self.peek()
        if not (tok.kind == "OP" and tok.value == "{"):
            raise ForgeError(
                "fails clause needs a variant set in braces "
                "(fails { Variant, ... })",
                tok.line, tok.col)
        self.next()
        names = []
        if self.at_op("}"):
            self.next()
            return names
        while True:
            tok = self.peek()
            if tok.kind != "IDENT":
                raise ForgeError(
                    "fails clause needs a variant name "
                    "(fails { Variant, ... })",
                    tok.line, tok.col)
            self.next()
            if tok.value in names:
                raise ForgeError(
                    f"duplicate variant '{tok.value}' in "
                    f"fails clause in v1",
                    tok.line, tok.col)
            names.append(tok.value)
            if self.at_op(","):
                self.next()
                if self.at_op("}"):
                    self.next()
                    return names
                continue
            if self.at_op("}"):
                self.next()
                return names
            tok = self.peek()
            raise ForgeError(
                f"fails clause needs ',' or '}}' after "
                f"variant '{names[-1]}'",
                tok.line, tok.col)

    # needs/provide v1: service kinds, canonical order.
    SERVICE_NAMES = ("fs", "clock", "stdio", "env")
    SERVICE_ALIASES: ClassVar = {"fs": "fs", "Fs": "fs", "FS": "fs",
                                 "clock": "clock", "Clock": "clock",
                                 "stdio": "stdio", "Stdio": "stdio",
                                 "env": "env", "Env": "env"}

    def _at_needs_clause(self):
        # `needs` is contextual only in clause position
        # (`needs { ... }`), so `let mut needs = 0;` works.
        return (self._at_ident("needs")
                and self.peek(1).kind == "OP"
                and self.peek(1).value == "{")

    def _at_row_clause(self):
        # Row polymorphism: `row R` is contextual only in
        # clause position (between the return type and the
        # body, or after a fn type's return type), so
        # `let mut row = 0;` keeps working everywhere else.
        return (self._at_ident("row")
                and self.peek(1).kind == "IDENT")

    def parse_needs_set(self):
        """Parse `{ fs, clock }` after `needs`. Returns
        canonical kind names in written order."""
        tok = self.peek()
        if not (tok.kind == "OP" and tok.value == "{"):
            raise ForgeError(
                "needs clause needs a service set in braces "
                "(needs { fs, clock })", tok.line, tok.col)
        self.next()
        names = []
        if self.at_op("}"):
            raise ForgeError(
                "needs clause needs at least one service "
                "(needs { fs, clock })", tok.line, tok.col)
        while True:
            tok = self.peek()
            if tok.kind != "IDENT":
                raise ForgeError(
                    "needs clause needs a service name "
                    "(needs { fs, clock })", tok.line, tok.col)
            self.next()
            kind = self.SERVICE_ALIASES.get(tok.value)
            if kind is None:
                raise ForgeError(
                    f"unknown service '{tok.value}' in needs "
                    f"clause (expected fs, clock, stdio, or env)",
                    tok.line, tok.col)
            if kind in names:
                raise ForgeError(
                    f"duplicate service '{kind}' in needs "
                    f"clause in v1", tok.line, tok.col)
            names.append(kind)
            if self.at_op(","):
                self.next()
                if self.at_op("}"):
                    self.next()
                    return names
                continue
            if self.at_op("}"):
                self.next()
                return names
            tok = self.peek()
            raise ForgeError(
                f"needs clause needs ',' or '}}' after "
                f"service '{names[-1]}'", tok.line, tok.col)

    def _at_capabilities_row(self):
        # Fn-type row only: `capabilities { ... }` after a
        # fn type's return type (braces delimit the set,
        # unlike the declaration clause `capabilities
        # none|console, file`).
        return (self.at_kw("capabilities")
                and self.peek(1).kind == "OP"
                and self.peek(1).value == "{")

    def parse_capabilities_set(self):
        """Parse `{ console, file }` after `capabilities`
        in a fn-type row. Returns domain names in canonical
        order ([] for `capabilities {}`)."""
        tok = self.peek()
        if not (tok.kind == "OP" and tok.value == "{"):
            raise ForgeError(
                "capabilities row needs a capability set in "
                "braces (capabilities { console, file })",
                tok.line, tok.col)
        self.next()
        names = []
        if self.at_op("}"):
            self.next()
            return names
        while True:
            tok = self.peek()
            if tok.kind != "IDENT":
                raise ForgeError(
                    "capabilities row needs a capability name "
                    "(capabilities { console, file })",
                    tok.line, tok.col)
            self.next()
            if tok.value not in self.CAPABILITY_NAMES:
                raise ForgeError(
                    f"unknown capability '{tok.value}' in "
                    f"capabilities row (expected clock, "
                    f"console, file, machine, net, or "
                    f"process)", tok.line, tok.col)
            if tok.value in names:
                raise ForgeError(
                    f"duplicate capability '{tok.value}' in "
                    f"capabilities row in v1",
                    tok.line, tok.col)
            names.append(tok.value)
            if self.at_op(","):
                self.next()
                if self.at_op("}"):
                    self.next()
                    break
                continue
            if self.at_op("}"):
                self.next()
                break
            tok = self.peek()
            raise ForgeError(
                f"capabilities row needs ',' or '}}' after "
                f"capability '{names[-1]}'", tok.line, tok.col)
        return [c for c in self.CAPABILITY_NAMES if c in names]

    def _at_provide_stmt(self):
        # `provide { fs: expr, ... } { body }` at statement
        # position only; `provide` stays an ordinary name
        # elsewhere (`let mut provide = 1;`, `provide();`).
        # The binding head `provide { IDENT :` is the claim;
        # a struct literal named provide in statement
        # position was already a discarded value.
        return (self._at_ident("provide")
                and self.peek(1).kind == "OP"
                and self.peek(1).value == "{"
                and self.peek(2).kind == "IDENT"
                and self.peek(3).kind == "OP"
                and self.peek(3).value == ":")

    def parse_provide_stmt(self):
        kw = self.next()  # 'provide'
        self.expect_op("{")
        bindings = []
        while True:
            tok = self.peek()
            if tok.kind != "IDENT":
                raise ForgeError(
                    "provide block needs a service name "
                    "(provide { fs: memfs } { ... })",
                    tok.line, tok.col)
            self.next()
            kind = self.SERVICE_ALIASES.get(tok.value)
            if kind is None:
                raise ForgeError(
                    f"unknown service '{tok.value}' in "
                    f"provide block (expected fs, clock, "
                    f"stdio, or env)", tok.line, tok.col)
            if any(k == kind for k, _e in bindings):
                raise ForgeError(
                    f"duplicate service '{kind}' in provide "
                    f"block in v1", tok.line, tok.col)
            self.expect_op(":")
            bindings.append((kind, self.parse_expr()))
            if self.at_op(","):
                self.next()
                if self.at_op("}"):
                    break
                continue
            break
        self.expect_op("}")
        body = self.parse_block()
        return A.Provide(bindings, body, kw.line, kw.col)

    def _check_clause_order(self, kw, seen):
        """Duplicate + pinned-order checks for one contract
        clause keyword against the clauses already seen
        (dict name -> value or None). Error precedence is
        unchanged: duplicates first, then order."""
        dup = {
            "requires": "duplicate requires clause in v1 "
                        "(join conditions with &&)",
            "ensures": "duplicate ensures clause in v1 "
                       "(join conditions with &&)",
            "effect": "duplicate effect clause in v1",
            "capabilities": "duplicate capabilities clause in v1",
            "assurance": "duplicate assurance clause in v1",
            "fails": "duplicate fails clause in v1",
            "needs": "duplicate needs clause in v1",
            "row": "duplicate row clause in v1",
        }
        if kw.value in dup and seen.get(kw.value) is not None:
            raise ForgeError(dup[kw.value], kw.line, kw.col)
        # (clauses that must precede, later clause) pairs in
        # the original precedence order.
        order = [
            (("requires", "ensures", "effect", "capabilities",
              "needs", "fails", "row"), "assurance"),
            (("requires", "ensures", "effect", "capabilities",
              "needs", "fails"),
             "row"),
            (("requires", "ensures", "effect", "capabilities",
              "needs"),
             "fails"),
            (("requires", "ensures", "effect", "capabilities"),
             "needs"),
            (("requires",), "ensures"),
            (("requires",), "effect"),
            (("ensures",), "effect"),
            (("requires", "ensures", "effect"), "capabilities"),
        ]
        for before, later in order:
            if kw.value in before and seen.get(later) is not None:
                raise ForgeError(
                    f"{kw.value} must come before {later}",
                    kw.line, kw.col)

    def parse_contract_clauses(self, context=None):
        """Contracts v1 + effect levels + capability
        effects + typed fails + assurance levels:
        `requires <expr>` / `ensures <expr>` /
        `effect <level>` / `capabilities <set>` /
        `fails { Variant, ... }` /
        `needs { fs, clock, stdio, env }` /
        `row <Var>` (row polymorphism: the concrete
        clauses above unioned with the callback row
        variable) /
        `assurance <level>` clauses
        between the return type and the body, in that pinned
        order, each at most once. Returns (requires, ensures,
        ensures_token, effect, capabilities, assurance, fails, needs).
        Only top-level
        functions may
        carry clauses in v1; every other context (methods,
        lambdas, nested functions, extern functions, trait
        methods) gets a named error. Join contract conditions
        with &&. Clause expressions are pure
        (ast_nodes.contract_purity_error). `invariant` belongs
        inside a struct declaration (invariants v1), not on a
        function; loop invariants are a future version."""
        requires = None
        ensures = None
        ensures_tok = None
        effect = None
        capabilities = None
        assurance = None
        fails = None
        needs = None
        row_var = None
        while (self.at_kw("requires") or self.at_kw("ensures")
               or self.at_kw("invariant") or self.at_kw("effect")
               or self.at_kw("capabilities")
               or self._at_fails_clause()
               or self._at_needs_clause()
               or self._at_row_clause()
               or self.at_kw("assurance")):
            kw = self.peek()
            if kw.value == "invariant":
                raise ForgeError(
                    "invariant clauses belong inside a struct "
                    "declaration, after its fields",
                    kw.line, kw.col)
            if context is not None:
                _check_contract_context(context, kw)
            self.next()
            self._check_clause_order(kw, {
                "requires": requires, "ensures": ensures,
                "effect": effect, "capabilities": capabilities,
                "assurance": assurance, "fails": fails,
                "needs": needs, "row": row_var})
            if kw.value == "effect":
                tok = self.peek()
                if tok.kind != "IDENT":
                    raise ForgeError(
                        "effect clause needs a level (total, "
                        "never_panics, or unconfined, or "
                        "partial to opt out of a file effect "
                        "default)",
                        tok.line, tok.col)
                self.next()
                if tok.value not in ("total", "never_panics",
                                     "unconfined", "partial"):
                    raise ForgeError(
                        f"unknown effect level '{tok.value}' "
                        f"(expected total, never_panics, "
                        f"unconfined, or partial)",
                        tok.line, tok.col)
                effect = tok.value
                continue
            if kw.value == "capabilities":
                capabilities = self.parse_capability_list()
                if context == "lambdas" \
                        and capabilities == "partial":
                    raise ForgeError(
                        "capabilities partial is a "
                        "per-function opt-out from a file "
                        "capabilities default and is not "
                        "supported in lambdas in v1",
                        kw.line, kw.col)
                continue
            if kw.value == "fails":
                fails = self.parse_fails_set()
                continue
            if kw.value == "needs":
                needs = self.parse_needs_set()
                continue
            if kw.value == "row":
                row_var = self.expect_ident().value
                continue
            if kw.value == "assurance":
                tok = self.peek()
                if tok.kind != "IDENT":
                    raise ForgeError(
                        "assurance clause needs a level (checked, "
                        "contracted, or proved, or "
                        "partial to opt out of a file assurance "
                        "default)",
                        tok.line, tok.col)
                self.next()
                if tok.value not in ("checked", "contracted",
                                     "proved", "partial"):
                    raise ForgeError(
                        f"unknown assurance level '{tok.value}' "
                        f"(expected checked, contracted, "
                        f"proved, or partial)",
                        tok.line, tok.col)
                assurance = tok.value
                continue
            expr = self.parse_expr()
            err = A.contract_purity_error(
                expr, allow_result=(kw.value == "ensures"))
            if err is not None:
                raise ForgeError(err[0], err[1], err[2])
            if kw.value == "requires":
                requires = expr
            else:
                ensures = expr
                ensures_tok = kw
        return (requires, ensures, ensures_tok, effect,
                capabilities, assurance, fails, needs, row_var)

    def parse_program(self):
        imports = []
        funcs = []
        structs = []
        enums = []
        traits = []
        impls = []
        aliases = []
        newtypes = []
        # File-level effect defaults: one `effect <level>;`
        # directive among the imports, before the first
        # declaration. Stamped onto this file's own
        # top-level functions at the end of the parse, so
        # the import merge cannot leak it into (or out of)
        # other files.
        effect_default = None
        # Assurance levels: one `assurance <level>;`
        # directive, same shape and stamping as the file
        # effect default above.
        assurance_default = None
        # Capability effects: one `capabilities <set>;`
        # directive, same shape and stamping as the file
        # effect default above (None = no directive, [] =
        # `capabilities none;`).
        capabilities_default = None
        seen_decl = False
        while self.peek().kind != "EOF":
            if self.at_kw("import"):
                self.next()
                tok = self.peek()
                if tok.kind != "STR":
                    raise ForgeError("import needs a string path", tok.line, tok.col)
                self.next()
                imports.append(tok.value)
                self.expect_op(";")
            elif self.at_kw("struct"):
                seen_decl = True
                structs.append(self.parse_struct())
            elif self.at_kw("enum"):
                seen_decl = True
                enums.append(self.parse_enum())
            elif self.at_kw("trait"):
                seen_decl = True
                traits.append(self.parse_trait())
            elif self.at_kw("impl"):
                seen_decl = True
                impls.append(self.parse_impl())
            elif self.at_kw("type"):
                seen_decl = True
                aliases.append(self.parse_alias())
            elif self.at_kw("newtype"):
                seen_decl = True
                newtypes.append(self.parse_newtype())
            elif self.at_kw("extern"):
                seen_decl = True
                funcs.append(self.parse_extern())
            elif (self.peek().kind == "IDENT" and self.peek().value == "comptime"
                    and self.peek(1).kind == "KEYWORD" and self.peek(1).value == "if"):
                # Top-500 #70: comptime if is function-body only in
                # v1; top-level (incl. gated imports) is v2.
                t = self.peek()
                raise ForgeError(
                    "comptime if is only allowed inside functions in v1",
                    t.line, t.col)
            elif self.at_kw("effect") and self.peek(1).kind == "IDENT" \
                    and self.peek(2).kind == "OP" \
                    and self.peek(2).value == ";":
                # File-level effect default directive:
                # `effect <level>;` (the semicolon is what
                # distinguishes it from a misplaced clause,
                # which keeps the placement error below).
                kw = self.next()
                tok = self.next()
                self.next()  # ';'
                if tok.value == "partial":
                    raise ForgeError(
                        "effect partial is a per-function "
                        "opt-out from a file effect default, "
                        "not a file effect default itself",
                        tok.line, tok.col)
                if tok.value not in ("total", "never_panics",
                                     "unconfined"):
                    raise ForgeError(
                        f"unknown effect level '{tok.value}' "
                        f"(expected total, never_panics, or "
                        f"unconfined)",
                        tok.line, tok.col)
                if effect_default is not None:
                    raise ForgeError(
                        "duplicate file effect default in v1",
                        kw.line, kw.col)
                if seen_decl:
                    raise ForgeError(
                        "file effect default must come before "
                        "any declaration (put 'effect "
                        f"{tok.value};' at the top of the file, "
                        "among the imports)",
                        kw.line, kw.col)
                effect_default = tok.value
            elif self.at_kw("assurance") and self.peek(1).kind == "IDENT" \
                    and self.peek(2).kind == "OP" \
                    and self.peek(2).value == ";":
                # File-level assurance default directive:
                # `assurance <level>;` (the semicolon is what
                # distinguishes it from a misplaced clause,
                # which keeps the placement error below).
                kw = self.next()
                tok = self.next()
                self.next()  # ';'
                if tok.value == "partial":
                    raise ForgeError(
                        "assurance partial is a per-function "
                        "opt-out from a file assurance default, "
                        "not a file assurance default itself",
                        tok.line, tok.col)
                if tok.value not in ("checked", "contracted",
                                     "proved"):
                    raise ForgeError(
                        f"unknown assurance level '{tok.value}' "
                        f"(expected checked, contracted, or "
                        f"proved)",
                        tok.line, tok.col)
                if assurance_default is not None:
                    raise ForgeError(
                        "duplicate file assurance default in v1",
                        kw.line, kw.col)
                if seen_decl:
                    raise ForgeError(
                        "file assurance default must come before "
                        "any declaration (put 'assurance "
                        f"{tok.value};' at the top of the file, "
                        "among the imports)",
                        kw.line, kw.col)
                assurance_default = tok.value
            elif self._capabilities_directive_ahead():
                # Capability effects file default directive:
                # `capabilities <set>;` (the semicolon is
                # what distinguishes it from a misplaced
                # clause, which keeps the placement error
                # below).
                kw = self.next()
                caps = self.parse_capability_list(directive=True)
                self.expect_op(";")
                if caps == "partial":
                    raise ForgeError(
                        "capabilities partial is a "
                        "per-function opt-out from a file "
                        "capabilities default, not a file "
                        "capabilities default itself",
                        kw.line, kw.col)
                if capabilities_default is not None:
                    raise ForgeError(
                        "duplicate file capabilities default "
                        "in v1",
                        kw.line, kw.col)
                if seen_decl:
                    shown = ", ".join(caps) if caps else "none"
                    raise ForgeError(
                        "file capabilities default must come "
                        "before any declaration (put "
                        f"'capabilities {shown};' at the top "
                        "of the file, among the imports)",
                        kw.line, kw.col)
                capabilities_default = caps
            elif (self.at_kw("requires") or self.at_kw("ensures")
                    or self.at_kw("invariant")
                    or self.at_kw("effect")
                    or self.at_kw("capabilities")
                    or self._at_fails_clause()
                    or self._at_needs_clause()
                    or self._at_row_clause()
                    or self.at_kw("assurance")):
                # Contracts v1: clause keywords only belong
                # between a function's return type and its body.
                self.parse_contract_clauses(context="placement")
            elif (self._at_ident("async")
                    and self.peek(1).kind == "KEYWORD"
                    and self.peek(1).value == "fn"):
                # Top-500 #261: `async fn name(...) -> T` is a
                # generator fn returning Generator<T> (see
                # parse_func's async handling).
                seen_decl = True
                self.next()  # 'async'
                funcs.append(self.parse_func(is_async=True))
            else:
                seen_decl = True
                funcs.append(self.parse_func())
        for fn in funcs:
            if getattr(fn, "effect", None) == "partial" \
                    and effect_default is None:
                raise ForgeError(
                    "effect partial needs a file effect "
                    "default in the same file (add 'effect "
                    "<level>;' at the top of the file, or "
                    "declare a level instead)",
                    fn.line, fn.col)
            if getattr(fn, "assurance", None) == "partial" \
                    and assurance_default is None:
                raise ForgeError(
                    "assurance partial needs a file assurance "
                    "default in the same file (add 'assurance "
                    "<level>;' at the top of the file, or "
                    "declare a level instead)",
                    fn.line, fn.col)
            if getattr(fn, "capabilities", None) == "partial" \
                    and capabilities_default is None:
                raise ForgeError(
                    "capabilities partial needs a file "
                    "capabilities default in the same file "
                    "(add 'capabilities <set>;' at the top "
                    "of the file, or declare a set instead)",
                    fn.line, fn.col)
            if not getattr(fn, "is_extern", False):
                fn.file_effect = effect_default
                fn.file_assurance = assurance_default
                fn.file_capabilities = capabilities_default
        return A.Program(imports, funcs, structs, enums, traits, impls,
                         aliases, newtypes,
                         effect_default=effect_default,
                         assurance_default=assurance_default,
                         capabilities_default=capabilities_default)

    def parse_enum(self):
        kw = self.expect_kw("enum")
        name = self.expect_ident()
        type_params = self.parse_type_params()
        self.expect_op("{")
        variants = []
        payloads = {}
        while not self.at_op("}"):
            if self.peek().kind == "EOF":
                raise ForgeError("unterminated enum", self.peek().line, self.peek().col)
            v = self.expect_ident()
            variants.append(v.value)
            if self.at_op("("):
                self.next()
                payload = self.parse_type()
                if self.at_op(","):
                    raise ForgeError("enum variants take at most one payload type in v1",
                                     self.peek().line, self.peek().col)
                self.expect_op(")")
                payloads[v.value] = payload
            else:
                payloads[v.value] = None
            if self.at_op(",") or self.at_op(";"):
                self.next()
                continue
            if self.at_op("}"):
                break
            raise ForgeError("expected ',' or ';' between enum variants",
                             self.peek().line, self.peek().col)
        self.expect_op("}")
        ed = A.EnumDef(name.value, variants, kw.line, kw.col)
        ed.type_params = type_params
        ed.variant_payloads = payloads
        return ed

    def _parse_mut_marker(self):
        """Optional explicit-mut parameter marker."""
        if self.at_kw("mut"):
            self.next()
            return True
        return False

    def parse_extern(self):
        kw = self.expect_kw("extern")
        self.expect_kw("fn")
        name = self.expect_ident()
        self.expect_op("(")
        params = []
        if not self.at_op(")"):
            while True:
                is_mut = self._parse_mut_marker()
                pname = self.expect_ident()
                self.expect_op(":")
                if (self.at_op("..") and self.peek(1).kind == "OP"
                        and self.peek(1).value == "."):
                    raise ForgeError(
                        "variadic parameters are not supported in extern "
                        "functions in v1",
                        pname.line, pname.col)
                ptype = self.parse_type()
                ptype = "mut " + ptype if is_mut else ptype
                if self.at_op("="):
                    raise ForgeError(
                        "default arguments are not supported in extern "
                        "functions in v1",
                        pname.line, pname.col)
                params.append((pname.value, ptype))
                if self.at_op(","):
                    self.next()
                    if self.at_op(")"):
                        break
                    continue
                break
        self.expect_op(")")
        ret = "void"
        if self.at_op("->"):
            self.next()
            ret = self.parse_type()
        self.parse_contract_clauses(context="extern functions")
        self.expect_op(";")
        return A.FuncDef(name.value, params, ret, A.Block([]),
                         kw.line, kw.col, is_extern=True)

    def parse_type_params(self, allow_row=False):
        """Parse <T, U> after a fn/struct name; return [] if absent.

        With allow_row (top-level functions only), entries
        may also be `row R` row variables; the return is
        then (type_params, row_params). A `row R` entry
        anywhere else is a named error, while a type
        parameter literally named `row` (`<row>`) still
        parses as a type parameter.
        """
        if not self.at_op("<"):
            return ([], []) if allow_row else []
        self.next()
        params = []
        row_params = []
        while True:
            if self._at_row_clause():
                kw = self.next()
                if not allow_row:
                    raise ForgeError(
                        "row parameters are only supported "
                        "on top-level functions in v1 "
                        "(fn map<T, row R>(...))",
                        kw.line, kw.col)
                var = self.expect_ident()
                if row_params:
                    raise ForgeError(
                        "only one row parameter is supported "
                        "in v1 (join callbacks under one row "
                        "variable)",
                        kw.line, kw.col)
                row_params.append(var.value)
            else:
                params.append(self.expect_ident().value)
            if self.at_op(","):
                self.next()
                if self.at_op(">"):
                    break
                continue
            break
        self.expect_op(">")
        return (params, row_params) if allow_row else params

    def _at_embed_decl(self):
        # Top-500 #111: `embed` is a contextual keyword (a
        # field may still be named embed: `embed: int;`).
        return (self.peek().kind == "IDENT"
                and self.peek().value == "embed"
                and not (self.peek(1).kind == "OP"
                         and self.peek(1).value == ":"))

    def _parse_struct_member(self, fields, embeds, invariant):
        """Parse one struct member: a field, an `embed User;`
        declaration (Top-500 #111: the embedded value is
        stored as a field named by its type; the checker
        validates the target -- named non-generic structs
        only -- and resolves promotion), or the invariant
        clause. Returns (invariant, done)."""
        if self.peek().kind == "EOF":
            raise ForgeError("unterminated struct", self.peek().line, self.peek().col)
        if self.at_kw("invariant"):
            # Invariants v1: one pure bool clause over the
            # fields by bare name, after the fields, join
            # conditions with && (the contracts purity rules).
            ikw = self.peek()
            self.next()
            if invariant is not None:
                raise ForgeError(
                    "duplicate invariant clause in v1 "
                    "(join conditions with &&)",
                    ikw.line, ikw.col)
            invariant = self.parse_expr()
            err = A.contract_purity_error(
                invariant,
                allow_result=any(f == "result" for f, _t in fields),
                kind="invariant")
            if err is not None:
                raise ForgeError(err[0], err[1], err[2])
            if self.at_op(",") or self.at_op(";"):
                self.next()
                return invariant, False
            if self.at_op("}"):
                return invariant, True
            raise ForgeError(
                "expected ';' or '}' after the invariant clause",
                self.peek().line, self.peek().col)
        if invariant is not None:
            t = self.peek()
            raise ForgeError(
                "struct fields must come before the invariant "
                "clause", t.line, t.col)
        if self._at_embed_decl():
            self.next()
            etype = self.parse_type()
            embeds.append(etype)
            fields.append((etype, etype))
            if self.at_op(",") or self.at_op(";"):
                self.next()
                return invariant, False
            if self.at_op("}"):
                return invariant, True
            raise ForgeError(
                "expected ';' after the embed declaration",
                self.peek().line, self.peek().col)
        fname = self.expect_ident()
        self.expect_op(":")
        ftype = self.parse_type()
        fields.append((fname.value, ftype))
        if self.at_op(",") or self.at_op(";"):
            self.next()
            return invariant, False
        if self.at_op("}"):
            return invariant, True
        raise ForgeError("expected ',' or ';' between struct fields",
                         self.peek().line, self.peek().col)

    def parse_struct(self):
        kw = self.expect_kw("struct")
        name = self.expect_ident()
        type_params = self.parse_type_params()
        self.expect_op("{")
        fields = []
        embeds = []
        invariant = None
        while not self.at_op("}"):
            invariant, done = self._parse_struct_member(
                fields, embeds, invariant)
            if done:
                break
        self.expect_op("}")
        sd = A.StructDef(name.value, fields, kw.line, kw.col, type_params)
        sd.invariant = invariant
        sd.embeds = embeds
        return sd

    def _parse_fn_type(self):
        # Fn type (Top-500 #103): fn(P1, P2, ...) -> R, with
        # the `-> R` optional (defaults to void, as in fn
        # declarations). The return type parses with the same
        # allow_union threading as the caller, so
        # `fn(int) -> int | str` is one string — the checker
        # rejects unions inside fn types (FN-C6).
        self.next()
        self.expect_op("(")
        params = []
        if not self.at_op(")"):
            while True:
                params.append(self.parse_type())
                if self.at_op(","):
                    self.next()
                    if self.at_op(")"):
                        break
                    continue
                break
        self.expect_op(")")
        ret = "void"
        if self.at_op("->"):
            self.next()
            ret = self.parse_type()
        # Fn-type row: `fn(int) -> int capabilities {}
        # needs { fs } fails { Io }` (clause order as on
        # fn declarations), or the whole row as a variable,
        # `fn(T) -> T row R` (row polymorphism; concrete
        # clauses never combine with it in one fn type).
        # The row binds to the innermost fn type it
        # follows, so a fn-typed return type consumes its
        # own row first.
        if self._at_row_clause():
            kw = self.next()
            var = self.expect_ident()
            if (self._at_capabilities_row()
                    or self._at_needs_clause()
                    or self._at_fails_clause()):
                raise ForgeError(
                    f"row {var.value} is the whole row of a "
                    "fn type; drop the concrete "
                    "capabilities/needs/fails clauses",
                    kw.line, kw.col)
            return f"fn({', '.join(params)}) -> {ret} row {var.value}"
        row = ""
        if self._at_capabilities_row():
            self.next()
            caps = self.parse_capabilities_set()
            row += (" capabilities { " + ", ".join(caps) + " }"
                    if caps else " capabilities {}")
        if self._at_needs_clause():
            self.next()
            kinds = self.parse_needs_set()
            kinds = [k for k in self.SERVICE_NAMES
                     if k in kinds]
            row += " needs { " + ", ".join(kinds) + " }"
        if self._at_fails_clause():
            self.next()
            variants = self.parse_fails_set()
            row += (" fails { " + ", ".join(variants) + " }"
                    if variants else " fails {}")
        if self._at_row_clause():
            kw = self.peek()
            raise ForgeError(
                "a row variable is the whole row of a fn "
                "type; drop the concrete "
                "capabilities/needs/fails clauses",
                kw.line, kw.col)
        return f"fn({', '.join(params)}) -> {ret}{row}"

    def parse_type(self, allow_union=True):
        # Union members are joined with " | ". A cast target parses
        # with allow_union=False: `x as int | y` is a cast to int
        # followed by a bitwise-or, not a cast to `int | y`. Nested
        # unions (inside [] or <>) are unambiguous and always
        # allowed, because the closing bracket ends them.
        if self.at_op("["):
            self.next()
            inner = self.parse_type()
            if self.at_op(";"):
                # Sized array: [T; N] with a literal size.
                self.next()
                tok = self.peek()
                if tok.kind != "INT":
                    raise ForgeError("sized array size must be an integer literal",
                                     tok.line, tok.col)
                self.next()
                self.expect_op("]")
                base = f"[{inner}; {tok.value}]"
            else:
                self.expect_op("]")
                base = f"[{inner}]"
        elif self.at_op("("):
            # Tuple type: (T1, T2, ...) with at least two
            # elements. A single parenthesised type is not a
            # 1-tuple in v1 (and () is not the unit type).
            self.next()
            elems = []
            if not self.at_op(")"):
                while True:
                    elems.append(self.parse_type())
                    if self.at_op(","):
                        self.next()
                        if self.at_op(")"):
                            break
                        continue
                    break
            tok = self.peek()
            self.expect_op(")")
            if len(elems) < 2:
                raise ForgeError("tuple types need at least two elements",
                                 tok.line, tok.col)
            base = f"({', '.join(elems)})"
        elif self.at_kw("opaque"):
            # `opaque Trait`: the trait name is part of the type.
            self.next()
            base = f"opaque {self.expect_ident().value}"
        elif self.at_kw("fn"):
            base = self._parse_fn_type()
        elif self.at_kw("readonly"):
            # `readonly [T]` / `readonly Box` / `readonly E` /
            # `readonly (int, [int])`: a read-only view of an
            # array, struct, enum or tuple. The inner type must
            # be a plain array, tuple or named (possibly
            # generic) type;
            # nesting and other shapes are rejected here, with
            # a clear message, rather than surfacing as an
            # unknown type later. Whether the named type is
            # really a struct is the checker's call.
            self.next()
            if self.at_kw("readonly"):
                tok = self.peek()
                raise ForgeError("readonly cannot be nested",
                                 tok.line, tok.col)
            inner = self.parse_type()
            if inner in ("int", "float", "bool", "str", "range",
                         "i8", "i16", "i32", "u8", "u16", "u32",
                         "u64", "never", "void") or not (
                    (inner.startswith("[") and inner.endswith("]"))
                    or (inner.startswith("(") and inner.endswith(")"))
                    or (inner[:1].isalpha() or inner[:1] == "_")
                    and all(ch.isalnum() or ch in "_<>, "
                            for ch in inner)):
                tok = self.peek()
                raise ForgeError(
                    "readonly only applies to array, struct, tuple and enum types",
                    tok.line, tok.col)
            base = f"readonly {inner}"
        else:
            name = self.expect_ident().value
            if name == "i64":
                # i64 is int, not a separate type: normalising here
                # (the single funnel for type spellings) keeps the
                # two names from forming a parallel universe.
                name = "int"
            if self.at_op("<"):
                self.next()
                args = []
                while True:
                    args.append(self.parse_type())
                    if self.at_op(","):
                        self.next()
                        if self.at_op(">"):
                            break
                        continue
                    break
                self.expect_op(">")
                base = f"{name}<{', '.join(args)}>"
            else:
                base = name
        parts = [base]
        while allow_union and self.at_op("|"):
            self.next()
            parts.append(self.parse_type(allow_union=False))
        return " | ".join(parts)

    def _parse_trait_receiver(self, params, has_self):
        """Top-500 #110 bare `self` receiver in a trait method.

        Not a parameter: the impl supplies its type. `mut
        self` is the named v1 limit, as in impl methods.
        Returns "break"/"continue" when the receiver was
        consumed, else None.
        """
        if params or has_self:
            return None
        if self.at_kw("mut") and self.peek(1).kind == "IDENT" \
                and self.peek(1).value == "self":
            mtok = self.next()
            raise ForgeError(
                "mut self is not supported in methods in "
                "v1 (the receiver is an ordinary owned "
                "first parameter)", mtok.line, mtok.col)
        if not (self.peek().kind == "IDENT"
                and self.peek().value == "self"
                and self.peek(1).kind == "OP"
                and self.peek(1).value in (",", ")")):
            return None
        self.next()
        if self.at_op(","):
            self.next()
            if self.at_op(")"):
                return "break"
            return "continue"
        return "break"

    def _parse_trait_body(self, mname, has_self):
        """Top-500 #110: a body makes the trait method a
        default (and needs the bare `self` receiver); `;`
        keeps it a required signature."""
        if not self.at_op("{"):
            self.expect_op(";")
            return None
        if not has_self:
            raise ForgeError(
                f"trait default method '{mname.value}' must "
                f"declare 'self' as its first parameter",
                mname.line, mname.col)
        return self.parse_block()

    def _parse_trait_method(self):
        self.expect_kw("fn")
        mname = self.expect_ident()
        self.expect_op("(")
        params = []
        has_self = False
        if not self.at_op(")"):
            while True:
                bare = self._parse_trait_receiver(params, has_self)
                if bare == "break":
                    has_self = True
                    break
                if bare == "continue":
                    has_self = True
                    continue
                is_mut = self._parse_mut_marker()
                pname = self.expect_ident()
                self.expect_op(":")
                if (self.at_op("..") and self.peek(1).kind == "OP"
                        and self.peek(1).value == "."):
                    raise ForgeError(
                        "variadic parameters are not supported in "
                        "trait methods in v1",
                        pname.line, pname.col)
                ptype = self.parse_type()
                ptype = "mut " + ptype if is_mut else ptype
                if self.at_op("="):
                    raise ForgeError(
                        "default arguments are not supported in "
                        "trait methods in v1",
                        pname.line, pname.col)
                params.append((pname.value, ptype))
                if self.at_op(","):
                    self.next()
                    if self.at_op(")"):
                        break
                    continue
                break
        self.expect_op(")")
        ret = "void"
        if self.at_op("->"):
            self.next()
            ret = self.parse_type()
        self.parse_contract_clauses(context="trait methods")
        body = self._parse_trait_body(mname, has_self)
        if body is not None:
            body = self._apply_tail(body, ret)
        return (mname.value, params, ret, mname.line,
                mname.col, body, has_self)

    def parse_trait(self):
        # trait Shape { fn area() -> int; fn name() -> str; }
        # Signatures are the contract an impl must meet.
        # Top-500 #110: a method with a body instead of `;` is a
        # default method -- `fn label(self) -> str { ... }` --
        # specialised per impl that does not override it. The
        # receiver is written bare `self` (required methods may
        # write it too; the pre-#110 receiver-less form stays).
        # Generic traits are a later slice (v1 rejects them plainly).
        kw = self.expect_kw("trait")
        name = self.expect_ident()
        type_params = self.parse_type_params()
        if type_params:
            raise ForgeError("generic traits are not supported in v1",
                             kw.line, kw.col)
        self.expect_op("{")
        methods = []
        while not self.at_op("}"):
            if self.peek().kind == "EOF":
                raise ForgeError("unterminated trait", self.peek().line, self.peek().col)
            methods.append(self._parse_trait_method())
        self.expect_op("}")
        return A.TraitDef(name.value, methods, kw.line, kw.col)

    def parse_impl(self):
        # impl Shape for Rect { fn area(r: Rect) -> int { ... } }
        # or an inherent impl with no trait: impl Rect { ... }.
        # Top-500 #108: the inherent target is a TYPE, so
        # extension impls reuse the same syntax:
        # impl str { fn shout(self) -> str { ... } },
        # impl [T] { fn first_or(self, d: T) -> T { ... } },
        # impl Point { ... } in a file that does not define
        # Point. The checker classifies real vs extension and
        # rejects the named v1 limits (opaque/enum/union/
        # tuple/...). Each method takes the receiver as its
        # first parameter, written bare (`self`) or typed
        # (`self: str` / `r: Rect`, the pre-#108 form).
        kw = self.expect_kw("impl")
        target = self.parse_type()
        trait = None
        struct = target
        if self.at_kw("for"):
            self.next()
            trait = target
            struct = self.expect_ident().value
        self.expect_op("{")
        methods = []
        while not self.at_op("}"):
            if self.peek().kind == "EOF":
                raise ForgeError("unterminated impl", self.peek().line, self.peek().col)
            m = self.parse_func(allow_defaults=False,
                                receiver_type=struct)
            if m.type_params:
                raise ForgeError("generic methods are not supported in "
                                 "traits v1", m.line, m.col)
            methods.append(m)
        self.expect_op("}")
        return A.ImplDef(trait, struct, methods, kw.line, kw.col)

    def parse_alias(self):
        # type UserId = int;  type Scores = [int];  type IntBox = Box<int>;
        # Transparent: the name is a shorthand for the target type,
        # expanded by the checker before any other checking runs.
        # Refinement types v1 add an optional predicate:
        #   type Month = int where self >= 1 && self <= 12;
        # `where`/`self` are contextual identifiers. The predicate
        # is a conjunction of `self OP int-literal` comparisons;
        # anything else is a named error, never a guess. Whether
        # the target resolves to int is the checker's call (it
        # knows the alias chains), mirroring the hosted parser.
        kw = self.expect_kw("type")
        name = self.expect_ident()
        self.expect_op("=")
        target = self.parse_type()
        refine = None
        if self._at_ident("where"):
            self.next()
            refine = []
            while True:
                if not self._at_ident("self"):
                    t = self.peek()
                    raise ForgeError(
                        "refinement predicate must compare 'self' "
                        "against an integer literal in v1 "
                        "(self >= 1 && self <= 12)", t.line, t.col)
                self.next()
                t = self.peek()
                if t.kind != "OP" or t.value not in (
                        ">=", "<=", ">", "<", "==", "!="):
                    raise ForgeError(
                        "refinement predicate must compare 'self' "
                        "against an integer literal in v1 "
                        "(self >= 1 && self <= 12)", t.line, t.col)
                op = self.next().value
                neg = False
                if self.at_op("-"):
                    self.next()
                    neg = True
                t = self.peek()
                if t.kind != "INT":
                    raise ForgeError(
                        "refinement predicate must compare 'self' "
                        "against an integer literal in v1 "
                        "(self >= 1 && self <= 12)", t.line, t.col)
                self.next()
                refine.append((op, -t.value if neg else t.value))
                if self.at_op("&&"):
                    self.next()
                    continue
                break
        self.expect_op(";")
        return A.AliasDef(name.value, target, kw.line, kw.col,
                          refine=refine)

    def parse_newtype(self):
        # newtype UserId = int;
        # DISTINCT from an alias: UserId is its own type, never
        # equal to int, and values cross only via explicit casts.
        kw = self.expect_kw("newtype")
        name = self.expect_ident()
        self.expect_op("=")
        target = self.parse_type()
        self.expect_op(";")
        return A.NewtypeDef(name.value, target, kw.line, kw.col)


    def _parse_bare_receiver(self, params, defaults, receiver_type):
        """Top-500 #108 receiver forms in an impl method.

        `mut self` is a named v1 limit (the receiver is an
        ordinary owned first parameter); a bare `self`
        takes the impl target as its type, and the typed
        form keeps working. Returns "break"/"continue"
        when the bare receiver was consumed, else None.
        """
        if receiver_type is None or params:
            return None
        if self.at_kw("mut") and self.peek(1).kind == "IDENT" \
                and self.peek(1).value == "self":
            mtok = self.next()
            raise ForgeError(
                "mut self is not supported in methods in "
                "v1 (the receiver is an ordinary owned "
                "first parameter)", mtok.line, mtok.col)
        if not (self.peek().kind == "IDENT"
                and self.peek().value == "self"):
            return None
        nxt = self.peek(1)
        if not (nxt.kind == "OP" and nxt.value in (",", ")")):
            return None
        self.next()
        params.append(("self", receiver_type))
        defaults.append(None)
        if self.at_op(","):
            self.next()
            if self.at_op(")"):
                return "break"
            return "continue"
        return "break"


    def _parse_param_type(self, pname, allow_variadic, variadic,
                          nparams, context, is_mut=False):
        """`: type` / `: ...T` after a parameter name (#106)."""
        self.expect_op(":")
        is_variadic = False
        if (self.at_op("..") and self.peek(1).kind == "OP"
                and self.peek(1).value == "."):
            is_variadic = True
            if not allow_variadic:
                raise ForgeError(
                    "variadic parameters are not supported in "
                    f"{context} in v1",
                    pname.line, pname.col)
            if variadic >= 0:
                raise ForgeError(
                    "only one variadic parameter is allowed",
                    pname.line, pname.col)
            self.next()
            self.next()
            elem = self.parse_type()
            ptype = f"[{elem}]"
            variadic = nparams
        else:
            if variadic >= 0:
                raise ForgeError(
                    "variadic parameter must be the last parameter",
                    pname.line, pname.col)
            ptype = self.parse_type()
        if is_mut:
            if is_variadic:
                raise ForgeError(
                    "variadic parameter cannot be mut "
                    "(the pack is already a fresh array)",
                    pname.line, pname.col)
            ptype = "mut " + ptype
        return ptype, is_variadic, variadic

    def parse_param_list(self, allow_defaults=False, context="lambdas",
                         allow_variadic=False, receiver_type=None):
        """`(name: type, ...)` — shared by fn declarations and
        lambda expressions (Top-500 #101). Params must be
        annotated; there is no inference from context in v1.
        Returns (params, defaults, variadic): defaults is a
        parallel list (None or the default-expression AST node);
        variadic is the index of the `...T` parameter, or -1.
        Top-500 #104: only top-level fn definitions allow
        defaults (allow_defaults=True); lambdas, nested fns,
        methods, extern fns and trait methods reject `=` with a
        named error. A default after a non-default param is an
        error: defaults must be trailing. Top-500 #106: only
        top-level fn definitions allow a variadic parameter
        (allow_variadic=True); exactly one, and it must be the
        last parameter; it may not carry a default. `...` needs
        no lexer change: it lexes as `..` + `.` (TWO_CHAR has
        `..`), so the parser detects those two operators after
        the `:` and then parses the element type. The param is
        recorded with the array type "[T]" (the callee-side
        view), and `variadic` marks which slot it is."""
        self.expect_op("(")
        params = []
        defaults = []
        variadic = -1
        if not self.at_op(")"):
            seen_default = False
            while True:
                bare = self._parse_bare_receiver(
                    params, defaults, receiver_type)
                if bare == "break":
                    break
                if bare == "continue":
                    continue
                is_mut = self._parse_mut_marker()
                pname = self.expect_ident()
                ptype, is_variadic, variadic = \
                    self._parse_param_type(
                        pname, allow_variadic, variadic,
                        len(params), context, is_mut)
                default = None
                if is_variadic:
                    if self.at_op("="):
                        raise ForgeError(
                            f"variadic parameter '{pname.value}' cannot "
                            "have a default argument",
                            pname.line, pname.col)
                elif self.at_op("="):
                    if not allow_defaults:
                        raise ForgeError(
                            "default arguments are not supported in "
                            f"{context} in v1",
                            pname.line, pname.col)
                    self.next()
                    # Top-500 #104: fold a leading `-` + literal
                    # into a negative literal node here, so the
                    # default is a plain literal everywhere
                    # downstream (the checker, codegen's id-based
                    # type table, and fmt all see a literal, never
                    # a UnaryOp — exactly what the hosted parser
                    # builds from the same source).
                    if (self.at_op("-")
                            and self.peek(1).kind in ("INT", "FLOAT")):
                        minus = self.next()
                        tok = self.next()
                        if tok.kind == "INT":
                            default = A.IntLit(-tok.value, minus.line,
                                               minus.col)
                        else:
                            default = A.FloatLit(-tok.value, minus.line,
                                                 minus.col)
                    else:
                        default = self.parse_expr()
                    seen_default = True
                elif seen_default:
                    raise ForgeError(
                        "default arguments must be trailing: parameter "
                        f"'{pname.value}' has no default after a "
                        "defaulted parameter",
                        pname.line, pname.col)
                params.append((pname.value, ptype))
                defaults.append(default)
                if self.at_op(","):
                    self.next()
                    if self.at_op(")"):
                        break
                    continue
                break
        self.expect_op(")")
        return params, defaults, variadic

    def parse_func(self, allow_defaults=True, receiver_type=None,
                   is_async=False):
        kw = self.expect_kw("fn")
        name = self.expect_ident()
        # Row parameters only on top-level functions
        # (allow_defaults): methods get the named error.
        if allow_defaults:
            type_params, row_params = self.parse_type_params(
                allow_row=True)
        else:
            # Methods: allow_row=False returns the plain
            # type-parameter list (a `row R` entry there is
            # the named row-parameters error).
            type_params = self.parse_type_params()
            row_params = []
        params, defaults, variadic = self.parse_param_list(
            allow_defaults=allow_defaults,
            allow_variadic=allow_defaults,
            receiver_type=receiver_type,
            context="methods" if not allow_defaults else "functions")
        ret = "void"
        if self.at_op("->"):
            self.next()
            ret = self.parse_type()
        (requires, ensures, ensures_tok, effect,
         capabilities, assurance, fails, needs, row_var) = \
            self.parse_contract_clauses(
            context=None if allow_defaults else "methods")
        if ensures is not None and ret == "void":
            raise ForgeError(
                f"ensures clause on void function '{name.value}' "
                f"(there is no result to promise about)",
                ensures_tok.line, ensures_tok.col)
        if is_async:
            # Top-500 #261: async fn desugars to a generator
            # fn (import "generators.fg" for Generator<T>);
            # return/await inside desugar in parse_stmt.
            if ret not in ("int", "str", "bool"):
                raise ForgeError(
                    f"async function '{name.value}' must declare "
                    f"a return type of int, str, or bool in v1 "
                    f"(got '{ret}')", name.line, name.col)
            if type_params or row_params:
                raise ForgeError(
                    f"async function '{name.value}' cannot be "
                    f"generic in v1", name.line, name.col)
            prev = self.async_ret
            self.async_ret = ret
            try:
                body = self.parse_block()
            finally:
                self.async_ret = prev
            # #487 tail in an async fn is the final yielded
            # value, mirroring an explicit async return.
            if body.stmts and isinstance(body.stmts[-1],
                                         A.ExprStmt) \
                    and body.stmts[-1].tail:
                last = body.stmts[-1]
                body.stmts[-1] = A.Yield(last.expr, last.line,
                                         last.col)
                body.stmts.append(A.Return(None, last.line,
                                           last.col))
            ret = f"Generator<{ret}>"
        else:
            body = self._apply_tail(self.parse_block(), ret)
        return A.FuncDef(name.value, params, ret, body, kw.line, kw.col,
                         type_params=type_params, defaults=defaults,
                         variadic=variadic,
                         requires=requires, ensures=ensures, effect=effect,
                         capabilities=capabilities,
                         assurance=assurance, fails=fails, needs=needs,
                         row_params=row_params or None,
                         row_var=row_var)

    def parse_block(self):
        self.expect_op("{")
        stmts = []
        while not self.at_op("}"):
            if self.peek().kind == "EOF":
                raise ForgeError("unterminated block", self.peek().line, self.peek().col)
            stmt = self.parse_stmt()
            # Top-500 #484: destructuring desugars to a list
            # of lets spliced into THIS block (same scope);
            # #261 async sequences splice the same way.
            if isinstance(stmt, list):
                stmts.extend(stmt)
            elif getattr(stmt, "async_seq", False):
                stmts.extend(stmt.stmts)
            else:
                stmts.append(stmt)
        self.expect_op("}")
        return A.Block(stmts)

    def _parse_compound_assign(self, expr):
        # Top-500 #109: compound assignment desugars in the
        # parser: `a += b` is `a = a + b` (likewise -=, *=,
        # /=, %=), so it works exactly when the base operator
        # is defined for the target type -- built-in scalar
        # arithmetic, or a struct operator method. No separate
        # in-place hook in v1. Targets are a plain variable or
        # a field chain (both pure to re-read); an index target
        # would evaluate its index expression twice, so it is
        # a named v1 rejection.
        cop = self.next()
        rhs = self.parse_expr()
        self.expect_stmt_semi()
        base_op = cop.value[0]
        if isinstance(expr, A.Var):
            combined = A.BinOp(base_op,
                               A.Var(expr.name, expr.line,
                                     expr.col),
                               rhs, cop.line, cop.col)
            return A.Assign(expr.name, combined, expr.line,
                            expr.col, op=cop.value)
        if isinstance(expr, A.FieldAccess):
            import copy as _copy
            combined = A.BinOp(base_op, _copy.deepcopy(expr),
                               rhs, cop.line, cop.col)
            return A.FieldAssign(expr, combined, expr.line,
                                 expr.col, op=cop.value)
        raise ForgeError(
            f"compound assignment '{cop.value}' needs a "
            f"variable or field target in v1 (an index "
            f"target would evaluate its index twice; write "
            f"the long form)",
            expr.line, expr.col)

    def _parse_assign_tail(self, expr, tok):
        if self.peek().kind == "OP" and self.peek().value in \
                ("+=", "-=", "*=", "/=", "%="):
            return self._parse_compound_assign(expr)
        if self.at_op("="):
            self.next()
            rhs = self.parse_expr()
            self.expect_stmt_semi()
            if isinstance(expr, A.Var):
                return A.Assign(expr.name, rhs, expr.line, expr.col)
            if isinstance(expr, A.Index):
                return A.IndexAssign(expr, rhs, expr.line, expr.col)
            if isinstance(expr, A.FieldAccess):
                return A.FieldAssign(expr, rhs, expr.line, expr.col)
            raise ForgeError("assignment target must be a variable, an index, or a field",
                             expr.line, expr.col)
        if self.at_op("}"):
            # Tail expression (#487/#489): no semicolon
            # directly before the closing brace.
            return A.ExprStmt(expr, tok.line, tok.col, tail=True)
        self.expect_stmt_semi()
        return A.ExprStmt(expr, tok.line, tok.col)



    def _parse_stmt_label(self, cur):
        """Claim a loop label prefix (`outer: for ...`) if present;
        returns (label, cur) with cur refreshed past the label."""
        if not (cur.kind == "IDENT" and self.peek(1).kind == "OP"
                and self.peek(1).value == ":"):
            return None, cur
        name_tok = self.next()
        self.next()  # ':'
        # GPU backend (Phase 1): a label may also prefix
        # `parallel for` (`outer: parallel for ...`).
        is_parallel_for = (self.peek().kind == "IDENT"
                           and self.peek().value == "parallel"
                           and self.peek(1).kind == "KEYWORD"
                           and self.peek(1).value == "for")
        if not (self.at_kw("while") or self.at_kw("for") or is_parallel_for):
            # NOTE: the message keeps the pre-GPU wording
            # ('while' or 'for') even though 'parallel for' is
            # also a valid target — the hosted parser (frozen in
            # v1) emits exactly this string, and the #62 own
            # test pins it identically for both compilers. A
            # 'parallel for' IS a for loop, so the wording stays
            # accurate.
            raise ForgeError(
                f"label '{name_tok.value}' must prefix a 'while' or "
                f"'for' loop (labels attach to loops only in v1)",
                name_tok.line, name_tok.col)
        cur = self.toks[self.pos] if self.pos < self._last else self.toks[self._last]
        return name_tok.value, cur

    def parse_stmt(self):
        # Top-500 #62: a label prefix on a loop (`outer: for ...`,
        # `outer: while ...`). `ident:` at statement position is
        # otherwise a parse error, so the prefix is free: claim it
        # only when a loop keyword follows, else name the misuse.
        cur = self.toks[self.pos] if self.pos < self._last else self.toks[self._last]
        label, cur = self._parse_stmt_label(cur)
        if ((cur.kind == "KEYWORD" and cur.value in _CONTRACT_KWS)
                or self._at_fails_clause()
                or self._at_needs_clause()
                or self._at_row_clause()):
            # Contracts v1: clauses are not statements.
            self.parse_contract_clauses(context="placement")
        # Top-500 #70: `comptime if <pred> { } else { }`. `comptime`
        # stays an ordinary identifier everywhere else: only
        # `comptime` immediately followed by `if` at statement
        # position takes this branch, so `let comptime = 3;`,
        # `comptime = 5;`, and `comptime();` all still parse as
        # before (p12). `else comptime if` chains like `else if`.
        if (cur.kind == "IDENT" and cur.value == "comptime"
                and self.peek(1).kind == "KEYWORD" and self.peek(1).value == "if"):
            kw = self.next()
            self.next()  # 'if'
            pred = self.parse_comptime_pred()
            then = self.parse_block()
            els = None
            if self.at_kw("else"):
                self.next()
                if (self.peek().kind == "IDENT" and self.peek().value == "comptime"
                        and self.peek(1).kind == "KEYWORD" and self.peek(1).value == "if"):
                    els = A.Block([self.parse_stmt()])
                else:
                    els = self.parse_block()
            return A.ComptimeIf(pred, then, els, kw.line, kw.col)
        if self.at_kw("fn") and self.peek(1).kind == "IDENT":
            # Top-500 #77: nested function definition as a
            # statement: `fn name(params) -> Ret { body }`
            # (Python `def` shape). Only claimed when a name
            # follows `fn`; `fn(...)` is still a lambda
            # expression statement, parsed by the general case
            # below. `-> Ret` is required — a missing return
            # type is a parse error.
            kw = self.next()
            name = self.expect_ident()
            type_params = self.parse_type_params()
            params, _defaults, _variadic = self.parse_param_list(
                allow_defaults=False, context="nested functions")
            if not self.at_op("->"):
                raise ForgeError(
                    f"nested function '{name.value}' must declare a "
                    f"return type (-> Ret)",
                    name.line, name.col)
            self.next()
            ret = self.parse_type()
            self.parse_contract_clauses(context="nested functions")
            body = self._apply_tail(self.parse_block(), ret)
            return A.NestedFn(name.value, params, ret, body, kw.line,
                              kw.col, type_params=type_params)
        if self.at_kw("let"):
            kw = self.next()
            mutable = False
            if self.at_kw("mut"):
                self.next()
                mutable = True
            if self.at_op("("):
                # Top-500 #484: destructuring
                # `let (x, y) = pair;` desugars to a temporary
                # plus one let per name (`pair.0`, `pair.1`),
                # spliced into the enclosing block by
                # parse_block. `_` discards an element.
                # Flat tuple patterns only in v1 (no nested
                # or struct patterns); duplicate names are a
                # parse error, never a silent rebind.
                self.next()
                names = []
                while True:
                    nm = self.expect_ident()
                    if nm.value != "_" and nm.value in names:
                        raise ForgeError(
                            f"duplicate name '{nm.value}' in "
                            f"destructuring pattern",
                            nm.line, nm.col)
                    names.append(nm.value)
                    if self.at_op(","):
                        self.next()
                        if self.at_op(")"):
                            break
                        continue
                    break
                self.expect_op(")")
                if len(names) < 2:
                    raise ForgeError(
                        "destructuring needs at least two "
                        "names (tuples have at least two "
                        "elements)", kw.line, kw.col)
                ann = None
                if self.at_op(":"):
                    self.next()
                    ann = self.parse_type()
                self.expect_op("=")
                expr = self.parse_expr()
                self.expect_stmt_semi()
                tmp = self._fresh_name("destr")
                out = [A.Let(tmp, False, ann, expr,
                             kw.line, kw.col)]
                for i, nm in enumerate(names):
                    if nm == "_":
                        continue
                    out.append(A.Let(
                        nm, mutable, None,
                        A.TupleIndex(A.Var(tmp, kw.line, kw.col),
                                     i, kw.line, kw.col),
                        kw.line, kw.col))
                return self._repos(out, kw.line, kw.col, [0])
            name = self.expect_ident()
            ann = None
            if self.at_op(":"):
                self.next()
                ann = self.parse_type()
            self.expect_op("=")
            if self._await_ahead():
                atok = self.next()
                if self.async_ret is None:
                    raise ForgeError(
                        "await is only allowed inside an async "
                        "function in v1", atok.line, atok.col)
                expr = self.parse_expr()
                self.expect_op(";")
                return self._await_seq(
                    expr, atok.line, atok.col,
                    ("let", name.value, mutable, ann))
            expr = self.parse_expr()
            self.expect_stmt_semi()
            return A.Let(name.value, mutable, ann, expr, kw.line, kw.col)
        if self.at_kw("if"):
            kw = self.next()
            cond = self.parse_expr()
            then = self.parse_block()
            els = None
            if self.at_kw("else"):
                self.next()
                if self.at_kw("if"):
                    els = A.Block([self.parse_stmt()])
                else:
                    els = self.parse_block()
            return A.If(cond, then, els, kw.line, kw.col)
        if self.at_kw("while"):
            kw = self.next()
            cond = self.parse_expr()
            body = self.parse_block()
            return A.While(cond, body, kw.line, kw.col, label)
        # GPU backend (Phase 1): `parallel for i in 0..n { ... }`.
        # `parallel` stays an ordinary identifier everywhere else:
        # only `parallel` immediately followed by `for` at statement
        # position takes this branch, so `let parallel = 3;`,
        # `parallel = 5;`, and `parallel();` all still parse as
        # before (the comptime-if pattern, #70).
        if (self.peek().kind == "IDENT" and self.peek().value == "parallel"
                and self.peek(1).kind == "KEYWORD" and self.peek(1).value == "for"):
            kw = self.next()  # 'parallel'
            self.next()  # 'for'
            name = self.expect_ident()
            self.expect_kw("in")
            expr = self.parse_expr()
            body = self.parse_block()
            return A.ParallelFor(name.value, expr, body, kw.line, kw.col, label)
        if (self.at_kw("for") and self._at_ident("await", 1)
                and self.peek(2).kind == "IDENT"
                and self.peek(3).kind == "KEYWORD"
                and self.peek(3).value == "in"):
            # Top-500 #267: `for await x in name(args) { }`
            # steps the async iterator (a generator) one item
            # per iteration; inside an async fn each step is
            # also a suspension point. `continue` in the body
            # is not supported in v1 (it would skip the step).
            kw = self.next()
            self.next()  # 'await'
            name = self.expect_ident()
            self.expect_kw("in")
            expr = self.parse_expr()
            if not isinstance(expr, A.Call):
                raise ForgeError(
                    "for await needs a direct async iterator "
                    "call in v1 (for await x in name(args))",
                    kw.line, kw.col)
            body = self.parse_block()
            self.async_counter += 1
            n = self.async_counter
            g = f"__awg{n}"
            o = f"__awo{n}"
            nxt = expr.name + "_next"
            inner = [A.Let(name.value, False, None,
                           A.FieldAccess(
                               A.Var(o, kw.line, kw.col),
                               "value", kw.line, kw.col),
                           kw.line, kw.col)]
            inner.extend(body.stmts)
            if self.async_ret is not None:
                inner.append(A.Yield(
                    self._async_zero(kw.line, kw.col),
                    kw.line, kw.col))
            inner.append(A.Assign(
                o, A.Call(nxt, [A.Var(g, kw.line, kw.col)],
                          kw.line, kw.col), kw.line, kw.col))
            return self._async_seq([
                A.Let(g, False, None, expr, kw.line, kw.col),
                A.Let(o, True, None,
                      A.Call(nxt, [A.Var(g, kw.line, kw.col)],
                             kw.line, kw.col), kw.line, kw.col),
                A.While(A.FieldAccess(
                    A.Var(o, kw.line, kw.col), "present",
                    kw.line, kw.col),
                    A.Block(inner), kw.line, kw.col),
            ])
        if self.at_kw("for"):
            kw = self.next()
            name = self.expect_ident()
            self.expect_kw("in")
            expr = self.parse_expr()
            body = self.parse_block()
            return A.For(name.value, expr, body, kw.line, kw.col, label)
        if self.at_kw("return"):
            tok = self.next()
            if self._await_ahead():
                atok = self.next()
                if self.async_ret is None:
                    raise ForgeError(
                        "await is only allowed inside an async "
                        "function in v1", atok.line, atok.col)
                expr = self.parse_expr()
                self.expect_op(";")
                return self._await_seq(expr, atok.line,
                                       atok.col, ("return",))
            expr = None
            # #489: `return` alone on its line is a bare
            # return; the next line starts a new statement
            # (the Go rule, so optional semicolons can never
            # swallow the following expression).
            if not self.at_op(";") and not self.at_op("}") \
                    and self.peek().line == tok.line:
                expr = self.parse_expr()
            self.expect_stmt_semi()
            if self.async_ret is not None:
                # Async return: yield the result as the final
                # yielded value, then end iteration.
                if expr is None:
                    expr = self._async_zero(tok.line, tok.col)
                return self._async_seq([
                    A.Yield(expr, tok.line, tok.col),
                    A.Return(None, tok.line, tok.col),
                ])
            return A.Return(expr, tok.line, tok.col)
        if self.at_kw("yield"):
            if self.async_ret is not None:
                tok = self.peek()
                raise ForgeError(
                    "yield is not allowed inside an async "
                    "function in v1 (use await)", tok.line,
                    tok.col)
            # Top-500 #74: `yield expr;` — a statement in a
            # generator fn; the checker desugars it (§3.3) before
            # infer/codegen ever see it.
            tok = self.next()
            expr = self.parse_expr()
            self.expect_stmt_semi()
            return A.Yield(expr, tok.line, tok.col)
        if self.at_kw("break"):
            tok = self.next()
            blabel = None
            if self.peek().kind == "IDENT" \
                    and self.peek().line == tok.line:
                blabel = self.next().value
            self.expect_stmt_semi()
            return A.Break(tok.line, tok.col, blabel)
        if self.at_kw("continue"):
            tok = self.next()
            clabel = None
            if self.peek().kind == "IDENT" \
                    and self.peek().line == tok.line:
                clabel = self.next().value
            self.expect_stmt_semi()
            return A.Continue(tok.line, tok.col, clabel)
        if self.at_kw("defer"):
            kw = self.next()
            expr = self.parse_expr()
            self.expect_stmt_semi()
            if not isinstance(expr, (A.Call, A.MethodCall)):
                raise ForgeError("defer needs a call", kw.line, kw.col)
            return A.Defer(expr, kw.line, kw.col)
        if self.at_kw("match"):
            kw = self.next()
            expr = self.parse_expr()
            self.expect_op("{")
            arms = []
            while not self.at_op("}"):
                if self.peek().kind == "EOF":
                    raise ForgeError("unterminated match", self.peek().line, self.peek().col)
                pat = self.parse_pattern()
                if pat.kind == "wildcard" and self.at_op("("):
                    raise ForgeError("wildcard arm cannot bind a value",
                                     pat.line, pat.col)
                if pat.kind == "struct" and self.at_op("("):
                    raise ForgeError("only variant patterns can bind a value",
                                     pat.line, pat.col)
                if pat.kind == "variant" and self.at_op("("):
                    self.next()
                    b = self.expect_ident()
                    if b.value == "_":
                        raise ForgeError("wildcard arm cannot bind a value",
                                         b.line, b.col)
                    self.expect_op(")")
                    pat.binding = b.value
                self.expect_op("=>")
                body = self.parse_block()
                arms.append((pat, body))
                if self.at_op(","):
                    self.next()
            self.expect_op("}")
            return A.Match(expr, arms, kw.line, kw.col)
        if self.at_kw("spawn"):
            kw = self.next()
            expr = self.parse_expr()
            self.expect_stmt_semi()
            if not isinstance(expr, A.Call):
                raise ForgeError("spawn needs a function call", kw.line, kw.col)
            return A.Spawn(expr, kw.line, kw.col)
        # Structured concurrency: `scope { ... }` joins every task
        # spawned inside (directly or transitively) at the closing
        # brace. `scope` stays an ordinary identifier everywhere
        # else: only `scope` immediately followed by `{` at statement
        # position takes this branch, so `scope = 5;`, `scope();`,
        # and `let scope = ...;` all still parse as before.
        if self._at_provide_stmt():
            return self.parse_provide_stmt()
        if (self.peek().kind == "IDENT" and self.peek().value == "scope"
                and self.peek(1).kind == "OP" and self.peek(1).value == "{"):
            kw = self.next()
            body = self.parse_block()
            return A.Scope(body, kw.line, kw.col)
        if self.at_op("{"):
            return self.parse_block()
        if self._await_ahead():
            atok = self.next()
            if self.async_ret is None:
                raise ForgeError(
                    "await is only allowed inside an async "
                    "function in v1", atok.line, atok.col)
            expr = self.parse_expr()
            self.expect_op(";")
            return self._await_seq(expr, atok.line, atok.col,
                                   None)
        # General case: parse an expression, then either '=' (assignment)
        # or ';' (expression statement).
        tok = self.peek()
        expr = self.parse_expr()
        if (self.at_op("=") and isinstance(expr, A.Var)
                and self._await_ahead(1)):
            self.next()  # '='
            atok = self.next()  # 'await'
            if self.async_ret is None:
                raise ForgeError(
                    "await is only allowed inside an async "
                    "function in v1", atok.line, atok.col)
            rhs = self.parse_expr()
            self.expect_op(";")
            return self._await_seq(rhs, atok.line, atok.col,
                                   ("assign", expr.name))
        return self._parse_assign_tail(expr, tok)

    def parse_expr(self):
        # Ranges bind loosest: `1 + 2..3 + 4` is (1 + 2)..(3 + 4).
        # The right side is a plain binary expression, so chained
        # ranges (`a..b..c`) fail on the second `..`.
        left = self.parse_or()
        if self.at_op(".."):
            op = self.next()
            right = self.parse_or()
            left = A.RangeLit(left, right, op.line, op.col)
        # Top-500 #481: pipe `x |> f |> g` desugars to
        # g(f(x)): the left value becomes the FIRST argument
        # of the right-hand call. The target may be a bare
        # name (function or fn value), a call `f(a)` (piped
        # value inserted first), a method `obj.m` / `obj.m(a)`,
        # or any other callable expression (index, lambda).
        # Pipe binds looser than every binary operator, so
        # `a + b |> f` is f(a + b); parenthesise to pipe a
        # subexpression. Multi-line chains (#493) work: the
        # `|>` may lead or trail a line.
        while self._at_two_ops("|", ">"):
            op = self.next()
            self.next()  # '>'
            rhs = self.parse_postfix()
            if isinstance(rhs, A.Call):
                left = A.Call(rhs.name, [left] + rhs.args,
                              rhs.line, rhs.col)
            elif isinstance(rhs, A.MethodCall):
                left = A.MethodCall(rhs.base, rhs.method,
                                    [left] + rhs.args,
                                    rhs.line, rhs.col)
            elif isinstance(rhs, A.Var):
                left = A.Call(rhs.name, [left],
                              rhs.line, rhs.col)
            elif isinstance(rhs, A.FieldAccess):
                left = A.MethodCall(rhs.base, rhs.field,
                                    [left], rhs.line, rhs.col)
            elif isinstance(rhs, (A.IntLit, A.FloatLit,
                                  A.StrLit, A.BoolLit,
                                  A.ArrayLit, A.TupleLit,
                                  A.StructLit)):
                raise ForgeError(
                    "pipe target must be a function, call, "
                    "or method", op.line, op.col)
            else:
                left = A.IndirectCall(rhs, [left],
                                      op.line, op.col)
        # Top-500 #483: null-coalescing `opt ?? default`
        # desugars to an immediately-invoked lambda, so the
        # default is evaluated ONLY when the Option is
        # absent (lazy). `??` is right-associative and binds
        # looser than pipe: `x |> f ?? d` is (x |> f) ?? d,
        # `a ?? b |> f` is a ?? (b |> f). A try-then-coalesce
        # needs parentheses: `(opt?) ?? d`, because `??`
        # always lexes as one operator here.
        if self._at_two_ops("?", "?"):
            op = self.next()
            self.next()  # second '?'
            rhs = self.parse_expr()
            self._reject_walrus(left, "a ?? operand")
            self._reject_walrus(rhs, "a ?? operand")
            tmp = self._fresh_name("coalesce")
            var = lambda: A.Var(tmp, op.line, op.col)
            left = self._iife([
                A.Let(tmp, False, None, left, op.line, op.col),
                A.If(A.FieldAccess(var(), "present",
                                   op.line, op.col),
                     A.Block([A.Return(
                         A.FieldAccess(var(), "value",
                                       op.line, op.col),
                         op.line, op.col)]),
                     None, op.line, op.col),
                A.Return(rhs, op.line, op.col),
            ], op.line, op.col)
        # Top-500 #72: walrus `name := expr`, looser than every
        # other operator (PEP 572). The LHS is parsed as a full
        # or-expression (through the range handling) first, so
        # `a + b := x` errors; the LHS must be a plain Var
        # (field/index targets are v2). The RHS is a full
        # expression, so a nested walrus parses — the checker
        # rejects it (§3.5).
        if self.at_op(":="):
            op = self.next()
            if not isinstance(left, A.Var):
                raise ForgeError("walrus target must be a plain name "
                                 "(field and index targets are not "
                                 "supported in v1)", op.line, op.col)
            rhs = self.parse_expr()
            return A.NamedExpr(left.name, rhs, op.line, op.col)
        return left

    def _parse_bin(self, min_prec):
        left = self.parse_unary()
        toks = self.toks
        last = self._last
        prec_map = _BIN_PREC
        bin_op = A.BinOp
        while True:
            pos = self.pos
            tok = toks[pos] if pos < last else toks[last]
            if tok.kind != "OP":
                break
            op = tok.value
            prec = prec_map.get(op)
            if prec is None or prec < min_prec:
                break
            # `|` followed by `>` is the pipe operator (#481), never bitwise-or.
            if op == "|" and toks[pos + 1].kind == "OP" and toks[pos + 1].value == ">":
                break
            self.pos = pos + 1
            right = self._parse_bin(prec + 1)
            left = bin_op(op, left, right, tok.line, tok.col)
        return left

    def _level(self, sub, ops):
        left = sub()
        while self.peek().kind == "OP" and self.peek().value in ops:
            op = self.next()
            right = sub()
            left = A.BinOp(op.value, left, right, op.line, op.col)
        return left

    def parse_or(self):
        return self._parse_bin(1)

    def parse_and(self):
        return self._parse_bin(2)

    def parse_bitor(self):
        return self._parse_bin(3)

    def parse_bitxor(self):
        return self._parse_bin(4)

    def parse_bitand(self):
        return self._parse_bin(5)

    def parse_equality(self):
        return self._parse_bin(6)

    def parse_comparison(self):
        return self._parse_bin(7)

    def parse_shift(self):
        return self._parse_bin(8)

    def parse_additive(self):
        return self._parse_bin(9)

    def parse_multiplicative(self):
        return self._parse_bin(10)

    def parse_unary(self):
        tok = self.peek()
        if tok.kind == "OP" and tok.value in ("-", "!", "~"):
            self.next()
            return A.UnaryOp(tok.value, self.parse_unary(), tok.line, tok.col)
        return self.parse_postfix()

    def parse_call_args(self):
        """Parse `(a, b, name: c, ...)` — shared by direct calls,
        method calls and indirect calls (Top-500 #105). A named
        argument is `IDENT : expr`; it becomes a NamedArg node in
        call order, mixed with positional expressions. The checker
        validates names and order against the callee (it alone
        knows the declared params); the parser only records the
        shape. A trailing comma is allowed, as for positional
        args today."""
        args = []
        if not self.at_op(")"):
            while True:
                if (self.peek().kind == "IDENT"
                        and self.peek(1).kind == "OP"
                        and self.peek(1).value == ":"):
                    name = self.next()
                    self.next()  # ':'
                    args.append(A.NamedArg(name.value, self.parse_expr(),
                                           name.line, name.col))
                elif self._at_two_ops("..", "."):
                    # Top-500 #485: spread argument `...xs`.
                    # The checker accepts it only as the sole
                    # variadic-pack argument.
                    op = self.next()
                    self.next()  # '.'
                    args.append(A.Spread(self.parse_expr(),
                                         op.line, op.col))
                else:
                    args.append(self.parse_expr())
                if self.at_op(","):
                    self.next()
                    if self.at_op(")"):
                        break
                    continue
                break
        self.expect_op(")")
        return args

    @staticmethod
    def _is_postfix_start(toks, pos, last):
        cur = toks[pos] if pos < last else toks[last]
        ck = cur.kind
        if ck == "OP":
            return cur.value in _POSTFIX_OPS
        return ck == "KEYWORD" and cur.value == "as"

    def parse_postfix(self):
        expr = self.parse_primary()
        toks = self.toks
        last = self._last
        is_pf = self._is_postfix_start
        while is_pf(toks, self.pos, last):
            if self.at_op("(") and isinstance(expr, A.FieldAccess):
                # value.method(args): a method call, not a field read.
                # The checker resolves it: a real/extension method
                # of that name wins, else a fn-typed field of that
                # name is called directly through its row (b.f(x),
                # no let binding needed).
                tok = self.next()
                args = self.parse_call_args()
                # Top-500 #105: named arguments are not supported
                # in methods in v1 (the method-call arity paths
                # are separate from the top-level fn path).
                for a in args:
                    if isinstance(a, A.NamedArg):
                        raise ForgeError(
                            "named arguments are not supported in "
                            "methods in v1",
                            a.line, a.col)
                expr = A.MethodCall(expr.base, expr.field, args,
                                    tok.line, tok.col)
                continue
            if self.at_op("("):
                # Calling through a computed fn value: handlers[i](x),
                # make()(x), (f)(x) (Top-500 #103). A bare Var followed
                # by '(' never reaches here — parse_primary makes it a
                # Call — so every '(' here is an indirect call through
                # a computed value, checked against the callee's fn type.
                tok = self.next()
                args = self.parse_call_args()
                # Top-500 #105: a lambda literal called directly
                # takes no named arguments in v1 (a fn-typed value
                # has no declared parameter names to resolve
                # against — the checker rejects the general case).
                if isinstance(expr, A.Lambda):
                    for a in args:
                        if isinstance(a, A.NamedArg):
                            raise ForgeError(
                                "named arguments are not supported in "
                                "lambdas in v1",
                                a.line, a.col)
                expr = A.IndirectCall(expr, args, tok.line, tok.col)
                continue
            if self._at_two_ops("?", ".") \
                    and self.peek(2).kind == "IDENT":
                # Top-500 #482: optional chaining `opt?.field`
                # desugars to an immediately-invoked lambda
                # returning Option<field type>: present wraps
                # the field, absent stays absent. The absent
                # branch reads the field of the Option's
                # dummy value (an absent Option always holds
                # a dummy of the inner type -- there is no
                # null), which is a pure field read. Requires
                # the Option struct in scope (import
                # "option.fg"). Field access only in v1:
                # `opt?.method()` is a named error.
                op = self.next()
                self.next()  # '.'
                field = self.expect_ident()
                if self.at_op("("):
                    raise ForgeError(
                        "optional chaining method calls are "
                        "not supported in v1 (use if/match on "
                        "the Option, or chain a field)",
                        op.line, op.col)
                self._reject_walrus(expr, "a ?. operand")
                tmp = self._fresh_name("optchain")
                var = lambda tmp=tmp, op=op: A.Var(
                    tmp, op.line, op.col)
                access = lambda var=var, op=op, field=field: \
                    A.FieldAccess(
                        A.FieldAccess(var(), "value",
                                      op.line, op.col),
                        field.value, op.line, op.col)
                wrap = lambda present, access=access, op=op: \
                    A.StructLit(
                        "Option",
                        [("present",
                          A.BoolLit(present, op.line, op.col)),
                         ("value", access())],
                        op.line, op.col)
                expr = self._iife([
                    A.Let(tmp, False, None, expr,
                          op.line, op.col),
                    A.If(A.FieldAccess(var(), "present",
                                       op.line, op.col),
                         A.Block([A.Return(wrap(True),
                                           op.line, op.col)]),
                         None, op.line, op.col),
                    A.Return(wrap(False), op.line, op.col),
                ], op.line, op.col)
                continue
            if self.at_op("?") and not self._at_two_ops("?", "?"):
                tok = self.next()
                expr = A.Try(expr, tok.line, tok.col)
                continue
            if self.at_op("["):
                tok = self.next()
                idx = self.parse_expr()
                self.expect_op("]")
                expr = A.Index(expr, idx, tok.line, tok.col)
                continue
            if self.at_op("."):
                tok = self.next()
                if self.peek().kind == "INT":
                    # Tuple element read: t.0, t.1, ...
                    idx = self.next()
                    expr = A.TupleIndex(expr, int(idx.value),
                                        tok.line, tok.col)
                    continue
                field = self.expect_ident()
                expr = A.FieldAccess(expr, field.value, tok.line, tok.col)
                continue
            if self.at_kw("as"):
                tok = self.next()
                # No top-level union in a cast target: `x as int | y`
                # is a cast to int followed by a bitwise-or.
                target = self.parse_type(allow_union=False)
                expr = A.Cast(expr, target, tok.line, tok.col)
                continue
            break
        return expr

    def _check_block_expr_stmts(self, stmts, loop_depth=0):
        """Top-500 #488: a block expression desugars to an
        immediately-invoked lambda, so a `return` inside it
        would return from the lambda (not the enclosing
        function) and a break/continue targeting an outer
        loop would have no loop to target. Reject both by
        name; loops and lambdas nested inside the block are
        fine (their break/return are their own)."""
        for stmt in stmts:
            if isinstance(stmt, A.Return):
                raise ForgeError(
                    "return inside a block expression is not "
                    "supported in v1 (the block's tail "
                    "expression is its value)",
                    stmt.line, stmt.col)
            if isinstance(stmt, (A.Break, A.Continue)) \
                    and loop_depth == 0:
                kind = "break" if isinstance(stmt, A.Break) \
                    else "continue"
                raise ForgeError(
                    f"{kind} inside a block expression cannot "
                    f"target a loop outside the block in v1",
                    stmt.line, stmt.col)
            if isinstance(stmt, A.If):
                self._check_block_expr_stmts(
                    stmt.then.stmts, loop_depth)
                if stmt.els is not None:
                    self._check_block_expr_stmts(
                        stmt.els.stmts, loop_depth)
            elif isinstance(stmt, (A.While, A.For)):
                self._check_block_expr_stmts(
                    stmt.body.stmts, loop_depth + 1)
            elif isinstance(stmt, A.Match):
                for _pat, arm in stmt.arms:
                    self._check_block_expr_stmts(
                        arm.stmts, loop_depth)
            elif isinstance(stmt, A.Block):
                self._check_block_expr_stmts(
                    stmt.stmts, loop_depth)
            elif isinstance(stmt, A.Scope):
                self._check_block_expr_stmts(
                    stmt.body.stmts, loop_depth)
            elif isinstance(stmt, A.ComptimeIf):
                self._check_block_expr_stmts(
                    stmt.then.stmts, loop_depth)
                if stmt.els is not None:
                    self._check_block_expr_stmts(
                        stmt.els.stmts, loop_depth)

    def _parse_struct_lit_body(self, tok):
        self.next()
        fields = []
        if not self.at_op("}"):
            while True:
                fname = self.expect_ident()
                self.expect_op(":")
                fexpr = self.parse_expr()
                fields.append((fname.value, fexpr))
                if self.at_op(","):
                    self.next()
                    if self.at_op("}"):
                        break
                    continue
                break
        self.expect_op("}")
        return A.StructLit(tok.value, fields, tok.line, tok.col)

    def parse_primary(self):
        toks = self.toks
        pos = self.pos
        last = self._last
        tok = toks[pos] if pos < last else toks[last]
        tk = tok.kind
        if tk == "IDENT":
            npos = pos + 1 if pos < last else last
            self.pos = npos
            nxt = toks[npos] if npos < last else toks[last]
            if nxt.kind == "OP":
                nv = nxt.value
                if nv == "(":
                    self.pos = npos + 1 if npos < last else last
                    args = self.parse_call_args()
                    return A.Call(tok.value, args, tok.line, tok.col)
                if nv == "{" and self.looks_like_struct_lit():
                    return self._parse_struct_lit_body(tok)
            return A.Var(tok.value, tok.line, tok.col)
        if tk == "INT":
            self.pos = pos + 1 if pos < last else last
            return A.IntLit(tok.value, tok.line, tok.col)
        if tk == "FLOAT":
            self.pos = pos + 1 if pos < last else last
            return A.FloatLit(tok.value, tok.line, tok.col)
        if tk == "STR":
            self.pos = pos + 1 if pos < last else last
            return A.StrLit(tok.value, tok.line, tok.col)
        if tk == "KEYWORD":
            tv = tok.value
            if tv == "true" or tv == "false":
                self.pos = pos + 1 if pos < last else last
                return A.BoolLit(tv == "true", tok.line, tok.col)
            if tv == "fn":
                # Lambda expression (Top-500 #101): fn(params) -> ret
                # { body } — the fn-declaration shape minus the name.
                # No lexer change: `fn` never starts any other
                # expression form, so this branch is unambiguous.
                kw = self.next()
                params, _defaults, _variadic = self.parse_param_list(
                    allow_defaults=False, context="lambdas")
                ret = "void"
                ret_omitted = True
                if self.at_op("->"):
                    self.next()
                    ret = self.parse_type()
                    ret_omitted = False
                clauses = self.parse_contract_clauses(
                    context="lambdas")
                body = self._apply_tail(self.parse_block(), ret,
                                        ret_omitted)
                return A.Lambda(params, ret, body, kw.line, kw.col,
                                ret_omitted=ret_omitted,
                                needs=clauses[7], fails=clauses[6],
                                capabilities=clauses[4])
        if self.at_op("("):
            tok = self.next()
            first = self.parse_expr()
            if self.at_op(","):
                # Tuple literal: (v1, v2, ...) with >= 2 elements.
                elems = [first]
                while self.at_op(","):
                    self.next()
                    if self.at_op(")"):
                        break
                    elems.append(self.parse_expr())
                if len(elems) < 2:
                    raise ForgeError("tuple literals need at least two elements",
                                     tok.line, tok.col)
                self.expect_op(")")
                return A.TupleLit(elems, tok.line, tok.col)
            if self.at_op(":"):
                # Top-500 #495: inline type ascription
                # `(expr: Type)` -- a checked annotation, NOT
                # a cast: it desugars to an identity lambda
                # whose parameter type is Type, so the checker
                # proves expr has exactly that type (with the
                # usual argument assignability) and the value
                # passes through unconverted, copied like a
                # function argument. Parenthesised form only
                # in v1.
                self.next()
                target = self.parse_type()
                self.expect_op(")")
                if target == "void":
                    raise ForgeError(
                        "type ascription needs a value type, "
                        "not void", tok.line, tok.col)
                param = "__qasida_ascribe"
                lam = A.Lambda(
                    [(param, target)], target,
                    A.Block([A.Return(
                        A.Var(param, tok.line, tok.col),
                        tok.line, tok.col)]),
                    tok.line, tok.col, ascribe=True)
                return self._repos(
                    A.IndirectCall(lam, [first],
                                   tok.line, tok.col),
                    tok.line, tok.col, [0])
            self.expect_op(")")
            return first
        if self.at_op("{"):
            # Top-500 #488: block expression
            # `{ stmts; value }` in expression position,
            # desugaring to an immediately-invoked lambda
            # whose tail expression is the value (no tail:
            # void). Captured variables are read by value
            # (closure rules): assigning to an outer variable
            # inside the block is the checker's captured-
            # assignment error. A block at statement position
            # stays an ordinary block statement.
            tok = self.peek()
            body = self.parse_block()
            self._check_block_expr_stmts(body.stmts)
            body = self._apply_tail(body, "void",
                                    ret_omitted=True)
            return self._iife(body.stmts, tok.line, tok.col)
        if self.at_op("["):
            self.next()
            elems = []
            if not self.at_op("]"):
                while True:
                    if self._at_two_ops("..", "."):
                        # Top-500 #485: spread element
                        # `...xs` in an array literal.
                        op = self.next()
                        self.next()  # '.'
                        elems.append(A.Spread(
                            self.parse_expr(),
                            op.line, op.col))
                    else:
                        elems.append(self.parse_expr())
                    if self.at_op(","):
                        self.next()
                        if self.at_op("]"):
                            break
                        continue
                    break
            self.expect_op("]")
            if not any(isinstance(e, A.Spread) for e in elems):
                return A.ArrayLit(elems, tok.line, tok.col)
            # Spread literal desugars to a builder lambda:
            # elements are pushed in order, spread arrays are
            # iterated in order (each spread evaluated once).
            # Element copies follow push/for semantics.
            acc = self._fresh_name("spread")
            elt = self._fresh_name("spread_elem")
            stmts = [A.Let(acc, True, None,
                           A.ArrayLit([], tok.line, tok.col),
                           tok.line, tok.col)]
            for e in elems:
                if isinstance(e, A.Spread):
                    self._reject_walrus(e.expr,
                                        "a spread operand")
                    stmts.append(A.For(
                        elt, e.expr,
                        A.Block([A.ExprStmt(
                            A.Call("push",
                                   [A.Var(acc, tok.line,
                                          tok.col),
                                    A.Var(elt, tok.line,
                                          tok.col)],
                                   tok.line, tok.col),
                            tok.line, tok.col)]),
                        tok.line, tok.col))
                else:
                    stmts.append(A.ExprStmt(
                        A.Call("push",
                               [A.Var(acc, tok.line, tok.col),
                                e], tok.line, tok.col),
                        tok.line, tok.col))
            stmts.append(A.Return(
                A.Var(acc, tok.line, tok.col),
                tok.line, tok.col))
            return self._iife(stmts, tok.line, tok.col)
        raise ForgeError(f"expected an expression, got {self._d(tok)}", tok.line, tok.col)


def parse(source):
    # Top-500 batch M: macro/module/const expansion layer
    # (forge_lang/expand.py). Identity for files using none
    # of the new forms.
    import sys

    from .expand import expand_source_or_tokens
    old_limit = sys.getrecursionlimit()
    target_limit = max(old_limit, 4096)
    if target_limit > old_limit:
        sys.setrecursionlimit(target_limit)
    try:
        raw_toks, expanded_src = expand_source_or_tokens(source)
        toks = raw_toks if raw_toks is not None else tokenize(expanded_src)
        return Parser(toks).parse_program()
    except RecursionError as exc:
        raise ForgeError("expression nesting too deep (maximum parse depth exceeded)", 1, 1) from exc
    finally:
        # Keep the raised limit: checking/codegen walk the same
        # deep expression trees the parser just accepted (a
        # 300-term sum in test_stackusage_v1 recursed past the
        # default limit in the checker once parse restored it).
        pass
