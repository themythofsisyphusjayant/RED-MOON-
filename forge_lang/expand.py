"""Compile-time expansion layer (Top-500 batch M).

One token-level expander, mirrored token-for-token in the hosted
compiler (examples/selfhost_expand.fg), implements the macro /
module / const family as desugaring to core Qasida before parsing:

- #112 mixins: `mixin M { fields; fn m(self) -> T { ... } }` plus
  `mixin M;` inside a struct. Desugars to a trait with default
  methods (#110) + an embedded fields struct (#111) + an impl.
  A user `impl M for S { ... }` overrides defaults / supplies
  required methods. Two mixins defaulting the same method with
  no override is an expansion ambiguity error naming both.
- #113 first-class modules: `module M { const C: int = 1; fn f()
  -> int { ... } }` is a value. Desugars to renamed functions, a
  struct of fn/const fields with wrapper methods, and a
  constructor. `module type S { fn f(int) -> int; }` is a module
  signature (a struct type); a module value converts to a
  signature value at direct call / let / return sites, checked
  member-by-member at expansion time.
- #118 anonymous structs: `struct { x: 1, y: "a" }` literals and
  `struct { x: int, y: str }` types. Structural identity: the
  same field-name/type shape is the same generated struct type.
- #120 const functions: `const fn f(...) -> T { ... }` runs at
  compile time when every argument is a compile-time value
  (folded to a literal) and as an ordinary function otherwise.
- #461 macros: `macro name { (pat) => template; ... }`
  macro_rules-style arms with ?name: expr|ident|block|type|
  literal fragments, invoked `name!(args)`.
- #462 compile-time execution: `comptime { ... }` blocks and
  top-level `const NAME: T = expr;`, evaluated by the restricted
  compile-time evaluator below.
- #470 hygienic macros: locals declared inside a macro/syntax
  template are renamed per expansion and cannot capture or be
  captured by caller names; fragment tokens keep caller meaning.
- #471 procedural macros: `proc_macro name(p: int|str|ident|
  tokens) -> tokens { body }` -- a compile-time function over
  token text (the plugin API) returning code to splice.
- #473 type-level numbers: const-generic structs/functions
  (`struct Fixed<const N: int> { data: [int; N] }`,
  `fn sum_n<const N: int>(v: [int; N]) -> int`) monomorphised
  per size, on top of sized arrays `[T; N]` (#12).
- #479 user-defined syntax: `syntax unless { unless ?c: expr
  { ?body: block } => if !?c { ?body } }` registers a new
  statement form expanding to core syntax.
- @derive(Json, Eq, Debug, Cli) on a struct: expands to the
  struct plus Name_default and the requested generated
  functions (to_json/from_json with typed, named-error
  decode, eq, debug, cli_help/try_from_cli/from_cli),
  calling dv_* helpers in stdlib derive_runtime.fg (import
  emitted once per file). Field types: primitives, arrays
  of primitives, a named struct, an array of named structs.
- #480 staged compilation: `stage1 fn gen() -> str { ... }`
  plus `splice gen();` and `quote { ... }` code-as-data,
  generating code compiled in the same build.

Named v1 limits: expansion is per-file (a macro/module/mixin
defined in an imported file does not expand in the importer;
the imported file expands its own uses before merging);
declarations are top-level only; the compile-time evaluator is
a restricted subset (int/float/str/bool/arrays, let/assign/
if/while/for/return, calls to const/stage1/proc functions and
len/upper/lower/trim/substr/itoa/parse_int) with step, depth
and string caps; macro hygiene covers template locals (global
names in a template resolve as written at the use site);
user-defined syntax is statement-position only; module-to-
signature conversion happens at direct call/let/return sites;
anonymous-struct field types are inferred from literals (or a
known shape with the same field names); `fmt` prints the
expanded core form. Names starting with `__exp_` are reserved.

If a file contains none of the new forms, expansion is the
identity: the original source is returned unchanged, so every
existing program (including the self-hosted compiler sources)
parses exactly as before.
"""

from .errors import ForgeError

# Token kinds, shared with examples/selfhost_lex.fg.
K_INT, K_FLOAT, K_STR, K_IDENT, K_KEYWORD, K_OP = 0, 1, 2, 3, 4, 5

I64_MIN = -9223372036854775808
I64_MAX = 9223372036854775807
STEP_CAP = 100000
DEPTH_CAP = 256
STR_CAP = 1000000
EXPAND_CAP = 10000

PRIMITIVE_TYPES = ("int", "float", "str", "bool")
BUILTINS_CT = ("len", "upper", "lower", "trim", "substr",
               "itoa", "parse_int")


def tok(kind, text, line=0, col=0):
    return [kind, text, line, col]


def idt(text, line=0, col=0):
    return [K_IDENT, text, line, col]


def kwt(text, line=0, col=0):
    return [K_KEYWORD, text, line, col]


def opt(text, line=0, col=0):
    return [K_OP, text, line, col]


def escape_str(value):
    out = []
    for ch in value:
        mapping = {"\n": "\\n", "\t": "\\t", "\r": "\\r",
                   "\\": "\\\\", '"': '\\"', "\0": "\\0",
                   "\x01": "\\0"}
        out.append(mapping.get(ch, ch))
    return '"' + "".join(out) + '"'


def emit_tokens(toks):
    """Token list -> source text (space-joined; re-lexable)."""
    parts = []
    for t in toks:
        if t[0] == K_STR:
            parts.append(escape_str(t[1]))
        else:
            parts.append(t[1])
    return " ".join(parts)


def is_id(t, name=None):
    return t[0] == K_IDENT and (name is None or t[1] == name)


def is_kw(t, name=None):
    return t[0] == K_KEYWORD and (name is None or t[1] == name)


def is_op(t, text=None):
    return t[0] == K_OP and (text is None or t[1] == text)


OPENERS = ("{", "(", "[")
CLOSERS = ("}", ")", "]")


def match_bracket(toks, i):
    """Index of the bracket matching toks[i] (an opener), or -1."""
    pairs = {"{": "}", "(": ")", "[": "]"}
    want = pairs.get(toks[i][1])
    if want is None:
        return -1
    depth = 0
    for j in range(i, len(toks)):
        if toks[j][0] == K_OP:
            if toks[j][1] == toks[i][1]:
                depth += 1
            elif toks[j][1] == want:
                depth -= 1
                if depth == 0:
                    return j
    return -1


def split_top(toks, sep=",", angles=False):
    """Split on top-level `sep` operators. `angles` also
    tracks <> depth (type contexts with generic arguments)."""
    parts = []
    cur = []
    depth = 0
    for t in toks:
        if t[0] == K_OP and t[1] in OPENERS:
            depth += 1
        elif t[0] == K_OP and t[1] in CLOSERS:
            depth -= 1
        elif angles and is_op(t, "<"):
            depth += 1
        elif angles and is_op(t, ">"):
            depth -= 1
        if depth == 0 and is_op(t, sep):
            parts.append(cur)
            cur = []
        else:
            cur.append(t)
    parts.append(cur)
    return parts


def split_fields(toks):
    """Split struct/anon field lists on top-level ',' or ';'
    that introduce another `name:` field (so generic types
    and expressions containing commas survive)."""
    parts = []
    cur = []
    depth = 0
    for i, t in enumerate(toks):
        if t[0] == K_OP and t[1] in OPENERS:
            depth += 1
        elif t[0] == K_OP and t[1] in CLOSERS:
            depth -= 1
        if depth == 0 and t[1] in (",", ";") and t[0] == K_OP:
            nxt = toks[i + 1] if i + 1 < len(toks) else None
            nxt2 = toks[i + 2] if i + 2 < len(toks) else None
            if nxt is None or (is_id(nxt) and nxt2 is not None
                               and is_op(nxt2, ":")):
                parts.append(cur)
                cur = []
                continue
        cur.append(t)
    if cur:
        parts.append(cur)
    return [p for p in parts if p]


def find_top(toks, text, start=0):
    depth = 0
    for j in range(start, len(toks)):
        t = toks[j]
        if t[0] == K_OP and t[1] in OPENERS:
            if depth == 0 and t[1] == text:
                return j
            depth += 1
        elif t[0] == K_OP and t[1] in CLOSERS:
            depth -= 1
        elif depth == 0 and t[1] == text:
            return j
    return -1


def type_text(toks):
    return emit_tokens(toks)


def sanitize_type(text):
    out = []
    for ch in text:
        if ch.isalnum() or ch == "_":
            out.append(ch)
        elif ch == "[":
            out.append("arr_")
        elif ch == "]":
            out.append("")
        elif ch in (";", "<", ","):
            out.append("_")
        elif ch in (">", " "):
            out.append("")
        else:
            out.append("_")
    return "".join(out)


class ExpandError(ForgeError):
    pass


def ct_error(msg, t=None):
    if t is not None and t[2]:
        raise ExpandError(msg, t[2], t[3])
    raise ExpandError(msg)


def value_kind(v):
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        return "int"
    if isinstance(v, float):
        return "float"
    if isinstance(v, str):
        return "str"
    if isinstance(v, list):
        return "array"
    return "void"


def check_i64(v, t=None):
    if v < I64_MIN or v > I64_MAX:
        ct_error("compile-time integer overflow (i64 range)", t)
    return v


def trunc_div(a, b):
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


class Evaluator:
    """Restricted compile-time evaluator over a token slice.

    Values: int / float / str / bool / list. `state` supplies
    const fns, stage1 fns and top-level consts. Flow codes:
    0 normal, 1 return, 2 break, 3 continue.
    """

    def __init__(self, state, toks, env=None, depth=0):
        self.state = state
        self.toks = toks
        self.pos = 0
        self.env = dict(env or {})
        self.depth = depth

    def peek(self):
        if self.pos < len(self.toks):
            return self.toks[self.pos]
        return tok(K_OP, "")

    def next(self):
        t = self.peek()
        self.pos += 1
        return t

    def expect_op(self, text):
        t = self.next()
        if not is_op(t, text):
            ct_error(f"compile-time: expected '{text}', "
                     f"got '{t[1]}'", t)

    def step(self, t=None):
        self.state.steps += 1
        if self.state.steps > STEP_CAP:
            ct_error("compile-time evaluation step limit "
                     f"({STEP_CAP}) exceeded", t)

    # ---- statements ----
    def exec_block(self):
        """Execute statements until EOF or a closing brace
        (not consumed). Returns (flow, value)."""
        while self.pos < len(self.toks):
            t = self.peek()
            if is_op(t, "}"):
                break
            if is_op(t, ";"):
                self.next()
                continue
            flow, val = self.exec_stmt()
            if flow != 0:
                return flow, val
        return 0, None

    def exec_scoped_block(self):
        self.expect_op("{")
        saved = dict(self.env)
        flow, val = self.exec_block()
        self.expect_op("}")
        if flow == 0:
            # Block-local bindings die; assignments to outer
            # names persist.
            for k in list(self.env):
                if k not in saved:
                    del self.env[k]
        return flow, val

    def exec_stmt(self):
        self.step(self.peek())
        t = self.peek()
        if is_kw(t, "let"):
            self.next()
            if is_kw(self.peek(), "mut"):
                self.next()
            name = self.next()
            if not is_id(name):
                ct_error("compile-time: let needs a name", name)
            if is_op(self.peek(), ":"):
                self.next()
                self.skip_type()
            self.expect_op("=")
            val = self.eval_expr()
            self.expect_op(";")
            self.env[name[1]] = val
            return 0, None
        if is_kw(t, "return"):
            self.next()
            if is_op(self.peek(), ";"):
                self.next()
                return 1, None
            val = self.eval_expr()
            self.expect_op(";")
            return 1, val
        if is_kw(t, "if"):
            return self.exec_if()
        if is_kw(t, "while"):
            self.next()
            start = self.pos
            while True:
                self.pos = start
                cond = self.eval_expr()
                if value_kind(cond) != "bool":
                    ct_error("compile-time: while condition "
                             "must be bool", t)
                if not cond:
                    self.skip_block()
                    break
                flow, val = self.exec_scoped_block()
                if flow == 1:
                    return flow, val
                if flow == 2:
                    break
                self.step(t)
            return 0, None
        if is_kw(t, "for"):
            return self.exec_for()
        if is_kw(t, "break"):
            self.next()
            self.expect_op(";")
            return 2, None
        if is_kw(t, "continue"):
            self.next()
            self.expect_op(";")
            return 3, None
        if is_op(t, "{"):
            return self.exec_scoped_block()
        # Assignment or expression statement.
        save = self.pos
        if is_id(t):
            nxt = self.toks[self.pos + 1] \
                if self.pos + 1 < len(self.toks) else tok(K_OP, "")
            if is_op(nxt, "=") or nxt[1] in ("+=", "-=", "*=",
                                              "/=", "%="):
                name = self.next()[1]
                op = self.next()[1]
                val = self.eval_expr()
                self.expect_op(";")
                if op != "=":
                    if name not in self.env:
                        ct_error(f"compile-time: undefined "
                                 f"variable '{name}'", t)
                    val = self.apply_binop(op[0],
                                           self.env[name], val, t)
                self.env[name] = val
                return 0, None
            if is_op(nxt, "["):
                # arr[i] = expr; / arr[i] += expr;
                close = match_bracket(self.toks, self.pos + 1)
                after = self.toks[close + 1] \
                    if 0 <= close + 1 < len(self.toks) \
                    else tok(K_OP, "")
                if is_op(after, "=") or after[1] in (
                        "+=", "-=", "*=", "/=", "%="):
                    name = self.next()[1]
                    self.expect_op("[")
                    idx = self.eval_expr()
                    self.expect_op("]")
                    op = self.next()[1]
                    val = self.eval_expr()
                    self.expect_op(";")
                    arr = self.env.get(name)
                    if not isinstance(arr, list) or \
                            not isinstance(idx, int) or \
                            isinstance(idx, bool) or \
                            idx < 0 or idx >= len(arr):
                        ct_error("compile-time: bad index "
                                 "assignment", t)
                    if op != "=":
                        val = self.apply_binop(op[0], arr[idx],
                                               val, t)
                    arr[idx] = val
                    return 0, None
        self.pos = save
        val = self.eval_expr()
        if is_op(self.peek(), ";"):
            self.next()
            return 0, None
        # Final expression of a block (comptime { ... expr }).
        return 1, val

    def exec_if(self):
        self.next()  # if
        cond = self.eval_expr()
        if value_kind(cond) != "bool":
            ct_error("compile-time: if condition must be bool")
        if cond:
            flow, val = self.exec_scoped_block()
            if is_kw(self.peek(), "else"):
                self.next()
                if is_kw(self.peek(), "if"):
                    self.skip_if()
                else:
                    self.skip_block()
            return flow, val
        self.skip_block()
        if is_kw(self.peek(), "else"):
            self.next()
            if is_kw(self.peek(), "if"):
                return self.exec_if()
            return self.exec_scoped_block()
        return 0, None

    def skip_block(self):
        t = self.next()
        if not is_op(t, "{"):
            ct_error("compile-time: expected '{'", t)
        depth = 1
        while self.pos < len(self.toks) and depth > 0:
            x = self.next()
            if is_op(x, "{"):
                depth += 1
            elif is_op(x, "}"):
                depth -= 1

    def skip_if(self):
        self.next()  # if
        # Skip condition tokens up to the block brace.
        depth = 0
        while self.pos < len(self.toks):
            t = self.peek()
            if is_op(t, "{") and depth == 0:
                break
            if t[0] == K_OP and t[1] in OPENERS:
                depth += 1
            elif t[0] == K_OP and t[1] in CLOSERS:
                depth -= 1
            self.next()
        self.skip_block()
        if is_kw(self.peek(), "else"):
            self.next()
            if is_kw(self.peek(), "if"):
                self.skip_if()
            else:
                self.skip_block()

    def exec_for(self):
        t = self.next()  # for
        name = self.next()
        if not is_id(name) or not is_kw(self.next(), "in"):
            ct_error("compile-time: for needs 'name in expr'", t)
        # Range form a..b or array expression.
        first = self.eval_expr()
        if is_op(self.peek(), ".."):
            self.next()
            last = self.eval_expr()
            if value_kind(first) != "int" or \
                    value_kind(last) != "int":
                ct_error("compile-time: range bounds must "
                         "be int", t)
            items = list(range(first, last))
            if len(items) > STEP_CAP:
                ct_error("compile-time: range too large", t)
        else:
            if not isinstance(first, list):
                ct_error("compile-time: for needs an array "
                         "or range", t)
            items = first
        body_start = self.pos
        for item in items:
            self.pos = body_start
            self.env[name[1]] = item
            flow, val = self.exec_scoped_block()
            if flow == 1:
                return flow, val
            if flow == 2:
                break
            self.step(t)
        if not items:
            self.pos = body_start
            self.skip_block()
        if name[1] in self.env:
            del self.env[name[1]]
        return 0, None

    def skip_type(self):
        # Skip a type annotation up to '=' / ',' / ')' at depth 0.
        depth = 0
        while self.pos < len(self.toks):
            t = self.peek()
            if depth == 0 and t[1] in ("=", ",", ")", ";"):
                return
            if t[0] == K_OP and t[1] in OPENERS:
                depth += 1
            elif t[0] == K_OP and t[1] in CLOSERS:
                if depth == 0:
                    return
                depth -= 1
            if is_op(t, "<"):
                depth += 1
            elif is_op(t, ">"):
                depth -= 1
            self.next()

    # ---- expressions ----
    def eval_expr(self):
        return self.eval_or()

    def eval_or(self):
        val = self.eval_and()
        while is_op(self.peek(), "||"):
            t = self.next()
            rhs = self.eval_and()
            if value_kind(val) != "bool" or \
                    value_kind(rhs) != "bool":
                ct_error("compile-time: || needs bool", t)
            val = val or rhs
        return val

    def eval_and(self):
        val = self.eval_cmp()
        while is_op(self.peek(), "&&"):
            t = self.next()
            rhs = self.eval_cmp()
            if value_kind(val) != "bool" or \
                    value_kind(rhs) != "bool":
                ct_error("compile-time: && needs bool", t)
            val = val and rhs
        return val

    def eval_cmp(self):
        val = self.eval_add()
        while self.peek()[1] in ("==", "!=", "<", "<=", ">",
                                 ">=") and self.peek()[0] == K_OP:
            t = self.next()
            rhs = self.eval_add()
            val = self.apply_cmp(t[1], val, rhs, t)
        return val

    def eval_add(self):
        val = self.eval_mul()
        while self.peek()[1] in ("+", "-") and \
                self.peek()[0] == K_OP:
            t = self.next()
            rhs = self.eval_mul()
            val = self.apply_binop(t[1], val, rhs, t)
        return val

    def eval_mul(self):
        val = self.eval_unary()
        while self.peek()[1] in ("*", "/", "%") and \
                self.peek()[0] == K_OP:
            t = self.next()
            rhs = self.eval_unary()
            val = self.apply_binop(t[1], val, rhs, t)
        return val

    def eval_unary(self):
        t = self.peek()
        if is_op(t, "!"):
            self.next()
            val = self.eval_unary()
            if value_kind(val) != "bool":
                ct_error("compile-time: ! needs bool", t)
            return not val
        if is_op(t, "-"):
            self.next()
            val = self.eval_unary()
            if value_kind(val) == "int":
                return check_i64(-val, t)
            if value_kind(val) == "float":
                return -val
            ct_error("compile-time: - needs a number", t)
        return self.eval_postfix()

    def eval_postfix(self):
        val = self.eval_primary()
        while is_op(self.peek(), "["):
            t = self.next()
            idx = self.eval_expr()
            self.expect_op("]")
            if value_kind(idx) != "int":
                ct_error("compile-time: index must be int", t)
            if isinstance(val, list):
                if idx < 0 or idx >= len(val):
                    ct_error("compile-time: index out of "
                             "bounds", t)
                val = val[idx]
            elif isinstance(val, str):
                check_ascii(val, t)
                if idx < 0 or idx >= len(val):
                    ct_error("compile-time: index out of "
                             "bounds", t)
                val = val[idx]
            else:
                ct_error("compile-time: value is not "
                         "indexable", t)
        return val

    def eval_primary(self):
        self.step(self.peek())
        t = self.next()
        if t[0] == K_INT:
            return check_i64(int(t[1]), t)
        if t[0] == K_FLOAT:
            return float(t[1])
        if t[0] == K_STR:
            return t[1]
        if is_kw(t, "true"):
            return True
        if is_kw(t, "false"):
            return False
        if is_op(t, "("):
            val = self.eval_expr()
            self.expect_op(")")
            return val
        if is_op(t, "["):
            items = []
            if not is_op(self.peek(), "]"):
                while True:
                    items.append(self.eval_expr())
                    if is_op(self.peek(), ","):
                        self.next()
                        continue
                    break
            self.expect_op("]")
            return items
        if is_id(t, "comptime") and is_op(self.peek(), "{"):
            self.next()
            _flow, val = self.exec_block()
            self.expect_op("}")
            if val is None:
                ct_error("compile-time: comptime block has "
                         "no value", t)
            return val
        if is_id(t):
            if is_op(self.peek(), "("):
                return self.eval_call(t)
            if t[1] in self.env:
                return self.env[t[1]]
            if t[1] in self.state.consts:
                return self.state.consts[t[1]]
            ct_error(f"compile-time: undefined name "
                     f"'{t[1]}'", t)
        ct_error(f"compile-time: unexpected token '{t[1]}'", t)

    def eval_call(self, name_tok):
        name = name_tok[1]
        self.expect_op("(")
        args = []
        if not is_op(self.peek(), ")"):
            while True:
                args.append(self.eval_expr())
                if is_op(self.peek(), ","):
                    self.next()
                    continue
                break
        self.expect_op(")")
        return self.state.call_ct(name, args, name_tok,
                                  self.depth)

    def apply_cmp(self, op, a, b, t):
        ka, kb = value_kind(a), value_kind(b)
        if ka != kb or ka == "array":
            ct_error(f"compile-time: cannot compare {ka} "
                     f"and {kb}", t)
        if op == "==":
            return a == b
        if op == "!=":
            return a != b
        if ka == "bool":
            ct_error("compile-time: bool has no ordering", t)
        if op == "<":
            return a < b
        if op == "<=":
            return a <= b
        if op == ">":
            return a > b
        return a >= b

    def apply_binop(self, op, a, b, t):
        ka, kb = value_kind(a), value_kind(b)
        if op == "+" and ka == "str" and kb == "str":
            out = a + b
            if len(out) > STR_CAP:
                ct_error("compile-time: string too large", t)
            return out
        if ka == "int" and kb == "int":
            if op == "+":
                return check_i64(a + b, t)
            if op == "-":
                return check_i64(a - b, t)
            if op == "*":
                return check_i64(a * b, t)
            if op == "/":
                if b == 0:
                    ct_error("compile-time: division by zero", t)
                return check_i64(trunc_div(a, b), t)
            if op == "%":
                if b == 0:
                    ct_error("compile-time: division by zero", t)
                return a - trunc_div(a, b) * b
        if ka == "float" and kb == "float":
            if op == "+":
                return a + b
            if op == "-":
                return a - b
            if op == "*":
                return a * b
            if op == "/":
                if b == 0.0:
                    ct_error("compile-time: division by zero", t)
                return a / b
            ct_error("compile-time: % needs int", t)
        ct_error(f"compile-time: cannot apply '{op}' to "
                 f"{ka} and {kb}", t)


