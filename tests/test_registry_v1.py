"""Registry server audit fixes (tests/test_registry_v1.py).

End-to-end over real HTTP (http.client) against the server started
in-process on 127.0.0.1 with an ephemeral port (threading, no shell),
plus subprocess checks for the CLI/env behaviour (bad PORT, --token
warning, --host / FORGE_REGISTRY_HOST).

Covers the audit fixes in forge_lang/registry_server.py:
  (a) traversal names -> 400
  (b) symlinked package dir pointing outside the root serves nothing
  (c) auth: wrong/missing token -> 401, right token -> 200
  (d) POST Content-Length: over-cap -> 413, garbage -> 400, missing -> 411
  (e) concurrent double-publish of one version -> exactly one 200 + one 409,
      published files complete (no torn writes)
  (f) GET version returns sha256 hashes matching the files on disk
  (g) default bind is 127.0.0.1; --host / FORGE_REGISTRY_HOST override works
  (h) bad PORT env -> server still starts on 8765
  (i) explicit --token warns on stderr, env token does not
"""

import hashlib
import http.client
import inspect
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from forge_lang.registry_server import (
    MAX_BODY_BYTES,
    make_handler,
    serve,
)

TOKEN = "test-token-123"
AUTH = {"Authorization": f"Bearer {TOKEN}"}

# (name, path) traversal probes — every one must come back 400.
TRAVERSAL_CASES = [
    ("dotdot name", "/api/packages/.."),
    ("encoded dotdot name", "/api/packages/%2e%2e"),
    ("dotdot version", "/api/packages/demo/%2e%2e"),
    ("a/../b segments", "/api/packages/a/../b"),
    ("absolute name", "/api/packages/%2fetc"),
    ("slash in name", "/api/packages/a%2fb"),
    ("dotdot file", "/api/packages/demo/1.0.0/%2e%2e%2fmain.fg"),
    ("absolute file", "/api/packages/demo/1.0.0/%2fetc%2fpasswd"),
]


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def req(port, method, path, body=None, headers=None, host="127.0.0.1"):
    conn = http.client.HTTPConnection(host, port, timeout=10)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


def req_json(port, method, path, obj=None, headers=None, host="127.0.0.1"):
    hdrs = dict(headers or {})
    body = None
    if obj is not None:
        body = json.dumps(obj).encode()
        hdrs["Content-Type"] = "application/json"
    status, raw = req(port, method, path, body=body, headers=hdrs, host=host)
    try:
        parsed = json.loads(raw.decode())
    except (ValueError, UnicodeDecodeError):
        parsed = None
    return status, parsed, raw


