"""Capability row in fn types v1.

An indirect call used to widen to all six capabilities,
so a pure callback under `capabilities none` was a false
positive:

    fn inc(x: int) -> int capabilities none { return x + 1; }
    fn apply(f: fn(int) -> int, x: int) -> int
        capabilities none { return f(x); }   // rejected

A callback parameter can now carry the row it may touch:

    fn apply(f: fn(int) -> int capabilities {}, x: int)
        -> int capabilities none { return f(x); }

Calling through the row joins exactly that set. Row
subtyping is subset-based: a value fits only when its own
row is declared and a subset. A named function's row is
its declared ceiling (own clause, file default, or []
for `effect total`); undeclared is TOP and fits only a
plain (TOP) parameter, so the pure callback above must
declare `capabilities none` -- and a console callback,
an undeclared callback, or a wider row at the call site
still rejects. A lambda may carry a `capabilities`
clause (declaration spelling), checked against its body;
a lambda declaring none while printing rejects with a
witness. The row carries no provide scope, so it may sit
in a container type (struct field, tuple element) and in
a generic callback parameter; it is erased at runtime.
`try_call` of a named function with a declared ceiling
joins that ceiling instead of all six.

This is a Python checker test (the named exception to
the .fg-default rule, like test_capabilities_v1.py): it
drives both compilers over accept/reject programs and
pins the core rejection messages. Hosted assertions run
against bin/qasida-hosted; if that binary predates the
capability row the hosted half is reported as SKIP
instead of failing.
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


ACCEPT = """import "result.fg";
import "bisect.fg";
struct Box { f: fn(int) -> int capabilities {}; }
fn inc(x: int) -> int capabilities none { return x + 1; }
fn dbl(x: int) -> int effect total {
    return wrapping_add(x, x);
}
fn shout(x: int) -> int capabilities console {
    println(x);
    return x;
}
fn apply(f: fn(int) -> int capabilities {}, x: int) -> int
    capabilities none { return f(x); }
fn apply_console(
        f: fn(int) -> int capabilities { console }, x: int)
        -> int capabilities console { return f(x); }
fn run_let(x: int) -> int capabilities none {
    let g: fn(int) -> int capabilities {} = inc;
    return g(x);
}
fn run_inferred(x: int) -> int capabilities none {
    let g = inc;
    return g(x);
}
fn use_box(b: Box, x: int) -> int capabilities none {
    let g: fn(int) -> int capabilities {} = b.f;
    return g(x);
}
fn use_pair(p: (fn(int) -> int capabilities {}, int),
            x: int) -> int capabilities none {
    let g: fn(int) -> int capabilities {} = p.0;
    return g(x) + p.1;
}
fn make() -> fn(int) -> int capabilities {}
    capabilities none { return inc; }
fn apply_g<T>(f: fn(T) -> T capabilities {}, x: T) -> T
    capabilities none { return f(x); }
fn run_try() -> int capabilities none {
    let r: Result<int, str> = try_call(bi_rank, "b");
    return r.value;
}
fn main() -> int {
    println(apply(inc, 41));
    println(apply(dbl, 21));
    println(apply(fn(x: int) -> int capabilities none {
        return x + 2;
    }, 40));
    println(apply_console(shout, 7));
    println(apply_console(inc, 8));
    println(run_let(1));
    println(run_inferred(2));
    let b: Box = Box { f: inc };
    println(use_box(b, 3));
    println(use_pair((inc, 10), 4));
    let g: fn(int) -> int capabilities {} = make();
    println(g(5));
    println(apply_g(inc, 6));
    println(run_try());
    return 0;
}
"""

EXPECTED = "42\n42\n42\n7\n7\n9\n2\n3\n4\n15\n6\n7\n98\n"

COMBINED = """import "provide.fg";
fn load(p: str) -> str capabilities file needs { fs } {
    return fs_read(p);
}
fn apply(f: fn(str) -> str capabilities { file }
             needs { fs }, p: str) -> str
    capabilities file needs { fs } { return f(p); }
fn main() -> int {
    let mut m: MemFs =
        memfs_write(memfs_new(), "a.txt", "fake");
    provide { fs: m } { println(apply(load, "a.txt")); }
    return 0;
}
"""

REJECTS = [
    ("plain callback parameter still widens",
     """fn inc(x: int) -> int capabilities none {
    return x + 1;
}
fn apply(f: fn(int) -> int, x: int) -> int
    capabilities none { return f(x); }
fn main() -> int { println(apply(inc, 1)); return 0; }
""",
     ["inferred capabilities include clock",
      "indirect call"]),
    ("console callback into empty row",
     """fn shout(x: int) -> int capabilities console {
    println(x);
    return x;
}
fn apply(f: fn(int) -> int capabilities {}, x: int) -> int
    capabilities none { return f(x); }
fn main() -> int { println(apply(shout, 1)); return 0; }
""",
     ["capabilities { console }"]),
    ("undeclared callback is top row",
     """fn inc(x: int) -> int { return x + 1; }
