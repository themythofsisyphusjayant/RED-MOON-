"""Assurance levels: checked / contracted / proved.

A declared claim about how much evidence stands behind a
function's promises, checked against the two analyses that
already compute that evidence: the contract analysis
(proved vs runtime sites per clause) and effect inference
(inferred level plus governing source). Runs after both,
on every check; erased at runtime, no codegen change.

  checked     type-checks; safe-mode runtime checks only.
              Every compiling function qualifies; no
              contract, effect, panic or termination
              promise is made or required.
  contracted  carries a requires and/or ensures clause,
              runtime-checked in safe mode wherever the
              tiny prover does not discharge it. Runtime
              residue is allowed.
  proved      contracted, plus a governing effect promise
              of total or never_panics (own clause or file
              effect default, already verified by effect
              inference), plus zero runtime residue for the
              declared clauses at counted sites (each clause
              present has at least one counted site — no
              vacuous proof), plus no uncounted call shape
              (spawn / try_call / bare fn-value reference)
              reaching it in this program.

`proved` is program-relative: it claims that in THIS
program every counted contract site is discharged at
compile time and no semantic panic is reachable under the
precondition (ambient OOM/stack failure excluded, as for
effect levels). It does not claim the clause is the right
property, anything about callers outside the program (a
future caller breaking requires still meets the runtime
entry check), invariant residue, or fast-mode behaviour
(checks stripped, promises trusted). A struct invariant
alone does not make a function contracted in v1.

Declarations follow the contracts/effects v1 scope:
top-level functions only (generics judged once, on the
template), a file directive `assurance <level>;` stamped
onto the file's own functions at parse time, and
`assurance partial` as the per-function opt-out. Methods,
externs and generated generator functions are exempt and
dump as undeclared. Declaring a weaker level than the
evidence supports is allowed; declaring a stronger one is
a checker error naming the first witness, in pinned order:
clause presence, requires residue, ensures residue,
effect promise, uncounted call shape.

The hosted checker mirrors this file
(examples/selfhost_check.fg, assurance_* functions); the
two must agree byte-for-byte on dump output and on
declared-vs-evidence error messages.
"""

from . import ast_nodes as A
from .effects import LEVEL_NAMES
from .errors import ForgeError

LEVELS = {"checked": 0, "contracted": 1, "proved": 2}


