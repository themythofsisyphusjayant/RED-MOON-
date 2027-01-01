"""Contracts v1: the tiny prover and the contract analysis.

The prover is deliberately tiny — interval/difference facts only,
no SMT, no dependent types. It discharges a clause (or a bounds /
division check) only when the facts in scope prove it by
difference constraints over terms: variables, len(x), field reads
(s.len, result.ok), index reads (xs[i]) and integer literals,
with +offset forms (x + 3, s.off + i is two terms and widens to
not-proved). Facts come from the caller's own requires, dominating
if/while guards, early-exit guards, for-loop bounds and
let/assign equalities. Soundness rule: widen to "not proved",
never guess "proved" — a not-proved clause stays a runtime check.

The analysis walks every function once (generic templates counted
once; instantiations marked for codegen but not counted), marks
proved Call/Return/Index/BinOp nodes with _contract_proved, and
produces the --dump-contracts counts. The hosted checker mirrors
this file (examples/selfhost_check.fg, contract_* functions);
the two must agree byte-for-byte on dump output and on which
checks are elided.
"""

from . import ast_nodes as A
from .pretty import fmt_expr

INT_MIN = -(2 ** 63)
INT_MAX = 2 ** 63 - 1


def clause_text(expr):
    """Canonical clause text for blame messages: the formatter's
    expression rendering, so the message shows the promise as
    fmt would write it."""
    return fmt_expr(expr)


def requires_msg(display_name, expr, site):
    return (f"contract failed: caller broke requires of "
            f"{display_name} ({clause_text(expr)}) at {site}")


def ensures_msg(display_name, expr):
    return (f"contract failed: {display_name} broke its ensures "
            f"({clause_text(expr)})")


def invariant_msg(struct_name, expr, site):
    return (f"contract failed: invariant of {struct_name} broken "
            f"({clause_text(expr)}) at {site}")


def rewrite_invariant(expr, base, field_names):
    """Copy an invariant clause with bare field names rewritten
    as field reads on `base` (an AST node): balance >= 0 on
    base `a` becomes a.balance >= 0. Purity shapes only."""
    import copy
    if isinstance(expr, A.Var):
        if expr.name in field_names:
            return A.FieldAccess(copy.deepcopy(base), expr.name,
                                 expr.line, expr.col)
        return copy.deepcopy(expr)
    if isinstance(expr, A.BinOp):
        return A.BinOp(expr.op,
                       rewrite_invariant(expr.left, base, field_names),
                       rewrite_invariant(expr.right, base, field_names),
                       expr.line, expr.col)
    if isinstance(expr, A.UnaryOp):
        return A.UnaryOp(expr.op,
                         rewrite_invariant(expr.expr, base, field_names),
                         expr.line, expr.col)
    if isinstance(expr, A.Call):  # len(...) only, by purity
        return A.Call(expr.name,
                      [rewrite_invariant(a, base, field_names)
                       for a in expr.args],
                      expr.line, expr.col)
    if isinstance(expr, A.FieldAccess):
        return A.FieldAccess(
            rewrite_invariant(expr.base, base, field_names),
            expr.field, expr.line, expr.col)
    if isinstance(expr, A.TupleIndex):
        return A.TupleIndex(
            rewrite_invariant(expr.base, base, field_names),
            expr.index, expr.line, expr.col)
    if isinstance(expr, A.Index):
        return A.Index(rewrite_invariant(expr.base, base, field_names),
                       rewrite_invariant(expr.index, base, field_names),
                       expr.line, expr.col)
    return copy.deepcopy(expr)


def display_name(fn):
    """Function name as written (generic specs carry the origin)."""
    return getattr(fn, "contract_origin", None) or fn.name


# ------------------------------------------------------------------
# Old/new v1: old(expr) in ensures snapshots expr's entry value.
# The snapshot is a value copy of a snapshot-safe type (checker
# enforced: scalars and structs/tuples/enums of scalars — a
# shallow copy of an array/str-bearing value would alias mutable
# state, so those are named rejections, not snapshots).
# ------------------------------------------------------------------

def is_old_call(expr):
    return (isinstance(expr, A.Call) and expr.name == "old"
            and len(expr.args) == 1)


def old_exprs(ensures):
    """Distinct old(...) inner expressions of an ensures clause,
    deduplicated by canonical text, first-appearance order.
    These are the entry snapshots codegen emits."""
    out = []
    seen = set()

    def walk(node):
        if is_old_call(node):
            key = clause_text(node.args[0])
            if key not in seen:
                seen.add(key)
                out.append(node.args[0])
            return
        if isinstance(node, (list, tuple)):
            for x in node:
                walk(x)
        elif hasattr(node, "__dict__"):
            for v in vars(node).values():
                if isinstance(v, (list, tuple)) \
                        or hasattr(v, "__dict__"):
                    walk(v)

    if ensures is not None:
        walk(ensures)
    return out


def _expr_vars(expr, out=None):
    if out is None:
        out = set()
    if isinstance(expr, A.Var):
        out.add(expr.name)
    if isinstance(expr, (list, tuple)):
        for x in expr:
            _expr_vars(x, out)
    elif hasattr(expr, "__dict__"):
        for v in vars(expr).values():
            if isinstance(v, (list, tuple)) \
                    or hasattr(v, "__dict__"):
                _expr_vars(v, out)
    return out


def old_is_stable(expr, param_names):
    """expr's value cannot change between entry and return:
    built from parameters by field/tuple reads and arithmetic,
    with no index read (alias element mutation) and no len()
    (push grows the local header). Only then may the prover
    seed old(expr) == expr."""
    if isinstance(expr, A.Index):
        return False
    if isinstance(expr, A.Call):
        return False
    if isinstance(expr, A.Var):
        return expr.name in param_names
    if isinstance(expr, (list, tuple)):
        return all(old_is_stable(x, param_names) for x in expr)
    if hasattr(expr, "__dict__"):
        return all(old_is_stable(v, param_names)
                   for v in vars(expr).values()
                   if isinstance(v, (list, tuple))
                   or hasattr(v, "__dict__"))
    return True


def _subst_applies(expr, subst):
    """A call-site substitution maps one of expr's variables:
    old(param) in a callee ensures then denotes the argument's
    value at the call, i.e. the substituted form itself."""
    if not subst:
        return False
    return bool(_expr_vars(expr) & set(subst))


# ------------------------------------------------------------------
# Terms and linear forms. A form is (term, offset): value =
# term + offset. The constant term is "0". subst maps a parameter
# name (or "len(param)") to a form, and subst_bool maps a name to
# a bool literal.
# ------------------------------------------------------------------

def render_term(expr, subst=None):
    """Syntactic term string for an expression, with parameter
    names substituted by their plain-variable forms."""
    subst = subst or {}
    if isinstance(expr, A.Var):
        form = subst.get(expr.name)
        if form is not None and form[1] == 0 and form[0] != "0":
            return form[0]
        return expr.name
    if isinstance(expr, A.IntLit):
        return str(expr.value)
    if isinstance(expr, A.BoolLit):
        return "true" if expr.value else "false"
    if is_old_call(expr):
        if _subst_applies(expr.args[0], subst):
            return render_term(expr.args[0], subst)
        return "old(" + render_term(expr.args[0], subst) + ")"
    if isinstance(expr, A.FieldAccess):
        if is_old_call(expr.base):
            # old(p).x is old(p.x): the snapshot is a value copy.
            inner = A.FieldAccess(expr.base.args[0], expr.field,
                                  expr.line, expr.col)
            if _subst_applies(inner, subst):
                return render_term(inner, subst)
            return "old(" + render_term(inner, subst) + ")"
        return render_term(expr.base, subst) + "." + expr.field
    if isinstance(expr, A.TupleIndex):
        if is_old_call(expr.base):
            inner = A.TupleIndex(expr.base.args[0], expr.index,
                                 expr.line, expr.col)
            if _subst_applies(inner, subst):
                return render_term(inner, subst)
            return "old(" + render_term(inner, subst) + ")"
        return render_term(expr.base, subst) + "." + str(expr.index)
    if isinstance(expr, A.Index):
        return (render_term(expr.base, subst) + "["
                + render_term(expr.index, subst) + "]")
    if isinstance(expr, A.Call) and expr.name == "len" and len(expr.args) == 1:
        return "len(" + render_term(expr.args[0], subst) + ")"
    if isinstance(expr, A.UnaryOp):
        return expr.op + render_term(expr.expr, subst)
    if isinstance(expr, A.BinOp):
        return ("(" + render_term(expr.left, subst) + " " + expr.op
                + " " + render_term(expr.right, subst) + ")")
    return fmt_expr(expr)


