"""Capability diff (S1): review artifact for authority growth.

`qasida check --capability-diff <old.fg> <new.fg>` checks both
programs, then compares each function's effective authority:
its declared/file-default capability ceiling where one governs
(the approved manifest), otherwise its inferred capability set.
A patch is flagged (exit 1) when authority grows:

- an existing function gains a capability (inferred or ceiling),
- a new function appears carrying a non-empty capability set,
- a ceiling widens even if the new capability is unused yet.

Narrowing, removing functions, and pure new functions never
flag. This is the cheapest strong control a principal has over
agent-written code: review the authority delta, not every line.
"""
from .checker import Checker, make_target
from .compiler import load_program
from .effects import CAPABILITIES, format_cap_set


def _authority(path):
    program = load_program(path)
    checker = Checker(program, target=make_target("native"))
    checker.check(require_main=False)
    ceilings = {}
    for fn in program.funcs:
        declared = getattr(fn, "capabilities", None)
        if declared == "partial":
            ceilings[fn.name] = None
        elif declared is not None:
            ceilings[fn.name] = set(declared)
        elif getattr(fn, "file_capabilities", None) is not None:
            ceilings[fn.name] = set(fn.file_capabilities)
        else:
            ceilings.setdefault(fn.name, None)
    authority = {}
    for name, inferred in checker.capability_sets.items():
        ceiling = ceilings.get(name)
        authority[name] = ceiling if ceiling is not None \
            else set(inferred)
    return authority


def capability_diff(old_path, new_path):
    """Return (flagged, lines). flagged=True iff authority grew."""
    old = _authority(old_path)
    new = _authority(new_path)
    lines = []
    for name in sorted(new):
        gained = [c for c in CAPABILITIES
                  if c in new[name] and c not in old.get(name, ())]
        if not gained:
            continue
        if name in old:
            lines.append(
                f"capability-diff: fn {name} gains "
                f"{format_cap_set(gained)} "
                f"({format_cap_set(old[name])} -> "
                f"{format_cap_set(new[name])})")
        else:
            lines.append(
                f"capability-diff: new fn {name} carries "
                f"{format_cap_set(new[name])}")
    if lines:
        lines.append(
            "capability-diff: authority grew; "
            "human approval required")
        return True, lines
    return False, ["capability-diff: no authority growth"]