def check_ascii(s, t=None):
    for ch in s:
        if ord(ch) > 127:
            ct_error("compile-time string operations are "
                     "ASCII-only in v1", t)


def ascii_upper(s):
    return "".join(chr(ord(c) - 32) if "a" <= c <= "z"
                   else c for c in s)


def ascii_lower(s):
    return "".join(chr(ord(c) + 32) if "A" <= c <= "Z"
                   else c for c in s)


def format_ct_float(v, t=None):
    """Shared float spelling with the hosted expander:
    fixed 10 fractional digits, trailing zeros trimmed.
    Magnitudes outside [1e-4, 1e15) are a named v1 limit."""
    if v != v or v in (float("inf"), float("-inf")):  # noqa: PLR0124
        ct_error("compile-time: non-finite float has no "
                 "literal form", t)
    if v != 0.0 and (abs(v) >= 1e15 or abs(v) < 0.0001):
        ct_error("compile-time: float magnitude outside "
                 "[1e-4, 1e15) has no literal form in v1", t)
    s = f"{v:.10f}"
    if "." in s:
        s = s.rstrip("0")
        if s.endswith("."):
            s += "0"
    return s


def value_to_tokens(v, t=None):
    """Compile-time value -> literal tokens."""
    if isinstance(v, bool):
        return [kwt("true" if v else "false")]
    if isinstance(v, int):
        if v < 0:
            return [opt("-"), tok(K_INT, str(-v))]
        return [tok(K_INT, str(v))]
    if isinstance(v, float):
        s = format_ct_float(v, t)
        if v < 0:
            return [opt("-"), tok(K_FLOAT, s[1:])]
        return [tok(K_FLOAT, s)]
    if isinstance(v, str):
        return [tok(K_STR, v)]
    if isinstance(v, list):
        out = [opt("[")]
        for i, item in enumerate(v):
            if i:
                out.append(opt(","))
            out.extend(value_to_tokens(item, t))
        out.append(opt("]"))
        return out
    ct_error("compile-time: value has no literal form", t)


class State:
    def __init__(self):
        self.macros = {}       # name -> {arms:[{pat,tmpl,block}]}
        self.procs = {}        # name -> {params, body}
        self.syntaxes = {}     # name -> {pat, tmpl}
        self.mixins = {}       # name -> {fields, methods_toks,
                               #          method_names, defaults}
        self.modules = {}      # name -> {fns, consts}
        self.sigs = {}         # name -> {members}
        self.const_fns = {}    # name -> {params, body}
        self.stage_fns = {}    # name -> {params, body}
        self.consts = {}       # name -> value
        self.cg_structs = {}   # name -> {tparams, cparams, fields}
        self.cg_fns = {}       # name -> {tparams, cparams, params,
                               #          ret, body}
        self.fn_table = {}     # name -> [(param_types, ret)]
        self.struct_fields = {}   # name -> [(field, mixin|None)]
        self.struct_mixins = {}   # name -> [mixin names]
        self.known_types = set(PRIMITIVE_TYPES)
        self.generated = []    # decl tokens before rewrite
        self.appended = []     # decl tokens after rewrite
        self.anon_shapes = {}  # shape key -> generated name
        self.cg_done = set()   # instantiation names generated
        self.counter = 0
        self.steps = 0
        self.changed = False
        self.derive_imported = False

    def fresh(self, base):
        self.counter += 1
        return f"__exp_{base}_{self.counter}"

    def claim_name(self, name, kind, t):
        for reg, what in ((self.macros, "macro"),
                          (self.procs, "proc_macro"),
                          (self.syntaxes, "syntax"),
                          (self.mixins, "mixin"),
                          (self.modules, "module"),
                          (self.sigs, "module type"),
                          (self.const_fns, "const fn"),
                          (self.stage_fns, "stage1 fn"),
                          (self.cg_structs, "const-generic struct"),
                          (self.cg_fns, "const-generic fn")):
            if name in reg:
                ct_error(f"{kind} '{name}' conflicts with the "
                         f"{what} of the same name (ambiguity "
                         f"is an error)", t)
        if name.startswith("__exp_"):
            ct_error(f"name '{name}' is reserved for "
                     f"expansion-generated code", t)

    # ---- compile-time calls ----
    def call_ct(self, name, args, t, depth):
        if depth > DEPTH_CAP:
            ct_error("compile-time recursion depth limit "
                     f"({DEPTH_CAP}) exceeded", t)
        if name in BUILTINS_CT:
            return self.call_builtin(name, args, t)
        fn = self.const_fns.get(name) or self.stage_fns.get(name)
        if fn is None:
            ct_error(f"compile-time: '{name}' is not a const "
                     f"fn, stage1 fn or compile-time builtin",
                     t)
        if len(args) != len(fn["params"]):
            ct_error(f"compile-time: '{name}' takes "
                     f"{len(fn['params'])} argument(s), got "
                     f"{len(args)}", t)
        env = dict(zip(fn["params"], args))
        ev = Evaluator(self, fn["body"], env, depth + 1)
        flow, val = ev.exec_block()
        if flow != 1:
            ct_error(f"compile-time: '{name}' returned no "
                     f"value", t)
        return val

    def call_builtin(self, name, args, t):
        if name == "len":
            if len(args) != 1 or value_kind(args[0]) not in (
                    "str", "array"):
                ct_error("compile-time: len needs one str or "
                         "array", t)
            if isinstance(args[0], str):
                check_ascii(args[0], t)
            return len(args[0])
        if name in ("upper", "lower", "trim"):
            if len(args) != 1 or not isinstance(args[0], str):
                ct_error(f"compile-time: {name} needs one "
                         f"str", t)
            check_ascii(args[0], t)
            if name == "upper":
                return ascii_upper(args[0])
            if name == "lower":
                return ascii_lower(args[0])
            return args[0].strip(" \t\n\r")
        if name == "substr":
            if len(args) != 3 or not isinstance(args[0], str) \
                    or value_kind(args[1]) != "int" \
                    or value_kind(args[2]) != "int":
                ct_error("compile-time: substr needs "
                         "(str, int, int)", t)
            check_ascii(args[0], t)
            s, i, n = args
            if i < 0 or n < 0 or i > len(s):
                ct_error("compile-time: substr out of "
                         "bounds", t)
            return s[i:i + n]
        if name == "itoa":
            if len(args) != 1 or value_kind(args[0]) != "int":
                ct_error("compile-time: itoa needs one int", t)
            return str(args[0])
        if name == "parse_int":
            if len(args) != 1 or not isinstance(args[0], str):
                ct_error("compile-time: parse_int needs one "
                         "str", t)
            text = args[0].strip(" \t\n\r")
            digits = text[1:] if text[:1] in ("-", "+") \
                else text
            if not digits or not all(
                    c in "0123456789" for c in digits):
                ct_error("compile-time: parse_int could not "
                         f"parse '{args[0]}'", t)
            return check_i64(int(text), t)
        ct_error(f"compile-time: unknown builtin '{name}'", t)

    def eval_tokens(self, toks, env=None):
        ev = Evaluator(self, toks, env or {})
        val = ev.eval_expr()
        if ev.pos != len(toks):
            ct_error("compile-time: trailing tokens in "
                     "expression", toks[ev.pos])
        return val

    def try_eval_tokens(self, toks):
        """Evaluate if every name resolves at compile time;
        return (True, value) or (False, None). A name that is
        a const/stage fn or const but misused still errors."""
        for i, t in enumerate(toks):
            if is_id(t):
                prev = toks[i - 1] if i else None
                if prev is not None and is_op(prev, "."):
                    return False, None
                if t[1] in self.consts or \
                        t[1] in self.const_fns or \
                        t[1] in self.stage_fns or \
                        t[1] in BUILTINS_CT:
                    continue
                return False, None
            if is_kw(t) and t[1] not in ("true", "false"):
                return False, None
        return True, self.eval_tokens(toks)


def parse_params(toks):
    """Parameter list tokens (inside parens) ->
    [(name, type_toks)] ; bare names get empty type."""
    if not toks:
        return []
    out = []
    for part in split_top(toks, angles=True):
        if not part:
            continue
        colon = find_top(part, ":")
        if colon == -1:
            # `self` or untyped name.
            out.append((part[0][1], []))
        else:
            out.append((part[0][1], part[colon + 1:]))
    return out


def parse_fn_decl(toks, i):
    """Parse `fn name [<...>] (params) [-> ret] { body }` at i.
    Returns dict with end index (past body) or None."""
    if not is_kw(toks[i], "fn"):
        return None
    j = i + 1
    if j >= len(toks) or not is_id(toks[j]):
        return None
    name = toks[j][1]
    j += 1
    generics = []
    if j < len(toks) and is_op(toks[j], "<"):
        # Generic parameter list: match angle brackets.
        depth = 0
        start = j
        while j < len(toks):
            if is_op(toks[j], "<"):
                depth += 1
            elif is_op(toks[j], ">"):
                depth -= 1
                if depth == 0:
                    break
            j += 1
        if j >= len(toks):
            return None
        generics = toks[start + 1:j]
        j += 1
    if j >= len(toks) or not is_op(toks[j], "("):
        return None
    close = match_bracket(toks, j)
    if close == -1:
        return None
    params = parse_params(toks[j + 1:close])
    j = close + 1
    ret = []
    if j < len(toks) and is_op(toks[j], "->"):
        j += 1
        start = j
        depth = 0
        while j < len(toks):
            t = toks[j]
            if depth == 0 and (is_op(t, "{") or is_op(t, ";")):
                break
            if t[0] == K_OP and t[1] in OPENERS:
                depth += 1
            elif t[0] == K_OP and t[1] in CLOSERS:
                depth -= 1
            elif is_op(t, "<"):
                depth += 1
            elif is_op(t, ">"):
                depth -= 1
            j += 1
        ret = toks[start:j]
    if j < len(toks) and is_op(toks[j], "{"):
        close = match_bracket(toks, j)
        if close == -1:
            return None
        return {"name": name, "generics": generics,
                "params": params, "ret": ret,
                "body": toks[j + 1:close], "end": close + 1,
                "decl": toks[i:close + 1]}
    if j < len(toks) and is_op(toks[j], ";"):
        return {"name": name, "generics": generics,
                "params": params, "ret": ret, "body": None,
                "end": j + 1, "decl": toks[i:j + 1]}
    return None


def generic_params(toks):
    """Generic parameter tokens -> (type_params, const_params).
    Each entry: `T` or `const N: int`."""
    tparams, cparams = [], []
    if not toks:
        return tparams, cparams
    for part in split_top(toks, angles=True):
        if not part:
            continue
        if is_id(part[0], "const"):
            if len(part) < 2 or not is_id(part[1]):
                ct_error("const generic parameter needs a "
                         "name: `const N: int`", part[0])
            cparams.append(part[1][1])
        elif is_id(part[0]):
            tparams.append(part[0][1])
        else:
            ct_error("bad generic parameter", part[0])
    return tparams, cparams


