"""Lexer for Qasida. Tokens carry line/column for readable errors."""

import re
from dataclasses import dataclass

from .errors import ForgeError

KEYWORDS = {"fn", "let", "mut", "if", "else", "while", "for", "in",
            "return", "true", "false", "import", "as", "struct",
            "enum", "match", "spawn", "extern", "break", "continue",
            "trait", "impl", "type", "newtype", "opaque", "readonly",
            "defer", "yield",
            # Contracts v1: clause keywords. Invariants v1:
            # `invariant` is the struct invariant clause keyword
            # (loop invariants remain a future version).
            # Effect levels: `effect` clause keyword (the level
            # names total/never_panics/unconfined stay ordinary
            # identifiers everywhere else). Assurance levels:
            # `assurance` clause/directive keyword (checked/
            # contracted/proved stay ordinary identifiers).
            # Capability effects: `capabilities` clause/
            # directive keyword (the domain names clock/
            # console/file/machine/net/process, plus none/
            # partial, stay ordinary identifiers).
            "requires", "ensures", "invariant", "effect",
            "assurance", "capabilities"}
TWO_CHAR = {"==", "!=", "<=", ">=", "&&", "||", "->", "=>", "<<", ">>", "..", ":=",
            "+=", "-=", "*=", "/=", "%="}  # #109 compound assignment
ONE_CHAR = set("+-*/%<>=!;,:(){}[].?&|^~@")  # @: @derive attribute

_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"', "0": "\0"}
_PREFIX_INFO = {
    "0x": ("hex", "0123456789abcdefABCDEF", 16),
    "0X": ("hex", "0123456789abcdefABCDEF", 16),
    "0b": ("binary", "01", 2),
    "0B": ("binary", "01", 2),
    "0o": ("octal", "01234567", 8),
    "0O": ("octal", "01234567", 8),
}

# Master regex for ASCII fast path. Group numbers match constants below.
# Order matters: comments before `/` and `/=`, two-char ops before one-char.
_TOKEN_RE = re.compile(
    r"([ \t\r\n]+)"                                          # 1: WS
    r"|(//[^\n]*)"                                           # 2: LINE_COMMENT
    r"|(/\*(?:[^*]|\*(?!/))*\*/)"                            # 3: BLOCK_COMMENT
    r"|(/\*)"                                                # 4: UNTERM_COMMENT
    r"|([A-Za-z_][A-Za-z0-9_]*)"                             # 5: IDENT
    r"|(\"[^\"\\\n]*\")"                                     # 6: SIMPLE_STR
    r"|(0[xX][0-9a-fA-F_]*|0[bB][01_]*|0[oO][0-7_]*)"        # 7: PREF_INT
    r"|([0-9][0-9_]*(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)"      # 8: NUM
    r"|(==|!=|<=|>=|&&|\|\||->|=>|<<|>>|\.\.|:=|\+=|-=|\*=|/=|%=)"  # 9: OP2
    r"|([+\-*/%<>=!;,:(){}\[\].?&|^~@])"                     # 10: OP1
)
_G_WS = 1
_G_LINE_COMMENT = 2
_G_BLOCK_COMMENT = 3
_G_UNTERM_COMMENT = 4
_G_IDENT = 5
_G_SIMPLE_STR = 6
_G_PREF_INT = 7
_G_NUM = 8
_G_OP2 = 9
_G_OP1 = 10


@dataclass(slots=True)
class Token:
    kind: str
    value: object
    line: int
    col: int


def _advance(source, n, i, line, col, k=1):
    for _ in range(k):
        if i < n and source[i] == "\n":
            line += 1
            col = 1
        else:
            col += 1
        i += 1
    return i, line, col


def _scan_number_slow(source, n, i, line, col, prev_dot):
    sl, sc = line, col
    prefix = source[i:i + 2]
    info = _PREFIX_INFO.get(prefix)
    if info is not None:
        kind, digits, base = info
        j = i + 2
        while j < n and (source[j] in digits or source[j] == "_"):
            j += 1
        text = source[i:j]
        parts = text[2:].split("_")
        if not parts or any(p == "" for p in parts):
            raise ForgeError(
                f"{kind} literal needs at least one {kind} digit "
                f"and no leading, trailing, or doubled underscore",
                sl, sc)
        i, line, col = _advance(source, n, i, line, col, j - i)
        return Token("INT", int(text[2:].replace("_", ""), base), sl, sc), i, line, col
    j = i
    while j < n and (source[j].isdigit() or source[j] == "_"):
        j += 1
    if any(p == "" for p in source[i:j].split("_")):
        raise ForgeError("integer literal has a leading, trailing, "
                         "or doubled underscore", sl, sc)
    is_float = False
    if (not prev_dot and j < n and source[j] == "."
            and j + 1 < n and source[j + 1].isdigit()):
        is_float = True
        j += 1
        while j < n and source[j].isdigit():
            j += 1
    if j < n and source[j] in "eE":
        k = j + 1
        if k < n and source[k] in "+-":
            k += 1
        if k < n and source[k].isdigit():
            is_float = True
            j = k
            while j < n and source[j].isdigit():
                j += 1
    text = source[i:j]
    i, line, col = _advance(source, n, i, line, col, j - i)
    val = float(text) if is_float else int(text.replace("_", ""))
    return Token("FLOAT" if is_float else "INT", val, sl, sc), i, line, col


