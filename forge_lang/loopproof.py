"""Fix 1 Phase B — bounds-check hoisting proofs (H1, H2, H1-D) plus
range analysis (R1–R5).

Pure analysis pass over the checked AST. Runs after the checker,
before native codegen (called from Codegen.generate), and annotates
nothing on the AST itself: it returns

    covered: set of id(Index node) proven in-bounds
    guards:  dict id(loop node) -> [guard C strings] (in emit order)
    plain:   set of id(BinOp node) whose checked helper may drop
             (R2 '%' with n > 0 proven; R3 '*' and '+' with the
             product/sum proven in range)
    idx_guards: dict id(Index node) -> guard C string, for
             straight-line R5 uses (the guard rides with the use
             as a statement expression; see DESIGN.md in
             quant/fix1/b2/ for why it is not a separate statement)

Codegen consults only these four results, and only in safe mode with
bounds checks on (the fast emission is reused for covered uses — no
third emission path).

DESIGN.md references: H1 §2 (counted while), H2 §2 (for range),
H1-D §2 (descending while), H1-G (sized arrays, folded into H1),
R1–R5 §2 (range analysis), R4 (post-loop counter interval, used
only to prove H1-D-P3 and, via the singleton _cond_fact extension,
to narrow `if j < nlv` for R5).

DESIGN.md references: H1 §2 (counted while), H2 §2 (for range),
H1-D §2 (descending while), H1-G (sized arrays, folded into H1),
R4 (post-loop counter interval, used only to prove H1-D-P3).

Soundness notes (deviations from the DESIGN.md guard text, all in
the direction of *fewer* traps, never more):
  * H1b var bound: the guard carries the loop-entry condition
    ``L < B`` — without it a loop that never runs (entry i >= B)
    would newly trap when B > len(a). Same for H2 RangeLit with a
    var end (``s < e``).
  * H1-D: the guard re-evaluates the *entry expression* E (only when
    E is stable: its vars are not written between the entry write
    and the loop), not its interval upper bound hi_E. A hi_E guard
    would falsely trap when the interval is loose (entry k < len(a)
    <= hi_E). The guard's bound comparison also depends on which
    index forms are covered: ``E >= len`` when an ``a[k]`` use is
    covered, ``E > len`` when only ``a[k-1]`` uses are covered.
  * H1b literal bound: if the entry literal L >= B the loop never
    runs, so no proof is recorded at all (no guard, checks stay).

The analysis is total: unprovable code yields no proof (checks
stay). It never raises on user code; generate() additionally
treats any unexpected failure as "no proofs".
"""

import os
import re
import sys

from . import ast_nodes as A

# Trap locations: a hoisted guard traps with the index it
# proves out of range, the array length, and the loop/use
# line. The file is a placeholder codegen replaces with the
# defining file's basename (the analysis does not know it;
# both compilers spell the basename identically).
TRAP_FILE_PLACEHOLDER = "__FORGE_TRAP_FILE__"


def _oob_fail(arr, index_code, line):
    return (f'forge_fail_oob_loc("array", {index_code}, ({arr}).len, '
            f'"{TRAP_FILE_PLACEHOLDER}", {line or 0})')

# Interval magnitudes are capped so the Python analysis and the
# hosted Qasida mirror agree exactly (Qasida ints are 64-bit).
_CAP = 1 << 40


def handle_proof_error(label, exc):
    """Centralized handler for proof-pass exceptions.

    End-user builds stay total (keep runtime checks on failure), while
    QASIDA_STRICT_PROOFS=1 re-raises so tests/CI catch internal compiler
    bugs and QASIDA_DEBUG_PROOFS=1 logs the failure to stderr.
    """
    if os.environ.get("QASIDA_STRICT_PROOFS") == "1":
        raise exc
    if os.environ.get("QASIDA_DEBUG_PROOFS") == "1":
        print(f"qasida: loopproof warning ({label}): {type(exc).__name__}: {exc}",
              file=sys.stderr)


def _proof_call(label, default, fn, *args):
    try:
        return fn(*args)
    except Exception as exc:  # noqa: BLE001 - totality delegated to handle_proof_error
        handle_proof_error(label, exc)
        return default


# Swallowed-exception audit (22 Dec 2026 library day): the list-
# returning proofs (h1/h1d/h2/r1, loop-runs, reset-fact) are safe
# under _proof_call — a failure yields the default and no elision
# is recorded. The incremental scans (_scan_r_uses/_scan_o1_uses/
# _scan_o1_cond) mutate covered/plain/guards as they go, and
# covered.add precedes its paired guard append in _try_r2/_try_r3/
# _try_r5, so a mid-scan failure could keep partial elisions —
# in the worst case an elided check without its guard. Those
# sites run through _scan_guarded: snapshot the four result
# containers, roll back on exception, so proof failure always
# keeps every runtime check. analyze_program/analyze_ivdep do
# the same per function.
def _snapshot(covered, guards, plain, idx_guards):
    return (set(covered), {k: list(v) for k, v in guards.items()},
            set(plain), dict(idx_guards))


def _rollback(snap, covered, guards, plain, idx_guards):
    covered.clear(); covered.update(snap[0])
    guards.clear(); guards.update({k: list(v) for k, v in snap[1].items()})
    plain.clear(); plain.update(snap[2])
    idx_guards.clear(); idx_guards.update(snap[3])


def _scan_guarded(label, fn, covered, guards, plain, idx_guards):
    """Run an incremental proof scan; on exception roll back every
    elision it recorded (proof failure => runtime checks stay)."""
    snap = _snapshot(covered, guards, plain, idx_guards)
    try:
        fn()
    except Exception as exc:  # noqa: BLE001 - totality delegated to handle_proof_error
        _rollback(snap, covered, guards, plain, idx_guards)
        handle_proof_error(label, exc)


# ------------------------------------------------------------------
# small helpers
# ------------------------------------------------------------------

def _is_var(node, name=None):
    return isinstance(node, A.Var) and (name is None or node.name == name)


def _is_intlit(node, value=None):
    return isinstance(node, A.IntLit) and (value is None or node.value == value)


def _is_len_of(node, arr):
    """len(a) in either spelling: len(a) or a.len()."""
    if isinstance(node, A.Call) and node.name == "len" and len(node.args) == 1:
        return _is_var(node.args[0], arr)
    return bool(isinstance(node, A.MethodCall) and node.method == "len" and not node.args and _is_var(node.base, arr))


def _c_expr(node):
    """C rendering of a pure int expr (literal / var / + - * binop /
    unary minus). Returns None for anything else."""
    if isinstance(node, A.IntLit):
        return str(node.value)
    if isinstance(node, A.Var):
        return node.name
    if isinstance(node, A.UnaryOp) and node.op == "-":
        inner = _c_expr(node.expr)
        return None if inner is None else "(-" + inner + ")"
    if isinstance(node, A.BinOp) and node.op in ("+", "-", "*"):
        l = _c_expr(node.left)
        r = _c_expr(node.right)
        if l is None or r is None:
            return None
        return "(" + l + " " + node.op + " " + r + ")"
    if isinstance(node, A.Call) and node.name == "len" and len(node.args) == 1:
        inner = _c_expr(node.args[0])
        return None if inner is None else "(" + inner + ").len"
    return None


def _sized_len(type_str):
    """N for a sized array type spelling '[T; N]', else None."""
    if not type_str:
        return None
    m = re.match(r"^\s*(?:readonly\s+)?\[.*;\s*(\d+)\s*\]\s*$", type_str)
    return int(m.group(1)) if m else None


def _is_array_type(type_str):
    if not type_str:
        return False
    t = type_str.strip()
    if t.startswith("readonly "):
        t = t[len("readonly "):].strip()
    return t.startswith("[")


def _cap(v):
    if v is None:
        return None
    if v > _CAP or v < -_CAP:
        return None
    return v


# ------------------------------------------------------------------
# generic AST walking (dataclass nodes)
# ------------------------------------------------------------------

_NODE_FIELDS: dict = {}


def _node_fields(nt):
    fields = _NODE_FIELDS.get(nt, False)
    if fields is False:
        fields = nt.__dict__.get("__dataclass_fields__")
        _NODE_FIELDS[nt] = fields
    return fields


def _children(node):
    """Direct child AST nodes of `node` (via dataclass fields).

    Tuple-valued fields hold pairs: StructLit.fields is
    [(field_name, expr)] and Match.arms is [(pattern, Block)].
    The node element of a pair IS a direct child (the expr / the
    arm Block) — yielding only its children skips it entirely,
    which made the R-scan (and _walk) blind to uses inside struct
    literals (B2: check.fg's `args[0]` in `COut { ..., typ:
    args[0] }` was covered by hosted but invisible to Python).
    """
    nt = type(node)
    if nt is list or nt is tuple:
        for item in node:
            it = type(item)
            if _node_fields(it) is not None:
                yield item
            elif it is list or it is tuple:
                yield from _children(item)
        return
    fields = _node_fields(nt)
    if fields is None:
        return
    for f in fields:
        v = getattr(node, f, None)
        vt = type(v)
        if vt is list or vt is tuple:
            for item in v:
                it = type(item)
                if _node_fields(it) is not None:
                    yield item
                elif it is list or it is tuple:
                    yield from _children(item)
        elif _node_fields(vt) is not None:
            yield v


def _walk(node):
    yield node
    for c in _children(node):
        yield from _walk(c)


def _subtree_has_kind(node, kinds):
    return any(isinstance(n, kinds) for n in _walk(node))


def _has_push(node):
    for n in _walk(node):
        if isinstance(n, A.Call) and n.name == "push":
            return True
        if isinstance(n, A.MethodCall) and n.method == "push":
            return True
    return False


def _has_spawn_or_defer(node):
    return _subtree_has_kind(node, (A.Spawn, A.Defer))


def _write_sites(node, name):
    """Assign/Let/For nodes in `node`'s subtree that bind `name`."""
    out = []
    for n in _walk(node):
        if isinstance(n, A.Assign) and n.name == name or isinstance(n, A.Let) and n.name == name or isinstance(n, A.For) and n.name == name:
            out.append(n)
    return out


def _has_move_of(node, name):
    for n in _walk(node):
        if isinstance(n, A.Call) and n.name == "move" and n.args \
                and _is_var(n.args[0], name):
            return True
    return False


def _has_field_assign_to(node, name):
    for n in _walk(node):
        if isinstance(n, A.FieldAssign) and _is_var(n.target.base, name):
            return True
    return False


def _vars_in(node):
    return [n.name for n in _walk(node) if isinstance(n, A.Var)]


def _collect_uses(body, arr, pred):
    """Index nodes in `body` with base Var(arr) whose index satisfies
    pred(index-node). Excludes an Index that is the base of a
    FieldAccess (its check lives in the FieldAccess emitter)."""
    out = []

    def rec(node, field_base=False):
        if isinstance(node, A.FieldAccess) and isinstance(node.base, A.Index):
            # Walk the field-access base's *index* expr normally
            # (it may hold a nested covered use), but not the
            # Index node itself.
            rec(node.base.index, False)
            rec(node.base.base, False)
            return
        if isinstance(node, A.Index) and not field_base:
            if _is_var(node.base, arr) and pred(node.index):
                out.append(node)
        for c in _children(node):
            rec(c, False)

    rec(body)
    return out


# ------------------------------------------------------------------
# environment: per-name type / interval / sized length, threaded
# sequentially through a block; nested blocks get a copy.
# ------------------------------------------------------------------

class _Env:
    def __init__(self):
        self.types = {}    # name -> type spelling ("" = unknown)
        self.iv = {}       # name -> (lo, hi); None end = unbounded
        self.sized = {}    # name -> N for sized arrays
        # PERF2: exact length facts — name -> (base, offset) with
        # len(name) == offset (base None) or len(name) ==
        # base + offset (base a var name). From sized annotations,
        # array literals, copies, and counted push-fill loops.
        # Invalidated by push(name, ...) and by any rewrite of
        # name that does not re-establish a fact. A mut
        # parameter is a true inout, so any call can also
        # change the length of an array passed to it:
        # call-argument roots lose their facts
        # (_invalidate_push_facts).
        self.len_fact = {}
        # B2 (§4): relational upper bounds — name -> set of VAR
        # names x such that `name < x` is proven (from loop-counter
        # bounds and R2 mod results). Needed by R3-P2.
        self.rel = {}
        # Mut (inout) parameter names: no R2/R3/R5 coverage
        # on them (mirrors the hosted mirror, whose env type
        # for a mut param is not an array type).
        self.mut_names = set()

    def copy(self):
        e = _Env()
        e.types = dict(self.types)
        e.iv = dict(self.iv)
        e.sized = dict(self.sized)
        e.len_fact = dict(self.len_fact)
        e.rel = {k: set(v) for k, v in self.rel.items()}
        e.mut_names = set(self.mut_names)
        return e

    def type_of(self, name):
        return self.types.get(name, "")

    def interval_of(self, name):
        return self.iv.get(name, (None, None))

    def set_interval(self, name, iv):
        if iv is None:
            self.iv.pop(name, None)
        else:
            self.iv[name] = iv

    def drop_interval(self, name):
        self.iv.pop(name, None)

    def rel_of(self, name):
        return self.rel.get(name, set())

    def add_rel(self, name, bound):
        self.rel.setdefault(name, set()).add(bound)

    def drop_rel(self, name):
        self.rel.pop(name, None)


def _interval(node, env):
    """(lo, hi) interval of an int expr, None end = unbounded.
    Literals, vars (env), + - * / % on intervals (B3: / and % are
    magnitude bounds — the analysis never divides), unary -,
    len() >= 0."""
    if isinstance(node, A.IntLit):
        return (_cap(node.value), _cap(node.value))
    if isinstance(node, A.Var):
        return env.interval_of(node.name)
    if isinstance(node, A.UnaryOp) and node.op == "-":
        inner = _interval(node.expr, env)
        lo, hi = inner
        return (_cap(-hi) if hi is not None else None,
                _cap(-lo) if lo is not None else None)
    if isinstance(node, A.BinOp) and node.op in ("+", "-", "*"):
        llo, lhi = _interval(node.left, env)
        rlo, rhi = _interval(node.right, env)
        if node.op == "+":
            lo = None if llo is None or rlo is None else _cap(llo + rlo)
            hi = None if lhi is None or rhi is None else _cap(lhi + rhi)
            return (lo, hi)
        if node.op == "-":
            lo = None if llo is None or rhi is None else _cap(llo - rhi)
            hi = None if lhi is None or rlo is None else _cap(lhi - rlo)
            return (lo, hi)
        # *: unknown if any end unbounded (conservative; B1 needs
        # only + / - , e.g. nlv - 1). Also unknown when any |end|
        # exceeds 10**6: the hosted mirror must not multiply large
        # ends (its checked * would trap the compiler itself), so
        # both sides apply the same threshold.
        if None in (llo, lhi, rlo, rhi):
            return (None, None)
        if max(abs(llo), abs(lhi), abs(rlo), abs(rhi)) > 10 ** 6:
            return (None, None)
        ps = [llo * rlo, llo * rhi, lhi * rlo, lhi * rhi]
        return (_cap(min(ps)), _cap(max(ps)))
    if isinstance(node, A.BinOp) and node.op == "%":
        # B3 (O1-S3): magnitude bound — the analysis never divides,
        # so the hosted mirror can never trap its own compiler on
        # a zero divisor. (a) dividend >= 0, divisor >= 1:
        # (0, dhi-1) if dhi known, else (0, None). (b) divisor
        # excludes 0 and both divisor ends known: (-(M-1), M-1)
        # with M = max(|dlo|, |dhi|).
        alo, ahi = _interval(node.left, env)
        dlo, dhi = _interval(node.right, env)
        if alo is not None and alo >= 0 and dlo is not None and dlo >= 1:
            return (0, None if dhi is None else _cap(dhi - 1))
        if ((dlo is not None and dlo >= 1)
                or (dhi is not None and dhi <= -1)) \
                and dlo is not None and dhi is not None:
            m = max(abs(dlo), abs(dhi))
            return (_cap(-(m - 1)), _cap(m - 1))
        return (None, None)
    if isinstance(node, A.BinOp) and node.op == "/":
        # B3 (O1-S5): |quotient| <= |dividend| when |divisor| >= 1.
        alo, ahi = _interval(node.left, env)
        dlo, dhi = _interval(node.right, env)
        if ((dlo is not None and dlo >= 1)
                or (dhi is not None and dhi <= -1)) \
                and alo is not None and ahi is not None:
            m = max(abs(alo), abs(ahi))
            if alo >= 0:
                return (0, _cap(m))
            if ahi <= 0:
                return (_cap(-m), 0)
            return (_cap(-m), _cap(m))
        return (None, None)
    if _is_len_call(node):
        return (0, None)
    return (None, None)


