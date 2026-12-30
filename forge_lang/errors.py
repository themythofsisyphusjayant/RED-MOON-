"""Structured compiler errors with stable codes and JSON serialization."""

import re

_ERROR_CODE_RULES = (
    # Before the arity rule: a default argument violating its
    # requires clause is a contract error, not an arity error.
    ("E501", ("default argument violates",)),
    ("E101", ("unexpected character", "unterminated string", "unterminated comment", "invalid number")),
    ("E102", ("expected ", "unexpected token", "unterminated ", "syntax error")),
    ("E201", ("undefined variable", "unknown variable", "not defined in this scope")),
    ("E202", ("undefined function", "has no method", "undefined trait")),
    ("E203", ("duplicate function", "duplicate ", "already defined")),
    ("E204", ("unknown type", "contains void")),
    ("E303", ("cannot mutate", "immutable", "not mutable")),
    ("E402", ("readonly", "fixed", "sized array")),
    ("E301", ("must be ", "declared ", "return type", "returns void", "mismatch", "cannot assign", "cannot shadow")),
    ("E302", ("takes ", "argument", "arity")),
    ("E401", ("use of moved value", "cannot move", "cannot pin", "pinned")),
    ("E501", ("requires", "ensures", "invariant", "contract", "old()")),
    ("E502", ("effect", "assurance")),
    ("E503", ("capabilit",)),
    ("E601", ("not exhaustive", "wildcard")),
    ("E801", ("compile-time evaluation",)),
    ("E701", ("freestanding", "big32:", "wasm:", "cuda:")),
    ("E901", ("internal error",)),
)

_HINT_RE = re.compile(
    r"(Did you mean [^?]+\?|use '[^']+'[^)]*\)"
    r"|declare it with 'let mut'|declare the parameter mut[^)]*"
    r"|declare it in a nested block or use a new name)")


def classify_error_code(message):
    """Map a ForgeError message to a stable E-code for machine consumers."""
    low = (message or "").lower()
    for code, needles in _ERROR_CODE_RULES:
        if any(n in low for n in needles):
            return code
    return "E000"


# Per-code default hint: every code the compiler can emit gets a
# concrete next step even when the raise site sets no hint= (only
# W001/W002 did). An explicit hint= at the site, or a fix phrase
# embedded in the message (extract_hint), wins over this table.
DEFAULT_HINTS = {
    "E000": "read the message at the reported line; if it looks like a compiler bug, minimise the program and report it",
    "E001": "check the file path exists and is readable, then re-run",
    "E101": "fix the malformed character, string, comment, or number at the reported position",
    "E102": "compare the line with the grammar; check for a missing ';', ')' or '}' before this point",
    "E201": "check the spelling, declare the variable with 'let' before this use, or add the missing import",
    "E202": "check the spelling and imports; define the function/trait before calling it",
    "E203": "rename or remove one of the duplicate definitions",
    "E204": "declare the struct/enum/type alias first, or fix the type name spelling",
    "E301": "convert the value to the expected type, or change the declared type to match",
    "E302": "pass exactly the declared number of arguments, in order (see the signature in the message)",
    "E303": "declare it with 'let mut' if it must change, or copy it to a new mutable local",
    "E401": "clone the value before the move, or use the new owner instead",
    "E402": "declare the parameter 'mut' (fn f(mut xs: [int])) to write through it, or copy it into a mutable local first",
    "E501": "fix the caller to satisfy the contract, or correct the requires/ensures/invariant clause",
    "E502": "declare the missing effect/assurance on the function, or remove the effectful call / relax the assurance level",
    "E503": "grant the capability explicitly at the call site, or drop the operation needing it",
    "E601": "add the missing match arms, or a wildcard '_' arm",
    "E701": "gate this construct per-target, or use a portable alternative available on this target",
    "E801": "make the compile-time expression valid (no division by zero, overflow, or out-of-range constant index)",
    "E901": "minimise the program and report it as a compiler bug",
    "W001": "rename it with a leading '_' or use the value",
    "W002": "call it, export it, or remove it",
    "W003": "remove the unused import, or use one of its symbols",
    "W004": "check the discarded Result/bool, or bind it with 'let _ =' if ignoring it is intentional",
    "W005": "rename one of the shadowing bindings",
    "W006": "drop 'mut' if the binding is never written, or write to it",
}


def default_hint(code):
    """Concrete fallback hint for an error code, or None."""
    return DEFAULT_HINTS.get(code)


def extract_hint(message):
    """Extract an actionable hint substring from a diagnostic message, if present."""
    m = _HINT_RE.search(message or "")
    return m.group(1) if m else None


class ForgeError(Exception):
    def __init__(self, message, line=0, col=0, *, code=None,
                 end_line=None, end_col=None, hint=None, suggested_edits=None,
                 severity="error"):
        self.message = message
        self.line = line
        self.col = col
        self.code = code or classify_error_code(message)
        self.end_line = end_line if end_line is not None else line
        self.end_col = end_col if end_col is not None else col
        self.hint = (hint if hint is not None
                     else extract_hint(message) or default_hint(self.code))
        self.suggested_edits = list(suggested_edits) if suggested_edits else []
        # Top-500 #346: "error" (default) or "warning". Warnings
        # are reported but do not fail a check unless -Werror.
        self.severity = severity
        super().__init__(f"{line}:{col}: {message}" if line else message)

    def to_dict(self, file=None):
        """Return a deterministic JSON-serializable diagnostic dictionary."""
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "file": file or "",
            "line": self.line,
            "col": self.col,
            "end_line": self.end_line,
            "end_col": self.end_col,
            "hint": self.hint,
            "suggested_edits": self.suggested_edits,
        }
