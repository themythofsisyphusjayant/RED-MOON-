#!/usr/bin/env python3
"""Tests for Qasida Phase B contract verifier (`qasida verify`) and impl-method contracts."""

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


def _test_verify_catches_bug_and_passes_valid(td):
    good = _write(td, "good.fg", (
        "fn safe_abs(x: int) -> int\n"
        "    requires x > -1000000 && x < 1000000\n"
        "    ensures result >= 0\n"
        "{\n"
        "    if x < 0 { return -x; }\n"
        "    return x;\n"
        "}\n"
    ))
    rg = _run_forge("verify", "--fuzz", "--smt", "--trials", "32", "--proof-report", "json", good)
    assert rg.returncode == 0, f"expected ok, got {rg.returncode}: {rg.stdout} {rg.stderr}"
    rep = json.loads(rg.stdout)
    assert rep["schema_version"] == "1.0"
    assert rep["ok"] is True
    assert rep["fuzz"][0]["status"] == "passed"
    assert rep["fuzz"][0]["tested"] == 32
    assert rep["smt"] is not None and "available" in rep["smt"]
    import importlib.util
    has_z3 = importlib.util.find_spec("z3") is not None
    if has_z3:
        assert rep["smt"]["available"] is True, rep["smt"]
        assert rep["smt"]["results"][0]["status"] == "proved_smt", rep["smt"]
        assert rep["smt"]["results"][0]["domain"] == "mathematical_int", rep["smt"]
    else:
        assert rep["smt"]["available"] is False, rep["smt"]

    bad = _write(td, "bad.fg", (
        "fn broken_nonneg(x: int) -> int\n"
        "    requires x >= -5\n"
        "    ensures result >= 0\n"
        "{\n"
        "    return x + 1;\n"
        "}\n"
    ))
    rb = _run_forge("verify", "--fuzz", "--trials", "32", "--proof-report", "json", bad)
    assert rb.returncode == 1, f"expected counterexample exit 1, got {rb.returncode}: {rb.stdout}"
    brep = json.loads(rb.stdout)
    assert brep["ok"] is False
    fr = brep["fuzz"][0]
    assert fr["status"] == "counterexample", fr
    assert "x" in fr["inputs"], fr
    assert int(fr["inputs"]["x"]) < -1, fr

    if has_z3:
        rs = _run_forge("verify", "--smt", "--proof-report", "json", bad)
        assert rs.returncode == 1, f"expected SMT counterexample exit 1, got {rs.returncode}: {rs.stdout}"
        srep = json.loads(rs.stdout)
        assert srep["ok"] is False, srep
        sr = srep["smt"]["results"][0]
        assert sr["status"] == "counterexample", sr
        assert "x" in sr["inputs"] and int(sr["inputs"]["x"]) < -1, sr

        wrap = _write(td, "wrap.fg", (
            "fn inc_gt(x: int) -> int\n"
            "    requires x >= 0\n"
            "    ensures result > x\n"
            "{\n"
            "    return x + 1;\n"
            "}\n"
        ))
        rm = _run_forge("verify", "--smt", "--smt-domain", "mathematical_int", "--proof-report", "json", wrap)
        assert rm.returncode == 0, (rm.stdout, rm.stderr)
        assert json.loads(rm.stdout)["smt"]["results"][0]["status"] == "proved_smt"

        rbv = _run_forge("verify", "--smt", "--smt-domain", "bv64", "--proof-report", "json", wrap)
        assert rbv.returncode == 1, (rbv.stdout, rbv.stderr)
        bvr = json.loads(rbv.stdout)["smt"]["results"][0]
        assert bvr["status"] == "counterexample" and bvr["domain"] == "bv64", bvr
        assert bvr["inputs"]["x"] == (1 << 63) - 1, bvr

        divz = _write(td, "divz.fg", (
            "fn maybe_div(a: int, b: int) -> int\n"
            "    ensures result == result\n"
            "{\n"
            "    return a / b;\n"
            "}\n"
        ))
        rd = _run_forge("verify", "--smt", "--proof-report", "json", divz)
        assert rd.returncode == 1, (rd.stdout, rd.stderr)
        dr = json.loads(rd.stdout)["smt"]["results"][0]
        assert dr["status"] == "counterexample" and dr["inputs"]["b"] == 0, dr


def _test_method_contracts(td):
    ok_src = _write(td, "method_ok.fg", (
        "struct Counter { val: int }\n"
        "trait Step { fn bump(delta: int) -> int; }\n"
        "impl Step for Counter {\n"
        "    fn bump(c: Counter, delta: int) -> int\n"
        "        requires delta > 0\n"
        "        ensures result > c.val\n"
        "    {\n"
        "        return c.val + delta;\n"
        "    }\n"
        "}\n"
        "fn call_opaque(s: opaque Step, d: int) -> int { return s.bump(d); }\n"
        "fn main() -> int {\n"
        "    let c = Counter { val: 10 };\n"
        "    println(c.bump(5));\n"
        "    let o: opaque Step = Counter { val: 20 };\n"
        "    println(call_opaque(o, 7));\n"
        "    return 0;\n"
        "}\n"
    ))
    bad_req = _write(td, "method_bad_req.fg", (
        "struct Counter { val: int }\n"
        "impl Counter {\n"
        "    fn get(c: Counter) -> int\n"
        "        requires c.val > 0\n"
        "    {\n"
        "        return c.val;\n"
        "    }\n"
        "}\n"
        "fn main() -> int {\n"
        "    let c = Counter { val: -1 };\n"
        "    println(c.get());\n"
        "    return 0;\n"
        "}\n"
    ))
    for label, prefix in (("hosted", ()), ("python", ("--python",))):
        rp = _run_forge(*prefix, "run", ok_src)
        assert rp.returncode == 0 and rp.stdout.strip().splitlines() == ["15", "27"], (
            label, rp.stdout, rp.stderr
        )
        rb = _run_forge(*prefix, "run", bad_req)
        assert rb.returncode != 0 and "contract failed: caller broke requires of Counter__get" in rb.stderr, (
            label, rb.stderr
        )


def _test_strip_main_ignores_comments_and_strings():
    sys.path.insert(0, REPO)
    from forge_lang.verify import _strip_existing_main
    src = (
        '// Example: fn main() { return 0; }\n'
        'fn msg() -> str { return "fn main()"; }\n'
        'fn main() -> int { return 0; }\n'
    )
    out = _strip_existing_main(src)
    assert '// Example: fn main() { return 0; }' in out, out
    assert '"fn main()"' in out, out
    assert 'fn __qf_user_main() -> int' in out, out


def main():
    _test_strip_main_ignores_comments_and_strings()
    with tempfile.TemporaryDirectory(prefix="qasida_verify_") as td:
        _test_verify_catches_bug_and_passes_valid(td)
        _test_method_contracts(td)
    print("verify_v1: all checks passed")


if __name__ == "__main__":
    main()