def _is_len_call(node):
    if isinstance(node, A.Call) and node.name == "len" and len(node.args) == 1:
        return True
    return bool(isinstance(node, A.MethodCall) and node.method == "len" and not node.args)


# B2: condition facts for If-arm narrowing (mirrors codegen.py
# _cond_fact, extended to var-vs-var where the other side has a
# singleton interval — DESIGN.md §4.3, needed by R4's consumer:
# `if j2 < nlv` with nlv let-bound to 64 narrows j2 to [0, 63]).
# Returns (var, lo, hi) proven when `cond` holds (truth=True) or
# fails (truth=False), or None. Only <, <=, >, >=, == comparisons.
def _cond_fact_lp(cond, env, truth):
    if not isinstance(cond, A.BinOp):
        return None
    if cond.op not in ("<", "<=", ">", ">=", "=="):
        return None
    left, right, op = cond.left, cond.right, cond.op
    lit = None
    if isinstance(left, A.IntLit) and isinstance(right, A.Var):
        left, right = right, left
        op = {"<": ">", "<=": ">=", ">": "<", ">=": "<=", "==": "=="}[op]
        lit = right.value if isinstance(right, A.IntLit) else None
    if isinstance(left, A.Var) and isinstance(right, A.IntLit):
        lit = right.value
    elif isinstance(left, A.Var) and isinstance(right, A.Var):
        # Singleton var-vs-var: the other side's interval must be a
        # single value; that value plays the literal's role.
        _lo, _hi = env.interval_of(right.name)
        if _lo is not None and _lo == _hi:
            lit = _lo
        else:
            # The narrowed var may be on the right instead.
            _lo2, _hi2 = env.interval_of(left.name)
            if _lo2 is not None and _lo2 == _hi2:
                left, right = right, left
                op = {"<": ">", "<=": ">=", ">": "<", ">=": "<=",
                      "==": "=="}[op]
                lit = _lo2
            else:
                return None
    else:
        return None
    if lit is None or not isinstance(left, A.Var):
        return None
    # Only int vars are narrowed (a well-typed `<` against an int
    # literal implies int; a known non-int type must not be narrowed).
    t = env.type_of(left.name)
    if t and t != "int":
        return None
    if not truth:
        if op == "==":
            return None
        op = {"<": ">=", "<=": ">", ">": "<=", ">=": "<"}[op]
    table = {"<": (None, lit - 1), "<=": (None, lit),
             ">": (lit + 1, None), ">=": (lit, None),
             "==": (lit, lit)}
    lo, hi = table[op]
    return (left.name, lo, hi)


def _narrow_env(env, var, lo, hi):
    """Intersect env's interval for `var` with (lo, hi) in place
    (None end = unbounded). Mirrors codegen._narrow's clamping, but
    the analysis keeps None ends (no INT_MIN/INT_MAX clamp: the
    analysis cap is 2^40, applied by _cap at interval build time)."""
    old_lo, old_hi = env.interval_of(var)
    nlo = old_lo if lo is None else (lo if old_lo is None else max(old_lo, lo))
    nhi = old_hi if hi is None else (hi if old_hi is None else min(old_hi, hi))
    if nlo is not None and nhi is not None and nlo > nhi:
        env.drop_interval(var)
        env.drop_rel(var)
        return
    nlo = _cap(nlo)
    nhi = _cap(nhi)
    if nlo is None and nhi is None:
        env.drop_interval(var)
    else:
        env.set_interval(var, (nlo, nhi))


def _derive_type(expr, env):
    """Best-effort array type of an init expr: annotation is handled
    by the caller; here ArrayLit / Var-copy / sized passthrough."""
    if isinstance(expr, A.ArrayLit) and expr.elems:
        first = expr.elems[0]
        if isinstance(first, A.IntLit):
            et = "int"
        elif isinstance(first, A.FloatLit):
            et = "float"
        elif isinstance(first, A.StrLit):
            et = "str"
        elif isinstance(first, A.BoolLit):
            et = "bool"
        elif isinstance(first, A.ArrayLit):
            inner = _derive_type(first, env)
            et = inner if inner else "?"
        elif isinstance(first, A.Var):
            et = env.type_of(first.name)
            if not et:
                return ""
            return et if et.startswith("[") else "[" + et + "]"
        else:
            return ""
        return "[" + et + "]"
    if isinstance(expr, A.Var):
        return env.type_of(expr.name)
    return ""


# ------------------------------------------------------------------
# proof attempts (each returns a list of (covered_ids, guard|None)
# triples, or [] when nothing is proven)
# ------------------------------------------------------------------

def _nearest_entry(stmts, pos, name):
    """Nearest preceding write of `name` before stmts[pos] in the
    same block: (stmt_index, stmt) or (None, None)."""
    for k in range(pos - 1, -1, -1):
        s = stmts[k]
        if isinstance(s, (A.Let, A.Assign)) and s.name == name:
            return (k, s)
        if isinstance(s, A.For) and s.name == name:
            return (k, s)
    return (None, None)


def _entry_stale(stmts, k, pos, name):
    """B1-FIX (stale entry): True when `name` is written by any
    statement between the entry write at stmts[k] and the loop at
    stmts[pos]. Writes inside an intervening if/loop/block count:
    the entry value is unknowable there, so the nearest literal is
    stale — a negative runtime entry would turn a "proven" a[i]
    into an unchecked OOB access. Callers treat a stale entry as
    no entry."""
    for s in stmts[k + 1:pos]:
        if _write_sites(s, name):
            return True
    return False


def _counter_discipline(body, name, step):
    """H1-P4/P5 / H1D-P5: exactly one write to `name` in the body,
    and it is the last direct child, `name = name <step> 1`."""
    if not body.stmts:
        return False
    sites = _write_sites(body, name)
    if len(sites) != 1 or sites[0] is not body.stmts[-1]:
        return False
    last = body.stmts[-1]
    if not isinstance(last, A.Assign) or last.name != name:
        return False
    e = last.expr
    return (isinstance(e, A.BinOp) and e.op == step
            and _is_var(e.left, name) and _is_intlit(e.right, 1))


def _counter_entry_lit(stmts, pos, ctr, env):
    """Entry lower bound for an ascending counted loop: the
    literal entry, or 0 / the interval lo for a proven-nonneg
    entry expression. None when unproven or stale."""
    k, w = _nearest_entry(stmts, pos, ctr)
    if w is None or not isinstance(w, (A.Let, A.Assign)):
        return None
    if _entry_stale(stmts, k, pos, ctr):
        return None
    if _is_intlit(w.expr):
        return w.expr.value if w.expr.value >= 0 else None
    if _expr_nonneg(w.expr, env):
        elo, _ehi = _interval(w.expr, env)
        return elo if elo is not None else 0
    return None


def _loop_counter_facts(stmt, stmts, pos, env):
    """B2: the loop-counter interval (+ relational bound, if any)
    that holds at every use inside the body of a counted loop:
    (counter, interval, rel_bound_or_None), or None when the loop
    has no counted shape. H1: [L, B_hi-1] with rel {B} for a var
    bound; H1-D: [L_lo+1, hi_E]; H2: [s, e_hi-1] with rel {bound}.
    The interval is the LOOP-TOP value (the increment/decrement is
    the last statement, so every use sees it). Requires the same
    entry + discipline preconditions as H1/H1-D/H2 — a loop that
    fails them contributes no fact (its counter stays unknown)."""
    if isinstance(stmt, A.While):
        body = stmt.body
        cond = stmt.cond
        if not (isinstance(cond, A.BinOp)
                and isinstance(cond.left, A.Var)):
            return None
        ctr = cond.left.name
        if cond.op in ("<", "<="):
            entry_lit = _counter_entry_lit(stmts, pos, ctr, env)
            if entry_lit is None:
                return None
            if _step_discipline(body, ctr, "+", env) is None:
                return None
            b = cond.right
            adj = 1 if cond.op == "<" else 0
            if _is_intlit(b):
                return (ctr, (entry_lit, b.value - adj), None)
            if isinstance(b, A.Var):
                if _write_sites(body, b.name):
                    return None
                _lo, hi = env.interval_of(b.name)
                return (ctr, (entry_lit,
                              None if hi is None else hi - adj),
                        b.name if cond.op == "<" else None)
            if isinstance(b, A.BinOp):
                # Fix 2 (a1): a BinOp bound (e.g. `n * n`) — the
                # counter interval is [entry_lit, bhi - 1] when the
                # bound's upper end is known and no var in the bound
                # is written in the body (the bound is re-evaluated
                # every iteration, so the outer env is valid for it
                # only under that gate). No relational fact for a
                # BinOp bound (no single bound var to relate to).
                _blo, bhi = _interval(b, env)
                if bhi is None:
                    return None
                if any(_write_sites(body, v) for v in _vars_in(b)):
                    return None
                return (ctr, (entry_lit, bhi - adj), None)
            return None
        if cond.op in (">", ">="):
            lexpr = cond.right
            floor = -1 if cond.op == ">" else 0
            if _is_intlit(lexpr):
                if lexpr.value < floor:
                    return None
                l_lo = lexpr.value
            elif isinstance(lexpr, A.Var):
                lo, _hi = env.interval_of(lexpr.name)
                if lo is None or lo < floor:
                    return None
                if _write_sites(body, lexpr.name):
                    return None
                l_lo = lo
            else:
                return None
            _k, w = _nearest_entry(stmts, pos, ctr)
            if w is None or not isinstance(w, (A.Let, A.Assign)):
                return None
            if _entry_stale(stmts, _k, pos, ctr):
                return None
            _elo, ehi = _interval(w.expr, env)
            if ehi is None:
                return None
            if cond.op == ">" and ehi <= l_lo:
                return None  # never runs; no body fact
            if cond.op == ">=" and ehi < l_lo:
                return None
            if _step_discipline(body, ctr, "-", env) is None:
                return None
            lo_ctr = l_lo + 1 if cond.op == ">" else l_lo
            return (ctr, (lo_ctr, ehi), None)
        return None
    if isinstance(stmt, A.For):
        ctr = stmt.name
        it = stmt.expr
        if isinstance(it, A.Call) and it.name == "range" \
                and len(it.args) == 1:
            arg = it.args[0]
            if _is_intlit(arg):
                return (ctr, (0, arg.value - 1), None)
            if isinstance(arg, A.Var):
                _lo, hi = env.interval_of(arg.name)
                if _write_sites(stmt.body, arg.name):
                    return None
                return (ctr, (0, None if hi is None else hi - 1),
                        arg.name)
            if isinstance(arg, (A.Call, A.MethodCall)):
                return (ctr, (0, None), None)
            return None
        if isinstance(it, A.RangeLit):
            if not _is_intlit(it.start) or it.start.value < 0:
                return None
            e = it.end
            if _is_intlit(e):
                return (ctr, (it.start.value, e.value - 1), None)
            if isinstance(e, A.Var):
                _lo, hi = env.interval_of(e.name)
                if _write_sites(stmt.body, e.name):
                    return None
                return (ctr, (it.start.value,
                              None if hi is None else hi - 1), e.name)
            if isinstance(e, (A.Call, A.MethodCall)):
                return (ctr, (it.start.value, None), None)
            return None
        return None
    return None


def _trip_bound(stmt, stmts, pos, env):
    """O2: (counter, T) for a counted While loop, or None. T is
    the trip-count bound: the number of distinct counter values.
    The max/min clamps mirror the hosted counter-fact install
    clamps (never-running loops), so both mirrors compute the same
    T. The bound-kind gates mirror the hosted counter-fact
    installation exactly: a trip bound exists only when the hosted
    mirror also installs a counter fact. `for` loops are CUT in
    v1 (different `continue` semantics)."""
    if not isinstance(stmt, A.While):
        return None
    cond = stmt.cond
    if not (isinstance(cond, A.BinOp)
            and cond.op in ("<", ">")
            and isinstance(cond.left, A.Var)):
        return None
    facts = _loop_counter_facts(stmt, stmts, pos, env)
    if facts is None:
        return None
    _ctr, (lo, hi), _rel = facts
    if hi is None:
        return None
    if cond.op == "<":
        b = cond.right
        if _is_intlit(b):
            pass
        elif isinstance(b, A.Var):
            _blo, bhi = env.interval_of(b.name)
            if bhi is None or bhi < 1:
                return None
        elif isinstance(b, A.BinOp):
            _blo, bhi = _interval(b, env)
            if bhi is None:
                return None
        else:
            return None  # len(a) bound: no counter fact anyway
        return (_ctr, max(hi, lo) - lo + 1)
    lexpr = cond.right
    if _is_intlit(lexpr):
        pass
    elif isinstance(lexpr, A.Var):
        llo, lhi = env.interval_of(lexpr.name)
        if llo is None or lhi is None or llo < 0 or lhi < 0:
            return None
    else:
        return None
    return (_ctr, hi - min(lo, hi) + 1)


def _acc_inc_count(node, acc):
    """O2: number of `acc = acc + 1` Assign sites in `node`'s
    subtree that are NOT inside a nested While/For/Defer/Spawn
    (such a site could fire many times per outer iteration)."""
    if isinstance(node, (A.While, A.For, A.Defer, A.Spawn)):
        return 0
    c = 0
    if isinstance(node, A.Assign) and isinstance(node.expr, A.BinOp) \
            and node.expr.op == "+" and _is_var(node.expr.left, acc) \
            and _is_intlit(node.expr.right, 1) and node.name == acc:
        c = 1
    for ch in _children(node):
        c += _acc_inc_count(ch, acc)
    return c


def _acc_candidates(stmt, stmts, pos, env, trip):
    """O2: [(acc, (E_lo, top_hi))] for accumulators in a counted
    While loop with trip bound `trip` = (ctr, T). The loop-top
    interval bounds acc at the start of every iteration: acc starts
    in [E_lo, E_hi] and gains at most one increment per iteration,
    so at loop top acc <= E_hi + T - 1."""
    if trip is None:
        return []
    ctr, T = trip
    body = stmt.body
    if _has_continue(body):
        return []
    if _has_spawn_or_defer(body):
        return []
    out = []
    for acc in {n.name for n in _walk(body)
                if isinstance(n, A.Assign)}:
        if acc == ctr:
            continue
        if _acc_inc_count(body, acc) != 1:
            continue
        if len(_write_sites(body, acc)) != 1:
            continue
        t = env.type_of(acc)
        if t and t != "int":
            continue
        _k, w = _nearest_entry(stmts, pos, acc)
        if w is None or not isinstance(w, (A.Let, A.Assign)):
            continue
        if _entry_stale(stmts, _k, pos, acc):
            continue
        elo, ehi = _interval(w.expr, env)
        if elo is None or ehi is None:
            continue
        if ehi + T > INT64_MAX:
            continue
        top_hi = _cap(ehi + T - 1)
        if top_hi is None:
            continue
        out.append((acc, (elo, top_hi)))
    return out


def _body_env(stmt, stmts, pos, env):
    """B2: the environment at the top of a loop body for the R-scan.
    The outer env with intervals + rel-facts DROPPED for every var
    written anywhere in the body subtree (their values vary across
    iterations), then the counted-loop facts applied. A For loop's
    own variable is dropped first (it is rebound every iteration)
    and only re-established by a counted shape. Types and sized
    lengths are kept (they do not vary)."""
    benv = env.copy()
    for name in {n.name for n in _walk(stmt.body)
                 if isinstance(n, (A.Assign, A.Let, A.For))}:
        benv.drop_interval(name)
        benv.drop_rel(name)
    if isinstance(stmt, A.For):
        benv.drop_interval(stmt.name)
        benv.drop_rel(stmt.name)
    facts = _loop_counter_facts(stmt, stmts, pos, env)
    if facts is not None:
        ctr, iv, relb = facts
        if iv[0] is not None and iv[1] is not None and iv[0] > iv[1]:
            facts = None  # never runs: no body fact
        else:
            benv.set_interval(ctr, iv)
        if facts is not None and relb is not None:
            benv.add_rel(ctr, relb)
    # PERF2 monotonic facts: a var written exactly once in the
    # body as v = v + lit (> 0) with a literal entry before the
    # loop is >= entry throughout the body (first iteration
    # entry, only increasing after); v = v - lit with a known
    # entry hi is <= that hi throughout. This is what proves a
    # sieve stride `j = j + p` has p >= 2 inside the outer loop,
    # whose condition (p * p <= n) is not a counted shape.
    if not _has_spawn_or_defer(stmt.body):
        for name in {n.name for n in _walk(stmt.body)
                     if isinstance(n, A.Assign)}:
            sites = _write_sites(stmt.body, name)
            if len(sites) != 1 or not isinstance(sites[0], A.Assign):
                continue
            e = sites[0].expr
            if not (isinstance(e, A.BinOp) and e.op in ("+", "-")
                    and _is_var(e.left, name) and _is_intlit(e.right)
                    and e.right.value > 0):
                continue
            _k, w = _nearest_entry(stmts, pos, name)
            if w is None or not isinstance(w, (A.Let, A.Assign)) \
                    or _entry_stale(stmts, _k, pos, name):
                continue
            elo, ehi = _interval(w.expr, env)
            cur_lo, cur_hi = benv.interval_of(name)
            if e.op == "+" and elo is not None:
                nlo = elo if cur_lo is None else max(cur_lo, elo)
                benv.set_interval(name, (nlo, cur_hi))
            elif e.op == "-" and ehi is not None:
                nhi = ehi if cur_hi is None else min(cur_hi, ehi)
                benv.set_interval(name, (cur_lo, nhi))
    # B3 (O1-S2): ring-reset facts — idx in [0, w_hi-1] when w_hi
    # is known, INTERSECTED with any interval idx already has in
    # the body env (a counter fact and a ring fact cannot co-occur
    # — _counter_discipline fails when a reset follows the
    # increment — but neither fact may ever widen the other).
    for idx, w_hi, _wc, _pi, _pr in \
            _ring_candidates(stmt, stmts, pos, env):
        if w_hi is None:
            continue
        _lo, _hi = benv.interval_of(idx)
        nlo = 0 if _lo is None else max(_lo, 0)
        nhi = w_hi - 1 if _hi is None else min(_hi, w_hi - 1)
        if nhi < nlo:
            continue
        benv.set_interval(idx, (nlo, nhi))
    # O2: loop-bounded accumulator facts — acc in
    # [E_lo, E_hi + T - 1] at loop top when the trip bound holds.
    # The existing O1 scan narrows the acc + 1 site(s) from this.
    for acc, iv in _acc_candidates(stmt, stmts, pos, env,
                                   _trip_bound(stmt, stmts, pos, env)):
        benv.set_interval(acc, iv)
    return benv


