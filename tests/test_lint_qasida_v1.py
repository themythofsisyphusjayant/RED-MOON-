"""Own test: Qasida lint implementation parity.

The lint rules live in forge_lang/tools_qasida/lint.fg; this is
the minimal harness exception. It runs `qasida lint --json` over
the recorded battery and compares every finding field (code,
severity, message, line, col, hint, suggested_edits) against the
expectations captured from the previous implementation, then
builds and runs tests/lint_parity.fg (the Qasida-side test).

Run: python3 tests/test_lint_qasida_v1.py
"""

import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from forge_lang.lint import _cache_bin

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS {name}")
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


CASES = json.loads(r'''{
 "seeded": {
  "source": "import \"result.fg\";\nimport \"option.fg\";\nfn helper(x: int) -> Result<int, str> {\n    return Result { ok: true, value: x, error: \"\" };\n}\nfn main() -> int {\n    let unused_v = 3;\n    let mut never_written = 4;\n    let x = 1;\n    if true { let x = 2; println(x); }\n    helper(1);\n    write_file(\"a.txt\", \"b\");\n    println(x, never_written);\n    return 0;\n}\n",
  "kwargs": {},
  "findings": [
   {
    "code": "W003",
    "severity": "warning",
    "message": "unused import 'option.fg': no symbol it defines is used in this file",
    "line": 2,
    "col": 1,
    "hint": "remove the import, or use one of its symbols",
    "suggested_edits": [
     {
      "line": 2,
      "col": 1,
      "old": "import \"option.fg\";",
      "new": "",
      "kind": "unused-import"
     }
    ]
   },
   {
    "code": "W001",
    "severity": "warning",
    "message": "unused variable 'unused_v'; prefix it with '_' (_unused_v) if it is intentional",
    "line": 7,
    "col": 5,
    "hint": "rename to '_unused_v' or use the value",
    "suggested_edits": [
     {
      "line": 7,
      "col": 9,
      "old": "unused_v",
      "new": "_unused_v",
      "kind": "unused-variable"
     }
    ]
   },
   {
    "code": "W006",
    "severity": "warning",
    "message": "'never_written' is declared 'let mut' but is never written after declaration",
    "line": 8,
    "col": 5,
    "hint": "drop 'mut' (let never_written = ...) or write to it",
    "suggested_edits": []
   },
   {
    "code": "W005",
    "severity": "warning",
    "message": "binding 'x' shadows an outer binding of the same name",
    "line": 10,
    "col": 15,
    "hint": "rename one of the bindings so both stay readable",
    "suggested_edits": []
   },
   {
    "code": "W004",
    "severity": "warning",
    "message": "return value of 'helper' (Result<int, str>) is silently discarded",
    "line": 11,
    "col": 5,
    "hint": "check the Result<int, str> result, or bind it explicitly with 'let _ = helper(...);' if ignoring it is intentional",
    "suggested_edits": []
   },
   {
    "code": "W004",
    "severity": "warning",
    "message": "return value of 'write_file' (bool) is silently discarded",
    "line": 12,
    "col": 5,
    "hint": "check the bool result, or bind it explicitly with 'let _ = write_file(...);' if ignoring it is intentional",
    "suggested_edits": []
   }
  ]
 },
 "clean": {
  "source": "import \"result.fg\";\nfn helper(x: int) -> Result<int, str> {\n    return Result { ok: true, value: x, error: \"\" };\n}\nfn main() -> int {\n    let r = helper(1);\n    let ok: bool = write_file(\"a.txt\", \"b\");\n    if r.ok && ok { println(r.value); }\n    return 0;\n}\n",
  "kwargs": {},
  "findings": []
 },
 "w002": {
  "source": "fn helper(x: int) -> int { return x; }\nfn main() -> int { return 0; }\n",
  "kwargs": {},
  "findings": [
   {
    "code": "W002",
    "severity": "warning",
    "message": "unused function 'helper' is never called",
    "line": 1,
    "col": 1,
    "hint": "call it, export it, or remove it",
    "suggested_edits": []
   }
  ]
 },
 "w002_lib": {
  "source": "fn helper(x: int) -> int { return x; }\n",
  "kwargs": {},
  "findings": []
 },
 "w002_libflag": {
  "source": "fn helper(x: int) -> int { return x; }\nfn main() -> int { return 0; }\n",
  "kwargs": {
   "library": true
  },
  "findings": []
 },
 "allow": {
  "source": "import \"result.fg\";\nimport \"option.fg\";\nfn helper(x: int) -> Result<int, str> {\n    return Result { ok: true, value: x, error: \"\" };\n}\nfn main() -> int {\n    let unused_v = 3;\n    let mut never_written = 4;\n    let x = 1;\n    if true { let x = 2; println(x); }\n    helper(1);\n    write_file(\"a.txt\", \"b\");\n    println(x, never_written);\n    return 0;\n}\n",
  "kwargs": {
   "allow": [
    "W005",
    "W006"
   ]
  },
  "findings": [
   {
    "code": "W003",
    "severity": "warning",
    "message": "unused import 'option.fg': no symbol it defines is used in this file",
    "line": 2,
    "col": 1,
    "hint": "remove the import, or use one of its symbols",
    "suggested_edits": [
     {
      "line": 2,
      "col": 1,
      "old": "import \"option.fg\";",
      "new": "",
      "kind": "unused-import"
     }
    ]
   },
   {
    "code": "W001",
    "severity": "warning",
    "message": "unused variable 'unused_v'; prefix it with '_' (_unused_v) if it is intentional",
    "line": 7,
    "col": 5,
    "hint": "rename to '_unused_v' or use the value",
    "suggested_edits": [
     {
      "line": 7,
      "col": 9,
      "old": "unused_v",
      "new": "_unused_v",
      "kind": "unused-variable"
     }
    ]
   },
   {
    "code": "W004",
    "severity": "warning",
    "message": "return value of 'helper' (Result<int, str>) is silently discarded",
    "line": 11,
    "col": 5,
    "hint": "check the Result<int, str> result, or bind it explicitly with 'let _ = helper(...);' if ignoring it is intentional",
    "suggested_edits": []
   },
   {
    "code": "W004",
    "severity": "warning",
    "message": "return value of 'write_file' (bool) is silently discarded",
    "line": 12,
    "col": 5,
    "hint": "check the bool result, or bind it explicitly with 'let _ = write_file(...);' if ignoring it is intentional",
    "suggested_edits": []
   }
  ]
 },
 "shadow_param": {
  "source": "fn f(x: int) -> int { let x = 2; return x; }\nfn main() -> int { return f(1); }\n",
  "kwargs": {},
  "findings": [
   {
    "code": "W005",
    "severity": "warning",
    "message": "binding 'x' shadows an outer binding of the same name",
    "line": 1,
    "col": 23,
    "hint": "rename one of the bindings so both stay readable",
    "suggested_edits": []
   }
  ]
 },
 "shadow_for": {
  "source": "fn main() -> int { let i = 0; for i in 0..3 { println(i); } return i; }\n",
  "kwargs": {},
  "findings": [
   {
    "code": "W005",
    "severity": "warning",
    "message": "loop variable 'i' shadows an outer binding of the same name",
    "line": 1,
    "col": 31,
    "hint": "rename one of the bindings so both stay readable",
    "suggested_edits": []
   }
  ]
 },
 "for_body_same": {
  "source": "fn main() -> int { for i in 0..3 { let i = 9; println(i); } return 0; }\n",
  "kwargs": {},
  "findings": []
 },
 "same_scope": {
  "source": "fn main() -> int { let x = 1; let x = 2; return x; }\n",
  "kwargs": {},
  "findings": []
 },
 "mut_written": {
  "source": "fn touch(mut v: int) -> int { v = v + 1; return v; }\nfn main() -> int {\n    let mut a = 1; a = 2;\n    let mut b = 1; b += 2;\n    let mut c: [int] = [1]; push(c, 2);\n    let mut d = 1; let e = touch(d);\n    let mut g: [int] = [1]; g[0] = 5;\n    println(a, b, c, e, g);\n    return 0;\n}\n",
  "kwargs": {},
  "findings": []
 },
 "mut_readonly": {
  "source": "fn main() -> int { let mut a = 1; println(a); println(len([1, 2])); return a; }\n",
  "kwargs": {},
  "findings": [
   {
    "code": "W006",
    "severity": "warning",
    "message": "'a' is declared 'let mut' but is never written after declaration",
    "line": 1,
    "col": 20,
    "hint": "drop 'mut' (let a = ...) or write to it",
    "suggested_edits": []
   }
  ]
 },
 "underscore": {
  "source": "fn main() -> int { let _u = 1; let mut _m = 2; let x = 1; if true { let _x = 2; println(_x); } return x; }\n",
  "kwargs": {},
  "findings": []
 },
 "fn_value": {
  "source": "fn helper(x: int) -> int { return x; }\nfn main() -> int { let f = helper; return f(1); }\n",
  "kwargs": {},
  "findings": [
   {
    "code": "W002",
    "severity": "warning",
    "message": "unused function 'helper' is never called",
    "line": 1,
    "col": 1,
    "hint": "call it, export it, or remove it",
    "suggested_edits": []
   },
   {
    "code": "W001",
    "severity": "warning",
    "message": "unused variable 'f'; prefix it with '_' (_f) if it is intentional",
    "line": 2,
    "col": 20,
    "hint": "rename to '_f' or use the value",
    "suggested_edits": [
     {
      "line": 2,
      "col": 24,
      "old": "f",
      "new": "_f",
      "kind": "unused-variable"
     }
    ]
   }
  ]
 },
 "method_scope": {
  "source": "struct P { x: int; }\nimpl P {\n    fn get(self) -> int {\n        let unused_m = 3;\n        let mut never_w = 4;\n        let x = 1;\n        if true { let x = 2; println(x); }\n        return x + never_w;\n    }\n}\nfn main() -> int { let p = P { x: 1 }; return p.get(); }\n",
  "kwargs": {},
  "findings": [
   {
    "code": "W006",
    "severity": "warning",
    "message": "'never_w' is declared 'let mut' but is never written after declaration",
    "line": 5,
    "col": 9,
    "hint": "drop 'mut' (let never_w = ...) or write to it",
    "suggested_edits": []
   },
   {
    "code": "W005",
    "severity": "warning",
    "message": "binding 'x' shadows an outer binding of the same name",
    "line": 7,
    "col": 19,
    "hint": "rename one of the bindings so both stay readable",
    "suggested_edits": []
   }
  ]
 },
 "lambda_reset": {
  "source": "fn main() -> int { let x = 1; let f = fn(x: int) -> int { let y = x; return y; }; return f(x); }\n",
  "kwargs": {},
  "findings": [
   {
    "code": "W001",
    "severity": "warning",
    "message": "unused variable 'f'; prefix it with '_' (_f) if it is intentional",
    "line": 1,
    "col": 31,
    "hint": "rename to '_f' or use the value",
    "suggested_edits": [
     {
      "line": 1,
      "col": 35,
      "old": "f",
      "new": "_f",
      "kind": "unused-variable"
     }
    ]
   }
  ]
 },
 "strings_comments": {
  "source": "fn main() -> int { let unused_v = 3; println(\"unused_v helper\"); // unused_v\n return 0; }\n",
  "kwargs": {},
  "findings": [
   {
    "code": "W001",
    "severity": "warning",
    "message": "unused variable 'unused_v'; prefix it with '_' (_unused_v) if it is intentional",
    "line": 1,
    "col": 20,
    "hint": "rename to '_unused_v' or use the value",
    "suggested_edits": [
     {
      "line": 1,
      "col": 24,
      "old": "unused_v",
      "new": "_unused_v",
      "kind": "unused-variable"
     }
    ]
   }
  ]
 },
 "discarded_builtin": {
  "source": "fn main() -> int { try_read_file(\"x\"); file_exists(\"y\"); let ok = file_exists(\"z\"); println(ok); return 0; }\n",
  "kwargs": {},
  "findings": [
   {
    "code": "W004",
    "severity": "warning",
    "message": "return value of 'try_read_file' (Result<str, str>) is silently discarded",
    "line": 1,
    "col": 20,
    "hint": "check the Result<str, str> result, or bind it explicitly with 'let _ = try_read_file(...);' if ignoring it is intentional",
    "suggested_edits": []
   },
   {
    "code": "W004",
    "severity": "warning",
    "message": "return value of 'file_exists' (bool) is silently discarded",
    "line": 1,
    "col": 40,
    "hint": "check the bool result, or bind it explicitly with 'let _ = file_exists(...);' if ignoring it is intentional",
    "suggested_edits": []
   }
  ]
 },
 "extern_unused": {
  "source": "extern fn puts(s: str) -> int;\nfn main() -> int { return 0; }\n",
  "kwargs": {},
  "findings": []
 },
 "nested_fn": {
  "source": "fn main() -> int { let x = 1; fn inner(x: int) -> int { return x; } return inner(x); }\n",
  "kwargs": {},
  "findings": []
 }
}''')