FRAG_KINDS = ("expr", "ident", "block", "type", "literal")


def parse_pattern(toks, what):
    """Pattern tokens -> items: ("lit", tok) |
    ("frag", name, kind). Fragments are `?name: kind`."""
    items = []
    i = 0
    while i < len(toks):
        t = toks[i]
        if is_op(t, "?"):
            if i + 3 >= len(toks) + 1 or i + 3 > len(toks) - 1 \
                    or not is_id(toks[i + 1]) \
                    or not is_op(toks[i + 2], ":") \
                    or toks[i + 3][1] not in FRAG_KINDS:
                ct_error(f"{what}: fragment must be "
                         f"`?name: expr|ident|block|type|"
                         f"literal`", t)
            items.append(("frag", toks[i + 1][1],
                          toks[i + 3][1]))
            i += 4
        elif is_op(t, ","):
            items.append(("lit", t))
            i += 1
        else:
            items.append(("lit", t))
            i += 1
    return items


def template_locals(tmpl):
    """Names declared inside a template (hygiene set)."""
    names = []
    i = 0
    while i < len(tmpl):
        t = tmpl[i]
        if is_kw(t, "let"):
            j = i + 1
            if j < len(tmpl) and is_kw(tmpl[j], "mut"):
                j += 1
            if j < len(tmpl) and is_id(tmpl[j]):
                if tmpl[j][1] not in names:
                    names.append(tmpl[j][1])
        elif is_kw(t, "for"):
            if i + 1 < len(tmpl) and is_id(tmpl[i + 1]):
                if tmpl[i + 1][1] not in names:
                    names.append(tmpl[i + 1][1])
        elif is_kw(t, "fn"):
            # Lambda / nested fn parameters.
            j = i + 1
            if j < len(tmpl) and is_id(tmpl[j]):
                if tmpl[j][1] not in names:
                    names.append(tmpl[j][1])
                j += 1
            if j < len(tmpl) and is_op(tmpl[j], "("):
                close = match_bracket(tmpl, j)
                if close != -1:
                    for pname, _pt in parse_params(
                            tmpl[j + 1:close]):
                        if pname not in names:
                            names.append(pname)
        i += 1
    return names


def expand_template(state, tmpl, bindings, owner):
    """Substitute ?fragments and rename template locals
    (hygiene, #470). Fragment tokens are inserted verbatim
    (expr fragments parenthesised); template locals get a
    per-expansion unique name."""
    locals_ = template_locals(tmpl)
    renamed = {}
    for name in locals_:
        renamed[name] = state.fresh(f"hyg_{owner}_{name}")
    out = []
    i = 0
    while i < len(tmpl):
        t = tmpl[i]
        if is_op(t, "?") and i + 1 < len(tmpl) \
                and is_id(tmpl[i + 1]):
            name = tmpl[i + 1][1]
            if name not in bindings:
                ct_error(f"{owner}: template uses unbound "
                         f"fragment '?{name}'", t)
            frag_toks, frag_kind = bindings[name]
            if frag_kind == "expr":
                out.append(opt("("))
                out.extend(frag_toks)
                out.append(opt(")"))
            else:
                out.extend(frag_toks)
            i += 2
            continue
        if is_id(t) and t[1] in renamed:
            prev = tmpl[i - 1] if i else None
            nxt = tmpl[i + 1] if i + 1 < len(tmpl) else None
            is_field = prev is not None and is_op(prev, ".")
            is_label = nxt is not None and is_op(nxt, ":") \
                and prev is not None and prev[1] in ("{", ",")
            if not is_field and not is_label:
                out.append(idt(renamed[t[1]], t[2], t[3]))
                i += 1
                continue
        out.append(t)
        i += 1
    return out


def validate_ct_body(state, body, owner, allow_string_builtins):
    """A const/stage1/proc body may only call const fns,
    stage1 fns and compile-time builtins."""
    i = 0
    while i < len(body):
        t = body[i]
        if is_op(t, ".") and i + 2 < len(body) \
                and is_id(body[i + 1]) \
                and is_op(body[i + 2], "("):
            ct_error(f"{owner}: method calls are not "
                     f"available at compile time", t)
        if is_id(t) and i + 1 < len(body) \
                and is_op(body[i + 1], "("):
            prev = body[i - 1] if i else None
            if prev is not None and is_op(prev, "."):
                i += 1
                continue
            name = t[1]
            ok = name in state.const_fns \
                or name in state.stage_fns \
                or name == "len" \
                or (allow_string_builtins
                    and name in BUILTINS_CT)
            if not ok:
                ct_error(f"{owner}: '{name}' cannot run at "
                         f"compile time (only const fn, "
                         f"stage1 fn and compile-time "
                         f"builtins)", t)
        i += 1


def top_level_items(toks):
    """Yield (start, end) spans of top-level declarations.
    A span ends at a top-level ';' or at the closing brace
    of a top-level block (plus a following ';' if present)."""
    spans = []
    i = 0
    n = len(toks)
    while i < n:
        start = i
        depth = 0
        seen_block = False
        while i < n:
            t = toks[i]
            if t[0] == K_OP and t[1] in OPENERS:
                if t[1] == "{" and depth == 0:
                    seen_block = True
                depth += 1
            elif t[0] == K_OP and t[1] in CLOSERS:
                depth -= 1
                i += 1
                if seen_block and depth == 0:
                    # `else` continues an if declaration-ish
                    # span; top-level if does not occur, but
                    # struct/impl spans end here.
                    if i < n and is_op(toks[i], ";"):
                        i += 1
                    break
                continue
            elif depth == 0 and is_op(t, ";"):
                i += 1
                break
            i += 1
        spans.append((start, i))
    return spans


def parse_struct_decl(toks, i):
    """`struct Name [<...>] { body }` at i, or None."""
    if not is_kw(toks[i], "struct"):
        return None
    j = i + 1
    if j >= len(toks) or not is_id(toks[j]):
        return None
    name = toks[j][1]
    j += 1
    generics = []
    if j < len(toks) and is_op(toks[j], "<"):
        depth = 0
        start = j
        while j < len(toks):
            if is_op(toks[j], "<"):
                depth += 1
            elif is_op(toks[j], ">"):
                depth -= 1
                if depth == 0:
                    break
            j += 1
        if j >= len(toks):
            return None
        generics = toks[start + 1:j]
        j += 1
    if j >= len(toks) or not is_op(toks[j], "{"):
        return None
    close = match_bracket(toks, j)
    if close == -1:
        return None
    return {"name": name, "generics": generics,
            "body": toks[j + 1:close], "end": close + 1,
            "head": toks[i:j + 1]}


def parse_impl_decl(toks, i):
    """`impl [Trait for] Type { body }` at i, or None.
    Type may be a generic/primitive spelling; the struct
    name is the first identifier of the type."""
    if not is_kw(toks[i], "impl"):
        return None
    brace = find_top(toks, "{", i)
    if brace == -1:
        return None
    head = toks[i + 1:brace]
    trait = None
    type_toks = head
    for k, t in enumerate(head):
        if is_kw(t, "for"):
            trait = head[0][1] if head else None
            type_toks = head[k + 1:]
            break
    struct_name = None
    for t in type_toks:
        if is_id(t):
            struct_name = t[1]
            break
    close = match_bracket(toks, brace)
    if close == -1:
        return None
    methods = []
    body = toks[brace + 1:close]
    for start, _end in top_level_items(body):
        if is_kw(body[start], "fn") and start + 1 < len(body) \
                and is_id(body[start + 1]):
            methods.append(body[start + 1][1])
    return {"trait": trait, "struct": struct_name,
            "methods": methods, "end": close + 1}


def _prescan_derive(state, toks, start, end):
    """Register the struct name inside a @derive span."""
    for j in range(start + 2, end - 1):
        if is_kw(toks[j], "struct") \
                and is_id(toks[j + 1]):
            state.known_types.add(toks[j + 1][1])
            break


def _prescan_decls(state, toks, spans):
    """Pre-scan: known types, impls, fn table. Returns impls."""
    impls = []
    for start, end in spans:
        t = toks[start]
        if is_kw(t, "struct") or is_kw(t, "enum") \
                or is_kw(t, "trait") or is_kw(t, "type") \
                or is_kw(t, "newtype"):
            if start + 1 < end and is_id(toks[start + 1]):
                state.known_types.add(toks[start + 1][1])
        elif is_op(t, "@") and start + 1 < end \
                and is_id(toks[start + 1], "derive"):
            _prescan_derive(state, toks, start, end)
        elif is_kw(t, "impl"):
            impl = parse_impl_decl(toks, start)
            if impl:
                impls.append(impl)
        elif is_kw(t, "fn"):
            fn = parse_fn_decl(toks, start)
            if fn and fn["body"] is not None:
                state.fn_table.setdefault(fn["name"], []).append(
                    ([type_text(pt) for _n, pt in fn["params"]],
                     type_text(fn["ret"])))
    return impls


def extract_decls(state, toks):
    """Pass 1: register and remove new-form declarations,
    rewrite mixin inclusions in struct bodies, and build
    generated core declarations. Returns remaining tokens."""
    spans = top_level_items(toks)
    impls = _prescan_decls(state, toks, spans)
    remaining = []
    pending_consts = []
    for start, end in spans:
        seg = toks[start:end]
        handled = extract_one(state, seg, pending_consts,
                              remaining)
        if not handled:
            remaining.extend(seg)
    # Top-level consts, in declaration order with deferral
    # for forward references between consts.
    progress = True
    while pending_consts and progress:
        progress = False
        for item in list(pending_consts):
            name, type_toks, expr, decl_tok = item
            try:
                val = state.eval_tokens(expr)
            except ExpandError as e:
                if "undefined name" in str(e):
                    continue
                raise
            check_const_type(name, type_toks, val, decl_tok)
            state.consts[name] = val
            pending_consts.remove(item)
            progress = True
    if pending_consts:
        name = pending_consts[0][0]
        ct_error(f"const '{name}' could not be evaluated at "
                 f"compile time", pending_consts[0][3])
    # Validate compile-time bodies now that every const /
    # stage1 fn is registered (mutual recursion allowed).
    for name, fn in state.const_fns.items():
        validate_ct_body(state, fn["body"],
                         f"const fn '{name}'", False)
    for name, fn in state.stage_fns.items():
        validate_ct_body(state, fn["body"],
                         f"stage1 fn '{name}'", True)
    for name, proc in state.procs.items():
        validate_ct_body(state, proc["body"],
                         f"proc_macro '{name}'", True)
    generate_mixins(state, impls)
    generate_modules(state)
    return remaining


def check_const_type(name, type_toks, val, t):
    want = type_text(type_toks)
    got = value_kind(val)
    if want in PRIMITIVE_TYPES and want != got:
        ct_error(f"const '{name}' is declared {want} but "
                 f"its compile-time value is {got}", t)


def extract_one(state, seg, pending_consts, remaining):
    """Handle one top-level span. Returns True if consumed
    (extracted or rewritten into `remaining`)."""
    t = seg[0]
    if is_op(t, "@"):
        return expand_derive(state, seg, remaining)
    for kw, register in (("macro", register_macro),
                         ("proc_macro", register_proc),
                         ("syntax", register_syntax),
                         ("mixin", register_mixin)):
        if is_id(t, kw) and len(seg) > 1 and is_id(seg[1]):
            register(state, seg)
            return True
    if is_id(t, "module") and len(seg) > 1:
        if is_kw(seg[1], "type"):
            register_sig(state, seg)
        elif is_id(seg[1]):
            register_module(state, seg)
        else:
            return False
        return True
    if is_id(t, "const") and len(seg) > 1 and is_kw(seg[1], "fn"):
        fn = parse_fn_decl(seg, 1)
        if fn is None or fn["body"] is None:
            ct_error("const fn needs a body", t)
        state.claim_name(fn["name"], "const fn", t)
        state.const_fns[fn["name"]] = {
            "params": [n for n, _pt in fn["params"]],
            "body": fn["body"]}
        # Runtime version: the same declaration without
        # `const`, for non-constant call sites (#120).
        state.generated.extend(seg[1:])
        state.fn_table.setdefault(fn["name"], []).append(
            ([type_text(pt) for _n, pt in fn["params"]],
             type_text(fn["ret"])))
        state.changed = True
        return True
    if is_id(t, "stage1") and len(seg) > 1 \
            and is_kw(seg[1], "fn"):
        fn = parse_fn_decl(seg, 1)
        if fn is None or fn["body"] is None:
            ct_error("stage1 fn needs a body", t)
        state.claim_name(fn["name"], "stage1 fn", t)
        state.stage_fns[fn["name"]] = {
            "params": [n for n, _pt in fn["params"]],
            "body": fn["body"]}
        state.changed = True
        return True
    if is_id(t, "const") and len(seg) > 2 and is_id(seg[1]):
        # const NAME: type = expr;
        colon = find_top(seg, ":")
        eq = find_top(seg, "=")
        if colon == -1 or eq == -1 or eq < colon:
            ct_error("top-level const must be "
                     "`const NAME: type = expr;`", t)
        name = seg[1][1]
        if name in state.consts:
            ct_error(f"duplicate const '{name}'", t)
        expr = seg[eq + 1:]
        if expr and is_op(expr[-1], ";"):
            expr = expr[:-1]
        pending_consts.append((name, seg[colon + 1:eq],
                               expr, t))
        state.changed = True
        return True
    if is_kw(t, "struct"):
        sd = parse_struct_decl(seg, 0)
        if sd is not None:
            tparams, cparams = generic_params(sd["generics"])
            if cparams:
                state.claim_name(sd["name"],
                                 "const-generic struct", t)
                fields = parse_struct_fields(sd["body"],
                                             sd["name"])
                state.cg_structs[sd["name"]] = {
                    "tparams": tparams, "cparams": cparams,
                    "order": generic_order(sd["generics"]),
                    "fields": fields}
                state.known_types.add(sd["name"])
                state.changed = True
                return True
            rewrite_struct_mixins(state, sd, remaining)
            return True
    if is_kw(t, "fn"):
        fn = parse_fn_decl(seg, 0)
        if fn is not None and fn["generics"]:
            tparams, cparams = generic_params(fn["generics"])
            if cparams:
                if fn["body"] is None:
                    ct_error("const-generic fn needs a body", t)
                state.claim_name(fn["name"],
                                 "const-generic fn", t)
                state.cg_fns[fn["name"]] = {
                    "tparams": tparams, "cparams": cparams,
                    "order": generic_order(fn["generics"]),
                    "params": fn["params"], "ret": fn["ret"],
                    "body": fn["body"]}
                # The fn_table entry from the pre-scan would
                # mislead module conversion; drop it.
                if fn["name"] in state.fn_table:
                    del state.fn_table[fn["name"]]
                state.changed = True
                return True
    return False


def generic_order(toks):
    """[(kind, name)] in declaration order; kind is
    'type' or 'const'."""
    out = []
    if not toks:
        return out
    for part in split_top(toks, angles=True):
        if not part:
            continue
        if is_id(part[0], "const"):
            out.append(("const", part[1][1]))
        else:
            out.append(("type", part[0][1]))
    return out


def parse_struct_fields(body, owner):
    """Struct body -> [(field_name, type_toks)] for plain
    fields; embed/mixin items are returned separately by
    the caller when needed."""
    fields = []
    for item in split_fields(body):
        if is_id(item[0], "embed") or is_id(item[0], "mixin"):
            continue
        if is_kw(item[0], "invariant"):
            continue
        colon = find_top(item, ":")
        if colon > 0 and is_id(item[0]):
            fields.append((item[0][1], item[colon + 1:]))
    return fields


# ---------- @derive attribute ----------
#
# `@derive(Json, Eq, Debug, Cli)` above a struct expands to
# the struct plus generated functions (Name_default always;
# Json: Name_to_json/Name_from_json, Eq: Name_eq, Debug:
# Name_debug, Cli: Name_cli_help/Name_try_from_cli/
# Name_from_cli) calling the dv_* helpers in
# forge_lang/stdlib/derive_runtime.fg, imported once per
# file. Field types: int/float/str/bool, arrays of those, a
# named struct, or an array of named structs; a nested or
# array-element struct needs the same derive on itself.
# CLI flags cover every field: primitive flags keep the
# last value, array flags repeat and append in order, and
# struct / [struct] flags take a JSON object value decoded
# by the nested type's Name_from_json (so a Cli struct with
# struct fields needs Json on the nested type too).
# --help / -h in flag position is recognised (unless a field
# claims that spelling): Name_try_from_cli returns
# Err(Name_cli_help()) -- not 'unknown flag' -- so a caller
# can print the error text and exit 0; Name_from_cli fails
# with the help text. Name_cli_help lists the help flag.
# Mirrored in examples/selfhost_expand.fg (exp_derive_*).

DERIVE_NAMES = ("Json", "Eq", "Debug", "Cli")


def _dv_is_struct_name(t):
    return bool(t) and t[0].isupper() and all(
        c.isalnum() or c == "_" for c in t)


