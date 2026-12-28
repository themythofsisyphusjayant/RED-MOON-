"""Untrusted<T> + endorsement gate (S2): prompt-injection taint check.

`qasida check --untrusted <file.fg>` runs a label-taint analysis
over the parsed program. Values from external sources (web, file,
stdin, argv, request bodies, or an explicit `untrusted(...)`
marker / `Untrusted<...>` parameter, see stdlib/untrusted.fg)
carry the SOURCE label. Labels propagate through variables,
operations, containers and user-function returns (interprocedural
summaries, iterated to a fixpoint). A consequential sink --
command execution, file write/rename/mkdir/chmod, network send,
hardware poke -- must never receive SOURCE-labelled data, nor run
under SOURCE-labelled control flow (implicit flow: injected text
choosing the action is the same hijack). The only declassifier
is `endorse(value, validator)`: an explicit, auditable gate
where a deterministic validator (or human approval wrapper)
vouches for the value. Printing untrusted data is a data
position and stays legal.

Exit 1 with one line per violation when injected text can reach
a sink; exit 0 otherwise. Python-only in v1 (hosted deferred,
same pattern as S1 capability diff). Honest limit: this stops
control hijack, not persuasion of a human reader, and label
creep / rubber-stamp endorsement remain review concerns.
"""
import dataclasses

from . import ast_nodes as A
from .compiler import load_program

SOURCE = "*source*"

SOURCES = {
    "read_file", "try_read_file", "read_bytes", "try_read_bytes",
    "http_get", "http_read_request", "read_line", "args",
    "readdir", "try_readdir", "readlink", "try_readlink",
    "untrusted",
}

# Consequential sinks: mail/push/delete all ride these in Qasida
# (run_command for shell/mail/push, write/rename for delete-ish
# file effects, http_respond for sending).
SINKS = {
    "run_command", "run_command_argv", "write_file", "write_bytes", "rename",
    "mkdir", "symlink", "chmod", "chown", "http_respond",
    "http_respond_status", "mmap_set", "mmap_set32",
    "poke32", "csr_write", "ecall", "ecall3", "sbi_call",
}

ENDORSE = {"endorse", "endorse_with_human"}

# Methods that write their argument into the receiver container.
MUTATING_METHODS = {"push", "insert", "extend", "append"}


def _children(node):
    for f in dataclasses.fields(node):
        v = getattr(node, f.name)
        if dataclasses.is_dataclass(v):
            yield v
        elif isinstance(v, list):
            for item in v:
                if dataclasses.is_dataclass(item):
                    yield item
                elif isinstance(item, (list, tuple)):
                    for sub in item:
                        if dataclasses.is_dataclass(sub):
                            yield sub


class _Fn:
    def __init__(self, fn):
        self.fn = fn
        self.params = [p[0] for p in fn.params]
        self.sink_params = set()    # param names reaching a sink
        self.return_params = set()  # param names tainting return
        self.return_source = False  # return carries SOURCE
        # param name -> labels written INTO that param's container
        # (index/field assign, push/insert/extend, or a callee
        # mutating it). Without this, fill(xs) writing untrusted
        # text into xs laundered the label (external review,
        # 28 Dec 2026: echo PWNED three ways).
        self.mutate_params = {}


