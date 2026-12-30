"""Selective test running launcher (the named Python exception).

The implementation is Qasida: ``tools_qasida/selective.fg`` holds
discovery, extraction, fingerprints, the pass cache, plan/run,
and output shaping. This module only builds/caches that program
via the shared bootstrap launcher and forwards root/patterns/
changed/cache/timeout plus environment values Qasida cannot read
itself (home, $QASIDA_TEST_CACHE, Python, root realpath, epoch).
"""
import json
import os
import subprocess
import sys
import threading
import time

from .bootstrap_launcher import cache_dir, cached_binary, raise_stack


def _cache_bin():  # kept for tests/callers of the old launcher
    return cached_binary("selective")

def _argv(root, cmd, args):
    tmp = os.path.join(cache_dir(),
                       f"selective-{os.getpid()}-{threading.get_ident()}")
    return [_cache_bin(), "--root", str(root), "--root-real",
            os.path.realpath(root), "--home", os.path.expanduser("~"),
            "--cache-env", os.environ.get("QASIDA_TEST_CACHE") or "",
            "--python", sys.executable, "--tmp", tmp, "--now",
            str(int(time.time())), "--cmd", cmd, *args]

def _run(root, cmd, args):
    raise_stack()
    proc = subprocess.run(_argv(root, cmd, args), capture_output=True,
                          text=True, check=False)
    if proc.returncode != 0:
        raise OSError(proc.stderr.strip() or
                      f"qasida selective {cmd} failed")
    return proc.stdout

def core_fingerprint(root):
    return _run(root, "core-fingerprint", []).strip()

def extract_dependencies(root, test_rel):
    data = json.loads(_run(root, "extract", ["--test", test_rel]))
    return {"deps": set(data["deps"]), "scopes": set(data["scopes"]),
            "invokes_core": bool(data["invokes_core"])}

def test_fingerprint(root, test_rel, info, core_fp):
    deps, scopes = sorted(info["deps"]), sorted(info["scopes"])
    return _run(root, "test-fingerprint", [
        "--test", test_rel, "--core-fp", core_fp, "--ndeps",
        str(len(deps)), *deps, "--nscopes", str(len(scopes)), *scopes,
        "--invokes", "1" if info["invokes_core"] else "0"]).strip()

def default_cache_path():
    return _run(".", "default-cache-path", []).strip()

def load_cache(cache_path, root):
    return json.loads(_run(root, "load-cache",
                           ["--cache", str(cache_path)]))

def save_cache(cache_path, root, passes):
    args = ["--cache", str(cache_path), "--n", str(len(passes))]
    for rel, fingerprint in passes.items():
        args += [rel, fingerprint or ""]
    _run(root, "save-cache", args)

def plan_tests(root, patterns=None, changed=None, cache=None):
    patterns, changed_list = list(patterns or []), list(changed or [])
    cache = cache or {}
    args = ["--npatterns", str(len(patterns)), *patterns,
            "--changed-mode", "1" if changed is not None else "0",
            "--nchanged", str(len(changed_list)), *changed_list,
            "--ncache", str(len(cache))]
    for rel, fingerprint in cache.items():
        args += [rel, fingerprint]
    return json.loads(_run(root, "plan", args))["plan"]

def selective_main(root, patterns=None, changed=None, list_only=False,
                   as_json=False, cache_path=None, timeout=None,
                   emit=print):
    patterns, changed_list = list(patterns or []), list(changed or [])
    if timeout is not None and not isinstance(timeout, (int, float)):
        raise ValueError("timeout must be a number of seconds")
    args = ["--npatterns", str(len(patterns)), *patterns,
            "--changed-mode", "1" if changed is not None else "0",
            "--nchanged", str(len(changed_list)), *changed_list,
            "--list", "1" if list_only else "0",
            "--json", "1" if as_json else "0",
            "--cache", str(cache_path or ""),
            "--timeout", "" if timeout is None else repr(timeout)]
    try:
        argv = _argv(root, "main", args)
    except OSError as e:
        print(f"qasida selective: {e}", file=sys.stderr)
        return 1
    raise_stack()
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, text=True)
    for line in proc.stdout:
        emit(line.rstrip("\n"))
    return proc.wait()
