"""Selective test running (`qasida test --selective`, v1).

Blood's `blood test` skips tests whose results cannot have
changed. This is the Qasida version: static, conservative
dependency extraction over the standalone scripts in tests/,
plus a pass cache keyed by content fingerprints.

Two modes:

- Cache mode (no --changed): a test is skipped only when the
  cache holds a passing entry whose fingerprint still matches
  the test file, its resolved dependencies, and -- for tests
  that invoke the compiler -- the core compiler fingerprint.
  The first run therefore runs everything uncached.
- Changed mode (--changed PATH, repeatable): only tests
  affected by those paths run. A changed core compiler file,
  native header, suite runner, packaging/CI file, or any
  unknown/unmappable path selects every test.

Honest v1 limits: dependency extraction is static (AST imports,
string-literal paths, embedded `import "x.fg"` lines, and the
test-name-to-stdlib-module stem), so anything it cannot see is
covered by falling back to running more, never less. A core
compiler change invalidates every cached pass from a test that
invokes forge.py/the CLI, which today is nearly all of them.
Tests that glob/list a whole directory depend on that scope.
"""

import ast
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import time

# Changing any of these can change any test's result.
CORE_FILES = (
    "forge.py",
    "forge_lang/__init__.py",
    "forge_lang/ast_nodes.py",
    "forge_lang/bootstrap_launcher.py",
    "forge_lang/checker.py",
    "forge_lang/checker_call.py",
    "forge_lang/checker_common.py",
    "forge_lang/checker_stmt.py",
    "forge_lang/cli.py",
    "forge_lang/codegen.py",
    "forge_lang/codegen_cuda.py",
    "forge_lang/codegen_expr.py",
    "forge_lang/codegen_rv.py",
    "forge_lang/codegen_stmt.py",
    "forge_lang/codegen_wasm.py",
    "forge_lang/compiler.py",
    "forge_lang/dispatch.py",
    "forge_lang/errors.py",
    "forge_lang/generics.py",
    "forge_lang/infer.py",
    "forge_lang/launcher.py",
    "forge_lang/lexer.py",
    "forge_lang/parser.py",
    "forge_lang/runtime/ai_kernels.c",
    "forge_lang/runtime/freestanding.h",
    "forge_lang/runtime/native.h",
    "tests/run_tests.py",
    "pyproject.toml",
)

# Directory scopes a test can depend on wholesale by globbing.
SCOPES = {
    "tests": "tests",
    "stdlib": "forge_lang/stdlib",
    "examples": "examples",
    "forge_lang": "forge_lang",
}

_FG_IMPORT_RE = re.compile(r'import\s+"([^"]+\.fg)"')
# Word-boundary hints: plain "glob" would match "global".
_GLOB_HINT_RE = re.compile(
    r"\bglob\b|\blistdir\b|\bscandir\b|\biterdir\b|os\.walk\b")


def _rel(root, path):
    return os.path.relpath(path, root).replace(os.sep, "/")


def _exists(root, rel):
    return os.path.isfile(os.path.join(root, rel))


def discover_tests(root):
    """Sorted repo-relative paths of tests/test_*.py scripts."""
    tests_dir = os.path.join(root, "tests")
    if not os.path.isdir(tests_dir):
        return []
    return sorted(
        "tests/" + name
        for name in os.listdir(tests_dir)
        if name.startswith("test_") and name.endswith(".py")
        and os.path.isfile(os.path.join(tests_dir, name))
    )


def _stdlib_module(root, name):
    rel = "forge_lang/stdlib/" + os.path.basename(name)
    return rel if _exists(root, rel) else None


def _fg_imports(root, rel):
    """Stdlib modules imported by a .fg file (transitive step)."""
    try:
        with open(os.path.join(root, rel), encoding="utf-8",
                  errors="replace") as fh:
            text = fh.read()
    except OSError:
        return set()
    out = set()
    for name in _FG_IMPORT_RE.findall(text):
        mod = _stdlib_module(root, name)
        if mod is not None:
            out.add(mod)
    return out


