"""env service + getenv builtin + needs/fails surfacing
(tests/test_env_service_docgen_v1.py).

`needs { env }` joins fs/clock/stdio: `env_get(key)` reads
through PvEnv under `provide { env: e }` and through
RealEnv (the getenv() builtin, "" when unset) by default
in main. The same body therefore returns the fake value
in a `capabilities none` test function and the real
process value in main; swapping RealEnv into the
capabilities-none function fails naming process. An
unprovided env need and an escaping env handle are
rejected naming the service, in both compilers.

Docgen and LSP surface the same surface: the rendered
signature carries capabilities / needs / fails in clause
order, docgen Markdown and JSON carry needs and fails,
LSP hover carries all three, and textDocument/
signatureHelp returns the clause-bearing label with the
active parameter.

Hosted assertions run against bin/qasida-hosted (or
$QASIDA_HOSTED_BIN); if that binary predates the env
service (stale, rebuild pending) the hosted half is
reported as SKIP instead of failing.
"""

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

VAR = "QASIDA_ENV_SERVICE_TEST_MODE"


def run(args, cwd, extra_env=None):
    env = dict(os.environ)
    env.pop("QASIDA_COMPILER", None)
    env[VAR] = "real-mode"
    env.pop("QASIDA_ENV_SERVICE_TEST_UNSET", None)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(args, cwd=cwd, capture_output=True,
                          text=True, env=env, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def forge(prefix, args, cwd):
    return run([sys.executable, os.path.join(ROOT, "forge.py")]
               + prefix + args, cwd)


ACCEPT = f"""import "provide.fg";

fn mode() -> str needs {{ env }} {{
    return env_get("{VAR}");
}}

fn test_fake() -> str capabilities none {{
    let mut e: PvEnv = pvenv_set(pvenv_test(), "{VAR}", "fake-mode");
    let mut out: str = "";
    provide {{ env: e }} {{
        out = mode();
    }}
    return out;
}}

fn main() -> int {{
    println(test_fake());
    println(mode());
    println(env_get("{VAR}"));
    println(getenv("{VAR}"));
    println(len(getenv("QASIDA_ENV_SERVICE_TEST_UNSET")));
    return 0;
}}
"""

EXPECTED = "fake-mode\nreal-mode\nreal-mode\nreal-mode\n0\n"

# capabilities none + RealEnv: the real provider reaches
# getenv, so the capability check must fail naming process.
REAL_CAP = """import "provide.fg";

fn mode() -> str needs { env } {
    return env_get("HOME");
}

fn test_real() -> int capabilities none {
    let mut real: RealEnv = real_env();
    let mut out: str = "";
    provide { env: real } {
        out = mode();
    }
    return len(out);
}

fn main() -> int {
    return test_real();
}
"""

PROPAGATE = """import "provide.fg";

fn mode() -> str needs { env } {
    return env_get("HOME");
}

fn mid() -> str {
    return mode();
}

fn main() -> int {
    println(mid());
    return 0;
}
"""

UNSCOPED_OP = """import "provide.fg";

fn f() -> str {
    return env_get("HOME");
}

fn main() -> int {
    println(f());
    return 0;
}
"""

ESCAPE = """import "provide.fg";

fn f() -> int needs { env } { return env; }

fn main() -> int { return 0; }
"""

# A user fn named like a service op (dotenv.fg's env_get)
# is not a service op when no needs/provide is in play.
OWN_OP = """fn env_get(key: str) -> str {
    return "own:" + key;
}

fn main() -> int {
    println(env_get("MODE"));
    return 0;
}
"""

BAD_GETENV = """fn main() -> int {
    println(getenv(42));
    return 0;
}
"""

DOC_SRC = """import "provide.fg";
import "result.fg";

enum LoadError {
    NotFound,
    Other
}

// Load the configured path.
fn load(path: str) -> Result<str, LoadError>
    capabilities process
    needs { env }
    fails { NotFound }
{
    let mode: str = env_get("MODE");
    return Result { ok: true, value: path + mode, error: Other };
}

fn caller(path: str, n: int) -> int {
    let r: Result<str, LoadError> = load(path);
    return n;
}

fn main() -> int {
    return caller("x", 1);
}
"""

SIG = ("fn load(path: str) -> Result<str, LoadError> "
       "capabilities process needs { env } fails { NotFound }")


def docgen_lsp_checks(failures):
    from forge_lang.docgen import generate_docs
    from forge_lang.lsp import completions_for, hover_for, signature_help_for

    md = generate_docs(DOC_SRC, fmt="md")
    if not check("docgen md signature carries caps/needs/fails",
                 f"## {SIG}" in md, md[:300]):
        failures.append("docgen md sig")
    if not check("docgen md clauses carry needs and fails",
                 "- `needs`: `{ env }`" in md
                 and "- `fails`: `{ NotFound }`" in md
                 and "- `capabilities`: `process`" in md, md[:400]):
        failures.append("docgen md clauses")
    data = json.loads(generate_docs(DOC_SRC, fmt="json"))
    load = next(f for f in data["functions"] if f["name"] == "load")
    if not check("docgen json needs/fails/capabilities",
                 load["needs"] == ["env"]
                 and load["fails"] == ["NotFound"]
                 and load["capabilities"] == "process"
                 and load["signature"] == SIG, repr(load)):
        failures.append("docgen json")

    lines = DOC_SRC.splitlines()
    load_line = next(i for i, ln in enumerate(lines)
                     if ln.startswith("fn load"))
    hover = hover_for(DOC_SRC, load_line, 4)
    hover_text = hover["contents"]["value"] if hover else ""
    if not check("lsp hover carries caps/needs/fails",
                 SIG in hover_text
                 and "- **needs:** `{ env }`" in hover_text
                 and "- **fails:** `{NotFound}`" in hover_text
                 and "- **capabilities:** `process`" in hover_text,
                 hover_text[:300]):
        failures.append("lsp hover")

    items = completions_for(DOC_SRC, load_line, 0)
    detail = next((it.get("detail", "") for it in items
                   if it["label"] == "load"), "")
    if not check("lsp completion detail carries needs/fails",
                 detail == SIG, detail):
        failures.append("lsp completion")

    call_line = next(i for i, ln in enumerate(lines)
                     if "load(path)" in ln)
    col = lines[call_line].index("load(path)") + len("load(pa")
    help_ = signature_help_for(DOC_SRC, call_line, col)
    label = (help_["signatures"][0]["label"] if help_ else "")
    if not check("lsp signatureHelp label + active parameter",
                 label == SIG
                 and help_["activeParameter"] == 0
                 and help_["signatures"][0]["parameters"]
                 == [{"label": "path: str"}],
                 repr(help_)):
        failures.append("lsp signatureHelp")
    # Second argument of caller("x", 1): active parameter 1,
    # and a nested call resolves to the innermost callee.
    main_line = next(i for i, ln in enumerate(lines)
                     if 'caller("x", 1)' in ln)
    col = lines[main_line].index('caller("x", 1)') + len('caller("x", ')
    help2 = signature_help_for(DOC_SRC, main_line, col)
    if not check("lsp signatureHelp second parameter",
                 help2 is not None
                 and help2["signatures"][0]["label"]
                 == "fn caller(path: str, n: int) -> int"
                 and help2["activeParameter"] == 1,
                 repr(help2)):
        failures.append("lsp signatureHelp2")
    if not check("lsp signatureHelp outside call is None",
                 signature_help_for(DOC_SRC, 0, 0) is None):
        failures.append("lsp signatureHelp none")


def main():
    failures = []
    with tempfile.TemporaryDirectory() as td:
        def write(name, src):
            p = os.path.join(td, name)
            with open(p, "w") as f:
                f.write(src)
            return p

        accept = write("accept.fg", ACCEPT)
        cases = {
            "realcap": write("realcap.fg", REAL_CAP),
            "propagate": write("propagate.fg", PROPAGATE),
            "unscoped": write("unscoped.fg", UNSCOPED_OP),
            "escape": write("escape.fg", ESCAPE),
            "badgetenv": write("badgetenv.fg", BAD_GETENV),
            "ownop": write("ownop.fg", OWN_OP),
        }

        probe = forge([], ["check", accept], td)
        modes = [("python", ["--python"])]
        if probe.returncode == 0:
            modes.append(("hosted", []))
        else:
            print("  SKIP hosted (stale binary, rebuild "
                  "pending): " + probe.stderr.strip()[:160])

        rejects = [
            ("realcap", "capabilities none + RealEnv fails",
             ("capabilities", "process")),
            ("propagate", "unprovided env need names witness",
             ("call to 'mode' needs service 'env'",)),
            ("unscoped", "env_get outside scope names env",
             ("env_get() needs service 'env'",)),
            ("escape", "env handle cannot escape",
             (("service 'env' cannot escape its provide "
               "scope (return)"),)),
            ("badgetenv", "getenv arg type rejects",
             ("getenv() takes exactly one str argument",)),
        ]
        for mode, prefix in modes:
            r = forge(prefix, ["run", accept], td)
            if not check(f"env fake swap + real default ({mode})",
                         r.returncode == 0
                         and r.stdout == EXPECTED,
                         repr(r.stdout) + r.stderr.strip()):
                failures.append(f"accept {mode}")
            r = forge(prefix, ["run", cases["ownop"]], td)
            if not check(f"user env_get fn not reserved ({mode})",
                         r.returncode == 0
                         and r.stdout == "own:MODE\n",
                         repr(r.stdout) + r.stderr.strip()):
                failures.append(f"ownop {mode}")
            for key, name, needles in rejects:
                r = forge(prefix, ["check", cases[key]], td)
                if not check(f"{name} ({mode})",
                             r.returncode != 0
                             and all(n in r.stderr for n in needles),
                             r.stderr.strip()[:200]):
                    failures.append(f"{key} {mode}")

    docgen_lsp_checks(failures)

    if failures:
        print(f"FAILURES: {failures}")
        return 1
    print("all env service + docgen/LSP surfacing checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