def _scan_string_slow(source, n, i, line, col):
    sl, sc = line, col
    i, line, col = _advance(source, n, i, line, col)
    out = []
    closed = False
    while i < n:
        c = source[i]
        if c == '"':
            i, line, col = _advance(source, n, i, line, col)
            closed = True
            break
        if c == "\n":
            break
        if c == "\\":
            el, ec = line, col
            i, line, col = _advance(source, n, i, line, col)
            if i >= n:
                break
            e = source[i]
            if e not in _ESCAPES:
                raise ForgeError(f"unknown escape \\{e}", el, ec)
            out.append(_ESCAPES[e])
            i, line, col = _advance(source, n, i, line, col)
            continue
        out.append(c)
        i, line, col = _advance(source, n, i, line, col)
    if not closed:
        raise ForgeError("unterminated string literal", sl, sc)
    return Token("STR", "".join(out), sl, sc), i, line, col


def _handle_slow_char(source, n, i, line, col, prev_dot, tokens):
    sl, sc = line, col
    if source.startswith("/*", i):
        raise ForgeError("unterminated block comment", sl, sc)
    ch = source[i]
    if ch == '"':
        tok, i, line, col = _scan_string_slow(source, n, i, line, col)
        tokens.append(tok)
        return i, line, i - col + 1, False
    if ch.isdigit():
        tok, i, line, col = _scan_number_slow(source, n, i, line, col, prev_dot)
        tokens.append(tok)
        return i, line, i - col + 1, False
    if ch.isalpha() or ch == "_":
        j = i
        while j < n and (source[j].isalnum() or source[j] == "_"):
            j += 1
        text = source[i:j]
        tokens.append(Token("KEYWORD" if text in KEYWORDS else "IDENT",
                            text, sl, sc))
        return j, line, i - col + 1, False
    raise ForgeError(f"unexpected character {ch!r}", sl, sc)


def _emit_pref_int(text, sl, sc, tokens):
    kind, _digits, base = _PREFIX_INFO[text[:2]]
    parts = text[2:].split("_")
    if not parts or any(p == "" for p in parts):
        raise ForgeError(
            f"{kind} literal needs at least one {kind} digit "
            f"and no leading, trailing, or doubled underscore",
            sl, sc)
    tokens.append(Token("INT", int(text[2:].replace("_", ""), base), sl, sc))


def _emit_num(text, sl, sc, tokens):
    int_part = text
    dot_pos = text.find(".")
    if dot_pos != -1:
        int_part = text[:dot_pos]
    else:
        for sep in ("e", "E"):
            ep = text.find(sep)
            if ep != -1:
                int_part = text[:ep]
                break
    if any(p == "" for p in int_part.split("_")):
        raise ForgeError("integer literal has a leading, trailing, "
                         "or doubled underscore", sl, sc)
    is_float = dot_pos != -1 or "e" in text or "E" in text
    tokens.append(Token("FLOAT" if is_float else "INT",
                        float(text) if is_float else
                        int(text.replace("_", "")), sl, sc))


def tokenize(source):
    tokens = []
    append = tokens.append
    kw = KEYWORDS
    match = _TOKEN_RE.match
    tok_cls = Token
    i = 0
    line = 1
    line_start = 0
    n = len(source)
    prev_dot = False

    while i < n:
        m = match(source, i)
        if m is None:
            col = i - line_start + 1
            i, line, line_start, prev_dot = _handle_slow_char(
                source, n, i, line, col, prev_dot, tokens)
            continue
        gid = m.lastindex
        end = m.end()
        if gid == _G_WS:
            nl = source.count("\n", i, end)
            if nl:
                line += nl
                line_start = source.rfind("\n", i, end) + 1
            i = end
            continue
        if gid == _G_IDENT:
            if end < n and source[end] > "\x7f" and source[end].isalnum():
                col = i - line_start + 1
                i, line, line_start, prev_dot = _handle_slow_char(
                    source, n, i, line, col, prev_dot, tokens)
                continue
            text = m.group(gid)
            append(tok_cls("KEYWORD" if text in kw else "IDENT",
                           text, line, i - line_start + 1))
            i = end
            prev_dot = False
            continue
        if gid == _G_OP1:
            text = m.group(gid)
            append(tok_cls("OP", text, line, i - line_start + 1))
            i = end
            prev_dot = (text == ".")
            continue
        if gid == _G_OP2:
            append(tok_cls("OP", m.group(gid), line, i - line_start + 1))
            i = end
            prev_dot = False
            continue
        if gid == _G_SIMPLE_STR:
            append(tok_cls("STR", m.group(gid)[1:-1], line, i - line_start + 1))
            i = end
            prev_dot = False
            continue
        if gid == _G_LINE_COMMENT:
            i = end
            continue
        if gid == _G_BLOCK_COMMENT:
            nl = source.count("\n", i, end)
            if nl:
                line += nl
                line_start = source.rfind("\n", i, end) + 1
            i = end
            continue
        if gid == _G_UNTERM_COMMENT:
            raise ForgeError("unterminated block comment",
                             line, i - line_start + 1)
        if gid == _G_NUM:
            text = m.group(gid)
            if (prev_dot and ("." in text or "e" in text or "E" in text)) or (
                    end < n and source[end] > "\x7f" and source[end].isdigit()):
                col = i - line_start + 1
                tok, i, line, col = _scan_number_slow(
                    source, n, i, line, col, prev_dot)
                append(tok)
                line_start = i - col + 1
                prev_dot = False
                continue
            _emit_num(text, line, i - line_start + 1, tokens)
            i = end
            prev_dot = False
            continue
        # _G_PREF_INT
        _emit_pref_int(m.group(gid), line, i - line_start + 1, tokens)
        i = end
        prev_dot = False

    append(tok_cls("EOF", None, line, i - line_start + 1))
    return tokens
