"""Qasida audit, package client (items 4, 6-pkg-side, G, 12-IndexError).

Tests forge_lang/pkg.py against a REAL local registry server run
in-process (forge_lang.registry_server on 127.0.0.1, ephemeral port)
plus a real static tree built by tools/make_static_registry.py.

Covered:
  (a) add-remote verifies manifest hashes, vendors byte-identical files
      (and the vendored files then pass `pkg lock` / `pkg verify`);
  (b) tampering with a file on the server after publish -> add-remote
      REFUSES with a hash-mismatch error and vendors nothing;
  (c) a server without hashes (pre-contract) -> add-remote warns but
      proceeds (backward compatible). NOTE: the live registry_server
      has since gained the "hashes" field (cluster A), so the old
      server is simulated here by a handler that strips it;
  (f2) serve --host passthrough: `pkg serve --host 127.0.0.2` binds
      that address (reachable there, not on 127.0.0.1), and
      FORGE_REGISTRY_HOST is honored when --host is absent;
  (d) a non-http(s) URL (file://, ftp://) -> clean usage error, no fetch;
  (e) token + http:// non-localhost URL -> refused, no Authorization
      header sent (asserted against a recording server);
  (f) token + http://127.0.0.1 -> allowed, with a warning (proved by a
      successful publish to a token-gated server, which 401s without it);
  (g) --token / --port / --mode / --dir with no value, and a bad --port
      -> usage error, no traceback;
  (h) static flow: make_static_registry.py emits hashes, add-static
      verifies them, a tampered static file -> refused;
  plus: FORGE_REGISTRY_TOKEN is the token default for publish-remote,
  and the shipped registry-static/packages.json hashes match its tree.

Standalone-script pattern (like tests/test_guard_v1.py): run with
`python3 tests/test_pkg_remote_v1.py`, prints PASS/FAIL per check,
exits 0 only when all pass. Tempfile dirs only; the real registry
and the repo tree are never touched (except read-only for the
shipped packages.json check).
"""

import contextlib
import functools
import hashlib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import (
    BaseHTTPRequestHandler,
    HTTPServer,
    SimpleHTTPRequestHandler,
    ThreadingHTTPServer,
)
from typing import ClassVar
from urllib.parse import unquote, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from forge_lang import pkg as pkgmod
from forge_lang.errors import ForgeError
from forge_lang.registry_server import make_handler

LIB_FG = 'fn libval() -> int {\n    return 42;\n}\n'
UTIL_FG = 'fn utilval() -> int {\n    return 7;\n}\n'
TAMPERED_FG = 'fn libval() -> int {\n    return 1337;\n}\n'


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def call(argv, cwd, env=None):
    """Run pkg.dispatch capturing stdout/stderr; returns (rc, out, err)."""
    old_env = None
    if env is not None:
        old_env = dict(os.environ)
        os.environ.update(env)
        for k in [k for k in list(os.environ) if k not in env and k == "FORGE_REGISTRY_TOKEN"]:
            del os.environ[k]
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = pkgmod.dispatch(list(argv), os.path.join(ROOT, "forge.py"), cwd)
    finally:
        if old_env is not None:
            os.environ.clear()
            os.environ.update(old_env)
    return rc, out.getvalue(), err.getvalue()


def make_consumer(td, name="consumer"):
    d = os.path.join(td, name)
    os.makedirs(d)
    rc = pkgmod.cmd_init(d, name)
    assert rc == 0, f"cmd_init failed for {name}"
    # A library file so publish-remote has something to publish.
    with open(os.path.join(d, "src", "util.fg"), "w", encoding="utf-8") as f:
        f.write(UTIL_FG)
    return d


def write_lib_package(root, name, version, files):
    """Lay out name/version/src/*.fg (+ forge.toml) under a registry root."""
    srcdir = os.path.join(root, name, version, "src")
    os.makedirs(srcdir)
    with open(os.path.join(root, name, version, "forge.toml"), "w", encoding="utf-8") as f:
        f.write(f'[package]\nname = "{name}"\nversion = "{version}"\n\n[dependencies]\n')
    for fn, text in files.items():
        with open(os.path.join(srcdir, fn), "w", encoding="utf-8") as f:
            f.write(text)
    return srcdir