def _dv_type(t):
    """(kind, elem): kind prim/struct/arr_prim/arr_struct,
    or (None, None) when @derive does not support t."""
    if t in PRIMITIVE_TYPES:
        return "prim", t
    if _dv_is_struct_name(t):
        return "struct", t
    if len(t) >= 3 and t[0] == "[" and t[-1] == "]":
        elem = t[1:-1]
        if elem in PRIMITIVE_TYPES:
            return "arr_prim", elem
        if _dv_is_struct_name(elem):
            return "arr_struct", elem
    return None, None


def _dv_check_fn(t):
    return {"int": "dv_j_is_int", "float": "dv_j_is_num",
            "str": "dv_j_is_str"}.get(t, "dv_j_is_bool")


def _dv_conv(t, raw):
    if t == "int":
        return f"parse_int({raw})"
    if t == "float":
        return f"parse_float({raw})"
    if t == "str":
        return f"dv_j_unquote({raw})"
    return f'({raw} == "true")'


def _dv_value_expr(name, t, mode):
    kind, elem = _dv_type(t)
    if t == "int":
        return f"dv_itoa(v.{name})"
    if t == "float":
        return f"dv_ftoa(v.{name})"
    if t == "bool":
        return f"dv_bool(v.{name})"
    if t == "str":
        return f'"\\"" + dv_escape(v.{name}) + "\\""'
    if kind == "arr_prim":
        return f"dv_json_arr_{elem}(v.{name})"
    if mode == "debug":
        return f"{t}_debug(v.{name})"
    return f"{t}_to_json(v.{name})"


def _dv_short_flag(fields, idx):
    name = fields[idx][0]
    if not name:
        return ""
    for i, (other, ot) in enumerate(fields):
        if i != idx and ot in PRIMITIVE_TYPES and other \
                and other[0] == name[0]:
            return ""
    return "-" + name[0]


def _dv_err(struct_name, indent, msg_expr):
    return (f"{indent}return Result {{ ok: false, value: "
            f"{struct_name}_default(), error: {msg_expr} }};")


def _dv_default_text(struct_name, fields):
    lines = [f"fn {struct_name}_default() -> {struct_name} {{"]
    assigns = []
    for name, t in fields:
        kind, _elem = _dv_type(t)
        if kind in ("arr_prim", "arr_struct"):
            lines.append(f"    let mut dv_empty_{name}: {t} = [];")
            assigns.append(f"{name}: dv_empty_{name}")
        elif kind == "struct":
            assigns.append(f"{name}: {t}_default()")
        elif t == "int":
            assigns.append(f"{name}: 0")
        elif t == "float":
            assigns.append(f"{name}: 0.0")
        elif t == "str":
            assigns.append(f'{name}: ""')
        else:
            assigns.append(f"{name}: false")
    lines.append(f"    return {struct_name} "
                 f"{{ {', '.join(assigns)} }};")
    lines.append("}")
    return lines


def _dv_render_text(struct_name, fields, mode):
    """Name_to_json (mode json) or Name_debug (mode debug)."""
    fn = "to_json" if mode == "json" else "debug"
    head = "{" if mode == "json" else f"{struct_name} {{"
    tail = "}" if mode == "json" else " }"
    lines = [f"fn {struct_name}_{fn}(v: {struct_name}) -> str {{",
             f'    let mut out: str = "{head}";']
    for i, (name, t) in enumerate(fields):
        sep = "" if i == 0 else ", "
        if mode == "json":
            label = f'{sep}\\"{name}\\": '
        else:
            label = f"{' ' if i == 0 else sep}{name}: "
        kind, elem = _dv_type(t)
        if kind == "arr_struct":
            lines.append(f'    out = out + "{label}[";')
            lines.append("    let mut dv_i: int = 0;")
            lines.append(f"    while dv_i < len(v.{name}) {{")
            lines.append("        if dv_i > 0 {")
            lines.append('            out = out + ", ";')
            lines.append("        }")
            lines.append(f"        out = out + {elem}_{fn}"
                         f"(v.{name}[dv_i]);")
            lines.append("        dv_i = dv_i + 1;")
            lines.append("    }")
            lines.append('    out = out + "]";')
        else:
            expr = _dv_value_expr(name, t, mode)
            lines.append(f'    out = out + "{label}" + {expr};')
    lines.append(f'    return out + "{tail}";')
    lines.append("}")
    return lines


def _dv_eq_text(struct_name, fields):
    lines = [(f"fn {struct_name}_eq(a: {struct_name}, "
             f"b: {struct_name}) -> bool {{")]
    for name, t in fields:
        kind, elem = _dv_type(t)
        if kind == "arr_struct":
            lines.append(f"    if len(a.{name}) != len(b.{name}) {{")
            lines.append("        return false;")
            lines.append("    }")
            lines.append("    let mut dv_i: int = 0;")
            lines.append(f"    while dv_i < len(a.{name}) {{")
            lines.append(f"        if !{elem}_eq(a.{name}[dv_i], "
                         f"b.{name}[dv_i]) {{")
            lines.append("            return false;")
            lines.append("        }")
            lines.append("        dv_i = dv_i + 1;")
            lines.append("    }")
        elif kind == "arr_prim":
            lines.append(f"    if !dv_eq_arr_{elem}(a.{name}, "
                         f"b.{name}) {{")
            lines.append("        return false;")
            lines.append("    }")
        elif kind == "struct":
            lines.append(f"    if !{t}_eq(a.{name}, b.{name}) {{")
            lines.append("        return false;")
            lines.append("    }")
        else:
            lines.append(f"    if a.{name} != b.{name} {{")
            lines.append("        return false;")
            lines.append("    }")
    lines.append("    return true;")
    lines.append("}")
    return lines


def _dv_from_json_text(struct_name, fields):
    lines = [(f"fn {struct_name}_from_json(text: str) "
             f"-> Result<{struct_name}, str> {{"),
             "    if !dv_j_object_ok(text) {",
             _dv_err(struct_name, "        ",
                     f'"{struct_name}_from_json: '
                     f'expected JSON object"'),
             "    }",
             "    let dv_keys: [str] = dv_j_keys(text);",
             "    let mut dv_ki: int = 0;",
             "    while dv_ki < len(dv_keys) {",
             "        let dv_k: str = dv_keys[dv_ki];"]
    if fields:
        known = " && ".join(f'dv_k != "{n}"' for n, _t in fields)
    else:
        known = "true"
    lines += [f"        if {known} {{",
              _dv_err(struct_name, "            ",
                      f'"{struct_name}_from_json: unknown '
                      f'field \'" + dv_k + "\'"'),
              "        }",
              "        let mut dv_kj: int = 0;",
              "        while dv_kj < dv_ki {",
              "            if dv_keys[dv_kj] == dv_k {",
              _dv_err(struct_name, "                ",
                      f'"{struct_name}_from_json: duplicate '
                      f'field \'" + dv_k + "\'"'),
              "            }",
              "            dv_kj = dv_kj + 1;",
              "        }",
              "        dv_ki = dv_ki + 1;",
              "    }",
              (f"    let mut out: {struct_name} = "
              f"{struct_name}_default();")]
    for name, t in fields:
        kind, elem = _dv_type(t)
        raw = f"dv_raw_{name}"
        lines.append(f'    let {raw}: str = dv_j_field(text, '
                     f'"{name}");')
        lines.append(f'    if {raw} == "" {{')
        lines.append(_dv_err(
            struct_name, "        ",
            f'"{struct_name}_from_json: missing field '
            f'\'{name}\'"'))
        lines.append("    }")
        if kind == "prim":
            lines.append(f"    if !{_dv_check_fn(t)}({raw}) {{")
            lines.append(_dv_err(
                struct_name, "        ",
                f'"{struct_name}_from_json: field \'{name}\' '
                f'expected {t}"'))
            lines.append("    }")
            lines.append(f"    out.{name} = {_dv_conv(t, raw)};")
        elif kind in ("arr_prim", "arr_struct"):
            lines.append(f"    if !dv_j_is_array({raw}) {{")
            lines.append(_dv_err(
                struct_name, "        ",
                f'"{struct_name}_from_json: field \'{name}\' '
                f'expected {t}"'))
            lines.append("    }")
            lines.append(f"    let mut dv_f_{name}: {t} = [];")
            lines.append(f"    let dv_elems_{name}: [str] = "
                         f"dv_j_split_arr({raw});")
            lines.append(f"    let mut dv_ei_{name}: int = 0;")
            lines.append(f"    while dv_ei_{name} < "
                         f"len(dv_elems_{name}) {{")
            item = f"dv_elems_{name}[dv_ei_{name}]"
            if kind == "arr_prim":
                lines.append(f"        if !{_dv_check_fn(elem)}"
                             f"({item}) {{")
                lines.append(_dv_err(
                    struct_name, "            ",
                    f'"{struct_name}_from_json: field '
                    f'\'{name}\' expected {t}"'))
                lines.append("        }")
                lines.append(f"        push(dv_f_{name}, "
                             f"{_dv_conv(elem, item)});")
            else:
                lines.append(f"        let dv_r_{name}: "
                             f"Result<{elem}, str> = "
                             f"{elem}_from_json({item});")
                lines.append(f"        if !dv_r_{name}.ok {{")
                lines.append(_dv_err(
                    struct_name, "            ",
                    f'"{struct_name}_from_json: field '
                    f'\'{name}\': " + dv_r_{name}.error'))
                lines.append("        }")
                lines.append(f"        push(dv_f_{name}, "
                             f"dv_r_{name}.value);")
            lines.append(f"        dv_ei_{name} = dv_ei_{name} + 1;")
            lines.append("    }")
            lines.append(f"    out.{name} = dv_f_{name};")
        else:
            lines.append(f"    let dv_r_{name}: Result<{t}, str> "
                         f"= {t}_from_json({raw});")
            lines.append(f"    if !dv_r_{name}.ok {{")
            lines.append(_dv_err(
                struct_name, "        ",
                f'"{struct_name}_from_json: field \'{name}\': " '
                f"+ dv_r_{name}.error"))
            lines.append("    }")
            lines.append(f"    out.{name} = dv_r_{name}.value;")
    lines.append("    return Result { ok: true, value: out, "
                 'error: "" };')
    lines.append("}")
    return lines


def _dv_cli_text(struct_name, fields):
    help_lines = []
    for i, (name, t) in enumerate(fields):
        kind, elem = _dv_type(t)
        if kind == "prim":
            entry = f"--{name} <{t}>"
            sflag = _dv_short_flag(fields, i)
            if sflag:
                entry += f" ({sflag})"
        elif kind == "arr_prim":
            entry = f"--{name} <{elem}> (repeatable)"
        elif kind == "struct":
            entry = f"--{name} <{t} JSON>"
        else:
            entry = f"--{name} <{elem} JSON> (repeatable)"
        help_lines.append(entry)
    long_help = all(n != "help" for n, _t in fields)
    short_help = all(
        not (t in PRIMITIVE_TYPES
             and _dv_short_flag(fields, i) == "-h")
        for i, (_n, t) in enumerate(fields))
    if long_help and short_help:
        help_lines.append("--help / -h  show this help")
    elif long_help:
        help_lines.append("--help  show this help")
    elif short_help:
        help_lines.append("-h  show this help")
    help_text = "\\n".join(help_lines)
    lines = [f"fn {struct_name}_cli_help() -> str {{",
             f'    return "{help_text}";',
             "}",
             (f"fn {struct_name}_try_from_cli(argv: [str]) "
             f"-> Result<{struct_name}, str> {{"),
             (f"    let mut out: {struct_name} = "
             f"{struct_name}_default();"),
             "    let mut dv_i: int = 0;",
             "    while dv_i < len(argv) {"]
    help_cond = []
    if long_help:
        help_cond.append('argv[dv_i] == "--help"')
    if short_help:
        help_cond.append('argv[dv_i] == "-h"')
    first = True
    if help_cond:
        lines.append(
            f"        if {' || '.join(help_cond)} {{")
        lines.append(_dv_err(
            struct_name, "            ",
            f"{struct_name}_cli_help()"))
        lines.append("        }")
        first = False
    for i, (name, t) in enumerate(fields):
        kind, elem = _dv_type(t)
        kw = "if" if first else "else if"
        first = False
        cond = f'argv[dv_i] == "--{name}"'
        if kind == "prim":
            sflag = _dv_short_flag(fields, i)
            if sflag:
                cond += f' || argv[dv_i] == "{sflag}"'
        lines.append(f"        {kw} {cond} {{")
        lines.append("            if dv_i + 1 >= len(argv) {")
        lines.append(_dv_err(
            struct_name, "                ",
            f'"{struct_name}_from_cli: missing value for \'" '
            f'+ argv[dv_i] + "\'"'))
        lines.append("            }")
        if kind in ("prim", "arr_prim"):
            vt = t if kind == "prim" else elem
            if vt != "str":
                lines.append(f"            if !{_dv_check_fn(vt)}"
                             f"(argv[dv_i + 1]) {{")
                lines.append(_dv_err(
                    struct_name, "                ",
                    f'"{struct_name}_from_cli: field \'{name}\' '
                    f'expected {t}"'))
                lines.append("            }")
            conv = "argv[dv_i + 1]" if vt == "str" else _dv_conv(
                vt, "argv[dv_i + 1]")
            if kind == "prim":
                lines.append(f"            out.{name} = {conv};")
            else:
                lines.append(f"            push(out.{name}, {conv});")
        else:
            lines.append(f"            let dv_r_{name}: "
                         f"Result<{elem}, str> = "
                         f"{elem}_from_json(argv[dv_i + 1]);")
            lines.append(f"            if !dv_r_{name}.ok {{")
            lines.append(_dv_err(
                struct_name, "                ",
                f'"{struct_name}_from_cli: field \'{name}\': " '
                f"+ dv_r_{name}.error"))
            lines.append("            }")
            if kind == "struct":
                lines.append(f"            out.{name} = "
                             f"dv_r_{name}.value;")
            else:
                lines.append(f"            push(out.{name}, "
                             f"dv_r_{name}.value);")
        lines.append("        }")
    if first:
        lines.append("        if true {")
    else:
        lines[-1] += " else {"
    lines.append(_dv_err(
        struct_name, "            ",
        f'"{struct_name}_from_cli: unknown flag \'" '
        f'+ argv[dv_i] + "\'"'))
    lines += ["        }",
              "        dv_i = dv_i + 2;",
              "    }",
              ("    return Result { ok: true, value: out, "
              'error: "" };'),
              "}",
              (f"fn {struct_name}_from_cli(argv: [str]) "
              f"-> {struct_name} {{"),
              (f"    let dv_r: Result<{struct_name}, str> = "
              f"{struct_name}_try_from_cli(argv);"),
              "    if !dv_r.ok {",
              "        fail(dv_r.error);",
              "    }",
              "    return dv_r.value;",
              "}"]
    return lines

def derive_generated_text(struct_name, fields, names):
    lines = _dv_default_text(struct_name, fields)
    if "Json" in names:
        lines += _dv_render_text(struct_name, fields, "json")
        lines += _dv_from_json_text(struct_name, fields)
    if "Eq" in names:
        lines += _dv_eq_text(struct_name, fields)
    if "Debug" in names:
        lines += _dv_render_text(struct_name, fields, "debug")
    if "Cli" in names:
        lines += _dv_cli_text(struct_name, fields)
    return "\n".join(lines) + "\n"


def expand_derive(state, seg, remaining):
    """`@derive(Json, Eq, Debug, Cli) struct Name { ... }`:
    keep the struct, append the generated functions."""
    at = seg[0]
    if len(seg) < 2 or not is_id(seg[1]):
        ct_error("expected an attribute name after '@' "
                 "(only @derive(...) is supported)", at)
    if seg[1][1] != "derive":
        ct_error(f"unknown attribute '@{seg[1][1]}' "
                 f"(only @derive(...) is supported)", seg[1])
    if len(seg) < 3 or not is_op(seg[2], "("):
        ct_error("@derive needs a parenthesised list, e.g. "
                 "@derive(Json, Eq, Debug, Cli)", at)
    close = match_bracket(seg, 2)
    if close == -1:
        ct_error("@derive(...) list is not closed", at)
    names = []
    for part in split_top(seg[3:close]):
        if not part:
            continue
        if len(part) != 1 or not is_id(part[0]):
            ct_error("@derive entries must be plain names "
                     "(Json, Eq, Debug, Cli)", part[0])
        name = part[0][1]
        if name not in DERIVE_NAMES:
            ct_error(f"unknown derive '{name}' (supported: "
                     f"Json, Eq, Debug, Cli)", part[0])
        if name in names:
            ct_error(f"duplicate derive '{name}'", part[0])
        names.append(name)
    if not names:
        ct_error("@derive needs at least one of Json, Eq, "
                 "Debug, Cli", at)
    rest = seg[close + 1:]
    sd = parse_struct_decl(rest, 0) if rest else None
    if sd is None:
        ct_error("@derive(...) must be followed by a struct "
                 "declaration", at)
    if sd["generics"]:
        ct_error(f"@derive does not support generic struct "
                 f"'{sd['name']}' yet", at)
    for item in split_fields(sd["body"]):
        if not item:
            continue
        if is_id(item[0], "embed") or is_id(item[0], "mixin") \
                or is_kw(item[0], "invariant"):
            ct_error(f"@derive struct '{sd['name']}' may not "
                     f"contain embed/mixin/invariant items yet",
                     item[0])
        colon = find_top(item, ":")
        if colon <= 0 or not is_id(item[0]):
            ct_error(f"@derive struct '{sd['name']}' contains "
                     f"an item that is not a plain field",
                     item[0])
    fields = [(name, type_text(tt).replace(" ", ""))
              for name, tt in parse_struct_fields(
                  sd["body"], sd["name"])]
    for name, t in fields:
        if _dv_type(t)[0] is None:
            ct_error(f"@derive field '{name}' of struct "
                     f"'{sd['name']}' has unsupported type "
                     f"'{t}' (supported: int/float/str/bool, "
                     f"arrays of those, a named struct, or an "
                     f"array of named structs)", at)
    if not state.derive_imported:
        remaining.extend(state.lex_code(
            'import "derive_runtime.fg";'))
        state.derive_imported = True
    remaining.extend(rest)
    remaining.extend(state.lex_code(
        derive_generated_text(sd["name"], fields, names)))
    state.known_types.add(sd["name"])
    state.changed = True
    return True


