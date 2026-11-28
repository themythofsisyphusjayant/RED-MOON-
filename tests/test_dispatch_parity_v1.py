"""Dispatch parity (audit items 7 + 11): forge.py and the installed
`qasida` entry point (forge_lang/launcher.py) must route every argv
shape identically, because the rule now lives exactly once in
forge_lang/dispatch.py.

The argv matrix is ported from the switchover probe
(~/workspace/blackmoon-iso/switchover/probes/probe_argv.py), which
compared `python3 forge.py` against the hosted binary end to end.
That probe lives outside the repo and needs a hosted binary at a
hardcoded path, so the in-repo form asserts the unit-level property
instead: both entry points' _decide agree on (route, reason) for
every shape, and the documented routes hold for the key shapes —
including the two divergences the dedup fixed (launcher.py used to
route `build --debug` to Python and `check --target` to hosted,
while forge.py did the opposite; forge.py is canonical).

Hermetic: no files are read or written, no binary is executed.
Run: python3 tests/test_dispatch_parity_v1.py
"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from forge_lang import dispatch as D  # noqa: E402
from forge_lang import launcher as L  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "forge_shim", os.path.join(ROOT, "forge.py"))
forge = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(forge)

F = "examples/hello2.fg"  # the probe's v01 program, as a repo path

# Ported from probe_argv.py SHAPES (V01 -> F, scratch outputs as names).
SHAPES = [
    [], ["--version"], ["-V"], ["version"], ["-h"], ["--help"],
    ["-V", "extra"], ["-V", "check"], ["--bogus"], ["frobnicate"],
    ["frobnicate", "--help"],
    ["check", "--version"], ["check", "-V"], ["stack", "--limit", "--help"],
    ["stack", "--help"],
    ["fmt", "--help"], ["test", "-h"], ["version", "--help"],
    ["--version", "--help"], ["-V", "--help"],
    ["check", F, "--bogus"], ["check", F, "--target", "wasm"],
    ["check", F, "--mode", "bogus"],
    ["check", "--mode", "--help"], ["check", "--", "--help"],
    ["build", F, "--target", "big32"], ["build", F, "--debug"],
    ["build", F, "--shared"],
    ["build", F, "--wit", "x.wit"], ["build", F, "--stack-top", "123"],
    ["build", F, "--target", "native"],
    ["run", "--freestanding", F], ["run", F, "--freestanding"],
    ["run", F, "--", "--version"],
    ["emit", F, "--mode", "fast"], ["check", F, "--mode", "fast"],
    ["fmt", F], ["stack", F], ["doc", F],
    ["check", F, "--mode"], ["build", F, "-o"], ["check"], ["run"],
    ["emit-big32", F], ["emit-wasm", F], ["emit-cuda", F], ["repl", "--help"],
    ["check", F, "extra"], ["check", F, "--freestanding"],
    ["emit", F, "--freestanding"],
    ["build", F, "--freestanding", "-o", "b_fs"],
    ["run", F, "--mode", "fast"], ["build", F, "-o", "b1"],
    ["check", "--bogus", "--help"], ["check", F, "--help"],
    ["build", "-o", "--help"],
    # The two fixed divergences, spelled out as their own cases:
    ["check", F, "--target", "big32"],
    ["check", F, "--target", "native"],
    ["build", F, "--mode", "fast"],
    ["build", F, "--mode", "safe"],
]

# (argv, expected route) for the documented cases.
EXPECTED = [
    ([], "hosted"),
    (["--version"], "hosted"),
    (["-V"], "hosted"),
    (["-V", "extra"], "python"),
    (["version"], "hosted"),
    (["version", "--help"], "hosted"),
    (["version", "x"], "python"),
    (["-h"], "hosted"),
    (["--bogus"], "python"),
    (["frobnicate"], "hosted"),
    (["frobnicate", "--help"], "hosted"),
    (["frobnicate", "x", "y"], "python"),
    (["check", F], "hosted"),
    (["check", F, "--mode", "fast"], "hosted"),
    (["emit", F, "--mode", "fast"], "python"),
    (["run", "--mode", "fast", F], "python"),
    # --mode fast AFTER the file is a program arg, not a flag:
    # run stops scanning at the first positional.
    (["run", F, "--mode", "fast"], "hosted"),
    (["build", F, "--mode", "fast"], "python"),
    (["build", F, "--mode", "safe"], "hosted"),
    (["check", F, "--target", "wasm"], "python"),
    (["check", F, "--target", "big32"], "python"),
    (["check", F, "--target", "native"], "hosted"),
    (["build", F, "--target", "big32"], "python"),
    (["build", F, "--target", "native"], "hosted"),
    (["build", F, "--debug"], "hosted"),
    (["build", F, "--shared"], "python"),
    (["build", F, "--wit", "x.wit"], "python"),
    (["check", "--version"], "python"),
    (["stack", "--limit", "--help"], "python"),
    (["fmt", "--help"], "hosted"),
    (["fmt", F], "python"),
    (["test", "-h"], "hosted"),
    (["run", F, "--", "--version"], "hosted"),
    (["check", F, "--", "--help"], "hosted"),
]


def main():
    failures = []
    # 1. The rule is shared, not copied: same function objects.
    if forge._decide is not D._decide:
        failures.append("forge.py _decide is not dispatch._decide")
    if L._decide is not D._decide:
        failures.append("launcher.py _decide is not dispatch._decide")
    if forge._log_dispatch is not D._log_dispatch:
        failures.append("forge.py _log_dispatch is not dispatch._log_dispatch")
    if L._log_dispatch is not D._log_dispatch:
        failures.append("launcher.py _log_dispatch is not dispatch._log_dispatch")
    # 2. Both entry points agree on every probed shape.
    for shape in SHAPES:
        a = forge._decide(list(shape))
        b = L._decide(list(shape))
        if a != b:
            failures.append(f"decide differs on {shape!r}: forge={a} launcher={b}")
    # 3. Documented routes hold (via the shared module).
    for argv, want in EXPECTED:
        got, _reason = D._decide(list(argv))
        if got != want:
            failures.append(f"route for {argv!r}: got {got}, want {want}")
    # 4. _decide_core directly: the two fixed divergences.
    if D._decide_core(["build", F, "--debug"])[0] != "hosted":
        failures.append("decide_core: build --debug must route hosted")
    if D._decide_core(["check", F, "--target", "wasm"])[0] != "python":
        failures.append("decide_core: check --target wasm must route python")
    if failures:
        print(f"FAIL: {len(failures)} failure(s)")
        for f in failures:
            print(f"  - {f}")
        return 1
    print(f"PASS: dispatch parity {len(SHAPES)} shapes + "
          f"{len(EXPECTED)} expected routes agree")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
