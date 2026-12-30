"""needs/provide v1: compile-time service injection.

`fn load(p: str) -> str needs { fs } { return fs_read(p); }`
declares the services a function uses. A caller either
declares the same `needs` (propagation) or supplies a
provider for a lexical scope:

    let mut memfs: MemFs = memfs_new();
    provide { fs: memfs } {
        println(load("a.txt"));   // reads the fake
    }
    // writes made inside are visible in `memfs` here

`main` without a provide block gets the real providers
(RealFs / RealClock / RealStdio from stdlib/provide.fg),
so existing programs are unchanged. Service operations
(fs_read / fs_write / fs_exists / clock_now /
clock_advance / stdio_print / env_get) are only callable
where the service is in scope (a `needs` clause or a
provide block).

Desugar (early, at checker entry, mirrored in
examples/selfhost_check.fg): each needs function is
monomorphised per provider assignment reachable from a
provide block or from main's real defaults. A clone takes
one hidden parameter per service, `mut __svc_fs: [MemFs]`
-- a one-element box, so a mut writer assigning box[0]
makes writes visible after the provide block (a plain
struct parameter cannot write back a pushed array header).
Dispatch is static: a clone calls exactly one provider's
interface functions; there are no vtables. Real providers
call the real builtins, so capability inference sees
file/clock/console through them; the fakes touch nothing,
so `capabilities none` plus `provide { fs: memfs }` is a
compile-time proof that no real IO is reachable.

Non-escaping: the service handle (the kind name, e.g.
`fs`) is not a value. Returning it, storing it, capturing
it in a lambda/nested fn, spawning or deferring with it,
or passing it to an ordinary function is a checker error:
"service 'fs' cannot escape its provide scope (<where>)".

v1 limits: service kinds are fs, clock, stdio, env
(env is read-only: env_get, backed by the getenv()
builtin; "" means unset, matching PvEnv);
needs is not supported on generic or variadic functions;
a provide binding must be a `let mut` local (so writes
can be written back) or a constructor call / struct
literal; break/continue may not cross a provide block;
providers come from `import "provide.fg";`.
"""

import copy

from . import ast_nodes as A
from .errors import ForgeError

KINDS = ("fs", "clock", "stdio", "env")
PROVIDERS = {
    "fs": ("RealFs", "MemFs"),
    "clock": ("RealClock", "PvClock"),
    "stdio": ("RealStdio", "PvStdio"),
    "env": ("RealEnv", "PvEnv"),
}
REAL_PROVIDER = {"fs": "RealFs", "clock": "RealClock",
                 "stdio": "RealStdio", "env": "RealEnv"}
REAL_CTOR = {"fs": "real_fs", "clock": "real_clock",
             "stdio": "real_stdio", "env": "real_env"}
# op -> (kind, arity, {provider: (interface fn, mode)})
# mode "value" passes box[0]; mode "mut" passes the box.
OPS = {
    "fs_read": ("fs", 1, {"RealFs": ("realfs_read", "value"),
                          "MemFs": ("memfs_read", "value")}),
    "fs_exists": ("fs", 1, {"RealFs": ("realfs_exists", "value"),
                            "MemFs": ("memfs_exists", "value")}),
    "fs_write": ("fs", 2, {"RealFs": ("realfs_write_mut", "mut"),
                           "MemFs": ("memfs_write_mut", "mut")}),
    "clock_now": ("clock", 0, {"RealClock": ("realclock_now", "value"),
                               "PvClock": ("pvclock_now", "value")}),
    "clock_advance": ("clock", 1,
                      {"RealClock": ("realclock_advance_mut", "mut"),
                       "PvClock": ("pvclock_advance_mut", "mut")}),
    "stdio_print": ("stdio", 1,
                    {"RealStdio": ("realstdio_print_mut", "mut"),
                     "PvStdio": ("pvstdio_print_mut", "mut")}),
    "env_get": ("env", 1, {"RealEnv": ("realenv_get", "value"),
                           "PvEnv": ("pvenv_get", "value")}),
}