KEYS = ("code", "severity", "message", "line", "col", "hint",
        "suggested_edits")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        for name, case in CASES.items():
            path = os.path.join(tmp, name + ".fg")
            with open(path, "w", encoding="utf-8") as f:
                f.write(case["source"])
            cmd = [sys.executable, os.path.join(REPO, "forge.py"),
                   "lint", "--json"]
            if case["kwargs"].get("library"):
                cmd.append("--lib")
            for code in case["kwargs"].get("allow", []):
                cmd += ["--allow", code]
            cmd.append(path)
            proc = subprocess.run(cmd, cwd=REPO,
                                  capture_output=True, text=True,
                                  check=False)
            try:
                got = [{k: d[k] for k in KEYS} for d in
                       json.loads(proc.stdout)["findings"]]
            except Exception:  # noqa: BLE001 — unparseable output = mismatch
                got = None
            check(f"parity {name}", got == case["findings"],
                  f"rc={proc.returncode} out={proc.stdout[:300]} "
                  f"err={proc.stderr[:300]}")
            want_rc = 1 if case["findings"] else 0
            check(f"exit {name}", proc.returncode == want_rc,
                  str(proc.returncode))

        # Qasida-side parity test.
        lint_bin = _cache_bin()
        stdlib = os.path.join(REPO, "forge_lang", "stdlib")
        proc = subprocess.run(
            [sys.executable, os.path.join(REPO, "forge.py"),
             "--python", "run",
             os.path.join(REPO, "tests", "lint_parity.fg"),
             "--", lint_bin, stdlib, tmp],
            cwd=REPO, capture_output=True, text=True, check=False)
        check("lint_parity.fg passes", proc.returncode == 0,
              proc.stdout[-500:] + proc.stderr[-500:])

    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