def _array_ok(body, arr):
    """Shared H1-P6/P7/H2-P2/P4/H1D-P1/P6 guards for one array:
    no reassign/shadow/move of `arr`, no push, no spawn/defer,
    and `arr` is not passed to a non-pure call in the body: a
    mut (inout) argument can shrink/rebind it after the hoisted
    guard has run (println(shrink(a), a[i]) in a loop read out
    of bounds). Same conservative call-argument-root rule as
    _invalidate_push_facts."""
    if _write_sites(body, arr):
        return False
    if _has_move_of(body, arr):
        return False
    if _has_field_assign_to(body, arr):
        return False
    if _has_push(body):
        return False
    if arr in _call_arg_roots(body):
        return False
    return not _has_spawn_or_defer(body)


def _guard_for_bound(kind, arr, bound, entry_lit, env, line=0):
    """H1b/H2 guard text, or None when no guard is needed, or the
    sentinel "FAIL" when the bound provably exceeds a sized len.
    `bound` is ("len",) / ("lit", v) / ("var", name).
    `entry_lit` is the entry literal L (H1) or start literal s (H2
    RangeLit), used for the loop-entry condition."""
    sized_n = env.sized.get(arr)
    fact = _len_fact(env, arr)
    if fact is not None and fact[0] is None:
        sized_n = fact[1]
    if bound[0] == "len":
        return None
    if bound[0] == "lit":
        v = bound[1]
        if sized_n is not None:
            return None if v <= sized_n else "FAIL"
        if entry_lit is not None and entry_lit >= v:
            return "NEVER"  # loop never runs; no proof at all
        return f"if ({v} > ({arr}).len) {_oob_fail(arr, v - 1, line)};"
    # var bound
    bname = bound[1]
    if fact is not None and fact[0] == bname:
        # len(arr) == bname + offset; bound bname <= len iff
        # offset >= 0.
        return None if fact[1] >= 0 else "FAIL"
    if sized_n is not None:
        _lo, hi = env.interval_of(bname)
        if hi is not None and hi <= sized_n:
            return None
        if _lo is not None and _lo > sized_n and entry_lit is not None \
                and entry_lit < _lo:
            return "FAIL"
    if entry_lit is not None:
        return (f"if ({entry_lit} < {bname} && {bname} > ({arr}).len) "
                f"{_oob_fail(arr, f'({bname} - 1)', line)};")
    return f"if ({bname} > ({arr}).len) {_oob_fail(arr, f'({bname} - 1)', line)};"


# ------------------------------------------------------------------
# PERF2: counted <= / >= loops, stride steps, affine counter
# indices a[ctr + c] / a[ctr - c], nonneg entry expressions
# (j = p * p), sized-array / array-literal / push-fill length
# facts, and hoisted restrict data/len pointers (analyze_hoists
# at the end of this file). Same prove-then-elide contract as
# H1/H2: a hoisted guard traps before the loop exactly when a
# covered access would be out of bounds on some iteration, and
# no proof is recorded when the loop provably never runs or the
# access is statically out of bounds (the per-access check then
# traps at the real iteration, preserving earlier side effects).
# ------------------------------------------------------------------

def _expr_nonneg(node, env):
    """True when `node` provably evaluates to >= 0 (or traps on
    checked overflow first, in safe mode)."""
    lo, _hi = _interval(node, env)
    if lo is not None and lo >= 0:
        return True
    if _is_len_call(node):
        return True
    if isinstance(node, A.BinOp) and node.op == "*":
        # x * x (syntactically equal vars) is a square.
        if _is_var(node.left) and _is_var(node.right, node.left.name):
            return True
        return (_expr_nonneg(node.left, env)
                and _expr_nonneg(node.right, env))
    if isinstance(node, A.BinOp) and node.op == "+":
        return (_expr_nonneg(node.left, env)
                and _expr_nonneg(node.right, env))
    if isinstance(node, A.BinOp) and node.op == "%":
        return _expr_nonneg(node.left, env) and _expr_nonneg(node.right, env) \
            and _interval(node.right, env)[0] not in (None, 0)
    return False


def _step_discipline(body, ctr, op, env):
    """PERF2 stride discipline: exactly one write to `ctr` in the
    body, the last direct child, `ctr = ctr <op> step` with step
    a literal >= 1 or a var proven >= 1 and invariant in the
    body. Returns the step node, or None."""
    if not body.stmts:
        return None
    sites = _write_sites(body, ctr)
    if len(sites) != 1 or sites[0] is not body.stmts[-1]:
        return None
    last = body.stmts[-1]
    if not isinstance(last, A.Assign) or last.name != ctr:
        return None
    e = last.expr
    if not (isinstance(e, A.BinOp) and e.op == op
            and _is_var(e.left, ctr)):
        return None
    step = e.right
    if _is_intlit(step):
        return step if step.value >= 1 else None
    if isinstance(step, A.Var):
        if _write_sites(body, step.name):
            return None
        lo, _hi = env.interval_of(step.name)
        if lo is not None and lo >= 1:
            return step
    return None


def _index_offset(node, ctr):
    """c when `node` is ctr, ctr + c, c + ctr, or ctr - c with
    literal c; else None. c may be negative (ctr - c form)."""
    if _is_var(node, ctr):
        return 0
    if isinstance(node, A.BinOp) and node.op == "+":
        if _is_var(node.left, ctr) and _is_intlit(node.right):
            return node.right.value
        if _is_intlit(node.left) and _is_var(node.right, ctr):
            return node.left.value
    if isinstance(node, A.BinOp) and node.op == "-" \
            and _is_var(node.left, ctr) and _is_intlit(node.right):
        return -node.right.value
    return None


def _candidate_arrays_offset(body, ctr):
    """Distinct Var bases of Index nodes whose index is affine
    in ctr with a literal offset (see _index_offset)."""
    out = []

    def rec(node):
        if isinstance(node, A.FieldAccess) and isinstance(node.base, A.Index):
            rec(node.base.index)
            rec(node.base.base)
            return
        if isinstance(node, A.Index) and isinstance(node.base, A.Var) \
                and _index_offset(node.index, ctr) is not None \
                and node.base.name not in out:
            out.append(node.base.name)
        for c in _children(node):
            rec(c)

    rec(body)
    return out


def _bound_form(node):
    """Classify a loop bound expression:
    ("lit", v) / ("var", name, delta) for var, var + c, var - c /
    ("len", arr, delta) for len(arr), len(arr) + c, len(arr) - c.
    Else None."""
    if _is_intlit(node):
        return ("lit", node.value)
    if isinstance(node, A.Var):
        return ("var", node.name, 0)
    if _is_len_call(node):
        arg = node.args[0] if isinstance(node, A.Call) else node.base
        if _is_var(arg):
            return ("len", arg.name, 0)
        return None
    if isinstance(node, A.BinOp) and node.op in ("+", "-") \
            and _is_intlit(node.right):
        delta = node.right.value if node.op == "+" else -node.right.value
        inner = _bound_form(node.left)
        if inner is not None and inner[0] in ("var", "len"):
            return (inner[0], inner[1], inner[2] + delta)
    return None


def _len_fact(env, arr):
    """(base, offset) exact-length fact for `arr`, or None. A
    sized length is the base-None special case."""
    fact = env.len_fact.get(arr)
    if fact is not None:
        return fact
    n = env.sized.get(arr)
    if n is not None:
        return (None, n)
    return None


def _perf2_entry(stmt, stmts, pos, env, ctr, ascending, strict,
                 bound):
    """Entry validation for _try_perf2: (entry, elo, ehi,
    entry_code, entry_stable, min_ctr) or None. The guard
    re-evaluates the entry expression, so entry_stable requires
    its vars unwritten between the entry write and the loop and
    in the body."""
    body = stmt.body
    k, w = _nearest_entry(stmts, pos, ctr)
    if w is None or not isinstance(w, (A.Let, A.Assign)):
        return None
    if _entry_stale(stmts, k, pos, ctr):
        return None
    entry = w.expr
    elo, ehi = _interval(entry, env)
    entry_code = _c_expr(entry)
    entry_stable = entry_code is not None \
        and ctr not in _vars_in(entry)
    if entry_stable:
        for v in _vars_in(entry):
            if _write_sites(body, v) or any(
                    _write_sites(s, v) for s in stmts[k + 1:pos]):
                entry_stable = False
                break
    if ascending:
        if not _expr_nonneg(entry, env):
            return None
        min_ctr = elo if elo is not None else 0
    else:
        # Lower bound L must keep every counter value >= 0 (for
        # `>` the smallest value is L + 1, so L >= -1 suffices),
        # and the entry value caps the largest index.
        if bound[0] == "lit":
            l_lo = bound[1]
        elif bound[0] == "var":
            lo, _hi = env.interval_of(bound[1])
            l_lo = None if lo is None else lo + bound[2]
        else:
            l_lo = bound[2]  # len(arr) >= 0
        floor = -1 if strict else 0
        if l_lo is None or l_lo < floor:
            return None
        min_ctr = l_lo + 1 if strict else l_lo
        if ehi is None and not entry_stable:
            return None
    return (entry, elo, ehi, entry_code, entry_stable, min_ctr)


def _try_perf2(stmt, stmts, pos, env):
    """PERF2 counted-loop proof. Ascending: `while ctr < B` /
    `while ctr <= B`, entry proven >= 0, stride step >= 1 last;
    covers a[ctr + c] when entry + c >= 0. Descending:
    `while ctr > L` / `while ctr >= L` with L proven >= 0
    (L >= -1 for `>`), stride decrement last; covers a[ctr + c]
    when the smallest counter value plus c is >= 0. B / L may be
    a literal, a var (+/- literal), or len(arr) (+/- literal).
    One guard per (array, offset) pair, simplified away when a
    sized / literal / push-fill length fact proves it."""
    body = stmt.body
    cond = stmt.cond
    if not (isinstance(cond, A.BinOp)
            and cond.op in ("<", "<=", ">", ">=")
            and isinstance(cond.left, A.Var)):
        return []
    ctr = cond.left.name
    ascending = cond.op in ("<", "<=")
    strict = cond.op in ("<", ">")
    bound = _bound_form(cond.right)
    if bound is None:
        return []
    if bound[0] == "var" and _write_sites(body, bound[1]):
        return []
    if _step_discipline(body, ctr,
                        "+" if ascending else "-", env) is None:
        return []
    got = _perf2_entry(stmt, stmts, pos, env, ctr, ascending,
                       strict, bound)
    if got is None:
        return []
    entry, elo, ehi, entry_code, entry_stable, min_ctr = got
    triples = []
    for arr in _candidate_arrays_offset(body, ctr):
        if not _is_array_type(env.type_of(arr)):
            continue
        if not _array_ok(body, arr):
            continue
        offsets = {}
        for use in _collect_uses(
                body, arr,
                lambda ix: _index_offset(ix, ctr) is not None):
            offsets.setdefault(_index_offset(use.index, ctr),
                               []).append(id(use))
        fact = _len_fact(env, arr)
        for c, ids in sorted(offsets.items()):
            if min_ctr + c < 0:
                continue
            guard = _perf2_guard(stmt, arr, c, ascending, strict,
                                 bound, entry, entry_code,
                                 entry_stable, elo, ehi, fact, env)
            if guard == "SKIP":
                continue
            triples.append((ids, guard))
    return triples


def _perf2_guard_asc_lit(stmt, arr, delta, strict, bound, entry,
                         entry_code, entry_stable, fact):
    bval = bound[1]
    if _is_intlit(entry):
        runs = entry.value < bval if strict else entry.value <= bval
        if not runs:
            return "SKIP"
    if fact is not None and fact[0] is None:
        if bval + delta < fact[1]:
            return None
        return "SKIP"  # statically OOB: per-access trap
    if not entry_stable and not _is_intlit(entry):
        return "SKIP"
    runs_code = f"({entry_code}) < {bval}" if strict \
        else f"({entry_code}) <= {bval}"
    if _is_intlit(entry):
        runs_code = "1"
    return (f"if ({runs_code} && {bval} >= ({arr}).len - ({delta})) "
            f"{_oob_fail(arr, f'({arr}).len', stmt.line)};")


def _perf2_guard_asc_var(stmt, arr, delta, strict, bound, entry,
                         entry_code, entry_stable, fact, env):
    name, bdelta = bound[1], bound[2]
    if fact is not None and fact[0] == name:
        # len(arr) == name + fact_offset.
        if bdelta + delta < fact[1]:
            return None
        return "SKIP"
    blo, bhi = env.interval_of(name)
    if fact is not None and fact[0] is None and bhi is not None:
        if bhi + bdelta + delta < fact[1]:
            return None
        if blo is not None and blo + bdelta + delta >= fact[1] \
                and _is_intlit(entry):
            return "SKIP"
    if not entry_stable:
        return "SKIP"
    bcode = name if bdelta == 0 else f"({name} + ({bdelta}))"
    runs_code = f"({entry_code}) < {bcode}" if strict \
        else f"({entry_code}) <= {bcode}"
    # max index >= len  <=>  B >= len - delta (no overflow:
    # len - delta is bounded by the literal delta).
    return (f"if ({runs_code} && {bcode} >= ({arr}).len - ({delta})) "
            f"{_oob_fail(arr, f'({arr}).len', stmt.line)};")


def _perf2_guard_desc(stmt, arr, c, strict, bound, entry,
                      entry_code, entry_stable, elo, ehi, fact):
    # Largest index is entry + c.
    if fact is not None and fact[0] is None and ehi is not None:
        if ehi + c < fact[1]:
            return None
        if elo is not None and elo + c >= fact[1]:
            return "SKIP"
    if bound[0] == "len" and bound[1] != arr:
        return "SKIP"
    eform = _bound_form(entry)
    if eform is not None and eform[0] == "len" and eform[1] == arr:
        if eform[2] + c < 0:
            return None
        return "SKIP"
    if not entry_stable:
        return "SKIP"
    if bound[0] == "lit":
        lcode = str(bound[1])
    elif bound[0] == "var":
        lcode = bound[1] if bound[2] == 0 \
            else f"({bound[1]} + ({bound[2]}))"
    else:
        lcode = f"({bound[1]}).len" if bound[2] == 0 \
            else f"(({bound[1]}).len + ({bound[2]}))"
    runs_code = f"({entry_code}) > {lcode}" if strict \
        else f"({entry_code}) >= {lcode}"
    return (f"if ({runs_code} && ({entry_code}) >= ({arr}).len - ({c})) "
            f"{_oob_fail(arr, f'({arr}).len', stmt.line)};")


def _perf2_guard(stmt, arr, c, ascending, strict, bound, entry,
                 entry_code, entry_stable, elo, ehi, fact, env):
    """Guard C text for one (array, offset), None when a length
    fact proves the access, or "SKIP" for no proof (never runs,
    statically out of bounds, or an entry expression the guard
    cannot safely re-evaluate)."""
    if not ascending:
        return _perf2_guard_desc(stmt, arr, c, strict, bound, entry,
                                 entry_code, entry_stable, elo, ehi,
                                 fact)
    # Largest index is B - 1 + c (`<`) or B + c (`<=`); delta is
    # chosen so max index == B + delta.
    delta = c - 1 if strict else c
    if bound[0] == "lit":
        return _perf2_guard_asc_lit(stmt, arr, delta, strict, bound,
                                    entry, entry_code, entry_stable,
                                    fact)
    if bound[0] == "len":
        if bound[1] != arr:
            return "SKIP"
        # B == len(arr) + bound_delta; safe iff the largest index
        # stays below len(arr).
        return None if bound[2] + delta < 0 else "SKIP"
    return _perf2_guard_asc_var(stmt, arr, delta, strict, bound,
                                entry, entry_code, entry_stable,
                                fact, env)