def linear_form(expr, subst=None):
    """(term, offset) for expr, or None when it is not a term
    plus a literal offset."""
    subst = subst or {}
    if isinstance(expr, A.IntLit):
        return ("0", expr.value)
    if isinstance(expr, A.UnaryOp) and expr.op == "-" \
            and not getattr(expr, "resolved", None):
        inner = linear_form(expr.expr, subst)
        if inner is not None and inner[0] == "0":
            return ("0", -inner[1])
        return None
    if isinstance(expr, A.Var):
        if expr.name in subst:
            return subst[expr.name]
        return (expr.name, 0)
    if isinstance(expr, A.Call) and expr.name == "len" and len(expr.args) == 1:
        arg = expr.args[0]
        if isinstance(arg, A.Var) and ("len(" + arg.name + ")") in subst:
            return subst["len(" + arg.name + ")"]
        if isinstance(arg, A.ArrayLit):
            return ("0", len(arg.elems))
        if isinstance(arg, A.StrLit):
            return ("0", len(arg.value))
        return ("len(" + render_term(arg, subst) + ")", 0)
    if is_old_call(expr):
        if _subst_applies(expr.args[0], subst):
            return linear_form(expr.args[0], subst)
        return (render_term(expr, subst), 0)
    if isinstance(expr, (A.FieldAccess, A.TupleIndex, A.Index)):
        return (render_term(expr, subst), 0)
    if isinstance(expr, A.BinOp) and expr.op in ("+", "-") \
            and not getattr(expr, "resolved", None):
        left = linear_form(expr.left, subst)
        right = linear_form(expr.right, subst)
        if left is None or right is None:
            return None
        if expr.op == "+" and right[0] == "0":
            return (left[0], left[1] + right[1])
        if expr.op == "+" and left[0] == "0":
            return (right[0], right[1] + left[1])
        if expr.op == "-" and right[0] == "0":
            return (left[0], left[1] - right[1])
        return None
    return None


def build_subst(params, args):
    """Parameter -> form substitution for a call (or a return,
    with params=[("result", ret)]). Also records len(param) and
    bool-literal bindings."""
    subst = {}
    subst_bool = {}
    for (pname, _pt), arg in zip(params, args, strict=False):
        if arg is None:
            continue
        form = linear_form(arg)
        if form is not None:
            subst[pname] = form
        if isinstance(arg, A.BoolLit):
            subst_bool[pname] = arg.value
        if isinstance(arg, A.ArrayLit):
            subst["len(" + pname + ")"] = ("0", len(arg.elems))
        elif isinstance(arg, A.StrLit):
            subst["len(" + pname + ")"] = ("0", len(arg.value))
        else:
            subst["len(" + pname + ")"] = (
                "len(" + render_term(arg) + ")", 0)
    return subst, subst_bool


# ------------------------------------------------------------------
# Difference constraints. An edge (a, b, c) means a - b <= c.
# ------------------------------------------------------------------

_NEG_OP = {"<": ">=", "<=": ">", ">": "<=", ">=": "<",
           "==": "!=", "!=": "=="}


def _comparison_edges(op, left, right, edges, diseqs):
    """Record left <op> right (forms) as constraint edges."""
    lt, lo = left
    rt, ro = right
    if op == "<":
        edges.append((lt, rt, ro - lo - 1))
    elif op == "<=":
        edges.append((lt, rt, ro - lo))
    elif op == ">":
        edges.append((rt, lt, lo - ro - 1))
    elif op == ">=":
        edges.append((rt, lt, lo - ro))
    elif op == "==":
        edges.append((lt, rt, ro - lo))
        edges.append((rt, lt, lo - ro))
    elif op == "!=":
        diseqs.append((left, right))


def _collect_facts(expr, truth, subst, edges, diseqs, bool_facts):
    # #109: a user eq/cmp is not an arithmetic fact.
    if getattr(expr, "resolved", None):
        return
    if isinstance(expr, A.BinOp) and expr.op == "&&":
        if truth:
            _collect_facts(expr.left, True, subst, edges, diseqs, bool_facts)
            _collect_facts(expr.right, True, subst, edges, diseqs, bool_facts)
        return
    if isinstance(expr, A.BinOp) and expr.op == "||":
        if not truth:
            _collect_facts(expr.left, False, subst, edges, diseqs, bool_facts)
            _collect_facts(expr.right, False, subst, edges, diseqs, bool_facts)
        return
    if isinstance(expr, A.UnaryOp) and expr.op == "!":
        _collect_facts(expr.expr, not truth, subst, edges, diseqs, bool_facts)
        return
    if isinstance(expr, A.BinOp) and expr.op in _NEG_OP:
        op = expr.op if truth else _NEG_OP[expr.op]
        left = linear_form(expr.left, subst)
        right = linear_form(expr.right, subst)
        if left is not None and right is not None:
            _comparison_edges(op, left, right, edges, diseqs)
        return
    if isinstance(expr, (A.Var, A.FieldAccess, A.TupleIndex)) \
            or is_old_call(expr):
        bool_facts.add((render_term(expr, subst), truth))


def _is_operator_expr(expr):
    # #109: never prove a user operator method by
    # arithmetic (eq need not be reflexive).
    return bool(getattr(expr, "resolved", None))


