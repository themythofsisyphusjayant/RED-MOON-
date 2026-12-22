"""End-to-end LSP smoke test: drives `forge.py lsp` over stdio with
framed JSON-RPC and asserts real behaviour across all capabilities.

Covers: initialize capabilities, diagnostics (good + broken + did-you-mean),
completion (keywords/builtins + struct dot-field completion), hover
(contracts/effect/doc comments), definition (fn + local + struct),
documentSymbol (outline + children), formatting, references
(token-accurate, skipping strings/comments), and clean shutdown/exit.
"""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORGE = os.path.join(ROOT, "forge.py")

GOOD = """// A 2D point.
struct Point {
    x: int;
    y: int;
}

// Compute sum of point coordinates.
fn sum_point(p: Point) -> int
    requires p.x >= 0
    effect unconfined
{
    return p.x + p.y;
}

fn worker(n: int) {
    println("worker done", n);
}

fn main() -> int {
    scope {
        spawn worker(1);
    }
    let p: Point = Point { x: 1, y: 2 };
    let total: int = sum_point(p);
    println(total);
    let mut i: int = 0;
    while i < 3 {
        i = i + 1;
        if i == 2 {
            break;
        }
    }
    return 0;
}
"""

BROKEN = """fn main() -> int {
    let count: int = 5;
    println(coutn);
    return 0;
}
"""

UNFORMATTED = "fn main()->int{let x:int=1;return x;}\n"

DOT_DOC = """struct Vec {
    x: float;
    y: float;
}

fn main() -> int {
    let v: Vec = Vec { x: 1.0, y: 2.0 };
    let z: float = v.
    return 0;
}
"""


def send(proc, obj):
    body = json.dumps(obj).encode()
    proc.stdin.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
    proc.stdin.flush()


def read_msg(proc):
    headers = {}
    while True:
        line = proc.stdout.readline()
        if not line:
            raise RuntimeError("LSP process closed the stream")
        line = line.decode().strip()
        if not line:
            break
        k, _, v = line.partition(":")
        headers[k.strip()] = v.strip()
    n = int(headers["Content-Length"])
    return json.loads(proc.stdout.read(n))


def wait_for(proc, pred, timeout_msgs=20):
    for _ in range(timeout_msgs):
        msg = read_msg(proc)
        if pred(msg):
            return msg
    raise RuntimeError("expected LSP message did not arrive")