def serve(handler_cls):
    server = HTTPServer(("127.0.0.1", 0), handler_cls)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def hashing_handler(root):
    """Real registry_server handler, plus the contract "hashes" field.

    Hashes are snapshotted when the server starts (as a real registry
    records them at publish time) — so rewriting a file on disk afterwards
    makes the served bytes disagree with the served hashes, which is
    exactly the tamper case (b).
    """
    base_cls = make_handler(root)
    snapshot = {}
    if os.path.isdir(root):
        for name in sorted(os.listdir(root)):
            for version in sorted(os.listdir(os.path.join(root, name))):
                srcdir = os.path.join(root, name, version, "src")
                if not os.path.isdir(srcdir):
                    continue
                hashes = {}
                for fn in sorted(os.listdir(srcdir)):
                    if fn.endswith(".fg"):
                        with open(os.path.join(srcdir, fn), "rb") as f:
                            hashes[fn] = hashlib.sha256(f.read()).hexdigest()
                snapshot[(name, version)] = hashes

    class HashingHandler(base_cls):
        def do_GET(self):
            parts = [unquote(p) for p in urlparse(self.path).path.split("/") if p]
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "packages":
                name, version = parts[2], parts[3]
                hashes = snapshot.get((name, version))
                if hashes is not None:
                    return self._json({"name": name, "version": version,
                                       "files": sorted(hashes),
                                       "hashes": dict(hashes)})
            return super().do_GET()

    return HashingHandler


def hashless_handler(root):
    """Real registry_server handler with the pre-contract manifest:
    the version endpoint returns files but no "hashes" (old server).
    Needed because the live server has since gained the hashes field.
    """
    base_cls = make_handler(root)

    class HashlessHandler(base_cls):
        def do_GET(self):
            parts = [unquote(p) for p in urlparse(self.path).path.split("/") if p]
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "packages":
                name, version = parts[2], parts[3]
                srcdir = os.path.join(root, name, version, "src")
                if os.path.isdir(srcdir):
                    files = sorted(f for f in os.listdir(srcdir)
                                   if f.endswith(".fg"))
                    return self._json({"name": name, "version": version,
                                       "files": files})
            return super().do_GET()

    return HashlessHandler


