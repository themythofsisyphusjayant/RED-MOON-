"""Refinement types (Blood steal, typechecker-integrated v1).

Blood: `type Month = u8 where self >= 1 && self <= 12` — a bad
literal is rejected at compile time, `.check()` validates at
runtime. Qasida v1:

  type Month = int where self >= 1 && self <= 12;

The declaration is real syntax in both compilers (the hosted
parser encodes the predicate in a Pred kid of the AliasDef node).
The checker runs `check_refinement_sites` after collecting
aliases and before expanding them away (Month expands to int,
so the predicate must be enforced first). A compile-time
constant integer value flowing into a refined type is checked
against the predicate at every direct site:

  let m: Month = 13;        rejected
  n = 0;                    rejected (n: Month)
  take(13);                 rejected (parameter m: Month)
  return 13;                rejected (fn -> Month)
  13 as Month               rejected
  fn f(m: Month = 13)       rejected (default)

Constants are integer literals combined with unary `-` and
binary `+ - *`, casts of constants, and immutable `let`
bindings of constants. Aliases chain: `type B = Month;` and
`type C = Month where self <= 6;` both carry Month's
predicate (C adds its own).

Honest v1 limits, named: only int targets; only conjunctions
of `self OP int-literal`; a non-constant value is NOT trapped
at runtime (use `refine_check(lo, hi, v)` in
stdlib/refine.fg, or a `requires` contract); method calls,
indirect/lambda calls, struct-field and array-element sites
are not checked; compound assignment (`n += 10`) is checked
only when the whole desugared expression is constant, which
it is not for a mutable n. `qasida check --refinements` keeps
the older source scan below for comment-declared predicates.
"""

import re

from . import ast_nodes as A
from .errors import ForgeError

_DECL = re.compile(
    r"type\s+([A-Za-z_]\w*)\s*=\s*int\s+where\s+(.+?)\s*(?:;|//|$)",
    re.MULTILINE)
_BIND = re.compile(
    r"let\s+(?:mut\s+)?([A-Za-z_]\w*)\s*:\s*([A-Za-z_]\w*)\s*=\s*(-?\d+)\s*;")
_CMP = re.compile(r"self\s*(>=|<=|>|<|==|!=)\s*(-?\d+)")


def _predicate_ok(predicate, value):
    parts = re.split(r"&&|\band\b", predicate)
    for part in parts:
        m = _CMP.search(part)
        if not m:
            return None  # unsupported predicate shape: do not guess
        op, bound = m.group(1), int(m.group(2))
        ok = {">=": value >= bound, "<=": value <= bound,
              ">": value > bound, "<": value < bound,
              "==": value == bound, "!=": value != bound}[op]
        if not ok:
            return False
    return True


def check_refinements(source):
    """Return (violations, declarations) for .fg source text."""
    decls = {m.group(1): m.group(2).strip()
             for m in _DECL.finditer(source)}
    violations = []
    for m in _BIND.finditer(source):
        name, type_name, literal = m.group(1), m.group(2), int(m.group(3))
        if type_name not in decls:
            continue
        ok = _predicate_ok(decls[type_name], literal)
        if ok is False:
            line = source[:m.start()].count("\n") + 1
            violations.append(
                f"line {line}: {name}: {type_name} = {literal} "
                f"violates `where {decls[type_name]}`")
    return violations, decls


# ------------------------------------------------------------------
# Typechecker integration. Mirrored in examples/selfhost_check.fg
# (refine_check_sites, run from expand_aliases_prog); messages and
# site coverage are identical in both compilers.
# ------------------------------------------------------------------

def predicate_text(predicate):
    return " && ".join(f"self {op} {bound}"
                        for op, bound in predicate)


def _holds(predicate, value):
    for op, bound in predicate:
        ok = {">=": value >= bound, "<=": value <= bound,
              ">": value > bound, "<": value < bound,
              "==": value == bound, "!=": value != bound}[op]
        if not ok:
            return False
    return True