class Prover:
    """Difference-constraint closure over one fact set. Facts are
    (expr, truth, subst) triples; subst may be None."""

    def __init__(self, facts):
        edges = []
        self.diseqs = []
        self.bool_facts = set()
        for expr, truth, subst in facts:
            _collect_facts(expr, truth, subst or {}, edges,
                           self.diseqs, self.bool_facts)
        # len(x) >= 0 is inherent for every len term in play.
        terms = {"0"}
        for a, b, _c in edges:
            terms.add(a)
            terms.add(b)
        for term in terms:
            if term.startswith("len("):
                edges.append(("0", term, 0))
        self.dist = {}
        for a, b, c in edges:
            key = (a, b)
            if key not in self.dist or c < self.dist[key]:
                self.dist[key] = c
        for t in terms:
            self.dist[(t, t)] = min(0, self.dist.get((t, t), 0))
        # Floyd-Warshall over the (small) term set.
        nodes = list(terms)
        for k in nodes:
            for i in nodes:
                dik = self.dist.get((i, k))
                if dik is None:
                    continue
                for j in nodes:
                    dkj = self.dist.get((k, j))
                    if dkj is None:
                        continue
                    cand = dik + dkj
                    if (i, j) not in self.dist or cand < self.dist[(i, j)]:
                        self.dist[(i, j)] = cand
        # A negative cycle means the facts are inconsistent: the
        # program point is dead, so anything is proved there.
        self.inconsistent = any(
            self.dist.get((t, t), 0) < 0 for t in nodes)

    def _le(self, left, right):
        """left <= right (forms) implied by the facts?"""
        if self.inconsistent:
            return True
        lt, lo = left
        rt, ro = right
        if lt == rt:
            return lo <= ro
        bound = self.dist.get((lt, rt))
        return bound is not None and bound <= ro - lo

    def interval(self, form):
        """(lo, hi) bounds for a form; None for an open end."""
        if form is None:
            return (None, None)
        term, off = form
        if term == "0":
            return (off, off)
        hi_edge = self.dist.get((term, "0"))
        lo_edge = self.dist.get(("0", term))
        hi = hi_edge + off if hi_edge is not None else None
        lo = -lo_edge + off if lo_edge is not None else None
        return (lo, hi)

    def _prove_precheck(self, expr):
        if self.inconsistent:
            return True
        if _is_operator_expr(expr):
            return False
        return None

    def prove(self, expr, truth=True, subst=None, subst_bool=None):
        subst = subst or {}
        subst_bool = subst_bool or {}
        pre = self._prove_precheck(expr)
        if pre is not None:
            return pre
        if isinstance(expr, A.BinOp) and expr.op == "&&":
            if truth:
                return (self.prove(expr.left, True, subst, subst_bool)
                        and self.prove(expr.right, True, subst, subst_bool))
            return (self.prove(expr.left, False, subst, subst_bool)
                    or self.prove(expr.right, False, subst, subst_bool))
        if isinstance(expr, A.BinOp) and expr.op == "||":
            if truth:
                return (self.prove(expr.left, True, subst, subst_bool)
                        or self.prove(expr.right, True, subst, subst_bool))
            return (self.prove(expr.left, False, subst, subst_bool)
                    and self.prove(expr.right, False, subst, subst_bool))
        if isinstance(expr, A.UnaryOp) and expr.op == "!":
            return self.prove(expr.expr, not truth, subst, subst_bool)
        if isinstance(expr, A.BoolLit):
            return expr.value == truth
        if isinstance(expr, A.BinOp) and expr.op in _NEG_OP:
            op = expr.op if truth else _NEG_OP[expr.op]
            # Bool equality against a literal / substituted bool.
            for side, other in ((expr.left, expr.right),
                                (expr.right, expr.left)):
                if isinstance(side, A.BoolLit) and (
                        isinstance(other, (A.Var, A.FieldAccess,
                                           A.TupleIndex))
                        or is_old_call(other)):
                    got = self._bool_value(other, subst, subst_bool)
                    if got is not None:
                        return (got == side.value) if op == "==" else \
                            (got != side.value) if op == "!=" else False
            left = linear_form(expr.left, subst)
            right = linear_form(expr.right, subst)
            if left is None or right is None:
                return bool(op == "==" and render_term(expr.left, subst) == render_term(expr.right, subst))
            if op == "<":
                return self._le((left[0], left[1] + 1), right)
            if op == "<=":
                return self._le(left, right)
            if op == ">":
                return self._le((right[0], right[1] + 1), left)
            if op == ">=":
                return self._le(right, left)
            if op == "==":
                return self._le(left, right) and self._le(right, left)
            if op == "!=":
                if self._le((left[0], left[1] + 1), right) or \
                        self._le((right[0], right[1] + 1), left):
                    return True
                # An identical disequality fact proves the goal:
                # b != 0 in scope proves a callee's b != 0 (and a
                # divisor nonzero), even though no interval
                # separation exists. Same term pair and same
                # offset difference, either orientation.
                for dl, dr in self.diseqs:
                    if dl[0] == left[0] and dr[0] == right[0] and \
                            dl[1] - dr[1] == left[1] - right[1]:
                        return True
                    if dl[0] == right[0] and dr[0] == left[0] and \
                            dl[1] - dr[1] == right[1] - left[1]:
                        return True
                return False
            return False
        if isinstance(expr, (A.Var, A.FieldAccess, A.TupleIndex)) \
                or is_old_call(expr):
            got = self._bool_value(expr, subst, subst_bool)
            return got is not None and got == truth
        return False

    def _bool_value(self, expr, subst, subst_bool):
        if isinstance(expr, A.Var) and expr.name in subst_bool:
            return subst_bool[expr.name]
        term = render_term(expr, subst)
        if (term, True) in self.bool_facts:
            return True
        if (term, False) in self.bool_facts:
            return False
        return None


def prove_with_facts(facts, expr, subst=None, subst_bool=None):
    return Prover(facts).prove(expr, True, subst, subst_bool)


def provably_false(expr, subst=None, subst_bool=None):
    """The clause is false under every assignment (used for the
    default-argument check at definition time)."""
    return Prover([]).prove(expr, False, subst, subst_bool)


# ------------------------------------------------------------------
# Counterexample errors v1: when a clause is not proved where
# proof is required (assurance `proved` residue) or is provably
# false as written (default argument vs requires), show concrete
# values WHERE the prover's facts support them. Three honest
# outcomes, never fabricated values:
#   certain  every atom exact-known and the clause false on
#            those values ("counterexample: i = 5, len(xs) = 3")
#   possible values consistent with every fact the prover
#            holds that make the clause false, at least one
#            atom not exact-known ("possible counterexample:
#            ... (consistent with the known facts; the prover
#            cannot rule it out)") — may not be reachable
#   none     the bounded search found nothing ("no
#            counterexample found; not proved")
# Candidates come only from facts and the clause (exact values,
# interval bounds, 0/1/-1, clause literals +-1). The search is
# bounded (<= 6 atoms, <= 50000 assignments, magnitudes
# <= 10^9 so the hosted mirror's int64 arithmetic cannot
# overflow); float/string clauses and non-len/old calls widen
# to "none". Every shown assignment is machine-checked here:
# the clause is evaluated on the values and must be false.
# The hosted checker mirrors this (counterexample_* in
# examples/selfhost_check.fg); messages are byte-identical.
# ------------------------------------------------------------------

_CE_MAX_ATOMS = 6
_CE_MAX_COMBOS = 50000
_CE_MAX_MAG = 1000000000
_CE_NONE = "; no counterexample found; not proved"


def _ce_atoms(clause):
    """(atoms, literals, supported): atoms are [label, expr,
    is_bool] in first-appearance order, deduplicated by label;
    literals are distinct int literals in appearance order."""
    atoms = []
    by_label = {}
    literals = []
    supported = [True]

    def add_atom(expr, is_bool):
        label = render_term(expr)
        if label in by_label:
            if is_bool:
                by_label[label][2] = True
            return
        atom = [label, expr, is_bool]
        by_label[label] = atom
        atoms.append(atom)

    def walk_inner(expr):
        # Index subexpressions inside an atom are atoms of
        # their own (xs[i] shows i too when it is a variable
        # chain); the atom itself is recorded first.
        if isinstance(expr, A.Index):
            walk(expr.index, False)
            walk_inner(expr.base)
        elif isinstance(expr, (A.FieldAccess, A.TupleIndex)):
            walk_inner(expr.base)
        elif isinstance(expr, A.Call):
            for a in expr.args:
                walk_inner(a)

    def walk(expr, bool_ctx):
        if isinstance(expr, A.IntLit):
            if abs(expr.value) > _CE_MAX_MAG:
                supported[0] = False
            elif expr.value not in literals:
                literals.append(expr.value)
            return
        if isinstance(expr, A.BoolLit):
            return
        if isinstance(expr, A.BinOp):
            if expr.op in ("&&", "||"):
                walk(expr.left, True)
                walk(expr.right, True)
            elif expr.op in _NEG_OP:
                lb = isinstance(expr.left, A.BoolLit)
                rb = isinstance(expr.right, A.BoolLit)
                walk(expr.left, rb)
                walk(expr.right, lb)
            elif expr.op in ("+", "-", "*", "/", "%"):
                walk(expr.left, False)
                walk(expr.right, False)
            else:
                supported[0] = False
            return
        if isinstance(expr, A.UnaryOp):
            if expr.op == "!":
                walk(expr.expr, True)
            elif expr.op == "-":
                walk(expr.expr, False)
            else:
                supported[0] = False
            return
        if isinstance(expr, (A.Var, A.FieldAccess, A.TupleIndex,
                             A.Index)):
            add_atom(expr, bool_ctx)
            walk_inner(expr)
            return
        if isinstance(expr, A.Call) and expr.name in ("len", "old") \
                and len(expr.args) == 1:
            add_atom(expr, False)
            walk_inner(expr.args[0])
            return
        supported[0] = False

    walk(clause, True)
    return atoms, literals, supported[0]