def decl_body(seg, what):
    """`head { body }` -> (name, body_toks)."""
    brace = find_top(seg, "{")
    if brace == -1:
        ct_error(f"{what} needs a '{{ ... }}' body", seg[0])
    close = match_bracket(seg, brace)
    if close == -1:
        ct_error(f"{what} body is not closed", seg[0])
    return seg[1][1], seg[brace + 1:close]


def register_macro(state, seg):
    name = seg[1][1]
    state.claim_name(name, "macro", seg[0])
    arms = []
    if len(seg) > 2 and is_op(seg[2], "("):
        # macro name(?a: expr, ...) => expr;  |
        # macro name(?a: ident) { stmts }
        close = match_bracket(seg, 2)
        pat = parse_pattern(seg[3:close], f"macro '{name}'")
        rest = seg[close + 1:]
        if rest and is_op(rest[0], "=>"):
            tmpl = rest[1:]
            if tmpl and is_op(tmpl[-1], ";"):
                tmpl = tmpl[:-1]
            arms.append({"pat": pat, "tmpl": tmpl,
                         "block": False})
        elif rest and is_op(rest[0], "{"):
            bclose = match_bracket(rest, 0)
            arms.append({"pat": pat,
                         "tmpl": rest[1:bclose],
                         "block": True})
        else:
            ct_error(f"macro '{name}' needs '=> template;' "
                     f"or a '{{ ... }}' body", seg[0])
    elif len(seg) > 2 and is_op(seg[2], "{"):
        # macro name { (pat) => template; ... }
        _n, body = decl_body(seg, f"macro '{name}'")
        i = 0
        while i < len(body):
            if is_op(body[i], ";"):
                i += 1
                continue
            if not is_op(body[i], "("):
                ct_error(f"macro '{name}': each arm is "
                         f"`(pattern) => template;`", body[i])
            close = match_bracket(body, i)
            pat = parse_pattern(body[i + 1:close],
                                f"macro '{name}'")
            j = close + 1
            if j >= len(body) or not is_op(body[j], "=>"):
                ct_error(f"macro '{name}': arm needs '=>'",
                         body[i])
            j += 1
            if j < len(body) and is_op(body[j], "{"):
                bclose = match_bracket(body, j)
                arms.append({"pat": pat,
                             "tmpl": body[j + 1:bclose],
                             "block": True})
                j = bclose + 1
                if j < len(body) and is_op(body[j], ";"):
                    j += 1
            else:
                start = j
                depth = 0
                while j < len(body):
                    t = body[j]
                    if t[0] == K_OP and t[1] in OPENERS:
                        depth += 1
                    elif t[0] == K_OP and t[1] in CLOSERS:
                        depth -= 1
                    elif depth == 0 and is_op(t, ";"):
                        break
                    j += 1
                arms.append({"pat": pat,
                             "tmpl": body[start:j],
                             "block": False})
                j += 1
            i = j
    else:
        ct_error(f"macro '{name}' needs arms or parameters",
                 seg[0])
    if not arms:
        ct_error(f"macro '{name}' has no arms", seg[0])
    for arm in arms:
        bound = [it[1] for it in arm["pat"] if it[0] == "frag"]
        if len(bound) != len(set(bound)):
            ct_error(f"macro '{name}': duplicate fragment "
                     f"name in one arm", seg[0])
    state.macros[name] = {"arms": arms}
    state.changed = True


def register_proc(state, seg):
    name = seg[1][1]
    state.claim_name(name, "proc_macro", seg[0])
    if len(seg) < 3 or not is_op(seg[2], "("):
        ct_error(f"proc_macro '{name}' needs parameters",
                 seg[0])
    close = match_bracket(seg, 2)
    params = []
    for pname, ptype in parse_params(seg[3:close]):
        kind = type_text(ptype)
        if kind not in ("int", "str", "ident", "tokens",
                        "expr"):
            ct_error(f"proc_macro '{name}': parameter "
                     f"'{pname}' kind must be int, str, "
                     f"ident, tokens or expr", seg[0])
        params.append((pname, kind))
    rest = seg[close + 1:]
    if len(rest) < 3 or not is_op(rest[0], "->") \
            or not is_id(rest[1], "tokens"):
        ct_error(f"proc_macro '{name}' must return "
                 f"`-> tokens`", seg[0])
    brace = find_top(seg, "{")
    bclose = match_bracket(seg, brace)
    state.procs[name] = {"params": params,
                         "body": seg[brace + 1:bclose]}
    state.changed = True


def register_syntax(state, seg):
    name = seg[1][1]
    state.claim_name(name, "syntax", seg[0])
    _n, body = decl_body(seg, f"syntax '{name}'")
    arrow = find_top(body, "=>")
    if arrow == -1:
        ct_error(f"syntax '{name}' needs "
                 f"`pattern => template`", seg[0])
    pat = parse_pattern(body[:arrow], f"syntax '{name}'")
    if not pat or pat[0][0] != "lit" \
            or not is_id(pat[0][1], name):
        ct_error(f"syntax '{name}': pattern must start "
                 f"with the new keyword '{name}'", seg[0])
    state.syntaxes[name] = {"pat": pat,
                            "tmpl": body[arrow + 1:]}
    state.changed = True


def register_mixin(state, seg):
    name = seg[1][1]
    state.claim_name(name, "mixin", seg[0])
    _n, body = decl_body(seg, f"mixin '{name}'")
    fields = []
    method_toks = []
    method_names = []
    defaults = []
    for start, end in top_level_items(body):
        item = body[start:end]
        if is_id(item[0], "mixin"):
            ct_error(f"mixin '{name}': a mixin cannot "
                     f"include another mixin in v1", item[0])
        if is_kw(item[0], "fn"):
            fn = parse_fn_decl(item, 0)
            if fn is None:
                ct_error(f"mixin '{name}': bad method "
                         f"declaration", item[0])
            method_toks.extend(item)
            method_names.append(fn["name"])
            if fn["body"] is not None:
                defaults.append(fn["name"])
        else:
            for fname, ftype in parse_struct_fields(item,
                                                    name):
                fields.append((fname, ftype))
    if len(method_names) != len(set(method_names)):
        ct_error(f"mixin '{name}': duplicate method", seg[0])
    state.mixins[name] = {"fields": fields,
                          "method_toks": method_toks,
                          "method_names": method_names,
                          "defaults": defaults}
    state.known_types.add(name)
    state.changed = True


def register_module(state, seg):
    name = seg[1][1]
    state.claim_name(name, "module", seg[0])
    _n, body = decl_body(seg, f"module '{name}'")
    fns = []
    consts = {}
    for start, end in top_level_items(body):
        item = body[start:end]
        if is_kw(item[0], "fn"):
            fn = parse_fn_decl(item, 0)
            if fn is None or fn["body"] is None:
                ct_error(f"module '{name}': bad function",
                         item[0])
            if not fn["ret"]:
                ct_error(f"module '{name}': function "
                         f"'{fn['name']}' needs a return "
                         f"type in v1", item[0])
            if any(f["name"] == fn["name"] for f in fns):
                ct_error(f"module '{name}': duplicate "
                         f"function '{fn['name']}'", item[0])
            fns.append(fn)
        elif is_id(item[0], "const") and len(item) > 2:
            colon = find_top(item, ":")
            eq = find_top(item, "=")
            if colon == -1 or eq == -1:
                ct_error(f"module '{name}': const must be "
                         f"`const NAME: type = expr;`",
                         item[0])
            expr = item[eq + 1:]
            if expr and is_op(expr[-1], ";"):
                expr = expr[:-1]
            consts[item[1][1]] = {
                "type": item[colon + 1:eq], "expr": expr,
                "value": None}
        else:
            ct_error(f"module '{name}': only fn and const "
                     f"items in v1", item[0])
    state.modules[name] = {"fns": fns, "consts": consts}
    state.known_types.add(name + "Module")
    state.changed = True


def register_sig(state, seg):
    # module type Name { fn f(int) -> int; const C: int; }
    if len(seg) < 3 or not is_id(seg[2]):
        ct_error("module type needs a name", seg[0])
    name = seg[2][1]
    state.claim_name(name, "module type", seg[0])
    brace = find_top(seg, "{")
    if brace == -1:
        ct_error(f"module type '{name}' needs a body",
                 seg[0])
    close = match_bracket(seg, brace)
    body = seg[brace + 1:close]
    members = []
    for start, end in top_level_items(body):
        item = body[start:end]
        if is_kw(item[0], "fn"):
            fn = parse_fn_decl(item, 0)
            if fn is None or fn["body"] is not None:
                ct_error(f"module type '{name}': members "
                         f"are signatures ending in ';'",
                         item[0])
            # Params may be unnamed types: `fn f(int, str)`.
            ptypes = []
            pnames = []
            for pname, ptype in fn["params"]:
                if ptype:
                    pnames.append(pname)
                    ptypes.append(ptype)
                else:
                    pnames.append(f"__exp_arg{len(pnames)}")
                    ptypes.append([idt(pname)])
            if not fn["ret"]:
                ct_error(f"module type '{name}': member "
                         f"'{fn['name']}' needs a return "
                         f"type in v1", item[0])
            members.append({"kind": "fn", "name": fn["name"],
                            "pnames": pnames,
                            "ptypes": ptypes,
                            "ret": fn["ret"]})
        elif is_id(item[0], "const") and len(item) > 2:
            colon = find_top(item, ":")
            if colon == -1:
                ct_error(f"module type '{name}': const "
                         f"member needs a type", item[0])
            ctype = item[colon + 1:]
            if ctype and is_op(ctype[-1], ";"):
                ctype = ctype[:-1]
            members.append({"kind": "const",
                            "name": item[1][1],
                            "type": ctype})
        else:
            ct_error(f"module type '{name}': only fn and "
                     f"const members in v1", item[0])
    names = [m["name"] for m in members]
    if len(names) != len(set(names)):
        ct_error(f"module type '{name}': duplicate member",
                 seg[0])
    state.sigs[name] = {"members": members}
    state.known_types.add(name)
    state.changed = True


def rewrite_struct_mixins(state, sd, remaining):
    """Struct decl: replace `mixin M;` items with
    `embed MFields;` (or nothing), record fields/mixins,
    and keep the decl in the remaining tokens."""
    body = sd["body"]
    items = split_fields(body)
    # split_fields only splits before `name:`; mixin/embed
    # items end with ';' before a field or at the end, and
    # are kept whole by that rule only sometimes. Re-split
    # manually on top-level ';' first.
    items = []
    cur = []
    depth = 0
    for t in body:
        if t[0] == K_OP and t[1] in OPENERS:
            depth += 1
        elif t[0] == K_OP and t[1] in CLOSERS:
            depth -= 1
        if depth == 0 and is_op(t, ";"):
            if cur:
                items.append(cur)
            cur = []
            continue
        cur.append(t)
    if cur:
        items.append(cur)
    # Comma-separated fields inside one ';' item.
    flat = []
    for item in items:
        flat.extend(split_fields(item))
    mixins = []
    fields = []          # (name, mixin|None)
    new_body = []
    for item in flat:
        if is_id(item[0], "mixin"):
            if len(item) != 2 or not is_id(item[1]):
                ct_error("mixin inclusion is `mixin Name;`",
                         item[0])
            mname = item[1][1]
            if mname not in state.mixins:
                ct_error(f"struct '{sd['name']}' includes "
                         f"unknown mixin '{mname}'", item[0])
            if mname in mixins:
                ct_error(f"struct '{sd['name']}' includes "
                         f"mixin '{mname}' twice", item[0])
            mixins.append(mname)
            state.changed = True
            if state.mixins[mname]["fields"]:
                new_body.extend([idt("embed"),
                                 idt(mname + "Fields"),
                                 opt(";")])
            continue
        if is_id(item[0], "embed"):
            new_body.extend(item)
            new_body.append(opt(";"))
            continue
        colon = find_top(item, ":")
        if colon > 0 and is_id(item[0]):
            fields.append((item[0][1], None))
            new_body.extend(item)
            new_body.append(opt(";"))
            continue
        # Invariant clauses and anything else: verbatim.
        new_body.extend(item)
        new_body.append(opt(";"))
    if mixins and sd["generics"]:
        ct_error(f"struct '{sd['name']}': a generic struct "
                 f"cannot include a mixin in v1",
                 sd["head"][0])
    own = [f for f, _m in fields]
    for mname in mixins:
        for fname, _ft in state.mixins[mname]["fields"]:
            if fname in own:
                ct_error(f"struct '{sd['name']}': field "
                         f"'{fname}' collides with mixin "
                         f"'{mname}' field", sd["head"][0])
            if any(f == fname for f, _m in fields):
                ct_error(f"struct '{sd['name']}': mixin "
                         f"field '{fname}' is provided by "
                         f"more than one mixin (ambiguity "
                         f"is an error)", sd["head"][0])
            fields.append((fname, mname))
    state.struct_fields[sd["name"]] = fields
    state.struct_mixins[sd["name"]] = mixins
    remaining.extend(sd["head"])
    remaining.extend(new_body)
    remaining.append(opt("}"))


def generate_mixins(state, impls):
    for name, mixin in state.mixins.items():
        if mixin["fields"]:
            gen = [kwt("struct"), idt(name + "Fields"),
                   opt("{")]
            for fname, ftype in mixin["fields"]:
                gen.append(idt(fname))
                gen.append(opt(":"))
                gen.extend(ftype)
                gen.append(opt(";"))
            gen.append(opt("}"))
            state.generated.extend(gen)
        gen = [kwt("trait"), idt(name), opt("{")]
        gen.extend(mixin["method_toks"])
        gen.append(opt("}"))
        state.generated.extend(gen)
    for struct_name, mixins in state.struct_mixins.items():
        # Ambiguity: two mixins defaulting one method, no
        # override in a user impl and no inherent method.
        inherent = set()
        for impl in impls:
            if impl["struct"] == struct_name \
                    and impl["trait"] is None:
                inherent.update(impl["methods"])
        seen = {}
        for mname in mixins:
            for method in state.mixins[mname]["defaults"]:
                overridden = method in inherent or any(
                    impl["struct"] == struct_name
                    and impl["trait"] in mixins
                    and method in impl["methods"]
                    for impl in impls)
                if method in seen and seen[method] != mname \
                        and not overridden:
                    ct_error(
                        f"struct '{struct_name}': mixins "
                        f"'{seen[method]}' and '{mname}' "
                        f"both provide method '{method}' "
                        f"with no override (ambiguity is "
                        f"an error; define '{method}' in an "
                        f"impl to resolve it)")
                seen.setdefault(method, mname)
        for mname in mixins:
            has_impl = any(
                impl["struct"] == struct_name
                and impl["trait"] == mname for impl in impls)
            if not has_impl:
                state.generated.extend(
                    [kwt("impl"), idt(mname), kwt("for"),
                     idt(struct_name), opt("{"), opt("}")])


def fn_type_toks(params, ret):
    """fn(P, ...) -> R type tokens from param/ret tokens."""
    out = [kwt("fn"), opt("(")]
    for i, (_n, ptype) in enumerate(params):
        if i:
            out.append(opt(","))
        out.extend(ptype)
    out.append(opt(")"))
    out.append(opt("->"))
    out.extend(ret if ret else [idt("int")])
    return out


def wrapper_method(struct_name, mname, pnames, ptypes, ret):
    """impl wrapper so `value.member(args)` calls the fn
    field `member` (core has no fn-field call syntax)."""
    out = [kwt("fn"), idt(mname), opt("("),
           idt("self"), opt(":"), idt(struct_name)]
    for pname, ptype in zip(pnames, ptypes):
        out.append(opt(","))
        out.append(idt(pname))
        out.append(opt(":"))
        out.extend(ptype)
    out.append(opt(")"))
    if ret:
        out.append(opt("->"))
        out.extend(ret)
    out.append(opt("{"))
    out.extend([kwt("let"), idt("__exp_f"), opt("="),
                idt("self"), opt("."), idt(mname), opt(";")])
    call = [idt("__exp_f"), opt("(")]
    for i, pname in enumerate(pnames):
        if i:
            call.append(opt(","))
        call.append(idt(pname))
    call.append(opt(")"))
    if ret:
        out.append(kwt("return"))
        out.extend(call)
        out.append(opt(";"))
    else:
        out.extend(call)
        out.append(opt(";"))
    out.append(opt("}"))
    return out


