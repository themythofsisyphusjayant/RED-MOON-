"""User-program tests launcher (the named Python exception).

The implementation is Qasida: ``tools_qasida/user_tests.fg``
holds discovery, harness generation, compiling/running each
test, property shrink reporting, replay tokens, the content
fingerprint, the selective pass-cache decision, and text/JSON
reporting. This module only builds/caches that program via
the shared bootstrap launcher and forwards the path (as
given, absolute, realpath), repo root, cwd, stdlib dir, the
tool's own path, a tmp prefix, the Python executable, and
the run options; a QERR reply becomes ForgeError.
"""
import json
import os
import subprocess
import sys
import threading

from .bootstrap_launcher import cache_dir, cached_binary, raise_stack
from .errors import ForgeError

HERE = os.path.dirname(os.path.abspath(__file__))

def _argv(path, root, cmd, args):
    tmp = os.path.join(cache_dir(),
                       f"user-tests-{os.getpid()}-{threading.get_ident()}")
    return [cached_binary("user_tests"), "--root", str(root),
            "--python", sys.executable, "--cwd", os.getcwd(),
            "--tmp", tmp, "--stdlib", os.path.join(HERE, "stdlib"),
            "--self", os.path.join(HERE, "tools_qasida", "user_tests.fg"),
            "--path", str(path), "--path-abs", os.path.abspath(path),
            "--path-real", os.path.realpath(path), "--cmd", cmd, *args]

def _raise_qerr(stderr):
    for line in stderr.splitlines():
        if line.startswith("QERR\t"):
            _, line_no, col, message = line.split("\t", 3)
            raise ForgeError(message, int(line_no), int(col))
    raise ForgeError(stderr.strip() or "qasida user tests failed")

def discover(source, file_label="<file>"):
    """test_*/prop_* functions defined in this source, in order."""
    tmp = os.path.join(cache_dir(),
                       f"user-tests-src-{os.getpid()}-{threading.get_ident()}.fg")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(source)
    try:
        raise_stack()
        proc = subprocess.run(
            _argv(tmp, os.path.dirname(HERE), "discover",
                  ["--label", file_label]),
            capture_output=True, text=True, check=False)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    if proc.returncode == 3:
        _raise_qerr(proc.stderr)
    if proc.returncode != 0:
        raise OSError(proc.stderr.strip()
                      or "qasida user tests discover failed")
    return json.loads(proc.stdout)

def run_user_tests(path, repo_root, seed=17, trials=200, lo=0, hi=1000,
                   as_json=False, cache_path=None, use_cache=True,
                   timeout=None, replay_token=None, list_only=False,
                   emit=print):
    """Run test_*/prop_* in `path`; returns process exit code."""
    args = ["--seed", str(seed), "--trials", str(trials),
            "--lo", str(lo), "--hi", str(hi),
            "--json", "1" if as_json else "0",
            "--cache", str(cache_path or ""),
            "--use-cache", "1" if use_cache else "0",
            "--timeout", "" if timeout is None else repr(timeout),
            "--replay", replay_token or "",
            "--list", "1" if list_only else "0"]
    raise_stack()
    proc = subprocess.Popen(_argv(path, repo_root, "run", args),
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    out, err = proc.communicate()
    for line in out.splitlines():
        emit(line)
    if proc.returncode == 3:
        _raise_qerr(err)
    if err.strip():
        print(err.rstrip("\n"), file=sys.stderr)
    return proc.returncode
