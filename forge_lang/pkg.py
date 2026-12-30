"""`qasida pkg` launcher (the named Python exception).

The implementation is Qasida: ``tools_qasida/pkg.fg`` holds
init/add/list/publish/lock/verify, the local registry, the
remote/static registry client (URL/token guards, body cap,
hash verification), build/run/test/serve delegation, and all
usage/error text. This module has no package logic; it builds
and caches that program via the shared bootstrap launcher and
forwards argv, the package directory, and the environment
values Qasida cannot read itself (no getenv builtin): the
registry dir/host and, through a 0600 scratch file that is
deleted afterwards, the registry token.
"""

import json
import os
import shutil
import subprocess
import sys
import threading

from .bootstrap_launcher import cache_dir, cached_binary, raise_stack
from .errors import ForgeError

HERE = os.path.dirname(os.path.abspath(__file__))
_SCRATCH = (".token", ".body", ".status", ".curlerr", ".curlcfg",
            ".req", ".build-out", ".test-out", ".test-err",
            ".serve-token", "-stage")


def _cache_bin():  # kept for tests/callers of the old launcher
    return cached_binary("pkg")


def _cleanup(tmp):
    for suffix in _SCRATCH:
        path = tmp + suffix
        try:
            if os.path.isdir(path):
                shutil.rmtree(path, ignore_errors=True)
            else:
                os.unlink(path)
        except OSError:
            pass


def _run(argv, forge_path, cwd, token=None, capture=False):
    """Forward one pkg invocation to the Qasida program.

    token=None forwards FORGE_REGISTRY_TOKEN from the
    environment; an explicit string (possibly empty) is used
    as-is. Returns (returncode, stdout, stderr, tmp_prefix);
    the caller owns scratch cleanup via _cleanup(tmp_prefix).
    Text is empty unless capture was requested.
    """
    tmp = os.path.join(
        cache_dir(), f"pkg-{os.getpid()}-{threading.get_ident()}")
    try:
        binary = cached_binary("pkg")
    except OSError as e:
        print(f"qasida pkg: {e}", file=sys.stderr)
        return 1, "", "", tmp
    if token is None:
        token = os.environ.get("FORGE_REGISTRY_TOKEN") or ""
    fd = os.open(tmp + ".token",
                 os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, token.encode())
    finally:
        os.close(fd)
    cmd = [binary, "--cwd", os.path.abspath(cwd),
           "--home", os.path.expanduser("~"), "--tmp", tmp,
           "--registry", os.environ.get("FORGE_REGISTRY") or "",
           "--reg-host",
           os.environ.get("FORGE_REGISTRY_HOST") or "",
           "--token-file", tmp + ".token",
           "--python", sys.executable,
           "--python-path", os.path.dirname(HERE),
           "--forge-path", forge_path, "--", *argv]
    raise_stack()
    proc = subprocess.run(cmd, capture_output=capture,
                          text=capture, check=False)
    return proc.returncode, proc.stdout or "", proc.stderr or "", tmp


def dispatch(argv, forge_path, cwd):
    """Run `qasida pkg <argv...>` in cwd; return its exit code."""
    argv = list(argv)
    # Capture-and-reprint when sys.stdout has no real file
    # descriptor (an in-process caller redirecting it, e.g.
    # tests), so that caller still sees the output; a real
    # terminal or pipe streams directly, which the blocking
    # registry server and interactive `pkg run` need.
    try:
        sys.stdout.fileno()
        capture = False
    except (AttributeError, OSError, ValueError):
        capture = True
    rc, out, err, tmp = _run(argv, forge_path, cwd,
                             capture=capture)
    try:
        if capture:
            sys.stdout.write(out)
            sys.stderr.write(err)
        return rc
    finally:
        _cleanup(tmp)


def cmd_init(cwd, name, lib=False):
    """Create a package skeleton in cwd (never overwrites)."""
    argv = ["__init", name or "", "1" if lib else "0"]
    return dispatch(argv, os.path.join(HERE, "cli.py"), cwd)


def _http_json(url, method="GET", body=None, token=None):
    """One registry HTTP request; returns (status, text).

    Compatibility shim for existing callers/tests: the scheme
    and token-over-cleartext guards, the 10 MB cap, and the
    transport all live in tools_qasida/pkg.fg. Raises
    ForgeError on a guard violation or unreachable host.
    """
    tmp_req = os.path.join(
        cache_dir(),
        f"pkg-{os.getpid()}-{threading.get_ident()}.http-req")
    body_file = ""
    if body is not None:
        with open(tmp_req, "w", encoding="utf-8") as f:
            f.write(json.dumps(body))
        body_file = tmp_req
    try:
        rc, out, err, tmp = _run(
            ["__http_json", method, url, body_file],
            os.path.join(HERE, "cli.py"), os.getcwd(),
            token=token or "", capture=True)
        try:
            if rc != 0:
                raise ForgeError(err.strip())
            with open(tmp + ".body", "rb") as f:
                raw = f.read()
            return int(out.strip()), raw.decode()
        finally:
            _cleanup(tmp)
    finally:
        try:
            os.unlink(tmp_req)
        except OSError:
            pass
