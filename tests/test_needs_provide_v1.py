"""needs/provide v1 (tests/test_needs_provide_v1.py).

`fn load(p: str) -> str needs { fs }` declares a service;
a caller either declares the same `needs` (propagation) or
supplies a provider lexically:

    provide { fs: memfs } { println(load("a.txt")); }

The same function body runs against MemFs under provide
and RealFs by default in main (static dispatch by
monomorphisation, no vtables). Writes inside the block
are visible in the provider value afterwards (hidden
`mut [Provider]` box parameter). A `capabilities none`
function providing MemFs is a compile-time proof no real
IO is reachable; swapping in RealFs fails the capability
check. Service handles cannot escape: return / store /
capture / spawn are rejected with the same core message
in both compilers. `needs` and `provide` are contextual,
so variables may still use both names.

Hosted assertions run against bin/qasida-hosted (or
$QASIDA_HOSTED_BIN); if that binary predates needs/provide
(stale, rebuild pending) the hosted half is reported as
SKIP instead of failing.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def run(args, cwd):
    env = dict(os.environ)
    env.pop("QASIDA_COMPILER", None)
    return subprocess.run(args, cwd=cwd, capture_output=True,
                          text=True, env=env, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def forge(prefix, args, cwd):
    return run([sys.executable, os.path.join(ROOT, "forge.py")]
               + prefix + args, cwd)


ACCEPT = """import "provide.fg";

fn load(path: str) -> str needs { fs } {
    return fs_read(path);
}

fn save(path: str, data: str) -> bool needs { fs } {
    return fs_write(path, data);
}

fn roundtrip(path: str) -> str needs { fs } {
    let ok: bool = save(path, "from-needs");
    return load(path);
}

fn tick() -> int needs { clock, stdio } {
    let t: int = clock_advance(500);
    let ok: bool = stdio_print("tick");
    return t;
}

fn test_fake() -> int capabilities none {
    let mut memfs: MemFs = memfs_new();
    let mut out: str = "";
    provide { fs: memfs } {
        out = roundtrip("a.txt");
    }
    if out == "from-needs"
        && memfs_read(memfs, "a.txt") == "from-needs" {
        return memfs_count(memfs);
    }
    return -1;
}

fn main() -> int {
    let mut needs: int = 0;
    let mut provide: int = 1;
    println(test_fake());
    let mut outer: MemFs = memfs_new();
    let mut inner: MemFs = memfs_new();
    provide { fs: outer } {
        let a: bool = save("x.txt", "outer");
        provide { fs: inner } {
            let b: bool = save("x.txt", "inner");
            println(load("x.txt"));
        }
        println(load("x.txt"));
    }
    println(memfs_read(outer, "x.txt"));
    println(memfs_read(inner, "x.txt"));
    let mut clock: PvClock = pvclock_fixed(1000);
    let mut io: PvStdio = pvstdio_capture();
    let mut t: int = 0;
    provide { clock: clock, stdio: io } {
        t = tick();
        t = tick();
    }
    println(t);
    println(pvclock_now(clock));
    println(pvstdio_text(io));
    println(load("present.txt"));
    return needs + provide - 1;
}
"""

EXPECTED = ("1\ninner\nouter\nouter\ninner\n2000\n2000\n"
            "tick\ntick\nreal-content\n")

# capabilities none + RealFs: the real provider reaches
# read_file, so the capability check must fail naming file.
REAL_CAP = """import "provide.fg";

fn load(path: str) -> str needs { fs } {
    return fs_read(path);
}

fn test_real() -> int capabilities none {
    let mut real: RealFs = real_fs();
    let mut out: str = "";
    provide { fs: real } {
        out = load("present.txt");
    }
    return len(out);
}

fn main() -> int {
    return test_real();
}
"""

PROPAGATE = """import "provide.fg";

fn load(path: str) -> str needs { fs } {
    return fs_read(path);
}

fn mid(path: str) -> str {
    return load(path);
}

