"""Release integrity + diagnostics helpers (sync-steal v1).

Existing before this module: seal.py (unsigned SHA-256 seal + W^X),
errors.py (stable E-codes, no explanations), errexplain.fg (library
table on a different numbering), arena.fg, livereload.fg, and
tools/bootstrap_check.py (Python-vs-hosted C parity). Missing, added
here: keyed signing of a seal, `qasida explain <code>` for the real
compiler codes, and a byte-identical fixpoint compare for two
artifacts (stage2 vs stage3). Region memory and checked hot patches
live in stdlib/region.fg and stdlib/hotpatch.fg.

Signing is HMAC-SHA256 with a shared key file: it proves the artifact
came from a key holder, unlike the unsigned seal anyone can recompute.
It is not public-key signing; keep the key private, share only .sig.
"""
import hashlib
import hmac
import os

_EXPLAIN = {
    "E000": ("unclassified error", "No specific rule matched.",
             "Read the message; report it if it looks like a compiler bug."),
    "E001": ("file error", "The source file could not be read.",
             "Check the path and permissions."),
    "E101": ("lexical error", "A character, string, comment, or number is malformed.",
             "Fix the token at the reported position."),
    "E102": ("syntax error", "The parser expected a different token.",
             "Compare the line with the grammar; check brackets and semicolons."),
    "E201": ("undefined variable", "The name is not declared in this scope.",
             "Check spelling, declare it before use, or add the import."),
    "E202": ("undefined function or trait", "No such callable/trait is visible.",
             "Check spelling and imports; define it before use."),
    "E203": ("duplicate definition", "The name is already defined.",
             "Rename or remove one definition."),
    "E204": ("unknown type", "The type name does not exist.",
             "Declare the struct/enum/alias first, or fix the spelling."),
    "E205": ("unknown or missing field",
             "The struct has no field with that name, or a literal omits a declared field.",
             "Check the field name against the struct declaration, add the missing field(s) to the literal, or add the field to the struct."),
    "E301": ("type mismatch", "A value's type does not match its context.",
             "Convert the value or change the declared type."),
    "E302": ("arity mismatch", "Wrong number of arguments.",
             "Pass exactly the declared arguments, in order."),
    "E303": ("immutable assignment", "The binding was not declared mutable.",
             "Use let mut, or copy to a mutable local first."),
    "E401": ("moved value", "The value was moved or pinned earlier.",
             "Clone before the move, or use the new owner."),
    "E402": ("readonly/fixed violation", "A readonly or fixed-size value was changed.",
             "Copy it into a mutable value first."),
    "E403": ("mut parameter exclusivity",
             "A mut (inout) argument overlaps another argument or the receiver from the same root variable, so writes through it would alias.",
             "Pass a copy for one of the overlapping arguments (copy_arr(...) for an array), or use separate variables."),
    "E501": ("contract violation", "A requires/ensures/invariant check failed.",
             "Fix the caller or the contract; check old() usage."),
    "E502": ("effect violation", "The function's effects exceed its declaration.",
             "Declare the effect or remove the effectful call."),
    "E503": ("capability violation", "The code needs a capability it was not granted.",
             "Grant the capability explicitly or drop the operation."),
    "E504": ("fails clause violation",
             "The declared fails { ... } set does not cover the inferred error set, names a non-variant, or the return type is not Result<T, E>.",
             "Add the missing variant(s) to the fails clause, or handle the error before returning."),
    "E505": ("unprovided service (needs/provide)",
             "The call needs a service (fs, clock, stdio, env) the caller neither declares in needs { ... } nor supplies with provide { ... }.",
             "Declare needs { ... } on the caller to propagate it, or wrap the call in provide { ... } { ... }."),
    "E506": ("derive/attribute error",
             "The @derive(...) list names an unsupported or duplicate derive, or the attribute is not @derive.",
             "Use @derive(Json, Eq, Debug, Cli) above a non-generic struct, each name once."),
    "E507": ("refinement violation",
             "A compile-time constant value does not satisfy the refinement predicate of its declared type (type Month = int where self >= 1 && self <= 12), or the refinement declaration itself is outside v1 (int target, self OP int-literal conjunctions).",
             "Change the value to one satisfying the predicate, or widen the predicate if the value should be valid."),
    "E601": ("non-exhaustive match", "Some cases are not covered.",
             "Add the missing arms or a wildcard."),
    "E701": ("target restriction", "The construct is unavailable on this target.",
             "Gate it per-target or use a portable alternative."),
    "E801": ("compile-time evaluation error",
             "A constant expression is invalid (division by zero, overflow, bad shift, or out-of-range constant index).",
             "Fix the constant expression; the value must be computable at compile time."),
    "E901": ("internal error", "The compiler itself failed.",
             "Minimize the program and report it as a bug."),
    "W001": ("unused variable (warning)", "A let binding is never read.",
             "Rename it with a leading '_' or use the value; --fix applies the rename."),
    "W002": ("unused function (warning)", "A function is never called or exported.",
             "Call it, export it, or remove it."),
    "W003": ("unused import (warning)", "No symbol defined by the imported file is used.",
             "Remove the import (lint --fix does this), or use one of its symbols."),
    "W004": ("discarded Result/bool (warning)", "A Result or bool return value is silently ignored.",
             "Check the result, or bind it with 'let _ =' if ignoring it is intentional."),
    "W005": ("shadowing (warning)", "A nested binding reuses an outer binding's name.",
             "Rename one of the bindings."),
    "W006": ("mut never written (warning)", "A let mut binding is never written after declaration.",
             "Drop 'mut', or write to the binding."),
}