def _set_len_from_expr(env, name, expr, ann=""):
    """Record sized / exact-length facts for `name` bound to
    `expr` (annotation `ann` when present); clear stale facts
    when the expression proves nothing."""
    env.sized.pop(name, None)
    env.len_fact.pop(name, None)
    n = _sized_len(ann)
    if n is not None:
        env.sized[name] = n
        env.len_fact[name] = (None, n)
        return
    if isinstance(expr, A.ArrayLit):
        env.len_fact[name] = (None, len(expr.elems))
        return
    if isinstance(expr, A.Var):
        fact = _len_fact(env, expr.name)
        if fact is not None:
            env.len_fact[name] = fact
        if expr.name in env.sized:
            env.sized[name] = env.sized[expr.name]


def _place_root(node):
    while isinstance(node, (A.FieldAccess, A.Index,
                            A.TupleIndex)):
        node = node.base
    return node.name if isinstance(node, A.Var) else None


# Builtins that cannot change a caller's length. Any other
# call may take a mut (inout) argument and push/rebind
# through it, so length facts for argument roots die.
_PURE_CALLS = frozenset({
    "len", "refcount", "abs", "min", "max", "str", "int",
    "float", "bool", "print", "println", "eprint",
    "eprintln", "type_of", "weak_new", "weak_alive",
    "weak_get", "is_null", "sqrt", "floor", "ceil",
    "round", "pow", "log", "exp", "sin", "cos", "tan",
})


def _call_arg_roots(node, own_only=False):
    roots = set()
    if own_only:
        # Only this statement's own expressions: nested
        # blocks/loops are analyzed as their own
        # statements, and defer/spawn/lambda bodies do
        # not run here.
        stack = [node]
        nodes = []
        while stack:
            n = stack.pop()
            if n is not node and isinstance(
                    n, (A.Block, A.Defer, A.Spawn, A.Lambda)):
                continue
            nodes.append(n)
            stack.extend(_children(n))
    else:
        nodes = _walk(node)
    for n in nodes:
        _node_arg_roots(n, roots)
    return roots


def _node_arg_roots(n, roots):
    """Add the place roots one call node may mutate."""
    if isinstance(n, A.Call):
        _direct_call_roots(n, roots)
    elif isinstance(n, A.MethodCall):
        _method_arg_roots(n, roots)
    elif isinstance(n, A.IndirectCall):
        for a in n.args:
            r = _place_root(a)
            if r:
                roots.add(r)


def _direct_call_roots(n, roots):
    if n.name == "push":
        if n.args:
            r = _place_root(n.args[0])
            if r:
                roots.add(r)
    elif n.name not in _PURE_CALLS:
        for a in n.args:
            r = _place_root(a)
            if r:
                roots.add(r)


def _method_arg_roots(n, roots):
    if n.method == "push":
        r = _place_root(n.base)
        if r:
            roots.add(r)
    elif n.method not in _PURE_CALLS:
        for a in [n.base] + list(n.args):
            r = _place_root(a)
            if r:
                roots.add(r)


def _invalidate_push_facts(node, env):
    """push(x, ...) / x.push(...) changes len(x): drop its
    length facts. A mut (inout) parameter is a true
    write-back place, so any other call can also change
    the length of an array passed to it: drop length
    facts for every call-argument root."""
    for target in _call_arg_roots(node):
        env.len_fact.pop(target, None)
        env.sized.pop(target, None)


def _fill_loop_fact(stmt, stmts, pos, env):
    """PERF2 push-fill length fact: `while ctr < B` / `<= B`
    (entry literal L, step 1 last) whose body only pushes to
    one array `a` (exactly one push per iteration, no other
    writes/calls/exits) gives len(a) == initial + trips after
    the loop. Returns [(arr, fact), ...] or None. `env` is the
    pre-loop environment."""
    if not isinstance(stmt, A.While):
        return None
    cond = stmt.cond
    if not (isinstance(cond, A.BinOp) and cond.op in ("<", "<=")
            and isinstance(cond.left, A.Var)):
        return None
    ctr = cond.left.name
    if not _counter_discipline(stmt.body, ctr, "+"):
        return None
    k, w = _nearest_entry(stmts, pos, ctr)
    if w is None or not isinstance(w, (A.Let, A.Assign)) \
            or _entry_stale(stmts, k, pos, ctr) \
            or not _is_intlit(w.expr) or w.expr.value < 0:
        return None
    entry_lit = w.expr.value
    pushes = []
    for s in stmt.body.stmts[:-1]:
        if isinstance(s, A.ExprStmt) and isinstance(s.expr, A.Call) \
                and s.expr.name == "push" and len(s.expr.args) == 2 \
                and _is_var(s.expr.args[0]):
            pushes.append(s.expr.args[0].name)
        elif isinstance(s, A.ExprStmt) \
                and isinstance(s.expr, A.MethodCall) \
                and s.expr.method == "push" and _is_var(s.expr.base):
            pushes.append(s.expr.base.name)
        else:
            return None
    if not pushes or len(set(pushes)) != len(pushes):
        return None
    if ctr in pushes or _subtree_has_kind(
            stmt.body, (A.Break, A.Continue, A.Return, A.Spawn,
                        A.Defer)):
        return None
    # Pushed values must not read any array being filled
    # (its length changes) — reading ctr is fine.
    for s in stmt.body.stmts[:-1]:
        arg = s.expr.args[1] if isinstance(s.expr, A.Call) \
            else (s.expr.args[0] if s.expr.args else None)
        if arg is not None and set(pushes) & set(_vars_in(arg)):
            return None
    initials = {}
    for arr in pushes:
        fact0 = _len_fact(env, arr)
        if fact0 is None or fact0[0] is not None:
            return None
        initials[arr] = fact0[1]
    bound = _bound_form(cond.right)
    if bound is None or bound[0] == "len":
        return None
    strict = cond.op == "<"
    if bound[0] == "lit":
        trips = bound[1] - entry_lit if strict \
            else bound[1] - entry_lit + 1
        return [(arr, (None, initials[arr] + max(trips, 0)))
                for arr in pushes]
    name, bdelta = bound[1], bound[2]
    if _write_sites(stmt.body, name):
        return None
    blo, _bhi = env.interval_of(name)
    # trips == name + bdelta - entry_lit (+1 when <=), which is
    # only the true count when the loop cannot start past the
    # bound (otherwise trips clamp at 0).
    need = entry_lit - bdelta if strict else entry_lit - bdelta - 1
    if blo is None or blo < need:
        return None
    return [(arr, (name, initials[arr] + bdelta - entry_lit
                    + (0 if strict else 1))) for arr in pushes]


def _try_h1(stmt, stmts, pos, env):
    body = stmt.body
    cond = stmt.cond
    if not (isinstance(cond, A.BinOp) and cond.op == "<"
            and isinstance(cond.left, A.Var)):
        return []
    ctr = cond.left.name
    bound_expr = cond.right
    # H1-P2: entry literal.
    _k, w = _nearest_entry(stmts, pos, ctr)
    if w is None or not isinstance(w, (A.Let, A.Assign)):
        return []
    if _entry_stale(stmts, _k, pos, ctr):
        return []
    if not _is_intlit(w.expr) or w.expr.value < 0:
        return []
    entry_lit = w.expr.value
    # H1-P4/P5: counter discipline.
    if not _counter_discipline(body, ctr, "+"):
        return []
    # Bound form.
    if isinstance(bound_expr, (A.Call, A.MethodCall)):
        bound_kind = "len"
    elif _is_intlit(bound_expr):
        bound_kind = "lit"
        bound = ("lit", bound_expr.value)
    elif isinstance(bound_expr, A.Var):
        bound_kind = "var"
        bound = ("var", bound_expr.name)
        if _write_sites(body, bound_expr.name):
            return []
    else:
        return []
    if bound_kind == "len":
        # Candidate arrays: bases of a[ctr] uses in the body.
        triples = []
        for arr in _candidate_arrays(body, ctr):
            if not _is_array_type(env.type_of(arr)):
                continue
            if not _array_ok(body, arr):
                continue
            if not _is_len_of(bound_expr, arr):
                continue
            uses = _collect_uses(body, arr, lambda ix: _is_var(ix, ctr))
            if uses:
                triples.append(([id(u) for u in uses], None))
        return triples
    triples = []
    for arr in _candidate_arrays(body, ctr):
        if not _is_array_type(env.type_of(arr)):
            continue
        if not _array_ok(body, arr):
            continue
        g = _guard_for_bound(bound_kind, arr, bound, entry_lit, env, stmt.line)
        if g in ("FAIL", "NEVER"):
            continue
        uses = _collect_uses(body, arr, lambda ix: _is_var(ix, ctr))
        if uses:
            triples.append(([id(u) for u in uses], g))
    return triples


def _candidate_arrays(body, ctr):
    """Distinct Var bases of Index nodes in `body` whose index is
    exactly Var(ctr). (FieldAccess-base Indexes excluded.)"""
    out = []

    def rec(node):
        if isinstance(node, A.FieldAccess) and isinstance(node.base, A.Index):
            rec(node.base.index)
            rec(node.base.base)
            return
        if isinstance(node, A.Index) and isinstance(node.base, A.Var) \
                and _is_var(node.index, ctr) and node.base.name not in out:
            out.append(node.base.name)
        for c in _children(node):
            rec(c)

    rec(body)
    return out


def _try_h1d(stmt, stmts, pos, env):
    body = stmt.body
    cond = stmt.cond
    if not (isinstance(cond, A.BinOp) and cond.op == ">"
            and isinstance(cond.left, A.Var)):
        return []
    ctr = cond.left.name
    lexpr = cond.right
    # H1D-P2/P3: L literal >= 0, or var with proven lo >= 0, invariant.
    if _is_intlit(lexpr):
        if lexpr.value < 0:
            return []
        l_iv = (lexpr.value, lexpr.value)
        l_code = str(lexpr.value)
    elif isinstance(lexpr, A.Var):
        lo, _hi = env.interval_of(lexpr.name)
        if lo is None or lo < 0:
            return []
        if _write_sites(body, lexpr.name):
            return []
        l_iv = env.interval_of(lexpr.name)
        l_code = lexpr.name
    else:
        return []
    # H1D-P4: entry write with a compile-time interval.
    _k, w = _nearest_entry(stmts, pos, ctr)
    if w is None or not isinstance(w, (A.Let, A.Assign)):
        return []
    if _entry_stale(stmts, _k, pos, ctr):
        return []
    entry_expr = w.expr
    elo, ehi = _interval(entry_expr, env)
    if ehi is None:
        return []
    # Never runs: entry hi <= L lo.
    if l_iv[0] is not None and ehi <= l_iv[0]:
        return []
    # H1D-P5: decrement discipline.
    if not _counter_discipline(body, ctr, "-"):
        return []
    # Guard needs the entry *value*, not the interval bound: E must
    # be stable (its vars unwritten between the entry write and the
    # loop) or a singleton interval.
    e_code = _c_expr(entry_expr)
    stable = e_code is not None
    if stable:
        for v in _vars_in(entry_expr):
            for s in stmts[_k + 1:pos]:
                if _write_sites(s, v):
                    stable = False
    singleton = (elo is not None and elo == ehi)
    if not stable and not singleton:
        return []
    if singleton:
        e_val = str(elo)
    else:
        e_val = e_code
    triples = []
    for arr in _candidate_arrays_h1d(body, ctr):
        if not _is_array_type(env.type_of(arr)):
            continue
        if not _array_ok(body, arr):
            continue
        uses_k = _collect_uses(body, arr, lambda ix: _is_var(ix, ctr))
        uses_km1 = _collect_uses(
            body, arr,
            lambda ix: isinstance(ix, A.BinOp) and ix.op == "-"
            and _is_var(ix.left, ctr) and _is_intlit(ix.right, 1))
        uses = uses_k + uses_km1
        if not uses:
            continue
        if uses_k:
            cmp = ">="  # entry k >= len(a) traps the a[k] use
        else:
            cmp = ">"   # only a[k-1]: entry k > len(a) traps it
        idx_code = e_val if uses_k else f"({e_val} - 1)"
        if singleton:
            guard = (f"if ({e_val} > ({l_code}) && {e_val} {cmp} ({arr}).len) "
                     f"{_oob_fail(arr, idx_code, stmt.line)};")
            # Static entry check for a literal L.
            if _is_intlit(lexpr) and elo <= lexpr.value:
                continue
        else:
            guard = (f"if (({e_val}) > ({l_code}) && ({e_val}) {cmp} ({arr}).len) "
                     f"{_oob_fail(arr, idx_code, stmt.line)};")
        triples.append(([id(u) for u in uses], guard))
    return triples


def _candidate_arrays_h1d(body, ctr):
    out = []

    def rec(node):
        if isinstance(node, A.FieldAccess) and isinstance(node.base, A.Index):
            rec(node.base.index)
            rec(node.base.base)
            return
        if isinstance(node, A.Index) and isinstance(node.base, A.Var):
            ix = node.index
            ok = _is_var(ix, ctr) or (
                isinstance(ix, A.BinOp) and ix.op == "-"
                and _is_var(ix.left, ctr) and _is_intlit(ix.right, 1))
            if ok and node.base.name not in out:
                out.append(node.base.name)
        for c in _children(node):
            rec(c)

    rec(body)
    return out


def _try_h2(stmt, env):
    body = stmt.body
    ctr = stmt.name
    it = stmt.expr
    bound = None       # ("len",) / ("lit", v) / ("var", name)
    guard_kind = None  # "range" | "rangelit"
    start_lit = None
    if isinstance(it, A.Call) and it.name == "range" and len(it.args) == 1:
        arg = it.args[0]
        guard_kind = "range"
        if _is_intlit(arg):
            bound = ("lit", arg.value)
        elif isinstance(arg, A.Var):
            bound = ("var", arg.name)
            if _write_sites(body, arg.name):
                return []
        elif isinstance(arg, (A.Call, A.MethodCall)):
            bound = ("len", arg)  # resolved per-array below
        else:
            return []
    elif isinstance(it, A.RangeLit):
        guard_kind = "rangelit"
        if not _is_intlit(it.start) or it.start.value < 0:
            return []
        start_lit = it.start.value
        e = it.end
        if _is_intlit(e):
            bound = ("lit", e.value)
            if start_lit >= e.value:
                return []
        elif isinstance(e, A.Var):
            bound = ("var", e.name)
            if _write_sites(body, e.name):
                return []
        elif isinstance(e, (A.Call, A.MethodCall)):
            bound = ("len", e)
        else:
            return []
    else:
        return []
    # H2-P3 (belt & braces on top of the checker rule): no write to
    # the loop variable anywhere in the body.
    if _write_sites(body, ctr):
        return []
    triples = []
    for arr in _candidate_arrays(body, ctr):
        if not _is_array_type(env.type_of(arr)):
            continue
        if not _array_ok(body, arr):
            continue
        if bound[0] == "len":
            if not _is_len_of(bound[1], arr):
                continue
            g = None
        elif guard_kind == "range":
            g = _guard_for_bound("range", arr, bound, None, env, stmt.line)
            if g in ("FAIL", "NEVER"):
                continue
            # range(n) guard needs no entry condition: n > len(a)
            # already implies n >= 1, i.e. the loop runs.
            if bound[0] == "lit" and bound[1] <= 0:
                continue
        else:  # rangelit with lit/var end
            g = _guard_for_bound("rangelit", arr, bound, start_lit, env, stmt.line)
            if g in ("FAIL", "NEVER"):
                continue
        uses = _collect_uses(body, arr, lambda ix: _is_var(ix, ctr))
        if uses:
            triples.append(([id(u) for u in uses], g))
    return triples


def _mod_fact(expr, env):
    """B2 (R3-P2(b)): (rel_bound, interval) for `x % n` assigned to
    a var, when x >= 0 and n > 0 are proven; else None. The
    interval is [0, n_hi-1] (n's upper end, if known)."""
    if not (isinstance(expr, A.BinOp) and expr.op == "%"
            and isinstance(expr.left, A.Var)
            and isinstance(expr.right, A.Var)):
        return None
    xlo, _xhi = env.interval_of(expr.left.name)
    nlo, nhi = env.interval_of(expr.right.name)
    if xlo is None or xlo < 0 or nlo is None or nlo <= 0:
        return None
    iv = None if nhi is None else (0, nhi - 1)
    return (expr.right.name, iv)