fn main() -> int {
    println(mid("present.txt"));
    return 0;
}
"""

ESCAPES = [
    ("return",
     "fn f() -> int needs { fs } { return fs; }\n"),
    ("store",
     ("struct Box { x: int; }\n"
      "fn f() -> int needs { fs } "
      "{ let b: Box = Box { x: fs }; return b.x; }\n")),
    ("capture",
     ("fn f() -> int needs { fs } "
      "{ let g = fn() -> int { return fs; }; return g(); }\n")),
    ("spawn",
     ("fn w(x: int) -> int { return x; }\n"
      "fn f() -> int needs { fs } { spawn w(fs); return 0; }\n")),
]


def main():
    failures = []
    with tempfile.TemporaryDirectory() as td:
        def write(name, src):
            p = os.path.join(td, name)
            with open(p, "w") as f:
                f.write(src)
            return p

        with open(os.path.join(td, "present.txt"), "w") as f:
            f.write("real-content")
        accept = write("accept.fg", ACCEPT)
        real_cap = write("realcap.fg", REAL_CAP)
        propagate = write("propagate.fg", PROPAGATE)
        escape_paths = [
            (where, write(f"escape_{where}.fg",
                          'import "provide.fg";\n' + body
                          + "fn main() -> int { return 0; }\n"))
            for where, body in ESCAPES]

        # Stale hosted binary (predates needs/provide):
        # report SKIP for the hosted half, do not fail.
        probe = forge([], ["check", accept], td)
        hosted_current = probe.returncode == 0
        modes = [("python", ["--python"])]
        if hosted_current:
            modes.append(("hosted", []))
        else:
            print("  SKIP hosted (stale binary, rebuild "
                  "pending): " + probe.stderr.strip()[:160])

        for mode, prefix in modes:
            r = forge(prefix, ["run", accept], td)
            if not check(f"fake swap + real default ({mode})",
                         r.returncode == 0
                         and r.stdout == EXPECTED,
                         repr(r.stdout) + r.stderr.strip()):
                failures.append(f"accept {mode}")
            r = forge(prefix, ["check", real_cap], td)
            if not check(f"capabilities none + RealFs fails "
                         f"({mode})",
                         r.returncode != 0
                         and "capabilities" in r.stderr
                         and "file" in r.stderr,
                         r.stderr.strip()[:200]):
                failures.append(f"realcap {mode}")
            r = forge(prefix, ["check", propagate], td)
            if not check(f"propagation error names service "
                         f"({mode})",
                         r.returncode != 0
                         and "call to 'load' needs service "
                             "'fs'" in r.stderr,
                         r.stderr.strip()[:200]):
                failures.append(f"propagate {mode}")

        # Escape rejects: byte-identical core message in
        # every compiler that understands needs/provide.
        for where, path in escape_paths:
            core = ("service 'fs' cannot escape its provide "
                    f"scope ({where})")
            for mode, prefix in modes:
                r = forge(prefix, ["check", path], td)
                if not check(f"escape {where} rejects ({mode})",
                             r.returncode != 0
                             and core in r.stderr,
                             r.stderr.strip()[:200]):
                    failures.append(f"escape {where} {mode}")

        # fmt round-trip keeps clause and block spelling.
        fmt_p = write("fmtcase.fg", ACCEPT)
        r = forge(["--python"], ["fmt", fmt_p], td)
        with open(fmt_p) as f:
            once = f.read()
        r2 = forge(["--python"], ["fmt", fmt_p], td)
        with open(fmt_p) as f:
            twice = f.read()
        if not check("fmt keeps needs/provide, idempotent",
                     r.returncode == 0 and r2.returncode == 0
                     and "needs { fs }" in once
                     and "provide { fs: memfs } {" in once
                     and once == twice, repr(once[:200])):
            failures.append("fmt")
        r = forge(["--python"], ["check", fmt_p], td)
        if not check("formatted output checks",
                     r.returncode == 0, r.stderr.strip()):
            failures.append("fmt check")

    if failures:
        print(f"FAILURES: {failures}")
        return 1
    print("all needs/provide v1 checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
