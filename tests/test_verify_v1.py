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

        # SMT v2: interprocedural contract summary (proves callee requires & uses ensures).
        summary_ok = _write(td, "smt_summary_ok.fg", (
            "fn double_pos(n: int) -> int\n"
            "    requires n > 0\n"
            "    ensures result >= 2\n"
            "{\n"
            "    return n + n;\n"
            "}\n"
            "fn use_double(k: int) -> int\n"
            "    requires k >= 5\n"
            "    ensures result >= 2\n"
            "{\n"
            "    return double_pos(k);\n"
            "}\n"
        ))
        rsum = _run_forge("verify", "--smt", "--proof-report", "json", summary_ok)
        assert rsum.returncode == 0, (rsum.stdout, rsum.stderr)
        assert json.loads(rsum.stdout)["smt"]["status"] == "proved_smt", rsum.stdout

        # SMT v2: interprocedural summary catches violated callee requires.
        summary_bad = _write(td, "smt_summary_bad.fg", (
            "fn double_pos(n: int) -> int\n"
            "    requires n > 0\n"
            "    ensures result >= 2\n"
            "{\n"
            "    return n + n;\n"
            "}\n"
            "fn bad_caller(k: int) -> int\n"
            "    requires k >= 0\n"
            "    ensures result >= 0\n"
            "{\n"
            "    return double_pos(k);\n"
            "}\n"
        ))
        rsum_b = _run_forge("verify", "--smt", "--proof-report", "json", summary_bad)
        assert rsum_b.returncode == 1, (rsum_b.stdout, rsum_b.stderr)
        assert json.loads(rsum_b.stdout)["smt"]["status"] == "counterexample", rsum_b.stdout

        # SMT v2: struct invariant + impl method verification.
        struct_ok = _write(td, "smt_struct_ok.fg", (
            "struct Positive { val: int; invariant val > 0; }\n"
            "impl Positive {\n"
            "    fn add_pos(p: Positive, d: int) -> int\n"
            "        requires d > 0\n"
            "        ensures result >= 2\n"
            "    {\n"
            "        return p.val + d;\n"
            "    }\n"
            "}\n"
        ))
        rst = _run_forge("verify", "--smt", "--proof-report", "json", struct_ok)
        assert rst.returncode == 0, (rst.stdout, rst.stderr)
        rst_j = json.loads(rst.stdout)
        assert rst_j["smt"]["results"][0]["function"] == "Positive__add_pos", rst_j
        assert rst_j["smt"]["results"][0]["status"] == "proved_smt", rst_j

        # SMT v2: inductive while loop verification via leading assert(invariant).
        loop_ok = _write(td, "smt_loop_ok.fg", (
            "fn count_to(n: int) -> int\n"
            "    requires n >= 0\n"
            "    ensures result == n\n"
            "{\n"
            "    let mut i: int = 0;\n"
            "    while i < n {\n"
            "        assert(i >= 0 && i <= n, \"loop inv\");\n"
            "        i = i + 1;\n"
            "    }\n"
            "    return i;\n"
            "}\n"
        ))
        rlp = _run_forge("verify", "--smt", "--proof-report", "json", loop_ok)
        assert rlp.returncode == 0, (rlp.stdout, rlp.stderr)
        assert json.loads(rlp.stdout)["smt"]["results"][0]["status"] == "proved_smt", rlp.stdout

        # Unannotated loop widens cleanly to unknown (soundness).
        loop_unk = _write(td, "smt_loop_unk.fg", (
            "fn no_inv(n: int) -> int\n"
            "    requires n >= 0\n"
            "    ensures result >= 0\n"
            "{\n"
            "    let mut i: int = 0;\n"
            "    while i < n {\n"
            "        i = i + 1;\n"
            "    }\n"
            "    return i;\n"
            "}\n"
        ))
        rlu = _run_forge("verify", "--smt", "--proof-report", "json", loop_unk)
        assert rlu.returncode == 0, (rlu.stdout, rlu.stderr)
        assert json.loads(rlu.stdout)["smt"]["results"][0]["status"] == "unknown", rlu.stdout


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
