"""Effect levels: total / never_panics / unconfined.

Inference extends the error-sets machinery (#50) to panics, IO
and termination: a second checker pass, after contracts
analysis (so proved marks exist), computes one summary per
function by a worklist fixpoint over the call graph. Summaries
only widen; anything unprovable widens toward unconfined,
never guesses a stronger level. Levels are compile-time only
and erased at runtime: no codegen change.

  total        never panics, no IO, no spawn/extern/indirect
               call, terminates (no while, no recursion)
  never_panics no semantic panic reachable; IO, while loops
               and recursion allowed (termination unpromised)
  unconfined   anything may happen (unproved panic source,
               extern, spawn, indirect call, failing helper)

Ambient resource failure (OOM, stack overflow) is excluded by
definition. A function's own requires does not widen it (the
caller's promise; its facts prove the body); an unproved
requires at a call site is the caller's panic source, an
unproved ensures check is the callee's. Generic functions get
ONE template summary (type parameters unknown, so arithmetic
on T widens); instantiations are not dumped separately and
callers join the template summary. Methods are inferred and
dumped as Struct__method; declarations are top-level only.

File-level defaults: a file may open with `effect <level>;`,
which holds every top-level non-extern function defined in
that file to the level exactly as if it carried the clause,
unless it declares its own level or opts out with
`effect partial`. The parser stamps the default onto the
file's own functions (FuncDef.file_effect) before the import
merge, so defaults never leak across imports. Methods,
externs and generated generator functions carry no stamp
and stay inferred-only (the v1 declaration scope). The dump
shows the effective (= inferred) level plus its governing
source: declared / file-default / opt-out / inferred.

Capability effects (21 Dec 2026) ride the same walker: a
function's inferred capability set (which IO domains it may
touch: clock, console, file, machine, net, process) is the
union over its direct builtins and its callees, computed by
the same fixpoint. Unknown callee shapes (extern, indirect
through a plain/TOP fn type, try_call of an undeclared
function, unknown-receiver method, unclassified builtin)
widen to all six, never silently capability-free; an
indirect call through a capability-row fn type
(`fn(int) -> int capabilities {}`) joins exactly that row
-- the row is checked at every value flow by row subtyping
(fntypes.row_accepts), a named value's row is its declared
ceiling, and a lambda's declared `capabilities` clause is
checked against its body by a sub-walk here -- so a pure
callback under `capabilities none` is accepted while an
undeclared or wider callback still rejects. Spawn joins
process plus the spawned function's set. A declared
`capabilities <set>` clause (or file `capabilities <set>;`
default, `capabilities partial` opt-out) narrower than the
inferred set is a checker error with a witness chain to the
builtin or unknown shape that exercises the missing domain.
Row polymorphism: a `row R` function's summary carries
the abstract sentinel row:R beside its concrete domains;
a call site joins the concrete part plus the callback
argument's capability row (binding R), so map with a
pure callback is capability-free and map with a console
callback joins console at the call site, witnessed
through the higher-order call.
`total` implies the empty set; `never_panics` constrains
panics, not capabilities; declared `unconfined` imposes no
capability ceiling, and an inferred unconfined level from a
panic source does not widen the set. Erased at runtime.

The hosted checker mirrors this file (examples/selfhost_check.fg,
effect_* functions); the two must agree byte-for-byte on dump
output and on declared-vs-inferred error messages.
"""

from collections import deque

from . import ast_nodes as A
from .contracts import (
    INT_MAX,
    INT_MIN,
    Prover,
    _assigned_vars,
    _drop_facts,
    _has_call,
    _stmt_exits,
    linear_form,
)
from .errors import ForgeError
from .fntypes import (
    declared_cap_row,
    fn_cap_row,
    fn_parts,
    fn_row_var,
    fn_type_string,
    is_fn_type,
    lambda_cap_row,
    row_carrier_args,
)

LEVELS = {"total": 0, "never_panics": 1, "unconfined": 2}
LEVEL_NAMES = ["total", "never_panics", "unconfined"]

# Builtin classification, mirrored in the hosted checker
# (effect_builtin_level). 0 total, 1 never_panics (IO/state,
# no panic), 2 unconfined (may panic / spawn-like / hardware).
# Anything not listed widens to unconfined.
BUILTIN_LEVEL = {
    # total: pure computation / local mutation / compile-time
    "len": 0, "range": 0, "sqrt": 0, "exp": 0, "log": 0,
    "sin": 0, "cos": 0, "tan": 0, "pow": 0,
    "wrapping_add": 0, "wrapping_sub": 0, "wrapping_mul": 0,
    "wrapping_neg": 0, "split": 0, "join": 0, "trim": 0,
    "starts_with": 0, "ends_with": 0, "str_compare": 0,
    "push": 0, "reserve": 2, "fill": 2, "char_at": 2, "pin": 0, "fence": 0, "move": 0, "refcount": 0,
    # never_panics: IO / observable state, failure as a value
    "print": 1, "println": 1, "eprintln": 1,
    "clock_micros": 1, "panicked_tasks": 1, "last_errno": 1,
    "args": 1, "getenv": 1, "read_line": 1, "write_file": 1,
    "write_bytes": 1, "file_exists": 1, "is_dir": 1,
    "stat_mode": 1, "stat_uid": 1, "stat_gid": 1,
    "mkdir": 1, "rename": 1, "symlink": 1, "chmod": 1,
    "chown": 1, "try_read_file": 1, "try_read_bytes": 1,
    "try_readdir": 1, "try_readlink": 1, "try_alloc": 1,
    "alloc_count": 1, "free_count": 1, "arr_alloc_count": 1,
    "arr_free_count": 1, "weak_new": 1, "weak_upgrade": 1,
    # unconfined: may panic, spawn-like, or touch hardware
    "fail": 2, "fail_compile": 2, "assert": 2,
    "read_file": 2, "read_bytes": 2, "readdir": 2,
    "readlink": 2, "parse_int": 2, "parse_float": 2,
    "substr": 2, "abs": 2, "run_command": 2, "run_command_argv": 2, "try_call": 2,
    "http_get": 2, "http_listen": 2, "http_accept": 2,
    "http_read_request": 2, "http_respond": 2,
    "http_respond_status": 2, "http_close": 2,
    "mmap_open": 2, "mmap_get": 2, "mmap_set": 2,
    "mmap_close": 2, "mmap_grow": 2, "mmap_get32": 2,
    "mmap_set32": 2, "peek32": 2, "poke32": 2,
    "csr_read": 2, "csr_write": 2, "csr_set": 2,
    "csr_clear": 2, "ecall": 2, "ecall3": 2, "asm": 2,
    "sbi_call": 2, "sbi_last_value": 2,
    "parallel_dot": 2, "parallel_matmul": 2,
    "atomic_new": 2,
    "atomic_load": 2,
    "atomic_store": 2,
    "atomic_fetch_add": 2,
    "atomic_cas": 2,
    "atomic_free": 2,
    "chan_new": 2,
    "chan_send": 2,
    "chan_try_send": 2,
    "chan_recv": 2,
    "chan_try_recv": 2,
    "chan_close": 2,
    "chan_len": 2,
    "chan_free": 2,
    "det_gate_begin": 2,
    "det_yield": 2,
    "det_gate_end": 2,
    "spawn_task": 2,
    "join_task": 2,
    "task_done": 2,
    "schan_new": 2,
    "schan_send": 2,
    "schan_try_send": 2,
    "schan_recv": 2,
    "schan_try_recv": 2,
    "schan_close": 2,
    "schan_len": 2,
    "schan_free": 2,
    "tchan_new": 2,
    "tchan_send": 2,
    "tchan_try_send": 2,
    "tchan_recv": 2,
    "tchan_try_recv": 2,
    "tchan_close": 2,
    "tchan_len": 2,
    "tchan_free": 2,
}

