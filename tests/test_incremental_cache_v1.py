#!/usr/bin/env python3
"""Tests for Phase D: incremental cache, transitive import invalidation,
WIT component manifest metadata, and MCP cache reuse.
"""

import os
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from forge_lang.cache import GLOBAL_CACHE, IncrementalCache
from forge_lang.mcp_server import handle_request
from forge_lang.wit import world_manifest


def _write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _test_cache_and_invalidation(td):
    helper = os.path.join(td, "helper.fg")
    main_fg = os.path.join(td, "main.fg")
    _write(helper, "fn double_it(x: int) -> int { return x + x; }\n")
    _write(main_fg, 'import "helper.fg";\nfn main() -> int { return double_it(2) - 4; }\n')

    cache = IncrementalCache(max_entries=4)
    r1 = cache.check(main_fg)
    assert r1["ok"] is True and cache.misses == 1 and cache.hits == 0

    r2 = cache.check(main_fg)
    assert r2["ok"] is True and cache.hits == 1 and cache.misses == 1

    g1 = cache.graph(main_fg)
    assert g1["ok"] is True and cache.misses == 2
    g2 = cache.graph(main_fg)
    assert g2["ok"] is True and cache.hits == 2

    # Mutate the IMPORTED file -> cache must invalidate immediately!
    time.sleep(0.01)
    _write(helper, 'fn double_it(x: int) -> int { return "bad"; }\n')
    r3 = cache.check(main_fg)
    assert r3["ok"] is False and cache.misses == 3, r3

    # Fix back -> cache must re-check and succeed.
    time.sleep(0.01)
    _write(helper, "fn double_it(x: int) -> int { return x + x; }\n")
    r4 = cache.check(main_fg)
    assert r4["ok"] is True and cache.misses == 4, r4


def _test_cache_speedup_and_mcp():
    target = os.path.join(REPO, "examples", "selfhost_parse.fg")
    GLOBAL_CACHE.clear()
    t0 = time.perf_counter()
    resp1 = handle_request({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "qasida_check", "arguments": {"path": target}},
    })
    cold_ms = (time.perf_counter() - t0) * 1000.0
    t1 = time.perf_counter()
    resp2 = handle_request({
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": "qasida_check", "arguments": {"path": target}},
    })
    warm_ms = (time.perf_counter() - t1) * 1000.0
    assert resp1["result"]["isError"] is False
    assert resp2["result"]["isError"] is False
    assert GLOBAL_CACHE.hits >= 1 and GLOBAL_CACHE.misses >= 1
    assert warm_ms < cold_ms, f"expected warm < cold: {warm_ms:.2f}ms vs {cold_ms:.2f}ms"
    print(f"incremental cache selfhost_parse.fg: cold={cold_ms:.1f}ms warm={warm_ms:.2f}ms ({cold_ms / max(warm_ms, 0.01):.1f}x faster)")


def _test_wit_manifest():
    wit_src = (
        "package qasida:demo;\n"
        "world calc {\n"
        "  export add: func(a: s64, b: s64) -> s64;\n"
        "}\n"
    )
    m = world_manifest(wit_src)
    assert m["world"] == "calc"
    assert m["binary_component_encoding"] is False
    assert m["exports"] == [{
        "name": "add",
        "params": [{"name": "a", "type": "s64"}, {"name": "b", "type": "s64"}],
        "result": "s64",
    }]
    assert m["imports"] == []


def _test_lsp_diag_cache():
    from forge_lang.lsp import diagnostics_for
    GLOBAL_CACHE.clear()
    src = "fn main() -> int { return 0; }\n"
    d1 = diagnostics_for(src, "file:///tmp/cache_probe.fg")
    assert d1 == [] and GLOBAL_CACHE.misses == 1
    d2 = diagnostics_for(src, "file:///tmp/cache_probe.fg")
    assert d2 == [] and GLOBAL_CACHE.hits == 1
    d3 = diagnostics_for("fn main() -> int { return \"oops\"; }\n", "file:///tmp/cache_probe.fg")
    assert len(d3) == 1 and GLOBAL_CACHE.misses == 2


def main():
    with tempfile.TemporaryDirectory(prefix="qasida_cache_") as td:
        _test_cache_and_invalidation(td)
    _test_cache_speedup_and_mcp()
    _test_lsp_diag_cache()
    _test_wit_manifest()
    print("incremental_cache_v1: all checks passed")


if __name__ == "__main__":
    main()
