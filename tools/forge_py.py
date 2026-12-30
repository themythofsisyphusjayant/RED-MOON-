#!/usr/bin/env python3
"""Call Forge functions from Python via ctypes.

Launcher only (the named Python exception): the
implementation is Qasida,
``forge_lang/tools_qasida/forge_py.fg``, the generator
of this binding module (the generated module is
byte-identical to the pre-migration file). On import
this launcher builds/caches that program via the
shared bootstrap launcher, generates the module into
the cache, and loads it, so
``from tools.forge_py import ForgeLib`` is unchanged.
As a script it forwards argv to the generator (no
arguments is the original silent no-op;
``gen <out.py>`` writes the module).

Build the library first:
    python3 forge.py build --shared examples/py_interop/lib.fg -o /tmp/libforge.so
Then:
    from tools.forge_py import ForgeLib
    lib = ForgeLib("/tmp/libforge.so")
    lib.call_int("add", 40, 2)          # -> 42
    lib.call_str("greet", "Jayant")     # -> "hello Jayant"
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from forge_lang.bootstrap_launcher import cached_binary, raise_stack


def _load_generated():
    binary = cached_binary("forge_py")
    generated = binary + ".py"
    if not os.path.isfile(generated):
        tmp = f"{generated}.tmp{os.getpid()}"
        raise_stack()
        proc = subprocess.run([binary, "gen", tmp],
                              check=False)
        if proc.returncode != 0:
            raise OSError(
                "failed to generate the forge_py module")
        os.replace(tmp, generated)
    with open(generated, encoding="utf-8") as f:
        code = compile(f.read(), generated, "exec")
    # Loading the generated binding module is this
    # launcher's whole job; the code is our own
    # generator's output in the cache, not input.
    exec(code, globals())  # noqa: S102


if __name__ != "__main__":
    _load_generated()


def main():
    try:
        binary = cached_binary("forge_py")
    except OSError as e:
        print(f"forge_py: {e}", file=sys.stderr)
        return 1
    raise_stack()
    return subprocess.run([binary, *sys.argv[1:]],
                          check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