def _has_continue(node):
    """B2 (R1): True when `node` holds a `continue` that targets
    the enclosing loop — i.e. a Continue NOT nested inside an inner
    While/For (whose continue targets that inner loop)."""
    if isinstance(node, A.Continue):
        return True
    if isinstance(node, (A.While, A.For)):
        return False
    for c in _children(node):
        if _has_continue(c):
            return True
    return False


def _ring_candidates(stmt, stmts, pos, env):
    """B3 (O1-S2): per ring var (idx, w_hi, wcode, p_inc, p_reset)
    for the ring-reset idiom in `stmt`'s body — same preconditions
    as _try_r1 (R1-P2/P3/P4): exactly one `idx = idx + 1`
    increment, exactly one reset If (== / >= w, no else,
    then-branch exactly one `idx = c` IntLit), w >= 1 and
    invariant, entry literal, no `continue` between increment and
    reset. w_hi is w's interval upper end when known (literal w:
    the literal; var w: env hi), else None; wcode is w's C
    rendering for the guard. _try_r1 and _body_env both consume
    this (the latter for the O1-S2 loop-top ring fact)."""
    body = stmt.body
    incs = {}
    for p, s in enumerate(body.stmts):
        if isinstance(s, A.Assign) and isinstance(s.expr, A.BinOp) \
                and s.expr.op == "+" and _is_var(s.expr.left, s.name) \
                and _is_intlit(s.expr.right, 1):
            incs.setdefault(s.name, []).append(p)
    out = []
    for idx, plist in incs.items():
        if len(plist) != 1:
            continue
        p_inc = plist[0]
        resets = []
        for q, s in enumerate(body.stmts):
            if q <= p_inc or not isinstance(s, A.If):
                continue
            if s.els is not None:
                continue
            cond = s.cond
            if not (isinstance(cond, A.BinOp)
                    and cond.op in ("==", ">=")
                    and _is_var(cond.left, idx)):
                continue
            wnode = cond.right
            if not (isinstance(wnode, A.Var) or _is_intlit(wnode)):
                continue
            if len(s.then.stmts) != 1:
                continue
            rs = s.then.stmts[0]
            if not (isinstance(rs, A.Assign) and rs.name == idx
                    and _is_intlit(rs.expr)):
                continue
            resets.append((q, wnode, rs.expr.value))
        if len(resets) != 1:
            continue
        p_reset, wnode, cval = resets[0]
        # R1-P4: the only writes to idx are the increment and the
        # reset's own assignment.
        if len(_write_sites(body, idx)) != 2:
            continue
        # R1-P2: w invariant and >= 1.
        if isinstance(wnode, A.Var):
            if _write_sites(body, wnode.name):
                continue
            wlo, whi = env.interval_of(wnode.name)
            if wlo is None or wlo < 1:
                continue
            w_hi = whi
            wcode = wnode.name
        else:
            if wnode.value < 1:
                continue
            w_hi = wnode.value
            wcode = str(wnode.value)
        # R1-P3: entry literal.
        _k, w = _nearest_entry(stmts, pos, idx)
        if w is None or not isinstance(w, (A.Let, A.Assign)):
            continue
        if _entry_stale(stmts, _k, pos, idx):
            continue
        if not _is_intlit(w.expr) or w.expr.value < 0:
            continue
        entry_lit = w.expr.value
        if isinstance(wnode, A.Var):
            if entry_lit != 0 or cval != 0:
                continue
        else:
            if entry_lit >= wnode.value or cval < 0 \
                    or cval >= wnode.value:
                continue
        # B2 soundness (DESIGN.md gap): no `continue` between the
        # increment and the reset — it would skip the reset and the
        # next iteration could start with idx == w.
        if any(_has_continue(s)
               for s in body.stmts[p_inc + 1:p_reset]):
            continue
        out.append((idx, w_hi, wcode, p_inc, p_reset))
    return out


def _try_r1(stmt, stmts, pos, env):
    """B2 R1 — ring-buffer reset idiom. Returns a list of
    (covered_ids, guard) triples for the enclosing loop `stmt`
    (While or For). The guard attaches to `stmt` itself.
    Recognition lives in _ring_candidates (B3); this keeps only
    the array/coverage work."""
    body = stmt.body
    triples = []
    for idx, _w_hi, wcode, p_inc, p_reset in \
            _ring_candidates(stmt, stmts, pos, env):
        for arr in _candidate_arrays(body, idx):
            if not _is_array_type(env.type_of(arr)):
                continue
            if not _array_ok(body, arr):
                continue
            ids = []
            for sp, s in enumerate(body.stmts):
                if sp < p_inc or sp > p_reset:
                    uses = _collect_uses(
                        s, arr, lambda ix, _idx=idx: _is_var(ix, _idx))
                    ids.extend(id(u) for u in uses)
            if ids:
                guard = f"if ({wcode} > ({arr}).len) {_oob_fail(arr, f'({wcode} - 1)', stmt.line)};"
                triples.append((ids, guard))
    return triples


# ------------------------------------------------------------------
# Fix 2 (a2) + (b)
# ------------------------------------------------------------------

def _scan_o1_cond(stmt, env, plain):
    """Fix 2 (a2): scan a While cond's bound BinOp(s) with the
    pre-loop env. Only the bound (cond.right) is scanned, and only
    when no var in it is written in the body — the bound is
    re-evaluated every iteration, so the pre-loop env is valid for
    it only under that gate. The counter (cond.left) is never
    scanned: it varies across iterations. Reuses _scan_o1_uses, so
    the Defer/Spawn skip applies automatically."""
    cond = stmt.cond
    if not (isinstance(cond, A.BinOp) and cond.op in ("<", ">")
            and isinstance(cond.left, A.Var)):
        return
    bound = cond.right
    if any(_write_sites(stmt.body, v) for v in _vars_in(bound)):
        return
    _scan_o1_uses(bound, env, plain)


def _loop_runs_entry(stmt, env):
    """Fix 2 (b): True when the loop provably runs >= 1 iteration
    at first entry, judged with the env at the loop statement.
    While `<`: counter's max entry value < bound's min; `>`:
    counter's min > bound's max. For range(arg): arg >= 1. For
    RangeLit s..e: s_hi < e_lo. For an IntLit iterable: value >= 1.
    For a Var iterable: a sized array runs iff its length > 0, an
    int count iff its interval lo >= 1. Anything else: False.
    Uses the env at the loop statement (the first-entry env), NOT
    the body env — the body env already assumes the loop runs,
    which would be circular."""
    if isinstance(stmt, A.While):
        cond = stmt.cond
        if not (isinstance(cond, A.BinOp)
                and isinstance(cond.left, A.Var)):
            return False
        ctr_lo, ctr_hi = env.interval_of(cond.left.name)
        blo, bhi = _interval(cond.right, env)
        if cond.op == "<":
            return (ctr_hi is not None and blo is not None
                    and ctr_hi < blo)
        if cond.op == ">":
            return (ctr_lo is not None and bhi is not None
                    and ctr_lo > bhi)
        return False
    if isinstance(stmt, A.For):
        it = stmt.expr
        if isinstance(it, A.Call) and it.name == "range" \
                and len(it.args) == 1:
            lo, _hi = _interval(it.args[0], env)
            return lo is not None and lo >= 1
        if isinstance(it, A.RangeLit):
            _slo, shi = _interval(it.start, env)
            elo, _ehi = _interval(it.end, env)
            return (shi is not None and elo is not None
                    and shi < elo)
        if _is_intlit(it):
            return it.value >= 1
        if isinstance(it, A.Var):
            n = env.sized.get(it.name)
            if n is not None:
                return n > 0
            lo, _hi = env.interval_of(it.name)
            return lo is not None and lo >= 1
        return False
    return False


def _may_exit_early(node, loop_depth):
    """Fix 2 (b): True when `node` can exit the enclosing function
    or loop early — a Return anywhere, or a Break/Continue not
    nested inside a loop of its own (loop_depth 0). While/For
    bodies nest one level deeper."""
    if isinstance(node, A.Return):
        return True
    if isinstance(node, (A.Break, A.Continue)) and loop_depth == 0:
        return True
    if isinstance(node, (A.While, A.For)):
        return any(_may_exit_early(c, loop_depth + 1)
                   for c in _children(node))
    return any(_may_exit_early(c, loop_depth)
               for c in _children(node))


def _prefix_early_exit(body, child):
    """Fix 2 (b): True when any statement in `body` before `child`
    can exit early (see _may_exit_early). `child` must be a direct
    child statement of `body`; when it is not found, return True
    (block the move)."""
    idx = None
    for k, s in enumerate(body.stmts):
        if s is child:
            idx = k
            break
    if idx is None:
        return True
    return any(_may_exit_early(s, 0) for s in body.stmts[:idx])


def _guard_move_target(loops, arr, free_vars, loop_runs):
    """Fix 2 (b): the loop a guard recorded for loops[-1] should
    attach to, walking outward while every crossed ancestor passes
    the four gates: (1) the child loop is a direct child statement
    of the ancestor's body, (2) the ancestor provably runs >= 1
    iteration at first entry, (3) the array and every free var are
    invariant in the ancestor's body, (4) no early exit in the
    ancestor's body before the child loop. Returns the target loop
    node; loops[-1] when no ancestor passes (B2 behavior)."""
    if not loops:
        return None
    target = loops[-1]
    # Walk outward: L = loops[j], child = loops[j+1].
    for j in range(len(loops) - 2, -1, -1):
        L = loops[j]
        child = loops[j + 1]
        # (1) child must be a direct child statement of L's body.
        if not any(s is child for s in L.body.stmts):
            break
        # (2) L provably runs >= 1 iteration at first entry.
        if not (loop_runs or {}).get(id(L), False):
            break
        # (3) the array and every free var are invariant in L's body.
        if not _array_ok(L.body, arr):
            break
        if any(_write_sites(L.body, v) for v in free_vars):
            break
        # (4) no early exit in L's body before the child loop.
        if _prefix_early_exit(L.body, child):
            break
        target = L
    return target


def _loop_ctx(loops, arr, env):
    """Innermost enclosing loop for an R-use on array `arr`:
    (loop node, body) when the array is a plain local of array type
    with no reassign/shadow/move/push/spawn in that loop's body,
    else None."""
    if not loops:
        return None
    loop = loops[-1]
    body = loop.body
    if not _is_array_type(env.type_of(arr)):
        return None
    if not _array_ok(body, arr):
        return None
    return (loop, body)


def _try_r2(ix, env, loops, covered, guards, plain, idx_guards,
            loop_runs=None):
    """B2 R2 — `a[i % n]`. Records coverage + loop guard + the `%`
    in `plain`; returns True when proven. Fix 2 (b): the guard is
    recorded on the move target (outermost provably-running,
    invariant ancestor), not unconditionally on loops[-1]."""
    if id(ix) in covered or not isinstance(ix.base, A.Var):
        return False
    arr = ix.base.name
    if arr in env.mut_names:
        return False
    idx = ix.index
    if not (isinstance(idx, A.BinOp) and idx.op == "%"
            and isinstance(idx.left, A.Var)):
        return False
    i_name = idx.left.name
    nnode = idx.right
    if isinstance(nnode, A.IntLit):
        if nnode.value <= 0:
            return False
        ncode = str(nnode.value)
    elif isinstance(nnode, A.Var):
        nlo, _nhi = env.interval_of(nnode.name)
        if nlo is None or nlo <= 0:
            return False
        ncode = nnode.name
    else:
        return False
    ilo, _ihi = env.interval_of(i_name)
    if ilo is None or ilo < 0:
        return False
    ctx = _loop_ctx(loops, arr, env)
    if ctx is None:
        return False
    _loop, body = ctx
    if isinstance(nnode, A.Var) and _write_sites(body, nnode.name):
        return False
    covered.add(id(ix))
    free_vars = [nnode.name] if isinstance(nnode, A.Var) else []
    target = _guard_move_target(loops, arr, free_vars, loop_runs)
    guards.setdefault(id(target), []).append(
        f"if ({ncode} > ({arr}).len) {_oob_fail(arr, f'({ncode} - 1)', ix.line)};")
    plain.add(id(idx))
    return True


def _lt_n(var, nnode, env):
    """B2 (R3-P2): True when `var` is proven < n. For a literal n,
    the var's absolute interval must lie in [0, n). For a var n,
    either a relational fact (var < n) or n's singleton interval
    playing the literal's role."""
    if isinstance(nnode, A.IntLit):
        lo, hi = env.interval_of(var)
        return (lo is not None and lo >= 0 and hi is not None
                and hi < nnode.value)
    if nnode.name in env.rel_of(var):
        return True
    nlo, nhi = env.interval_of(nnode.name)
    if nlo is not None and nlo == nhi:
        lo, hi = env.interval_of(var)
        return (lo is not None and lo >= 0 and hi is not None
                and hi < nlo)
    return False


def _r3_guard(env, iname, kname, nhi, ncode, arr, line):
    """R3 guard C text: the tight interval bound when both
    index hi's are known (see _try_r3), else coarse n*n."""
    ilo, ihi = env.interval_of(iname)
    klo, khi = env.interval_of(kname)
    if (ihi is not None and khi is not None
            and ilo is not None and ilo >= 0
            and klo is not None and klo >= 0
            and nhi is not None and ihi < nhi and khi < nhi):
        return (f"if ({ihi} * {ncode} + {khi} >= ({arr}).len) "
                f"{_oob_fail(arr, f'({ihi} * {ncode} + {khi})', line)};")
    return (f"if ({ncode} * {ncode} > ({arr}).len) "
            f"{_oob_fail(arr, f'({ncode} * {ncode} - 1)', line)};")


def _try_r3(ix, env, loops, covered, guards, plain, idx_guards,
            loop_runs=None):
    """B2 R3 — `a[i*n+k]` (and the `k+i*n` / `n*i` orders).
    Records coverage + loop guard + the `*` and `+` in `plain`.
    Fix 2 (b): the guard is recorded on the move target, not
    unconditionally on loops[-1]."""
    if id(ix) in covered or not isinstance(ix.base, A.Var):
        return False
    arr = ix.base.name
    if arr in env.mut_names:
        return False
    idx = ix.index
    if not (isinstance(idx, A.BinOp) and idx.op == "+"):
        return False
    mul = None
    kname = None
    for side_a, side_b in ((idx.left, idx.right),
                           (idx.right, idx.left)):
        if (isinstance(side_a, A.BinOp) and side_a.op == "*"
                and isinstance(side_b, A.Var)):
            mul, kname = side_a, side_b.name
            break
    if mul is None:
        return False
    iname = None
    nnode = None
    for side_a, side_b in ((mul.left, mul.right),
                           (mul.right, mul.left)):
        if isinstance(side_a, A.Var) and (isinstance(side_b, A.Var)
                                          or _is_intlit(side_b)):
            iname, nnode = side_a.name, side_b
            break
    if iname is None:
        return False
    # R3-P3: n in [lo, hi], 1 <= lo, hi*hi <= INT_MAX.
    if isinstance(nnode, A.IntLit):
        nlo = nhi = nnode.value
    else:
        nlo, nhi = env.interval_of(nnode.name)
    if nlo is None or nlo < 1 or nhi is None:
        return False
    if nhi * nhi > 2 ** 63 - 1:
        return False
    if not _lt_n(iname, nnode, env):
        return False
    if not _lt_n(kname, nnode, env):
        return False
    ctx = _loop_ctx(loops, arr, env)
    if ctx is None:
        return False
    _loop, body = ctx
    if isinstance(nnode, A.Var) and _write_sites(body, nnode.name):
        return False
    ncode = _c_expr(nnode)
    if ncode is None:
        return False
    # R3-GUARD (O2 fix): the guard uses the tight interval bound
    # ihi*n + khi >= len when both hi's are known with lo >= 0
    # and hi < nhi; otherwise it falls back to the coarse n*n
    # bound. The coarse bound traps correct programs whose true
    # max index is below len but n*n exceeds it (beamsearch:
    # nseq in [1,3], k in [0,1] -> true max 7 < 8, but
    # 4*4 = 16 > 8). The < nhi gate also keeps the guard's own C
    # arithmetic inside INT64 via the P3 sqrt bound
    # (ihi,khi < nhi <= 3037000499, so ihi*n + khi < nhi^2).
    guard = _r3_guard(env, iname, kname, nhi, ncode, arr, ix.line)
    covered.add(id(ix))
    free_vars = [nnode.name] if isinstance(nnode, A.Var) else []
    target = _guard_move_target(loops, arr, free_vars, loop_runs)
    guards.setdefault(id(target), []).append(guard)
    plain.add(id(mul))
    plain.add(id(idx))
    return True


