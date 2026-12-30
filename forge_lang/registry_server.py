"""Registry launcher + socket transport (the named exception).

The implementation is Qasida: ``tools_qasida/registry_server.fg``
holds every endpoint (GET /, /health, /api/packages[/<name>
[/<version>[/<file>]]], POST /api/publish), safe-name and
symlink-containment guards, bearer-token auth, Content-Length
rules (411/400/413, 10 MB cap), JSON publish parsing, the
atomic immutable-version claim, and sha256 file hashes. This
module has no registry logic; it accepts connections and
forwards one request at a time to that program, because
Qasida's http_listen binds 0.0.0.0 only (this server must
default to loopback and honour --host) and http_read_request
is a single 8191-byte recv (publish bodies run to 10 MB).

Run:  python3 forge.py pkg serve --dir DIR --port 8765
  or: python3 -m forge_lang.registry_server --dir DIR
      [--port 8765] [--host 127.0.0.1] [--token TOKEN]
PORT / FORGE_REGISTRY_HOST / FORGE_REGISTRY_TOKEN env vars
exist for deploys; CLI flags win. Deploy needs the forge_lang
tree and a C compiler to build the Qasida handler once
(cached); no longer a single standalone file (registry/).
"""

import json
import os
import subprocess
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer

try:
    from .bootstrap_launcher import cached_binary, raise_stack
except ImportError:  # run as a script from the repo root
    sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    from forge_lang.bootstrap_launcher import (
        cached_binary, raise_stack)

# POST bodies are .fg text; 10 MB is far above any real package.
MAX_BODY_BYTES = 10 * 1024 * 1024
_BINARY = None


def _binary():
    global _BINARY
    if _BINARY is None:
        _BINARY = cached_binary("registry_server")
    return _BINARY


def make_handler(root, token=None):
    binary = _binary()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _json(self, obj, code=200):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _handle(self, method):
            # Framing only: read the body when Content-Length
            # is a usable size; the Qasida handler re-checks
            # it and owns every error verdict (auth first).
            raw_clen = self.headers.get("Content-Length")
            body = b""
            if method == "POST" and raw_clen is not None:
                try:
                    size = int(raw_clen)
                except ValueError:
                    size = -1
                if 0 <= size <= MAX_BODY_BYTES:
                    body = self.rfile.read(size)
            with tempfile.TemporaryDirectory() as td:
                paths = {}
                for name, data in (
                        ("token", (token or "").encode()),
                        ("auth", (self.headers.get(
                            "Authorization") or "").encode()),
                        ("body", body)):
                    paths[name] = os.path.join(td, name)
                    fd = os.open(paths[name],
                                 os.O_WRONLY | os.O_CREAT, 0o600)
                    try:
                        os.write(fd, data)
                    finally:
                        os.close(fd)
                resp_file = os.path.join(td, "resp")
                raise_stack()
                proc = subprocess.run(
                    [binary, "handle", "--root", root,
                     "--cwd", os.getcwd(), "--method", method,
                     "--path", self.path,
                     "--has-token", "0" if token is None else "1",
                     "--token-file", paths["token"],
                     "--auth-file", paths["auth"],
                     "--has-clen",
                     "0" if raw_clen is None else "1",
                     "--clen", raw_clen or "",
                     "--body-file", paths["body"],
                     "--resp-file", resp_file],
                    capture_output=True, text=True, check=False)
                status, ctype, payload = 500, "application/json", \
                    b'{"error": "internal"}'
                lines = proc.stdout.strip().splitlines()
                if proc.returncode == 0 and lines:
                    head = lines[-1].split(" ", 1)
                    if len(head) == 2 and head[0].isdigit() \
                            and os.path.isfile(resp_file):
                        status, ctype = int(head[0]), head[1]
                        with open(resp_file, "rb") as f:
                            payload = f.read()
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

    return Handler


def serve(root, port, token=None, host="127.0.0.1"):
    os.makedirs(root, exist_ok=True)
    server = HTTPServer((host, port), make_handler(root, token))
    print(f"forge registry serving {root} on {host}:{port} "
          f"(auth={'on' if token else 'off'})", flush=True)
    server.serve_forever()


def _port_from_env():
    raw = os.environ.get("PORT", "8765")
    try:
        return int(raw)
    except ValueError:
        print(f"registry: bad PORT {raw!r}, falling back to 8765",
              file=sys.stderr)
        return 8765


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--dir",
                    default=os.path.expanduser(
                        "~/.forge_registry_server"))
    ap.add_argument("--port", type=int, default=_port_from_env())
    ap.add_argument("--host", default=os.environ.get(
        "FORGE_REGISTRY_HOST", "127.0.0.1"))
    # Default None so an explicit --token can be told apart
    # from one read from the environment.
    ap.add_argument("--token", default=None)
    args = ap.parse_args()
    token = args.token
    if token is not None:
        print("warning: token on the command line is visible in "
              "process lists; prefer FORGE_REGISTRY_TOKEN",
              file=sys.stderr)
    else:
        token = os.environ.get("FORGE_REGISTRY_TOKEN")
    serve(args.dir, args.port, token=token, host=args.host)
