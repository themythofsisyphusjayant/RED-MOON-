"""Structured compiler errors with stable codes and JSON serialization."""

import re

_ERROR_CODE_RULES = (
    ("E101", ("unexpected character", "unterminated string", "unterminated comment", "invalid number")),
    ("E102", ("expected ", "unexpected token", "unterminated ", "syntax error")),
    ("E201", ("undefined variable", "unknown variable", "not defined in this scope")),
    ("E202", ("undefined function", "has no method", "undefined trait")),
    ("E203", ("duplicate function", "duplicate ", "already defined")),
    ("E204", ("unknown type", "contains void")),
    ("E301", ("must be ", "declared ", "return type", "returns void", "mismatch", "cannot assign", "cannot shadow")),
    ("E302", ("takes ", "argument", "arity")),
    ("E303", ("cannot mutate", "immutable", "not mutable")),
    ("E401", ("use of moved value", "cannot move", "cannot pin", "pinned")),
    ("E402", ("readonly", "fixed", "sized array")),
    ("E501", ("requires", "ensures", "invariant", "contract", "old()")),
    ("E502", ("effect", "assurance")),
    ("E503", ("capabilit",)),
    ("E601", ("not exhaustive", "wildcard")),
    ("E801", ("compile-time evaluation",)),
    ("E701", ("freestanding", "big32:", "wasm:", "cuda:")),
    ("E901", ("internal error",)),
)

_HINT_RE = re.compile(r"(Did you mean [^?]+\?|use '[^']+'[^)]*\))")


def classify_error_code(message):
    """Map a ForgeError message to a stable E-code for machine consumers."""
    low = (message or "").lower()
    for code, needles in _ERROR_CODE_RULES:
        if any(n in low for n in needles):
            return code
    return "E000"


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
        self.hint = hint if hint is not None else extract_hint(message)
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