def _try_r5(ix, env, loops, covered, guards, plain, idx_guards,
            loop_runs=None):
    """B2 R5 — `a[e]` with a proven absolute interval [lo, hi],
    lo >= 0. In a loop the guard goes before the innermost loop;
    straight-line it rides with the use (idx_guards). Fix 2 (b):
    the loop guard is recorded on the move target, not
    unconditionally on loops[-1]."""
    if id(ix) in covered or not isinstance(ix.base, A.Var):
        return False
    arr = ix.base.name
    if arr in env.mut_names:
        return False
    # The guard is evaluated before the index expression, so a
    # call inside the index could shrink the array after the
    # guard has passed.
    if _subtree_has_kind(ix.index,
                         (A.Call, A.MethodCall, A.IndirectCall)):
        return False
    lo, hi = _interval(ix.index, env)
    if lo is None or hi is None or lo < 0:
        return False
    if not _is_array_type(env.type_of(arr)):
        return False
    guard = f"if ({hi} >= ({arr}).len) {_oob_fail(arr, hi, ix.line)};"
    if loops:
        body = loops[-1].body
        if not _array_ok(body, arr):
            return False
        covered.add(id(ix))
        target = _guard_move_target(loops, arr, [], loop_runs)
        guards.setdefault(id(target), []).append(guard)
    else:
        covered.add(id(ix))
        idx_guards[id(ix)] = guard
    return True


INT64_MIN = -(2 ** 63)
INT64_MAX = 2 ** 63 - 1


def _reset_fact(stmt, env):
    """B3 (O1-S2b): post-reset union interval for an If with no
    else whose cond is `idx == w` / `idx >= w` (Var vs Var/IntLit)
    and whose then-branch is exactly one `idx = c` (IntLit).
    Returns (idx, (lo, hi)) — the union of [c, c] with idx's
    pre-If interval — or None. Sound with no R1 proof needed:
    after the If, idx is either c (then taken) or its pre-If
    value."""
    if not isinstance(stmt, A.If) or stmt.els is not None:
        return None
    cond = stmt.cond
    if not (isinstance(cond, A.BinOp) and cond.op in ("==", ">=")
            and _is_var(cond.left)):
        return None
    idx = cond.left.name
    if not (isinstance(cond.right, A.Var) or _is_intlit(cond.right)):
        return None
    if len(stmt.then.stmts) != 1:
        return None
    rs = stmt.then.stmts[0]
    if not (isinstance(rs, A.Assign) and rs.name == idx
            and _is_intlit(rs.expr)):
        return None
    c = rs.expr.value
    pre_lo, pre_hi = env.interval_of(idx)
    if pre_lo is None or pre_hi is None:
        return None
    return (idx, (min(c, pre_lo), max(c, pre_hi)))


def _o1_plain(node, env):
    """B3 (O1): True when a BinOp/UnaryOp's checked helper can be
    dropped — the interval proof shows the operation cannot
    overflow (and, for / %, cannot divide by zero or hit
    INT_MIN / -1). Mirrors codegen._binop_safe on the analysis's
    (loop-aware) intervals."""
    if isinstance(node, A.UnaryOp) and node.op == "-":
        lo, _hi = _interval(node.expr, env)
        # A known lo is >= -2**40 > INT_MIN, so -x cannot overflow.
        return lo is not None
    if not (isinstance(node, A.BinOp)
            and node.op in ("+", "-", "*", "/", "%")):
        return False
    # Type gate (defense in depth): a KNOWN non-int operand type
    # disqualifies the node. Float involvement already yields an
    # unknown interval, except a float Var let-bound from an int
    # literal — the gate catches that case. Codegen independently
    # gates the plain path on int operand types.
    for side in (node.left, node.right):
        if isinstance(side, A.Var):
            t = env.type_of(side.name)
            if t and t != "int":
                return False
    if node.op in ("+", "-", "*"):
        lo, hi = _interval(node, env)
        return (lo is not None and hi is not None
                and lo >= INT64_MIN and hi <= INT64_MAX)
    # / and %: divisor excludes 0, and not (dividend possibly
    # INT_MIN and divisor contains -1).
    dlo, dhi = _interval(node.right, env)
    if not ((dlo is not None and dlo >= 1)
            or (dhi is not None and dhi <= -1)):
        return False
    alo, _ahi = _interval(node.left, env)
    contains_neg1 = (dlo is None or dlo <= -1) \
        and (dhi is None or dhi >= -1)
    return not (alo is None and contains_neg1)


def _scan_o1_uses(node, env, plain):
    """B3: scan a statement's OWN expressions for O1 plain
    BinOp/UnaryOp nodes with the current env. Same traversal
    discipline as _scan_r_uses (stop at Block/While/For; If conds
    scanned; FieldAccess-base Index: scan index/base only), plus
    SKIP Defer/Spawn subtrees entirely — a deferred call's args
    are re-evaluated at block exit (codegen.py:3559-3564) and a
    spawned call runs in another thread, so the current env is
    not valid for either."""
    if isinstance(node, (list, tuple)):
        for item in node:
            _scan_o1_uses(item, env, plain)
        return
    if not hasattr(node, "__dataclass_fields__"):
        return
    if isinstance(node, (A.Block, A.While, A.For, A.Defer, A.Spawn)):
        return
    if isinstance(node, A.FieldAccess) and isinstance(node.base, A.Index):
        _scan_o1_uses(node.base.index, env, plain)
        _scan_o1_uses(node.base.base, env, plain)
        return
    if isinstance(node, (A.BinOp, A.UnaryOp)) and _o1_plain(node, env):
        plain.add(id(node))
    for c in _children(node):
        _scan_o1_uses(c, env, plain)


def _scan_r_uses(node, env, loops, covered, guards, plain, idx_guards,
                 loop_runs=None):
    """B2: scan a statement's OWN expressions for R2/R3/R5 uses
    with the current env. Does not descend into Block subtrees
    (analysed separately, with narrowed / loop-body envs) or
    While/For subtrees (their bodies are analysed as statements;
    their conds are not scanned — a cond is evaluated every
    iteration, so the outer env is not valid there). An If cond IS
    scanned (evaluated once, current env valid). FieldAccess-base
    Indexes are never uses, but their index/base exprs are scanned
    for nested uses. R2 is tried before R3 before R5: R5's interval
    could also cover an R2/R3 index, but only R2/R3 drop the
    arithmetic's checked helpers."""
    if isinstance(node, (list, tuple)):
        for item in node:
            _scan_r_uses(item, env, loops, covered, guards, plain,
                         idx_guards, loop_runs)
        return
    if not hasattr(node, "__dataclass_fields__"):
        return
    if isinstance(node, (A.Block, A.While, A.For)):
        return
    if isinstance(node, A.FieldAccess) and isinstance(node.base, A.Index):
        _scan_r_uses(node.base.index, env, loops, covered, guards,
                     plain, idx_guards, loop_runs)
        _scan_r_uses(node.base.base, env, loops, covered, guards,
                     plain, idx_guards, loop_runs)
        return
    if isinstance(node, A.Index):
        if isinstance(node.base, A.Var):
            if not _try_r2(node, env, loops, covered, guards, plain,
                           idx_guards, loop_runs):
                if not _try_r3(node, env, loops, covered, guards,
                               plain, idx_guards, loop_runs):
                    _try_r5(node, env, loops, covered, guards, plain,
                            idx_guards, loop_runs)
        for c in _children(node):
            _scan_r_uses(c, env, loops, covered, guards, plain,
                         idx_guards, loop_runs)
        return
    for c in _children(node):
        _scan_r_uses(c, env, loops, covered, guards, plain, idx_guards,
                     loop_runs)


# ------------------------------------------------------------------
# block analysis (sequential env threading)
# ------------------------------------------------------------------

def _record_triples(triples, stmt, covered, guards):
    """Record proof triples for `stmt`, dropping uses an earlier
    proof already covered (and their duplicate guard)."""
    for ids, g in triples:
        new_ids = [i for i in ids if i not in covered]
        if not new_ids:
            continue
        covered.update(new_ids)
        if g is not None:
            guards.setdefault(id(stmt), []).append(g)


def _analyze_block(stmts, env, covered, guards, plain, idx_guards,
                   loops=None, loop_runs=None):
    """Analyze stmts in order, threading `env` (mutated in place
    for this block's own copy). Nested blocks are analyzed on
    copies; their lets never leak out. `loops` is the stack of
    enclosing loop nodes (innermost last) for the R-scan's guard
    placement. B2: each statement's own expressions are scanned
    for R2/R3/R5 uses with the env at that point (before the
    statement's own env update); loop bodies are entered on the
    loop-body env (body-written intervals dropped, counted-loop
    facts applied); If arms are entered with the condition's facts
    (extended _cond_fact, singleton var-vs-var included). Fix 2
    (b): `loop_runs` maps id(loop) -> whether the loop provably
    runs >= 1 iteration at first entry; it is shared (one dict
    per function) across every nested block."""
    if loops is None:
        loops = []
    if loop_runs is None:
        loop_runs = {}
    for pos, stmt in enumerate(stmts):
        # A mut-argument call inside this statement can
        # change an argument root's length before a later
        # index use in the same statement (C argument
        # order is unspecified): facts die before scanning.
        # Let/Assign re-establish facts from their RHS
        # afterwards; loops re-derive theirs.
        for _root in _call_arg_roots(stmt, own_only=True):
            env.len_fact.pop(_root, None)
            env.sized.pop(_root, None)
        if isinstance(stmt, A.While):
            def _try_h1_pair(s=stmt, st=stmts, p=pos, e=env):
                return _try_h1(s, st, p, e) or _try_h1d(s, st, p, e)
            _record_triples(
                _proof_call("h1/h1d", [], _try_h1_pair),
                stmt, covered, guards)
            # PERF2 counted <= / >= / stride / affine-offset proof
            # (independent shape; may cover uses H1/H1-D cannot).
            _record_triples(
                _proof_call("perf2", [], _try_perf2,
                            stmt, stmts, pos, env),
                stmt, covered, guards)
            # B2 R1 (independent shape — a loop can be H1 and R1).
            _record_triples(
                _proof_call("r1-while", [], _try_r1,
                            stmt, stmts, pos, env),
                stmt, covered, guards)
            # Fix 2 (b): record whether this loop provably runs
            # >= 1 iteration at first entry (env at the loop
            # statement). Fix 2 (a2): scan the cond's bound
            # BinOp(s) with the pre-loop env.
            loop_runs[id(stmt)] = _proof_call(
                "loop-runs-while", False, _loop_runs_entry, stmt, env)
            _scan_guarded("scan-o1-cond", lambda stmt=stmt, env=env: _scan_o1_cond(stmt, env, plain),
                        covered, guards, plain, idx_guards)
            # Recurse into the body on the loop-body env.
            fill_facts = _proof_call("fill-fact", None,
                                     _fill_loop_fact,
                                     stmt, stmts, pos, env)
            benv = _body_env(stmt, stmts, pos, env)
            _analyze_block(stmt.body.stmts, benv, covered, guards,
                           plain, idx_guards, loops + [stmt], loop_runs)
            # Post-loop counter fact (R4) + stale intervals.
            _apply_loop_exit(stmt, stmts, pos, env)
            _invalidate_push_facts(stmt, env)
            for _arr, _fact in fill_facts or []:
                env.len_fact[_arr] = _fact
        elif isinstance(stmt, A.For):
            _record_triples(
                _proof_call("h2", [], _try_h2, stmt, env),
                stmt, covered, guards)
            _record_triples(
                _proof_call("r1-for", [], _try_r1,
                            stmt, stmts, pos, env),
                stmt, covered, guards)
            # Fix 2 (b): entry verdict for the For loop.
            loop_runs[id(stmt)] = _proof_call(
                "loop-runs-for", False, _loop_runs_entry, stmt, env)
            benv = _body_env(stmt, stmts, pos, env)
            _analyze_block(stmt.body.stmts, benv, covered, guards,
                           plain, idx_guards, loops + [stmt], loop_runs)
            _drop_written_intervals(stmt.body, env)
            _invalidate_push_facts(stmt, env)
            env.drop_interval(stmt.name)
            env.drop_rel(stmt.name)
        elif isinstance(stmt, A.If):
            # B2: scan the condition (evaluated once, current env),
            # then analyse each arm with the condition's facts.
            _scan_guarded("scan-r-if", lambda stmt=stmt, env=env: _scan_r_uses(stmt.cond, env, loops,
                        covered, guards, plain, idx_guards, loop_runs),
                        covered, guards, plain, idx_guards)
            # B3: same site for the O1 scan.
            _scan_guarded("scan-o1-if", lambda stmt=stmt, env=env: _scan_o1_uses(stmt.cond, env, plain),
                        covered, guards, plain, idx_guards)
            # B3 (O1-S2b): post-reset union fact, read on the
            # pre-If env; applied after the arms drop idx's
            # interval.
            reset = _proof_call("reset-fact", None, _reset_fact, stmt, env)
            then_env = env.copy()
            fact = _cond_fact_lp(stmt.cond, env, True)
            if fact is not None:
                _narrow_env(then_env, fact[0], fact[1], fact[2])
            _analyze_block(stmt.then.stmts, then_env, covered, guards,
                           plain, idx_guards, loops, loop_runs)
            if stmt.els is not None:
                else_env = env.copy()
                fact = _cond_fact_lp(stmt.cond, env, False)
                if fact is not None:
                    _narrow_env(else_env, fact[0], fact[1], fact[2])
                _analyze_block(stmt.els.stmts, else_env, covered,
                               guards, plain, idx_guards, loops,
                               loop_runs)
            _drop_written_intervals(stmt, env)
            _invalidate_push_facts(stmt, env)
            if reset is not None:
                env.set_interval(reset[0], reset[1])
        elif isinstance(stmt, A.Let):
            _scan_guarded("scan-r-let", lambda stmt=stmt, env=env: _scan_r_uses(stmt, env, loops,
                        covered, guards, plain, idx_guards, loop_runs),
                        covered, guards, plain, idx_guards)
            _scan_guarded("scan-o1-let", lambda stmt=stmt, env=env: _scan_o1_uses(stmt, env, plain),
                        covered, guards, plain, idx_guards)
            _apply_let(stmt, env)
            # Nested blocks inside the init expr cannot exist
            # (exprs hold no blocks), nothing to recurse into.
        elif isinstance(stmt, A.Assign):
            _scan_guarded("scan-r-assign", lambda stmt=stmt, env=env: _scan_r_uses(stmt, env, loops,
                        covered, guards, plain, idx_guards, loop_runs),
                        covered, guards, plain, idx_guards)
            _scan_guarded("scan-o1-assign", lambda stmt=stmt, env=env: _scan_o1_uses(stmt, env, plain),
                        covered, guards, plain, idx_guards)
            rhs_iv = _interval(stmt.expr, env)
            mf = _mod_fact(stmt.expr, env)
            env.set_interval(stmt.name, rhs_iv)
            env.drop_rel(stmt.name)
            if mf is not None:
                env.add_rel(stmt.name, mf[0])
                if mf[1] is not None:
                    env.set_interval(stmt.name, mf[1])
            _invalidate_push_facts(stmt, env)
            _set_len_from_expr(env, stmt.name, stmt.expr)
        else:
            # Any other statement: scan its own expressions, recurse
            # into nested blocks on copies, then drop intervals of
            # vars it writes.
            _scan_guarded("scan-r-stmt", lambda stmt=stmt, env=env: _scan_r_uses(stmt, env, loops,
                        covered, guards, plain, idx_guards, loop_runs),
                        covered, guards, plain, idx_guards)
            _scan_guarded("scan-o1-stmt", lambda stmt=stmt, env=env: _scan_o1_uses(stmt, env, plain),
                        covered, guards, plain, idx_guards)
            for child in _children(stmt):
                if isinstance(child, A.Block):
                    _analyze_block(child.stmts, env.copy(), covered,
                                   guards, plain, idx_guards, loops,
                                   loop_runs)
            _drop_written_intervals(stmt, env)
            _invalidate_push_facts(stmt, env)
    return env


def _apply_let(stmt, env):
    name = stmt.name
    ann = stmt.ann or ""
    t = ann if ann else _derive_type(stmt.expr, env)
    env.types[name] = t
    env.mut_names.discard(name)
    iv = _interval(stmt.expr, env)
    mf = _mod_fact(stmt.expr, env)
    env.set_interval(name, iv)
    env.drop_rel(name)
    if mf is not None:
        env.add_rel(name, mf[0])
        if mf[1] is not None:
            env.set_interval(name, mf[1])
    _invalidate_push_facts(stmt, env)
    _set_len_from_expr(env, name, stmt.expr, ann)


def _drop_written_intervals(node, env):
    for n in _walk(node):
        if isinstance(n, (A.Assign, A.Let, A.For)):
            env.drop_interval(n.name)
            env.drop_rel(n.name)
            env.len_fact.pop(n.name, None)
            env.sized.pop(n.name, None)


