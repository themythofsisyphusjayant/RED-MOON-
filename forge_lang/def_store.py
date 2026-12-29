"""Definition-addressed incremental typechecking store (`qasida check --def-incremental`).

Unlike whole-file caching (`diagnostics.cached_file_diagnostics`), which
re-checks an entire file when any single line changes, this module hashes
each top-level function's *canonical* AST (excluding line/column numbers)
together with the signatures of its direct dependencies and global type
declarations. Editing one function body re-checks only that function;
editing a function's signature re-checks only that function and its
callers; inserting blank lines or shifting lines invalidates zero functions.
"""

import hashlib
import json
import os
import time

from . import ast_nodes as A
from .checker import Checker, make_target
from .compiler import load_program
from .errors import ForgeError

_STORE_VERSION = 1
_POS_FIELDS = frozenset({"line", "col", "end_line", "end_col"})
_SIG_FIELDS = (
    "name", "params", "ret", "type_params", "defaults", "variadic",
    "requires", "ensures", "effect", "capabilities", "assurance",
    "file_effect", "file_capabilities", "is_extern", "async_fn",
)


def _store_dir():
    return os.environ.get(
        "QASIDA_DEF_STORE",
        os.path.join(os.path.expanduser("~"), ".cache", "qasida", "def_store"),
    )


def _hash_node(h, obj):
    """Feed canonical AST structure (ignoring line/col) straight into blake2b."""
    if obj is None:
        h.update(b"N;")
    elif isinstance(obj, bool):
        h.update(b"T;" if obj else b"F;")
    elif isinstance(obj, int):
        h.update(f"I{obj};".encode())
    elif isinstance(obj, float):
        h.update(f"D{obj!r};".encode())
    elif isinstance(obj, str):
        b = obj.encode("utf-8", errors="surrogatepass")
        h.update(f"S{len(b)}:".encode())
        h.update(b)
    elif isinstance(obj, (list, tuple)):
        h.update(f"L{len(obj)}[".encode())
        for x in obj:
            _hash_node(h, x)
        h.update(b"]")
    elif isinstance(obj, dict):
        h.update(f"M{len(obj)}{{".encode())
        for k in sorted(obj):
            _hash_node(h, str(k))
            _hash_node(h, obj[k])
        h.update(b"}")
    elif hasattr(obj, "__dict__"):
        d = obj.__dict__
        h.update(f"O{type(obj).__name__}(".encode())
        for k in sorted(d):
            if k in _POS_FIELDS:
                continue
            h.update(k.encode("ascii", errors="ignore"))
            h.update(b"=")
            _hash_node(h, d[k])
        h.update(b")")
    else:
        h.update(repr(obj).encode("utf-8", errors="ignore"))


def _blake(obj):
    h = hashlib.blake2b(digest_size=16)
    _hash_node(h, obj)
    return h.hexdigest()


def _fn_sig_hash(fn):
    h = hashlib.blake2b(digest_size=16)
    for k in _SIG_FIELDS:
        _hash_node(h, getattr(fn, k, None))
    return h.hexdigest()


def _fn_body_hash(fn):
    return _blake(getattr(fn, "body", None))


def _direct_refs(fn):
    """Collect identifiers referenced by a function body (calls, types, vars)."""
    refs = set()
    stack = [getattr(fn, "body", None)]
    while stack:
        node = stack.pop()
        if node is None:
            continue
        if isinstance(node, (list, tuple)):
            stack.extend(node)
            continue
        d = getattr(node, "__dict__", None)
        if d is None:
            continue
        if isinstance(node, A.Call):
            refs.add(node.name)
        elif isinstance(node, A.MethodCall):
            refs.add(node.method)
        elif isinstance(node, (A.StructLit, A.Var)):
            refs.add(node.name)
        for k, v in d.items():
            if k not in _POS_FIELDS:
                stack.append(v)
    refs.discard("")
    return refs


def _globals_hash(program):
    """Hash non-function declarations (structs, enums, traits, impls, consts)."""
    h = hashlib.blake2b(digest_size=16)
    for attr in ("structs", "enums", "traits", "impls", "type_aliases", "consts", "globals"):
        _hash_node(h, getattr(program, attr, None))
    return h.hexdigest()


def _has_declared_effects(program):
    for fn in (getattr(program, "funcs", None) or []):
        if getattr(fn, "effect", None) or getattr(fn, "capabilities", None):
            return True
    return False


def _store_path(realpath, mode, target, freestanding):
    key = _blake([_STORE_VERSION, realpath, mode, target, freestanding])
    return os.path.join(_store_dir(), f"{key}.json")