def _expand_fg_deps(root, deps):
    """Add transitive stdlib imports of every .fg dependency."""
    queue = [d for d in deps if d.endswith(".fg")]
    seen = set(queue)
    while queue:
        rel = queue.pop()
        for mod in _fg_imports(root, rel):
            if mod not in seen:
                seen.add(mod)
                deps.add(mod)
                queue.append(mod)
    return deps


def _string_deps(root, value, deps, scopes):
    """Fold one string literal into deps/scopes; return core flag."""
    invokes_core = "forge.py" in value
    for name in _FG_IMPORT_RE.findall(value):
        mod = _stdlib_module(root, name)
        if mod is not None:
            deps.add(mod)
    text = value.strip().strip("./")
    if text.endswith(".fg"):
        mod = _stdlib_module(root, text)
        if mod is not None:
            deps.add(mod)
    if "/" in text and "*" not in text:
        candidate = text.split()[0].strip("\"'(),;:")
        if _exists(root, candidate):
            deps.add(candidate)
    if "*" in text or text in SCOPES.values():
        # Longest matching prefix only: forge_lang/stdlib is the
        # stdlib scope, not also the whole forge_lang scope.
        matches = [(len(prefix), scope)
                   for scope, prefix in SCOPES.items()
                   if text == prefix
                   or text.startswith(prefix + "/")]
        if matches:
            scopes.add(max(matches)[1])
    return invokes_core


def extract_dependencies(root, test_rel):
    """Static dependencies of one test script.

    Returns dict(deps=set of repo-relative files, scopes=set of
    wholesale directory scopes, invokes_core=bool).
    """
    deps = set()
    scopes = set()
    invokes_core = False
    path = os.path.join(root, test_rel)
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return {"deps": deps, "scopes": scopes, "invokes_core": True}
    if "forge.py" in text:
        invokes_core = True
    for name in _FG_IMPORT_RE.findall(text):
        mod = _stdlib_module(root, name)
        if mod is not None:
            deps.add(mod)
    # Test-name stem -> stdlib module: test_crc32_v1.py -> crc32.fg
    stem = os.path.basename(test_rel)[len("test_"):-len(".py")]
    stem = re.sub(r"_v\d+$", "", stem)
    mod = _stdlib_module(root, stem + ".fg")
    if mod is not None:
        deps.add(mod)
    try:
        tree = ast.parse(text)
    except SyntaxError:
        # Unparseable test: depend on everything core, run it.
        return {"deps": deps, "scopes": scopes, "invokes_core": True}
    strings = []
    join_part_ids = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(
                node.func, ast.Attribute) and node.func.attr == "join":
            # os.path.join(ROOT, "forge_lang", "stdlib", "*.fg")
            # is one path, not separate scope-sized components.
            parts = [arg.value for arg in node.args
                     if isinstance(arg, ast.Constant)
                     and isinstance(arg.value, str)]
            if len(parts) >= 2:
                strings.append("/".join(parts))
                join_part_ids.update(
                    id(arg) for arg in node.args
                    if isinstance(arg, ast.Constant))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                invokes_core = _note_import(
                    root, alias.name, deps) or invokes_core
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                invokes_core = _note_import(
                    root, node.module, deps) or invokes_core
        elif isinstance(node, ast.Constant) \
                and isinstance(node.value, str) \
                and id(node) not in join_part_ids:
            strings.append(node.value)
    globs = _GLOB_HINT_RE.search(text) is not None
    for value in strings:
        found_scopes = set()
        invokes_core = _string_deps(
            root, value, deps, found_scopes) or invokes_core
        if globs:
            scopes.update(found_scopes)
    deps.discard(test_rel)
    _expand_fg_deps(root, deps)
    return {"deps": deps, "scopes": scopes,
            "invokes_core": invokes_core}


