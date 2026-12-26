"""Refinement types (`qasida check --refinements`, Blood steal).

Blood: `type Month = u8 where self >= 1 && self <= 12` — a bad
literal is rejected at compile time, `.check()` validates at
runtime. Honest limit: Blood's requires/ensures are runtime
traps, not SMT proofs, and this Qasida slice is tooling-level,
not yet in the typechecker: it scans a .fg file for refinement
declarations and literal bindings annotated with them, and flags
literals that violate the predicate. Runtime validation is
`refine_check(lo, hi, v)` in stdlib/refine.fg.

Declaration (in a comment or bare line, either is scanned):
  type Month = int where self >= 1 && self <= 12
Checked bindings:
  let m: Month = 13;      -> flagged
  let mut m: Month = 6;   -> ok
Non-literal initializers are not flagged (runtime .check's job).
"""

import re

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