def main():
    proc = subprocess.Popen([sys.executable, FORGE, "--python", "lsp"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            cwd=ROOT)
    try:
        send(proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"capabilities": {}}})
        init = wait_for(proc, lambda m: m.get("id") == 1)
        caps = init["result"]["capabilities"]
        for cap in ("completionProvider", "hoverProvider", "definitionProvider",
                    "documentSymbolProvider", "documentFormattingProvider",
                    "referencesProvider"):
            assert caps.get(cap), f"missing {cap} in {caps}"
        send(proc, {"jsonrpc": "2.0", "method": "initialized", "params": {}})

        uri = "file:///test.fg"
        send(proc, {"jsonrpc": "2.0", "method": "textDocument/didOpen",
                    "params": {"textDocument": {"uri": uri, "languageId": "qasida",
                                                "version": 1, "text": GOOD}}})
        diag = wait_for(proc, lambda m: m.get("method") == "textDocument/publishDiagnostics")
        assert diag["params"]["diagnostics"] == [], \
            f"good program produced diagnostics: {diag['params']['diagnostics']}"

        # Hover on sum_point call at line 23 (0-based), col 22.
        send(proc, {"jsonrpc": "2.0", "id": 10, "method": "textDocument/hover",
                    "params": {"textDocument": {"uri": uri},
                               "position": {"line": 23, "character": 24}}})
        hov = wait_for(proc, lambda m: m.get("id") == 10)["result"]
        assert hov is not None, "hover returned None for sum_point"
        val = hov["contents"]["value"]
        assert "fn sum_point(p: Point) -> int" in val, f"bad hover sig: {val}"
        assert "requires" in val and "unconfined" in val, f"hover missing contract/effect: {val}"
        assert "Compute sum of point coordinates." in val, f"hover missing doc: {val}"

        # Definition on sum_point call jumps to line 7 (0-based).
        send(proc, {"jsonrpc": "2.0", "id": 11, "method": "textDocument/definition",
                    "params": {"textDocument": {"uri": uri},
                               "position": {"line": 23, "character": 24}}})
        defn = wait_for(proc, lambda m: m.get("id") == 11)["result"]
        assert defn is not None and defn["range"]["start"]["line"] == 7, \
            f"bad definition: {defn}"

        # Document symbols include Point (with x/y children), sum_point, worker, main.
        send(proc, {"jsonrpc": "2.0", "id": 12, "method": "textDocument/documentSymbol",
                    "params": {"textDocument": {"uri": uri}}})
        syms = wait_for(proc, lambda m: m.get("id") == 12)["result"]
        sym_names = {s["name"] for s in syms}
        for want in ("Point", "sum_point", "worker", "main"):
            assert want in sym_names, f"missing symbol {want} in {sym_names}"
        point_sym = next(s for s in syms if s["name"] == "Point")
        assert {c["name"] for c in point_sym["children"]} == {"x", "y"}

        # References on `worker` finds definition + spawn call (2 occurrences).
        send(proc, {"jsonrpc": "2.0", "id": 13, "method": "textDocument/references",
                    "params": {"textDocument": {"uri": uri},
                               "position": {"line": 14, "character": 4}}})
        refs = wait_for(proc, lambda m: m.get("id") == 13)["result"]
        assert len(refs) == 2, f"expected 2 refs to worker, got {refs}"

        # Completion contains keywords and builtins.
        send(proc, {"jsonrpc": "2.0", "id": 2, "method": "textDocument/completion",
                    "params": {"textDocument": {"uri": uri},
                               "position": {"line": 0, "character": 0}}})
        comp = wait_for(proc, lambda m: m.get("id") == 2)
        labels = {item["label"] for item in comp["result"]["items"]}
        for want in ("scope", "break", "http_listen", "alloc_count",
                     "parallel_dot", "read_bytes", "sum_point", "Point"):
            assert want in labels, f"completion missing {want!r}"

        # Dot completion on `v.` returns Vec fields x and y.
        dot_uri = "file:///dot.fg"
        send(proc, {"jsonrpc": "2.0", "method": "textDocument/didOpen",
                    "params": {"textDocument": {"uri": dot_uri, "languageId": "qasida",
                                                "version": 1, "text": DOT_DOC}}})
        wait_for(proc, lambda m: m.get("method") == "textDocument/publishDiagnostics")
        send(proc, {"jsonrpc": "2.0", "id": 14, "method": "textDocument/completion",
                    "params": {"textDocument": {"uri": dot_uri},
                               "position": {"line": 7, "character": 21}}})
        dcomp = wait_for(proc, lambda m: m.get("id") == 14)["result"]["items"]
        dlabels = {item["label"] for item in dcomp}
        assert {"x", "y"}.issubset(dlabels), f"dot completion missing fields: {dlabels}"

        # Formatting returns canonical edit.
        fmt_uri = "file:///fmt.fg"
        send(proc, {"jsonrpc": "2.0", "method": "textDocument/didOpen",
                    "params": {"textDocument": {"uri": fmt_uri, "languageId": "qasida",
                                                "version": 1, "text": UNFORMATTED}}})
        wait_for(proc, lambda m: m.get("method") == "textDocument/publishDiagnostics")
        send(proc, {"jsonrpc": "2.0", "id": 15, "method": "textDocument/formatting",
                    "params": {"textDocument": {"uri": fmt_uri},
                               "options": {"tabSize": 4, "insertSpaces": True}}})
        edits = wait_for(proc, lambda m: m.get("id") == 15)["result"]
        assert len(edits) == 1 and "fn main() -> int" in edits[0]["newText"], \
            f"bad formatting edits: {edits}"

        # Workspace symbols search across open docs.
        send(proc, {"jsonrpc": "2.0", "id": 16, "method": "workspace/symbol",
                    "params": {"query": "sum_p"}})
        wsyms = wait_for(proc, lambda m: m.get("id") == 16)["result"]
        assert any(s["name"] == "sum_point" for s in wsyms), f"bad workspace/symbol: {wsyms}"

        # prepareRename allows identifier, rejects keyword.
        send(proc, {"jsonrpc": "2.0", "id": 17, "method": "textDocument/prepareRename",
                    "params": {"textDocument": {"uri": uri},
                               "position": {"line": 14, "character": 4}}})
        prep = wait_for(proc, lambda m: m.get("id") == 17)["result"]
        assert prep is not None and prep["placeholder"] == "worker", f"bad prepareRename: {prep}"
        send(proc, {"jsonrpc": "2.0", "id": 18, "method": "textDocument/prepareRename",
                    "params": {"textDocument": {"uri": uri},
                               "position": {"line": 14, "character": 0}}})
        prep_kw = wait_for(proc, lambda m: m.get("id") == 18)["result"]
        assert prep_kw is None, f"keyword should not be renameable: {prep_kw}"

        # Cross-file rename across two open documents.
        other_uri = "file:///caller.fg"
        send(proc, {"jsonrpc": "2.0", "method": "textDocument/didOpen",
                    "params": {"textDocument": {"uri": other_uri, "languageId": "qasida",
                                                "version": 1,
                                                "text": "fn main() { worker(2); }\n"}}})
        wait_for(proc, lambda m: m.get("method") == "textDocument/publishDiagnostics")
        send(proc, {"jsonrpc": "2.0", "id": 19, "method": "textDocument/rename",
                    "params": {"textDocument": {"uri": uri},
                               "position": {"line": 14, "character": 4},
                               "newName": "job"}})
        ren = wait_for(proc, lambda m: m.get("id") == 19)["result"]
        assert ren is not None and uri in ren["changes"] and other_uri in ren["changes"], \
            f"expected cross-file rename changes, got {ren}"
        assert len(ren["changes"][uri]) == 2 and len(ren["changes"][other_uri]) == 1
        assert ren["changes"][other_uri][0]["newText"] == "job"

        # Semantic tokens returns delta-encoded tuples of 5 ints.
        assert caps.get("semanticTokensProvider"), f"missing semanticTokensProvider in {caps}"
        send(proc, {"jsonrpc": "2.0", "id": 20, "method": "textDocument/semanticTokens/full",
                    "params": {"textDocument": {"uri": uri}}})
        sem = wait_for(proc, lambda m: m.get("id") == 20)["result"]
        assert sem and isinstance(sem.get("data"), list) and len(sem["data"]) >= 10, \
            f"bad semanticTokens payload: {sem}"
        assert len(sem["data"]) % 5 == 0, f"semanticTokens not multiple of 5: {len(sem['data'])}"

        # Broken file produces did-you-mean diagnostic.
        send(proc, {"jsonrpc": "2.0", "method": "textDocument/didChange",
                    "params": {"textDocument": {"uri": uri, "version": 2},
                               "contentChanges": [{"text": BROKEN}]}})
        diag = wait_for(proc, lambda m: m.get("method") == "textDocument/publishDiagnostics")
        diags = diag["params"]["diagnostics"]
        assert len(diags) == 1, f"expected 1 diagnostic, got {diags}"
        assert "Did you mean 'count'?" in diags[0]["message"], \
            f"diagnostic lacks the fix hint: {diags[0]['message']}"

        send(proc, {"jsonrpc": "2.0", "id": 3, "method": "shutdown", "params": None})
        wait_for(proc, lambda m: m.get("id") == 3)
        send(proc, {"jsonrpc": "2.0", "method": "exit"})
        rc = proc.wait(timeout=10)
        assert rc == 0, f"LSP exited with {rc}"
    finally:
        if proc.poll() is None:
            proc.kill()
    print("PASS: LSP smoke test passed (diagnostics, completion, dot-completion, hover, definition, documentSymbol, workspaceSymbol, references, prepareRename, cross-file rename, semanticTokens, formatting)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
