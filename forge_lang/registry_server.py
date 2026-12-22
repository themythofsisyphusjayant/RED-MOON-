"""Forge hosted registry server (dynamic, with optional auth).

Run:  python3 forge.py pkg serve --dir DIR --port 8765 [--token TOKEN]
  or: python3 -m forge_lang.registry_server --dir DIR --port 8765

Endpoints (all JSON unless noted):
  GET  /api/packages                        -> {"packages": [{name, versions}]}
  GET  /api/packages/<name>                 -> {"versions": [...]}
  GET  /api/packages/<name>/<version>       -> {"name":..., "version":..., "files": [...], "hashes": {file: sha256}}
  GET  /api/packages/<name>/<version>/<file> -> raw .fg text
  POST /api/publish  {"name":..., "version":..., "files": {name: text}}
       -> {"ok": true, "name":..., "version":...}
       (with --token, requires header "Authorization: Bearer <token>";
        without it, publishing is rejected with 401. Publishing an
        existing name@version is rejected with 409, so a published
        version is immutable — publish a new version instead.)

Security notes:
  - Names, versions and file names must pass safe_name (no ".."
    component, no empty or absolute segments) and every
    user-controlled path is checked with _contained() so the
    resolved path stays inside the registry root even if a
    symlink points outside it.
  - Auth uses hmac.compare_digest. POST bodies are capped at
    10 MB. Publishes claim the version directory with os.mkdir
    (atomic: exactly one of two concurrent publishes wins) and
    write each file via a temp file + os.replace, so a failed
    publish leaves nothing behind.
  - Default bind is 127.0.0.1 (loopback). Pass --host 0.0.0.0
    (or FORGE_REGISTRY_HOST=0.0.0.0) only when the server must
    be reachable from other machines, behind HTTPS.

Deploy: this server is a single file with no dependencies, so it
runs anywhere Python runs. See registry/Dockerfile and
registry/README.md for a one-command Docker deploy and for
Render/Fly/VPS instructions. Central hosting still needs a host
you control — this repo provides the server and the deploy
files, not the host itself. Clients are `qasida pkg
publish-remote` and `qasida pkg add-remote` in pkg.py.
"""

import hashlib
import hmac
import json
import os
import re
import shutil
import tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import unquote, urlparse

# POST bodies are .fg text; 10 MB is far above any real package.
MAX_BODY_BYTES = 10 * 1024 * 1024


def safe_name(s):
    """True for a single safe path segment: no ".." component, no
    empty or absolute segments, no slashes. Dots are allowed so
    versions like 1.2.3 pass; only the exact ".." component is banned."""
    if not isinstance(s, str) or not s:
        return False
    if s.startswith(("/", "\\")):
        return False
    parts = s.split("/")
    if "" in parts or ".." in parts:
        return False
    return re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", s) is not None


def _contained(root, *parts):
    """Resolve root/parts and return it only if it stays inside the
    real (symlink-resolved) registry root. Raises ValueError on escape."""
    base = os.path.realpath(root)
    target = os.path.realpath(os.path.join(base, *parts))
    if target != base and not target.startswith(base + os.sep):
        raise ValueError("path escapes registry root")
    return target