def _note_import(root, dotted, deps):
    """Record a forge_lang.* import; True if it is core compiler."""
    if dotted == "forge_lang":
        deps.add("forge_lang/__init__.py")
        return True
    if dotted.startswith("forge_lang."):
        rel = dotted.replace(".", "/") + ".py"
        if _exists(root, rel):
            deps.add(rel)
        return rel in CORE_FILES
    return False


def core_import_closure(root):
    """forge_lang modules reachable by imports from core files.

    A change to one of these can change compiler behaviour, so
    changed-mode treats it like a core change.
    """
    # cli/dispatch/launcher are core files themselves, but they
    # lazily import per-subcommand tooling (guide, modelcheck,
    # this module); a change there only affects its own tests,
    # so they are not closure roots. The compiler pipeline
    # modules are: what they import can change compilation.
    dispatchers = {"forge_lang/__init__.py", "forge_lang/cli.py",
                   "forge_lang/dispatch.py",
                   "forge_lang/launcher.py"}
    seen = set()
    queue = [rel for rel in CORE_FILES
             if rel.startswith("forge_lang/") and rel.endswith(".py")
             and rel not in dispatchers]
    while queue:
        rel = queue.pop()
        if rel in seen or not _exists(root, rel):
            continue
        seen.add(rel)
        try:
            with open(os.path.join(root, rel), encoding="utf-8",
                      errors="replace") as fh:
                tree = ast.parse(fh.read())
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
                names += [node.module + "." + a.name
                          for a in node.names]
            for dotted in names:
                if dotted.startswith("forge_lang."):
                    dep = dotted.replace(".", "/") + ".py"
                    if dep not in seen:
                        queue.append(dep)
    return seen