def _apply_loop_exit(stmt, stmts, pos, env):
    """After a While: drop intervals of vars written in the body,
    then (R4) record the counter interval when the counted-loop
    discipline holds."""
    cond = stmt.cond
    ctr = None
    entry_lit = None
    bound_hi = None
    if isinstance(cond, A.BinOp) and cond.op == "<" \
            and isinstance(cond.left, A.Var):
        ctr = cond.left.name
        _k, w = _nearest_entry(stmts, pos, ctr)
        if w is not None and isinstance(w, (A.Let, A.Assign)) \
                and _is_intlit(w.expr):
            entry_lit = w.expr.value
        # B1-FIX: a stale entry must not feed the R4 post-loop
        # interval (it would poison later H1-D proofs).
        if _k is not None and _entry_stale(stmts, _k, pos, ctr):
            entry_lit = None
        b = cond.right
        if _is_intlit(b):
            bound_hi = b.value
        elif isinstance(b, A.Var):
            _lo, hi = env.interval_of(b.name)
            bound_hi = hi
        # len(a) bound: hi unbounded (None).
    _drop_written_intervals(stmt.body, env)
    if ctr is not None and entry_lit is not None and entry_lit >= 0 \
            and _counter_discipline(stmt.body, ctr, "+"):
        # Bound var must be invariant in the body for max(B, L).
        b = cond.right
        bound_ok = True
        if isinstance(b, A.Var) and _write_sites(stmt.body, b.name):
            bound_ok = False
        if bound_ok:
            hi = None
            if bound_hi is not None:
                hi = max(bound_hi, entry_lit)
            env.set_interval(ctr, (entry_lit, hi))
    # B2: H1-D post-loop interval [min(E_lo, L_lo), max(E_hi, L_hi)].
    # Normal exit: k == L; break exit: k in (L, E_hi]; never ran:
    # k in [E_lo, E_hi]. (L's interval is read after the drop above,
    # so an L written in the body yields no fact, as required.)
    if isinstance(cond, A.BinOp) and cond.op == ">" \
            and isinstance(cond.left, A.Var):
        ctr2 = cond.left.name
        lexpr = cond.right
        if _is_intlit(lexpr):
            l_lo = l_hi = lexpr.value
        elif isinstance(lexpr, A.Var):
            l_lo, l_hi = env.interval_of(lexpr.name)
        else:
            l_lo = l_hi = None
        if l_lo is not None and l_hi is not None \
                and _counter_discipline(stmt.body, ctr2, "-"):
            _k2, w2 = _nearest_entry(stmts, pos, ctr2)
            elo = ehi = None
            if w2 is not None and isinstance(w2, (A.Let, A.Assign)) \
                    and not _entry_stale(stmts, _k2, pos, ctr2):
                elo, ehi = _interval(w2.expr, env)
            if elo is not None and ehi is not None:
                env.set_interval(
                    ctr2, (min(elo, l_lo), max(ehi, l_hi)))


# ------------------------------------------------------------------
# O3: sound array-element magnitude bounds & bounded-loop additive
# accumulator overflow elision. Strictly conservative: any aliasing,
# mutation outside push(), shadowing, param, spawn/defer, or unproven
# bound drops the proof and preserves every runtime check.
# ------------------------------------------------------------------

def _o3_collect_decls(fn):
    """Collect (types, let_counts, banned_names) for a function body."""
    types = {}
    let_counts = {}
    banned = {pname for pname, _ in (getattr(fn, "params", None) or [])}
    for pname, ptype in (getattr(fn, "params", None) or []):
        types[pname] = ptype or ""
    for n in _walk(fn.body):
        if isinstance(n, A.Let):
            let_counts[n.name] = let_counts.get(n.name, 0) + 1
            ann = n.ann or ""
            if ann:
                types[n.name] = ann
            elif isinstance(n.expr, A.IntLit):
                types.setdefault(n.name, "int")
        elif isinstance(n, A.For):
            banned.add(n.name)
        elif isinstance(n, (A.Spawn, A.Defer)):
            for v in _walk(n):
                if isinstance(v, A.Var):
                    banned.add(v.name)
    for name, cnt in let_counts.items():
        if cnt != 1:
            banned.add(name)
    return types, let_counts, banned


def _o3_expr_mag(expr, arr_mags, var_mags, types):
    """Return M >= 0 proving |expr| <= M with all intermediate ops in
    [-INT64_MAX, INT64_MAX] (and safe % divisors), or None."""
    if isinstance(expr, A.IntLit):
        return abs(expr.value) if abs(expr.value) <= INT64_MAX else None
    if isinstance(expr, A.Var):
        if types.get(expr.name) == "int" and expr.name in var_mags:
            return var_mags[expr.name]
        return None
    if isinstance(expr, A.Index) and isinstance(expr.base, A.Var):
        return arr_mags.get(expr.base.name)
    if isinstance(expr, A.UnaryOp) and expr.op == "-":
        return _o3_expr_mag(expr.expr, arr_mags, var_mags, types)
    if isinstance(expr, A.BinOp):
        return _o3_binop_mag(expr, arr_mags, var_mags, types)
    return None


def _o3_binop_mag(node, arr_mags, var_mags, types):
    if node.op == "%":
        if isinstance(node.right, A.IntLit) and abs(node.right.value) >= 2 \
                and abs(node.right.value) <= INT64_MAX:
            return abs(node.right.value) - 1
        return None
    if node.op not in ("+", "-", "*"):
        return None
    lm = _o3_expr_mag(node.left, arr_mags, var_mags, types)
    rm = _o3_expr_mag(node.right, arr_mags, var_mags, types)
    if lm is None or rm is None:
        return None
    if node.op == "*":
        if lm == 0 or rm == 0:
            return 0
        return lm * rm if lm <= INT64_MAX // rm else None
    return lm + rm if lm + rm <= INT64_MAX else None


def _o3_mark_expr_plain(expr, plain):
    """Add id of every proven BinOp/UnaryOp inside expr to plain.
    Stop at '%' because its magnitude proof does not bound its dividend."""
    if isinstance(expr, A.BinOp) and expr.op == "%":
        plain.add(id(expr))
        return
    if isinstance(expr, (A.BinOp, A.UnaryOp)):
        plain.add(id(expr))
        for c in _children(expr):
            _o3_mark_expr_plain(c, plain)


def _o3_safe_var_mags(fn, types, banned):
    """Flow-insensitive symmetric magnitude bounds for unshadowed local
    int variables whose every write RHS is directly bounded (e.g. % K)."""
    writes = {}
    for n in _walk(fn.body):
        if isinstance(n, (A.Let, A.Assign)):
            writes.setdefault(n.name, []).append(n.expr)
    out = {}
    for name, exprs in writes.items():
        if name in banned or types.get(name) != "int":
            continue
        mags = [_o3_expr_mag(e, {}, {}, types) for e in exprs]
        if mags and all(m is not None for m in mags):
            out[name] = max(mags)
    return out


def _o3_visit_arr_uses(node, cands, push_exprs, allowed=False):
    if isinstance(node, (list, tuple)):
        for item in node:
            _o3_visit_arr_uses(item, cands, push_exprs, False)
        return
    if not hasattr(node, "__dataclass_fields__"):
        return
    if isinstance(node, A.Var):
        if not allowed:
            cands.discard(node.name)
        return
    if isinstance(node, A.IndexAssign):
        if isinstance(node.base, A.Index) and isinstance(node.base.base, A.Var):
            cands.discard(node.base.base.name)
        _o3_visit_arr_uses(node.base, cands, push_exprs, False)
        _o3_visit_arr_uses(node.expr, cands, push_exprs, False)
        return
    if isinstance(node, A.FieldAssign):
        base = _ivdep_ultimate_var_base(node.target)
        if base is not None:
            cands.discard(base)
    if isinstance(node, A.Index) and isinstance(node.base, A.Var):
        _o3_visit_arr_uses(node.base, cands, push_exprs, True)
        _o3_visit_arr_uses(node.index, cands, push_exprs, False)
        return
    if isinstance(node, A.Call) and node.name == "push" \
            and len(node.args) == 2 and isinstance(node.args[0], A.Var):
        arr = node.args[0].name
        if arr in cands:
            push_exprs.setdefault(arr, []).append(node.args[1])
        _o3_visit_arr_uses(node.args[1], cands, push_exprs, False)
        return
    if isinstance(node, A.Call) and node.name == "len" \
            and len(node.args) == 1 and isinstance(node.args[0], A.Var):
        return
    if isinstance(node, A.MethodCall) and node.method == "push" \
            and len(node.args) == 1 and isinstance(node.base, A.Var):
        arr = node.base.name
        if arr in cands:
            push_exprs.setdefault(arr, []).append(node.args[0])
        _o3_visit_arr_uses(node.args[0], cands, push_exprs, False)
        return
    if isinstance(node, A.MethodCall) and node.method == "len" \
            and not node.args and isinstance(node.base, A.Var):
        return
    for c in _children(node):
        _o3_visit_arr_uses(c, cands, push_exprs, False)


def _o3_safe_arr_mags(fn, types, banned, var_mags):
    """Flow-insensitive element magnitude bounds for unaliased [int] locals."""
    cands = set()
    for n in _walk(fn.body):
        if isinstance(n, A.Let) and n.name not in banned \
                and types.get(n.name) == "[int]" \
                and _ivdep_is_empty_arraylit(n.expr):
            cands.add(n.name)
        elif isinstance(n, A.Assign):
            cands.discard(n.name)
    if not cands:
        return {}
    push_exprs = {}
    _o3_visit_arr_uses(fn.body, cands, push_exprs, False)
    out = {}
    for arr in cands:
        exprs = push_exprs.get(arr)
        if not exprs:
            continue
        mags = [_o3_expr_mag(e, {}, var_mags, types) for e in exprs]
        if all(m is not None for m in mags):
            out[arr] = max(mags)
    return out


def _o3_acc_chain(expr, acc):
    """Decompose left-associated `acc (+/-) t1 (+/-) t2 ...` into
    (spine_binops, term_exprs), or None."""
    spine = []
    terms = []
    cur = expr
    while isinstance(cur, A.BinOp) and cur.op in ("+", "-"):
        spine.append(cur)
        terms.append(cur.right)
        cur = cur.left
        if _is_var(cur, acc):
            return spine, terms
    return None


def _o3_try_sum_acc(stmt, stmts, pos, env, trip, types, arr_mags, var_mags,
                    plain):
    """Elide overflow checks on bounded-loop additive accumulators."""
    if trip is None or _has_continue(stmt.body) \
            or _has_spawn_or_defer(stmt.body):
        return
    _ctr, T = trip
    if T < 0:
        return
    for site in _walk(stmt.body):
        if not isinstance(site, A.Assign):
            continue
        acc = site.name
        if acc == _ctr or types.get(acc) != "int":
            continue
        if len(_write_sites(stmt.body, acc)) != 1:
            continue
        if _o3_in_nested_loop(stmt.body, site):
            continue
        _k, w = _nearest_entry(stmts, pos, acc)
        if w is None or not isinstance(w, (A.Let, A.Assign)) \
                or _entry_stale(stmts, _k, pos, acc):
            continue
        e_mag = _o3_entry_mag(w.expr, env, arr_mags, var_mags, types)
        if e_mag is None:
            continue
        chain = _o3_acc_chain(site.expr, acc)
        if chain is None:
            continue
        spine, terms = chain
        if any(acc in _vars_in(t) for t in terms):
            continue
        tmags = [_o3_expr_mag(t, arr_mags, var_mags, types) for t in terms]
        if any(m is None for m in tmags):
            continue
        total_d = 0
        for m in tmags:
            if total_d + m > INT64_MAX:
                total_d = None
                break
            total_d += m
        if total_d is None:
            continue
        if T > 0 and total_d > (INT64_MAX - e_mag) // T:
            continue
        for op_node in spine:
            plain.add(id(op_node))
        for t in terms:
            _o3_mark_expr_plain(t, plain)


def _o3_entry_mag(expr, env, arr_mags, var_mags, types):
    elo, ehi = _interval(expr, env)
    if elo is not None and ehi is not None:
        m = max(abs(elo), abs(ehi))
        return m if m <= INT64_MAX else None
    return _o3_expr_mag(expr, arr_mags, var_mags, types)


def _o3_in_nested_loop(body, target):
    def rec(node, nested):
        if node is target:
            return nested
        is_loop = isinstance(node, (A.While, A.For))
        for c in _children(node):
            if rec(c, nested or is_loop):
                return True
        return False
    return rec(body, False)


def _o3_scan_block(stmts, env, plain, types, arr_mags, var_mags):
    for pos, stmt in enumerate(stmts):
        if isinstance(stmt, A.While):
            trip = _trip_bound(stmt, stmts, pos, env)
            _o3_try_sum_acc(stmt, stmts, pos, env, trip, types,
                            arr_mags, var_mags, plain)
            benv = _body_env(stmt, stmts, pos, env)
            _o3_scan_block(stmt.body.stmts, benv, plain, types,
                           arr_mags, var_mags)
            _apply_loop_exit(stmt, stmts, pos, env)
        elif isinstance(stmt, A.For):
            benv = _body_env(stmt, stmts, pos, env)
            _o3_scan_block(stmt.body.stmts, benv, plain, types,
                           arr_mags, var_mags)
            _drop_written_intervals(stmt.body, env)
            _invalidate_push_facts(stmt, env)
            env.drop_interval(stmt.name)
            env.drop_rel(stmt.name)
        elif isinstance(stmt, A.If):
            _o3_scan_block(stmt.then.stmts, env.copy(), plain, types,
                           arr_mags, var_mags)
            if stmt.els is not None:
                _o3_scan_block(stmt.els.stmts, env.copy(), plain, types,
                               arr_mags, var_mags)
            _drop_written_intervals(stmt, env)
        elif isinstance(stmt, A.Let):
            _apply_let(stmt, env)
        elif isinstance(stmt, A.Assign):
            env.set_interval(stmt.name, _interval(stmt.expr, env))
            env.drop_rel(stmt.name)
        else:
            _drop_written_intervals(stmt, env)


def _o3_scan_fn(fn, plain):
    types, _counts, banned = _o3_collect_decls(fn)
    var_mags = _o3_safe_var_mags(fn, types, banned)
    arr_mags = _o3_safe_arr_mags(fn, types, banned, var_mags)
    if not arr_mags:
        return
    env = _Env()
    for pname, ptype in (getattr(fn, "params", None) or []):
        env.types[pname] = ptype
    _o3_scan_block(fn.body.stmts, env, plain, types, arr_mags, var_mags)


# ------------------------------------------------------------------
# entry point
# ------------------------------------------------------------------

def analyze_program(program):
    """Returns (covered_ids, guards, plain_ids, idx_guards) for the
    whole program."""
    covered = set()
    guards = {}
    plain = set()
    idx_guards = {}
    funcs = list(getattr(program, "funcs", None) or [])
    for impl in (getattr(program, "impls", None) or []):
        funcs.extend(getattr(impl, "methods", None) or [])
    for fn in funcs:
        if getattr(fn, "is_extern", False):
            continue
        body = getattr(fn, "body", None)
        if body is None:
            continue
        snap = _snapshot(covered, guards, plain, idx_guards)
        try:
            env = _Env()
            mut_names = {pn for pn, _pt in
                         (getattr(fn, "mut_params", None) or [])}
            env.mut_names = set(mut_names)
            for pname, ptype in (getattr(fn, "params", None) or []):
                env.types[pname] = ptype
                if pname in mut_names:
                    continue
                n = _sized_len(ptype)
                if n is not None:
                    env.sized[pname] = n
                    env.len_fact[pname] = (None, n)
            # Fix 2 (b): one shared loop_runs dict per function.
            loop_runs = {}
            _analyze_block(body.stmts, env, covered, guards, plain,
                           idx_guards, loop_runs=loop_runs)
            _o3_scan_fn(fn, plain)
        except Exception as exc:  # noqa: BLE001 - totality delegated to handle_proof_error
            # Totality: a failure in one function must never break
            # compilation of the rest (its loops simply keep checks).
            # Roll back any elisions recorded before the failure.
            _rollback(snap, covered, guards, plain, idx_guards)
            handle_proof_error(f"analyze_program:{getattr(fn, 'name', '?')}", exc)
            continue
    _dedup_guards(guards)
    return covered, guards, plain, idx_guards


def _dedup_guards(guards):
    """De-dup guard lists in place, preserving order."""
    for k, items in guards.items():
        seen = []
        for g in items:
            if g not in seen:
                seen.append(g)
        guards[k] = seen