class AssuranceAnalysis:
    """Declared assurance levels checked against contract
    site counts and effect summaries; --dump-assurance
    lines carry the evidence counts from those analyses."""

    def __init__(self, program, contracts, effects):
        self.program = program
        self.contracts = contracts
        self.effects = effects
        # Dump/check order is the effect analysis order:
        # functions, then methods, externs included,
        # generic templates once.
        self.entries = effects.entries

    def _governing(self, fn):
        """(source, level-or-None): where the assurance
        promise governing this function came from, in the
        file-effects vocabulary. `assurance partial` is an
        explicit opt-out (claims the checked floor); no
        clause and no stamp (or an exempt shape: method,
        extern, generated generator fn) is undeclared."""
        declared = getattr(fn, "assurance", None)
        if declared == "partial":
            return "opt-out", None
        if declared is not None:
            return "declared", declared
        file_default = getattr(fn, "file_assurance", None)
        if file_default is not None:
            return "file-default", file_default
        return "inferred", None

    def run(self):
        for key, fn in self.entries:
            source, level = self._governing(fn)
            if level is None or level == "checked":
                continue
            tail = self._shortfall(key, fn, level)
            if tail is not None:
                if source == "file-default":
                    head = (f"function '{key}' falls under the "
                            f"file assurance default {level}")
                else:
                    head = (f"function '{key}' declares "
                            f"assurance {level}")
                raise ForgeError(f"{head} but {tail}",
                                 fn.line, fn.col)
        return self

    def _shortfall(self, key, fn, level):
        """None when the evidence meets the level, else the
        witness tail (after "but ") for the first shortfall
        in pinned order."""
        has_req = getattr(fn, "requires", None) is not None
        has_ens = getattr(fn, "ensures", None) is not None
        if not has_req and not has_ens:
            return ("has no requires/ensures clause "
                    "(witness: no contract clause)")
        if level == "contracted":
            return None
        rp, rr, ep, er = self.contracts.counts.get(
            key, [0, 0, 0, 0])
        if has_req and rr > 0:
            sites = ("1 requires call site is"
                     if rr == 1 else
                     f"{rr} requires call sites are")
            # Counterexamples v1: first residue site's values.
            suffix = self.contracts.residue.get(
                key, {}).get("requires", "")
            return (f"{sites} runtime-checked (witness: "
                    f"requires PROVED at {rp} call sites, "
                    f"RUNTIME at {rr}){suffix}")
        if has_req and rp + rr == 0:
            return ("its requires has no counted call site "
                    "in this program (witness: requires "
                    "PROVED at 0 call sites, RUNTIME at 0)")
        if has_ens and er > 0:
            sites = ("1 ensures return site is"
                     if er == 1 else
                     f"{er} ensures return sites are")
            suffix = self.contracts.residue.get(
                key, {}).get("ensures", "")
            return (f"{sites} runtime-checked (witness: "
                    f"ensures PROVED at {ep} return sites, "
                    f"RUNTIME at {er}){suffix}")
        if has_ens and ep + er == 0:
            return ("its ensures has no counted return site "
                    "in this program (witness: ensures "
                    "PROVED at 0 return sites, RUNTIME at 0)")
        # proved: governing effect promise (after residue,
        # so an unproved ensures is named as residue rather
        # than masked by the effect shortfall it causes).
        _esrc, elevel = self.effects._governing(fn)
        if elevel is None:
            if getattr(fn, "effect", None) == "partial":
                return ("opts out of its file effect default "
                        "(witness: effect partial)")
            return ("has no governing effect promise "
                    "(witness: no effect clause or file "
                    "effect default)")
        if elevel == "unconfined":
            return ("its governing effect promise is "
                    "unconfined (witness: effect unconfined)")
        uncounted = self._uncounted(key)
        if uncounted is not None:
            shape, container = uncounted
            return (f"it is reached by an uncounted call "
                    f"site (witness: {shape} in '{container}')")
        return None

    def _uncounted(self, target):
        """First uncounted call shape reaching `target`, in
        pinned shape order (spawn, try_call, fn-value
        reference), scanning entry bodies in dump order.
        These sites runtime-check but are absent from the
        contract counts, so a proved claim cannot stand
        while one exists. A bare reference to the name
        counts even if a local shadows it (conservative;
        both compilers scan the same way)."""
        for shape in ("spawn call", "try_call call",
                      "fn-value reference"):
            for key, fn in self.entries:
                if fn.body is not None and self._reaches(
                        fn.body, target, shape):
                    return shape, key
        return None

    def _reaches(self, node, target, shape):
        if isinstance(node, (list, tuple)):
            return any(self._reaches(x, target, shape)
                       for x in node)
        if not hasattr(node, "__dict__"):
            return False
        if shape == "spawn call" and isinstance(node, A.Spawn):
            call = node.call
            if isinstance(call, A.Call) and call.name == target:
                return True
        if shape == "try_call call" and isinstance(node, A.Call) \
                and node.name == "try_call" and node.args \
                and isinstance(node.args[0], A.Var) \
                and node.args[0].name == target:
            return True
        if shape == "fn-value reference" \
                and isinstance(node, A.Var) \
                and node.name == target:
            return True
        return any(self._reaches(v, target, shape)
                   for v in vars(node).values()
                   if isinstance(v, (list, tuple))
                   or hasattr(v, "__dict__"))

    def dump_lines(self):
        lines = []
        for key, fn in self.entries:
            source, level = self._governing(fn)
            shown = level if level is not None else (
                "checked" if source == "opt-out"
                else "undeclared")
            rp, rr, ep, er = self.contracts.counts.get(
                key, [0, 0, 0, 0])
            parts = []
            if getattr(fn, "requires", None) is not None:
                parts.append(f"requires PROVED {rp} "
                             f"RUNTIME {rr}")
            if getattr(fn, "ensures", None) is not None:
                parts.append(f"ensures PROVED {ep} "
                             f"RUNTIME {er}")
            if not parts:
                parts.append("no contract clause")
            esrc, _elevel = self.effects._governing(fn)
            inferred = LEVEL_NAMES[self.effects.summaries[key]]
            parts.append(f"effect {inferred} ({esrc})")
            lines.append(f"fn {key}: {shown} ({source}) "
                         + ", ".join(parts))
        return lines