def generate_modules(state):
    # Signature structs + wrappers.
    for name, sig in state.sigs.items():
        gen = [kwt("struct"), idt(name), opt("{")]
        for m in sig["members"]:
            gen.append(idt(m["name"]))
            gen.append(opt(":"))
            if m["kind"] == "fn":
                gen.extend(fn_type_toks(
                    list(zip(m["pnames"], m["ptypes"])),
                    m["ret"]))
            else:
                gen.extend(m["type"])
            gen.append(opt(";"))
        gen.append(opt("}"))
        gen.extend([kwt("impl"), idt(name), opt("{")])
        for m in sig["members"]:
            if m["kind"] == "fn":
                gen.extend(wrapper_method(
                    name, m["name"], m["pnames"],
                    m["ptypes"], m["ret"]))
        gen.append(opt("}"))
        state.generated.extend(gen)
    # Modules: renamed fns, value struct, constructor.
    for name, module in state.modules.items():
        for cname, const in module["consts"].items():
            const["value"] = state.eval_tokens(const["expr"])
            check_const_type(f"{name}.{cname}",
                             const["type"], const["value"],
                             None)
        sibling_fns = [f["name"] for f in module["fns"]]
        for fn in module["fns"]:
            body = []
            i = 0
            src = fn["body"]
            while i < len(src):
                t = src[i]
                prev = src[i - 1] if i else None
                if is_id(t) and not (prev and is_op(prev, ".")):
                    if t[1] in sibling_fns and i + 1 < len(src) \
                            and is_op(src[i + 1], "("):
                        body.append(idt(f"{name}__{t[1]}",
                                        t[2], t[3]))
                        i += 1
                        continue
                    if t[1] in module["consts"]:
                        body.extend(value_to_tokens(
                            module["consts"][t[1]]["value"]))
                        i += 1
                        continue
                body.append(t)
                i += 1
            gen = [kwt("fn"), idt(f"{name}__{fn['name']}"),
                   opt("(")]
            for k, (pname, ptype) in enumerate(fn["params"]):
                if k:
                    gen.append(opt(","))
                gen.append(idt(pname))
                if ptype:
                    gen.append(opt(":"))
                    gen.extend(ptype)
            gen.append(opt(")"))
            if fn["ret"]:
                gen.append(opt("->"))
                gen.extend(fn["ret"])
            gen.append(opt("{"))
            gen.extend(body)
            gen.append(opt("}"))
            state.generated.extend(gen)
        struct_name = name + "Module"
        gen = [kwt("struct"), idt(struct_name), opt("{")]
        for fn in module["fns"]:
            gen.append(idt(fn["name"]))
            gen.append(opt(":"))
            gen.extend(fn_type_toks(fn["params"], fn["ret"]))
            gen.append(opt(";"))
        for cname, const in module["consts"].items():
            gen.append(idt(cname))
            gen.append(opt(":"))
            gen.extend(const["type"])
            gen.append(opt(";"))
        gen.append(opt("}"))
        gen.extend([kwt("impl"), idt(struct_name), opt("{")])
        for fn in module["fns"]:
            gen.extend(wrapper_method(
                struct_name, fn["name"],
                [n for n, _p in fn["params"]],
                [p for _n, p in fn["params"]], fn["ret"]))
        gen.append(opt("}"))
        gen.extend([kwt("fn"), idt(f"__exp_module_{name}"),
                    opt("("), opt(")"), opt("->"),
                    idt(struct_name), opt("{"),
                    kwt("return"), idt(struct_name), opt("{")])
        first = True
        for fn in module["fns"]:
            if not first:
                gen.append(opt(","))
            first = False
            gen.append(idt(fn["name"]))
            gen.append(opt(":"))
            gen.append(idt(f"{name}__{fn['name']}"))
        for cname, const in module["consts"].items():
            if not first:
                gen.append(opt(","))
            first = False
            gen.append(idt(cname))
            gen.append(opt(":"))
            gen.extend(value_to_tokens(const["value"]))
        gen.extend([opt("}"), opt(";"), opt("}")])
        state.generated.extend(gen)


def match_pattern_items(items, toks, pos, what,
                        exact_end=None):
    """Match pattern items against toks[pos:]. Returns
    (end_pos, bindings) or None. Expr/type fragments use
    shortest-first backtracking; block fragments bind the
    inside of a balanced { ... }."""
    if not items:
        if exact_end is not None and pos != exact_end:
            return None
        return pos, {}
    item = items[0]
    if item[0] == "lit":
        if pos < len(toks) and toks[pos][0] == item[1][0] \
                and toks[pos][1] == item[1][1]:
            return match_pattern_items(items[1:], toks,
                                       pos + 1, what,
                                       exact_end)
        return None
    _tag, name, kind = item
    if kind == "ident":
        if pos < len(toks) and is_id(toks[pos]):
            rest = match_pattern_items(items[1:], toks,
                                       pos + 1, what,
                                       exact_end)
            if rest is not None:
                end, bindings = rest
                bindings[name] = ([toks[pos]], kind)
                return end, bindings
        return None
    if kind == "literal":
        end = pos
        if end < len(toks) and is_op(toks[end], "-"):
            end += 1
        if end < len(toks) and (toks[end][0] in
                                (K_INT, K_FLOAT, K_STR)
                                or is_kw(toks[end], "true")
                                or is_kw(toks[end], "false")):
            rest = match_pattern_items(items[1:], toks,
                                       end + 1, what,
                                       exact_end)
            if rest is not None:
                rend, bindings = rest
                bindings[name] = (toks[pos:end + 1], kind)
                return rend, bindings
        return None
    if kind == "block":
        if pos < len(toks) and is_op(toks[pos], "{"):
            close = match_bracket(toks, pos)
            if close != -1:
                rest = match_pattern_items(items[1:], toks,
                                           close + 1, what,
                                           exact_end)
                if rest is not None:
                    end, bindings = rest
                    bindings[name] = (toks[pos + 1:close],
                                      kind)
                    return end, bindings
        return None
    # expr / type fragment: shortest balanced capture that
    # lets the rest of the pattern match. Never crosses a
    # top-level ';' or an unmatched closer.
    depth = 0
    end = pos
    while end < len(toks):
        t = toks[end]
        if depth == 0 and end > pos:
            rest = match_pattern_items(items[1:], toks, end,
                                       what, exact_end)
            if rest is not None:
                rend, bindings = rest
                bindings[name] = (toks[pos:end], kind)
                return rend, bindings
        if t[0] == K_OP and t[1] in OPENERS:
            depth += 1
        elif t[0] == K_OP and t[1] in CLOSERS:
            if depth == 0:
                break
            depth -= 1
        elif depth == 0 and is_op(t, ";") and kind == "expr":
            break
        end += 1
    if end > pos and depth == 0:
        rest = match_pattern_items(items[1:], toks, end,
                                   what, exact_end)
        if rest is not None:
            rend, bindings = rest
            bindings[name] = (toks[pos:end], kind)
            return rend, bindings
    return None