def make_handler(root, token=None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _check_auth(self):
            if token is None:
                return True
            auth = self.headers.get("Authorization")
            if auth is None:
                auth = ""
            return hmac.compare_digest(auth, f"Bearer {token}")

        def _json(self, obj, code=200):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urlparse(self.path).path
            if path in ("/", "/health"):
                return self._json({"ok": True, "service": "qasida-registry"})
            parts = [unquote(p) for p in path.split("/") if p]
            if parts == ["api", "packages"]:
                pkgs = []
                if os.path.isdir(root):
                    for name in sorted(os.listdir(root)):
                        base = os.path.join(root, name)
                        if os.path.isdir(base):
                            pkgs.append({"name": name,
                                         "versions": sorted(os.listdir(base))})
                self._json({"packages": pkgs})
                return
            if len(parts) >= 3 and parts[0] == "api" and parts[1] == "packages":
                name = parts[2]
                if not safe_name(name):
                    self._json({"error": "bad name"}, 400)
                    return
                try:
                    base = _contained(root, name)
                except ValueError:
                    self._json({"error": "bad name"}, 400)
                    return
                if len(parts) == 3:
                    versions = sorted(os.listdir(base)) if os.path.isdir(base) else []
                    self._json({"name": name, "versions": versions})
                    return
                version = parts[3]
                if not safe_name(version):
                    self._json({"error": "bad version"}, 400)
                    return
                try:
                    pkg_dir = _contained(root, name, version)
                except ValueError:
                    self._json({"error": "bad version"}, 400)
                    return
                if len(parts) == 4:
                    if not os.path.isdir(pkg_dir):
                        self._json({"error": "not found"}, 404)
                        return
                    try:
                        src_dir = _contained(root, name, version, "src")
                    except ValueError:
                        self._json({"error": "bad version"}, 400)
                        return
                    files = []
                    hashes = {}
                    if os.path.isdir(src_dir):
                        for f in sorted(os.listdir(src_dir)):
                            if not f.endswith(".fg"):
                                continue
                            try:
                                fpath = _contained(root, name, version, "src", f)
                            except ValueError:
                                continue  # symlink escaping the root: never serve it
                            if not os.path.isfile(fpath):
                                continue
                            files.append(f)
                            with open(fpath, "rb") as fh:
                                hashes[f] = hashlib.sha256(fh.read()).hexdigest()
                    self._json({"name": name, "version": version,
                                "files": files, "hashes": hashes})
                    return
                fname = parts[4]
                if not safe_name(fname) or not fname.endswith(".fg"):
                    self._json({"error": "bad file"}, 400)
                    return
                try:
                    path = _contained(root, name, version, "src", fname)
                except ValueError:
                    self._json({"error": "bad file"}, 400)
                    return
                if not os.path.isfile(path):
                    self._json({"error": "not found"}, 404)
                    return
                with open(path, encoding="utf-8") as f:
                    body = f.read().encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self._json({"error": "not found"}, 404)

        def do_POST(self):
            if urlparse(self.path).path != "/api/publish":
                self._json({"error": "not found"}, 404)
                return
            if not self._check_auth():
                self._json({"error": "unauthorized"}, 401)
                return
            raw_length = self.headers.get("Content-Length")
            if raw_length is None:
                self._json({"error": "Content-Length required"}, 411)
                return
            try:
                length = int(raw_length)
            except ValueError:
                self._json({"error": "bad Content-Length"}, 400)
                return
            if length < 0:
                self._json({"error": "bad Content-Length"}, 400)
                return
            if length > MAX_BODY_BYTES:
                self._json({"error": "request too large"}, 413)
                return
            try:
                data = json.loads(self.rfile.read(length).decode())
            except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
                self._json({"error": "bad json"}, 400)
                return
            if not isinstance(data, dict):
                self._json({"error": "bad publish body"}, 400)
                return
            name, version, files = data.get("name"), data.get("version"), data.get("files")
            if not name or not safe_name(name) or not version or not safe_name(version) \
                    or not isinstance(files, dict) or not files:
                self._json({"error": "bad publish body"}, 400)
                return
            try:
                pkg_root = _contained(root, name)
                version_dir = _contained(root, name, version)
            except ValueError:
                self._json({"error": "bad publish body"}, 400)
                return
            # Atomic claim: exactly one of two concurrent publishes of
            # the same version wins the mkdir; the loser gets 409.
            os.makedirs(pkg_root, exist_ok=True)
            try:
                os.mkdir(version_dir)
            except FileExistsError:
                self._json({"error": "version already exists"}, 409)
                return
            src_dir = os.path.join(version_dir, "src")
            os.mkdir(src_dir)
            try:
                for fname, text in files.items():
                    if not safe_name(fname) or not fname.endswith(".fg"):
                        continue
                    if not isinstance(text, str):
                        raise TypeError("file content must be text")
                    final = _contained(version_dir, "src", fname)
                    fd, tmp = tempfile.mkstemp(dir=src_dir, prefix=".publish-")
                    try:
                        with os.fdopen(fd, "w", encoding="utf-8") as f:
                            f.write(text)
                        os.replace(tmp, final)
                    except BaseException:
                        try:
                            os.unlink(tmp)
                        except OSError:
                            pass
                        raise
            except (OSError, ValueError, TypeError):
                # Failed publish leaves nothing behind.
                shutil.rmtree(version_dir, ignore_errors=True)
                self._json({"error": "publish failed"}, 400)
                return
            self._json({"ok": True, "name": name, "version": version})

    return Handler


def serve(root, port, token=None, host="127.0.0.1"):
    os.makedirs(root, exist_ok=True)
    server = HTTPServer((host, port), make_handler(root, token))
    print(f"forge registry serving {root} on {host}:{port} (auth={'on' if token else 'off'})")
    server.serve_forever()


def _port_from_env():
    raw = os.environ.get("PORT", "8765")
    try:
        return int(raw)
    except ValueError:
        import sys
        print(f"registry: bad PORT {raw!r}, falling back to 8765", file=sys.stderr)
        return 8765


if __name__ == "__main__":
    import argparse
    import sys

    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.expanduser("~/.forge_registry_server"))
    # PORT / FORGE_REGISTRY_TOKEN / FORGE_REGISTRY_HOST env vars exist
    # for deploys: hosts like Render assign PORT dynamically, and
    # tokens should not live in a command line (visible in ps).
    # CLI flags still win over the environment.
    ap.add_argument("--port", type=int, default=_port_from_env())
    ap.add_argument("--host", default=os.environ.get("FORGE_REGISTRY_HOST", "127.0.0.1"))
    # Default None (not the env value) so an explicitly passed --token
    # can be distinguished from one read from the environment.
    ap.add_argument("--token", default=None)
    args = ap.parse_args()
    token = args.token
    if token is not None:
        print("warning: token on the command line is visible in process "
              "lists; prefer FORGE_REGISTRY_TOKEN", file=sys.stderr)
    else:
        token = os.environ.get("FORGE_REGISTRY_TOKEN")
    serve(args.dir, args.port, token=token, host=args.host)
