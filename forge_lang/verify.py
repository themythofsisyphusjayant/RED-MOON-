"""Contract-to-oracle verifier (`qasida verify`).

Combines three verification layers over a Qasida program:
  1. Static interval/difference proof counts from `contracts.ContractAnalysis`.
  2. Property-based contract fuzzing (`--fuzz`, zero external dependencies):
     synthesizes a native Qasida harness with deterministic LCG-seeded inputs
     plus boundary values, guards calls with `requires`, and executes the
     compiled safe-mode binary so `ensures`, overflow, div-by-zero, and
     invariant checks act as an independent oracle.
  3. Opt-in Z3 SMT escalation (`--smt`): when `z3-solver` is installed,
     attempts to discharge linear/boolean integer contracts and report concrete
     counterexamples; when absent, reports `available: false` honestly.
"""

import json
import os
import subprocess
import sys
import tempfile

from .checker import Checker, make_target
from .compiler import build, load_program
from .contracts import ContractAnalysis, clause_text
from .errors import ForgeError
from .pretty import fmt_expr

_FUZZ_SCALARS = ("int", "float", "bool")
_INT_EDGES = (0, 1, -1, 2, -2, 7, 10, -10, 100, -100, 1000, -1000)


def _fuzzable_funcs(program):
    out = []
    for fn in program.funcs:
        if getattr(fn, "type_params", None):
            continue
        if getattr(fn, "is_extern", False):
            continue
        if fn.name == "main":
            continue
        if getattr(fn, "requires", None) is None and getattr(fn, "ensures", None) is None:
            continue
        if fn.params and all(pt in _FUZZ_SCALARS for _pn, pt in fn.params):
            out.append(fn)
    return out


def _harness_preamble(seed):
    return (
        f"fn __qf_next(s: int) -> int {{\n"
        f"    return (wrapping_add(wrapping_mul(s, 1103515245), 12345)) & 2147483647;\n"
        f"}}\n"
        f"fn __qf_int(s: int, idx: int) -> int {{\n"
        f"    let edges: [int] = [{', '.join(str(v) for v in _INT_EDGES)}];\n"
        f"    if idx < len(edges) {{\n"
        f"        return edges[idx];\n"
        f"    }}\n"
        f"    return (s % 2001) - 1000;\n"
        f"}}\n"
        f"fn __qf_float(s: int, idx: int) -> float {{\n"
        f"    return (__qf_int(s, idx) as float) / 10.0;\n"
        f"}}\n"
        f"fn __qf_bool(s: int, idx: int) -> bool {{\n"
        f"    return ((s + idx) % 2) == 0;\n"
        f"}}\n"
        f"fn __qf_digit(d: int) -> str {{\n"
        f"    return substr(\"0123456789\", d, 1);\n"
        f"}}\n"
        f"fn __qf_i2s(v: int) -> str {{\n"
        f"    if v == 0 {{ return \"0\"; }}\n"
        f"    let mut n: int = v;\n"
        f"    let mut neg: bool = false;\n"
        f"    if n < 0 {{\n"
        f"        neg = true;\n"
        f"        n = wrapping_neg(n);\n"
        f"    }}\n"
        f"    let mut out: str = \"\";\n"
        f"    while n > 0 {{\n"
        f"        out = __qf_digit(n % 10) + out;\n"
        f"        n = n / 10;\n"
        f"    }}\n"
        f"    if neg {{ return \"-\" + out; }}\n"
        f"    return out;\n"
        f"}}\n"
        f"fn __qf_b2s(v: bool) -> str {{\n"
        f"    if v {{ return \"true\"; }}\n"
        f"    return \"false\";\n"
        f"}}\n"
        f"fn __qf_f2s(v: float) -> str {{\n"
        f"    let scaled: int = (v * 10.0) as int;\n"
        f"    let mut a: int = scaled;\n"
        f"    let mut sign: str = \"\";\n"
        f"    if a < 0 {{ sign = \"-\"; a = wrapping_neg(a); }}\n"
        f"    return sign + __qf_i2s(a / 10) + \".\" + __qf_i2s(a % 10);\n"
        f"}}\n"
        f"// seed={seed}\n"
    )


