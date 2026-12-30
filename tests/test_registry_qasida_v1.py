"""Own test: Qasida registry server parity.

The registry implementation lives in
forge_lang/tools_qasida/registry_server.fg; this is the
minimal harness exception. It checks the Python side is a
thin transport/launcher, drives the real HTTP server
(make_handler on an ephemeral loopback port) through
publish/auth/hash/traversal behaviour, then builds and runs
tests/registry_parity.fg (the Qasida-side parity test).

Run: python3 tests/test_registry_qasida_v1.py
"""

import hashlib
import http.client
import inspect
import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import HTTPServer

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from forge_lang import registry_server as reg
from forge_lang.bootstrap_launcher import cached_binary

PASS = 0
FAIL = 0
TOKEN = "test-token-123"
AUTH = {"Authorization": f"Bearer {TOKEN}",
        "Content-Type": "application/json"}


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS {name}")
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def req(port, method, path, obj=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port,
                                      timeout=30)
    try:
        body = json.dumps(obj).encode() if obj is not None else None
        conn.request(method, path, body=body,
                     headers=headers or {})
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


def main():
    fg = os.path.join(REPO, "forge_lang", "tools_qasida",
                      "registry_server.fg")
    check("registry_server.fg exists", os.path.isfile(fg))
    with open(os.path.join(REPO, "forge_lang",
                           "registry_server.py")) as f:
        launcher = f.read()
    check("registry_server.py is a thin transport",
          len(launcher.splitlines()) < 180
          and "tools_qasida/registry_server.fg" in launcher
          and "bootstrap_launcher" in launcher,
          f"{len(launcher.splitlines())} lines")
    check("serve() default host is loopback",
          inspect.signature(reg.serve).parameters["host"].default
          == "127.0.0.1")
    check("body cap preserved",
          reg.MAX_BODY_BYTES == 10 * 1024 * 1024)

    with tempfile.TemporaryDirectory() as td:
        root = os.path.join(td, "registry")
        os.makedirs(root)
        srv = HTTPServer(("127.0.0.1", 0),
                         reg.make_handler(root, TOKEN))
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever,
                         daemon=True).start()
        try:
            status, raw = req(port, "GET", "/health")
            check("health", status == 200 and json.loads(raw)
                  == {"ok": True, "service": "qasida-registry"})
            files = {"main.fg": "fn main() -> int {\n"
                                "  return 0;\n}\n"}
            status, _ = req(port, "POST", "/api/publish",
                            {"name": "demo", "version": "1.0.0",
                             "files": files})
            check("publish without token 401", status == 401)
            status, raw = req(port, "POST", "/api/publish",
                              {"name": "demo", "version": "1.0.0",
                               "files": files}, AUTH)
            check("publish with token", status == 200
                  and json.loads(raw)["ok"] is True)
            status, _ = req(port, "POST", "/api/publish",
                            {"name": "demo", "version": "1.0.0",
                             "files": files}, AUTH)
            check("re-publish 409", status == 409)
            status, raw = req(port, "GET",
                              "/api/packages/demo/1.0.0")
            body = json.loads(raw)
            want = hashlib.sha256(
                files["main.fg"].encode()).hexdigest()
            check("version hashes match",
                  status == 200 and body["files"] == ["main.fg"]
                  and body["hashes"] == {"main.fg": want})
            status, raw = req(
                port, "GET", "/api/packages/demo/1.0.0/main.fg")
            check("file raw byte-exact", status == 200
                  and raw.decode() == files["main.fg"])
            status, _ = req(port, "GET", "/api/packages/%2e%2e")
            check("traversal 400", status == 400)
            # Tamper on disk: served hash must change.
            with open(os.path.join(root, "demo", "1.0.0", "src",
                                   "main.fg"), "w") as f:
                f.write("tampered\n")
            status, raw = req(port, "GET",
                              "/api/packages/demo/1.0.0")
            check("tamper changes served hash",
                  json.loads(raw)["hashes"]["main.fg"] != want)
        finally:
            srv.shutdown()
            srv.server_close()

        # Qasida-side parity test.
        parity_tmp = os.path.join(td, "parity")
        os.makedirs(parity_tmp)
        proc = subprocess.run(
            [sys.executable, os.path.join(REPO, "forge.py"),
             "--python", "run",
             os.path.join(REPO, "tests", "registry_parity.fg"),
             "--", cached_binary("registry_server"), parity_tmp],
            cwd=REPO, capture_output=True, text=True, check=False)
        check("registry_parity.fg passes",
              proc.returncode == 0,
              proc.stdout[-1200:] + proc.stderr[-1200:])

    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