class _State:
    def __init__(self, env, locals_, mutable, provided_vars,
                 loop_depth=0, provide_loops=(), ctx="use",
                 capture=False, capture_map=None):
        self.env = env                # kind -> (provider, box)
        self.locals = locals_         # name -> type or None
        self.mutable = mutable        # set of let-mut names
        self.provided_vars = provided_vars  # var -> kind
        self.loop_depth = loop_depth
        self.provide_loops = provide_loops
        self.ctx = ctx
        self.capture = capture
        self.capture_map = capture_map or {}

    def derive(self, **kw):
        base = {"env": self.env, "locals_": self.locals,
                "mutable": self.mutable,
                "provided_vars": self.provided_vars,
                "loop_depth": self.loop_depth,
                "provide_loops": self.provide_loops,
                "ctx": self.ctx, "capture": self.capture,
                "capture_map": self.capture_map}
        base.update(kw)
        return _State(**base)


class _Resolver:
    def __init__(self, program):
        self.program = program
        self.funcs = {}
        self.duplicates = set()
        for fn in program.funcs:
            if fn.name in self.funcs:
                self.duplicates.add(fn.name)
            else:
                self.funcs[fn.name] = fn
        self.needs_fns = {fn.name: fn for fn in program.funcs
                          if getattr(fn, "needs", None)}
        self.queue = []       # [(name, assignment tuple)]
        self.queued = set()
        self.clones = []
        self.box_counter = 0
        self.required = []    # [(name, line, col)]
        self.used_default = set()
        self.current_fn = ""

    # -- helpers -------------------------------------------------
    def _require(self, name, line, col):
        self.required.append((name, line, col))

    def _escape(self, kind, ctx, line, col):
        raise ForgeError(
            f"service '{kind}' cannot escape its provide "
            f"scope ({ctx})", line, col)

    def _clone_name(self, name, assignment):
        fn = self.needs_fns[name]
        parts = [name, "svc"]
        for kind, provider in zip(fn.needs, assignment):
            parts.append(kind)
            parts.append(provider)
        return "__".join(parts)

    def _enqueue(self, name, assignment):
        key = (name, assignment)
        if key not in self.queued:
            self.queued.add(key)
            self.queue.append(key)

    def _type_of(self, expr, st):
        if isinstance(expr, A.StructLit):
            return expr.name
        if isinstance(expr, A.Call):
            fn = self.funcs.get(expr.name)
            if fn is not None:
                ret = fn.ret
                for pre in ("mut ", "readonly "):
                    ret = ret.removeprefix(pre)
                return ret
            return None
        if isinstance(expr, A.Var):
            return st.locals.get(expr.name)
        return None

    # -- entry ---------------------------------------------------
    def run(self):
        has_provide = any(
            self._tree_has_provide(fn.body)
            for fn in self.program.funcs if fn.body is not None)
        if not self.needs_fns and not has_provide \
                and not self._tree_has_op_call():
            # No service surface at all: untouched. A stray
            # service op call (not shadowed by a user fn of
            # the same name, e.g. dotenv.fg's env_get) does
            # enter the resolver, so it is rejected naming
            # the service -- or resolved against main's real
            # default when called from main.
            return
        for name in OPS:
            if name in self.funcs:
                fn = self.funcs[name]
                raise ForgeError(
                    f"service operation '{name}' is reserved "
                    f"by needs/provide v1", fn.line, fn.col)
        for fn in self.needs_fns.values():
            if fn.name in self.duplicates:
                raise ForgeError(
                    f"needs clauses are not supported on "
                    f"overloaded function '{fn.name}' in v1",
                    fn.line, fn.col)
            if getattr(fn, "type_params", None):
                raise ForgeError(
                    f"needs clauses are not supported on "
                    f"generic function '{fn.name}' in v1",
                    fn.line, fn.col)
            if getattr(fn, "variadic", -1) >= 0:
                raise ForgeError(
                    f"needs clauses are not supported on "
                    f"variadic function '{fn.name}' in v1",
                    fn.line, fn.col)
        # Roots: every non-needs function body, then impl
        # methods. Needs originals are removed afterwards.
        for fn in self.program.funcs:
            if fn.body is None or fn.name in self.needs_fns:
                continue
            self._transform_root(fn)
        for impl in (self.program.impls or []):
            for method in impl.methods:
                if method.body is not None:
                    self._transform_root(method)
        # Validate needs functions nobody called (escapes and
        # propagation still fire) with real providers, then
        # drop them: dead service code is not emitted.
        called = {name for name, _a in self.queue}
        for name, fn in self.needs_fns.items():
            if name not in called:
                assignment = tuple(REAL_PROVIDER[k]
                                   for k in fn.needs)
                self._make_clone(name, assignment, emit=False)
        while self.queue:
            name, assignment = self.queue.pop(0)
            self.clones.append(self._make_clone(name, assignment))
        self.program.funcs = [
            fn for fn in self.program.funcs
            if fn.name not in self.needs_fns] + self.clones
        self._check_required()

    def _tree_has_provide(self, node, seen=None):
        if node is None or isinstance(node, (str, int, float, bool)):
            return False
        if isinstance(node, A.Provide):
            return True
        if isinstance(node, (list, tuple)):
            return any(self._tree_has_provide(x) for x in node)
        if hasattr(node, "__dict__"):
            return any(self._tree_has_provide(v)
                       for v in vars(node).values())
        return False

    _ROOTS = object()

    def _tree_has_op_call(self, node=_ROOTS, seen=None):
        if node is self._ROOTS:
            roots = [fn.body for fn in self.program.funcs
                     if fn.body is not None]
            roots += [m.body for impl in (self.program.impls or [])
                      for m in impl.methods if m.body is not None]
            return any(self._tree_has_op_call(r) for r in roots)
        if isinstance(node, (str, int, float, bool)):
            return False
        if seen is None:
            seen = set()
        if id(node) in seen:
            return False
        seen.add(id(node))
        if isinstance(node, A.Call) and node.name in OPS \
                and node.name not in self.funcs:
            return True
        if isinstance(node, (list, tuple)):
            return any(self._tree_has_op_call(x, seen)
                       for x in node)
        if type(node).__module__ == A.__name__:
            return any(self._tree_has_op_call(v, seen)
                       for v in vars(node).values())
        return False

    def _check_required(self):
        have = {fn.name for fn in self.program.funcs}
        have |= {sd.name for sd in (self.program.structs or [])}
        for name, line, col in self.required:
            if name not in have:
                raise ForgeError(
                    f"needs/provide requires import "
                    f"\"provide.fg\" (missing '{name}')",
                    line, col)

    def _transform_root(self, fn):
        self.current_fn = fn.name
        self.used_default = set()
        env = {}
        if fn.name == "main":
            for kind in KINDS:
                env[kind] = (REAL_PROVIDER[kind], f"__svc_{kind}")
        locals_ = {n: t for n, t in fn.params}
        st = _State(env, locals_, set(), {})
        body = copy.deepcopy(fn.body)
        stmts = self._stmts(body.stmts, st)
        if fn.name == "main" and self.used_default:
            prelude = []
            for kind in KINDS:
                if kind in self.used_default:
                    provider = REAL_PROVIDER[kind]
                    self._require(provider, fn.line, fn.col)
                    self._require(REAL_CTOR[kind], fn.line, fn.col)
                    prelude.append(A.Let(
                        f"__svc_{kind}", True, f"[{provider}]",
                        A.ArrayLit([A.Call(REAL_CTOR[kind], [],
                                           fn.line, fn.col)],
                                   fn.line, fn.col),
                        fn.line, fn.col))
            stmts = prelude + stmts
        fn.body = A.Block(stmts)

    def _make_clone(self, name, assignment, emit=True):
        fn = self.needs_fns[name]
        self.current_fn = name
        clone = copy.deepcopy(fn)
        clone.name = self._clone_name(name, assignment)
        clone.needs = None
        env = {}
        for kind, provider in zip(fn.needs, assignment):
            env[kind] = (provider, f"__svc_{kind}")
            clone.params.append((f"__svc_{kind}",
                                 f"mut [{provider}]"))
            if clone.defaults is not None:
                clone.defaults.append(None)
            if emit:
                self._require(provider, fn.line, fn.col)
        locals_ = {n: t for n, t in fn.params}
        st = _State(env, locals_, set(), {})
        clone.body = A.Block(self._stmts(clone.body.stmts, st))
        return clone

    # -- statements ----------------------------------------------
    def _stmts(self, stmts, st):
        out = []
        locals_ = dict(st.locals)
        mutable = set(st.mutable)
        for stmt in stmts:
            cur = st.derive(locals_=locals_, mutable=mutable)
            produced = self._stmt(stmt, cur)
            out.extend(produced)
            if isinstance(stmt, A.Let):
                locals_[stmt.name] = stmt.ann or self._type_of(
                    stmt.expr, cur)
                if stmt.mutable:
                    mutable.add(stmt.name)
                else:
                    mutable.discard(stmt.name)
        return out

    def _block(self, block, st):
        return A.Block(self._stmts(block.stmts, st))

    def _stmt(self, stmt, st):
        if isinstance(stmt, A.Provide):
            return self._provide(stmt, st)
        if isinstance(stmt, A.Block):
            return [self._block(stmt, st)]
        if isinstance(stmt, A.Let):
            stmt.expr = self._expr(stmt.expr,
                                   st.derive(ctx="store"))
            return [stmt]
        if isinstance(stmt, A.Assign):
            return self._stmt_assign(stmt, st)
        if isinstance(stmt, (A.IndexAssign, A.FieldAssign)):
            target = stmt.base if isinstance(stmt, A.IndexAssign) \
                else stmt.target
            self._expr(target, st.derive(ctx="store"))
            stmt.expr = self._expr(stmt.expr,
                                   st.derive(ctx="store"))
            return [stmt]
        if isinstance(stmt, A.Return):
            if stmt.expr is not None:
                stmt.expr = self._expr(stmt.expr,
                                       st.derive(ctx="return"))
            return [stmt]
        if isinstance(stmt, A.If):
            return self._stmt_if(stmt, st)
        if isinstance(stmt, A.While):
            stmt.cond = self._expr(stmt.cond, st)
            stmt.body = self._block(
                stmt.body, st.derive(loop_depth=st.loop_depth + 1))
            return [stmt]
        if isinstance(stmt, A.For):
            stmt.expr = self._expr(stmt.expr, st)
            locals_ = dict(st.locals)
            locals_[stmt.name] = None
            stmt.body = self._block(
                stmt.body,
                st.derive(locals_=locals_,
                          loop_depth=st.loop_depth + 1))
            return [stmt]
        if isinstance(stmt, (A.Break, A.Continue)):
            return self._stmt_loop_control(stmt, st)
        if isinstance(stmt, A.Spawn):
            self._expr(stmt.call, st.derive(ctx="spawn"))
            return [stmt]
        if isinstance(stmt, A.Scope):
            stmt.body = self._block(stmt.body, st)
            return [stmt]
        if isinstance(stmt, A.Defer):
            self._expr(stmt.call, st.derive(ctx="defer"))
            return [stmt]
        if isinstance(stmt, A.ExprStmt):
            stmt.expr = self._expr(stmt.expr, st)
            return [stmt]
        if isinstance(stmt, A.Match):
            return self._stmt_match(stmt, st)
        if isinstance(stmt, A.NestedFn):
            locals_ = {n: t for n, t in stmt.params}
            inner = st.derive(env={}, locals_=locals_,
                              mutable=set(), provided_vars={},
                              ctx="capture", capture=True,
                              capture_map=self._capture_map(st),
                              loop_depth=0, provide_loops=())
            stmt.body = self._block(stmt.body, inner)
            return [stmt]
        if isinstance(stmt, A.ComptimeIf):
            stmt.then = self._block(stmt.then, st)
            if stmt.els is not None:
                stmt.els = self._block(stmt.els, st)
            return [stmt]
        # Yield and anything else: walk expressions generically.
        self._generic(stmt, st)
        return [stmt]

    def _stmt_assign(self, stmt, st):
        if stmt.name in st.env and stmt.name not in st.locals:
            self._escape(stmt.name, "store",
                         stmt.line, stmt.col)
        if stmt.name in st.provided_vars:
            raise ForgeError(
                f"provider '{stmt.name}' is provided in "
                f"this scope; assign it after the provide "
                f"block", stmt.line, stmt.col)
        stmt.expr = self._expr(stmt.expr,
                               st.derive(ctx="store"))
        return [stmt]

    def _stmt_loop_control(self, stmt, st):
        if st.provide_loops and \
                st.loop_depth == st.provide_loops[-1]:
            word = "break" if isinstance(stmt, A.Break) \
                else "continue"
            raise ForgeError(
                f"{word} cannot cross a provide block in "
                f"v1 (writes would not be written back)",
                stmt.line, stmt.col)
        return [stmt]

    def _stmt_match(self, stmt, st):
        stmt.expr = self._expr(stmt.expr, st)
        arms = []
        for pat, body in stmt.arms:
            locals_ = dict(st.locals)
            self._pattern_locals(pat, locals_)
            arms.append((pat, self._block(
                body, st.derive(locals_=locals_))))
        stmt.arms = arms
        return [stmt]

    def _stmt_if(self, stmt, st):
        stmt.cond = self._expr(stmt.cond, st)
        stmt.then = self._block(stmt.then, st)
        if stmt.els is not None:
            stmt.els = self._block(stmt.els, st)
        return [stmt]

    def _capture_map(self, st):
        out = dict(st.capture_map)
        for kind in st.env:
            out[kind] = kind
        for var, kind in st.provided_vars.items():
            out[var] = kind
        return out

    def _pattern_locals(self, pat, locals_):
        if getattr(pat, "binding", None):
            locals_[pat.binding] = None
        for _name, sub in (getattr(pat, "fields", None) or []):
            self._pattern_locals(sub, locals_)

    def _provide(self, stmt, st):
        if st.capture:
            kind = stmt.bindings[0][0]
            self._escape(kind, "capture", stmt.line, stmt.col)
        env = dict(st.env)
        provided_vars = dict(st.provided_vars)
        prelude = []
        writeback = []
        for kind, expr in stmt.bindings:
            expr = self._expr(expr, st.derive(ctx="store"))
            provider = self._type_of(expr, st)
            if provider not in PROVIDERS[kind]:
                want = " or ".join(PROVIDERS[kind])
                got = provider or "an unknown type"
                raise ForgeError(
                    f"provide {{ {kind}: ... }} needs a {want} "
                    f"provider (got {got})",
                    stmt.line, stmt.col)
            var = expr.name if isinstance(expr, A.Var) else None
            if var is not None:
                if var in st.provided_vars:
                    raise ForgeError(
                        f"service '{kind}' is already provided "
                        f"from '{var}' in this scope; nested "
                        f"provide must use a different provider "
                        f"value", stmt.line, stmt.col)
                if var not in st.mutable:
                    raise ForgeError(
                        f"provide {{ {kind}: {var} }} needs "
                        f"'{var}' to be a let mut local so "
                        f"writes are visible after the block",
                        stmt.line, stmt.col)
            self.box_counter += 1
            box = f"__svc_{kind}_{self.box_counter}"
            self._require(provider, stmt.line, stmt.col)
            prelude.append(A.Let(
                box, True, f"[{provider}]",
                A.ArrayLit([expr], stmt.line, stmt.col),
                stmt.line, stmt.col))
            env[kind] = (provider, box)
            if var is not None:
                provided_vars[var] = kind
                writeback.append(A.Assign(
                    var,
                    A.Index(A.Var(box, stmt.line, stmt.col),
                            A.IntLit(0, stmt.line, stmt.col),
                            stmt.line, stmt.col),
                    stmt.line, stmt.col))
        inner = st.derive(
            env=env, provided_vars=provided_vars,
            provide_loops=st.provide_loops + (st.loop_depth,))
        body = self._block(stmt.body, inner)
        return prelude + [body] + writeback

    # -- expressions ---------------------------------------------
    def _expr(self, expr, st):
        if expr is None or isinstance(
                expr, (A.IntLit, A.FloatLit, A.StrLit, A.BoolLit)):
            return expr
        if isinstance(expr, A.Var):
            if expr.name in st.provided_vars:
                raise ForgeError(
                    f"provider '{expr.name}' is provided in "
                    f"this scope; read it after the provide "
                    f"block", expr.line, expr.col)
            if expr.name in st.env and expr.name not in st.locals:
                self._escape(expr.name, st.ctx,
                             expr.line, expr.col)
            if expr.name in st.capture_map and \
                    expr.name not in st.locals:
                self._escape(st.capture_map[expr.name],
                             "capture", expr.line, expr.col)
            return expr
        if isinstance(expr, A.Call):
            return self._call(expr, st)
        if isinstance(expr, A.Lambda):
            locals_ = dict(st.locals)
            for n, t in expr.params:
                locals_[n] = t
            inner = st.derive(env={}, locals_=locals_,
                              mutable=set(), provided_vars={},
                              ctx="capture", capture=True,
                              capture_map=self._capture_map(st),
                              loop_depth=0, provide_loops=())
            expr.body = self._block(expr.body, inner)
            return expr
        if isinstance(expr, A.StructLit):
            expr.fields = [
                (name, self._expr(value, st.derive(ctx="store")))
                for name, value in expr.fields]
            return expr
        if isinstance(expr, (A.ArrayLit, A.TupleLit)):
            expr.elems = [self._expr(e, st.derive(ctx="store"))
                          for e in expr.elems]
            return expr
        self._generic(expr, st)
        return expr

    def _generic(self, node, st):
        for key, value in list(vars(node).items()):
            if isinstance(value, A.Block):
                setattr(node, key, self._block(value, st))
            elif hasattr(value, "__dict__") and \
                    not isinstance(value, A.Pattern):
                setattr(node, key, self._expr(value, st))
            elif isinstance(value, list):
                setattr(node, key, [
                    self._expr(v, st)
                    if hasattr(v, "__dict__") else v
                    for v in value])

    def _arg_ctx(self, st):
        return st.ctx if st.ctx in ("spawn", "defer",
                                    "capture") else "pass"

    def _call(self, call, st):
        if call.name in OPS:
            kind, arity, table = OPS[call.name]
            if st.capture or st.ctx in ("spawn", "defer"):
                self._escape(kind, st.ctx, call.line, call.col)
            if kind not in st.env:
                raise ForgeError(
                    f"{call.name}() needs service '{kind}': "
                    f"declare needs {{ {kind} }} on "
                    f"'{self.current_fn}' or wrap the call in "
                    f"provide {{ {kind}: ... }} {{ ... }}",
                    call.line, call.col)
            if len(call.args) != arity:
                raise ForgeError(
                    f"{call.name}() takes exactly {arity} "
                    f"argument(s)", call.line, call.col)
            provider, box = st.env[kind]
            if box == f"__svc_{kind}":
                self.used_default.add(kind)
            iface, mode = table[provider]
            self._require(iface, call.line, call.col)
            self._require(provider, call.line, call.col)
            if mode == "mut":
                svc = A.Var(box, call.line, call.col)
            else:
                svc = A.Index(A.Var(box, call.line, call.col),
                              A.IntLit(0, call.line, call.col),
                              call.line, call.col)
            args = [svc] + [self._expr(a, st.derive(ctx=self._arg_ctx(st)))
                            for a in call.args]
            return A.Call(iface, args, call.line, call.col)
        callee = self.needs_fns.get(call.name)
        if callee is not None:
            if st.capture or st.ctx in ("spawn", "defer"):
                self._escape(callee.needs[0], st.ctx,
                             call.line, call.col)
            assignment = []
            boxes = []
            for kind in callee.needs:
                if kind not in st.env:
                    raise ForgeError(
                        f"call to '{call.name}' needs service "
                        f"'{kind}': declare needs {{ {kind} }} "
                        f"on '{self.current_fn}' or wrap the "
                        f"call in provide {{ {kind}: ... }} "
                        f"{{ ... }}", call.line, call.col)
                provider, box = st.env[kind]
                if box == f"__svc_{kind}":
                    self.used_default.add(kind)
                assignment.append(provider)
                boxes.append(A.Var(box, call.line, call.col))
            assignment = tuple(assignment)
            self._enqueue(call.name, assignment)
            call.args = [self._expr(a, st.derive(ctx=self._arg_ctx(st)))
                         for a in call.args] + boxes
            call.name = self._clone_name(call.name, assignment)
            return call
        call.args = [self._expr(a, st.derive(ctx=self._arg_ctx(st)))
                     for a in call.args]
        return call


def resolve_needs(program):
    """Desugar needs/provide in place. Idempotent: after a
    run no needs clauses or provide blocks remain."""
    _Resolver(program).run()