def _load_store(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and data.get("version") == _STORE_VERSION:
            fns = data.get("fns")
            if isinstance(fns, dict):
                return data
    except (OSError, ValueError):
        pass
    return {"version": _STORE_VERSION, "fns": {}}


def _save_store(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"))
        os.replace(tmp, path)
    except OSError:
        pass


def _compute_fn_key(fn, sig_hashes, glob_hash, meta_key):
    refs = _direct_refs(fn)
    dep_sigs = {r: sig_hashes[r] for r in sorted(refs) if r in sig_hashes}
    return _blake([meta_key, glob_hash, sig_hashes[fn.name], _fn_body_hash(fn), dep_sigs])


def _run_def_check(checker, funcs, prev_fns, meta_key, glob_hash):
    sig_hashes = {fn.name: _fn_sig_hash(fn) for fn in funcs}
    new_fns = {}
    errors = []
    rechecked = 0
    cached = 0
    for fn in funcs:
        fkey = _compute_fn_key(fn, sig_hashes, glob_hash, meta_key)
        prev = prev_fns.get(fn.name)
        if isinstance(prev, dict) and prev.get("hash") == fkey:
            cached += 1
            new_fns[fn.name] = prev
            errors.extend(prev.get("errors", []))
            continue
        rechecked += 1
        fn_errs = []
        try:
            checker.check_func(fn)
        except ForgeError as exc:
            fn_errs.append(exc.to_dict(""))
        new_fns[fn.name] = {"hash": fkey, "errors": fn_errs}
        errors.extend(fn_errs)
    return new_fns, errors, rechecked, cached


def _split_top_chunks(source):
    """Split source into top-level balanced chunks [(kind, name, text)].

    Respects // line comments, /* */ block comments, and "..." strings.
    Returns None if any brace is unmatched or nesting is malformed.
    """
    chunks = []
    n = len(source)
    i = 0
    start = 0
    depth = 0
    while i < n:
        ch = source[i]
        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            nl = source.find("\n", i + 2)
            i = n if nl < 0 else nl + 1
            continue
        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            end = source.find("*/", i + 2)
            if end < 0:
                return None
            i = end + 2
            continue
        if ch == '"':
            i += 1
            while i < n:
                if source[i] == "\\":
                    i += 2
                    continue
                if source[i] == '"':
                    i += 1
                    break
                i += 1
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                return None
            if depth == 0:
                chunks.append(source[start:i + 1])
                start = i + 1
        elif ch == ";" and depth == 0:
            chunks.append(source[start:i + 1])
            start = i + 1
        i += 1
    if depth != 0:
        return None
    tail = source[start:]
    if tail.strip():
        chunks.append(tail)
    return chunks


def _chunk_fn_header(chunk):
    """For a plain top-level `fn name(...) ... { ... }` chunk, return (name, header)."""
    stripped = _strip_leading_comments(chunk)
    if not stripped.startswith("fn "):
        return None, None
    brace = stripped.find("{")
    if brace < 0:
        return None, None
    hdr = stripped[:brace].strip()
    rest = hdr[3:].lstrip()
    name_end = 0
    while name_end < len(rest) and (rest[name_end].isalnum() or rest[name_end] == "_"):
        name_end += 1
    name = rest[:name_end]
    if not name or "(" not in hdr or "[" in rest[:name_end + 1]:
        return None, None
    if "requires " in hdr or "ensures " in hdr or "effect " in hdr or "capabilities " in hdr:
        return None, None
    return name, hdr


def _strip_leading_comments(text):
    i = 0
    n = len(text)
    while i < n:
        while i < n and text[i] in " \t\r\n":
            i += 1
        if i + 1 < n and text[i:i + 2] == "//":
            nl = text.find("\n", i + 2)
            i = n if nl < 0 else nl + 1
            continue
        if i + 1 < n and text[i:i + 2] == "/*":
            end = text.find("*/", i + 2)
            if end < 0:
                return ""
            i = end + 2
            continue
        break
    return text[i:]


def _fast_chunk_plan(source, prev_data, meta_key, import_sig):
    """Check whether only body bytes of plain top-level fns changed.

    Returns (stub_source, dirty_names, raw_hashes, headers, fn_names) or None
    to fall back to the full load_program() check.
    """
    if prev_data.get("meta_key") != meta_key or prev_data.get("import_sig") != import_sig:
        return None
    prev_raw = prev_data.get("raw_hashes")
    prev_hdrs = prev_data.get("headers")
    prev_order = prev_data.get("fn_order")
    if not isinstance(prev_raw, dict) or not isinstance(prev_hdrs, dict) or not isinstance(prev_order, list):
        return None
    chunks = _split_top_chunks(source)
    if chunks is None:
        return None
    non_fn_parts = []
    fn_order = []
    raw_hashes = {}
    headers = {}
    dirty = {}
    for ch in chunks:
        name, hdr = _chunk_fn_header(ch)
        if name is None:
            non_fn_parts.append(ch)
            continue
        if name in raw_hashes:
            return None
        rh = _blake(_strip_leading_comments(ch))
        raw_hashes[name] = rh
        headers[name] = hdr
        fn_order.append(name)
        if prev_hdrs.get(name) != hdr:
            return None
        if prev_raw.get(name) != rh:
            dirty[name] = _strip_leading_comments(ch)
    if fn_order != prev_order:
        return None
    non_fn_hash = _blake(non_fn_parts)
    if non_fn_hash != prev_data.get("non_fn_hash"):
        return None
    parts = list(non_fn_parts)
    for name in fn_order:
        parts.append(dirty[name] if name in dirty else f"{headers[name]} {{ }}")
    return "\n".join(parts), set(dirty.keys()), raw_hashes, headers, fn_order, non_fn_hash


def _build_chunk_meta(source):
    chunks = _split_top_chunks(source)
    if chunks is None:
        return None
    non_fn_parts = []
    fn_order = []
    raw_hashes = {}
    headers = {}
    for ch in chunks:
        name, hdr = _chunk_fn_header(ch)
        if name is None:
            non_fn_parts.append(ch)
            continue
        if name in raw_hashes:
            return None
        raw_hashes[name] = _blake(_strip_leading_comments(ch))
        headers[name] = hdr
        fn_order.append(name)
    return {
        "non_fn_hash": _blake(non_fn_parts),
        "fn_order": fn_order,
        "raw_hashes": raw_hashes,
        "headers": headers,
    }


def _try_fast_check(path, source, prev_data, meta_key, import_sig, mode, target, freestanding, require_main):
    plan = _fast_chunk_plan(source, prev_data, meta_key, import_sig)
    if plan is None:
        return None
    stub_src, dirty_names, raw_hashes, headers, fn_order, non_fn_hash = plan
    prev_fns = prev_data.get("fns", {})
    if not dirty_names and all(isinstance(prev_fns.get(n), dict) for n in fn_order):
        errors = []
        for n in fn_order:
            for e in prev_fns[n].get("errors", []):
                entry = dict(e)
                entry["file"] = path
                errors.append(entry)
        return {
            "ok": not errors, "errors": errors,
            "rechecked": 0, "cached": len(fn_order), "total": len(fn_order),
            "new_data": prev_data,
        }
    program = load_program(path, _source=stub_src)
    tgt = make_target(target, mode=mode, freestanding=freestanding)
    checker = Checker(program, freestanding, target=tgt)
    reg_errors = []
    try:
        checker._prepare_declarations()
    except ForgeError:
        return None
    funcs = list(program.funcs)
    checker._register_funcs_multi(funcs, require_main, reg_errors)
    if reg_errors:
        return None
    prev_fns = prev_data.get("fns", {})
    new_fns = dict(prev_fns)
    errors = []
    rechecked = 0
    cached = 0
    glob_hash = prev_data.get("glob_hash", "")
    fn_by_name = {f.name: f for f in funcs} if glob_hash else {}
    sig_cache = {}
    for fn in funcs:
        if fn.name not in dirty_names and isinstance(prev_fns.get(fn.name), dict):
            cached += 1
            for e in prev_fns[fn.name].get("errors", []):
                entry = dict(e)
                entry["file"] = path
                errors.append(entry)
            continue
        rechecked += 1
        fn_errs = []
        try:
            checker.check_func(fn)
        except ForgeError as exc:
            fn_errs.append(exc.to_dict(""))
        prev_entry = prev_fns.get(fn.name) if isinstance(prev_fns.get(fn.name), dict) else {}
        fkey = prev_entry.get("hash", "")
        if glob_hash:
            needed = _direct_refs(fn) | {fn.name}
            for nm in needed:
                if nm in fn_by_name and nm not in sig_cache:
                    sig_cache[nm] = _fn_sig_hash(fn_by_name[nm])
            fkey = _compute_fn_key(fn, sig_cache, glob_hash, meta_key)
        new_fns[fn.name] = {"hash": fkey, "errors": fn_errs}
        for e in fn_errs:
            entry = dict(e)
            entry["file"] = path
            errors.append(entry)
    new_data = {
        "version": _STORE_VERSION,
        "meta_key": meta_key,
        "import_sig": import_sig,
        "glob_hash": prev_data.get("glob_hash", ""),
        "non_fn_hash": non_fn_hash,
        "fn_order": fn_order,
        "raw_hashes": raw_hashes,
        "headers": headers,
        "fns": new_fns,
    }
    return {
        "ok": not errors, "errors": errors,
        "rechecked": rechecked, "cached": cached, "total": len(funcs),
        "new_data": new_data,
    }


def _import_sig_for(path, source=None):
    from .cache import _collect_import_sigs, _extract_imports_from_text, _resolve_import
    real = os.path.realpath(path)
    if source is None:
        sigs = _collect_import_sigs(real)
        return _blake([s for s in sigs if s[0] != real])
    imports = _extract_imports_from_text(source)
    if not imports:
        return _blake([])
    base = os.path.dirname(real)
    seen = {real}
    out = []
    for imp in imports:
        found = _resolve_import(base, imp)
        if found is not None:
            out.extend(_collect_import_sigs(found, seen))
    return _blake(sorted(set(out)))


def check_file_def_incremental(path, mode="safe", target="native",
                               freestanding=False, require_main=True):
    """Check `path` reusing cached per-function verdicts for unchanged defs.

    Returns a dict:
      {ok, errors, rechecked, cached, total, elapsed_ms, store_path}
    """
    t0 = time.perf_counter()
    real = os.path.realpath(path)
    spath = _store_path(real, mode, target, freestanding)
    prev_data = _load_store(spath)
    meta_key = _blake([_STORE_VERSION, mode, target, freestanding, require_main])

    try:
        with open(path, encoding="utf-8") as f:
            source = f.read()
        import_sig = _import_sig_for(path, source=source)
        fast = _try_fast_check(
            path, source, prev_data, meta_key, import_sig,
            mode, target, freestanding, require_main,
        )
    except (OSError, ImportError, ForgeError):
        source = None
        import_sig = ""
        fast = None

    if fast is not None:
        _save_store(spath, fast["new_data"])
        return {
            "ok": fast["ok"],
            "errors": fast["errors"],
            "rechecked": fast["rechecked"],
            "cached": fast["cached"],
            "total": fast["total"],
            "elapsed_ms": (time.perf_counter() - t0) * 1000.0,
            "store_path": spath,
        }

    prev_fns = prev_data.get("fns", {})
    program = load_program(path)
    tgt = make_target(target, mode=mode, freestanding=freestanding)
    checker = Checker(program, freestanding, target=tgt)
    reg_errors = []
    try:
        checker._prepare_declarations()
    except ForgeError as exc:
        return {
            "ok": False, "errors": [exc.to_dict(path)],
            "rechecked": 0, "cached": 0, "total": 0,
            "elapsed_ms": (time.perf_counter() - t0) * 1000.0,
            "store_path": spath,
        }
    funcs = list(program.funcs)
    checker._register_funcs_multi(funcs, require_main, reg_errors)
    try:
        checker._reject_contracts_on_backend()
        checker._reject_opaques_on_backend()
    except ForgeError as exc:
        reg_errors.append(exc)

    glob_hash = _globals_hash(program)
    new_fns, fn_errors, rechecked, cached = _run_def_check(
        checker, funcs, prev_fns, meta_key, glob_hash)

    all_errors = [e.to_dict(path) for e in reg_errors]
    for e in fn_errors:
        entry = dict(e)
        entry["file"] = path
        all_errors.append(entry)

    if not all_errors and (rechecked > 0 or prev_data.get("glob_hash") != glob_hash):
        if _has_declared_effects(program):
            try:
                checker._append_instantiations()
                checker._run_post_passes()
            except ForgeError as exc:
                all_errors.append(exc.to_dict(path))

    store_payload = {
        "version": _STORE_VERSION,
        "meta_key": meta_key,
        "import_sig": import_sig,
        "glob_hash": glob_hash,
        "fns": new_fns,
    }
    if source is not None and not reg_errors:
        chunk_meta = _build_chunk_meta(source)
        if chunk_meta is not None:
            store_payload.update(chunk_meta)
    _save_store(spath, store_payload)
    return {
        "ok": not all_errors,
        "errors": all_errors,
        "rechecked": rechecked,
        "cached": cached,
        "total": len(funcs),
        "elapsed_ms": (time.perf_counter() - t0) * 1000.0,
        "store_path": spath,
    }