class Rewriter:
    def __init__(self, state, toks):
        self.state = state
        self.toks = toks
        self.i = 0
        self.depth = 0
        self.scopes = []   # {depth, vars, modules, ret, quotes}
        self.expansions = 0

    def prev(self):
        return self.toks[self.i - 1] if self.i > 0 else None

    def at(self, k):
        j = self.i + k
        return self.toks[j] if j < len(self.toks) else \
            tok(K_OP, "")

    def stmt_position(self):
        p = self.prev()
        return p is None or p[1] in (";", "{", "}", "else")

    def scope(self):
        if not self.scopes:
            self.scopes.append({"depth": 0, "vars": {},
                                "modules": {}, "ret": "",
                                "quotes": {}})
        return self.scopes[-1]

    def lookup_var(self, name):
        for sc in reversed(self.scopes):
            if name in sc["vars"]:
                return sc["vars"][name]
        return None

    def lookup_module_var(self, name):
        for sc in reversed(self.scopes):
            if name in sc["modules"]:
                return sc["modules"][name]
            vtype = sc["vars"].get(name)
            if vtype and vtype.endswith("Module"):
                mod = vtype[:-6]
                if mod in self.state.modules:
                    return mod
        return None

    def lookup_quote(self, name):
        for sc in reversed(self.scopes):
            if name in sc["quotes"]:
                return sc["quotes"][name]
        return None

    def splice_tokens(self, start, end, new_toks):
        self.toks[start:end] = new_toks
        self.state.changed = True
        self.expansions += 1
        if self.expansions > EXPAND_CAP:
            ct_error("expansion limit exceeded (recursive "
                     "macro/syntax/splice?)")

    def run(self):
        while self.i < len(self.toks):
            if self.try_transform():
                continue
            t = self.toks[self.i]
            if is_op(t, "{"):
                self.depth += 1
            elif is_op(t, "}"):
                self.depth -= 1
                while len(self.scopes) > 1 and \
                        self.scopes[-1]["depth"] > self.depth:
                    self.scopes.pop()
            self.i += 1
        return self.toks

    def try_transform(self):
        t = self.toks[self.i]
        # Scope entry: fn name? (params) [-> ret] { body }
        if is_kw(t, "fn"):
            return self.try_fn_scope()
        if is_kw(t, "let"):
            self.record_let()
            self.i += 1
            return True
        if is_kw(t, "for") and is_id(self.at(1)):
            sc = self.scope()
            sc["vars"].pop(self.at(1)[1], None)
            sc["modules"].pop(self.at(1)[1], None)
            self.i += 1
            return True
        if is_kw(t, "return"):
            self.convert_return()
            self.i += 1
            return True
        if is_kw(t, "struct") and is_op(self.at(1), "{"):
            return self.expand_anon()
        if not is_id(t):
            return False
        name = t[1]
        state = self.state
        if name == "splice" and self.stmt_position() \
                and (is_id(self.at(1)) or is_op(self.at(1), "(")):
            return self.expand_splice()
        if name == "quote" and is_op(self.at(1), "{"):
            close = match_bracket(self.toks, self.i + 1)
            if close == -1:
                ct_error("quote block is not closed", t)
            inner = self.toks[self.i + 2:close]
            self.splice_tokens(self.i, close + 1,
                               [tok(K_STR, emit_tokens(inner),
                                    t[2], t[3])])
            self.i += 1
            return True
        if name == "comptime" and is_op(self.at(1), "{"):
            return self.expand_comptime()
        if name in state.macros and is_op(self.at(1), "!") \
                and is_op(self.at(2), "("):
            return self.expand_macro()
        if name in state.procs and is_op(self.at(1), "!") \
                and is_op(self.at(2), "("):
            return self.expand_proc()
        if name in state.syntaxes and self.stmt_position():
            return self.expand_syntax()
        if is_op(self.at(1), "!") and is_op(self.at(2), "("):
            ct_error(f"unknown macro '{name}' (no macro or "
                     f"proc_macro with that name in this "
                     f"file)", t)
        if name in ("macro", "proc_macro", "syntax",
                    "mixin", "module") and is_id(self.at(1)):
            ct_error(f"'{name}' declarations are top-level "
                     f"only and cannot be introduced by "
                     f"splice/proc expansion in v1", t)
        if name == "const" and is_kw(self.at(1), "fn"):
            ct_error("const fn declarations are top-level "
                     "only in v1", t)
        if name == "stage1" and is_kw(self.at(1), "fn"):
            ct_error("stage1 fn declarations are top-level "
                     "only in v1", t)
        if name in state.cg_structs:
            return self.expand_cg_struct_use()
        if name in state.cg_fns and (is_op(self.at(1), "(")
                                     or is_op(self.at(1), "<")):
            return self.expand_cg_fn_call()
        if name in state.modules:
            return self.expand_module_ref()
        if name in state.const_fns and is_op(self.at(1), "("):
            return self.expand_const_call()
        if name in state.stage_fns and is_op(self.at(1), "("):
            ct_error(f"stage1 fn '{name}' can only run at "
                     f"compile time (inside comptime, "
                     f"splice, proc_macro or another stage1 "
                     f"fn)", t)
        if name in state.fn_table and is_op(self.at(1), "("):
            self.convert_call_args()
            self.i += 1
            return True
        if name in state.struct_fields and \
                is_op(self.at(1), "{"):
            if self.expand_mixin_literal():
                return True
            self.i += 1
            return True
        if name in state.consts:
            return self.expand_const_ref()
        return False

    # ---- scopes / bindings ----
    def try_fn_scope(self):
        toks, i = self.toks, self.i
        j = i + 1
        if j < len(toks) and is_id(toks[j]):
            j += 1
        if j >= len(toks) or not is_op(toks[j], "("):
            return False
        close = match_bracket(toks, j)
        if close == -1:
            return False
        params = parse_params(toks[j + 1:close])
        k = close + 1
        ret = ""
        if k < len(toks) and is_op(toks[k], "->"):
            k += 1
            start = k
            depth = 0
            while k < len(toks):
                t = toks[k]
                if is_kw(t, "struct") and k + 1 < len(toks) \
                        and is_op(toks[k + 1], "{"):
                    bclose = match_bracket(toks, k + 1)
                    if bclose == -1:
                        return False
                    k = bclose + 1
                    continue
                if depth == 0 and (is_op(t, "{")
                                   or is_op(t, ";")):
                    break
                if t[0] == K_OP and t[1] in OPENERS:
                    depth += 1
                elif t[0] == K_OP and t[1] in CLOSERS:
                    depth -= 1
                elif is_op(t, "<"):
                    depth += 1
                elif is_op(t, ">"):
                    depth -= 1
                k += 1
            ret = type_text(toks[start:k])
        if k >= len(toks) or not is_op(toks[k], "{"):
            return False
        sc = {"depth": self.depth + 1, "vars": {},
              "modules": {}, "ret": ret, "quotes": {}}
        for pname, ptype in params:
            if ptype:
                sc["vars"][pname] = type_text(ptype)
        self.scopes.append(sc)
        self.i += 1
        return True

    def record_let(self):
        toks, i = self.toks, self.i
        j = i + 1
        is_mut = False
        if j < len(toks) and is_kw(toks[j], "mut"):
            is_mut = True
            j += 1
        if j >= len(toks) or not is_id(toks[j]):
            return
        name = toks[j][1]
        j += 1
        ann = []
        if j < len(toks) and is_op(toks[j], ":"):
            j += 1
            start = j
            depth = 0
            while j < len(toks):
                t = toks[j]
                if depth == 0 and t[1] in ("=", ";"):
                    break
                if t[0] == K_OP and t[1] in OPENERS:
                    depth += 1
                elif t[0] == K_OP and t[1] in CLOSERS:
                    if depth == 0:
                        break
                    depth -= 1
                elif is_op(t, "<"):
                    depth += 1
                elif is_op(t, ">"):
                    depth -= 1
                j += 1
            ann = toks[start:j]
        init = []
        if j < len(toks) and is_op(toks[j], "="):
            j += 1
            start = j
            depth = 0
            while j < len(toks):
                t = toks[j]
                if depth == 0 and is_op(t, ";"):
                    break
                if t[0] == K_OP and t[1] in OPENERS:
                    depth += 1
                elif t[0] == K_OP and t[1] in CLOSERS:
                    if depth == 0:
                        break
                    depth -= 1
                j += 1
            init = toks[start:j]
        sc = self.scope()
        if ann:
            sc["vars"][name] = type_text(ann)
        else:
            sc["vars"].pop(name, None)
        sc["modules"].pop(name, None)
        sc["quotes"].pop(name, None)
        if len(init) == 1 and is_id(init[0]) \
                and init[0][1] in self.state.modules:
            sc["modules"][name] = init[0][1]
            if not ann:
                sc["vars"][name] = init[0][1] + "Module"
        if len(init) == 1 and init[0][0] == K_STR \
                and not is_mut:
            sc["quotes"][name] = init[0][1]
        if len(init) >= 2 and is_id(init[0], "quote") \
                and is_op(init[1], "{"):
            close = match_bracket(init, 1)
            if close == len(init) - 1:
                sc["quotes"][name] = emit_tokens(init[2:close])
        # let x: Sig = ModuleOrVar;  -> conversion literal
        ann_text = type_text(ann)
        if ann_text in self.state.sigs and len(init) == 1 \
                and is_id(init[0]):
            conv = self.module_conversion(init[0][1],
                                          ann_text, init[0])
            if conv is not None:
                start = j - len(init)
                self.splice_tokens(start, j, conv)

    # ---- splice / comptime / macro / proc / syntax ----
    def expand_splice(self):
        t = self.toks[self.i]
        j = self.i + 1
        depth = 0
        start = j
        while j < len(self.toks):
            x = self.toks[j]
            if depth == 0 and is_op(x, ";"):
                break
            if x[0] == K_OP and x[1] in OPENERS:
                depth += 1
            elif x[0] == K_OP and x[1] in CLOSERS:
                if depth == 0:
                    break
                depth -= 1
            j += 1
        expr = self.toks[start:j]
        if len(expr) >= 2 and is_id(expr[0], "quote") \
                and is_op(expr[1], "{"):
            close = match_bracket(expr, 1)
            if close == len(expr) - 1:
                code = expr[2:close]
                end = j + 1 if j < len(self.toks) \
                    and is_op(self.toks[j], ";") else j
                self.splice_tokens(self.i, end, code)
                return True
        env = {}
        for sc in self.scopes:
            env.update(sc["quotes"])
        try:
            val = self.state.eval_tokens(expr, env)
        except ExpandError as e:
            ct_error(f"splice needs a compile-time string "
                     f"(quote, stage1 call or const): {e}", t)
        if not isinstance(val, str):
            ct_error("splice needs a compile-time string, "
                     f"got {value_kind(val)}", t)
        code = self.state.lex_code(val)
        end = j + 1 if j < len(self.toks) \
            and is_op(self.toks[j], ";") else j
        self.splice_tokens(self.i, end, code)
        return True

    def expand_comptime(self):
        t = self.toks[self.i]
        close = match_bracket(self.toks, self.i + 1)
        if close == -1:
            ct_error("comptime block is not closed", t)
        inner = self.toks[self.i + 2:close]
        ev = Evaluator(self.state, inner, {})
        _flow, val = ev.exec_block()
        if ev.pos != len(inner):
            ct_error("comptime block: trailing tokens",
                     inner[ev.pos])
        if self.stmt_position():
            self.splice_tokens(self.i, close + 1, [])
            return True
        if val is None:
            ct_error("comptime block in expression position "
                     "has no value", t)
        self.splice_tokens(self.i, close + 1,
                           value_to_tokens(val, t))
        self.i += 1
        return True

    def invocation_args(self):
        """At `name ! ( args )`: returns (args, end_index)."""
        close = match_bracket(self.toks, self.i + 2)
        if close == -1:
            ct_error("macro invocation is not closed",
                     self.toks[self.i])
        inner = self.toks[self.i + 3:close]
        if not inner:
            return [], close + 1
        return split_top(inner), close + 1

    def expand_macro(self):
        t = self.toks[self.i]
        name = t[1]
        args, end = self.invocation_args()
        for arm in self.state.macros[name]["arms"]:
            pat = arm["pat"]
            # Pattern items split into comma groups to match
            # invocation argument groups.
            groups = [[]]
            for item in pat:
                if item[0] == "lit" and is_op(item[1], ","):
                    groups.append([])
                else:
                    groups[-1].append(item)
            if len(groups) == 1 and not groups[0] and not args:
                bindings = {}
            elif len(groups) != len(args):
                continue
            else:
                bindings = {}
                ok = True
                for group, arg in zip(groups, args):
                    matched = match_pattern_items(
                        group, arg, 0, f"macro '{name}'",
                        exact_end=len(arg))
                    if matched is None or \
                            matched[0] != len(arg):
                        ok = False
                        break
                    bindings.update(matched[1])
                if not ok:
                    continue
            if arm["block"] and not self.stmt_position():
                ct_error(f"macro '{name}': block macro used "
                         f"in expression position", t)
            expansion = expand_template(self.state,
                                        arm["tmpl"],
                                        bindings, name)
            if arm["block"] and end < len(self.toks) \
                    and is_op(self.toks[end], ";"):
                end += 1
            self.splice_tokens(self.i, end, expansion)
            return True
        ct_error(f"macro '{name}': no arm matches these "
                 f"arguments (ambiguity/no-match is an "
                 f"error, never a silent pick)", t)

    def expand_proc(self):
        t = self.toks[self.i]
        name = t[1]
        proc = self.state.procs[name]
        args, end = self.invocation_args()
        if len(args) != len(proc["params"]):
            ct_error(f"proc_macro '{name}' takes "
                     f"{len(proc['params'])} argument(s), "
                     f"got {len(args)}", t)
        env = {}
        for (pname, kind), arg in zip(proc["params"], args):
            if kind == "int":
                if len(arg) == 1 and arg[0][0] == K_INT:
                    env[pname] = int(arg[0][1])
                elif len(arg) == 2 and is_op(arg[0], "-") \
                        and arg[1][0] == K_INT:
                    env[pname] = -int(arg[1][1])
                else:
                    ct_error(f"proc_macro '{name}': "
                             f"parameter '{pname}' needs an "
                             f"int literal", t)
            elif kind == "str":
                if len(arg) == 1 and arg[0][0] == K_STR:
                    env[pname] = arg[0][1]
                else:
                    ct_error(f"proc_macro '{name}': "
                             f"parameter '{pname}' needs a "
                             f"string literal", t)
            elif kind == "ident":
                if len(arg) == 1 and is_id(arg[0]):
                    env[pname] = arg[0][1]
                else:
                    ct_error(f"proc_macro '{name}': "
                             f"parameter '{pname}' needs an "
                             f"identifier", t)
            else:  # tokens / expr: raw token text
                env[pname] = emit_tokens(arg)
        ev = Evaluator(self.state, proc["body"], env)
        flow, val = ev.exec_block()
        if flow != 1 or not isinstance(val, str):
            ct_error(f"proc_macro '{name}' must return a "
                     f"token string", t)
        code = self.state.lex_code(val)
        if not self.stmt_position():
            if find_top(code, ";") != -1:
                ct_error(f"proc_macro '{name}': expansion "
                         f"with ';' used in expression "
                         f"position", t)
        elif end < len(self.toks) \
                and is_op(self.toks[end], ";"):
            end += 1
        self.splice_tokens(self.i, end, code)
        return True

    def expand_syntax(self):
        t = self.toks[self.i]
        name = t[1]
        syntax = self.state.syntaxes[name]
        matched = match_pattern_items(syntax["pat"],
                                      self.toks, self.i,
                                      f"syntax '{name}'")
        if matched is None:
            ct_error(f"syntax '{name}': use does not match "
                     f"the registered pattern", t)
        end, bindings = matched
        expansion = expand_template(self.state,
                                    syntax["tmpl"],
                                    bindings, name)
        self.splice_tokens(self.i, end, expansion)
        return True

    # ---- modules ----
    def module_conversion(self, arg_name, sig_name, t):
        """Tokens converting a module name / module variable
        to a signature value, or None if arg is neither.
        Member/signature mismatch is an error."""
        state = self.state
        sig = state.sigs[sig_name]
        if arg_name in state.modules:
            module = state.modules[arg_name]
            out = [idt(sig_name), opt("{")]
            first = True
            for m in sig["members"]:
                if not first:
                    out.append(opt(","))
                first = False
                out.append(idt(m["name"]))
                out.append(opt(":"))
                if m["kind"] == "fn":
                    fn = None
                    for cand in module["fns"]:
                        if cand["name"] == m["name"]:
                            fn = cand
                    if fn is None:
                        ct_error(
                            f"module '{arg_name}' does not "
                            f"satisfy module type "
                            f"'{sig_name}': missing fn "
                            f"'{m['name']}'", t)
                    want = [type_text(x) for x in m["ptypes"]]
                    got = [type_text(pt)
                           for _n, pt in fn["params"]]
                    if want != got or \
                            type_text(m["ret"]) != \
                            type_text(fn["ret"]):
                        ct_error(
                            f"module '{arg_name}' does not "
                            f"satisfy module type "
                            f"'{sig_name}': fn '{m['name']}' "
                            f"signature mismatch", t)
                    out.append(idt(f"{arg_name}__{m['name']}"))
                else:
                    const = module["consts"].get(m["name"])
                    if const is None:
                        ct_error(
                            f"module '{arg_name}' does not "
                            f"satisfy module type "
                            f"'{sig_name}': missing const "
                            f"'{m['name']}'", t)
                    if type_text(m["type"]) != \
                            type_text(const["type"]):
                        ct_error(
                            f"module '{arg_name}' does not "
                            f"satisfy module type "
                            f"'{sig_name}': const "
                            f"'{m['name']}' type mismatch", t)
                    out.extend(value_to_tokens(const["value"]))
            out.append(opt("}"))
            return out
        mod_name = self.lookup_module_var(arg_name)
        if mod_name is not None:
            # Reuse the module-name check, then rewrite the
            # member values to field accesses on the var.
            self.module_conversion(mod_name,
                                             sig_name, t)
            out = [idt(sig_name), opt("{")]
            first = True
            for m in sig["members"]:
                if not first:
                    out.append(opt(","))
                first = False
                out.extend([idt(m["name"]), opt(":"),
                            idt(arg_name), opt("."),
                            idt(m["name"])])
            out.append(opt("}"))
            return out
        return None

    def convert_call_args(self):
        t = self.toks[self.i]
        name = t[1]
        close = match_bracket(self.toks, self.i + 1)
        if close == -1:
            return
        inner = self.toks[self.i + 2:close]
        args = split_top(inner) if inner else []
        candidates = []
        for param_types, _ret in self.state.fn_table[name]:
            if len(param_types) != len(args):
                continue
            convs = []
            ok = True
            for arg, ptype in zip(args, param_types):
                if ptype in self.state.sigs and len(arg) == 1 \
                        and is_id(arg[0]):
                    conv = self.module_conversion(
                        arg[0][1], ptype, arg[0])
                    if conv is None:
                        ok = False
                        break
                    convs.append(conv)
                else:
                    convs.append(None)
            if ok and any(c is not None for c in convs):
                candidates.append(convs)
        if len(candidates) > 1:
            ct_error(f"call to '{name}': module conversion "
                     f"is ambiguous across overloads", t)
        if not candidates:
            return
        convs = candidates[0]
        new_args = []
        for arg, conv in zip(args, convs):
            new_args.append(conv if conv is not None else arg)
        rebuilt = [t, opt("(")]
        for k, arg in enumerate(new_args):
            if k:
                rebuilt.append(opt(","))
            rebuilt.extend(arg)
        rebuilt.append(opt(")"))
        self.splice_tokens(self.i, close + 1, rebuilt)

    def convert_return(self):
        sc = self.scopes[-1] if self.scopes else None
        if sc is None or sc["ret"] not in self.state.sigs:
            return
        nxt = self.at(1)
        after = self.at(2)
        if is_id(nxt) and is_op(after, ";"):
            conv = self.module_conversion(nxt[1], sc["ret"],
                                          nxt)
            if conv is not None:
                self.splice_tokens(self.i + 1, self.i + 2,
                                   conv)

    def expand_module_ref(self):
        t = self.toks[self.i]
        name = t[1]
        module = self.state.modules[name]
        prev = self.prev()
        if prev is not None and is_op(prev, "."):
            self.i += 1
            return True
        if is_op(self.at(1), ":") and prev is not None \
                and prev[1] in ("{", ","):
            self.i += 1
            return True
        if prev is not None and is_op(prev, ":"):
            # Type position: `let m: Math` means MathModule.
            self.splice_tokens(self.i, self.i + 1,
                               [idt(name + "Module",
                                    t[2], t[3])])
            self.i += 1
            return True
        if is_op(self.at(1), ".") and is_id(self.at(2)):
            member = self.at(2)[1]
            if any(f["name"] == member
                   for f in module["fns"]):
                if is_op(self.at(3), "("):
                    self.splice_tokens(
                        self.i, self.i + 3,
                        [idt(f"{name}__{member}", t[2], t[3])])
                    self.i += 1
                    return True
                self.splice_tokens(
                    self.i, self.i + 3,
                    [idt(f"{name}__{member}", t[2], t[3])])
                self.i += 1
                return True
            if member in module["consts"]:
                self.splice_tokens(
                    self.i, self.i + 3,
                    value_to_tokens(
                        module["consts"][member]["value"]))
                self.i += 1
                return True
            ct_error(f"module '{name}' has no member "
                     f"'{member}'", t)
        if prev is not None and (is_kw(prev, "let")
                                 or is_kw(prev, "mut")
                                 or is_kw(prev, "fn")):
            self.i += 1
            return True
        self.splice_tokens(
            self.i, self.i + 1,
            [idt(f"__exp_module_{name}", t[2], t[3]),
             opt("("), opt(")")])
        self.i += 1
        return True

    # ---- anonymous structs (#118) ----
    def is_type_like(self, toks):
        if not toks:
            return False
        if is_kw(toks[0], "struct") and len(toks) > 1 \
                and is_op(toks[1], "{"):
            close = match_bracket(toks, 1)
            if close != len(toks) - 1:
                return False
            for item in split_fields(toks[2:close]):
                colon = find_top(item, ":")
                if colon <= 0 or not is_id(item[0]) \
                        or not self.is_type_like(
                            item[colon + 1:]):
                    return False
            return True
        if toks[0][0] == K_OP and toks[0][1] == "[":
            return True
        if is_kw(toks[0], "fn") or is_kw(toks[0], "opaque") \
                or is_kw(toks[0], "readonly"):
            return True
        if not is_id(toks[0]):
            return False
        for t in toks:
            if t[0] in (K_INT, K_FLOAT, K_STR):
                return False
            if t[0] == K_OP and t[1] not in (
                    "<", ">", ",", "[", "]", ";", "(",
                    ")", "->", ".", "|"):
                return False
            if is_kw(t) and t[1] not in (
                    "fn", "opaque", "readonly", "true",
                    "false"):
                return False
        if len(toks) == 1:
            name = toks[0][1]
            return name in self.state.known_types \
                or name[:1].isupper()
        return True

    def anon_shape(self, fields, t):
        """fields: [(name, type_text, type_toks)] ->
        generated struct name (decl appended once)."""
        names = [f[0] for f in fields]
        if len(names) != len(set(names)):
            ct_error("anonymous struct has a duplicate "
                     "field", t)
        key = tuple(sorted((f[0], f[1]) for f in fields))
        if key in self.state.anon_shapes:
            return self.state.anon_shapes[key]
        if fields:
            suffix = "_".join(
                f"{f[0]}_{sanitize_type(f[1])}"
                for f in sorted(fields))
            gen_name = "AnonStruct_" + suffix
        else:
            gen_name = "AnonStruct_empty"
        if gen_name in self.state.known_types:
            ct_error(f"anonymous struct shape collides "
                     f"with existing type '{gen_name}' "
                     f"(ambiguity is an error)", t)
        self.state.anon_shapes[key] = gen_name
        self.state.known_types.add(gen_name)
        gen = [kwt("struct"), idt(gen_name), opt("{")]
        for fname, _ftext, ftoks in sorted(fields):
            gen.append(idt(fname))
            gen.append(opt(":"))
            gen.extend(ftoks)
            gen.append(opt(";"))
        gen.append(opt("}"))
        self.state.appended.extend(gen)
        return gen_name

    def infer_literal_type(self, toks, t):
        """Type text/tokens for a literal field value, or
        None when not inferable in v1."""
        if len(toks) == 1:
            x = toks[0]
            if x[0] == K_INT:
                return "int", [idt("int")]
            if x[0] == K_FLOAT:
                return "float", [idt("float")]
            if x[0] == K_STR:
                return "str", [idt("str")]
            if is_kw(x, "true") or is_kw(x, "false"):
                return "bool", [idt("bool")]
            return None
        if len(toks) == 2 and is_op(toks[0], "-"):
            inner = self.infer_literal_type(toks[1:], t)
            if inner and inner[0] in ("int", "float"):
                return inner
            return None
        if is_kw(toks[0], "struct") and is_op(toks[1], "{"):
            close = match_bracket(toks, 1)
            if close == len(toks) - 1:
                name = self.anon_literal_name(toks[2:close],
                                              t)
                return name, [idt(name)]
            return None
        if is_op(toks[0], "[") and is_op(toks[-1], "]"):
            inner = toks[1:-1]
            if not inner:
                return None
            elems = split_top(inner)
            kinds = [self.infer_literal_type(e, t)
                     for e in elems]
            if all(k is not None for k in kinds) and \
                    len({k[0] for k in kinds}) == 1:
                return f"[ {kinds[0][0]} ]", \
                    [opt("["), idt(kinds[0][0]), opt("]")]
            return None
        return None

    def anon_literal_name(self, inner, t):
        fields = []
        for item in split_fields(inner):
            colon = find_top(item, ":")
            if colon <= 0 or not is_id(item[0]):
                ct_error("anonymous struct literal fields "
                         "are `name: value`", t)
            inferred = self.infer_literal_type(
                item[colon + 1:], t)
            if inferred is None:
                # Known shape with the same field names?
                names = []
                for it2 in split_fields(inner):
                    c2 = find_top(it2, ":")
                    names.append(it2[0][1] if c2 > 0
                                 else "?")
                matches = [gen for key, gen in
                           self.state.anon_shapes.items()
                           if sorted(n for n, _ty in key)
                           == sorted(names)]
                if len(matches) == 1:
                    return matches[0]
                if len(matches) > 1:
                    ct_error("anonymous struct literal is "
                             "ambiguous between known "
                             "shapes with these field "
                             "names", t)
                ct_error(
                    f"anonymous struct field "
                    f"'{item[0][1]}': type cannot be "
                    f"inferred from a non-literal in v1 "
                    f"(annotate with a struct {{ ... }} "
                    f"type first)", t)
            fields.append((item[0][1], inferred[0],
                           inferred[1]))
        return self.anon_shape(fields, t)

    def expand_anon_in_type(self, toks, t):
        """Replace nested `struct { ... }` types inside a
        type token list with their generated names."""
        out = []
        i = 0
        while i < len(toks):
            if is_kw(toks[i], "struct") and i + 1 < len(toks) \
                    and is_op(toks[i + 1], "{"):
                close = match_bracket(toks, i + 1)
                if close == -1:
                    ct_error("anonymous struct is not "
                             "closed", t)
                fields = []
                for item in split_fields(toks[i + 2:close]):
                    colon = find_top(item, ":")
                    rest = self.expand_anon_in_type(
                        item[colon + 1:], t)
                    fields.append((item[0][1],
                                   type_text(rest), rest))
                out.append(idt(self.anon_shape(fields, t),
                               t[2], t[3]))
                i = close + 1
            else:
                out.append(toks[i])
                i += 1
        return out

    def expand_anon(self):
        t = self.toks[self.i]
        close = match_bracket(self.toks, self.i + 1)
        if close == -1:
            ct_error("anonymous struct is not closed", t)
        inner = self.toks[self.i + 2:close]
        items = split_fields(inner)
        parsed = []
        for item in items:
            colon = find_top(item, ":")
            if colon <= 0 or not is_id(item[0]):
                ct_error("anonymous struct fields are "
                         "`name: type` or `name: value`", t)
            parsed.append((item[0][1], item[colon + 1:]))
        if parsed and all(self.is_type_like(rest)
                          for _n, rest in parsed):
            fields = []
            for n, rest in parsed:
                rest = self.expand_anon_in_type(rest, t)
                fields.append((n, type_text(rest), rest))
            gen_name = self.anon_shape(fields, t)
            self.splice_tokens(self.i, close + 1,
                               [idt(gen_name, t[2], t[3])])
            self.i += 1
            return True
        gen_name = self.anon_literal_name(inner, t)
        self.splice_tokens(self.i, self.i + 1,
                           [idt(gen_name, t[2], t[3])])
        self.i += 1
        return True

    # ---- const generics / type-level numbers (#473) ----
    def parse_angle_args(self, i):
        """At `<`: returns (arg_token_groups, end_index)."""
        depth = 0
        j = i
        while j < len(self.toks):
            if is_op(self.toks[j], "<"):
                depth += 1
            elif is_op(self.toks[j], ">"):
                depth -= 1
                if depth == 0:
                    inner = self.toks[i + 1:j]
                    return split_top(inner, angles=True), j + 1
            j += 1
        ct_error("generic arguments are not closed",
                 self.toks[i])

    def bind_generic_args(self, order, arg_groups, t, what):
        if len(arg_groups) != len(order):
            ct_error(f"{what} takes {len(order)} generic "
                     f"argument(s), got {len(arg_groups)}", t)
        bindings = {}
        for (kind, pname), arg in zip(order, arg_groups):
            if kind == "const":
                val = self.state.eval_tokens(arg)
                if value_kind(val) != "int" or val < 0:
                    ct_error(f"{what}: const generic "
                             f"'{pname}' must be a "
                             f"non-negative compile-time "
                             f"int", t)
                bindings[pname] = ("const", val)
            else:
                bindings[pname] = ("type", arg)
        return bindings

    def substitute_generics(self, toks, bindings,
                            in_body=False):
        out = []
        i = 0
        while i < len(toks):
            t = toks[i]
            if is_id(t) and t[1] in bindings:
                prev = toks[i - 1] if i else None
                nxt = toks[i + 1] if i + 1 < len(toks) \
                    else None
                if prev is not None and is_op(prev, "."):
                    out.append(t)
                    i += 1
                    continue
                if in_body and nxt is not None \
                        and is_op(nxt, ":") and prev is not None \
                        and prev[1] in ("{", ","):
                    out.append(t)
                    i += 1
                    continue
                kind, val = bindings[t[1]]
                if kind == "const":
                    out.append(tok(K_INT, str(val),
                                   t[2], t[3]))
                else:
                    out.extend(val)
                i += 1
                continue
            out.append(t)
            i += 1
        return out

    def expand_cg_struct_use(self):
        t = self.toks[self.i]
        name = t[1]
        decl = self.state.cg_structs[name]
        if not is_op(self.at(1), "<"):
            prev = self.prev()
            if prev is not None and is_kw(prev, "impl"):
                self.i += 1
                return True
            ct_error(f"const-generic struct '{name}' needs "
                     f"generic arguments, e.g. "
                     f"{name}<3>", t)
        arg_groups, end = self.parse_angle_args(self.i + 1)
        bindings = self.bind_generic_args(
            decl["order"], arg_groups, t,
            f"struct '{name}'")
        suffix = []
        for kind, pname in decl["order"]:
            bkind, val = bindings[pname]
            if bkind == "const":
                suffix.append(str(val))
            else:
                suffix.append(sanitize_type(type_text(val)))
        inst = name + "_" + "_".join(suffix)
        if inst not in self.state.cg_done:
            self.state.cg_done.add(inst)
            gen = [kwt("struct"), idt(inst), opt("{")]
            for fname, ftype in decl["fields"]:
                if len(ftype) == 1 and is_id(ftype[0]) \
                        and ftype[0][1] in decl["cparams"]:
                    ct_error(
                        f"struct '{name}': field '{fname}' "
                        f"cannot have a const generic as "
                        f"its type (use [T; N])", t)
                gen.append(idt(fname))
                gen.append(opt(":"))
                gen.extend(self.substitute_generics(
                    ftype, bindings))
                gen.append(opt(";"))
            gen.append(opt("}"))
            self.state.appended.extend(gen)
            self.state.known_types.add(inst)
        self.splice_tokens(self.i, end,
                           [idt(inst, t[2], t[3])])
        self.i += 1
        return True

    def expand_cg_fn_call(self):
        t = self.toks[self.i]
        name = t[1]
        decl = self.state.cg_fns[name]
        bindings = {}
        call_at = self.i + 1
        if is_op(self.at(1), "<"):
            arg_groups, call_at = self.parse_angle_args(
                self.i + 1)
            bindings = self.bind_generic_args(
                decl["order"], arg_groups, t,
                f"fn '{name}'")
            if not is_op(self.toks[call_at], "("):
                ct_error(f"const-generic fn '{name}' must "
                         f"be called", t)
        close = match_bracket(self.toks, call_at)
        if close == -1:
            ct_error(f"call to '{name}' is not closed", t)
        inner = self.toks[call_at + 1:close]
        args = split_top(inner) if inner else []
        if len(args) != len(decl["params"]):
            ct_error(f"fn '{name}' takes "
                     f"{len(decl['params'])} argument(s), "
                     f"got {len(args)}", t)
        if not bindings:
            bindings = self.infer_cg_bindings(decl, args, t,
                                              name)
        suffix = []
        for kind, pname in decl["order"]:
            if pname not in bindings:
                ct_error(f"fn '{name}': cannot infer "
                         f"generic '{pname}' from the "
                         f"arguments in v1 (write "
                         f"{name}<...>(...) explicitly)", t)
            bkind, val = bindings[pname]
            suffix.append(str(val) if bkind == "const"
                          else sanitize_type(type_text(val)))
        inst = name + "_" + "_".join(suffix)
        if inst not in self.state.cg_done:
            self.state.cg_done.add(inst)
            gen = [kwt("fn"), idt(inst), opt("(")]
            for k, (pname, ptype) in enumerate(
                    decl["params"]):
                if k:
                    gen.append(opt(","))
                gen.append(idt(pname))
                gen.append(opt(":"))
                gen.extend(self.substitute_generics(
                    ptype, bindings))
            gen.append(opt(")"))
            if decl["ret"]:
                gen.append(opt("->"))
                gen.extend(self.substitute_generics(
                    decl["ret"], bindings))
            gen.append(opt("{"))
            gen.extend(self.substitute_generics(
                decl["body"], bindings, in_body=True))
            gen.append(opt("}"))
            # Appended decls are scanned for further
            # expansion by appending to the token stream.
            self.toks.extend(gen)
            self.state.changed = True
        self.splice_tokens(self.i, call_at,
                           [idt(inst, t[2], t[3])])
        self.i += 1
        return True

    def infer_cg_bindings(self, decl, args, t, name):
        bindings = {}
        for (pname, ptype), arg in zip(decl["params"], args):
            # Sized-array parameter [Elem; N] (Elem may be a
            # type parameter) against an array literal or a
            # variable with a sized-array annotation.
            if len(ptype) >= 5 and is_op(ptype[0], "[") \
                    and is_op(ptype[-1], "]"):
                semi = find_top(ptype[1:-1], ";")
                if semi == -1:
                    continue
                elem = ptype[1:1 + semi]
                size = ptype[1 + semi + 1:-1]
                arg_elem = None
                arg_len = None
                if arg and is_op(arg[0], "[") \
                        and is_op(arg[-1], "]"):
                    elems = split_top(arg[1:-1]) \
                        if len(arg) > 2 else []
                    arg_len = len(elems) if arg[1:-1] else 0
                    if elems:
                        inferred = self.infer_literal_type(
                            elems[0], t)
                        if inferred:
                            arg_elem = inferred[1]
                elif len(arg) == 1 and is_id(arg[0]):
                    vtype = self.lookup_var(arg[0][1])
                    if vtype:
                        vtoks = self.state.lex_code(vtype)
                        if len(vtoks) >= 5 and \
                                is_op(vtoks[0], "["):
                            vsemi = find_top(vtoks[1:-1], ";")
                            if vsemi != -1:
                                arg_elem = vtoks[1:1 + vsemi]
                                size_toks = \
                                    vtoks[1 + vsemi + 1:-1]
                                if len(size_toks) == 1 and \
                                        size_toks[0][0] == K_INT:
                                    arg_len = int(
                                        size_toks[0][1])
                if len(size) == 1 and is_id(size[0]) \
                        and size[0][1] in decl["cparams"] \
                        and arg_len is not None:
                    self.bind_inferred(
                        bindings, size[0][1],
                        ("const", arg_len), name, t)
                if len(elem) == 1 and is_id(elem[0]) \
                        and elem[0][1] in decl["tparams"] \
                        and arg_elem is not None:
                    self.bind_inferred(
                        bindings, elem[0][1],
                        ("type", arg_elem), name, t)
        return bindings

    def bind_inferred(self, bindings, pname, value, name, t):
        if pname in bindings:
            old_kind, old_val = bindings[pname]
            new_kind, new_val = value
            same = old_kind == new_kind and (
                old_val == new_val if old_kind == "const"
                else type_text(old_val) ==
                type_text(new_val))
            if not same:
                ct_error(f"fn '{name}': conflicting "
                         f"inference for generic "
                         f"'{pname}' (ambiguity is an "
                         f"error)", t)
            return
        bindings[pname] = value

    # ---- const fn / const refs (#120) ----
    def expand_const_call(self):
        t = self.toks[self.i]
        name = t[1]
        close = match_bracket(self.toks, self.i + 1)
        if close == -1:
            self.i += 1
            return True
        inner = self.toks[self.i + 2:close]
        args = split_top(inner) if inner else []
        values = []
        for arg in args:
            ok, val = self.state.try_eval_tokens(arg)
            if not ok:
                # Runtime call: leave it, scan the args.
                self.i += 1
                return True
            values.append(val)
        val = self.state.call_ct(name, values, t, 0)
        self.splice_tokens(self.i, close + 1,
                           value_to_tokens(val, t))
        self.i += 1
        return True

    def expand_const_ref(self):
        t = self.toks[self.i]
        prev = self.prev()
        if prev is not None and (is_op(prev, ".")
                                 or is_kw(prev, "let")
                                 or is_kw(prev, "mut")
                                 or is_kw(prev, "fn")):
            self.i += 1
            return True
        if is_op(self.at(1), ":") and prev is not None \
                and prev[1] in ("{", ","):
            self.i += 1
            return True
        if self.lookup_var(t[1]) is not None:
            self.i += 1
            return True
        lit = value_to_tokens(self.state.consts[t[1]], t)
        self.splice_tokens(self.i, self.i + 1,
                           [opt("(")] + lit + [opt(")")])
        self.i += 1
        return True

    # ---- mixin flattened literals (#112) ----
    def expand_mixin_literal(self):
        t = self.toks[self.i]
        name = t[1]
        fields = self.state.struct_fields[name]
        mixin_fields = {f: m for f, m in fields if m}
        if not mixin_fields:
            return False
        close = match_bracket(self.toks, self.i + 1)
        if close == -1:
            return False
        inner = self.toks[self.i + 2:close]
        items = split_fields(inner)
        parsed = []
        for item in items:
            colon = find_top(item, ":")
            if colon <= 0 or not is_id(item[0]):
                return False
            parsed.append((item[0][1], item[colon + 1:]))
        present = [n for n, _v in parsed]
        flat = [n for n in present if n in mixin_fields]
        explicit = [n for n in present
                    if n.endswith("Fields")
                    and n[:-6] in self.state.mixins]
        if not flat:
            return False
        if explicit:
            ct_error(f"struct '{name}' literal mixes "
                     f"flattened mixin fields with the "
                     f"explicit embedded form (ambiguity "
                     f"is an error)", t)
        grouped = {}
        out_items = []
        for fname, value in parsed:
            if fname in mixin_fields:
                grouped.setdefault(mixin_fields[fname],
                                   []).append((fname, value))
            else:
                out_items.append((fname, value))
        rebuilt = [t, opt("{")]
        first = True
        for mname, mfields in grouped.items():
            if not first:
                rebuilt.append(opt(","))
            first = False
            rebuilt.extend([idt(mname + "Fields"), opt(":"),
                            idt(mname + "Fields"), opt("{")])
            for k, (fname, value) in enumerate(mfields):
                if k:
                    rebuilt.append(opt(","))
                rebuilt.append(idt(fname))
                rebuilt.append(opt(":"))
                rebuilt.extend(value)
            rebuilt.append(opt("}"))
        for fname, value in out_items:
            if not first:
                rebuilt.append(opt(","))
            first = False
            rebuilt.append(idt(fname))
            rebuilt.append(opt(":"))
            rebuilt.extend(value)
        rebuilt.append(opt("}"))
        self.splice_tokens(self.i, close + 1, rebuilt)
        self.i += 1
        return True