class _Analysis:
    def __init__(self, program):
        self.funcs = {}
        for fn in program.funcs:
            if fn.body is not None and not fn.is_extern:
                self.funcs[fn.name] = _Fn(fn)
        self.violations = []

    # -- expression labels -------------------------------------
    def expr_labels(self, node, env, control):
        if node is None or isinstance(node, (str, int, float, bool)):
            return set()
        if isinstance(node, A.Var):
            return set(env.get(node.name, ()))
        if isinstance(node, A.Call):
            return self.call_labels(node, env, control)
        if isinstance(node, A.MethodCall):
            labels = self.expr_labels(node.base, env, control)
            arg_labels = set()
            for a in node.args:
                arg_labels |= self.expr_labels(_unwrap(a), env,
                                                control)
            if getattr(node, "method", "") in MUTATING_METHODS:
                root = _root_var(node.base)
                if root:
                    self._taint_root(env, root, arg_labels | control)
            return labels | arg_labels
        if isinstance(node, A.IndirectCall):
            labels = self.expr_labels(node.callee, env, control)
            if SOURCE in labels:
                self._flag(node, "indirect call through "
                                 "untrusted callee")
            out = set()
            for a in node.args:
                out |= self.expr_labels(_unwrap(a), env, control)
            return out
        labels = set()
        for child in _children(node):
            labels |= self.expr_labels(child, env, control)
        return labels

    def call_labels(self, node, env, control):
        name = node.name
        arg_labels = [self.expr_labels(_unwrap(a), env, control)
                      for a in node.args]
        if name in ENDORSE:
            # The gate: validator vouches; labels stop here.
            return set()
        if name in SOURCES:
            return {SOURCE}
        if name in SINKS:
            for labels in arg_labels:
                self._sink(node, name, labels | control)
            return set()
        callee = self.funcs.get(name)
        if callee is None:
            # Unknown/extern builtin: labels flow through.
            out = set()
            for labels in arg_labels:
                out |= labels
            return out
        out = {SOURCE} if callee.return_source else set()
        for i, pname in enumerate(callee.params):
            if i >= len(arg_labels):
                break
            if pname in callee.sink_params:
                self._sink(node, f"{name} (sink via parameter "
                                 f"{pname})",
                           arg_labels[i] | control)
            if pname in callee.return_params:
                out |= arg_labels[i]
        self._apply_mutate_params(node, callee, arg_labels,
                                  env, control)
        return out

    def _apply_mutate_params(self, node, callee, arg_labels,
                             env, control):
        """Callee wrote into a container param: the caller's
        argument root inherits those labels (mapped back through
        the callee's parameter names)."""
        for pname, written in callee.mutate_params.items():
            if pname not in callee.params:
                continue
            i = callee.params.index(pname)
            if i >= len(node.args):
                continue
            root = _root_var(_unwrap(node.args[i]))
            if not root:
                continue
            mapped = self._map_labels(written, callee, arg_labels)
            self._taint_root(env, root, mapped | control
                             if SOURCE in mapped else mapped)

    @staticmethod
    def _map_labels(written, callee, arg_labels):
        mapped = set()
        for label in written:
            if label == SOURCE:
                mapped.add(SOURCE)
            elif label in callee.params:
                j = callee.params.index(label)
                if j < len(arg_labels):
                    mapped |= arg_labels[j]
        return mapped

    def _sink(self, node, sink, labels):
        if SOURCE in labels:
            self._flag(node, f"untrusted data reaches sink {sink} "
                             f"without endorse(...)")
        for label in labels:
            if label != SOURCE and self.current is not None:
                self.current.sink_params.add(label)

    def _flag(self, node, msg):
        line = getattr(node, "line", 0)
        entry = (line, msg)
        if entry not in self.violations:
            self.violations.append(entry)

    # -- statement walk ----------------------------------------
    def walk(self, node, env, control):
        if node is None or isinstance(node, (str, int, float, bool)):
            return
        if isinstance(node, A.Block):
            for stmt in node.stmts:
                self.walk(stmt, env, control)
            return
        if isinstance(node, (A.Let, A.Assign, A.IndexAssign,
                             A.FieldAssign)):
            self._walk_assign(node, env, control)
            return
        if isinstance(node, A.If):
            cond = self.expr_labels(node.cond, env, control)
            self.walk(node.then, env, control | cond)
            self.walk(node.els, env, control | cond)
            return
        if isinstance(node, A.While):
            cond = self.expr_labels(node.cond, env, control)
            self.walk(node.body, env, control | cond)
            return
        if isinstance(node, A.For):
            labels = self.expr_labels(node.expr, env, control)
            env[node.name] = labels
            self.walk(node.body, env, control)
            return
        if isinstance(node, A.Return):
            labels = self.expr_labels(node.expr, env, control)
            if self.current is not None:
                for label in labels:
                    if label == SOURCE:
                        self.current.return_source = True
                    else:
                        self.current.return_params.add(label)
            return
        if isinstance(node, A.Match):
            scrut = self.expr_labels(node.expr, env, control)
            for _pat, block in node.arms:
                self.walk(block, env, control | scrut)
            return
        if isinstance(node, A.Spawn):
            self.expr_labels(node.call, env, control)
            return
        if isinstance(node, A.ExprStmt):
            self.expr_labels(node.expr, env, control)
            return
        # Generic: expressions for side-effect sinks, nested stmts.
        if dataclasses.is_dataclass(node):
            for child in _children(node):
                if isinstance(child, (A.Block, A.If, A.While,
                                      A.For, A.Let, A.Assign,
                                      A.Return, A.ExprStmt,
                                      A.Spawn, A.Scope, A.Try,
                                      A.Match)):
                    self.walk(child, env, control)
                else:
                    self.expr_labels(child, env, control)

    def _taint_root(self, env, root, labels):
        if not labels:
            return
        env.setdefault(root, set()).update(labels)
        if self.current is not None and \
                root in self.current.params:
            self.current.mutate_params.setdefault(
                root, set()).update(labels)

    def _walk_assign(self, node, env, control):
        labels = self.expr_labels(node.expr, env, control) | control
        if isinstance(node, (A.Let, A.Assign)):
            if isinstance(node.expr, A.Var):
                # Aliasing: both names share one label set, so a
                # write through either taints both.
                shared = env.get(node.name, set()) | \
                    env.get(node.expr.name, set()) | labels
                env[node.name] = shared
                env[node.expr.name] = shared
            elif isinstance(node, A.Let):
                env[node.name] = set(labels)
            else:
                env.setdefault(node.name, set()).update(labels)
        else:
            base = node.base if isinstance(node, A.IndexAssign) \
                else node.target
            root = _root_var(base)
            if root:
                self._taint_root(env, root, labels)

    def run(self):
        # Fixpoint over summaries; violations from the last pass
        # are the verdict (earlier passes may under-report while
        # summaries still grow, never over-report SOURCE reach).
        for _ in range(20):
            before = [(frozenset(f.sink_params),
                       frozenset(f.return_params),
                       f.return_source,
                       frozenset((k, frozenset(v)) for k, v
                                 in f.mutate_params.items()))
                      for f in self.funcs.values()]
            self.violations = []
            for info in self.funcs.values():
                self.current = info
                env = {}
                for pname, ptype in info.fn.params:
                    labels = {pname}
                    if "Untrusted" in str(ptype):
                        labels.add(SOURCE)
                    env[pname] = labels
                self.walk(info.fn.body, env, set())
            after = [(frozenset(f.sink_params),
                      frozenset(f.return_params),
                      f.return_source,
                      frozenset((k, frozenset(v)) for k, v
                                in f.mutate_params.items()))
                     for f in self.funcs.values()]
            if before == after:
                break
        return self.violations


def _unwrap(arg):
    return arg.expr if isinstance(arg, A.NamedArg) else arg


def _root_var(node):
    while dataclasses.is_dataclass(node) and \
            not isinstance(node, A.Var):
        kids = list(_children(node))
        if not kids:
            return None
        node = kids[0]
    return node.name if isinstance(node, A.Var) else None


def check_untrusted(path):
    """Return (flagged, lines). flagged=True iff a sink is
    reachable from untrusted data without endorsement."""
    program = load_program(path)
    violations = _Analysis(program).run()
    if violations:
        lines = [f"untrusted: line {line}: {msg}"
                 for line, msg in sorted(violations)]
        lines.append("untrusted: endorsement gate required "
                     "(endorse(value, validator))")
        return True, lines
    return False, ["untrusted: no untrusted data reaches a sink"]