def _ce_eval(expr, env):
    """Evaluate a clause on atom values; None when the
    assignment is invalid (div/mod by zero, overflow guard,
    unsupported shape)."""
    if isinstance(expr, A.IntLit):
        return expr.value
    if isinstance(expr, A.BoolLit):
        return expr.value
    if isinstance(expr, (A.Var, A.FieldAccess, A.TupleIndex,
                         A.Index)) or (
            isinstance(expr, A.Call)
            and expr.name in ("len", "old")):
        return env.get(render_term(expr))
    if isinstance(expr, A.UnaryOp):
        v = _ce_eval(expr.expr, env)
        if v is None:
            return None
        if expr.op == "!":
            return not v
        if expr.op == "-":
            return -v
        return None
    if isinstance(expr, A.BinOp):
        if expr.op in ("&&", "||"):
            left = _ce_eval(expr.left, env)
            right = _ce_eval(expr.right, env)
            if left is None or right is None:
                return None
            return bool(left and right) if expr.op == "&&" \
                else bool(left or right)
        left = _ce_eval(expr.left, env)
        right = _ce_eval(expr.right, env)
        if left is None or right is None:
            return None
        if expr.op == "+":
            out = left + right
        elif expr.op == "-":
            out = left - right
        elif expr.op == "*":
            out = left * right
        elif expr.op in ("/", "%"):
            if right == 0:
                return None
            q = abs(left) // abs(right)
            if (left < 0) != (right < 0):
                q = -q
            out = q if expr.op == "/" else left - q * right
        elif expr.op == "<":
            return left < right
        elif expr.op == "<=":
            return left <= right
        elif expr.op == ">":
            return left > right
        elif expr.op == ">=":
            return left >= right
        elif expr.op == "==":
            return left == right
        elif expr.op == "!=":
            return left != right
        else:
            return None
        if abs(out) > 4 * 10 ** 18:
            return None
        return out
    return None


def counterexample_suffix(clause, facts, subst=None,
                          subst_bool=None):
    """The counterexample suffix for one unproved/false clause
    site (see the block comment above)."""
    subst = subst or {}
    subst_bool = subst_bool or {}
    atoms, literals, supported = _ce_atoms(clause)
    if not supported or len(atoms) > _CE_MAX_ATOMS:
        return _CE_NONE
    prover = Prover(facts)
    if prover.inconsistent:
        # Dead program point: the prover proves everything
        # there, so no honest counterexample exists.
        return _CE_NONE
    cand_lists = []
    forms = []
    all_exact = True
    for label, expr, is_bool in atoms:
        known_bool = prover._bool_value(expr, subst, subst_bool)
        if is_bool or known_bool is not None:
            forms.append(None)
            if known_bool is not None:
                cand_lists.append([known_bool])
            else:
                all_exact = False
                cand_lists.append([False, True])
            continue
        form = linear_form(expr, subst)
        forms.append(form)
        lo, hi = prover.interval(form)
        if form is not None and form[0].startswith("len("):
            lo = 0 if lo is None else max(lo, 0)
        if lo is not None and hi is not None and lo == hi:
            if abs(lo) > _CE_MAX_MAG:
                return _CE_NONE
            cand_lists.append([lo])
            continue
        all_exact = False
        cands = {0, 1, -1}
        if lo is not None and abs(lo) <= _CE_MAX_MAG:
            cands.add(lo)
        if hi is not None and abs(hi) <= _CE_MAX_MAG:
            cands.add(hi)
        for lit in literals[:8]:
            cands.update((lit - 1, lit, lit + 1))
        cand_lists.append(sorted(
            v for v in cands
            if (lo is None or v >= lo) and (hi is None or v <= hi)))
        if not cand_lists[-1]:
            return _CE_NONE

    def consistent(values):
        # Pairwise difference constraints and disequalities
        # over the shown atoms: a possible counterexample must
        # respect every fact the prover holds.
        for i, form_i in enumerate(forms):
            if form_i is None:
                continue
            for j, form_j in enumerate(forms):
                if form_j is None:
                    continue
                bound = prover.dist.get((form_i[0], form_j[0]))
                if bound is not None and (
                        (values[i] - form_i[1])
                        - (values[j] - form_j[1])) > bound:
                    return False
        for dl, dr in prover.diseqs:
            li = lj = None
            for k, form in enumerate(forms):
                if form is not None and form[0] == dl[0] and li is None:
                    li = k
                if form is not None and form[0] == dr[0] and lj is None:
                    lj = k
            if li is not None and lj is not None and (
                    values[li] - forms[li][1] + dl[1]
                    == values[lj] - forms[lj][1] + dr[1]):
                return False
        return True

    # Bounded product search, atom order, candidates ascending
    # (bool false before true): deterministic in both compilers.
    n = len(atoms)
    idx = [0] * n
    combos = 0
    while True:
        if combos >= _CE_MAX_COMBOS:
            return _CE_NONE
        combos += 1
        values = [cand_lists[k][idx[k]] for k in range(n)]
        if consistent(values):
            env = {atoms[k][0]: values[k] for k in range(n)}
            if _ce_eval(clause, env) is False:
                shown = ", ".join(
                    f"{atoms[k][0]} = "
                    f"{'true' if values[k] is True else 'false' if values[k] is False else values[k]}"
                    for k in range(n))
                if all_exact:
                    if not shown:
                        return ("; counterexample: the clause is "
                                "false as written")
                    return f"; counterexample: {shown}"
                return (f"; possible counterexample: {shown} "
                        f"(consistent with the known facts; the "
                        f"prover cannot rule it out)")
        # Advance the odometer (last atom fastest).
        pos = n - 1
        while pos >= 0:
            idx[pos] += 1
            if idx[pos] < len(cand_lists[pos]):
                break
            idx[pos] = 0
            pos -= 1
        if pos < 0:
            return _CE_NONE


def requires_interval_facts(expr):
    """(var, lo, hi) intervals a requires clause proves about its
    parameters, for seeding codegen's overflow facts. Only plain
    variable terms with a literal bound on at least one side."""
    if expr is None:
        return []
    prover = Prover([(expr, True, None)])
    out = []
    seen = set()
    for (a, b) in prover.dist:
        for term in (a, b):
            if term == "0" or term in seen:
                continue
            if not all(ch.isalnum() or ch == "_" for ch in term):
                continue
            seen.add(term)
            lo, hi = prover.interval((term, 0))
            if lo is not None or hi is not None:
                out.append((term, lo, hi))
    return out


# ------------------------------------------------------------------
# Analysis: walk functions, mark proved nodes, count dump sites.
# ------------------------------------------------------------------

def _root_var(expr):
    while isinstance(expr, (A.FieldAccess, A.TupleIndex, A.Index)):
        expr = expr.base
    return expr.name if isinstance(expr, A.Var) else None


_SCALAR_TYPES = (int, float, str, bool, type(None))
_ASSIGN_NAME_NODES = (A.Assign, A.Let, A.For, A.NamedExpr)
_SEQ_TYPES = (list, tuple)


def _record_assigned_target(node, nt, out):
    if nt in _ASSIGN_NAME_NODES:
        out.add(node.name)
    elif nt is A.IndexAssign:
        root = _root_var(node.base)
        if root:
            out.add(root)
    elif nt is A.FieldAssign:
        root = _root_var(node.target)
        if root:
            out.add(root)
    elif nt is A.Call and node.name == "push" and node.args:
        root = _root_var(node.args[0])
        if root:
            out.add(root)


def _assigned_vars(node, out=None):
    if out is None:
        out = set()
    nt = type(node)
    if nt in _SCALAR_TYPES:
        return out
    if nt in _SEQ_TYPES:
        for x in node:
            _assigned_vars(x, out)
        return out
    _record_assigned_target(node, nt, out)
    d = getattr(node, "__dict__", None)
    if d is not None:
        for v in d.values():
            if type(v) not in _SCALAR_TYPES:
                _assigned_vars(v, out)
    return out


_LEAF_EXPR_TYPES = frozenset((A.Var, A.IntLit, A.FloatLit, A.StrLit, A.BoolLit))


def _has_call_dict(node):
    d = getattr(node, "__dict__", None)
    if d is not None:
        for v in d.values():
            if type(v) not in _SCALAR_TYPES and _has_call(v):
                return True
    return False


def _has_call(node):
    nt = type(node)
    if nt in _SCALAR_TYPES or nt in _LEAF_EXPR_TYPES:
        return False
    if nt is A.BinOp:
        return _has_call(node.left) or _has_call(node.right)
    if nt is A.UnaryOp:
        return _has_call(node.expr)
    if nt is list or nt is tuple:
        return any(_has_call(x) for x in node)
    if nt is A.Call:
        if node.name in ("len", "old"):
            return any(_has_call(a) for a in node.args)
        return True
    if nt is A.MethodCall or nt is A.IndirectCall:
        return True
    return _has_call_dict(node)


