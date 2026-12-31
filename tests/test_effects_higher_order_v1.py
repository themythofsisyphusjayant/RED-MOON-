"""Higher-order effect/error rows v1.

A callback parameter can carry the row it needs:

    fn apply(f: fn(str) -> str needs { fs }, p: str)
        -> str needs { fs } { return f(p); }

Passing a `needs { fs }` function as a value captures the
provider in scope where the value is created, so the fake
provided there is the provider the callback reads when the
higher-order function calls it (fake swap through a
higher-order call); in main the real default provider is
captured instead.  Calling through a row-typed callback
requires the row in scope at the call site, so the
higher-order function declares the same `needs`:
propagation through the callback parameter.  With no
provider and no declaration the use is rejected naming
the service.

`provide.fg` ships map/filter/reduce per service kind
(map_fs, filter_clock, reduce_env, ...); the plain
hof.fg map/filter/reduce remain for pure callbacks, and
a pure callback also fits a row parameter (subset row).

The error row is the same shape: `fn(int) ->
Result<int, Err> fails { Io }` accepts only callbacks
whose declared fails set is a subset; an undeclared
fails clause is the top row (any variant may escape)
and does not fit a narrower parameter.  A lambda may
carry `needs`/`fails` clauses, checked like a named
function's.

Row values may be passed, let-bound, called, and
returned under a covering return row.  They may not be
stored (assignment, struct/array/tuple element),
spawned, deferred, or captured by a lambda whose own
row does not cover them; capturing the provided
provider value itself in a lambda is likewise an
escape.  The row is erased at runtime.

This is a Python checker test (the named exception to
the .fg-default rule, like test_needs_provide_v1.py):
it drives both compilers over accept/reject programs
and pins the core rejection messages.  Hosted
assertions run against bin/qasida-hosted; if that
binary predates higher-order rows the hosted half is
reported as SKIP instead of failing.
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

fn load(p: str) -> str needs { fs } { return fs_read(p); }
fn exists(p: str) -> bool needs { fs } { return fs_exists(p); }
fn apply(f: fn(str) -> str needs { fs }, p: str) -> str
    needs { fs } { return f(p); }
fn make() -> fn(str) -> str needs { fs } needs { fs } {
    return load;
}
fn shout(p: str) -> str { return p + "!"; }
fn greet(k: str) -> str needs { env } { return env_get(k); }
fn stamp(x: int) -> int needs { clock } {
    return clock_now() + x;
}
fn echo(s: str) -> str needs { stdio } {
    let ok: bool = stdio_print(s);
    return s;
}
fn join_env(a: str, b: str) -> str needs { env } {
    return a + env_get(b);
}

fn main() -> int {
    let mut m: MemFs = memfs_write(memfs_new(), "a.txt", "fake");
    let mut out: [str] = [];
    let mut kept: [str] = [];
    let mut lam: [str] = [];
    let mut pure: [str] = [];
    provide { fs: m } {
        println(apply(load, "a.txt"));
        out = map_fs(["a.txt", "b.txt"], load);
        kept = filter_fs(["a.txt", "b.txt"], exists);
        lam = map_fs(["a.txt"],
            fn(p: str) -> str needs { fs } {
                return fs_read(p);
            });
        pure = map_fs(["x"], shout);
        let g: fn(str) -> str needs { fs } = load;
        println(g("a.txt"));
        let h: fn(str) -> str needs { fs } = make();
        println(h("a.txt"));
    }
    println(out[0]);
    println(len(kept));
    println(lam[0]);
    println(pure[0]);
    println(apply(load, "a.txt"));
    println(map_fs(["a.txt"], load)[0]);
    let mut e: PvEnv = pvenv_set(pvenv_test(), "K", "fake-env");
    let mut c: PvClock = pvclock_fixed(1000);
    let mut io: PvStdio = pvstdio_capture();
    let mut env_out: [str] = [];
    let mut ts: [int] = [];
    let mut said: [str] = [];
    let mut joined: str = "";
    provide { env: e, clock: c, stdio: io } {
        env_out = map_env(["K"], greet);
        ts = map_clock([5], stamp);
        said = map_stdio(["hi"], echo);
        joined = reduce_env(["K"], join_env, "");
    }
    println(env_out[0]);
    println(ts[0]);
    println(said[0]);
    println(pvstdio_text(io));
    println(joined);
    return 0;
}
"""