# Capability effects: the six IO domains, canonical order
# (dump, errors and fmt all use it), mirrored in the hosted
# checker (effect_builtin_capability). Derived from the real
# builtin surface: there is no random builtin, so there is
# no random capability; getenv rides under process with
# args (both read process state; http_get's internal
# proxy-environment lookup rides under net). Builtins absent
# from BUILTIN_CAPABILITY exercise no capability: pure
# computation, panic-only helpers (fail/assert/parse_*/
# substr/abs -- panics are the ladder's fact), and ambient
# runtime counters (alloc_count, last_errno,
# panicked_tasks, weak_*, try_alloc).
CAPABILITIES = ("clock", "console", "file", "machine",
                "net", "process")
BUILTIN_CAPABILITY = {
    "clock_micros": "clock",
    "print": "console", "println": "console",
    "eprintln": "console", "read_line": "console",
    "read_file": "file", "try_read_file": "file",
    "read_bytes": "file", "try_read_bytes": "file",
    "write_file": "file", "write_bytes": "file",
    "file_exists": "file", "is_dir": "file",
    "stat_mode": "file", "stat_uid": "file",
    "stat_gid": "file", "mkdir": "file",
    "readdir": "file", "try_readdir": "file",
    "rename": "file", "symlink": "file",
    "readlink": "file", "try_readlink": "file",
    "chmod": "file", "chown": "file",
    "mmap_open": "file", "mmap_get": "file",
    "mmap_set": "file", "mmap_close": "file",
    "mmap_grow": "file", "mmap_get32": "file",
    "mmap_set32": "file",
    "peek32": "machine", "poke32": "machine",
    "csr_read": "machine", "csr_write": "machine",
    "csr_set": "machine", "csr_clear": "machine",
    "ecall": "machine", "ecall3": "machine", "asm": "machine",
    "sbi_call": "machine", "sbi_last_value": "machine",
    "http_get": "net", "http_listen": "net",
    "http_accept": "net", "http_read_request": "net",
    "http_respond": "net", "http_respond_status": "net",
    "http_close": "net",
    "run_command": "process", "run_command_argv": "process", "args": "process",
    "getenv": "process",
    "parallel_dot": "process", "parallel_matmul": "process",
    "spawn_task": "process",
}
ALL_CAPABILITIES = frozenset(CAPABILITIES)


def format_cap_set(caps):
    """Canonical set rendering: [console, file], [] empty.
    Abstract row sentinels render after the concrete
    domains: [console, row R]."""
    shown = [c for c in CAPABILITIES if c in caps]
    shown += sorted(
        "row " + c[4:] for c in caps
        if isinstance(c, str) and c.startswith("row:"))
    return "[" + ", ".join(shown) + "]"


# Builtin return types for the walker's local type tracking
# (only the int/float/str/bool/array distinctions matter).
BUILTIN_RET = {
    "len": "int", "char_at": "int", "range": "[int]", "clock_micros": "int",
    "panicked_tasks": "int", "last_errno": "int",
    "sqrt": "float", "exp": "float", "log": "float",
    "sin": "float", "cos": "float", "tan": "float",
    "pow": "float", "abs": "int", "wrapping_add": "int",
    "wrapping_sub": "int", "wrapping_mul": "int",
    "wrapping_neg": "int", "read_file": "str",
    "read_line": "str", "getenv": "str", "write_file": "bool",
    "read_bytes": "[int]", "write_bytes": "bool",
    "file_exists": "bool", "args": "[str]",
    "parse_int": "int", "parse_float": "float",
    "run_command": "int", "run_command_argv": "int", "split": "[str]", "join": "str",
    "substr": "str", "trim": "str", "starts_with": "bool",
    "ends_with": "bool", "http_get": "str",
    "http_listen": "int", "http_accept": "int",
    "http_read_request": "str", "http_respond": "int",
    "http_respond_status": "int", "http_close": "int",
    "alloc_count": "int", "free_count": "int",
    "arr_alloc_count": "int", "arr_free_count": "int",
    "refcount": "int", "weak_new": "int",
    "weak_upgrade": "(bool, [int])", "mmap_open": "int",
    "mmap_get": "int", "mmap_grow": "int", "mmap_get32": "int",
    "peek32": "int", "csr_read": "int", "ecall": "int",
    "ecall3": "int", "sbi_call": "int", "sbi_last_value": "int",
    "mkdir": "bool", "rename": "bool",
    "symlink": "bool", "chmod": "bool", "chown": "bool",
    "is_dir": "bool", "stat_mode": "int", "stat_uid": "int",
    "stat_gid": "int", "str_compare": "int",
    "parallel_dot": "float", "parallel_matmul": "[float]",
    "atomic_new": "int",
    "atomic_load": "int",
    "atomic_store": "int",
    "atomic_fetch_add": "int",
    "atomic_cas": "bool",
    "atomic_free": "bool",
    "chan_new": "int",
    "chan_send": "bool",
    "chan_try_send": "bool",
    "chan_recv": "int",
    "chan_try_recv": "[int]",
    "chan_close": "bool",
    "chan_len": "int",
    "chan_free": "bool",
    "det_gate_begin": "bool",
    "det_yield": "int",
    "det_gate_end": "bool",
    "tchan_free": "bool",
    "tchan_len": "int",
    "tchan_close": "bool",
    "tchan_try_send": "bool",
    "tchan_send": "bool",
    "schan_free": "bool",
    "schan_len": "int",
    "schan_close": "bool",
    "schan_try_recv": "[str]",
    "schan_recv": "str",
    "schan_try_send": "bool",
    "schan_send": "bool",
    "schan_new": "int",
    "task_done": "bool",
    "try_read_file": "Result<str, str>",
    "try_read_bytes": "Result<[int], str>",
    "try_readdir": "Result<[str], str>",
    "try_readlink": "Result<str, str>",
}

FIXED_RANGES = {
    "i8": (-128, 127), "i16": (-32768, 32768 - 1),
    "i32": (-2147483648, 2147483647),
    "u8": (0, 255), "u16": (0, 65535),
    "u32": (0, 4294967295), "u64": (0, 18446744073709551615),
}
INT_RANGE = (INT_MIN, INT_MAX)
MUL_PROOF_CAP = 1000000000


def _elem_type(t):
    if t == "str":
        return "str"
    if t.startswith("[") and t.endswith("]"):
        inner = t[1:-1]
        if ";" in inner:
            return inner.split(";")[0].strip()
        return inner
    return "?"


def _tuple_elems(t):
    if t.startswith("(") and t.endswith(")"):
        inner = t[1:-1]
        parts, depth, cur = [], 0, ""
        for ch in inner:
            if ch in "(<[":
                depth += 1
            elif ch in ")>]":
                depth -= 1
            if ch == "," and depth == 0:
                parts.append(cur.strip())
                cur = ""
            else:
                cur += ch
        if cur.strip():
            parts.append(cur.strip())
        return parts
    return []