def _strip_existing_main(source):
    """Rename user `fn main` using the lexer so comments/strings stay untouched."""
    from .lexer import tokenize
    try:
        toks = tokenize(source)
    except ForgeError:
        return source
    lines = source.splitlines(keepends=True)
    line_offsets = [0]
    for ln in lines:
        line_offsets.append(line_offsets[-1] + len(ln))
    replacements = []
    for i in range(len(toks) - 2):
        t0, t1, t2 = toks[i], toks[i + 1], toks[i + 2]
        if (t0.kind == "KEYWORD" and t0.value == "fn"
                and t1.kind == "IDENT" and t1.value == "main"
                and t2.kind == "OP" and t2.value == "("):
            start = line_offsets[t1.line - 1] + (t1.col - 1)
            replacements.append((start, start + 4))
    out = source
    for start, end in reversed(replacements):
        out = out[:start] + "__qf_user_main" + out[end:]
    return out


def _gen_single_harness(source, fn, trials, seed):
    arg_decls = []
    arg_names = []
    for i, (pn, pt) in enumerate(fn.params):
        vname = f"__a{i}"
        arg_names.append(vname)
        gen = {"int": "__qf_int", "float": "__qf_float", "bool": "__qf_bool"}[pt]
        arg_decls.append(f"        __s = __qf_next(__s);\n        let {vname}: {pt} = {gen}(__s, __i);")
    req_expr = fmt_expr(fn.requires) if getattr(fn, "requires", None) is not None else "true"
    binds = "\n".join(f"        let {pn}: {pt} = __a{i};" for i, (pn, pt) in enumerate(fn.params))
    call_args = ", ".join(arg_names)
    invoke = (
        f"            let __ignored = {fn.name}({call_args});\n"
        if fn.ret != "void"
        else f"            {fn.name}({call_args});\n"
    )
    fmt_fn = {"int": "__qf_i2s", "float": "__qf_f2s", "bool": "__qf_b2s"}
    print_args = "\n".join(
        f'            eprintln("__QF_K__{pn}=" + {fmt_fn[pt]}({pn}));'
        for pn, pt in fn.params
    )
    harness_main = (
        "fn main() -> int {\n"
        f"    let mut __s: int = {seed};\n"
        "    let mut __tested: int = 0;\n"
        "    let mut __i: int = 0;\n"
        f"    while __i < {trials} {{\n"
        + "\n".join(arg_decls) + "\n"
        + binds + "\n"
        f"        if ({req_expr}) {{\n"
        f"            __tested = __tested + 1;\n"
        f"            eprintln(\"__QF_INPUT__\");\n"
        + print_args + "\n"
        + invoke +
        "        }\n"
        "        __i = __i + 1;\n"
        "    }\n"
        "    println(__tested);\n"
        "    return 0;\n"
        "}\n"
    )
    return _strip_existing_main(source) + "\n\n" + _harness_preamble(seed) + harness_main


def _parse_last_input(stderr_text):
    marker = "__QF_INPUT__"
    idx = stderr_text.rfind(marker)
    if idx < 0:
        return {}
    inputs = {}
    for line in stderr_text[idx + len(marker):].splitlines():
        s = line.strip()
        if s.startswith("__QF_K__") and "=" in s:
            k, v = s[len("__QF_K__"):].split("=", 1)
            inputs[k] = v
    return inputs


def _fuzz_function(source, source_dir, fn, trials, seed):
    import threading
    lock = globals().setdefault("_BUILD_LOCK", threading.Lock())
    with tempfile.TemporaryDirectory(prefix="qasida_fuzz_") as td:
        src_path = os.path.join(td, "harness.fg")
        exe_path = os.path.join(td, "harness")
        with open(src_path, "w", encoding="utf-8") as f:
            f.write(_gen_single_harness(source, fn, trials, seed))
        # Ensure relative imports next to the original file still resolve safely.
        env_cwd = source_dir or os.getcwd()
        try:
            with lock:
                old_cwd = os.getcwd()
                os.chdir(env_cwd)
                try:
                    build(src_path, exe_path, mode="safe")
                finally:
                    os.chdir(old_cwd)
        except ForgeError as e:
            return {
                "function": fn.name,
                "status": "skipped",
                "reason": str(e),
                "tested": 0,
                "trials": trials,
            }
        try:
            proc = subprocess.run(
                [exe_path], capture_output=True, text=True, timeout=15, check=False,
            )
        except subprocess.TimeoutExpired:
            return {
                "function": fn.name,
                "status": "timeout",
                "tested": 0,
                "trials": trials,
            }
        if proc.returncode == 0:
            last_line = (proc.stdout.strip().splitlines() or ["0"])[-1]
            tested = int(last_line) if last_line.isdigit() else 0
            return {
                "function": fn.name,
                "status": "passed",
                "tested": tested,
                "trials": trials,
            }
        err_lines = [ln for ln in proc.stderr.splitlines() if ln.strip() and ln.strip() != "__QF_INPUT__" and "=" not in ln[:24]]
        return {
            "function": fn.name,
            "status": "counterexample",
            "trials": trials,
            "inputs": _parse_last_input(proc.stderr),
            "error": err_lines[-1] if err_lines else proc.stderr.strip(),
        }


