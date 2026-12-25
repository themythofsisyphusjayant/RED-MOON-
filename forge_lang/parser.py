"""Recursive-descent parser for Qasida.

Precedence: || -> && -> == != -> < <= > >= -> + - -> * / % -> unary -> postfix -> primary
Postfix: indexing a[i], cast expr as float
"""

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


def _check_contract_context(context, kw):
    """Validate placement/context for contract, effect, capability, and assurance clauses."""
    if context == "placement":
        noun = kw.value if kw.value in ("effect", "capabilities", "assurance") else "requires/ensures"
        raise ForgeError(
            f"{noun} clauses belong between a function's return type and its body",
            kw.line, kw.col)
    if kw.value in ("effect", "capabilities", "assurance"):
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

    def parse_contract_clauses(self, context=None):
        """Contracts v1 + effect levels + capability
        effects + assurance levels:
        `requires <expr>` / `ensures <expr>` /
        `effect <level>` / `capabilities <set>` /
        `assurance <level>` clauses
        between the return type and the body, in that pinned
        order, each at most once. Returns (requires, ensures,
        ensures_token, effect, capabilities, assurance).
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
        while (self.at_kw("requires") or self.at_kw("ensures")
               or self.at_kw("invariant") or self.at_kw("effect")
               or self.at_kw("capabilities")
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
            if kw.value == "requires" and requires is not None:
                raise ForgeError(
                    "duplicate requires clause in v1 "
                    "(join conditions with &&)",
                    kw.line, kw.col)
            if kw.value == "ensures" and ensures is not None:
                raise ForgeError(
                    "duplicate ensures clause in v1 "
                    "(join conditions with &&)",
                    kw.line, kw.col)
            if kw.value == "effect" and effect is not None:
                raise ForgeError(
                    "duplicate effect clause in v1",
                    kw.line, kw.col)
            if kw.value == "capabilities" \
                    and capabilities is not None:
                raise ForgeError(
                    "duplicate capabilities clause in v1",
                    kw.line, kw.col)
            if kw.value == "assurance" and assurance is not None:
                raise ForgeError(
                    "duplicate assurance clause in v1",
                    kw.line, kw.col)
            if kw.value != "assurance" and assurance is not None:
                raise ForgeError(
                    f"{kw.value} must come before assurance",
                    kw.line, kw.col)
            if kw.value == "requires" and ensures is not None:
                raise ForgeError(
                    "requires must come before ensures",
                    kw.line, kw.col)
            if kw.value == "requires" and effect is not None:
                raise ForgeError(
                    "requires must come before effect",
                    kw.line, kw.col)
            if kw.value == "ensures" and effect is not None:
                raise ForgeError(
                    "ensures must come before effect",
                    kw.line, kw.col)
            if kw.value in ("requires", "ensures", "effect") \
                    and capabilities is not None:
                raise ForgeError(
                    f"{kw.value} must come before capabilities",
                    kw.line, kw.col)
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
                capabilities, assurance)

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
                    or self.at_kw("assurance")):
                # Contracts v1: clause keywords only belong
                # between a function's return type and its body.
                self.parse_contract_clauses(context="placement")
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

    def parse_extern(self):
        kw = self.expect_kw("extern")
        self.expect_kw("fn")
        name = self.expect_ident()
        self.expect_op("(")
        params = []
        if not self.at_op(")"):
            while True:
                pname = self.expect_ident()
                self.expect_op(":")
                if (self.at_op("..") and self.peek(1).kind == "OP"
                        and self.peek(1).value == "."):
                    raise ForgeError(
                        "variadic parameters are not supported in extern "
                        "functions in v1",
                        pname.line, pname.col)
                ptype = self.parse_type()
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

    def parse_type_params(self):
        """Parse <T, U> after a fn/struct name; return [] if absent."""
        if not self.at_op("<"):
            return []
        self.next()
        params = []
        while True:
            params.append(self.expect_ident().value)
            if self.at_op(","):
                self.next()
                if self.at_op(">"):
                    break
                continue
            break
        self.expect_op(">")
        return params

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
            base = f"fn({', '.join(params)}) -> {ret}"
        elif self.at_kw("readonly"):
            # `readonly [T]`: a read-only view of an array. The
            # inner type must be a plain array (nesting and
            # non-arrays are rejected here, with a clear message,
            # rather than surfacing as an unknown type later).
            self.next()
            if self.at_kw("readonly"):
                tok = self.peek()
                raise ForgeError("readonly cannot be nested",
                                 tok.line, tok.col)
            inner = self.parse_type()
            if not (inner.startswith("[") and inner.endswith("]")):
                tok = self.peek()
                raise ForgeError("readonly only applies to array types",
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
        if self.at_kw("mut"):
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
                pname = self.expect_ident()
                self.expect_op(":")
                if (self.at_op("..") and self.peek(1).kind == "OP"
                        and self.peek(1).value == "."):
                    raise ForgeError(
                        "variadic parameters are not supported in "
                        "trait methods in v1",
                        pname.line, pname.col)
                ptype = self.parse_type()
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
        kw = self.expect_kw("type")
        name = self.expect_ident()
        self.expect_op("=")
        target = self.parse_type()
        self.expect_op(";")
        return A.AliasDef(name.value, target, kw.line, kw.col)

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
        if self.at_kw("mut"):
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
                          nparams, context):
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
                pname = self.expect_ident()
                ptype, is_variadic, variadic = \
                    self._parse_param_type(
                        pname, allow_variadic, variadic,
                        len(params), context)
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

    def parse_func(self, allow_defaults=True, receiver_type=None):
        kw = self.expect_kw("fn")
        name = self.expect_ident()
        type_params = self.parse_type_params()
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
         capabilities, assurance) = \
            self.parse_contract_clauses(
            context=None if allow_defaults else "methods")
        if ensures is not None and ret == "void":
            raise ForgeError(
                f"ensures clause on void function '{name.value}' "
                f"(there is no result to promise about)",
                ensures_tok.line, ensures_tok.col)
        body = self.parse_block()
        return A.FuncDef(name.value, params, ret, body, kw.line, kw.col,
                         type_params=type_params, defaults=defaults,
                         variadic=variadic,
                         requires=requires, ensures=ensures, effect=effect,
                         capabilities=capabilities,
                         assurance=assurance)

    def parse_block(self):
        self.expect_op("{")
        stmts = []
        while not self.at_op("}"):
            if self.peek().kind == "EOF":
                raise ForgeError("unterminated block", self.peek().line, self.peek().col)
            stmts.append(self.parse_stmt())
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
        self.expect_op(";")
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
            self.expect_op(";")
            if isinstance(expr, A.Var):
                return A.Assign(expr.name, rhs, expr.line, expr.col)
            if isinstance(expr, A.Index):
                return A.IndexAssign(expr, rhs, expr.line, expr.col)
            if isinstance(expr, A.FieldAccess):
                return A.FieldAssign(expr, rhs, expr.line, expr.col)
            raise ForgeError("assignment target must be a variable, an index, or a field",
                             expr.line, expr.col)
        self.expect_op(";")
        return A.ExprStmt(expr, tok.line, tok.col)


    def parse_stmt(self):
        # Top-500 #62: a label prefix on a loop (`outer: for ...`,
        # `outer: while ...`). `ident:` at statement position is
        # otherwise a parse error, so the prefix is free: claim it
        # only when a loop keyword follows, else name the misuse.
        label = None
        if (self.peek().kind == "IDENT" and self.peek(1).kind == "OP"
                and self.peek(1).value == ":"):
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
            label = name_tok.value
        if (self.at_kw("requires") or self.at_kw("ensures")
                or self.at_kw("invariant")
                or self.at_kw("effect")
                or self.at_kw("capabilities")
                or self.at_kw("assurance")):
            # Contracts v1: clauses are not statements.
            self.parse_contract_clauses(context="placement")
        # Top-500 #70: `comptime if <pred> { } else { }`. `comptime`
        # stays an ordinary identifier everywhere else: only
        # `comptime` immediately followed by `if` at statement
        # position takes this branch, so `let comptime = 3;`,
        # `comptime = 5;`, and `comptime();` all still parse as
        # before (p12). `else comptime if` chains like `else if`.
        if (self.peek().kind == "IDENT" and self.peek().value == "comptime"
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
            body = self.parse_block()
            return A.NestedFn(name.value, params, ret, body, kw.line,
                              kw.col, type_params=type_params)
        if self.at_kw("let"):
            kw = self.next()
            mutable = False
            if self.at_kw("mut"):
                self.next()
                mutable = True
            name = self.expect_ident()
            ann = None
            if self.at_op(":"):
                self.next()
                ann = self.parse_type()
            self.expect_op("=")
            expr = self.parse_expr()
            self.expect_op(";")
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
        if self.at_kw("for"):
            kw = self.next()
            name = self.expect_ident()
            self.expect_kw("in")
            expr = self.parse_expr()
            body = self.parse_block()
            return A.For(name.value, expr, body, kw.line, kw.col, label)
        if self.at_kw("return"):
            tok = self.next()
            expr = None
            if not self.at_op(";"):
                expr = self.parse_expr()
            self.expect_op(";")
            return A.Return(expr, tok.line, tok.col)
        if self.at_kw("yield"):
            # Top-500 #74: `yield expr;` — a statement in a
            # generator fn; the checker desugars it (§3.3) before
            # infer/codegen ever see it.
            tok = self.next()
            expr = self.parse_expr()
            self.expect_op(";")
            return A.Yield(expr, tok.line, tok.col)
        if self.at_kw("break"):
            tok = self.next()
            blabel = None
            if self.peek().kind == "IDENT":
                blabel = self.next().value
            self.expect_op(";")
            return A.Break(tok.line, tok.col, blabel)
        if self.at_kw("continue"):
            tok = self.next()
            clabel = None
            if self.peek().kind == "IDENT":
                clabel = self.next().value
            self.expect_op(";")
            return A.Continue(tok.line, tok.col, clabel)
        if self.at_kw("defer"):
            kw = self.next()
            expr = self.parse_expr()
            self.expect_op(";")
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
            self.expect_op(";")
            if not isinstance(expr, A.Call):
                raise ForgeError("spawn needs a function call", kw.line, kw.col)
            return A.Spawn(expr, kw.line, kw.col)
        # Structured concurrency: `scope { ... }` joins every task
        # spawned inside (directly or transitively) at the closing
        # brace. `scope` stays an ordinary identifier everywhere
        # else: only `scope` immediately followed by `{` at statement
        # position takes this branch, so `scope = 5;`, `scope();`,
        # and `let scope = ...;` all still parse as before.
        if (self.peek().kind == "IDENT" and self.peek().value == "scope"
                and self.peek(1).kind == "OP" and self.peek(1).value == "{"):
            kw = self.next()
            body = self.parse_block()
            return A.Scope(body, kw.line, kw.col)
        if self.at_op("{"):
            return self.parse_block()
        # General case: parse an expression, then either '=' (assignment)
        # or ';' (expression statement).
        tok = self.peek()
        expr = self.parse_expr()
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

    def _level(self, sub, ops):
        left = sub()
        while self.peek().kind == "OP" and self.peek().value in ops:
            op = self.next()
            right = sub()
            left = A.BinOp(op.value, left, right, op.line, op.col)
        return left

    def parse_or(self):
        return self._level(self.parse_and, {"||"})

    def parse_and(self):
        return self._level(self.parse_bitor, {"&&"})

    def parse_bitor(self):
        return self._level(self.parse_bitxor, {"|"})

    def parse_bitxor(self):
        return self._level(self.parse_bitand, {"^"})

    def parse_bitand(self):
        return self._level(self.parse_equality, {"&"})

    def parse_equality(self):
        return self._level(self.parse_comparison, {"==", "!="})

    def parse_comparison(self):
        return self._level(self.parse_shift, {"<", "<=", ">", ">="})

    def parse_shift(self):
        return self._level(self.parse_additive, {"<<", ">>"})

    def parse_additive(self):
        return self._level(self.parse_multiplicative, {"+", "-"})

    def parse_multiplicative(self):
        return self._level(self.parse_unary, {"*", "/", "%"})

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

    def parse_postfix(self):
        expr = self.parse_primary()
        while True:
            if self.at_op("(") and isinstance(expr, A.FieldAccess):
                # value.method(args): a method call, not a field read.
                # Field access followed by '(' is unambiguous here:
                # a field can never itself be called (a fn-typed
                # field is read into a local first — Top-500 #103,
                # FN-C1c), so this stays a method call.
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
            if self.at_op("?"):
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

    def parse_primary(self):
        tok = self.peek()
        if tok.kind == "INT":
            self.next()
            return A.IntLit(tok.value, tok.line, tok.col)
        if tok.kind == "FLOAT":
            self.next()
            return A.FloatLit(tok.value, tok.line, tok.col)
        if tok.kind == "STR":
            self.next()
            return A.StrLit(tok.value, tok.line, tok.col)
        if tok.kind == "KEYWORD" and tok.value in ("true", "false"):
            self.next()
            return A.BoolLit(tok.value == "true", tok.line, tok.col)
        if self.at_kw("fn"):
            # Lambda expression (Top-500 #101): fn(params) -> ret
            # { body } — the fn-declaration shape minus the name.
            # No lexer change: `fn` never starts any other
            # expression form, so this branch is unambiguous.
            kw = self.next()
            params, _defaults, _variadic = self.parse_param_list(
                allow_defaults=False, context="lambdas")
            ret = "void"
            if self.at_op("->"):
                self.next()
                ret = self.parse_type()
            self.parse_contract_clauses(context="lambdas")
            body = self.parse_block()
            return A.Lambda(params, ret, body, kw.line, kw.col)
        if tok.kind == "IDENT":
            self.next()
            if self.at_op("("):
                self.next()
                args = self.parse_call_args()
                return A.Call(tok.value, args, tok.line, tok.col)
            if self.looks_like_struct_lit():
                # Struct literal: Name { field: value, ... }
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
            return A.Var(tok.value, tok.line, tok.col)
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
            self.expect_op(")")
            return first
        if self.at_op("["):
            self.next()
            elems = []
            if not self.at_op("]"):
                while True:
                    elems.append(self.parse_expr())
                    if self.at_op(","):
                        self.next()
                        if self.at_op("]"):
                            break
                        continue
                    break
            self.expect_op("]")
            return A.ArrayLit(elems, tok.line, tok.col)
        raise ForgeError(f"expected an expression, got {self._d(tok)}", tok.line, tok.col)


def parse(source):
    return Parser(tokenize(source)).parse_program()
