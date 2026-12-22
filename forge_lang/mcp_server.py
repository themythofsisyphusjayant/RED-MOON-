"""Zero-dependency stdio MCP server for Qasida (`qasida mcp`).

Exposes Qasida's compiler, multi-error checker, semantic graph, contract
verifier, formatter, docgen, and LSP navigation helpers as deterministic
Model Context Protocol tools over JSON-RPC 2.0 (newline-delimited stdio).
"""

import json
import sys

from . import __version__ as VERSION
from .checker import check_multi
from .compiler import load_program
from .docgen import docs_for_file
from .errors import ForgeError
from .graph import build_graph
from .lsp import (
    _path_to_uri,
    definition_for,
    document_symbols_for,
    hover_for,
    references_for,
    rename_for,
)
from .pretty import format_file

_PROTOCOL_VERSION = "2025-06-18"

_TOOL_DEFS = [
    {
        "name": "qasida_check",
        "description": "Type-check a .fg file with multi-error recovery and structured E-code JSON diagnostics.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to .fg file"},
                "mode": {"type": "string", "enum": ["safe", "fast"], "default": "safe"},
                "target": {"type": "string", "enum": ["native", "big32", "wasm", "cuda"], "default": "native"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "qasida_graph",
        "description": "Return the deterministic semantic program graph (symbols, signatures, contracts, effects, capabilities, call graph) for a .fg file.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to .fg file"},
                "target": {"type": "string", "enum": ["native", "big32", "wasm", "cuda"], "default": "native"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "qasida_verify",
        "description": "Run static checking plus contract/effect/capability verification summary for a .fg file.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to .fg file"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "qasida_doc",
        "description": "Extract structured JSON documentation for a .fg file or stdlib module.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to .fg file"},
                "format": {"type": "string", "enum": ["json", "md"], "default": "json"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "qasida_fmt",
        "description": "Return the canonically formatted source of a .fg file (does not mutate disk).",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    },
    {
        "name": "qasida_symbols",
        "description": "List document symbols (structs, enums, traits, functions, methods) for a .fg file.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    },
    {
        "name": "qasida_hover",
        "description": "Return hover signature, doc comments, contracts, and effects at (line, character) (0-based).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "line": {"type": "integer"},
                "character": {"type": "integer"},
            },
            "required": ["path", "line", "character"],
        },
    },
    {
        "name": "qasida_definition",
        "description": "Resolve definition location at (line, character) (0-based).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "line": {"type": "integer"},
                "character": {"type": "integer"},
            },
            "required": ["path", "line", "character"],
        },
    },
    {
        "name": "qasida_references",
        "description": "Find token-accurate references to the symbol at (line, character) (0-based).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "line": {"type": "integer"},
                "character": {"type": "integer"},
            },
            "required": ["path", "line", "character"],
        },
    },
    {
        "name": "qasida_rename",
        "description": "Compute a cross-file rename WorkspaceEdit without writing to disk.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "line": {"type": "integer"},
                "character": {"type": "integer"},
                "new_name": {"type": "string"},
            },
            "required": ["path", "line", "character", "new_name"],
        },
    },
]


def _read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _tool_check(args):
    path = args["path"]
    mode = args.get("mode", "safe")
    target = args.get("target", "native")
    try:
        prog = load_program(path)
    except ForgeError as e:
        return {"ok": False, "file": path, "error_count": 1, "diagnostics": [e.to_dict(path)]}
    _eff, _cap, errors = check_multi(prog, require_main=False, target=target, mode=mode)
    return {
        "ok": len(errors) == 0,
        "file": path,
        "error_count": len(errors),
        "diagnostics": [e.to_dict(path) for e in errors],
    }


def _tool_verify(args):
    g = build_graph(args["path"])
    contracts = [
        {
            "name": f["name"],
            "requires": f["requires"],
            "ensures": f["ensures"],
            "declared_effect": f["declared_effect"],
            "inferred_effect": f["inferred_effect"],
            "declared_capabilities": f["declared_capabilities"],
            "inferred_capabilities": f["inferred_capabilities"],
            "assurance": f["assurance"],
        }
        for f in g["functions"]
        if any(f[k] is not None for k in (
            "requires", "ensures", "declared_effect", "declared_capabilities", "assurance",
        ))
    ]
    return {
        "ok": g["ok"],
        "file": g["file"],
        "diagnostics": g["diagnostics"],
        "contract_items": contracts,
        "invariants": [
            {"struct": s["name"], "invariant": s["invariant"]}
            for s in g["structs"] if s["invariant"] is not None
        ],
    }


def _tool_hover(args):
    p = args["path"]
    return hover_for(_read_text(p), args["line"], args["character"], _path_to_uri(p))


def _tool_definition(args):
    p = args["path"]
    return definition_for(_read_text(p), args["line"], args["character"], _path_to_uri(p))


def _tool_references(args):
    p = args["path"]
    return references_for(_read_text(p), args["line"], args["character"], _path_to_uri(p))


def _tool_rename(args):
    p = args["path"]
    uri = _path_to_uri(p)
    return rename_for({uri: _read_text(p)}, uri, args["line"], args["character"], args["new_name"])


_TOOL_HANDLERS = {
    "qasida_check": _tool_check,
    "qasida_graph": lambda a: build_graph(a["path"], target=a.get("target", "native")),
    "qasida_verify": _tool_verify,
    "qasida_doc": lambda a: docs_for_file(a["path"], fmt=a.get("format", "json")),
    "qasida_fmt": lambda a: format_file(a["path"]),
    "qasida_symbols": lambda a: document_symbols_for(_read_text(a["path"])),
    "qasida_hover": _tool_hover,
    "qasida_definition": _tool_definition,
    "qasida_references": _tool_references,
    "qasida_rename": _tool_rename,
}


def _call_tool(name, arguments):
    fn = _TOOL_HANDLERS.get(name)
    if fn is None:
        return {"content": [{"type": "text", "text": f"unknown tool: {name}"}], "isError": True}
    try:
        res = fn(arguments or {})
        text = res if isinstance(res, str) else json.dumps(res, indent=2)
        return {"content": [{"type": "text", "text": text}], "isError": False}
    except (ForgeError, OSError, KeyError, ValueError) as e:
        return {"content": [{"type": "text", "text": str(e)}], "isError": True}


def handle_request(msg):
    """Handle one parsed MCP JSON-RPC request dict; return response dict or None."""
    method = msg.get("method", "")
    msg_id = msg.get("id")
    params = msg.get("params") or {}
    if msg_id is None:
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": _PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "qasida-mcp", "version": VERSION},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": _TOOL_DEFS}}
    if method == "tools/call":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": _call_tool(params.get("name", ""), params.get("arguments") or {}),
        }
    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve(in_stream=None, out_stream=None):
    """Run newline-delimited JSON-RPC MCP server on stdio."""
    in_stream = in_stream or sys.stdin
    out_stream = out_stream or sys.stdout
    for raw in in_stream:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        resp = handle_request(msg)
        if resp is not None:
            out_stream.write(json.dumps(resp) + "\n")
            out_stream.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(serve())