def start_server(root, token=TOKEN):
    srv = HTTPServer(("127.0.0.1", 0), make_handler(root, token))
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, port


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def wait_health(port, host="127.0.0.1", timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            status, _ = req(port, "GET", "/health", host=host)
            if status == 200:
                return True
        except OSError:
            time.sleep(0.1)
            continue
        time.sleep(0.1)
    return False


def run_cli(args, env_extra=None, env_remove=()):
    env = dict(os.environ)
    for k in env_remove:
        env.pop(k, None)
    env.update(env_extra or {})
    return subprocess.Popen(
        [sys.executable, "-m", "forge_lang.registry_server"] + args,
        cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def stop_cli(proc):
    try:
        proc.terminate()
        _, err = proc.communicate(timeout=10)
        return err.decode(errors="replace")
    except subprocess.TimeoutExpired:
        proc.kill()
        _, err = proc.communicate(timeout=10)
        return err.decode(errors="replace")


def main():
    failures = []
    with tempfile.TemporaryDirectory() as td:
        root = os.path.join(td, "registry")
        os.makedirs(root)
        srv, port = start_server(root)
        try:
            _run_all(td, root, port, failures)
        finally:
            srv.shutdown()
            srv.server_close()
    if failures:
        print(f"FAILED: {failures}")
        return 1
    print("ALL PASS")
    return 0


def _run_all(td, root, port, failures):
    def fail(name):
        failures.append(name)

    # Seed one good package through the real publish path.
    demo_files = {"main.fg": "fn main() -> int {\n  return 0;\n}\n",
                  "lib.fg": "fn hello() -> int {\n  return 42;\n}\n"}
    status, body, _ = req_json(
        port, "POST", "/api/publish",
        {"name": "demo", "version": "1.0.0", "files": demo_files}, AUTH)
    if not check("seed publish demo@1.0.0", status == 200, f"status={status}"):
        fail("seed publish demo@1.0.0")
        return

    # (a) traversal probes -> 400.
    for name, path in TRAVERSAL_CASES:
        status, _ = req(port, "GET", path)
        if not check(f"traversal {name} -> 400", status == 400,
                     f"status={status}"):
            fail(f"traversal {name}")

    # (b) symlinked package dir pointing outside the root serves nothing.
    outside = os.path.join(td, "outside")
    os.makedirs(os.path.join(outside, "evil", "1.0", "src"))
    with open(os.path.join(outside, "evil", "1.0", "src", "main.fg"), "w") as f:
        f.write("SECRET-NOT-IN-ROOT\n")
    os.symlink(os.path.join(outside, "evil"), os.path.join(root, "evil"))
    for name, path, want in (
            ("symlinked pkg version list", "/api/packages/evil", 400),
            ("symlinked pkg version", "/api/packages/evil/1.0", 400),
            ("symlinked pkg file", "/api/packages/evil/1.0/main.fg", 400)):
        status, _ = req(port, "GET", path)
        if not check(f"{name} -> {want}", status == want, f"status={status}"):
            fail(name)
    # A symlinked file inside a legit package's src is not served either.
    os.symlink(os.path.join(outside, "evil", "1.0", "src", "main.fg"),
               os.path.join(root, "demo", "1.0.0", "src", "evil-link.fg"))
    status, _ = req(port, "GET", "/api/packages/demo/1.0.0/evil-link.fg")
    if not check("symlinked file inside src -> 400", status == 400,
                 f"status={status}"):
        fail("symlinked file inside src")
    os.unlink(os.path.join(root, "demo", "1.0.0", "src", "evil-link.fg"))
    # The legit package still serves fine after the symlink probes.
    status, raw = req(port, "GET", "/api/packages/demo/1.0.0/main.fg")
    if not check("legit file still serves", status == 200 and
                 raw.decode() == demo_files["main.fg"], f"status={status}"):
        fail("legit file still serves")

    # (c) auth: missing/wrong token -> 401, right token -> 200.
    status, _, _ = req_json(
        port, "POST", "/api/publish",
        {"name": "demo", "version": "1.0.1", "files": demo_files})
    if not check("publish without token -> 401", status == 401,
                 f"status={status}"):
        fail("publish without token")
    status, _, _ = req_json(
        port, "POST", "/api/publish",
        {"name": "demo", "version": "1.0.1", "files": demo_files},
        {"Authorization": "Bearer wrong"})
    if not check("publish wrong token -> 401", status == 401,
                 f"status={status}"):
        fail("publish wrong token")
    status, _, _ = req_json(
        port, "POST", "/api/publish",
        {"name": "demo", "version": "1.0.1", "files": demo_files}, AUTH)
    if not check("publish right token -> 200", status == 200,
                 f"status={status}"):
        fail("publish right token")

    # (d) Content-Length handling.
    status, _ = req(port, "POST", "/api/publish", body=b"x", headers={
        **AUTH, "Content-Length": str(MAX_BODY_BYTES + 1),
        "Content-Type": "application/json"})
    if not check("over-cap Content-Length -> 413", status == 413,
                 f"status={status}"):
        fail("over-cap Content-Length")
    status, _ = req(port, "POST", "/api/publish", body=b"{}", headers={
        **AUTH, "Content-Length": "abc",
        "Content-Type": "application/json"})
    if not check("garbage Content-Length -> 400", status == 400,
                 f"status={status}"):
        fail("garbage Content-Length")
    # Missing Content-Length: http.client auto-adds "Content-Length: 0"
    # for a POST, so send a truly header-less request on a raw socket.
    s = socket.create_connection(("127.0.0.1", port), timeout=10)
    try:
        s.sendall(b"POST /api/publish HTTP/1.1\r\nHost: x\r\n"
                  b"Authorization: Bearer " + TOKEN.encode() +
                  b"\r\nConnection: close\r\n\r\n")
        raw = b""
        while True:
            chunk = s.recv(4096)
            if not chunk:
                break
            raw += chunk
    finally:
        s.close()
    status = int(raw.split(b" ", 2)[1])
    if not check("missing Content-Length -> 411", status == 411,
                 f"status={status}"):
        fail("missing Content-Length")

    # (e) concurrent double-publish of the same version: one 200, one 409.
    big = "fn big() -> int {\n" + "  // padding line\n" * 8000 + "  return 7;\n}\n"
    race_files = {"main.fg": big, "lib.fg": "fn x() -> int {\n  return 1;\n}\n"}
    results = []

    def _publish_once():
        s, _, _ = req_json(
            port, "POST", "/api/publish",
            {"name": "race", "version": "1.0.0", "files": race_files}, AUTH)
        results.append(s)

    threads = [threading.Thread(target=_publish_once) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ok = sorted(results) == [200, 409]
    if not check("concurrent double-publish -> one 200 + one 409", ok,
                 f"statuses={sorted(results)}"):
        fail("concurrent double-publish")
    else:
        # Published files must be complete, not torn.
        good = True
        for fname, want in race_files.items():
            status, raw = req(port, "GET", f"/api/packages/race/1.0.0/{fname}")
            if status != 200 or raw.decode() != want:
                good = False
        if not check("double-published files complete", good):
            fail("double-published files complete")

    # (f) GET version returns sha256 hashes matching the files on disk.
    status, body, _ = req_json(port, "GET", "/api/packages/demo/1.0.0")
    hashes_ok = False
    if status == 200 and body is not None:
        want_hashes = {}
        for fname, text in demo_files.items():
            want_hashes[fname] = hashlib.sha256(text.encode()).hexdigest()
        hashes_ok = (body.get("files") == sorted(demo_files)
                     and body.get("hashes") == want_hashes)
    if not check("GET version hashes match disk", hashes_ok,
                 f"status={status} body={body}"):
        fail("GET version hashes")

    # (g) default bind is 127.0.0.1; --host / FORGE_REGISTRY_HOST override.
    default_host = inspect.signature(serve).parameters["host"].default
    if not check("serve() default host is 127.0.0.1",
                 default_host == "127.0.0.1", f"default={default_host!r}"):
        fail("serve() default host")
    port2 = free_port()
    t = threading.Thread(target=serve, args=(os.path.join(td, "r2"), port2),
                         daemon=True)
    t.start()
    if not check("serve() with defaults listens on 127.0.0.1",
                 wait_health(port2)):
        fail("serve() default bind")
    # --host override: bind 127.0.0.2, reachable there, not on 127.0.0.1.
    port3 = free_port()
    proc = run_cli(["--dir", os.path.join(td, "r3"), "--port", str(port3),
                    "--host", "127.0.0.2"],
                   env_remove=("FORGE_REGISTRY_HOST", "FORGE_REGISTRY_TOKEN"))
    try:
        up = wait_health(port3, host="127.0.0.2")
        down = True
        try:
            req(port3, "GET", "/health", host="127.0.0.1")
        except OSError:
            down = True
        else:
            down = False
        if not check("--host 127.0.0.2 reachable there, not on 127.0.0.1",
                     up and down, f"up={up} down={down}"):
            fail("--host override")
    finally:
        stop_cli(proc)
    # FORGE_REGISTRY_HOST env override (no --host flag).
    port4 = free_port()
    proc = run_cli(["--dir", os.path.join(td, "r4"), "--port", str(port4)],
                   env_extra={"FORGE_REGISTRY_HOST": "127.0.0.2"},
                   env_remove=("FORGE_REGISTRY_TOKEN",))
    try:
        up = wait_health(port4, host="127.0.0.2")
        if not check("FORGE_REGISTRY_HOST=127.0.0.2 binds there", up):
            fail("FORGE_REGISTRY_HOST override")
    finally:
        stop_cli(proc)

    # (h) bad PORT env -> server still starts on 8765.
    # Probe with SO_REUSEADDR: a previous run's health-check sockets
    # can linger in TIME_WAIT and a plain bind would wrongly report
    # the port busy; a genuinely listening server still blocks this.
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind(("127.0.0.1", 8765))
        port_free = True
    except OSError:
        port_free = False
    finally:
        s.close()
    if not port_free:
        if not check("bad PORT: 8765 free for the test", False,
                     "port 8765 already in use"):
            fail("bad PORT env (8765 busy)")
    else:
        proc = run_cli(["--dir", os.path.join(td, "r5")],
                       env_extra={"PORT": "not-a-port"},
                       env_remove=("FORGE_REGISTRY_TOKEN",
                                   "FORGE_REGISTRY_HOST"))
        try:
            up = wait_health(8765)
            if not check("bad PORT env -> still serves on 8765", up):
                fail("bad PORT env")
        finally:
            err = stop_cli(proc)
        if not check("bad PORT env -> stderr warning",
                     "bad PORT" in err, err.strip().splitlines()[-1:] and
                     err.strip().splitlines()[-1] or err[:120]):
            fail("bad PORT warning")

    # (i) explicit --token warns on stderr; env token does not.
    port6 = free_port()
    proc = run_cli(["--dir", os.path.join(td, "r6"), "--port", str(port6),
                    "--token", "secret"],
                   env_remove=("FORGE_REGISTRY_TOKEN",
                               "FORGE_REGISTRY_HOST"))
    try:
        wait_health(port6)
    finally:
        err = stop_cli(proc)
    if not check("explicit --token warns on stderr",
                 "token on the command line is visible in process lists" in err,
                 err[:160]):
        fail("explicit --token warning")
    port7 = free_port()
    proc = run_cli(["--dir", os.path.join(td, "r7"), "--port", str(port7)],
                   env_extra={"FORGE_REGISTRY_TOKEN": "secret"},
                   env_remove=("FORGE_REGISTRY_HOST",))
    try:
        wait_health(port7)
    finally:
        err = stop_cli(proc)
    if not check("env token does not warn",
                 "token on the command line" not in err, err[:160]):
        fail("env token silence")


if __name__ == "__main__":
    sys.exit(main())
