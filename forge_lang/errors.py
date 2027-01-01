"""Structured compiler errors with stable codes and JSON serialization."""

import re

_ERROR_CODE_RULES = (
    # Before the arity rule: a default argument violating its
    # requires clause is a contract error, not an arity error.
    ("E501", ("default argument violates",)),
    # Specific families before the generic rules below: an
    # exclusivity error mentions "arguments" (not arity, E302),
    # a duplicate derive/service is not a duplicate definition
    # (E203), and fails/needs/derive/field errors used to fall
    # through to the unclassified E000 generic hint.
    ("E403", ("parameter is exclusive",)),
    ("E504", ("fails clause",)),
    ("E505", ("needs service", "needs clause",
              "unknown service", "duplicate service")),
    ("E506", ("unknown derive", "duplicate derive", "@derive",
              "unknown attribute")),
    ("E507", ("refinement",)),
    ("E205", ("has no field", "missing field",
              "cannot access a field")),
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
    "E205": "check the field name against the struct declaration, or add the field to the struct",
    "E301": "convert the value to the expected type, or change the declared type to match",
    "E302": "pass exactly the declared number of arguments, in order (see the signature in the message)",
    "E303": "declare it with 'let mut' if it must change, or copy it to a new mutable local",
    "E401": "clone the value before the move, or use the new owner instead",
    "E402": "declare the parameter 'mut' (fn f(mut xs: [int])) to write through it, or copy it into a mutable local first",
    "E403": "a mut parameter is exclusive: pass a copy for one of the overlapping arguments, or use separate variables",
    "E501": "fix the caller to satisfy the contract, or correct the requires/ensures/invariant clause",
    "E502": "declare the missing effect/assurance on the function, or remove the effectful call / relax the assurance level",
    "E503": "grant the capability explicitly at the call site, or drop the operation needing it",
    "E504": "declare every inferred error variant in the fails { ... } clause, or handle the error before returning",
    "E505": "declare needs { ... } on the caller, or wrap the call in provide { ... } { ... }",
    "E506": "use @derive(Json, Eq, Debug, Cli) on a struct, with each name spelled as supported",
    "E507": "use a value satisfying the refinement predicate, or widen the predicate if the value should be valid",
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


def _refinement_hint(msg):
    """E507 hint naming value/type/predicate, or None."""
    m = re.search(r"refinement violation: value (-?\d+) "
                  r"does not satisfy (\S+) \(where (.+)\)$",
                  msg)
    if m:
        return (f"change {m.group(1)} to a value "
                f"satisfying {m.group(2)} (where "
                f"{m.group(3)}), or widen the refinement "
                f"predicate on {m.group(2)} if "
                f"{m.group(1)} should be valid")
    m = re.search(r"refinement type '([^']+)' must "
                  r"target int in v1 \(got '([^']+)'\)",
                  msg)
    if m:
        return (f"declare '{m.group(1)}' over int "
                f"(type {m.group(1)} = int where self ...), "
                f"or drop the refinement; v1 refinements "
                f"do not target {m.group(2)}")
    if "refinement predicate" in msg:
        return ("write the predicate as a conjunction of "
                "'self OP int-literal' comparisons, e.g. "
                "where self >= 1 && self <= 12")
    return None


def specific_hint(message, code):
    """Hint naming the exact fix for the newer diagnostic
    families (E205/E403/E504/E505/E506/E507), parsed from the
    message, or None to fall back to the per-code default.
    The message already names the variant/service/field; the
    hint turns that into the next edit instead of a generic
    'read the message'."""
    msg = message or ""
    if code == "E403":
        m = re.search(r"both arguments come from '([^']+)'", msg)
        root = f" of '{m.group(1)}'" if m else ""
        return (f"pass a copy{root} for one of the overlapping "
                f"arguments (copy_arr(...) for an array, with "
                f"import \"copy.fg\"), or use separate variables; "
                f"a mut parameter may not alias another argument")
    if code == "E504":
        m = re.search(r"fails clause on '([^']+)' does not "
                      r"declare '([^']+)'", msg)
        if m:
            return (f"add '{m.group(2)}' to the fails {{ ... }} "
                    f"clause on '{m.group(1)}', or handle that "
                    f"error before returning")
        m = re.search(r"fails clause on '([^']+)' names "
                      r"'([^']+)', which is not a variant of (\S+)",
                      msg)
        if m:
            return (f"fix the spelling of '{m.group(2)}' or "
                    f"remove it from the fails clause on "
                    f"'{m.group(1)}'; it is not a variant of "
                    f"{m.group(3)}")
        if "needs a Result" in msg:
            return ("change the return type to Result<T, E> with "
                    "E an enum, or drop the fails clause")
    if code == "E505":
        m = re.search(r"needs service '([^']+)': declare needs "
                      r"\{ [^}]+ \} on '([^']+)'", msg)
        if m:
            return (f"declare needs {{ {m.group(1)} }} on "
                    f"'{m.group(2)}' to propagate the service, or "
                    f"wrap the call in provide "
                    f"{{ {m.group(1)}: ... }} {{ ... }} to supply "
                    f"it here")
        if "unknown service" in msg:
            return ("use one of the supported services in the "
                    "needs clause: fs, clock, stdio, env")
        if "duplicate service" in msg:
            return "remove the duplicate service from the needs clause"
        if "needs clause" in msg:
            return ("write the clause as needs { fs, clock, "
                    "stdio, env } with at least one service")
    if code == "E506":
        m = re.search(r"unknown derive '([^']+)'", msg)
        if m:
            return (f"replace '{m.group(1)}' with one of the "
                    f"supported derives: Json, Eq, Debug, Cli "
                    f"(check the spelling)")
        m = re.search(r"duplicate derive '([^']+)'", msg)
        if m:
            return (f"remove the duplicate '{m.group(1)}' from "
                    f"the @derive(...) list")
        m = re.search(r"unknown attribute '@([^']+)'", msg)
        if m:
            return (f"only @derive(...) is supported; replace "
                    f"'@{m.group(1)}' with @derive(...) or remove "
                    f"the attribute")
        return ("write @derive(Json, Eq, Debug, Cli) directly "
                "above a non-generic struct declaration")
    if code == "E507":
        return _refinement_hint(msg)
    if code == "E205":
        m = re.search(r"struct '([^']+)' has no field "
                      r"'([^']+)'", msg)
        if m:
            return (f"check the spelling of '{m.group(2)}' "
                    f"against the fields declared on struct "
                    f"'{m.group(1)}', or add that field to the "
                    f"struct")
        m = re.search(r"missing field\(s\): (.+)$", msg)
        if m:
            return (f"add the missing field(s) {m.group(1)} to "
                    f"the struct literal, with a value of the "
                    f"declared type")
        if "cannot access a field" in msg:
            return ("field access needs a struct value; check "
                    "the type of the value before the '.'")
    return None


class ForgeError(Exception):
    def __init__(self, message, line=0, col=0, *, code=None,
                 end_line=None, end_col=None, hint=None, suggested_edits=None,
                 severity="error"):
        self.message = message
        self.line = line
        # Generated desugar nodes carry unique negative
        # columns (-(col * 10000 + seq), parser._repos)
        # so the hosted infer pass can key types by
        # position; a diagnostic must report the
        # operator's real column, never the internal
        # key (the two compilers' seq counts differ, so
        # the raw key also breaks diagnostic parity).
        if isinstance(col, int) and col < 0:
            col = (-col) // 10000
        if isinstance(end_col, int) and end_col < 0:
            end_col = (-end_col) // 10000
        self.col = col
        self.code = code or classify_error_code(message)
        self.end_line = end_line if end_line is not None else line
        self.end_col = end_col if end_col is not None else col
        self.hint = (hint if hint is not None
                     else specific_hint(message, self.code)
                     or extract_hint(message)
                     or default_hint(self.code))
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