def _check_smt(program, domain="mathematical_int"):
    from .smt import verify_smt
    return verify_smt(program, domain=domain)


def _static_entries(analysis):
    entries = []
    for fn in analysis.order:
        rp, rr, ep, er = analysis.counts[fn.name]
        req = getattr(fn, "requires", None)
        ens = getattr(fn, "ensures", None)
        if req is None and ens is None:
            continue
        status = "proved" if (rr == 0 and er == 0) else "runtime"
        entries.append({
            "kind": "fn",
            "name": fn.name,
            "requires": clause_text(req) if req is not None else None,
            "ensures": clause_text(ens) if ens is not None else None,
            "requires_proved": rp,
            "requires_runtime": rr,
            "ensures_proved": ep,
            "ensures_runtime": er,
            "status": status,
        })
    for sd in analysis.inv_order:
        p, r = analysis.inv_counts[sd.name]
        entries.append({
            "kind": "struct_invariant",
            "name": sd.name,
            "invariant": clause_text(sd.invariant),
            "proved": p,
            "runtime": r,
            "status": "proved" if r == 0 else "runtime",
        })
    return entries


def verify_file(path, *, fuzz=False, smt=False, smt_domain="mathematical_int", trials=64, seed=1337):
    """Verify contracts in `path` and return a deterministic proof report dict."""
    with open(path, encoding="utf-8") as f:
        source = f.read()
    program = load_program(path)
    Checker(program, target=make_target("native", mode="safe")).check(require_main=False)
    analysis = ContractAnalysis(program).run()
    contracts = _static_entries(analysis)
    fuzz_results = []
    if fuzz:
        source_dir = os.path.dirname(os.path.abspath(path))
        for fn in _fuzzable_funcs(program):
            fuzz_results.append(_fuzz_function(source, source_dir, fn, trials, seed))
    smt_report = _check_smt(program, domain=smt_domain) if smt else None
    has_failure = any(r["status"] in ("counterexample", "timeout") for r in fuzz_results)
    if smt_report and smt_report["status"] == "counterexample":
        has_failure = True
    return {
        "schema_version": "1.0",
        "file": path,
        "ok": not has_failure,
        "contracts": contracts,
        "fuzz": fuzz_results if fuzz else None,
        "smt": smt_report,
    }


def format_verify_report(report, fmt="text"):
    if fmt == "json":
        return json.dumps(report, indent=2) + "\n"
    lines = [f"verify: {report['file']} ({'ok' if report['ok'] else 'FAILED'})"]
    for c in report["contracts"]:
        if c["kind"] == "fn":
            lines.append(
                f"  fn {c['name']}: {c['status']} "
                f"(req {c['requires_proved']}p/{c['requires_runtime']}r, "
                f"ens {c['ensures_proved']}p/{c['ensures_runtime']}r)"
            )
        else:
            lines.append(f"  struct {c['name']}: {c['status']} ({c['proved']}p/{c['runtime']}r)")
    if report["fuzz"] is not None:
        for r in report["fuzz"]:
            if r["status"] == "counterexample":
                lines.append(f"  fuzz {r['function']}: COUNTEREXAMPLE {r.get('inputs', {})} — {r['error']}")
            elif r["status"] == "passed":
                lines.append(f"  fuzz {r['function']}: passed ({r['tested']}/{r['trials']} valid trials)")
            else:
                lines.append(f"  fuzz {r['function']}: {r['status']} ({r.get('reason', '')})")
    if report["smt"] is not None:
        lines.append(f"  smt: {report['smt']['status']} ({report['smt']['note']})")
        for r in report["smt"].get("results", []):
            extra = f" inputs={r['inputs']}" if "inputs" in r else (f" ({r['reason']})" if "reason" in r else "")
            lines.append(f"    fn {r['function']}: {r['status']}{extra}")
    return "\n".join(lines) + "\n"


def _main():
    if len(sys.argv) < 2:
        print("usage: python3 -m forge_lang.verify <file.fg>", file=sys.stderr)
        return 2
    rep = verify_file(sys.argv[1], fuzz=True)
    print(format_verify_report(rep, "json"), end="")
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(_main())