TRIGGER_IDENTS = ("macro", "proc_macro", "syntax", "mixin",
                  "module", "const", "stage1", "comptime",
                  "quote", "splice")


def expand_tokens(state, toks):
    """Expand a token list. Returns the new token list, or
    None when no new form is present (identity)."""
    trigger = False
    for i, t in enumerate(toks):
        if is_id(t) and t[1] in TRIGGER_IDENTS:
            trigger = True
            break
        if is_op(t, "@"):
            trigger = True
            break
        if is_kw(t, "struct") and i + 1 < len(toks) \
                and is_op(toks[i + 1], "{"):
            trigger = True
            break
        if is_id(t) and i + 2 < len(toks) \
                and is_op(toks[i + 1], "!") \
                and is_op(toks[i + 2], "("):
            trigger = True
            break
    if not trigger:
        return None
    remaining = extract_decls(state, toks)
    combined = state.generated + remaining
    rewritten = Rewriter(state, combined).run()
    if not state.changed:
        return None
    return rewritten + state.appended


def _convert_lexer_tokens(raw_toks):
    kind_map = {"INT": K_INT, "FLOAT": K_FLOAT, "STR": K_STR,
                "IDENT": K_IDENT, "KEYWORD": K_KEYWORD,
                "OP": K_OP}
    out = []
    for t in raw_toks:
        if t.kind == "EOF":
            continue
        if t.kind == "INT":
            text = str(t.value)
        elif t.kind == "FLOAT":
            text = repr(t.value)
        else:
            text = t.value
        out.append(tok(kind_map[t.kind], text, t.line, t.col))
    return out


def tokens_from_source(source):
    from .lexer import tokenize
    return _convert_lexer_tokens(tokenize(source))


def _has_raw_trigger(raw):
    n = len(raw)
    trig = _TRIGGER_SET
    for i, t in enumerate(raw):
        kind = t.kind
        if kind == "OP" and t.value == "@":
            return True
        if kind == "IDENT":
            val = t.value
            if val in trig:
                return True
            if (i + 2 < n and raw[i + 1].kind == "OP"
                    and raw[i + 1].value == "!"
                    and raw[i + 2].kind == "OP"
                    and raw[i + 2].value == "("):
                return True
        elif (kind == "KEYWORD" and t.value == "struct"
              and i + 1 < n and raw[i + 1].kind == "OP"
              and raw[i + 1].value == "{"):
            return True
    return False


_TRIGGER_SET = frozenset(TRIGGER_IDENTS)


def expand_source_or_tokens(source):
    """Expand batch-M forms, returning (raw_tokens, None) on identity to avoid double lexing."""
    from .lexer import tokenize
    raw = tokenize(source)
    if not _has_raw_trigger(raw):
        return raw, None
    toks = _convert_lexer_tokens(raw)
    state = State()
    state.lex_code = tokens_from_source
    expanded = expand_tokens(state, toks)
    if expanded is None:
        return raw, None
    return None, emit_tokens(expanded)


def expand_source(source):
    """Source -> expanded source (identity when the file
    uses none of the batch-M forms)."""
    raw, expanded = expand_source_or_tokens(source)
    return source if raw is not None else expanded