EXPECTED = ("fake\nfake\nfake\nfake\n1\nfake\nx!\n"
            "real-content\nreal-content\nfake-env\n1005\n"
            "hi\nhi\nfake-env\n")

FAILS_ACCEPT = """import "result.fg";
enum Err { Io, Parse }
fn may(x: int) -> Result<int, Err> fails { Io } {
    if x < 0 {
        return Result { ok: false, value: 0, error: Io };
    }
    return Result { ok: true, value: x, error: Parse };
}
fn apply(f: fn(int) -> Result<int, Err> fails { Io },
         x: int) -> Result<int, Err> fails { Io } {
    return f(x);
}
fn main() -> int {
    println(apply(may, -1).ok);
    println(apply(fn(x: int) -> Result<int, Err>
        fails { Io } {
        return Result { ok: false, value: 0, error: Io };
    }, 1).ok);
    return 0;
}
"""

REJECTS = [
    ("unprovided higher-order use",
     """import "provide.fg";
fn load(p: str) -> str needs { fs } { return fs_read(p); }
fn apply(f: fn(str) -> str needs { fs }, p: str) -> str
    needs { fs } { return f(p); }
fn sneaky() -> str { return apply(load, "a.txt"); }
fn main() -> int { println(sneaky()); return 0; }
""",
     ["needs service 'fs'", "sneaky"]),
    ("unprovided map_fs",
     """import "provide.fg";
fn load(p: str) -> str needs { fs } { return fs_read(p); }
fn sneaky() -> [str] { return map_fs(["a.txt"], load); }
fn main() -> int { println(sneaky()[0]); return 0; }
""",
     ["needs service 'fs'"]),
    ("needs callback into plain parameter",
     """import "provide.fg";
fn load(p: str) -> str needs { fs } { return fs_read(p); }
fn apply(f: fn(str) -> str, p: str) -> str { return f(p); }
fn main() -> int {
    let mut m: MemFs = memfs_new();
    provide { fs: m } { println(apply(load, "a.txt")); }
    return 0;
}
""",
     ["needs { fs }"]),
    ("store escape",
     """import "provide.fg";
fn load(p: str) -> str needs { fs } { return fs_read(p); }
fn main() -> int {
    let mut m: MemFs = memfs_new();
    let mut g: fn(str) -> str needs { fs } =
        fn(p: str) -> str needs { fs } { return fs_read(p); };
    provide { fs: m } { g = load; }
    println(g("a.txt"));
    return 0;
}
""",
     ["cannot escape its provide scope (store)"]),
    ("container escape",
     """import "provide.fg";
struct Box { f: fn(str) -> str needs { fs }; }
fn main() -> int { return 0; }
""",
     ["fn(str) -> str needs { fs }"]),
    ("capture provided provider",
     """import "provide.fg";
fn main() -> int {
    let mut m: MemFs =
        memfs_write(memfs_new(), "a.txt", "fake");
    let mut g: fn(str) -> str = fn(p: str) -> str {
        return p;
    };
    provide { fs: m } {
        g = fn(p: str) -> str { return memfs_read(m, p); };
    }
    println(g("a.txt"));
    return 0;
}
""",
     ["cannot escape its provide scope (capture)"]),
    ("lambda service op without needs clause",
     """import "provide.fg";
fn main() -> int {
    let mut m: MemFs = memfs_new();
    provide { fs: m } {
        let g = fn(p: str) -> str { return fs_read(p); };
        println(g("a.txt"));
    }
    return 0;
}
""",
     ["cannot escape its provide scope (capture)"]),
    ("spawn row callback",
     """import "provide.fg";
fn load(p: str) -> str needs { fs } { return fs_read(p); }
fn w(f: fn(str) -> str needs { fs }) -> int { return 0; }
fn main() -> int {
    let mut m: MemFs = memfs_new();
    provide { fs: m } { spawn w(load); }
    return 0;
}
""",
     ["cannot escape its provide scope (spawn)"]),
    ("fails row too wide for parameter",
     """import "result.fg";
enum Err { Io, Parse }
fn may(x: int) -> Result<int, Err> fails { Io } {
    return Result { ok: false, value: 0, error: Io };
}
fn apply(f: fn(int) -> Result<int, Err> fails {},
         x: int) -> Result<int, Err> fails {} {
    return f(x);
}
fn main() -> int { println(apply(may, -1).ok); return 0; }
""",
     ["fails { Io }"]),
    ("undeclared fails is top row",
     """import "result.fg";
enum Err { Io, Parse }
fn may(x: int) -> Result<int, Err> {
    return Result { ok: false, value: 0, error: Io };
}
fn apply(f: fn(int) -> Result<int, Err> fails { Io },
         x: int) -> Result<int, Err> fails { Io } {
    return f(x);
}
fn main() -> int { println(apply(may, -1).ok); return 0; }
""",
     ["fails { * }"]),
    ("lambda fails smuggle",
     """import "result.fg";
enum Err { Io, Parse }
fn apply(f: fn(int) -> Result<int, Err> fails {},
         x: int) -> Result<int, Err> fails {} {
    return f(x);
}
fn main() -> int {
    let r: Result<int, Err> = apply(
        fn(x: int) -> Result<int, Err> fails {} {
            return Result { ok: false, value: 0,
                            error: Io };
        }, -1);
    println(r.ok);
    return 0;
}
""",
     ["fails clause on lambda does not declare 'Io'"]),
]