def _fact_vars(expr, subst, out=None):
    if out is None:
        out = set()
    et = type(expr)
    if et in _SCALAR_TYPES:
        return out
    if et is list or et is tuple:
        for x in expr:
            _fact_vars(x, subst, out)
        return out
    if et is A.Var:
        form = (subst or {}).get(expr.name)
        if form is not None:
            root = form[0].split(".")[0].split("[")[0]
            if root.startswith("len("):
                root = root[4:].split(".")[0].split("[")[0].split(")")[0]
            out.add(root)
        else:
            out.add(expr.name)
        return out
    d = getattr(expr, "__dict__", None)
    if d is not None:
        for v in d.values():
            if type(v) not in _SCALAR_TYPES:
                _fact_vars(v, subst, out)
    return out


def _fact_has_len_or_field(expr):
    et = type(expr)
    if et in _SCALAR_TYPES:
        return False
    if et is list or et is tuple:
        for x in expr:
            if _fact_has_len_or_field(x):
                return True
        return False
    if et is A.FieldAccess:
        return True
    if et is A.Call and expr.name == "len":
        return True
    d = getattr(expr, "__dict__", None)
    if d is not None:
        for v in d.values():
            if type(v) not in _SCALAR_TYPES and _fact_has_len_or_field(v):
                return True
    return False


def _call_arg_roots(node):
    """Place roots passed to a call anywhere in `node`: a mut
    (inout) argument can rebind/shrink the root, so facts
    mentioning it die after the subexpression evaluates.
    Conservative, like loopproof._call_arg_roots: every
    non-len/old call counts."""
    roots = set()

    def rec(n):
        if isinstance(n, (list, tuple)):
            for x in n:
                rec(x)
            return
        if not hasattr(n, "__dict__"):
            return
        if isinstance(n, A.Call):
            if n.name not in ("len", "old"):
                for a in n.args:
                    r = _root_var(a)
                    if r:
                        roots.add(r)
        elif isinstance(n, A.MethodCall):
            for a in [n.base] + list(n.args):
                r = _root_var(a)
                if r:
                    roots.add(r)
        elif isinstance(n, A.IndirectCall):
            for a in n.args:
                r = _root_var(a)
                if r:
                    roots.add(r)
        for v in vars(n).values():
            if type(v) not in _SCALAR_TYPES:
                rec(v)

    rec(node)
    return roots


def _drop_after(facts, node):
    """Facts surviving subexpression `node`: drop those a
    call inside it invalidates. With no facts live the
    subtree scans (_call_arg_roots / _has_call) cannot
    change anything, and running them per nested
    subexpression is quadratic on deeply nested calls
    (fuzz seed 189); skip them. Hosted mirror:
    contract_drop_after in selfhost_check."""
    if not facts:
        return facts
    return _drop_facts(facts, _call_arg_roots(node),
                       _has_call(node))


def _drop_facts(facts, assigned, call_invalidates):
    out = []
    for expr, truth, subst in facts:
        if assigned and _fact_vars(expr, subst) & assigned:
            continue
        if call_invalidates and _fact_has_len_or_field(expr):
            continue
        out.append((expr, truth, subst))
    return out


def _stmt_exits(stmt):
    if isinstance(stmt, A.Return):
        return True
    if isinstance(stmt, A.Block):
        return bool(stmt.stmts) and _stmt_exits(stmt.stmts[-1])
    if isinstance(stmt, A.ExprStmt) and isinstance(stmt.expr, A.Call):
        return stmt.expr.name in ("fail", "fail_compile")
    if isinstance(stmt, A.If):
        return (stmt.els is not None and _stmt_exits(stmt.then)
                and _stmt_exits(stmt.els))
    if isinstance(stmt, A.Match):
        return bool(stmt.arms) and all(
            _stmt_exits(body) for _pat, body in stmt.arms)
    return False


