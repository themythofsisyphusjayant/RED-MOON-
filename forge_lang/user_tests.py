"""User-program tests (`qasida test <file.fg>`, v1).

Discovers `test_*` / `prop_*` functions defined in a user program
and runs them, integrating the pieces that already existed
separately: propcheck_run.fg (seeded trials + binary shrinking),
replay_token.py (copy-pasteable failure tokens), and the selective
pass cache from selective_tests.py (an unchanged all-pass file is
not recompiled or rerun).

Conventions:
  fn test_name() -> bool        passes when it returns true
  fn test_name() -> int         passes when it returns 0
  fn test_name()                passes when it returns (assert
                                failures abort that test only;
                                each test runs in its own process)
  fn prop_name(x: int) -> bool  property over [lo, hi], seeded
  fn prop_name(a: int, b: int) -> bool
                                pair property over [lo, hi]^2

A failing one-argument property is shrunk by propcheck_run's
binary shrink to a minimal failing case and reported with a
replay token; `qasida test <file.fg> --replay <token>` re-checks
every one-argument property at the token's minimal case, and
`qasida replay <token>` regenerates the original case list.

V1 limits, honestly: int properties only; shrinking assumes a
threshold-like property (passing below the boundary, failing at
and above it) -- the shrunk case always still fails, but for a
non-monotonic property it may not be the global minimum. Pair
properties shrink by decrement and get no replay token (the token
format encodes one minimal int). The user's `main`, if any, is
renamed out of the way and not run; tests must not call `main`.
Only all-pass runs are cached, keyed by a fingerprint of the
file, its transitive imports, the run parameters, and the core
compiler fingerprint, so any change reruns.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time

from forge_lang.errors import ForgeError
from forge_lang.replay_token import make_token, parse_token

_IMPORT_RE = re.compile(r'import\s+"([^"]+)"\s*;')
_MAIN_RE = re.compile(r'(?m)^(\s*fn\s+)main(\s*\()')


def discover(source, file_label="<file>"):
    """test_*/prop_* functions defined in this source, in order.

    Returns [{"name", "kind", "arity", "ret"}]. A test_*/prop_*
    function with an unsupported signature is an error naming the
    supported shapes, never silently skipped.
    """
    from forge_lang.parser import parse
    prog = parse(source)
    out = []
    for fn in prog.funcs:
        if not (fn.name.startswith("test_")
                or fn.name.startswith("prop_")):
            continue
        if fn.is_extern or fn.type_params:
            raise ForgeError(
                f"{file_label}: {fn.name} cannot be a test/property "
                "(extern or generic)", fn.line, fn.col)
        params = [p[1] for p in fn.params]
        if fn.name.startswith("test_"):
            if params or fn.ret not in ("bool", "int", "void"):
                raise ForgeError(
                    f"{file_label}: {fn.name} must be "
                    "fn test_x() -> bool, -> int (0 passes), or "
                    f"fn test_x(); got params={params} ret={fn.ret}",
                    fn.line, fn.col)
            out.append({"name": fn.name, "kind": "test",
                        "arity": 0, "ret": fn.ret})
        else:
            if fn.ret != "bool" or params not in (["int"],
                                                  ["int", "int"]):
                raise ForgeError(
                    f"{file_label}: {fn.name} must be "
                    "fn prop_x(x: int) -> bool or "
                    "fn prop_x(a: int, b: int) -> bool; got "
                    f"params={params} ret={fn.ret}",
                    fn.line, fn.col)
            out.append({"name": fn.name, "kind": "prop",
                        "arity": len(params), "ret": fn.ret})
    return out


def _harness_source(source, user_dir, tests, seed, trials, lo, hi,
                    replay_minimal=None):
    """User source (main renamed, local imports absolutised) plus a
    generated main that runs the one test named in args()[0] and
    prints one QTEST result line."""
    def absolutise(match):
        imp = match.group(1)
        local = os.path.join(user_dir, imp)
        if os.path.isfile(local):
            return f'import "{os.path.abspath(local)}";'
        return match.group(0)
    body = _IMPORT_RE.sub(absolutise, source)
    body = _MAIN_RE.sub(r"\1__qasida_user_main\2", body, count=1)
    lines = []
    if any(t["kind"] == "prop" for t in tests) \
            and "propcheck_run.fg" not in source:
        lines.append('import "propcheck_run.fg";')
    lines.append(body)
    lines.append("fn main() -> int {")
    lines.append("    let a: [str] = args();")
    lines.append('    if len(a) < 1 { return 2; }')
    for t in tests:
        name = t["name"]
        lines.append(f'    if a[0] == "{name}" {{')
        if replay_minimal is not None:
            if t["kind"] == "prop" and t["arity"] == 1:
                lines.append(
                    f"        if {name}({replay_minimal}) {{")
                lines.append(
                    f'            println("QTEST", "{name}", 1);')
                lines.append("        } else {")
                lines.append(
                    f'            println("QTEST", "{name}", 0);')
                lines.append("        }")
            else:
                lines.append(
                    f'        println("QTEST", "{name}", 2);')
        elif t["kind"] == "test" and t["ret"] == "bool":
            lines.append(f"        if {name}() {{")
            lines.append(f'            println("QTEST", "{name}", 1);')
            lines.append("        } else {")
            lines.append(f'            println("QTEST", "{name}", 0);')
            lines.append("        }")
        elif t["kind"] == "test" and t["ret"] == "int":
            lines.append(f"        let r: int = {name}();")
            lines.append(
                f'        println("QTEST", "{name}", r);')
        elif t["kind"] == "test":
            lines.append(f"        {name}();")
            lines.append(f'        println("QTEST", "{name}", 1);')
        elif t["arity"] == 1:
            lines.append(
                f"        let r: PropResult = pc_for_all_int("
                f"{seed}, {trials}, {lo}, {hi}, {name});")
            lines.append("        if r.passed {")
            lines.append(
                f'            println("QTEST", "{name}", 1, '
                "r.trials, 0, 0, 0);")
            lines.append("        } else {")
            lines.append(
                f'            println("QTEST", "{name}", 0, '
                "r.trials, r.raw_fail, r.shrunk_fail, "
                "r.shrink_steps);")
            lines.append("        }")
        else:
            lines.append(
                f"        let r: [int] = pc_for_all_pair("
                f"{seed}, {trials}, {lo}, {hi}, {name});")
            lines.append(
                f'        println("QTEST", "{name}", r[0], r[1], '
                "r[2], r[3], r[4], r[5]);")
        lines.append("        return 0;")
        lines.append("    }")
    lines.append("    return 2;")
    lines.append("}")
    return "\n".join(lines) + "\n"


def _fingerprint(path, source, seed, trials, lo, hi, repo_root):
    """Content fingerprint: file + transitive imports + params +
    core compiler (selective_tests.core_fingerprint)."""
    from forge_lang.selective_tests import core_fingerprint
    hasher = hashlib.sha256()
    hasher.update(f"user-test v1 seed={seed} trials={trials} "
                  f"lo={lo} hi={hi}\0".encode())
    seen = set()
    queue = [(os.path.abspath(path), source)]
    stdlib = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "stdlib")
    while queue:
        file_path, text = queue.pop()
        real = os.path.realpath(file_path)
        if real in seen:
            continue
        seen.add(real)
        hasher.update(real.encode() + b"\0")
        hasher.update(text.encode() + b"\0")
        for imp in _IMPORT_RE.findall(text):
            for cand in (os.path.join(os.path.dirname(real), imp),
                         os.path.join(os.getcwd(), imp),
                         os.path.join(stdlib, os.path.basename(imp))):
                if os.path.isfile(cand):
                    with open(cand, encoding="utf-8",
                              errors="replace") as fh:
                        queue.append((cand, fh.read()))
                    break
    pc = os.path.join(stdlib, "propcheck_run.fg")
    if os.path.isfile(pc) and os.path.realpath(pc) not in seen:
        with open(pc, "rb") as fh:
            hasher.update(fh.read())
    hasher.update(core_fingerprint(repo_root).encode())
    return hasher.hexdigest()


def _compile_harness(harness, td):
    from forge_lang.compiler import _cc_flags, _compile_c, compile_file
    src = os.path.join(td, "qasida_user_tests.fg")
    with open(src, "w", encoding="utf-8") as fh:
        fh.write(harness)
    c_source, _ = compile_file(src, mode="safe")
    c_path = os.path.join(td, "prog.c")
    exe = os.path.join(td, "prog")
    with open(c_path, "w", encoding="utf-8") as fh:
        fh.write(c_source)
    _compile_c(_cc_flags("safe"), exe, c_path)
    return exe


def _run_one(exe, test, timeout):
    try:
        proc = subprocess.run([exe, test["name"]], capture_output=True,
                              text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return None, f"timed out after {timeout}s"
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0] == "QTEST" \
                and parts[1] == test["name"]:
            return [int(p) for p in parts[2:]], proc.stderr.strip()
    detail = (proc.stderr.strip() or proc.stdout.strip()
              or f"exit {proc.returncode}")
    return None, detail.splitlines()[-1] if detail else "crashed"


def run_user_tests(path, repo_root, seed=17, trials=200, lo=0, hi=1000,
                   as_json=False, cache_path=None, use_cache=True,
                   timeout=None, replay_token=None, list_only=False,
                   emit=print):
    """Run test_*/prop_* in `path`; returns process exit code."""
    if hi < lo:
        raise ForgeError(f"--hi {hi} is below --lo {lo}")
    if trials < 1:
        raise ForgeError("--trials must be at least 1")
    with open(path, encoding="utf-8") as fh:
        source = fh.read()
    tests = discover(source, path)
    if list_only:
        if as_json:
            emit(json.dumps({"file": path, "tests": tests}, indent=2))
        else:
            for t in tests:
                emit(f"{t['kind']} {t['name']}")
            emit(f"{len(tests)} test(s) discovered in {path}")
        return 0 if tests else 1
    if not tests:
        msg = (f"no test_*/prop_* functions found in {path} "
               "(define fn test_x() -> bool or "
               "fn prop_x(x: int) -> bool)")
        if as_json:
            emit(json.dumps({"file": path, "ok": False, "error": msg,
                             "results": []}, indent=2))
        else:
            print(f"qasida: {msg}", file=sys.stderr)
        return 1

    replay_minimal = None
    if replay_token:
        try:
            fields = parse_token(replay_token)
        except ValueError as exc:
            raise ForgeError(str(exc))
        replay_minimal = fields["minimal"]
        seed, trials = fields["seed"], fields["count"]
        lo, hi = fields["lo"], fields["hi"]
        use_cache = False

    from forge_lang.selective_tests import default_cache_path, load_cache, save_cache
    if cache_path is None:
        cache_path = default_cache_path()
    cache_root = os.path.dirname(os.path.abspath(path))
    cache_key = f"user-test:{os.path.basename(path)}"
    fingerprint = None
    if use_cache:
        fingerprint = _fingerprint(path, source, seed, trials, lo, hi,
                                   repo_root)
        cached = load_cache(cache_path, cache_root)
        if cached.get(cache_key) == fingerprint:
            results = [_result(t, True, trials if t["kind"] == "prop"
                               else None, detail="cached")
                       for t in tests]
            _report(path, results, seed, trials, lo, hi, cached=True,
                    as_json=as_json, emit=emit)
            return 0

    harness = _harness_source(source, cache_root, tests, seed, trials,
                              lo, hi, replay_minimal)
    started = time.time()
    results = []
    with tempfile.TemporaryDirectory(prefix="qasida_user_tests_") as td:
        exe = _compile_harness(harness, td)
        for t in tests:
            nums, detail = _run_one(exe, t, timeout or 60)
            results.append(_interpret(t, nums, detail, seed, trials,
                                      lo, hi, replay_minimal))
    ok = all(r["status"] == "pass" for r in results)
    if use_cache and fingerprint is not None:
        try:
            save_cache(cache_path, cache_root,
                       {cache_key: fingerprint if ok else None})
        except OSError as exc:
            print(f"warning: could not write test cache: {exc}",
                  file=sys.stderr)
    _report(path, results, seed, trials, lo, hi, cached=False,
            as_json=as_json, emit=emit,
            elapsed=time.time() - started,
            replay_minimal=replay_minimal)
    return 0 if ok else 1


def _result(test, passed, trials, raw=None, shrunk=None, steps=None,
            token=None, detail=None):
    return {"name": test["name"], "kind": test["kind"],
            "status": "pass" if passed else "fail",
            "trials": trials, "raw_fail": raw,
            "shrunk_fail": shrunk, "shrink_steps": steps,
            "replay_token": token, "detail": detail}


def _interpret(test, nums, detail, seed, trials, lo, hi,
               replay_minimal):
    if nums is None:
        return _result(test, False, None, detail=detail)
    if replay_minimal is not None:
        if nums[0] == 2:
            return _result(test, True, None,
                           detail="not a one-argument property; "
                                  "replay token does not apply")
        # Reproduced means the property still fails at the minimal.
        return _result(test, nums[0] == 0, trials,
                       shrunk=replay_minimal,
                       detail="replay reproduced the failure"
                       if nums[0] == 0 else
                       "replay did NOT reproduce: property passes "
                       f"at minimal={replay_minimal}")
    if test["kind"] == "test":
        passed = nums[0] == 1 if test["ret"] != "int" else nums[0] == 0
        return _result(test, passed, None,
                       detail=None if passed else
                       (f"returned {nums[0]}" if test["ret"] == "int"
                        else "returned false"))
    if test["arity"] == 1:
        passed, ran, raw, shrunk, steps = nums[:5]
        token = None if passed else make_token(seed, trials, lo, hi,
                                                shrunk)
        return _result(test, bool(passed), ran,
                       raw=None if passed else raw,
                       shrunk=None if passed else shrunk,
                       steps=None if passed else steps, token=token)
    passed, ran, raw_a, raw_b, shrunk_a, shrunk_b = nums[:6]
    return _result(test, bool(passed), ran,
                   raw=None if passed else [raw_a, raw_b],
                   shrunk=None if passed else [shrunk_a, shrunk_b],
                   detail=None if passed else
                   "pair properties get no replay token in v1")


def _report(path, results, seed, trials, lo, hi, cached, as_json, emit,
            elapsed=None, replay_minimal=None):
    passed = sum(1 for r in results if r["status"] == "pass")
    if as_json:
        emit(json.dumps({
            "file": path, "ok": passed == len(results),
            "cached": cached, "seed": seed, "trials": trials,
            "lo": lo, "hi": hi, "passed": passed,
            "failed": len(results) - passed, "results": results,
        }, indent=2))
        return
    for r in results:
        mark = "PASS" if r["status"] == "pass" else "FAIL"
        line = f"{mark} {r['name']}"
        if r["kind"] == "prop" and r["status"] == "pass" \
                and replay_minimal is None:
            line += f" ({r['trials']} trials, seed {seed})"
        if r["shrunk_fail"] is not None and replay_minimal is None:
            line += (f" raw failing case {r['raw_fail']} shrunk to "
                     f"minimal {r['shrunk_fail']}")
            if r["shrink_steps"] is not None:
                line += f" ({r['shrink_steps']} shrink steps)"
        if r["detail"]:
            line += f" [{r['detail']}]"
        emit(line)
        if r["replay_token"]:
            emit(f"  replay: qasida test {path} "
                 f"--replay {r['replay_token']}")
    suffix = " (cached pass, unchanged)" if cached else ""
    if elapsed is not None:
        suffix += f" in {elapsed:.2f}s"
    emit(f"{passed}/{len(results)} passed{suffix}")