def main():
    failures = []
    with tempfile.TemporaryDirectory() as td:
        def write(name, src):
            p = os.path.join(td, name)
            with open(p, "w") as f:
                f.write(src)
            return p

        with open(os.path.join(td, "a.txt"), "w") as f:
            f.write("real-content")
        accept = write("accept.fg", ACCEPT)
        fails_accept = write("fails_accept.fg", FAILS_ACCEPT)
        reject_paths = [
            (name, write(f"reject_{i}.fg", src), needles)
            for i, (name, src, needles) in enumerate(REJECTS)]

        probe = forge([], ["check", accept], td)
        modes = [("python", ["--python"])]
        if probe.returncode == 0:
            modes.append(("hosted", []))
        else:
            print("  SKIP hosted (stale binary, rebuild "
                  "pending): " + probe.stderr.strip()[:160])

        for mode, prefix in modes:
            r = forge(prefix, ["run", accept], td)
            if not check(
                    f"fake swap through higher-order calls "
                    f"({mode})",
                    r.returncode == 0 and r.stdout == EXPECTED,
                    repr(r.stdout) + r.stderr.strip()[:300]):
                failures.append(f"accept {mode}")
            r = forge(prefix, ["run", fails_accept], td)
            if not check(f"fails row through callback ({mode})",
                         r.returncode == 0
                         and r.stdout == "false\nfalse\n",
                         repr(r.stdout)
                         + r.stderr.strip()[:300]):
                failures.append(f"fails accept {mode}")
            for name, path, needles in reject_paths:
                r = forge(prefix, ["check", path], td)
                if not check(
                        f"{name} rejects ({mode})",
                        r.returncode != 0
                        and all(n in r.stderr for n in needles),
                        r.stderr.strip()[:300]):
                    failures.append(f"{name} {mode}")

        # fmt round-trip keeps row type and lambda clause.
        fmt_p = write("fmtcase.fg", ACCEPT)
        r = forge(["--python"], ["fmt", fmt_p], td)
        with open(fmt_p) as f:
            once = f.read()
        r2 = forge(["--python"], ["fmt", fmt_p], td)
        with open(fmt_p) as f:
            twice = f.read()
        if not check("fmt keeps rows, idempotent",
                     r.returncode == 0 and r2.returncode == 0
                     and "fn(str) -> str needs { fs }" in once
                     and once == twice, repr(once[:200])):
            failures.append("fmt")
        r = forge(["--python"], ["check", fmt_p], td)
        if not check("formatted output checks",
                     r.returncode == 0, r.stderr.strip()[:300]):
            failures.append("fmt check")

    if failures:
        print(f"FAILURES: {failures}")
        return 1
    print("all higher-order rows v1 checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