class ContractAnalysis:
    def __init__(self, program):
        self.program = program
        self.funcs = {fn.name: fn for fn in program.funcs}
        # Invariants v1: struct registry, per-struct site counts
        # [proved, runtime] in declaration order, and the
        # variable-type tracker that finds assignment sites.
        self.structs = {sd.name: sd for sd in
                        (getattr(program, "structs", None) or [])}
        self.inv_order = [sd for sd in
                          (getattr(program, "structs", None) or [])
                          if getattr(sd, "invariant", None) is not None]
        self.inv_counts = {sd.name: [0, 0] for sd in self.inv_order}
        self._types = {}
        # name -> [requires_proved, requires_runtime,
        #          ensures_proved, ensures_runtime]
        self.counts = {}
        # Counterexamples v1: name -> {"requires": suffix,
        # "ensures": suffix} for the FIRST counted runtime-
        # residue site of each clause, for assurance errors.
        self.residue = {}
        self.order = []
        for fn in program.funcs:
            if getattr(fn, "type_params", None) or \
                    not getattr(fn, "contract_origin", None):
                if (getattr(fn, "requires", None) is not None
                        or getattr(fn, "ensures", None) is not None) \
                        and fn.name not in self.counts:
                    self.counts[fn.name] = [0, 0, 0, 0]
                    self.order.append(fn)

    def run(self):
        for fn in self.program.funcs:
            if getattr(fn, "is_extern", False) or fn.body is None:
                continue
            self._walk_fn(fn)
        return self

    def dump_lines(self):
        lines = []
        for fn in self.order:
            rp, rr, ep, er = self.counts[fn.name]
            if fn.requires is not None:
                lines.append(
                    f"fn {fn.name} requires: PROVED at {rp} call "
                    f"sites, RUNTIME at {rr}")
            if fn.ensures is not None:
                lines.append(
                    f"fn {fn.name} ensures: PROVED at {ep} return "
                    f"sites, RUNTIME at {er}")
        for sd in self.inv_order:
            p, r = self.inv_counts[sd.name]
            lines.append(
                f"struct {sd.name} invariant: PROVED at {p} "
                f"sites, RUNTIME at {r}")
        return lines

    # -- walking ---------------------------------------------------

    def _counted(self, fn):
        return not getattr(fn, "contract_origin", None)

    def _walk_fn(self, fn):
        facts = []
        if getattr(fn, "requires", None) is not None:
            facts.append((fn.requires, True, None))
        # Invariants v1: a parameter of invariant-struct type
        # carries the invariant as a fact (checked at
        # construction / field assignment by the caller side).
        self._types = {n: t for n, t in fn.params}
        for pname, ptype in fn.params:
            fact = self._inv_fact(
                ptype, A.Var(pname, fn.line, fn.col))
            if fact is not None:
                facts.append(fact)
        # Old/new v1: a stable snapshot equals its expression
        # at every point (params immutable, field reads of a
        # struct param cannot change). Index/len snapshots get
        # no such fact: alias mutation and push change them.
        if getattr(fn, "ensures", None) is not None:
            param_names = {n for n, _t in fn.params}
            for inner in old_exprs(fn.ensures):
                if old_is_stable(inner, param_names):
                    eq = A.BinOp(
                        "==",
                        A.Call("old", [inner], inner.line,
                               inner.col),
                        inner, inner.line, inner.col)
                    facts.append((eq, True, None))
        self._walk_block(fn.body, facts, fn, self._counted(fn))

    def _walk_block(self, block, facts, fn, counted):
        saved_types = self._types
        self._types = dict(saved_types)
        for stmt in block.stmts:
            facts = self._walk_stmt(stmt, facts, fn, counted)
        self._types = saved_types
        return facts

    # -- invariants v1 helpers ------------------------------------

    def _inv_sd(self, type_name):
        sd = self.structs.get(type_name)
        if sd is not None and getattr(sd, "invariant", None) is not None:
            return sd
        return None

    def _inv_fact(self, type_name, base):
        sd = self._inv_sd(type_name)
        if sd is None:
            return None
        return (rewrite_invariant(sd.invariant, base,
                                  {f for f, _t in sd.fields}),
                True, None)

    def _count_inv(self, name, proved, counted):
        if counted and name in self.inv_counts:
            self.inv_counts[name][0 if proved else 1] += 1

    def _field_type(self, base_type, field):
        base = (base_type or "").split("<")[0]
        sd = self.structs.get(base)
        if sd is None:
            return ""
        return dict(sd.fields).get(field, "")

    def _expr_type(self, expr):
        """Tracker type inference: only the shapes that can
        bind an invariant struct (or lead to one by field /
        index). Unknown is "" — the site then stays a runtime
        check from codegen, uncounted (named limit)."""
        if isinstance(expr, A.Var):
            return self._types.get(expr.name, "")
        if isinstance(expr, A.StructLit):
            return expr.name
        if isinstance(expr, A.FieldAccess):
            return self._field_type(self._expr_type(expr.base),
                                    expr.field)
        if isinstance(expr, A.Index):
            bt = self._expr_type(expr.base)
            if bt.startswith("[") and bt.endswith("]"):
                inner = bt[1:-1]
                return inner.split(";")[0].strip()
            return ""
        if isinstance(expr, A.Call):
            if expr.name == "len":
                return "int"
            callee = self.funcs.get(expr.name)
            return callee.ret if callee is not None else ""
        if isinstance(expr, A.MethodCall):
            return self._method_call_type(expr)
        if isinstance(expr, A.ArrayLit):
            if expr.elems:
                return "[" + self._expr_type(expr.elems[0]) + "]"
            return ""
        if isinstance(expr, A.Cast):
            return expr.target
        if isinstance(expr, A.NamedArg):
            return self._expr_type(expr.expr)
        if isinstance(expr, A.IntLit):
            return "int"
        if isinstance(expr, A.FloatLit):
            return "float"
        if isinstance(expr, A.StrLit):
            return "str"
        if isinstance(expr, A.BoolLit):
            return "bool"
        return ""

    def _method_call_type(self, expr):
        """Return type of a method call: a direct fn-field
        call carries its fn type (stamped by the checker);
        a real/extension method resolves through funcs."""
        ft = getattr(expr, "fn_type", None)
        if ft:
            from .fntypes import fn_parts
            parts = fn_parts(ft)
            return parts[1] if parts else ""
        bt = self._expr_type(expr.base)
        resolved = getattr(expr, "resolved", None)
        callee = self.funcs.get(
            resolved or (bt + "__" + expr.method))
        return callee.ret if callee is not None else ""

    def _prefix_types(self, node):
        """[(depth, node, type)] for a Var-rooted field chain:
        depth 0 is the root variable, depth d the d-th field
        access. None when the chain does not start at a
        variable."""
        chain = []
        cur = node
        while isinstance(cur, A.FieldAccess):
            chain.append(cur)
            cur = cur.base
        if not isinstance(cur, A.Var):
            return None
        chain.reverse()
        out = [(0, cur, self._types.get(cur.name, ""))]
        for depth, fa in enumerate(chain, 1):
            out.append((depth, fa,
                        self._field_type(out[-1][2], fa.field)))
        return out

    def _walk_stmt(self, stmt, facts, fn, counted):
        handler = _CONTRACT_STMT_HANDLERS.get(type(stmt))
        if handler is not None:
            return handler(self, stmt, facts, fn, counted)
        self._walk_generic(stmt, facts, fn, counted)
        return _drop_facts(facts, _assigned_vars(stmt), _has_call(stmt))

    def _walk_stmt_block(self, stmt, facts, fn, counted):
        return self._walk_block(stmt, facts, fn, counted)


    def _walk_stmt_scope(self, stmt, facts, fn, counted):
        return self._walk_block(stmt.body, facts, fn, counted)


    def _walk_stmt_if(self, stmt, facts, fn, counted):
        self._walk_expr(stmt.cond, facts, fn, counted)
        then_facts = facts + [(stmt.cond, True, None)]
        self._walk_block(stmt.then, then_facts, fn, counted)
        if stmt.els is not None:
            else_facts = facts + [(stmt.cond, False, None)]
            self._walk_block(stmt.els, else_facts, fn, counted)
        assigned = _assigned_vars(stmt.then)
        if stmt.els is not None:
            assigned |= _assigned_vars(stmt.els)
        called = _has_call(stmt.then) or (
            stmt.els is not None and _has_call(stmt.els))
        after = _drop_facts(facts, assigned, called)
        if stmt.els is None and _stmt_exits(stmt.then):
            after = after + [(stmt.cond, False, None)]
        elif stmt.els is not None and _stmt_exits(stmt.els) \
                and not _stmt_exits(stmt.then):
            after = after + [(stmt.cond, True, None)]
        return after


    def _walk_stmt_while(self, stmt, facts, fn, counted):
        self._walk_expr(stmt.cond, facts, fn, counted)
        assigned = _assigned_vars(stmt.body)
        body_facts = _drop_facts(facts, assigned, False)
        body_facts = body_facts + [(stmt.cond, True, None)]
        self._walk_block(stmt.body, body_facts, fn, counted)
        after = _drop_facts(facts, assigned, _has_call(stmt.body))
        return after + [(stmt.cond, False, None)]


    def _walk_stmt_for(self, stmt, facts, fn, counted):
        self._walk_expr(stmt.expr, facts, fn, counted)
        iter_t = self._expr_type(stmt.expr)
        if iter_t.startswith("[") and iter_t.endswith("]"):
            self._types[stmt.name] = \
                iter_t[1:-1].split(";")[0].strip()
        assigned = _assigned_vars(stmt.body) | {stmt.name}
        body_facts = _drop_facts(facts, assigned, False)
        body_facts = body_facts + self._for_facts(stmt)
        self._walk_block(stmt.body, body_facts, fn, counted)
        return _drop_facts(facts, assigned, _has_call(stmt.body))


    def _walk_stmt_match(self, stmt, facts, fn, counted):
        self._walk_expr(stmt.expr, facts, fn, counted)
        assigned = set()
        called = False
        for _pat, body in stmt.arms:
            saved_types = self._types
            self._types = dict(saved_types)
            if getattr(_pat, "binding", None):
                self._types.pop(_pat.binding, None)
            for _fname, _fp in (getattr(_pat, "fields", None)
                                or []):
                if getattr(_fp, "kind", None) == "binding":
                    self._types.pop(_fp.value, None)
            self._walk_block(body, list(facts), fn, counted)
            self._types = saved_types
            assigned |= _assigned_vars(body)
            called = called or _has_call(body)
        return _drop_facts(facts, assigned, called)


    def _walk_stmt_spawn(self, stmt, facts, fn, counted):
        for arg in stmt.call.args:
            self._walk_expr(arg, facts, fn, counted)
        return _drop_facts(facts, set(), True)


    def _walk_stmt_defer(self, stmt, facts, fn, counted):
        # The deferred call runs at block exit, not here: its
        # requires is always runtime-checked (guard facts at
        # the defer statement may not hold at exit).
        call = stmt.call
        if isinstance(call, A.Call):
            for arg in call.args:
                self._walk_expr(arg, facts, fn, counted)
            self._count_call(call, counted, proved=False)
            callee = self.funcs.get(call.name)
            if counted and callee is not None and getattr(
                    callee, "requires", None) is not None:
                resolved = self._resolved_args(call, callee)
                if resolved is not None:
                    subst, subst_bool = build_subst(
                        callee.params, resolved)
                else:
                    subst, subst_bool = {}, {}
                # Guard facts may not hold at block exit:
                # the suffix uses no facts (possible, never
                # certain from here).
                self._record_residue(
                    display_name(callee), "requires",
                    callee.requires, [], subst, subst_bool)
        else:
            self._walk_expr(call, facts, fn, counted)
        return facts


    def _walk_stmt_return(self, stmt, facts, fn, counted):
        extra = []
        if stmt.expr is not None:
            self._walk_expr(stmt.expr, facts, fn, counted)
            extra = self._return_call_ensures(stmt.expr)
        if fn is not None and getattr(fn, "ensures", None) is not None:
            subst, subst_bool = build_subst(
                [("result", fn.ret)], [stmt.expr])
            proved = prove_with_facts(
                facts + extra, fn.ensures, subst, subst_bool)
            if proved:
                stmt._contract_proved = True
            if counted:
                slot = self.counts[display_name(fn)]
                slot[2 if proved else 3] += 1
                if not proved:
                    self._record_residue(
                        display_name(fn), "ensures",
                        fn.ensures, facts + extra,
                        subst, subst_bool)
        return facts


    def _walk_stmt_let(self, stmt, facts, fn, counted):
        self._walk_expr(stmt.expr, facts, fn, counted)
        after = _drop_facts(facts, {stmt.name}, _has_call(stmt.expr))
        # x = x + 1 must not add the inconsistent equality
        # x == x + 1 (it would prove anything); same for a
        # shadowing let whose rhs reads the outer x.
        if (linear_form(stmt.expr) is not None
                and stmt.name not in _fact_vars(stmt.expr, None)):
            eq = A.BinOp("==", A.Var(stmt.name, stmt.line, stmt.col),
                         stmt.expr, stmt.line, stmt.col)
            after = after + [(eq, True, None)]
        if isinstance(stmt.expr, (A.ArrayLit, A.StrLit)):
            n = len(stmt.expr.elems) if isinstance(
                stmt.expr, A.ArrayLit) else len(stmt.expr.value)
            eq = A.BinOp(
                "==",
                A.Call("len", [A.Var(stmt.name, stmt.line,
                                     stmt.col)],
                       stmt.line, stmt.col),
                A.IntLit(n, stmt.line, stmt.col),
                stmt.line, stmt.col)
            after = after + [(eq, True, None)]
        # Invariants v1: track the binding type; a value of
        # invariant-struct type carries the invariant as a
        # fact from here (construction was checked, or the
        # value is valid by induction).
        if isinstance(stmt, A.Let):
            bind_t = stmt.ann or self._expr_type(stmt.expr)
            if bind_t:
                self._types[stmt.name] = bind_t
            else:
                self._types.pop(stmt.name, None)
        else:
            bind_t = self._types.get(stmt.name, "")
        fact = self._inv_fact(
            bind_t, A.Var(stmt.name, stmt.line, stmt.col))
        if fact is not None:
            after = after + [fact]
        return after


    def _walk_stmt_field_assign(self, stmt, facts, fn, counted):
        # Invariants v1: after the assignment, every
        # struct-typed container prefix of the target path
        # is re-checked (innermost first in codegen). A
        # site is proved from facts not mentioning the root
        # plus the assigned-field equality.
        self._walk_expr(stmt.expr, facts, fn, counted)
        prefixes = self._prefix_types(stmt.target)
        root = _root_var(stmt.target)
        if prefixes is None or root is None:
            return _drop_facts(facts, _assigned_vars(stmt),
                               _has_call(stmt))
        containers = prefixes[:-1]
        base_facts = _drop_facts(facts, {root}, False)
        # The equality target == rhs is only sound when
        # rhs does not read the root: a.balance =
        # a.balance - 8 would otherwise give the prover
        # the inconsistent fact a.balance ==
        # a.balance - 8, which proves anything.
        if (linear_form(stmt.expr) is not None
                and root not in _fact_vars(stmt.expr, None)):
            import copy
            eq = A.BinOp("==", copy.deepcopy(stmt.target),
                         stmt.expr, stmt.line, stmt.col)
            base_facts = base_facts + [(eq, True, None)]
        for depth, node, ptype in containers:
            sd = self._inv_sd(ptype)
            if sd is None:
                continue
            goal = rewrite_invariant(
                sd.invariant, node, {f for f, _t in sd.fields})
            proved = prove_with_facts(base_facts, goal)
            if proved:
                proved_depths = getattr(
                    stmt, "_inv_proved_depths", None)
                if proved_depths is None:
                    proved_depths = set()
                    stmt._inv_proved_depths = proved_depths
                proved_depths.add(depth)
            self._count_inv(sd.name, proved, counted)
        after = _drop_facts(facts, {root}, _has_call(stmt.expr))
        for depth, node, ptype in containers:
            fact = self._inv_fact(ptype, node)
            if fact is not None:
                after = after + [fact]
        return after


    def _walk_stmt_index_assign(self, stmt, facts, fn, counted):
        # Invariants v1: a.items[i] = v mutates through the
        # field, so the container structs are re-checked
        # (always runtime in v1, never elided).
        self._walk_expr(stmt.base.index, facts, fn, counted)
        self._walk_expr(stmt.expr, facts, fn, counted)
        chain = stmt.base.base
        prefixes = self._prefix_types(chain) \
            if isinstance(chain, (A.Var, A.FieldAccess)) else None
        root = _root_var(chain)
        if prefixes is None or root is None:
            return _drop_facts(facts, _assigned_vars(stmt),
                               _has_call(stmt))
        for depth, node, ptype in prefixes:
            sd = self._inv_sd(ptype)
            if sd is not None:
                self._count_inv(sd.name, False, counted)
        after = _drop_facts(facts, {root}, _has_call(stmt))
        for depth, node, ptype in prefixes:
            fact = self._inv_fact(ptype, node)
            if fact is not None:
                after = after + [fact]
        return after


    def _for_facts(self, stmt):
        var = A.Var(stmt.name, stmt.line, stmt.col)
        line, col = stmt.line, stmt.col
        facts = []
        expr = stmt.expr
        if isinstance(expr, A.RangeLit):
            facts.append((A.BinOp(">=", var, expr.start, line, col),
                          True, None))
            facts.append((A.BinOp("<", var, expr.end, line, col),
                          True, None))
        elif isinstance(expr, A.Call) and expr.name == "range" \
                and len(expr.args) == 2:
            facts.append((A.BinOp(">=", var, expr.args[0], line, col),
                          True, None))
            facts.append((A.BinOp("<", var, expr.args[1], line, col),
                          True, None))
        else:
            zero = A.IntLit(0, line, col)
            facts.append((A.BinOp(">=", var, zero, line, col), True, None))
            length = A.Call("len", [expr], line, col)
            facts.append((A.BinOp("<", var, length, line, col), True, None))
        return facts

    def _return_call_ensures(self, expr):
        """`return f(args);` — f's ensures is a fact about the
        returned value, with result/params substituted."""
        if not isinstance(expr, A.Call):
            return []
        callee = self.funcs.get(expr.name)
        if callee is None or getattr(callee, "ensures", None) is None:
            return []
        resolved = self._resolved_args(expr, callee)
        if resolved is None:
            return []
        subst, _sb = build_subst(
            list(callee.params) + [("result", callee.ret)],
            list(resolved) + [expr])
        # result maps to the call term itself; the goal's result
        # form is the same term, so equalities chain through it.
        subst["result"] = (render_term(expr), 0)
        return [(callee.ensures, True, subst)]

    def _resolved_args(self, call, callee):
        return A.resolve_call_args(
            call.args, callee.params,
            getattr(callee, "defaults", None),
            getattr(callee, "variadic", -1), call.line, call.col)

    def _record_residue(self, name, kind, clause, facts,
                        subst, subst_bool):
        """Counterexamples v1: keep the first counted runtime
        site's counterexample suffix per clause."""
        slot = self.residue.setdefault(name, {})
        if kind not in slot:
            slot[kind] = counterexample_suffix(
                clause, facts, subst, subst_bool)

    def _count_call(self, call, counted, proved):
        callee = self.funcs.get(call.name)
        if callee is None or getattr(callee, "requires", None) is None:
            return
        if counted:
            slot = self.counts[display_name(callee)]
            slot[0 if proved else 1] += 1

    def _walk_expr_seq(self, exprs, facts, fn, counted):
        """Walk subexpressions in evaluation (left-to-right)
        order, threading facts: after each subexpression, a
        call inside it invalidates len/field facts and facts
        mentioning a call-argument root for the siblings that
        evaluate later. Without this, println(shrink(a), a[i])
        proved a[i] from the stale len(a) fact and read out of
        bounds. Returns the facts after the sequence."""
        for e in exprs:
            self._walk_expr(e, facts, fn, counted)
            facts = _drop_after(facts, e)
        return facts

    def _walk_generic(self, node, facts, fn, counted):
        if isinstance(node, (list, tuple)):
            for x in node:
                self._walk_generic(x, facts, fn, counted)
                facts = _drop_after(facts, x)
        elif hasattr(node, "__dict__"):
            if isinstance(node, (A.Call, A.MethodCall, A.IndirectCall,
                                 A.Index, A.BinOp, A.Lambda,
                                 A.StructLit)):
                self._walk_expr(node, facts, fn, counted)
                return
            for v in vars(node).values():
                if isinstance(v, (list, tuple)) \
                        or hasattr(v, "__dict__"):
                    self._walk_generic(v, facts, fn, counted)
                    facts = _drop_after(facts, v)

    def _walk_expr(self, expr, facts, fn, counted):
        if expr is None:
            return
        if isinstance(expr, A.Lambda):
            # Captures carry no facts in v1; calls inside still
            # count, returns are the lambda's own (fn=None, so a
            # lambda return is never an ensures site).
            # Invariants v1: lambda parameters of invariant
            # type carry the invariant fact, like fn params.
            saved_types = self._types
            self._types = dict(saved_types)
            lam_facts = []
            for pname, ptype in expr.params:
                self._types[pname] = ptype
                fact = self._inv_fact(
                    ptype, A.Var(pname, expr.line, expr.col))
                if fact is not None:
                    lam_facts.append(fact)
            self._walk_block(expr.body, lam_facts, None, counted)
            self._types = saved_types
            return
        if isinstance(expr, A.StructLit):
            # Invariants v1: construction site. Field values
            # substitute for the field names in the clause.
            facts = self._walk_expr_seq(
                [fexpr for _fname, fexpr in expr.fields],
                facts, fn, counted)
            sd = self._inv_sd(expr.name)
            if sd is not None:
                provided = dict(expr.fields)
                args = [provided.get(f) for f, _t in sd.fields]
                subst, subst_bool = build_subst(sd.fields, args)
                proved = prove_with_facts(
                    facts, sd.invariant, subst, subst_bool)
                if proved:
                    expr._inv_proved = True
                self._count_inv(sd.name, proved, counted)
            return
        if isinstance(expr, A.Call):
            if expr.name == "try_call":
                self._walk_expr_seq(expr.args[1:], facts, fn,
                                    counted)
                return
            facts = self._walk_expr_seq(expr.args, facts, fn,
                                        counted)
            callee = self.funcs.get(expr.name)
            if callee is not None and \
                    getattr(callee, "requires", None) is not None:
                resolved = self._resolved_args(expr, callee)
                proved = False
                if resolved is not None:
                    subst, subst_bool = build_subst(
                        callee.params, resolved)
                    proved = prove_with_facts(
                        facts, callee.requires, subst, subst_bool)
                if proved:
                    expr._contract_proved = True
                self._count_call(expr, counted, proved)
                if counted and not proved:
                    if resolved is None:
                        subst, subst_bool = {}, {}
                    self._record_residue(
                        display_name(callee), "requires",
                        callee.requires, facts, subst, subst_bool)
            return
        if isinstance(expr, A.Index):
            facts = self._walk_expr_seq(
                [expr.base, expr.index], facts, fn, counted)
            prover = Prover(facts)
            idx = linear_form(expr.index)
            length = ("len(" + render_term(expr.base) + ")", 0)
            if idx is not None \
                    and prover.prove(
                        A.BinOp(">=", expr.index,
                                A.IntLit(0, expr.line, expr.col),
                                expr.line, expr.col)) \
                    and prover._le((idx[0], idx[1] + 1), length):
                expr._contract_proved = True
            return
        if isinstance(expr, A.BinOp):
            facts = self._walk_expr_seq(
                [expr.left, expr.right], facts, fn, counted)
            if expr.op in ("/", "%"):
                prover = Prover(facts)
                divisor = linear_form(expr.right)
                dividend = linear_form(expr.left)
                if divisor is not None and prover.prove(
                        A.BinOp("!=", expr.right,
                                A.IntLit(0, expr.line, expr.col),
                                expr.line, expr.col)):
                    # Plain C division also traps on INT_MIN / -1;
                    # elide only when that corner is proved away
                    # too. b != 0 alone keeps forge_div (named v1
                    # limit: the div-zero check inside it is not
                    # separable from the overflow corner).
                    corner = prover.prove(
                        A.BinOp("!=", expr.right,
                                A.IntLit(-1, expr.line, expr.col),
                                expr.line, expr.col))
                    if not corner and dividend is not None:
                        lo, _hi = prover.interval(dividend)
                        corner = lo is not None and lo > INT_MIN
                    if corner:
                        expr._contract_proved = True
            return
        # Generic expression: recurse into child expressions
        # in field order, threading facts between siblings.
        children = []
        for v in vars(expr).values():
            if isinstance(v, (list, tuple)):
                children.extend(
                    x for x in v if hasattr(x, "__dict__"))
            elif hasattr(v, "__dict__"):
                children.append(v)
        self._walk_expr_seq(children, facts, fn, counted)