def _generic_parts(t):
    """(base, [args]) for Base<a, b>, else None."""
    lt = t.find("<")
    if lt < 0 or not t.endswith(">"):
        return None
    inner = t[lt + 1:-1]
    parts, depth, cur = [], 0, ""
    for ch in inner:
        if ch in "(<[":
            depth += 1
        elif ch in ")>]":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return t[:lt], parts


class EffectAnalysis:
    """One summary per function (template for generics,
    Struct__method for methods, externs unconfined), computed
    by fixpoint; declared levels checked with a witness."""

    def __init__(self, program, structs, method_types,
                 enum_variants, enum_payloads):
        self.program = program
        self.structs = structs or {}
        self.method_types = method_types or {}
        self.enum_variants = enum_variants or {}
        self.enum_payloads = enum_payloads or {}
        # Entries in dump order: program funcs excluding
        # generic instantiations (specs carry contract_origin;
        # methods are already appended mangled after source
        # funcs by the checker, matching the hosted two-pass
        # dump order).
        self.entries = []  # (key, fn)
        self.funcs = {}    # key -> fn (templates, methods)
        self.alias = {}    # spec mangled name -> template key
        for fn in program.funcs:
            origin = getattr(fn, "contract_origin", None)
            if origin:
                self.alias[fn.name] = origin
                continue
            if fn.name in self.funcs:
                continue
            self.funcs[fn.name] = fn
            self.entries.append((fn.name, fn))
        # Specs also resolve requires/ret through the template;
        # keep the spec node for its clause presence.
        self.spec_funcs = {fn.name: fn for fn in program.funcs}
        self.summaries = {}
        # Capability effects: inferred set per entry, plus
        # the body-order capability events of its last walk
        # (leaf builtin/unknown shapes and callee edges) for
        # witness chains. Events depend only on static call
        # resolution, never on summaries, so the last walk's
        # events are the final ones.
        self.cap_summaries = {}
        self.cap_events = {}
        # Declared-capability lambdas found per entry walk:
        # (line, col, declared frozenset, inferred
        # frozenset, body-order cap events). Checked after
        # the fixpoint, when callee summaries are final.
        self.lambda_cap_checks = {}
        self.callees = {}
        self.bound_hit = False
        self.drop_structs = {
            s for s, ms in self.method_types.items() if "drop" in ms}
        # Invariants v1: an unproved invariant check is a panic
        # source, like an unproved ensures.
        self.inv_structs = {
            sd.name for sd in
            (getattr(program, "structs", None) or [])
            if getattr(sd, "invariant", None) is not None}
        self._prover_cache = {}

    # -- driver --------------------------------------------------

    def run(self):
        for key, fn in self.entries:
            self.summaries[key] = 2 if getattr(fn, "is_extern", False) else 0
            # Extern FFI can do anything: all capabilities,
            # never silently capability-free.
            self.cap_summaries[key] = (
                set(ALL_CAPABILITIES)
                if getattr(fn, "is_extern", False) else set())
            self.cap_events[key] = []
            self.callees[key] = set()
        callers = {}
        worklist = deque(key for key, fn in self.entries
                         if not getattr(fn, "is_extern", False))
        in_worklist = set(worklist)
        steps = 0
        while worklist:
            key = worklist.popleft()
            in_worklist.discard(key)
            steps += 1
            if steps > 10000:
                self.bound_hit = True
                break
            level, callees = self._walk_fn(self.funcs[key], -1)
            self.callees[key] = callees
            self.cap_events[key] = self._cap_events
            self.lambda_cap_checks[key] = \
                self._walk_lambda_caps
            for callee in callees:
                callers.setdefault(callee, set()).add(key)
            grew = level > self.summaries[key]
            if grew:
                self.summaries[key] = level
            if not self._caps <= self.cap_summaries[key]:
                self.cap_summaries[key] |= self._caps
                grew = True
            if grew:
                for caller in callers.get(key, ()):
                    if caller not in in_worklist:
                        worklist.append(caller)
                        in_worklist.add(caller)
        if self.bound_hit:
            for key in self.summaries:
                self.summaries[key] = 2
                self.cap_summaries[key] = set(ALL_CAPABILITIES)
        else:
            self._taint_cycles()
        self._check_declared()
        self._check_capabilities()
        self._check_lambda_capabilities()
        return self

    def _taint_cycles(self):
        """Functions that can reach a call cycle may diverge:
        widen past total. Leaf pruning: repeatedly remove
        nodes whose callees are all removed; what remains can
        reach a cycle (callers of a cycle included, which is
        exactly the set that must widen)."""
        remaining = {key for key, fn in self.entries
                     if not getattr(fn, "is_extern", False)}
        out_deg = {}
        callers = {}
        for key in remaining:
            deps = [c for c in self.callees.get(key, ())
                    if c in remaining]
            out_deg[key] = len(deps)
            for c in deps:
                callers.setdefault(c, []).append(key)
        queue = deque(k for k in remaining if out_deg[k] == 0)
        while queue:
            key = queue.popleft()
            if key not in remaining:
                continue
            remaining.discard(key)
            for caller in callers.get(key, ()):
                out_deg[caller] -= 1
                if out_deg[caller] == 0:
                    queue.append(caller)
        for key in remaining:
            self.summaries[key] = max(self.summaries[key], 1)

    def _governing(self, fn):
        """(source, level-or-None): where the promise
        governing this function came from. An own level
        clause wins over the file default; `effect partial`
        is an explicit opt-out; no stamp and no clause (or
        an exempt shape: method, extern, generated
        generator fn) is inferred-only."""
        declared = getattr(fn, "effect", None)
        if declared == "partial":
            return "opt-out", None
        if declared is not None:
            return "declared", declared
        file_default = getattr(fn, "file_effect", None)
        if file_default is not None:
            return "file-default", file_default
        return "inferred", None

    def _check_declared(self):
        for key, fn in self.entries:
            source, governing = self._governing(fn)
            if governing is None:
                continue
            if LEVELS[governing] < self.summaries[key]:
                _level, _callees, witness = self._walk_fn(
                    fn, LEVELS[governing], want_witness=True)
                if witness is None:
                    witness = "inference bound reached"
                if source == "file-default":
                    raise ForgeError(
                        f"function '{key}' falls under the "
                        f"file effect default {governing} "
                        f"but its inferred effect is "
                        f"{LEVEL_NAMES[self.summaries[key]]} "
                        f"(witness: {witness})",
                        fn.line, fn.col)
                raise ForgeError(
                    f"function '{key}' declares effect {governing} "
                    f"but its inferred effect is "
                    f"{LEVEL_NAMES[self.summaries[key]]} "
                    f"(witness: {witness})",
                    fn.line, fn.col)

    def dump_lines(self):
        # Effective level (= inferred, the strongest proved)
        # plus the governing source, one shape on every line.
        return [f"fn {key}: {LEVEL_NAMES[self.summaries[key]]} "
                f"({self._governing(fn)[0]})"
                for key, fn in self.entries]

    # -- capability effects ------------------------------------

    def _cap_governing(self, fn):
        """(source, ceiling-set-or-None): where the
        capability ceiling governing this function came
        from, in the file-effects vocabulary. An own clause
        wins over the file default; `capabilities partial`
        is an explicit opt-out; no stamp and no clause (or
        an exempt shape: method, extern, generated
        generator fn) is inferred-only."""
        declared = getattr(fn, "capabilities", None)
        if declared == "partial":
            return "opt-out", None
        if declared is not None:
            return "declared", set(declared)
        file_default = getattr(fn, "file_capabilities", None)
        if file_default is not None:
            return "file-default", set(file_default)
        if getattr(fn, "row_var", None):
            # Row clause alone: concrete ceiling is empty,
            # the abstract row covers the sentinel.
            return "declared", set()
        return "inferred", None

    def _check_capabilities(self):
        for key, fn in self.entries:
            source, ceiling = self._cap_governing(fn)
            if ceiling is None:
                continue
            missing = [c for c in CAPABILITIES
                       if c in self.cap_summaries[key]
                       and c not in ceiling]
            if not missing:
                continue
            cap = missing[0]
            witness = self._cap_witness(key, cap)
            if witness is None:
                witness = "inference bound reached"
            shown_ceiling = set(ceiling)
            if getattr(fn, "row_var", None):
                shown_ceiling.add(f"row:{fn.row_var}")
            if source == "file-default":
                raise ForgeError(
                    f"function '{key}' falls under the "
                    f"file capabilities default "
                    f"{format_cap_set(shown_ceiling)} but its "
                    f"inferred capabilities include {cap} "
                    f"(witness: {witness})",
                    fn.line, fn.col)
            raise ForgeError(
                f"function '{key}' declares capabilities "
                f"{format_cap_set(shown_ceiling)} but its "
                f"inferred capabilities include {cap} "
                f"(witness: {witness})",
                fn.line, fn.col)

    def _cap_witness(self, key, cap):
        """Witness chain key -> ... -> callee -> leaf for
        `cap`: depth-first over body-order capability
        events, first leaf exercising the capability wins.
        The visited set makes recursion/mutual recursion
        terminate; a callee whose subtree was fully explored
        without the leaf cannot gain one via another path."""
        visited = set()

        def search(k, path):
            if k in visited:
                return None
            visited.add(k)
            for kind, name, line, col, caps in \
                    self.cap_events.get(k, []):
                if kind == "leaf":
                    if cap in caps:
                        return " -> ".join(
                            path + [f"{name} at {line}:{col}"])
                elif cap in self.cap_summaries.get(name, ()):
                    found = search(name, path + [name])
                    if found is not None:
                        return found
            return None

        return search(key, [key])

    def _check_lambda_capabilities(self):
        """A lambda's declared `capabilities` clause bounds
        its body, exactly like a named function's ceiling:
        narrower than the body's inferred set is an error
        with a witness chain. Entry order, then body order,
        matching the hosted checker."""
        for key, _fn in self.entries:
            for line, col, declared, inferred, events in \
                    self.lambda_cap_checks.get(key, []):
                missing = [c for c in CAPABILITIES
                           if c in inferred
                           and c not in declared]
                if not missing:
                    continue
                cap = missing[0]
                witness = self._cap_witness_events(
                    events, cap, ["lambda"])
                if witness is None:
                    witness = "inference bound reached"
                raise ForgeError(
                    f"lambda declares capabilities "
                    f"{format_cap_set(declared)} but its "
                    f"inferred capabilities include {cap} "
                    f"(witness: {witness})", line, col)

    def _cap_witness_events(self, events, cap, path):
        """_cap_witness over a lambda body's own events."""
        visited = set()

        def search_events(evs, pth):
            for kind, name, line, col, caps in evs:
                if kind == "leaf":
                    if cap in caps:
                        return " -> ".join(
                            pth + [f"{name} at {line}:{col}"])
                elif cap in self.cap_summaries.get(name, ()):
                    found = search_fn(name, pth + [name])
                    if found is not None:
                        return found
            return None

        def search_fn(k, pth):
            if k in visited:
                return None
            visited.add(k)
            return search_events(
                self.cap_events.get(k, []), pth)

        return search_events(events, path)

    def cap_dump_lines(self):
        # Inferred set (the evidence) plus the governing
        # source and, where a ceiling governs, the ceiling.
        lines = []
        for key, fn in self.entries:
            source, ceiling = self._cap_governing(fn)
            shown = format_cap_set(self.cap_summaries[key])
            if ceiling is not None:
                shown_ceiling = set(ceiling)
                if getattr(fn, "row_var", None):
                    shown_ceiling.add(f"row:{fn.row_var}")
                lines.append(
                    f"fn {key}: {shown} ({source} "
                    f"{format_cap_set(shown_ceiling)})")
            else:
                lines.append(f"fn {key}: {shown} ({source})")
        return lines

    # -- per-function walk ---------------------------------------
    # threshold: witness mode records the first contribution
    # strictly above it. Returns (level, callees[, witness]).

    def _walk_fn(self, fn, threshold, want_witness=False):
        self._level = 0
        self._caps = set()
        self._cap_events = []
        self._walk_lambda_caps = []
        self._callees = set()
        self._threshold = threshold
        self._witness = None
        self._scopes = [{n: t for n, t in fn.params}]
        self._ensures = getattr(fn, "ensures", None)
        for _pn, pt in fn.params:
            self._note_binding_type(pt, fn)
        facts = []
        if getattr(fn, "requires", None) is not None:
            facts.append((fn.requires, True, None))
        # Old/new v1: entry snapshots evaluate at entry, so
        # their panic sources (index/div/overflow) are the
        # callee's, proved against requires like the clause.
        # The snapshot itself allocates nothing (value types
        # only), so it never denies total/never_panics alone.
        if getattr(fn, "ensures", None) is not None:
            from .contracts import old_exprs
            for inner in old_exprs(fn.ensures):
                self._walk_expr(inner, facts)
        if fn.body is not None:
            self._walk_block(fn.body, facts)
        if want_witness:
            return self._level, self._callees, self._witness
        return self._level, self._callees

    def _join(self, level, witness, node):
        self._level = max(self._level, level)
        if (self._witness is None and level > self._threshold
                and witness is not None):
            self._witness = (f"{witness} at "
                             f"{node.line}:{node.col}")

    def _cap_leaf(self, caps, text, node):
        """Record a direct capability leaf (builtin or
        unknown-call shape) in body order and join its set
        into the walk's inferred capabilities."""
        self._caps |= caps
        self._cap_events.append(
            ("leaf", text, node.line, node.col, frozenset(caps)))

    def _cap_call(self, key):
        """Record a callee edge for witness chains and join
        the callee's current summary (the fixpoint rewalks
        callers when a summary grows)."""
        self._caps |= self.cap_summaries.get(
            key, ALL_CAPABILITIES)
        self._cap_events.append(("call", key, 0, 0, None))

    def _caps_of_type(self, t):
        """Capability set of a callback value type: its
        declared row, the abstract sentinel for a row
        variable, or all six when undeclared/unknown."""
        if is_fn_type(t):
            row_var = fn_row_var(t)
            if row_var:
                return {f"row:{row_var}"}
            caps = fn_cap_row(t)
            if caps is not None and "*" not in caps:
                return set(caps)
        return set(ALL_CAPABILITIES)

    def _cap_row_call(self, key, callee, call, arg_types):
        """Join a row-polymorphic call: the callee's
        concrete summary (abstract sentinel stripped)
        plus each carrier callback argument's capability
        row, binding the row variable at this call site.
        The leaf event witnesses through the higher-order
        call to the callback."""
        concrete = {c for c in self.cap_summaries.get(
            key, ALL_CAPABILITIES)
            if not (isinstance(c, str)
                    and c.startswith("row:"))}
        self._caps |= concrete
        self._cap_events.append(("call", key, 0, 0, None))
        unwrapped = [a.expr if isinstance(a, A.NamedArg)
                     else a for a in call.args]
        by_id = {id(a): t for a, t in zip(unwrapped, arg_types)}
        for carrier in row_carrier_args(
                callee.params, callee.row_var, call.args):
            caps = self._caps_of_type(by_id.get(id(carrier)))
            cb = carrier.name if isinstance(
                carrier, A.Var) else "indirect call"
            self._cap_leaf(caps, f"{key} -> {cb}", call)

    def _note_binding_type(self, t, node):
        if t in self.drop_structs:
            key = f"{t}__drop"
            self._callees.add(key)
            self._cap_call(key)
            self._join(self.summaries.get(key, 2),
                       f"drop hook '{key}'", node)

    def _lookup(self, name):
        for scope in reversed(self._scopes):
            if name in scope:
                return scope[name]
        return None

    def _prover(self, facts):
        # Cache by list identity + length. The cached entry
        # holds a reference to the facts list itself, so its
        # id cannot be reused by a different list while the
        # entry lives; the identity re-check makes a stale
        # hit impossible regardless.
        key = id(facts)
        cached = self._prover_cache.get(key)
        if cached is not None and cached[0] is facts \
                and cached[1] == len(facts):
            return cached[2]
        prover = Prover(facts)
        if len(self._prover_cache) > 512:
            self._prover_cache.clear()
        self._prover_cache[key] = (facts, len(facts), prover)
        return prover

    def _interval(self, expr, facts):
        form = linear_form(expr)
        if form is None:
            return (None, None)
        term, off = form
        if term == "0":
            return (off, off)
        if not facts:
            if term.startswith("len("):
                return (0, None)
            return (None, None)
        return self._prover(facts).interval(form)

    def _prove(self, expr, facts):
        return self._prover(facts).prove(expr)

    # -- statements ----------------------------------------------

    def _walk_block(self, block, facts):
        self._scopes.append({})
        for stmt in block.stmts:
            facts = self._walk_stmt(stmt, facts)
        self._scopes.pop()
        return facts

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
            facts.append((A.BinOp(">=", var, zero, line, col),
                          True, None))
            length = A.Call("len", [expr], line, col)
            facts.append((A.BinOp("<", var, length, line, col),
                          True, None))
        return facts

    def _walk_stmt(self, stmt, facts):
        if isinstance(stmt, A.Block):
            return self._walk_block(stmt, facts)
        if isinstance(stmt, A.Scope):
            return self._walk_block(stmt.body, facts)
        if isinstance(stmt, A.If):
            self._walk_expr(stmt.cond, facts)
            self._walk_block(stmt.then,
                             facts + [(stmt.cond, True, None)])
            if stmt.els is not None:
                self._walk_block(stmt.els,
                                 facts + [(stmt.cond, False, None)])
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
        if isinstance(stmt, A.While):
            self._join(1, "while loop", stmt)
            self._walk_expr(stmt.cond, facts)
            assigned = _assigned_vars(stmt.body)
            body_facts = _drop_facts(facts, assigned, False)
            body_facts = body_facts + [(stmt.cond, True, None)]
            self._walk_block(stmt.body, body_facts)
            after = _drop_facts(facts, assigned, _has_call(stmt.body))
            return after + [(stmt.cond, False, None)]
        if isinstance(stmt, A.For):
            if isinstance(stmt, A.ParallelFor):
                self._join(2, "parallel for loop", stmt)
                self._cap_leaf({"process"},
                               "parallel for loop", stmt)
            it = self._walk_expr(stmt.expr, facts)
            assigned = _assigned_vars(stmt.body) | {stmt.name}
            body_facts = _drop_facts(facts, assigned, False)
            body_facts = body_facts + self._for_facts(stmt)
            self._scopes.append({stmt.name: _elem_type(it)})
            self._note_binding_type(_elem_type(it), stmt)
            self._walk_block(stmt.body, body_facts)
            self._scopes.pop()
            return _drop_facts(facts, assigned, _has_call(stmt.body))
        if isinstance(stmt, A.Match):
            st = self._walk_expr(stmt.expr, facts)
            assigned = set()
            called = False
            for pat, body in stmt.arms:
                scope = {}
                if pat.kind == "variant" and pat.binding:
                    pt = self._payload_type(st, pat.value)
                    scope[pat.binding] = pt
                    self._note_binding_type(pt, stmt)
                elif pat.kind == "struct":
                    fields = self.structs.get(st) or {}
                    for fname, fp in (pat.fields or []):
                        if fp.kind == "binding":
                            scope[fp.value] = fields.get(fname, "?")
                            self._note_binding_type(
                                scope[fp.value], stmt)
                self._scopes.append(scope)
                self._walk_block(body, list(facts))
                self._scopes.pop()
                assigned |= _assigned_vars(body)
                called = called or _has_call(body)
            return _drop_facts(facts, assigned, called)
        if isinstance(stmt, A.Spawn):
            self._join(2, "spawn operation", stmt)
            self._cap_leaf({"process"}, "spawn operation", stmt)
            arg_types = [self._walk_expr(arg, facts)
                         for arg in stmt.call.args]
            # The spawned function's IO happens because the
            # spawner asked for it: join its set (and record
            # the edge for witness chains). An extern or
            # unknown spawn target widens to all.
            callee = self.spec_funcs.get(stmt.call.name)
            if callee is not None and not getattr(
                    callee, "is_extern", False):
                key = self.alias.get(stmt.call.name,
                                     stmt.call.name)
                self._callees.add(key)
                if getattr(callee, "row_var", None):
                    self._cap_row_call(
                        key, callee, stmt.call, arg_types)
                else:
                    self._cap_call(key)
            else:
                self._cap_leaf(ALL_CAPABILITIES,
                               "spawn operation", stmt)
            return _drop_facts(facts, set(), True)
        if isinstance(stmt, A.Defer):
            self._walk_expr(stmt.call, facts)
            return facts
        if isinstance(stmt, A.Return):
            if stmt.expr is not None:
                self._walk_expr(stmt.expr, facts)
            if self._ensures is not None and not getattr(
                    stmt, "_contract_proved", False):
                self._join(2, "ensures check", stmt)
            return facts
        if isinstance(stmt, A.Let):
            t = self._walk_expr(stmt.expr, facts)
            bind_t = stmt.ann if stmt.ann is not None else t
            self._scopes[-1][stmt.name] = bind_t
            self._note_binding_type(bind_t, stmt)
            return _drop_facts(facts, {stmt.name},
                               _has_call(stmt.expr))
        if isinstance(stmt, A.Assign):
            self._walk_expr(stmt.expr, facts)
            return _drop_facts(facts, {stmt.name},
                               _has_call(stmt.expr))
        if isinstance(stmt, A.NestedFn):
            # Desugared to a lambda in checked code; a generic
            # template body may still carry one. Creating it
            # runs nothing (closure rule).
            return facts
        if isinstance(stmt, A.ComptimeIf):
            # Resolved in checked code; a generic template may
            # still carry one — walk both branches (widening).
            self._walk_block(stmt.then, facts)
            if stmt.els is not None:
                self._walk_block(stmt.els, facts)
            return facts
        if isinstance(stmt, A.Yield):
            self._walk_expr(stmt.expr, facts)
            return facts
        if isinstance(stmt, (A.Break, A.Continue)):
            return facts
        if isinstance(stmt, (A.FieldAssign, A.IndexAssign)):
            # Invariants v1: unproved container checks panic.
            self._walk_generic(stmt, facts)
            if isinstance(stmt, A.FieldAssign):
                chain = stmt.target
            else:
                chain = stmt.base.base
            prefixes = self._inv_prefixes(chain)
            if prefixes is not None:
                proved = getattr(stmt, "_inv_proved_depths", set())
                check = prefixes[:-1] \
                    if isinstance(stmt, A.FieldAssign) else prefixes
                for depth, ptype in check:
                    if ptype in self.inv_structs and \
                            depth not in proved:
                        self._join(2, "invariant check", stmt)
                        break
            return _drop_facts(facts, _assigned_vars(stmt),
                               _has_call(stmt))
        # ExprStmt / generic.
        self._walk_generic(stmt, facts)
        return _drop_facts(facts, _assigned_vars(stmt),
                           _has_call(stmt))

    def _payload_type(self, scrut_t, variant):
        base = scrut_t
        g = _generic_parts(scrut_t)
        if g is not None:
            base = g[0]
        pt = self.enum_payloads.get(base, {}).get(variant)
        return pt if pt is not None else "?"

    def _walk_generic(self, node, facts):
        if isinstance(node, (list, tuple)):
            for x in node:
                self._walk_generic(x, facts)
        elif hasattr(node, "__dict__"):
            if isinstance(node, (A.Call, A.MethodCall,
                                 A.IndirectCall, A.Index,
                                 A.BinOp, A.Lambda, A.Cast,
                                 A.UnaryOp, A.Try)):
                self._walk_expr(node, facts)
                return
            for v in vars(node).values():
                if isinstance(v, (list, tuple)) \
                        or hasattr(v, "__dict__"):
                    self._walk_generic(v, facts)

    # -- expressions (returns a type string) ---------------------

    def _join_operator(self, expr):
        # #109: a resolved struct operator joins the callee's
        # effect/capability summary, like a method call;
        # eq/cmp yield bool. None for a built-in operator.
        resolved = getattr(expr, "resolved", None)
        if not resolved:
            return None
        self._callees.add(resolved)
        self._cap_call(resolved)
        label = ("operator method 'neg'"
                 if isinstance(expr, A.UnaryOp)
                 else f"operator '{expr.op}' method")
        self._join(self.summaries.get(resolved, 2), label, expr)
        if isinstance(expr, A.BinOp) and expr.op in \
                ("==", "!=", "<", "<=", ">", ">="):
            return "bool"
        fn = self.funcs.get(resolved) if hasattr(self, "funcs") else None
        return fn.ret if fn is not None else "?"

    def _walk_operator(self, expr, facts):
        if isinstance(expr, A.UnaryOp):
            t = self._walk_expr(expr.expr, facts)
            joined = self._join_operator(expr)
            if joined is not None:
                return joined
            if expr.op == "!":
                return "bool"
            if expr.op == "~":
                return t
            if expr.op == "-":
                if (t != "float"
                        and (self._level < 2
                             or (self._witness is None and self._threshold < 2))
                        and not self._neg_safe(expr, t, facts)):
                    self._join(2, "arithmetic operation '-'", expr)
                return t
            return t
        if type(expr) is A.BinOp:
            lt = self._walk_expr(expr.left, facts)
            rt = self._walk_expr(expr.right, facts)
            joined = self._join_operator(expr)
            if joined is not None:
                return joined
            return self._binop(expr, lt, rt, facts)

    def _walk_var(self, expr):
        vt = self._lookup(expr.name)
        if vt is not None:
            return vt
        if expr.name in self.enum_variants:
            return self.enum_variants[expr.name]
        fn = self.funcs.get(expr.name)
        if fn is not None:
            # Bare function name as a value: its fn type
            # carries the declared capability row, so a
            # let-bound callback call joins that row.
            return fn_type_string(
                fn.params, fn.ret,
                needs=getattr(fn, "needs", None),
                fails=(list(fn.fails)
                       if getattr(fn, "fails", None)
                       is not None else ["*"]),
                caps=declared_cap_row(fn))
        return "?"

    def _walk_expr(self, expr, facts):
        if expr is None:
            return "?"
        t = type(expr)
        if t is A.IntLit:
            return "int"
        if t is A.Var:
            return self._walk_var(expr)
        if t is A.FloatLit:
            return "float"
        if t is A.StrLit:
            return "str"
        if t is A.BoolLit:
            return "bool"
        if t is A.NamedArg:
            return self._walk_expr(expr.expr, facts)
        if t is A.NamedExpr:
            vt = self._walk_expr(expr.expr, facts)
            self._scopes[-1][expr.name] = vt
            return vt
        if t is A.Lambda:
            return self._lambda(expr, facts)
        if t is A.ArrayLit:
            et = "?"
            for e in expr.elems:
                et = self._walk_expr(e, facts)
            return f"[{et}]" if expr.elems else "[?]"
        if t is A.TupleLit:
            ts = [self._walk_expr(e, facts) for e in expr.elems]
            return "(" + ", ".join(ts) + ")"
        if isinstance(expr, A.StructLit):
            for _fname, fexpr in expr.fields:
                self._walk_expr(fexpr, facts)
            if expr.name in self.inv_structs and not getattr(
                    expr, "_inv_proved", False):
                self._join(2, "invariant check", expr)
            # Name only, not the concrete instantiation: the
            # hosted walker tracks the same simple type.
            t = expr.name
            self._note_binding_type(t, expr)
            return t
        if isinstance(expr, A.FieldAccess):
            bt = self._walk_expr(expr.base, facts)
            return self._field_type(bt, expr.field)
        if isinstance(expr, A.TupleIndex):
            bt = self._walk_expr(expr.base, facts)
            elems = _tuple_elems(bt)
            if 0 <= expr.index < len(elems):
                return elems[expr.index]
            return "?"
        if isinstance(expr, A.Index):
            bt = self._walk_expr(expr.base, facts)
            self._walk_expr(expr.index, facts)
            if not getattr(expr, "_contract_proved", False) \
                    and not self._index_proved(expr, facts):
                self._join(2, "index operation", expr)
            return _elem_type(bt)
        if isinstance(expr, A.RangeLit):
            self._walk_expr(expr.start, facts)
            self._walk_expr(expr.end, facts)
            return "range"
        if isinstance(expr, A.Try):
            self._walk_expr(expr.expr, facts)
            return "?"
        if isinstance(expr, A.Cast):
            it = self._walk_expr(expr.expr, facts)
            if not self._cast_safe(expr, it, facts):
                self._join(2, "cast operation", expr)
            return expr.target
        if isinstance(expr, (A.UnaryOp, A.BinOp)):
            return self._walk_operator(expr, facts)
        if isinstance(expr, A.Call):
            return self._call(expr, facts)
        if isinstance(expr, A.MethodCall):
            return self._method_call(expr, facts)
        if isinstance(expr, A.IndirectCall):
            callee_t = self._walk_expr(expr.callee, facts)
            for a in expr.args:
                self._walk_expr(a, facts)
            self._join(2, "indirect call", expr)
            return self._indirect_caps(
                getattr(expr, "fn_type", None) or callee_t,
                "indirect call", expr)
        # Anything else: walk children generically.
        self._walk_generic(expr, facts)
        return "?"

    def _lambda(self, expr, facts):
        """Lambda value: creating it runs nothing, so the
        enclosing walk joins no level/caps. A declared
        `capabilities` clause is recorded for the
        post-fixpoint check, from a sub-walk of the body
        (captured locals keep their types; callees found
        become fixpoint dependencies of the enclosing
        entry, without joining their caps here)."""
        ft = getattr(expr, "fn_type", None) or fn_type_string(
            expr.params, expr.ret,
            needs=getattr(expr, "needs", None),
            fails=(list(expr.fails)
                   if getattr(expr, "fails", None)
                   is not None else ["*"]),
            caps=lambda_cap_row(expr))
        declared = getattr(expr, "capabilities", None)
        if not isinstance(declared, list):
            return ft
        saved = (self._level, self._caps, self._cap_events,
                 self._walk_lambda_caps, self._threshold,
                 self._witness, self._scopes, self._ensures)
        self._level = 0
        self._caps = set()
        self._cap_events = []
        self._walk_lambda_caps = []
        self._threshold = -1
        self._witness = None
        self._scopes = [dict(s) for s in self._scopes]
        self._scopes.append({n: t for n, t in expr.params})
        self._ensures = None
        for _pn, pt in expr.params:
            self._note_binding_type(pt, expr)
        self._walk_block(expr.body, [])
        inferred = frozenset(self._caps)
        events = self._cap_events
        nested = self._walk_lambda_caps
        (self._level, self._caps, self._cap_events,
         self._walk_lambda_caps, self._threshold,
         self._witness, self._scopes,
         self._ensures) = saved
        self._walk_lambda_caps.extend(nested)
        self._walk_lambda_caps.append(
            (expr.line, expr.col, frozenset(declared),
             inferred, events))
        return ft

    def _indirect_caps(self, ft, text, node):
        """Join an indirect call's capabilities: exactly
        the fn type's capability row when it declares one,
        else all six (plain/TOP row: unknown callee)."""
        if is_fn_type(ft) and fn_row_var(ft):
            self._cap_leaf({f"row:{fn_row_var(ft)}"},
                           text, node)
        else:
            caps = fn_cap_row(ft) if is_fn_type(ft) else None
            if caps is not None and "*" not in caps:
                self._cap_leaf(set(caps), text, node)
            else:
                self._cap_leaf(ALL_CAPABILITIES, text, node)
        parts = fn_parts(ft) if is_fn_type(ft) else None
        return parts[1] if parts else "?"

    def _inv_prefixes(self, node):
        """[(depth, type)] for a Var-rooted field chain using
        the effect walker's scopes; None when not Var-rooted."""
        chain = []
        cur = node
        while isinstance(cur, A.FieldAccess):
            chain.append(cur)
            cur = cur.base
        if not isinstance(cur, A.Var):
            return None
        chain.reverse()
        out = [(0, self._lookup(cur.name) or "")]
        for depth, fa in enumerate(chain, 1):
            out.append((depth, self._field_type(out[-1][1],
                                                fa.field)))
        return out

    def _field_type(self, bt, field):
        g = _generic_parts(bt)
        if g is not None and g[0] == "Result" and len(g[1]) == 2:
            if field == "ok":
                return "bool"
            if field == "value":
                return g[1][0]
            if field == "error":
                return g[1][1]
            return "?"
        if g is not None and g[0] == "Option" and len(g[1]) == 1:
            if field == "present":
                return "bool"
            if field == "value":
                return g[1][0]
            return "?"
        fields = self.structs.get(bt)
        if fields is not None and field in fields:
            return fields[field]
        if g is not None:
            fields = self.structs.get(g[0])
            if fields is not None and field in fields:
                return fields[field]
        return "?"

    def _cast_safe(self, expr, inner_t, facts):
        target = expr.target
        if target == "float" or target == inner_t:
            return True
        if "|" in target:
            return True
        inner_range = FIXED_RANGES.get(inner_t)
        if inner_t == "int":
            inner_range = INT_RANGE
        target_range = FIXED_RANGES.get(target)
        if target == "int":
            target_range = INT_RANGE
        if inner_range is not None and target_range is not None:
            if inner_range[0] >= target_range[0] \
                    and inner_range[1] <= target_range[1]:
                return True
            lo, hi = self._interval(expr.expr, facts)
            return (lo is not None and hi is not None
                    and lo >= target_range[0]
                    and hi <= target_range[1])
        # Newtype / bool / other scalar crossings carry no
        # checked conversion in codegen.
        return not (inner_t == "float" and target_range is not None)

    def _neg_safe(self, expr, t, facts):
        if t != "int":
            return False
        lo, _hi = self._interval(expr.expr, facts)
        return lo is not None and lo > INT_MIN

    def _binop(self, expr, lt, rt, facts):
        op = expr.op
        if op in ("==", "!=", "<", "<=", ">", ">=",
                  "&&", "||"):
            return "bool"
        if op in ("&", "|", "^"):
            return lt if lt != "?" else rt
        if op in ("<<", ">>"):
            if lt in FIXED_RANGES or rt in FIXED_RANGES:
                self._join(2, f"arithmetic operation '{op}'", expr)
            return lt
        # + - * / %
        if op == "+" and (lt == "str" or rt == "str"):
            return "str"
        if lt == "float" or rt == "float":
            return "float"
        if lt != "int" or rt != "int":
            self._join(2, f"arithmetic operation '{op}'", expr)
            return lt if lt != "?" else rt
        if (self._level < 2 or (self._witness is None and self._threshold < 2)) \
                and not self._arith_safe(expr, facts):
            self._join(2, f"arithmetic operation '{op}'", expr)
        return "int"

    def _is_lit(self, expr, value):
        return isinstance(expr, A.IntLit) and expr.value == value

    def _arith_safe(self, expr, facts):
        op, left, right = expr.op, expr.left, expr.right
        if op in ("/", "%"):
            if getattr(expr, "_contract_proved", False):
                return True
            return self._div_safe(left, right, facts)
        # Syntactic identities need no facts.
        if op == "+" and (self._is_lit(left, 0)
                          or self._is_lit(right, 0)):
            return True
        if op == "-" and self._is_lit(right, 0):
            return True
        if op == "*" and (self._is_lit(left, 0)
                          or self._is_lit(right, 0)
                          or self._is_lit(left, 1)
                          or self._is_lit(right, 1)):
            return True
        lo1, hi1 = self._interval(left, facts)
        lo2, hi2 = self._interval(right, facts)
        if None in (lo1, hi1, lo2, hi2):
            return False
        if op == "+":
            lo_ok = lo1 >= 0 or lo2 >= 0 or lo1 >= INT_MIN - lo2
            hi_ok = hi1 <= 0 or hi2 <= 0 or hi1 <= INT_MAX - hi2
            return lo_ok and hi_ok
        if op == "-":
            lo_ok = hi2 <= 0 or lo1 >= 0 or lo1 >= INT_MIN + hi2
            hi_ok = lo2 >= 0 or hi1 <= 0 or hi1 <= INT_MAX + lo2
            return lo_ok and hi_ok
        if op == "*":
            return all(abs(v) <= MUL_PROOF_CAP
                       for v in (lo1, hi1, lo2, hi2))
        return False

    def _div_safe(self, left, right, facts):
        zero = A.IntLit(0, right.line, right.col)
        neg_one = A.UnaryOp("-", A.IntLit(1, right.line, right.col),
                            right.line, right.col)
        prover = self._prover(facts)
        if not prover.prove(A.BinOp("!=", right, zero,
                                    right.line, right.col)):
            return False
        if prover.prove(A.BinOp("!=", right, neg_one,
                                right.line, right.col)):
            return True
        lo, _hi = self._interval(left, facts)
        return lo is not None and lo > INT_MIN

    def _index_proved(self, expr, facts):
        """Bounds proved by the facts in scope (a snapshot
        index old(xs[i]) under requires i < len(xs) is the
        motivating case; body indexes are usually marked by
        the contract analysis already)."""
        if not facts:
            return False
        prover = self._prover(facts)
        zero = A.IntLit(0, expr.line, expr.col)
        length = A.Call("len", [expr.base], expr.line, expr.col)
        return (prover.prove(A.BinOp(">=", expr.index, zero,
                                     expr.line, expr.col))
                and prover.prove(A.BinOp("<", expr.index, length,
                                         expr.line, expr.col)))

    def _spawn_task_call(self, expr, facts):
        for a in expr.args[1:]:
            self._walk_expr(a, facts)
        self._join(2, "call to 'spawn_task'", expr)
        self._cap_leaf({"process"}, "spawn_task", expr)
        callee = expr.args[0].name if expr.args and \
            isinstance(expr.args[0], A.Var) else ""
        if callee in self.spec_funcs:
            key = self.alias.get(callee, callee)
            self._callees.add(key)
            self._cap_call(key)
            self._join(self.summaries.get(key, 2),
                       f"call to '{key}'", expr)
        return "?"

    def _assert_call(self, expr, facts):
        if expr.args:
            self._walk_expr(expr.args[0], facts)
        for a in expr.args[1:]:
            self._walk_expr(a, facts)
        cond = expr.args[0] if expr.args else None
        proved = cond is not None and (
            (isinstance(cond, A.BoolLit) and cond.value)
            or self._prove(cond, facts))
        if not proved:
            self._join(2, "assert operation", expr)
        return "void"

    def _try_call(self, expr, facts):
        for a in expr.args[1:]:
            self._walk_expr(a, facts)
        self._join(2, "call to 'try_call'", expr)
        # A bare named callee with a declared ceiling
        # bounds the call; undeclared widens to all.
        caps = ["*"]
        if expr.args and isinstance(expr.args[0], A.Var):
            callee = self.spec_funcs.get(expr.args[0].name)
            if callee is not None and not getattr(
                    callee, "is_extern", False):
                caps = declared_cap_row(callee)
        if "*" in caps:
            self._cap_leaf(ALL_CAPABILITIES,
                           "try_call", expr)
        else:
            self._cap_leaf(set(caps), "try_call", expr)
        return "?"

    def _call(self, expr, facts):
        name = expr.name
        if name == "old" and len(expr.args) == 1:
            return self._walk_expr(expr.args[0], facts)
        if name in self.enum_variants:
            for a in expr.args:
                self._walk_expr(a, facts)
            return self.enum_variants[name]
        if name == "spawn_task":
            return self._spawn_task_call(expr, facts)
        if name == "try_call":
            return self._try_call(expr, facts)
        if name == "assert":
            return self._assert_call(expr, facts)
        if name == "abs":
            for a in expr.args:
                self._walk_expr(a, facts)
            lo = None
            if expr.args:
                lo, _hi = self._interval(expr.args[0], facts)
            if lo is None or lo <= INT_MIN:
                self._join(2, "call to 'abs'", expr)
            return "int"
        if name == "move" and expr.args:
            return self._walk_expr(expr.args[0], facts)
        # User function (template, method spec, generic spec,
        # or extern). A same-named function wins over a local,
        # as in check_call.
        callee = self.spec_funcs.get(name)
        if callee is not None:
            arg_types = [self._walk_expr(a, facts)
                         for a in expr.args]
            key = self.alias.get(name, name)
            if getattr(callee, "is_extern", False):
                self._join(2, f"call to '{name}'", expr)
                self._cap_leaf(ALL_CAPABILITIES, name, expr)
            else:
                self._callees.add(key)
                if getattr(callee, "row_var", None):
                    self._cap_row_call(
                        key, callee, expr, arg_types)
                else:
                    self._cap_call(key)
                self._join(self.summaries.get(key, 2),
                           f"call to '{key}'", expr)
                if getattr(callee, "requires", None) is not None \
                        and not getattr(expr, "_contract_proved",
                                        False):
                    self._join(2, f"unproved requires of '{key}'",
                               expr)
            # Template return type for generic calls (the
            # hosted walker tracks the same unsubstituted type).
            template = self.funcs.get(key)
            return template.ret if template is not None else callee.ret
        if name in BUILTIN_LEVEL:
            for a in expr.args:
                self._walk_expr(a, facts)
            self._join(BUILTIN_LEVEL[name], f"call to '{name}'",
                       expr)
            cap = BUILTIN_CAPABILITY.get(name)
            if cap is not None:
                self._cap_leaf({cap}, name, expr)
            return BUILTIN_RET.get(name, "void")
        # Indirect call through a fn-typed variable, or an
        # unknown callee: the callee's level is unknown in v1.
        for a in expr.args:
            self._walk_expr(a, facts)
        local_t = self._lookup(name)
        if local_t is not None:
            self._join(2, "indirect call", expr)
            return self._indirect_caps(
                getattr(expr, "fn_type", None) or local_t,
                "indirect call", expr)
        self._join(2, f"call to '{name}'", expr)
        self._cap_leaf(ALL_CAPABILITIES,
                       f"call to '{name}'", expr)
        return "?"

    def _method_call(self, expr, facts):
        bt = self._walk_expr(expr.base, facts)
        for a in expr.args:
            self._walk_expr(a, facts)
        # Direct fn-field call: an indirect call through
        # the field's stamped fn type (level 2, exactly
        # its capability row; plain/TOP widens to all six).
        ft = getattr(expr, "fn_type", None)
        if ft:
            self._join(2, "indirect call", expr)
            return self._indirect_caps(ft, "indirect call",
                                       expr)
        if bt == "range":
            if expr.method in ("len", "sum"):
                self._join(2, f"method call '{expr.method}'", expr)
            return "bool" if expr.method == "contains" else "int"
        # Top-500 #108: resolved extension/real callee.
        resolved = getattr(expr, "resolved", None)
        if resolved:
            self._callees.add(resolved)
            self._cap_call(resolved)
            self._join(self.summaries.get(resolved, 2),
                       f"method call '{expr.method}'", expr)
            fn = self.funcs.get(resolved) if hasattr(self, "funcs") else None
            return fn.ret if fn is not None else "?"
        methods = self.method_types.get(bt)
        if methods is not None and expr.method in methods:
            # #109: entries are [params, ret, mangled, node].
            entry = methods[expr.method][0]
            key = entry[2] or f"{bt}__{expr.method}"
            self._callees.add(key)
            self._cap_call(key)
            self._join(self.summaries.get(key, 2),
                       f"method call '{expr.method}'", expr)
            return entry[1]
        self._join(2, f"method call '{expr.method}'", expr)
        self._cap_leaf(ALL_CAPABILITIES,
                       f"method call '{expr.method}'", expr)
        return "?"