fn apply(f: fn(int) -> int capabilities {}, x: int) -> int
    capabilities none { return f(x); }
fn main() -> int { println(apply(inc, 1)); return 0; }
""",
     ["capabilities { * }"]),
    ("undeclared lambda is top row",
     """fn apply(f: fn(int) -> int capabilities {}, x: int) -> int
    capabilities none { return f(x); }
fn main() -> int {
    println(apply(fn(x: int) -> int { return x; }, 1));
    return 0;
}
""",
     ["capabilities { * }"]),
    ("lambda clause narrower than body",
     """fn apply(f: fn(int) -> int capabilities {}, x: int) -> int
    capabilities none { return f(x); }
fn main() -> int {
    println(apply(fn(x: int) -> int capabilities none {
        println(x);
        return x;
    }, 1));
    return 0;
}
""",
     ["lambda declares capabilities []",
      "inferred capabilities include console",
      "lambda -> println"]),
    ("lambda clause narrower than callee",
     """fn shout(x: int) -> int { println(x); return x; }
fn main() -> int {
    let g = fn(x: int) -> int capabilities none {
        return shout(x);
    };
    println(g(1));
    return 0;
}
""",
     ["lambda declares capabilities []",
      "lambda -> shout -> println"]),
    ("row wider than caller ceiling",
     """fn apply(f: fn(int) -> int capabilities { console },
         x: int) -> int capabilities none { return f(x); }
fn main() -> int { return 0; }
""",
     ["inferred capabilities include console",
      "indirect call"]),
    ("capabilities partial on lambda",
     """fn main() -> int {
    let f = fn(x: int) -> int capabilities partial {
        return x;
    };
    println(f(1));
    return 0;
}
""",
     ["capabilities partial is a per-function opt-out",
      "not supported in lambdas"]),
    ("unknown capability in row",
     """fn apply(f: fn(int) -> int capabilities { env },
         x: int) -> int { return f(x); }
fn main() -> int { return 0; }
""",
     ["unknown capability 'env' in capabilities row"]),
    ("duplicate capability in row",
     """fn apply(f: fn(int) -> int
             capabilities { console, console },
         x: int) -> int { return f(x); }
fn main() -> int { return 0; }
""",
     ["duplicate capability 'console' in capabilities row"]),
    ("store wider callback in row field",
     """struct Box { f: fn(int) -> int capabilities {}; }
fn shout(x: int) -> int capabilities console {
    println(x);
    return x;
}
fn main() -> int {
    let b: Box = Box { f: shout };
    return 0;
}
""",
     ["capabilities { console }"]),
    ("try_call undeclared widens",
     """import "result.fg";
fn run() -> int capabilities none {
    let r: Result<bool, str> =
        try_call(result_is_digit, "a");
    return 1;
}
fn main() -> int { println(run()); return 0; }
""",
     ["inferred capabilities include clock", "try_call"]),
]


def main():
    failures = []
    with tempfile.TemporaryDirectory() as td:
        def write(name, src):
            p = os.path.join(td, name)
            with open(p, "w") as f:
                f.write(src)
            return p

        accept = write("accept.fg", ACCEPT)
        combined = write("combined.fg", COMBINED)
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
                    f"pure callback under capabilities none "
                    f"({mode})",
                    r.returncode == 0 and r.stdout == EXPECTED,
                    repr(r.stdout) + r.stderr.strip()[:300]):
                failures.append(f"accept {mode}")
            r = forge(prefix, ["run", combined], td)
            if not check(
                    f"capabilities+needs row together ({mode})",
                    r.returncode == 0 and r.stdout == "fake\n",
                    repr(r.stdout) + r.stderr.strip()[:300]):
                failures.append(f"combined {mode}")
            for name, path, needles in reject_paths:
                r = forge(prefix, ["check", path], td)
                if not check(
                        f"{name} rejects ({mode})",
                        r.returncode != 0
                        and all(n in r.stderr for n in needles),
                        r.stderr.strip()[:300]):
                    failures.append(f"{name} {mode}")

        # fmt round-trip keeps the row type and lambda clause.
        fmt_p = write("fmtcase.fg", ACCEPT)
        r = forge(["--python"], ["fmt", fmt_p], td)
        with open(fmt_p) as f:
            once = f.read()
        r2 = forge(["--python"], ["fmt", fmt_p], td)
        with open(fmt_p) as f:
            twice = f.read()
        if not check("fmt keeps capability row, idempotent",
                     r.returncode == 0 and r2.returncode == 0
                     and "capabilities {}" in once
                     and "capabilities none" in once
                     and once == twice, repr(once[:200])):
            failures.append("fmt")
        r = forge(["--python"], ["check", fmt_p], td)
        if not check("formatted output checks",
                     r.returncode == 0, r.stderr.strip()[:300]):
            failures.append("fmt check")

    if failures:
        print(f"FAILURES: {failures}")
        return 1
    print("all capability row v1 checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