def result_in_body_error(fn):
    """'result' used in a contracted function's body is a named
    error (it names the return value in ensures only). A local
    binding named result (let/for/match/lambda param) shadows
    legitimately from its introduction point. Returns
    (message, line, col) or None."""
    msg = ("'result' is only available in an ensures clause "
           "(rename the variable in the function body)")

    def walk(node, shadowed):
        if isinstance(node, A.Var):
            if node.name == "result" and "result" not in shadowed:
                return (msg, node.line, node.col)
            return None
        if isinstance(node, A.Block):
            scope = set(shadowed)
            for stmt in node.stmts:
                err = walk(stmt, scope)
                if err is not None:
                    return err
                if isinstance(stmt, A.Let):
                    scope.add(stmt.name)
            return None
        if isinstance(node, A.Lambda):
            inner = set(shadowed) | {n for n, _t in node.params}
            return walk(node.body, inner)
        if isinstance(node, A.NestedFn):
            inner = set(shadowed) | {n for n, _t in node.params}
            return walk(node.body, inner)
        if isinstance(node, A.For):
            err = walk(node.expr, shadowed)
            if err is not None:
                return err
            return walk(node.body, set(shadowed) | {node.name})
        if isinstance(node, A.Match):
            err = walk(node.expr, shadowed)
            if err is not None:
                return err
            for pat, body in node.arms:
                inner = set(shadowed)
                if getattr(pat, "binding", None):
                    inner.add(pat.binding)
                for _fname, fp in (getattr(pat, "fields", None) or []):
                    if getattr(fp, "kind", None) == "binding":
                        inner.add(fp.value)
                err = walk(body, inner)
                if err is not None:
                    return err
            return None
        if isinstance(node, A.Assign) and node.name == "result" \
                and "result" not in shadowed:
            return (msg, node.line, node.col)
        if isinstance(node, (list, tuple)):
            for x in node:
                err = walk(x, shadowed)
                if err is not None:
                    return err
            return None
        if hasattr(node, "__dict__"):
            for v in vars(node).values():
                if isinstance(v, (list, tuple)) \
                        or hasattr(v, "__dict__"):
                    err = walk(v, shadowed)
                    if err is not None:
                        return err
        return None

    return walk(fn.body, set())


_CONTRACT_STMT_HANDLERS = {
    A.Block: ContractAnalysis._walk_stmt_block,
    A.Scope: ContractAnalysis._walk_stmt_scope,
    A.If: ContractAnalysis._walk_stmt_if,
    A.While: ContractAnalysis._walk_stmt_while,
    A.For: ContractAnalysis._walk_stmt_for,
    A.Match: ContractAnalysis._walk_stmt_match,
    A.Spawn: ContractAnalysis._walk_stmt_spawn,
    A.Defer: ContractAnalysis._walk_stmt_defer,
    A.Return: ContractAnalysis._walk_stmt_return,
    A.Let: ContractAnalysis._walk_stmt_let,
    A.Assign: ContractAnalysis._walk_stmt_let,
    A.FieldAssign: ContractAnalysis._walk_stmt_field_assign,
    A.IndexAssign: ContractAnalysis._walk_stmt_index_assign,
}