def _free_port_on(host):
    s = socket.socket()
    s.bind((host, 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _direct_opener():
    """urllib opener that ignores proxy env vars: this VM's egress proxy
    is only bypassed for localhost/127.0.0.1 (no_proxy), so a probe to
    127.0.0.2 would otherwise be sent to the proxy and die there."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _wait_up(url, timeout=10.0):
    """Poll url until it answers; returns (status, body) or (None, error)."""
    deadline = time.time() + timeout
    last = None
    opener = _direct_opener()
    while time.time() < deadline:
        try:
            with opener.open(url, timeout=1) as resp:
                return resp.status, resp.read().decode()
        except Exception as e:  # noqa: BLE001 - server not up yet
            last = e
            time.sleep(0.1)
    return None, repr(last)


def _start_serve_thread(argv, cwd):
    """Run pkg dispatch (serve: blocks forever) in a daemon thread."""
    result = {}

    def _run():
        try:
            result["rc"] = pkgmod.dispatch(list(argv),
                                           os.path.join(ROOT, "forge.py"), cwd)
        except Exception as e:  # noqa: BLE001 - captured for the test
            result["error"] = repr(e)

    th = threading.Thread(target=_run, daemon=True)
    th.start()
    return th, result


class RecordingHandler(BaseHTTPRequestHandler):
    """Records every request (headers included); always answers 200."""
    seen: ClassVar[list] = []

    def log_message(self, *args):
        pass

    def _record(self):
        RecordingHandler.seen.append(
            {"method": self.command, "path": self.path,
             "auth": self.headers.get("Authorization")})
        body = b'{"ok": true}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = _record
    do_POST = _record


class QuietStaticHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def main():
    failures = []

    def t(name, ok, detail=""):
        if not check(name, ok, detail):
            failures.append(name)

    with tempfile.TemporaryDirectory() as td:
        # ---- (a) + (b): hashing server, verify then tamper ----
        reg = os.path.join(td, "reg")
        lib_src = write_lib_package(reg, "demo", "0.1.0",
                                    {"lib.fg": LIB_FG, "util.fg": UTIL_FG})
        server, base = serve(hashing_handler(reg))
        try:
            consumer = make_consumer(td, "c_a")
            rc, out, err = call(["add-remote", base, "demo@0.1.0"], consumer)
            t("(a) add-remote succeeds with hashes", rc == 0, err.strip())
            t("(a) no 'no hashes' warning when hashes present",
              "no file hashes" not in err, err.strip())
            vend = os.path.join(consumer, "vendor", "demo")
            t("(a) lib.fg vendored byte-identical",
              os.path.isfile(os.path.join(vend, "lib.fg")) and
              open(os.path.join(vend, "lib.fg"), "rb").read() == LIB_FG.encode(),
              "")
            t("(a) util.fg vendored byte-identical",
              os.path.isfile(os.path.join(vend, "util.fg")) and
              open(os.path.join(vend, "util.fg"), "rb").read() == UTIL_FG.encode(),
              "")
            rc, _o, err = call(["lock"], consumer)
            t("(a) pkg lock works on verified vendor", rc == 0, err.strip())
            rc, _o, err = call(["verify"], consumer)
            t("(a) pkg verify passes on verified vendor", rc == 0, err.strip())

            # (b) tamper with one file on the server after publishing.
            with open(os.path.join(lib_src, "lib.fg"), "w", encoding="utf-8") as f:
                f.write(TAMPERED_FG)
            consumer_b = make_consumer(td, "c_b")
            rc, _o, err = call(["add-remote", base, "demo@0.1.0"], consumer_b)
            t("(b) tampered file -> add-remote refuses", rc != 0, err.strip())
            t("(b) mismatch error names the file",
              "hash mismatch" in err and "lib.fg" in err, err.strip())
            t("(b) nothing vendored after refusal",
              not os.path.exists(os.path.join(consumer_b, "vendor")), "")
            t("(b) no traceback on refusal", "Traceback" not in err, "")
        finally:
            server.shutdown()
            server.server_close()

        # ---- (c): old server without hashes -> warn but proceed ----
        reg_old = os.path.join(td, "reg_old")
        write_lib_package(reg_old, "demo", "0.1.0",
                          {"lib.fg": LIB_FG, "util.fg": UTIL_FG})
        server, base = serve(hashless_handler(reg_old))
        try:
            consumer_c = make_consumer(td, "c_c")
            rc, _o, err = call(["add-remote", base, "demo@0.1.0"], consumer_c)
            t("(c) hashless server -> add-remote still succeeds", rc == 0, err.strip())
            t("(c) hashless server -> loud warning printed",
              "WARNING" in err and "no file hashes" in err, err.strip())
            t("(c) files still vendored byte-identical",
              open(os.path.join(consumer_c, "vendor", "demo", "lib.fg"), "rb").read()
              == LIB_FG.encode(), "")
        finally:
            server.shutdown()
            server.server_close()

        # ---- (d): non-http(s) URL -> clean error, no fetch ----
        consumer_d = make_consumer(td, "c_d")
        rc, _o, err = call(["add-remote", "file:///etc/passwd", "demo@0.1.0"],
                           consumer_d)
        t("(d) file:// add-remote refused", rc != 0, err.strip())
        t("(d) file:// error names the scheme, no traceback",
          "scheme" in err and "Traceback" not in err, err.strip())
        t("(d) file:// vendored nothing",
          not os.path.exists(os.path.join(consumer_d, "vendor")), "")
        try:
            pkgmod._http_json("ftp://example.com/packages.json")
            t("(d) ftp:// _http_json raises ForgeError", False, "no error raised")
        except ForgeError as e:
            t("(d) ftp:// _http_json raises ForgeError", "scheme" in str(e), str(e))
        except Exception as e:  # noqa: BLE001 - any other error is a failure
            t("(d) ftp:// _http_json raises ForgeError", False, repr(e))

        # ---- (e): token + http:// non-localhost -> refused, nothing sent ----
        RecordingHandler.seen = []
        rec_server, rec_base = serve(RecordingHandler)
        try:
            rec_url = rec_base.replace("127.0.0.1", "0.0.0.0")
            consumer_e = make_consumer(td, "c_e")
            rc, _o, err = call(["publish-remote", rec_url, "--token", "secret123"],
                               consumer_e)
            t("(e) token over http:// non-localhost refused", rc != 0, err.strip())
            t("(e) refusal tells user to use https:// or local",
              "https://" in err and "refusing" in err, err.strip())
            t("(e) recording server saw no request (no Authorization sent)",
              RecordingHandler.seen == [], repr(RecordingHandler.seen))
            t("(e) no traceback on refusal", "Traceback" not in err, "")
            try:
                pkgmod._http_json("http://example.invalid/api/packages",
                                  token="secret123")
                t("(e) _http_json token+http non-local raises", False, "no error")
            except ForgeError as exc:
                t("(e) _http_json token+http non-local raises",
                  "refusing" in str(exc), str(exc))
        finally:
            rec_server.shutdown()
            rec_server.server_close()

        # ---- (f): token + http://127.0.0.1 -> allowed with a warning ----
        reg_auth = os.path.join(td, "reg_auth")
        server, base = serve(make_handler(reg_auth, token="secret123"))
        try:
            consumer_f = make_consumer(td, "c_f")
            rc, _o, err = call(["publish-remote", base, "--token", "secret123"],
                               consumer_f)
            t("(f) token over http://127.0.0.1 allowed", rc == 0, err.strip())
            t("(f) localhost http:// + token warns",
              "WARNING" in err and "http://" in err, err.strip())
            t("(f) publish actually landed (token was sent: server is authed)",
              os.path.isfile(os.path.join(reg_auth, "c_f", "0.1.0", "src",
                                          "util.fg")), "")
            # FORGE_REGISTRY_TOKEN is the default when --token is absent.
            consumer_f2 = make_consumer(td, "c_f2")
            with open(os.path.join(consumer_f2, "forge.toml"), "w", encoding="utf-8") as f:
                f.write('[package]\nname = "c_f2"\nversion = "0.2.0"\n\n[dependencies]\n')
            env = {"FORGE_REGISTRY_TOKEN": "secret123"}
            rc, _o, err = call(["publish-remote", base], consumer_f2, env=env)
            t("(f) FORGE_REGISTRY_TOKEN used when --token absent", rc == 0,
              err.strip())
            t("(f) env-token publish landed",
              os.path.isfile(os.path.join(reg_auth, "c_f2", "0.2.0", "src",
                                          "util.fg")), "")
        finally:
            server.shutdown()
            server.server_close()

        # ---- (g): flag values missing / bad -> usage error, no traceback ----
        consumer_g = make_consumer(td, "c_g")
        flag_cases = [
            ("serve --port with no value", ["serve", "--port"]),
            ("serve --port with bad value", ["serve", "--port", "abc"]),
            ("serve --dir with no value", ["serve", "--dir"]),
            ("serve --host with no value", ["serve", "--host"]),
            ("serve --token with no value", ["serve", "--token"]),
            ("publish-remote --token with no value",
             ["publish-remote", "http://127.0.0.1:9", "--token"]),
            ("build --mode with no value", ["build", "--mode"]),
            ("run --mode with no value", ["run", "--mode"]),
        ]
        for name, argv in flag_cases:
            rc, _o, err = call(argv, consumer_g)
            t(f"(g) {name} -> usage error, no traceback",
              rc != 0 and "Traceback" not in err and
              ("needs a value" in err or "needs an integer" in err),
              err.strip())

        # ---- serve --host passthrough ----
        serve_root = os.path.join(td, "serve_root")
        consumer_s = make_consumer(td, "c_s")
        port = _free_port_on("127.0.0.2")
        _th, _res = _start_serve_thread(
            ["serve", "--dir", serve_root, "--port", str(port),
             "--host", "127.0.0.2"], consumer_s)
        status, body = _wait_up(f"http://127.0.0.2:{port}/health")
        t("serve --host 127.0.0.2 answers on 127.0.0.2",
          status == 200 and "qasida-registry" in body, f"{status} {body}")
        try:
            _direct_opener().open(f"http://127.0.0.1:{port}/health", timeout=1)
            t("serve --host 127.0.0.2 does not answer on 127.0.0.1",
              False, "unexpectedly answered")
        except urllib.error.URLError:
            t("serve --host 127.0.0.2 does not answer on 127.0.0.1", True, "")
        # FORGE_REGISTRY_HOST is honored when --host is absent.
        port2 = _free_port_on("127.0.0.2")
        os.environ["FORGE_REGISTRY_HOST"] = "127.0.0.2"
        try:
            _th2, _res2 = _start_serve_thread(
                ["serve", "--dir", serve_root, "--port", str(port2)], consumer_s)
            status, body = _wait_up(f"http://127.0.0.2:{port2}/health")
            t("FORGE_REGISTRY_HOST honored when --host absent",
              status == 200 and "qasida-registry" in body, f"{status} {body}")
        finally:
            del os.environ["FORGE_REGISTRY_HOST"]

        # ---- (h): static flow ----
        local_reg = os.path.join(td, "local_reg")
        write_lib_package(local_reg, "demo", "0.1.0",
                          {"lib.fg": LIB_FG, "util.fg": UTIL_FG})
        static_out = os.path.join(td, "static_out")
        r = subprocess.run([sys.executable,
                            os.path.join(ROOT, "tools", "make_static_registry.py"),
                            local_reg, static_out],
                           capture_output=True, text=True)
        t("(h) make_static_registry.py runs", r.returncode == 0, r.stderr.strip())
        manifest = json.load(open(os.path.join(static_out, "packages.json"),
                                  encoding="utf-8"))
        entry = [p for p in manifest["packages"] if p["name"] == "demo"][0]
        want_lib = hashlib.sha256(LIB_FG.encode()).hexdigest()
        t("(h) packages.json has hashes matching the files",
          entry.get("hashes", {}).get("0.1.0", {}).get("lib.fg") == want_lib and
          entry.get("hashes", {}).get("0.1.0", {}).get("util.fg") ==
          hashlib.sha256(UTIL_FG.encode()).hexdigest(), "")
        handler = functools.partial(QuietStaticHandler, directory=static_out)
        static_server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=static_server.serve_forever, daemon=True)
        thread.start()
        try:
            static_base = f"http://127.0.0.1:{static_server.server_address[1]}"
            consumer_h = make_consumer(td, "c_h")
            rc, _o, err = call(["add-static", static_base, "demo@0.1.0"],
                               consumer_h)
            t("(h) add-static verifies hashes and vendors", rc == 0, err.strip())
            t("(h) static lib.fg vendored byte-identical",
              open(os.path.join(consumer_h, "vendor", "demo", "lib.fg"),
                   "rb").read() == LIB_FG.encode(), "")
            # Tamper with a static file -> refused, nothing vendored.
            with open(os.path.join(static_out, "packages", "demo", "0.1.0",
                                   "lib.fg"), "w", encoding="utf-8") as f:
                f.write(TAMPERED_FG)
            consumer_h2 = make_consumer(td, "c_h2")
            rc, _o, err = call(["add-static", static_base, "demo@0.1.0"],
                               consumer_h2)
            t("(h) tampered static file -> add-static refuses", rc != 0,
              err.strip())
            t("(h) tampered static mismatch names the file",
              "hash mismatch" in err and "lib.fg" in err, err.strip())
            t("(h) tampered static vendors nothing",
              not os.path.exists(os.path.join(consumer_h2, "vendor")), "")
        finally:
            static_server.shutdown()
            static_server.server_close()

        # ---- shipped registry-static/packages.json hashes match its tree ----
        shipped = os.path.join(ROOT, "registry-static", "packages.json")
        data = json.load(open(shipped, encoding="utf-8"))
        all_ok, checked = True, 0
        for pkg_entry in data["packages"]:
            for version, fnames in pkg_entry["files"].items():
                for fn in fnames:
                    path = os.path.join(ROOT, "registry-static", "packages",
                                        pkg_entry["name"], version, fn)
                    with open(path, "rb") as f:
                        got = hashlib.sha256(f.read()).hexdigest()
                    checked += 1
                    if pkg_entry.get("hashes", {}).get(version, {}).get(fn) != got:
                        all_ok = False
        t(f"shipped registry-static/packages.json hashes match tree "
          f"({checked} files)", all_ok and checked == 30, "")

    if failures:
        print(f"FAILED: {failures}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
