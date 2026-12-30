"""Own test: Qasida pkg implementation parity.

The package manager lives in forge_lang/tools_qasida/pkg.fg;
this is the minimal harness exception. It drives
forge_lang.pkg.dispatch (the thin launcher) through the
init/add/list behaviour recorded from the previous Python
implementation, checks lock/verify and build/run/test, then
builds and runs tests/pkg_parity.fg (the Qasida-side test).

Run: python3 tests/test_pkg_qasida_v1.py
"""

import contextlib
import io
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from forge_lang import pkg as pkgmod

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


def call(argv, cwd, env=None):
    old = dict(os.environ)
    if env:
        os.environ.update(env)
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = pkgmod.dispatch(list(argv),
                                 os.path.join(REPO, "forge.py"),
                                 cwd)
    finally:
        os.environ.clear()
        os.environ.update(old)
    return rc, out.getvalue(), err.getvalue()


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def main():
    pkg_fg = os.path.join(REPO, "forge_lang", "tools_qasida",
                          "pkg.fg")
    check("pkg.fg exists", os.path.isfile(pkg_fg))
    launcher = read(os.path.join(REPO, "forge_lang", "pkg.py"))
    check("pkg.py is a thin launcher",
          len(launcher.splitlines()) < 160
          and "tools_qasida/pkg.fg" in launcher
          and "bootstrap_launcher" in launcher,
          f"{len(launcher.splitlines())} lines")

    with tempfile.TemporaryDirectory() as td:
        alpha = os.path.join(td, "alpha")
        beta = os.path.join(td, "beta")
        os.makedirs(alpha)
        os.makedirs(beta)

        rc, out, err = call([], alpha)
        check("no args usage",
              rc == 1 and err == "usage: qasida pkg "
              "<init|add|build|run|test|list> ...\n", err)
        rc, out, err = call(["bogus"], alpha)
        check("unknown subcommand",
              rc == 1 and err == "qasida pkg: unknown "
              "subcommand 'bogus'\n", err)
        rc, out, err = call(["list"], alpha)
        check("list without manifest",
              rc == 1 and "no forge.toml" in err, err)

        rc, out, err = call(["init", "my-pkg"], alpha)
        check("init", rc == 0 and out ==
              f"created package 'my-pkg' in {alpha}\n", out + err)
        check("init forge.toml", read(os.path.join(
            alpha, "forge.toml")) ==
            '[package]\nname = "my-pkg"\nversion = "0.1.0"\n'
            'description = ""\n\n[dependencies]\n\n'
            '# Lint rules to allow for this package, e.g. '
            'allow = "W005, W006".\n[lint]\nallow = ""\n')
        check("init skeleton files", all(os.path.isfile(
            os.path.join(alpha, rel)) for rel in (
                "src/main.fg", "tests/test_main.fg",
                "tests/smoke.fg", "README.md", "AGENTS.md",
                ".gitignore")))
        rc, out, err = call(["init", "my-pkg"], alpha)
        check("init refuses overwrite", rc == 1 and
              "refusing to overwrite existing file(s): "
              ".gitignore, AGENTS.md, README.md, forge.toml, "
              "src/main.fg, tests/smoke.fg, tests/test_main.fg"
              in err, err)

        rc, out, err = call(["init", "stats", "--lib"], beta)
        check("init --lib", rc == 0 and os.path.isfile(
            os.path.join(beta, "src", "lib.fg")), out + err)

        rc, out, err = call(["list"], alpha)
        check("list", rc == 0 and out == "my-pkg 0.1.0\n", out)

        rc, out, err = call(["add", "../beta"], alpha)
        check("add", rc == 0 and out ==
              "vendored 'stats' into vendor/stats/ (lib.fg)\n"
              'import it with: import "vendor/stats/lib.fg";\n',
              out + err)
        check("add vendored bytes", read(os.path.join(
            alpha, "vendor", "stats", "lib.fg")) == read(
                os.path.join(beta, "src", "lib.fg")))
        check("add dep recorded", 'stats = "../beta"\n' in
              read(os.path.join(alpha, "forge.toml")))

        rc, out, err = call(["lock"], alpha)
        check("lock", rc == 0 and out ==
              "wrote forge.lock (1 dependencies)\n", out + err)
        rc, out, err = call(["verify"], alpha)
        check("verify", rc == 0 and out ==
              "forge.lock verified: all vendored files match\n",
              out + err)
        with open(os.path.join(alpha, "vendor", "stats",
                               "lib.fg"), "w") as f:
            f.write("tampered\n")
        rc, out, err = call(["verify"], alpha)
        check("verify catches tamper", rc == 1 and out ==
              "MISMATCH stats/lib.fg changed\n", out + err)

        rc, out, err = call(["build"], alpha)
        check("build", rc == 0 and out.startswith("built: ")
              and "(mode=safe)" in out, out + err)
        rc, out, err = call(["run"], alpha)
        check("run", rc == 0 and "hello from my-pkg" in out,
              out + err)
        rc, out, err = call(["test"], alpha)
        check("pkg test", rc == 0 and
              "qasida pkg test: all 2 test(s) passed" in out,
              out + err)

        # Qasida-side parity test.
        parity_tmp = os.path.join(td, "parity")
        os.makedirs(parity_tmp)
        proc = subprocess.run(
            [sys.executable, os.path.join(REPO, "forge.py"),
             "--python", "run",
             os.path.join(REPO, "tests", "pkg_parity.fg"),
             "--", pkgmod._cache_bin(), parity_tmp,
             sys.executable, os.path.join(REPO, "forge.py")],
            cwd=REPO, capture_output=True, text=True, check=False)
        check("pkg_parity.fg passes", proc.returncode == 0,
              proc.stdout[-800:] + proc.stderr[-800:])

    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