# ------------------------------------------------------------------
# Fix 2 ivdep — `#pragma GCC ivdep` on proven-non-aliasing nests.
#
# Pure analysis pass over the checked AST. analyze_ivdep(program)
# returns a set of id(While) eligible for the pragma. Codegen emits
# `_Pragma("GCC ivdep")` immediately before those loops, in both
# modes. The proof is in quant/fix2/ivdep/DESIGN.md (gates IV-G1..G11
# plus the flow-insensitive provenance F-P1..F-P6). A wrong pragma is
# a silent miscompilation, so every gate is conservative: any doubt
# means no pragma. Total: a failure in one function yields no ivdep
# for that function; generate() additionally treats any failure as
# an empty set.
# ------------------------------------------------------------------

_BANNED_IVDEP = (A.Call, A.MethodCall, A.Break, A.Continue, A.Return,
                 A.Spawn, A.Defer, A.FieldAccess, A.FieldAssign,
                 A.TupleIndex, A.Cast, A.For)


def _ivdep_is_empty_arraylit(node):
    return isinstance(node, A.ArrayLit) and len(node.elems) == 0


def _ivdep_ultimate_var_base(node):
    """Innermost Var base of a FieldAccess/Index/TupleIndex chain."""
    while isinstance(node, (A.FieldAccess, A.Index, A.TupleIndex)):
        node = node.base
    return node.name if isinstance(node, A.Var) else None


def _fresh_scan(fn):
    """(let_count, let_nodes, for_count, writes, tainted) for
    the freshness disciplines (ivdep IV-G7 / PERF2 hoist).

    Single walk carrying a taint context: a Var is tainted
    iff an ancestor puts it in a tainting position (a call
    argument other than push's array / len's operand, a
    method base/argument likewise, or under spawn/defer),
    plus FieldAssign ultimate bases. Re-walking every call's
    argument subtrees (the previous form) is quadratic on
    deeply nested calls (fuzz seed 189: 1399 nested calls
    timed out the hosted/python comparison); the context
    form taints exactly the same names in one pass. The
    hosted mirror is fix1_fresh_walk in selfhost_loopproof.
    """
    let_count = {}
    let_nodes = {}
    for_count = {}
    writes = {}
    tainted = set()

    def visit(node, taint_ctx):
        if taint_ctx and isinstance(node, A.Var):
            tainted.add(node.name)
        if isinstance(node, A.Let):
            let_count[node.name] = let_count.get(node.name, 0) + 1
            let_nodes.setdefault(node.name, []).append(node)
            writes.setdefault(node.name, []).append(node.expr)
        elif isinstance(node, A.Assign):
            writes.setdefault(node.name, []).append(node.expr)
        elif isinstance(node, A.For):
            for_count[node.name] = for_count.get(node.name, 0) + 1
        elif isinstance(node, A.FieldAssign):
            base = _ivdep_ultimate_var_base(node.target)
            if base is not None:
                tainted.add(base)
        forced = None
        if isinstance(node, A.Call):
            if node.name == "push" and node.args \
                    and _is_var(node.args[0]):
                # push(a, ...): args[0] is the pushed-to
                # array (exempt from this call; an outer
                # tainting context still applies).
                forced = {id(a) for a in node.args[1:]}
            elif node.name == "len" and len(node.args) == 1 \
                    and _is_var(node.args[0]):
                forced = set()  # pure; no taint from this call
            else:
                forced = {id(a) for a in node.args}
        elif isinstance(node, A.MethodCall):
            if node.method in ("push", "len") \
                    and _is_var(node.base):
                forced = {id(a) for a in node.args}
            else:
                forced = {id(node.base)}
                forced.update(id(a) for a in node.args)
        elif isinstance(node, (A.Spawn, A.Defer)):
            forced = None
            taint_ctx = True
        for child in _children(node):
            visit(child, taint_ctx or (
                forced is not None and id(child) in forced))

    visit(fn.body, False)
    return let_count, let_nodes, for_count, writes, tainted


def _ivdep_fresh_names(fn):
    """(fresh_names, let_nodes): names whose buffer is provably
    unshared in this function (DESIGN.md §1a), plus per-name Let
    nodes (for the IV-G11 shadowing check)."""
    params = {pname for pname, _ in (getattr(fn, "params", None) or [])}
    let_count, let_nodes, for_count, writes, tainted = \
        _fresh_scan(fn)
    fresh = set()
    for name, nlet in let_count.items():
        if name in params:
            continue
        if nlet != 1:
            continue
        if for_count.get(name, 0) != 0:
            continue
        if name in tainted:
            continue
        if all(_ivdep_is_empty_arraylit(rhs)
               for rhs in writes.get(name, [])):
            fresh.add(name)
    return fresh, let_nodes


def _ivdep_affine_sign(node, v):
    """Sign (+1 / 0 / -1) of the coefficient of v in `node`, or None
    when the expression is not affine in v. Sign-only: no value
    arithmetic, so no overflow or cap can differ between mirrors."""
    if _is_var(node, v):
        return 1
    if isinstance(node, (A.Var, A.IntLit, A.FloatLit, A.StrLit,
                         A.BoolLit)):
        return 0
    if isinstance(node, A.UnaryOp) and node.op == "-":
        s = _ivdep_affine_sign(node.expr, v)
        return None if s is None else -s
    if isinstance(node, A.BinOp):
        if node.op == "+":
            a = _ivdep_affine_sign(node.left, v)
            b = _ivdep_affine_sign(node.right, v)
            if a is None or b is None:
                return None
            if a == 0:
                return b
            if b == 0:
                return a
            if a == b:
                return a
            return None
        if node.op == "-":
            a = _ivdep_affine_sign(node.left, v)
            b = _ivdep_affine_sign(node.right, v)
            if a is None or b is None:
                return None
            if a == 0:
                return -b
            if b == 0:
                return a
            if a == -b:
                return a
            return None
        if node.op == "*":
            a = _ivdep_affine_sign(node.left, v)
            b = _ivdep_affine_sign(node.right, v)
            if a is None or b is None:
                return None
            if isinstance(node.left, A.IntLit):
                k = node.left.value
                if k > 0:
                    return b
                if k < 0:
                    return -b
                return 0
            if isinstance(node.right, A.IntLit):
                k = node.right.value
                if k > 0:
                    return a
                if k < 0:
                    return -a
                return 0
            if a == 0 and b == 0:
                return 0
            return None
        return None
    return None


def _ivdep_parse_cond(cond):
    """(v_name, ascending) for a counted-while condition, else None."""
    if not isinstance(cond, A.BinOp):
        return None
    op = cond.op
    if _is_var(cond.left):
        v = cond.left.name
        if any(isinstance(n, A.Var) and n.name == v
               for n in _walk(cond.right)):
            return None
        if op in ("<", "<="):
            return (v, True)
        if op in (">", ">="):
            return (v, False)
        return None
    if _is_var(cond.right):
        v = cond.right.name
        if any(isinstance(n, A.Var) and n.name == v
               for n in _walk(cond.left)):
            return None
        if op in (">", ">="):
            return (v, True)
        if op in ("<", "<="):
            return (v, False)
        return None
    return None


def _ivdep_loop_ok(loop, fresh, let_nodes):
    """All gates IV-G1..G11 for one While node (DESIGN.md §1b)."""
    body = loop.body
    cond = loop.cond
    stmts = getattr(body, "stmts", None)
    if not isinstance(stmts, list) or not stmts:
        return False
    # IV-G8: banned node kinds anywhere in the subtree (cond+body).
    for node in _walk(loop):
        if isinstance(node, _BANNED_IVDEP):
            return False
    # IV-G1: counted shape.
    parsed = _ivdep_parse_cond(cond)
    if parsed is None:
        return False
    v, ascending = parsed
    # IV-G10: no array access in the condition.
    if any(isinstance(n, A.Index) for n in _walk(cond)):
        return False
    # IV-G2: single increment, last direct child.
    sites = _write_sites(body, v)
    if len(sites) != 1:
        return False
    inc = stmts[-1]
    if not isinstance(inc, A.Assign) or inc.name != v:
        return False
    if sites[0] is not inc:
        return False
    step_ok = False
    if isinstance(inc.expr, A.BinOp) and _is_var(inc.expr.left, v):
        if isinstance(inc.expr.right, A.IntLit) \
                and inc.expr.right.value > 0:
            if ascending and inc.expr.op == "+":
                step_ok = True
            if not ascending and inc.expr.op == "-":
                step_ok = True
    if not step_ok:
        return False
    # IV-G3: exactly one array store, a direct child of the body.
    stores = [n for n in _walk(body) if isinstance(n, A.IndexAssign)]
    if len(stores) != 1:
        return False
    store = stores[0]
    if not any(s is store for s in stmts):
        return False
    # IV-G4: store target is a bare local.
    if not (isinstance(store.base, A.Index)
            and _is_var(store.base.base)):
        return False
    s_name = store.base.base.name
    # IV-G9: every Index base is a bare local.
    for n in _walk(body):
        if isinstance(n, A.Index) and not _is_var(n.base):
            return False
    # IV-G7: every Index base name is fresh.
    for n in _walk(body):
        if isinstance(n, A.Index) and n.base.name not in fresh:
            return False
    # IV-G6: stored array is write-only in the loop.
    for n in _walk(body):
        if isinstance(n, A.Index) and _is_var(n.base, s_name) \
                and n is not store.base:
            return False
    # IV-G5: store index affine in v with nonzero coefficient.
    idx = store.base.index
    if _ivdep_affine_sign(idx, v) not in (1, -1):
        return False
    # IV-G5b: every other Var in the index is not written in the body.
    for n in _walk(idx):
        if isinstance(n, A.Var) and n.name != v and _write_sites(body, n.name):
            return False
    # IV-G11: no cross-iteration scalar writes. Every Assign in the
    # body is the increment, or targets a name whose exactly one Let
    # in the whole function sits inside this body subtree.
    body_ids = {id(n) for n in _walk(body)}
    for n in _walk(body):
        if isinstance(n, A.Assign) and n is not inc:
            lets = let_nodes.get(n.name, [])
            if len(lets) != 1 or id(lets[0]) not in body_ids:
                return False
    return True


def analyze_ivdep(program):
    """Returns a set of id(While) eligible for `#pragma GCC ivdep`."""
    out = set()
    funcs = list(getattr(program, "funcs", None) or [])
    for impl in (getattr(program, "impls", None) or []):
        funcs.extend(getattr(impl, "methods", None) or [])
    for fn in funcs:
        if getattr(fn, "is_extern", False):
            continue
        body = getattr(fn, "body", None)
        if body is None:
            continue
        snap = set(out)
        try:
            fresh, let_nodes = _ivdep_fresh_names(fn)
            for node in _walk(body):
                if isinstance(node, A.While) \
                        and _ivdep_loop_ok(node, fresh, let_nodes):
                    out.add(id(node))
        except Exception as exc:  # noqa: BLE001 - totality delegated to handle_proof_error
            out.clear()
            out.update(snap)
            handle_proof_error(f"analyze_ivdep:{getattr(fn, 'name', '?')}", exc)
            continue
    return out


# ------------------------------------------------------------------
# PERF2 hoisted data/len restrict pointers.
#
# analyze_hoists(program, covered) returns
#   (hoists, index_ptr, len_name)
# hoists:    id(loop) -> [(arr, elem_type, ptr_name, len_name)]
# index_ptr: id(Index) -> ptr_name for covered scalar accesses
# len_name:  id(len Call) -> hoisted length variable name
#
# Codegen wraps the loop in a block declaring
#   <elem> *restrict __lp_data_N = arr.data;
#   long long __lp_len_N = arr.len;
# and emits covered accesses / len() uses through them.
#
# `restrict` is a promise that accesses through the pointer do
# not alias other accesses in the block, so the gates are the
# ivdep freshness discipline, widened to any array-literal
# binding: the array's buffer is provably unshared in this
# function (single let, every write an array literal, never
# passed to a call / field-assigned / spawned), every Index in
# the loop body has a bare fresh-array base (distinct fresh
# buffers cannot alias; a copy b = a is not fresh, so an access
# through b blocks the hoist), every access to the hoisted
# array is proof-covered, and the body contains no calls
# (len excepted), field accesses, spawns, or defers. Scalar
# element types only (int / float / bool): str, array, struct,
# and closure elements carry ownership work on store that the
# direct pointer store would skip. Any doubt means no hoist.
# ------------------------------------------------------------------

_HOIST_BANNED = (A.Spawn, A.Defer, A.FieldAccess, A.FieldAssign,
                 A.TupleIndex, A.Cast, A.Lambda)


def _hoist_fresh_names(fn):
    """Names whose buffer is provably unshared: like
    _ivdep_fresh_names, but any array-literal write counts as
    fresh (not only the empty literal), since a literal always
    allocates a new buffer."""
    params = {pname for pname, _ in (getattr(fn, "params", None) or [])}
    let_count, _lets, for_count, writes, tainted = _fresh_scan(fn)
    fresh = set()
    for name, nlet in let_count.items():
        if name in params or nlet != 1 or name in tainted:
            continue
        if for_count.get(name, 0) != 0:
            continue
        if all(isinstance(rhs, A.ArrayLit)
               for rhs in writes.get(name, [])):
            fresh.add(name)
    return fresh


def _hoist_elem_types(fn):
    """Best-effort scalar element type per array name, from let
    annotations and array literals."""
    env = _Env()
    for pname, ptype in (getattr(fn, "params", None) or []):
        env.types[pname] = ptype
    out = {}
    for node in _walk(fn.body):
        if isinstance(node, A.Let):
            t = node.ann or _derive_type(node.expr, env)
            if t:
                env.types[node.name] = t
            m = re.match(r"^\s*(?:readonly\s+)?\[\s*"
                         r"(int|float|bool)\s*(?:;\s*\d+\s*)?\]\s*$",
                         t or "")
            if m:
                out[node.name] = m.group(1)
    return out


def _hoist_one_loop(loop, fresh, elems, covered, claimed, counter,
                    hoists, index_ptr, len_name):
    """Record restrict hoists for one loop (see analyze_hoists)."""
    lbody = loop.body
    if _subtree_has_kind(lbody, _HOIST_BANNED):
        return
    # No calls in the body except len(bare var).
    for n in _walk(lbody):
        if isinstance(n, A.MethodCall):
            return
        if isinstance(n, A.Call) and not (
                n.name == "len" and len(n.args) == 1
                and _is_var(n.args[0])):
            return
    # Every Index in the body: bare fresh base.
    by_arr = {}
    for n in _walk(lbody):
        if isinstance(n, A.Index):
            if not _is_var(n.base) or n.base.name not in fresh:
                return
            by_arr.setdefault(n.base.name, []).append(n)
    if not by_arr:
        return
    # Index accesses in the condition / iterable would alias the
    # restrict pointer: block those arrays.
    head = loop.cond if isinstance(loop, A.While) else loop.expr
    head_arrs = {n.base.name for n in _walk(head)
                 if isinstance(n, A.Index) and _is_var(n.base)}
    for arr, uses in sorted(by_arr.items()):
        if arr in head_arrs or arr not in elems:
            continue
        if _write_sites(lbody, arr):
            continue
        if not all(id(u) in covered for u in uses):
            continue
        if all(id(u) in claimed for u in uses):
            continue
        n = counter[0]
        counter[0] += 1
        ptr = f"__lp_data_{n}"
        lname = f"__lp_len_{n}"
        hoists.setdefault(id(loop), []).append(
            (arr, elems[arr], ptr, lname))
        for u in uses:
            index_ptr[id(u)] = ptr
            claimed.add(id(u))
        for node in _walk(loop):
            if isinstance(node, A.Call) and node.name == "len" \
                    and len(node.args) == 1 \
                    and _is_var(node.args[0], arr):
                len_name[id(node)] = lname


def analyze_hoists(program, covered):
    """Returns (hoists, index_ptr, len_name); see section header.
    Total: a failure in one function yields no hoists for it."""
    hoists = {}
    index_ptr = {}
    len_name = {}
    counter = [0]
    funcs = list(getattr(program, "funcs", None) or [])
    for impl in (getattr(program, "impls", None) or []):
        funcs.extend(getattr(impl, "methods", None) or [])
    for fn in funcs:
        if getattr(fn, "is_extern", False):
            continue
        body = getattr(fn, "body", None)
        if body is None:
            continue
        snap = ({k: list(v) for k, v in hoists.items()},
                dict(index_ptr), dict(len_name))
        try:
            fresh = _hoist_fresh_names(fn)
            elems = _hoist_elem_types(fn)
            claimed = set()
            for loop in _walk(body):
                if isinstance(loop, (A.While, A.For)):
                    _hoist_one_loop(loop, fresh, elems, covered,
                                    claimed, counter, hoists,
                                    index_ptr, len_name)
        except Exception as exc:  # noqa: BLE001 - totality delegated to handle_proof_error
            hoists.clear()
            hoists.update(snap[0])
            index_ptr.clear()
            index_ptr.update(snap[1])
            len_name.clear()
            len_name.update(snap[2])
            handle_proof_error(
                f"analyze_hoists:{getattr(fn, 'name', '?')}", exc)
            continue
    return hoists, index_ptr, len_name
