"""Own test: rich plain `qasida check` diagnostics (30 Dec 2026).

Default dispatch (hosted-first) plain check must show every
collected error with code, location, snippet, caret, hint, and
the explain pointer -- the same friendly format as the Python
path -- without needing --error-format json. The hosted checker
still runs first: a clean file, argparse errors, dump flags,
and a missing file keep their exact hosted behaviour, and JSON
output is unchanged. QASIDA_RICH_DIAGNOSTICS=0 restores the
one-line hosted error.
"""

import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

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


def run_cli(*args, env_extra=None, cwd=None):
    env = dict(os.environ)
    env.pop("QASIDA_COMPILER", None)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, os.path.join(REPO, "forge.py"), *args],
        cwd=cwd or REPO, capture_output=True, text=True,
        check=False, env=env)


def write(td, name, text):
    path = os.path.join(td, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


MULTI = ("fn helper(x: int) -> int {\n"
         "    return x + missing_one;\n"
         "}\n"
         "fn main() {\n"
         "    let a: int = \"text\";\n"
         "    println(unknown_fn(1, 2));\n"
         "    println(missing_two);\n"
         "}\n")
PARSE_MULTI = ("fn main() {\n"
               "    let x: int = ;\n"
               "    println(missing_a);\n"
               "}\n"
               "fn other() {\n"
               "    let y: int = ;\n"
               "}\n")
STALE = ("fn helper(x: int) -> int { return x + 1; }\n"
         "fn main() -> int {\n    println(oldname(2));\n"
         "    println(oldname(3));\n    println(oldname(4));\n"
         "    return 0;\n}\n")
IMPORT_MULTI = ("import \"json.fg\";\n"
                "fn main() {\n"
                "    println(missing_a);\n"
                "    println(missing_b);\n"
                "}\n")


def main():
    # A default argument violating requires is a contract
    # error (E501), not an arity error (E302).
    sys.path.insert(0, REPO)
    from forge_lang.errors import classify_error_code
    check("default-arg contract code E501",
          classify_error_code(
              "default argument violates requires of 'f' (x > 0)")
          == "E501")
    with tempfile.TemporaryDirectory() as td:
        multi = write(td, "multi.fg", MULTI)
        # Default dispatch, plain check: all 4 errors, rich.
        proc = run_cli("check", multi)
        err = proc.stderr
        check("plain check exit 1", proc.returncode == 1,
              proc.stdout + err)
        check("plain check all 4 errors",
              err.count("error[E") == 4
              and "missing_one" in err and "missing_two" in err
              and "unknown_fn" in err
              and "declared int but initialised with str" in err,
              err)
        check("plain check codes+locations",
              "error[E201]" in err and "error[E301]" in err
              and "error[E202]" in err
              and f"{multi}:2:16" in err and f"{multi}:7:13" in err,
              err)
        check("plain check snippet+caret+hint+explain",
              "return x + missing_one;" in err and "^" in err
              and err.count("hint:") == 4
              and "run `qasida explain E201` for details" in err,
              err)
        check("plain check no one-line hosted prefix",
              "qasida: error:" not in err, err)

        # Same output as the Python path, byte for byte.
        py = run_cli("--python", "check", multi)
        check("plain check matches python path",
              py.returncode == 1 and py.stderr == err,
              py.stderr + "\n---\n" + err)

        # Parse recovery: both syntax errors + the name error.
        parse = write(td, "parse.fg", PARSE_MULTI)
        proc = run_cli("check", parse)
        check("plain check parse recovery all errors",
              proc.returncode == 1
              and proc.stderr.count("error[E102]") == 2
              and proc.stderr.count("error[E201]") == 1,
              proc.stderr)

        # Refactoring cascade without JSON: every stale site.
        stale = write(td, "stale.fg", STALE)
        proc = run_cli("check", stale)
        check("plain check refactor all sites",
              proc.returncode == 1
              and proc.stderr.count("error[E202]") == 3,
              proc.stderr)

        # Import file: both errors in one function surface.
        imp = write(td, "imp.fg", IMPORT_MULTI)
        proc = run_cli("check", imp)
        check("plain check import file all errors",
              proc.returncode == 1
              and proc.stderr.count("error[E201]") == 2
              and "missing_a" in proc.stderr
              and "missing_b" in proc.stderr,
              proc.stderr)

        # Mode/freestanding flags keep rich output.
        for flags in (("--mode", "fast"), ("--freestanding",),
                      ("--target", "native")):
            proc = run_cli("check", *flags, multi)
            check(f"plain check rich with {' '.join(flags)}",
                  proc.returncode == 1
                  and proc.stderr.count("error[E") == 4,
                  proc.stderr)

        # Clean file: exact hosted success, no diagnostics.
        ok = write(td, "ok.fg", "fn main() -> int { return 0; }\n")
        proc = run_cli("check", ok)
        check("plain check ok exact",
              proc.returncode == 0 and proc.stdout == "ok: no errors\n"
              and proc.stderr == "",
              proc.stdout + proc.stderr)

        # Missing file: exact hosted one-liner preserved.
        missing = os.path.join(td, "nope.fg")
        proc = run_cli("check", missing)
        check("plain check missing file exact",
              proc.returncode == 1
              and proc.stderr == f"qasida: error: file not found: {missing}\n",
              proc.stdout + proc.stderr)

        # Argparse error: exit 2, usage, no rich rendering.
        proc = run_cli("check", "--bogus", ok)
        check("plain check argparse exact",
              proc.returncode == 2 and "unrecognized arguments" in proc.stderr
              and "error[E" not in proc.stderr,
              proc.stdout + proc.stderr)

        # Dump flags stay on the hosted path verbatim.
        proc = run_cli("check", "--dump-effects", multi)
        check("dump flag hosted verbatim",
              proc.returncode == 1
              and proc.stderr.startswith("qasida: error: 2:16:")
              and "error[E" not in proc.stderr,
              proc.stdout + proc.stderr)

        # Opt-out restores the one-line hosted error.
        proc = run_cli("check", multi,
                       env_extra={"QASIDA_RICH_DIAGNOSTICS": "0"})
        check("rich diagnostics opt-out",
              proc.returncode == 1
              and proc.stderr.startswith("qasida: error: 2:16:")
              and "error[E" not in proc.stderr,
              proc.stdout + proc.stderr)

        # JSON format unchanged: all errors, same schema.
        proc = run_cli("check", "--error-format", "json", multi)
        data = json.loads(proc.stdout)
        check("json unchanged all errors",
              proc.returncode == 1 and data["error_count"] == 4
              and [d["code"] for d in data["diagnostics"]]
              == ["E201", "E301", "E202", "E201"]
              and all(d["hint"] for d in data["diagnostics"]),
              proc.stdout)

    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