def known_codes():
    return sorted(_EXPLAIN)


def explain(code):
    """Long-form explanation for a real compiler E-code, or None."""
    entry = _EXPLAIN.get((code or "").strip().upper())
    if entry is None:
        return None
    title, why, fix = entry
    return f"{code.strip().upper()}: {title}\nWhy: {why}\nFix: {fix}"


def _digest(path):
    h = hashlib.sha256()
    size = 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def _mac(key, digest, size):
    msg = f"qasida-seal-v1\nsha256={digest}\nsize={size}\n".encode()
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def sign(path, key):
    """Write FILE.sig: digest + HMAC-SHA256 over it. Key is bytes."""
    if not key:
        raise ValueError("empty signing key")
    digest, size = _digest(path)
    with open(path + ".sig", "w", encoding="utf-8") as f:
        f.write(f"sha256={digest}\nsize={size}\nhmac={_mac(key, digest, size)}\n")
    return [f"signed: {path} size={size} sha256={digest[:16]}..."]


def verify_signed(path, key):
    """(ok, lines): recompute digest + MAC, compare in constant time."""
    if not key:
        raise ValueError("empty signing key")
    digest, size = _digest(path)
    lines = [f"size={size} sha256={digest[:16]}..."]
    sig_path = path + ".sig"
    if not os.path.exists(sig_path):
        return False, lines + ["signature: none (run --seal --sign-key first)"]
    want = {}
    with open(sig_path, encoding="utf-8") as f:
        for line in f.read().strip().splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                want[k] = v
    ok = (hmac.compare_digest(want.get("sha256", ""), digest)
          and want.get("size") == str(size)
          and hmac.compare_digest(want.get("hmac", ""),
                                  _mac(key, digest, size)))
    lines.append("signature: VERIFIED" if ok else "signature: INVALID")
    return ok, lines


def fixpoint_compare(path_a, path_b):
    """(ok, lines): byte-identical check (stage2 vs stage3 artifacts)."""
    da, sa = _digest(path_a)
    db, sb = _digest(path_b)
    lines = [f"a: size={sa} sha256={da[:16]}...",
             f"b: size={sb} sha256={db[:16]}..."]
    if sa == sb and hmac.compare_digest(da, db):
        return True, lines + ["fixpoint: BYTE-IDENTICAL"]
    offset = None
    with open(path_a, "rb") as fa, open(path_b, "rb") as fb:
        pos = 0
        while True:
            ca, cb = fa.read(65536), fb.read(65536)
            if ca == cb:
                if not ca:
                    break
                pos += len(ca)
                continue
            for i in range(min(len(ca), len(cb))):
                if ca[i] != cb[i]:
                    offset = pos + i
                    break
            if offset is None:
                offset = pos + min(len(ca), len(cb))
            break
    return False, lines + [f"fixpoint: DIFFERS at byte {offset}"]