def _hash_file(root, rel, hasher):
    hasher.update(rel.encode("utf-8"))
    hasher.update(b"\0")
    try:
        with open(os.path.join(root, rel), "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                hasher.update(chunk)
    except OSError:
        hasher.update(b"<missing>")
    hasher.update(b"\0")


def core_fingerprint(root):
    hasher = hashlib.sha256()
    for rel in CORE_FILES:
        _hash_file(root, rel, hasher)
    return hasher.hexdigest()


def _scope_files(root, scope):
    prefix = SCOPES[scope]
    base = os.path.join(root, prefix)
    out = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        for name in filenames:
            out.append(_rel(root, os.path.join(dirpath, name)))
    return sorted(out)


def test_fingerprint(root, test_rel, info, core_fp):
    hasher = hashlib.sha256()
    _hash_file(root, test_rel, hasher)
    for rel in sorted(info["deps"]):
        _hash_file(root, rel, hasher)
    for scope in sorted(info["scopes"]):
        hasher.update(("scope:" + scope).encode("utf-8"))
        for rel in _scope_files(root, scope):
            _hash_file(root, rel, hasher)
    if info["invokes_core"]:
        hasher.update(("core:" + core_fp).encode("utf-8"))
    return hasher.hexdigest()


def default_cache_path():
    override = os.environ.get("QASIDA_TEST_CACHE")
    if override:
        return override
    return os.path.join(os.path.expanduser("~"), ".cache", "qasida",
                        "selective-tests.json")


def load_cache(cache_path, root):
    """Passing fingerprints for this repo; {} on any problem."""
    try:
        with open(cache_path, encoding="utf-8") as fh:
            data = json.load(fh)
        entries = data["roots"][os.path.realpath(root)]["tests"]
        return {rel: entry["fingerprint"]
                for rel, entry in entries.items()
                if isinstance(entry, dict)
                and isinstance(entry.get("fingerprint"), str)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def save_cache(cache_path, root, passes):
    """Merge passing fingerprints into the cache file.

    Entries for tests not in `passes` but already cached for
    this repo are kept; a failed test must be removed by the
    caller passing it in `passes` with a None fingerprint.
    """
    try:
        with open(cache_path, encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    roots = data.setdefault("roots", {})
    if not isinstance(roots, dict):
        roots = data["roots"] = {}
    entry = roots.setdefault(os.path.realpath(root), {})
    tests = entry.setdefault("tests", {})
    if not isinstance(tests, dict):
        tests = entry["tests"] = {}
    for rel, fingerprint in passes.items():
        if fingerprint is None:
            tests.pop(rel, None)
        else:
            tests[rel] = {"fingerprint": fingerprint,
                          "passed_at": int(time.time())}
    data["version"] = 1
    parent = os.path.dirname(os.path.abspath(cache_path))
    os.makedirs(parent, exist_ok=True)
    tmp = cache_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
    os.replace(tmp, cache_path)


def _matches(test_rel, patterns):
    if not patterns:
        return True
    name = os.path.basename(test_rel)
    for pattern in patterns:
        if fnmatch.fnmatch(name, pattern) \
                or fnmatch.fnmatch(test_rel, pattern) \
                or pattern in name or pattern in test_rel:
            return True
    return False


def _normalise_changed(root, changed):
    out = []
    for raw in changed:
        path = raw.strip()
        if os.path.isabs(path):
            path = _rel(root, path)
        path = path.replace(os.sep, "/")
        while path.startswith("./"):
            path = path[2:]
        out.append(path)
    return out


def _changed_forces_all(root, changed, closure):
    """Reason string if changed paths select every test."""
    for rel in changed:
        if rel in CORE_FILES or rel in closure:
            return f"core file changed: {rel}"
        if rel.startswith(".github/workflows/"):
            return f"CI file changed: {rel}"
        if rel.startswith("forge_lang/runtime/"):
            return f"native runtime changed: {rel}"
        if rel.startswith("forge_lang/stdlib/") \
                and rel.endswith(".fg"):
            continue
        if rel.startswith("forge_lang/") and rel.endswith(".py"):
            continue
        if rel.startswith("tests/test_") and rel.endswith(".py"):
            continue
        if rel.startswith("examples/") and _exists(root, rel):
            continue
        return f"unknown/unmappable changed path: {rel}"
    return None


def _scope_hit(scopes, changed):
    for scope in scopes:
        prefix = SCOPES[scope] + "/"
        for rel in changed:
            if rel.startswith(prefix):
                return scope
    return None


def plan_tests(root, patterns=None, changed=None, cache=None):
    """Build the run/skip plan. Pure: executes nothing.

    changed=None selects cache mode; a list (even empty of
    matches) selects changed mode. cache maps test rel path to
    its cached passing fingerprint.
    """
    tests = [t for t in discover_tests(root)
             if _matches(t, patterns or [])]
    infos = {t: extract_dependencies(root, t) for t in tests}
    plan = []
    if changed is not None:
        changed = _normalise_changed(root, changed)
        force = _changed_forces_all(
            root, changed, core_import_closure(root))
        changed_set = set(changed)
        for test_rel in tests:
            info = infos[test_rel]
            if force is not None:
                plan.append({"test": test_rel, "action": "run",
                             "reason": force})
                continue
            hit = changed_set & (info["deps"] | {test_rel})
            scope = _scope_hit(info["scopes"], changed)
            if hit:
                plan.append({
                    "test": test_rel, "action": "run",
                    "reason": "affected by " + ", ".join(sorted(hit))})
            elif scope is not None:
                plan.append({
                    "test": test_rel, "action": "run",
                    "reason": f"globs {scope}/ scope, changed there"})
            else:
                plan.append({
                    "test": test_rel, "action": "skip",
                    "reason": "not affected by changed paths"})
        return plan
    cache = cache or {}
    core_fp = core_fingerprint(root)
    for test_rel in tests:
        fingerprint = test_fingerprint(
            root, test_rel, infos[test_rel], core_fp)
        cached = cache.get(test_rel)
        if cached == fingerprint:
            plan.append({"test": test_rel, "action": "skip",
                         "reason": "unchanged cached pass",
                         "fingerprint": fingerprint})
        elif cached is None:
            plan.append({"test": test_rel, "action": "run",
                         "reason": "no cached pass",
                         "fingerprint": fingerprint})
        else:
            plan.append({"test": test_rel, "action": "run",
                         "reason": "fingerprint changed",
                         "fingerprint": fingerprint})
    return plan


def run_plan(root, plan, cache_path, timeout=None, emit=print):
    """Execute the plan's run entries; update the pass cache.

    Returns (exit_code, results) where results mirrors plan
    entries with a status of passed/failed/skipped/timeout.
    """
    core_fp = None
    cache_updates = {}
    results = []
    failures = 0
    for entry in plan:
        test_rel = entry["test"]
        if entry["action"] == "skip":
            results.append(dict(entry, status="skipped"))
            emit(f"SKIP {test_rel} ({entry['reason']})")
            continue
        try:
            proc = subprocess.run(
                [sys.executable, os.path.join(root, test_rel)],
                cwd=root, capture_output=True, text=True,
                timeout=timeout, check=False)
            status = "passed" if proc.returncode == 0 else "failed"
            output = (proc.stdout or "") + (proc.stderr or "")
        except subprocess.TimeoutExpired as exc:
            status = "timeout"
            output = ((exc.stdout or b"").decode("utf-8", "replace")
                      if isinstance(exc.stdout, bytes)
                      else (exc.stdout or ""))
            output += f"\n(timed out after {timeout}s)"
        results.append(dict(entry, status=status))
        if status == "passed":
            fingerprint = entry.get("fingerprint")
            if fingerprint is None:
                if core_fp is None:
                    core_fp = core_fingerprint(root)
                fingerprint = test_fingerprint(
                    root, test_rel,
                    extract_dependencies(root, test_rel), core_fp)
            cache_updates[test_rel] = fingerprint
            emit(f"PASS {test_rel} ({entry['reason']})")
        else:
            failures += 1
            cache_updates[test_rel] = None
            emit(f"FAIL {test_rel} ({entry['reason']})")
            if output.strip():
                emit(output.rstrip("\n"))
    if cache_updates:
        try:
            save_cache(cache_path, root, cache_updates)
        except OSError as exc:
            emit(f"warning: could not write test cache: {exc}")
    ran = sum(1 for r in results if r["status"] != "skipped")
    skipped = len(results) - ran
    emit(f"selective: {ran} run, {skipped} skipped, "
         f"{failures} failed")
    return (1 if failures else 0), results


def format_plan(plan):
    lines = []
    for entry in plan:
        verb = "RUN " if entry["action"] == "run" else "SKIP"
        lines.append(f"{verb} {entry['test']} ({entry['reason']})")
    ran = sum(1 for e in plan if e["action"] == "run")
    lines.append(f"selective plan: {ran} run, "
                 f"{len(plan) - ran} skipped")
    return "\n".join(lines)


def selective_main(root, patterns=None, changed=None, list_only=False,
                   as_json=False, cache_path=None, timeout=None,
                   emit=print):
    """CLI entry: plan, optionally list, otherwise run."""
    if cache_path is None:
        cache_path = default_cache_path()
    cache = load_cache(cache_path, root) if changed is None else None
    plan = plan_tests(root, patterns=patterns, changed=changed,
                      cache=cache)
    if list_only:
        if as_json:
            emit(json.dumps({"plan": plan}, indent=1, sort_keys=True))
        else:
            emit(format_plan(plan))
        return 0
    if as_json:
        code, results = run_plan(
            root, plan, cache_path, timeout=timeout,
            emit=lambda _line: None)
        emit(json.dumps({"results": results}, indent=1,
                        sort_keys=True))
        return code
    code, _results = run_plan(root, plan, cache_path, timeout=timeout,
                              emit=emit)
    return code