class _RefineChecker:
    def __init__(self, program, resolved):
        # resolved: alias name -> fully expanded target spelling,
        # from the checker's collect_aliases (cycles and
        # collisions already rejected there).
        self.program = program
        self.resolved = resolved
        self.aliases = {ad.name: ad for ad in
                        (getattr(program, "aliases", None) or [])}
        self.predicates = {}
        for name in self.aliases:
            pred = self._effective(name, set())
            if pred:
                self.predicates[name] = pred
        self.funcs = {}
        for fn in (getattr(program, "funcs", None) or []):
            # First definition wins; overloads/generics with a
            # refined parameter are a named v1 limit (the call
            # site cannot know which instantiation runs).
            if fn.name not in self.funcs and not fn.type_params:
                self.funcs[fn.name] = fn
        self.scopes = []  # [{name: (type_spelling, const_or_None)}]
        self.ret_type = "void"

    def _effective(self, name, seen):
        if name in seen or name not in self.aliases:
            return []
        seen = seen | {name}
        ad = self.aliases[name]
        pred = list(getattr(ad, "refine", None) or [])
        if pred and self.resolved.get(name) != "int":
            raise ForgeError(
                f"refinement type '{name}' must target int in v1 "
                f"(got '{self.resolved.get(name)}')",
                ad.line, ad.col)
        return pred + self._effective(ad.target, seen)

    # -- scope helpers -------------------------------------------
    def _push(self):
        self.scopes.append({})

    def _pop(self):
        self.scopes.pop()

    def _bind(self, name, type_spelling, const):
        if self.scopes:
            self.scopes[-1][name] = (type_spelling or "", const)

    def _lookup(self, name):
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        return ("", None)

    # -- constant evaluation --------------------------------------
    def _const(self, expr):
        if isinstance(expr, A.IntLit):
            return expr.value
        if isinstance(expr, A.UnaryOp) and expr.op == "-":
            v = self._const(expr.expr)
            return -v if v is not None else None
        if isinstance(expr, A.BinOp) and expr.op in ("+", "-", "*"):
            left = self._const(expr.left)
            right = self._const(expr.right)
            if left is None or right is None:
                return None
            value = {"+" : left + right, "-": left - right,
                     "*": left * right}[expr.op]
            # Out-of-int64 constants are the checker's overflow
            # diagnostic to give, not a refinement verdict.
            if value < -(2 ** 63) or value > 2 ** 63 - 1:
                return None
            return value
        if isinstance(expr, A.Var):
            return self._lookup(expr.name)[1]
        if isinstance(expr, A.Cast):
            return self._const(expr.expr)
        return None

    def _check_site(self, type_spelling, expr):
        pred = self.predicates.get(type_spelling or "")
        if not pred or expr is None:
            return
        value = self._const(expr)
        if value is not None and not _holds(pred, value):
            raise ForgeError(
                f"refinement violation: value {value} does not "
                f"satisfy {type_spelling} "
                f"(where {predicate_text(pred)})",
                getattr(expr, "line", 0), getattr(expr, "col", 0))

    # -- walking ---------------------------------------------------
    def run(self):
        if not self.predicates:
            return
        for fn in (getattr(self.program, "funcs", None) or []):
            self._func(fn)
        for impl in (getattr(self.program, "impls", None) or []):
            for fn in impl.methods:
                self._func(fn)
        for trait in (getattr(self.program, "traits", None) or []):
            for method in trait.methods:
                _name, params, ret, _line, _col, body, _self = method
                if body is not None:
                    self._body(params, ret, body)

    def _func(self, fn):
        if getattr(fn, "is_extern", False) or fn.body is None:
            return
        defaults = getattr(fn, "defaults", None) or []
        for i, (_pname, ptype) in enumerate(fn.params):
            if i < len(defaults) and defaults[i] is not None:
                self._check_site(ptype, defaults[i])
        self._body(fn.params, fn.ret, fn.body)

    def _body(self, params, ret, body):
        outer_ret = self.ret_type
        outer_scopes = self.scopes
        self.ret_type = ret or "void"
        # A nested fn/lambda captures outer immutable constants;
        # a top-level fn starts from the params alone. Callers
        # pass a fresh scope stack for top-level bodies via
        # _func (scopes empty there) and the live stack for
        # lambdas (see _walk), so just push a params scope.
        self.scopes = outer_scopes + [{}]
        for pname, ptype in params:
            self._bind(pname, ptype, None)
        self._walk(body)
        self.scopes = outer_scopes
        self.ret_type = outer_ret

    def _pattern_names(self, pat):
        names = []
        if pat is None:
            return names
        if getattr(pat, "binding", None):
            names.append(pat.binding)
        for _fname, fpat in (getattr(pat, "fields", None) or []):
            names.extend(self._pattern_names(fpat))
            if fpat.kind == "binding" and fpat.value:
                names.append(fpat.value)
        return names

    def _walk(self, node):
        if node is None or isinstance(node, (str, int, float, bool)):
            return
        if isinstance(node, (list, tuple)):
            for item in node:
                self._walk(item)
            return
        if isinstance(node, A.Block):
            self._push()
            for stmt in node.stmts:
                self._walk(stmt)
            self._pop()
            return
        if isinstance(node, A.Let):
            self._walk(node.expr)
            self._check_site(node.ann, node.expr)
            const = None if node.mutable else self._const(node.expr)
            self._bind(node.name, node.ann, const)
            return
        if isinstance(node, A.Assign):
            self._walk(node.expr)
            self._check_site(self._lookup(node.name)[0], node.expr)
            return
        if isinstance(node, A.Return):
            self._walk(node.expr)
            self._check_site(self.ret_type, node.expr)
            return
        if isinstance(node, A.Call):
            self._call(node)
            return
        if isinstance(node, A.Cast):
            self._walk(node.expr)
            self._check_site(node.target, node.expr)
            return
        if isinstance(node, (A.Lambda, A.NestedFn)):
            self._body(node.params, node.ret, node.body)
            return
        if isinstance(node, A.For):
            self._walk(node.expr)
            self._push()
            self._bind(node.name, "", None)
            self._walk(node.body)
            self._pop()
            return
        if isinstance(node, A.Match):
            self._walk(node.expr)
            for pat, arm_body in node.arms:
                self._push()
                for name in self._pattern_names(pat):
                    self._bind(name, "", None)
                self._walk(arm_body)
                self._pop()
            return
        if isinstance(node, A.ComptimeIf):
            # The discarded branch is never checked by the
            # checker; refinement sites there are not checked
            # either (named v1 limit, both compilers).
            return
        # Generic recursion over dataclass fields.
        for value in vars(node).values():
            self._walk(value)

    def _call(self, node):
        fn = self.funcs.get(node.name)
        if fn is not None:
            variadic = getattr(fn, "variadic", -1)
            pos = 0
            for arg in node.args:
                if isinstance(arg, A.NamedArg):
                    for pname, ptype in fn.params:
                        if pname == arg.name:
                            self._check_site(ptype, arg.expr)
                elif isinstance(arg, A.Spread):
                    pass  # pack spread: named v1 limit
                elif variadic >= 0 and pos >= variadic:
                    elem = fn.params[variadic][1]
                    if elem.startswith("[") and elem.endswith("]"):
                        self._check_site(elem[1:-1], arg)
                    pos += 1
                elif pos < len(fn.params):
                    self._check_site(fn.params[pos][1], arg)
                    pos += 1
                else:
                    pos += 1
        for arg in node.args:
            self._walk(arg)


def check_refinement_sites(program, resolved):
    """Reject constant values violating a refinement predicate.

    Runs in the checker after collect_aliases and before
    expand_aliases, so refined spellings still exist.
    """
    _RefineChecker(program, resolved).run()
