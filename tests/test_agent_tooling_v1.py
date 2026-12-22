#!/usr/bin/env python3
"""Tests for Qasida Phase A agent tooling:
  - `check --error-format json` (stable E-codes, multi-error recovery, parse & missing file errors)
  - `graph --json` (deterministic schema, structs, functions, contracts, effects, call graph)
  - `mcp` (zero-dep stdio JSON-RPC 2.0 server, all 10 tools)
"""

import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORGE = os.path.join(REPO, "forge.py")


def _run_forge(*args):
    return subprocess.run(
        [sys.executable, FORGE, *args],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )


def _write(td, name, content):
    path = os.path.join(td, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return path


def _test_check_json_clean(td):
    src = _write(td, "clean.fg", (
        "/// Return input unchanged.\n"
        "fn id_pos(a: int) -> int\n"
        "    requires a >= 0\n"
        "    ensures result >= 0\n"
        "    effect total\n"
        "{\n"
        "    return a;\n"
        "}\n"
        "fn main() -> int {\n"
        "    return id_pos(5) - 5;\n"
        "}\n"
    ))
    proc = _run_forge("check", "--error-format", "json", src)
    assert proc.returncode == 0, f"expected rc 0, got {proc.returncode}: {proc.stdout} {proc.stderr}"
    data = json.loads(proc.stdout)
    assert data["ok"] is True
    assert data["error_count"] == 0
    assert data["diagnostics"] == []
    # Equals-form flag also routes to Python and produces identical shape.
    proc_eq = _run_forge("check", "--error-format=json", src)
    assert proc_eq.returncode == 0
    assert json.loads(proc_eq.stdout)["ok"] is True


def _test_check_json_multi_error(td):
    src = _write(td, "multi_bad.fg", (
        "fn first_bad() -> int {\n"
        "    let x: int = \"oops\";\n"
        "    return x;\n"
        "}\n"
        "fn second_bad() -> int {\n"
        "    return unknown_var;\n"
        "}\n"
        "fn main() -> int {\n"
        "    return 0;\n"
        "}\n"
    ))
    proc = _run_forge("check", "--error-format", "json", src)
    assert proc.returncode == 1, f"expected rc 1, got {proc.returncode}"
    data = json.loads(proc.stdout)
    assert data["ok"] is False
    assert data["error_count"] >= 2, f"expected >=2 errors, got {data}"
    assert len(data["diagnostics"]) == data["error_count"]
    codes = {d["code"] for d in data["diagnostics"]}
    for d in data["diagnostics"]:
        assert d["code"].startswith("E") and len(d["code"]) == 4, f"bad code: {d}"
        assert d["severity"] == "error"
        assert d["line"] >= 1
        assert d["col"] >= 1
        assert d["file"] == src
    assert "E201" in codes or "E301" in codes, f"unexpected codes: {codes}"


def _test_check_json_parse_and_missing(td):
    bad_parse = _write(td, "bad_parse.fg", "fn main( {\n")
    proc = _run_forge("check", "--error-format", "json", bad_parse)
    assert proc.returncode == 1
    data = json.loads(proc.stdout)
    assert data["ok"] is False
    assert data["error_count"] == 1
    assert data["diagnostics"][0]["code"].startswith("E")
    assert "Traceback" not in proc.stderr

    missing = os.path.join(td, "does_not_exist.fg")
    proc_missing = _run_forge("check", "--error-format", "json", missing)
    assert proc_missing.returncode == 1
    dm = json.loads(proc_missing.stdout)
    assert dm["ok"] is False
    assert dm["error_count"] == 1
    assert dm["diagnostics"][0]["code"] == "E001"
    assert "Traceback" not in proc_missing.stderr


def _test_graph_json(td):
    src = _write(td, "graph_sample.fg", (
        "struct Point {\n"
        "    x: int,\n"
        "    y: int,\n"
        "}\n"
        "/// Compute Manhattan norm.\n"
        "fn manhattan(p: Point) -> int\n"
        "    requires p.x >= 0 && p.y >= 0\n"
        "    ensures result >= 0\n"
        "{\n"
        "    return p.x + p.y;\n"
        "}\n"
        "fn caller() -> int {\n"
        "    let p = Point { x: 1, y: 2 };\n"
        "    return manhattan(p);\n"
        "}\n"
    ))
    proc = _run_forge("graph", "--json", src)
    assert proc.returncode == 0, f"graph failed: {proc.stdout} {proc.stderr}"
    g = json.loads(proc.stdout)
    assert g["schema_version"] == "1.0"
    assert g["ok"] is True
    assert any(s["name"] == "Point" for s in g["structs"])
    fns = {f["name"]: f for f in g["functions"]}
    assert "manhattan" in fns and "caller" in fns
    m = fns["manhattan"]
    assert m["requires"] is not None
    assert m["ensures"] is not None
    assert m["declared_effect"] is None
    assert m["inferred_effect"] == "unconfined"
    assert "Manhattan" in m["doc"]
    edges = {(e["from"], e["to"], e["external"]) for e in g["call_graph"]}
    assert ("caller", "manhattan", False) in edges


def _mcp_exchange(requests):
    stdin_data = "".join(json.dumps(r) + "\n" for r in requests)
    proc = subprocess.run(
        [sys.executable, FORGE, "mcp"],
        cwd=REPO,
        input=stdin_data,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"mcp failed: {proc.stderr}"
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


def _test_mcp_server(td):
    src = _write(td, "mcp_sample.fg", (
        "/// Double an int.\n"
        "fn double_val(x: int) -> int\n"
        "    requires x >= 0\n"
        "{\n"
        "    return x + x;\n"
        "}\n"
        "fn main() -> int {\n"
        "    return double_val(2) - 4;\n"
        "}\n"
    ))
    expected_tools = [
        "qasida_check",
        "qasida_graph",
        "qasida_verify",
        "qasida_doc",
        "qasida_fmt",
        "qasida_symbols",
        "qasida_hover",
        "qasida_definition",
        "qasida_references",
        "qasida_rename",
    ]
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "ping"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "qasida_check", "arguments": {"path": src}}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "qasida_graph", "arguments": {"path": src}}},
        {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "qasida_verify", "arguments": {"path": src}}},
        {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "qasida_doc", "arguments": {"path": src, "format": "json"}}},
        {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "qasida_fmt", "arguments": {"path": src}}},
        {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "qasida_symbols", "arguments": {"path": src}}},
        {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "qasida_hover", "arguments": {"path": src, "line": 1, "character": 5}}},
        {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "qasida_definition", "arguments": {"path": src, "line": 7, "character": 12}}},
        {"jsonrpc": "2.0", "id": 12, "method": "tools/call", "params": {"name": "qasida_references", "arguments": {"path": src, "line": 1, "character": 5}}},
        {"jsonrpc": "2.0", "id": 13, "method": "tools/call", "params": {"name": "qasida_rename", "arguments": {"path": src, "line": 1, "character": 5, "new_name": "twice"}}},
    ]
    resps = _mcp_exchange(reqs)
    by_id = {r["id"]: r for r in resps}
    assert len(resps) == 13, f"notification should produce no response, got {len(resps)}"
    assert by_id[1]["result"]["serverInfo"]["name"] == "qasida-mcp"
    assert by_id[2]["result"] == {}
    tool_names = [t["name"] for t in by_id[3]["result"]["tools"]]
    assert tool_names == expected_tools, f"tool mismatch: {tool_names}"
    for req_id in range(4, 14):
        result = by_id[req_id]["result"]
        assert result["isError"] is False, f"tool id={req_id} errored: {result}"
        assert result["content"][0]["type"] == "text"
    check_payload = json.loads(by_id[4]["result"]["content"][0]["text"])
    assert check_payload["ok"] is True
    verify_payload = json.loads(by_id[6]["result"]["content"][0]["text"])
    assert len(verify_payload["contract_items"]) == 1
    doc_payload = json.loads(by_id[7]["result"]["content"][0]["text"])
    assert any(f["name"] == "double_val" for f in doc_payload["functions"])
    symbols_payload = json.loads(by_id[9]["result"]["content"][0]["text"])
    assert any(s["name"] == "double_val" for s in symbols_payload)
    def_payload = json.loads(by_id[11]["result"]["content"][0]["text"])
    assert def_payload is not None and def_payload["range"]["start"]["line"] == 1
    refs_payload = json.loads(by_id[12]["result"]["content"][0]["text"])
    assert len(refs_payload) >= 2
    rename_payload = json.loads(by_id[13]["result"]["content"][0]["text"])
    assert "changes" in rename_payload


def main():
    with tempfile.TemporaryDirectory(prefix="qasida_agent_tooling_") as td:
        _test_check_json_clean(td)
        _test_check_json_multi_error(td)
        _test_check_json_parse_and_missing(td)
        _test_graph_json(td)
        _test_mcp_server(td)
    print("agent_tooling_v1: all checks passed")


if __name__ == "__main__":
    main()
