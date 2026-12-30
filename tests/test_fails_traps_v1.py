"""Typed `fails` clauses + trap locations (tests/test_fails_traps_v1.py).

`fails { Variant, ... }` is a signature-visible error row on a
function returning Result<T, E> (E an enum): the declared set must
cover the checker's inferred error set, so a new failure in a leaf
flags every transitive caller that declared a narrower set. The
clause sits in the pinned contract-clause order (requires /
ensures / effect / capabilities / fails / assurance), is erased at
runtime, and is checked identically by both compilers (same
message and line:col asserted below; the Python CLI's rich
diagnostic wrapper around it is pre-existing for all errors). `fails` is contextual, not a keyword:
a variable may still be named `fails`.

Stdlib: `IoError` (alias over the existing ErrCode enum — variant
names are global, so a second enum cannot reuse NotFound & co) and
`read_file_io`, which declares exactly the variants it maps from
errno, so a caller can declare `fails { NotFound }` after handling
the rest. `read_file` is unchanged.

Trap locations: division by zero, integer overflow, parse_int /
parse_float failures, and out-of-bounds indexing (array and
string, read and write) print `at <file>:<line>` (basename only,
so both compilers emit byte-identical C); bounds traps also print
`(index <i>, len <n>)`. Safe traps still exit 1.
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def run(args, cwd):
    # Scrub QASIDA_COMPILER (see test_errsets_v1.py): mode is
    # selected by the --python flag alone.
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

enum LoadError {
    NotFound,
    Other
}

fn leaf(x: int) -> Result<int, LoadError> fails { NotFound } {
    if x == 0 {
        return Result { ok: false, value: 0, error: NotFound };
    }
    return Result { ok: true, value: x, error: Other };
}

fn mid(x: int) -> Result<int, LoadError>
    fails { NotFound, Other }
{
    let v: int = leaf(x)?;
    return Result { ok: true, value: v * 2, error: Other };
}

fn main() -> int {
    let mut fails: int = 0;
    let r: Result<int, LoadError> = mid(0);
    if !r.ok {
        println("err");
        fails = fails + 1;
    }
    println(fails);
    return 0;
}
"""

# mid declares only Other but leaf can produce NotFound: the
# transitive caller is flagged, naming the variant and the chain.
MISSING = ACCEPT.replace("fails { NotFound, Other }", "fails { Other }")

NON_RESULT = """fn f() -> int fails { NotFound } {
    return 1;
}

fn main() -> int {
    return f();
}
"""

UNKNOWN_VARIANT = """import "result.fg";

enum LoadError {
    NotFound,
    Other
}

fn leaf() -> Result<int, LoadError> fails { Bogus } {
    return Result { ok: true, value: 1, error: Other };
}

fn main() -> int {
    return 0;
}
"""

EMPTY_OK = """import "result.fg";

enum LoadError {
    NotFound,
    Other
}

fn leaf() -> Result<int, LoadError> fails {} {
    return Result { ok: true, value: 1, error: Other };
}

fn main() -> int {
    let r: Result<int, LoadError> = leaf();
    println(r.value);
    return 0;
}
"""

IO_PROG = """import "result.fg";
import "errcode.fg";

fn load(path: str) -> Result<str, IoError> fails { NotFound } {
    let r: Result<str, IoError> = read_file_io(path);
    if r.ok {
        return Result { ok: true, value: r.value, error: Success };
    }
    if r.error == NotFound {
        return Result { ok: false, value: "", error: NotFound };
    }
    return Result { ok: true, value: "fallback", error: Success };
}

fn main() -> int {
    let missing: Result<str, IoError> = load("no_such_file_xyz.txt");
    if !missing.ok && missing.error == NotFound {
        println("notfound");
    }
    let here: Result<str, IoError> = load("present.txt");
    if here.ok {
        print(here.value);
    }
    return 0;
}
"""

TRAPS = [
    ("div-zero",
     ("fn main() -> int {\n"
     "    let a: int = 10;\n"
     "    let b: int = 0;\n"
     "    println(a / b);\n"
     "    return 0;\n"
     "}\n"),
     "qasida: runtime error: division by zero at trap.fg:4\n"),
    ("overflow",
     ("fn main() -> int {\n"
     "    let a: int = 9223372036854775807;\n"
     "    println(a + 1);\n"
     "    return 0;\n"
     "}\n"),
     "qasida: runtime error: integer overflow at trap.fg:3\n"),
    ("parse",
     ("fn main() -> int {\n"
     "    println(parse_int(\"nope\"));\n"
     "    return 0;\n"
     "}\n"),
     "qasida: runtime error: parse_int: not an integer at trap.fg:2\n"),
    # Constant index: exercises the loopproof hoisted guard.
    ("oob-const",
     ("fn main() -> int {\n"
     "    let xs: [int] = [10, 20];\n"
     "    println(xs[5]);\n"
     "    return 0;\n"
     "}\n"),
     ("qasida: runtime error: array index out of bounds "
     "(index 5, len 2) at trap.fg:3\n")),
    # Variable index through a helper: exercises the _loc getter.
    ("oob-var",
     ("fn get(xs: [int], i: int) -> int {\n"
     "    return xs[i];\n"
     "}\n"
     "fn main() -> int {\n"
     "    let xs: [int] = [10, 20, 30];\n"
     "    println(get(xs, 7));\n"
     "    return 0;\n"
     "}\n"),
     ("qasida: runtime error: array index out of bounds "
     "(index 7, len 3) at trap.fg:2\n")),
    ("oob-write",
     ("fn main() -> int {\n"
     "    let mut xs: [int] = [10, 20];\n"
     "    let i: int = 4;\n"
     "    xs[i] = 99;\n"
     "    return 0;\n"
     "}\n"),
     ("qasida: runtime error: array index out of bounds "
     "(index 4, len 2) at trap.fg:4\n")),
    ("oob-string",
     ("fn main() -> int {\n"
     "    let s: str = \"abc\";\n"
     "    let i: int = 9;\n"
     "    println(s[i]);\n"
     "    return 0;\n"
     "}\n"),
     ("qasida: runtime error: string index out of bounds "
     "(index 9, len 3) at trap.fg:4\n")),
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
        missing = write("missing.fg", MISSING)
        non_result = write("nonresult.fg", NON_RESULT)
        unknown = write("unknown.fg", UNKNOWN_VARIANT)
        empty_ok = write("empty.fg", EMPTY_OK)

        for mode, prefix in (("hosted", []), ("python", ["--python"])):
            r = forge(prefix, ["check", accept], td)
            if not check(f"declared superset accepts ({mode})",
                         r.returncode == 0, r.stderr.strip()):
                failures.append(f"superset {mode}")
            r = forge(prefix, ["run", accept], td)
            if not check(f"accept runs, `fails` var ok ({mode})",
                         r.returncode == 0 and r.stdout == "err\n1\n",
                         repr(r.stdout) + r.stderr.strip()):
                failures.append(f"accept run {mode}")
            r = forge(prefix, ["check", empty_ok], td)
            if not check(f"fails {{}} on never-failing fn ({mode})",
                         r.returncode == 0, r.stderr.strip()):
                failures.append(f"empty {mode}")
            r = forge(prefix, ["check", non_result], td)
            if not check(f"fails on non-Result rejects ({mode})",
                         r.returncode != 0
                         and "needs a Result<T, E> return type"
                         in r.stderr, r.stderr.strip()):
                failures.append(f"non-result {mode}")
            r = forge(prefix, ["check", unknown], td)
            if not check(f"unknown variant rejects ({mode})",
                         r.returncode != 0
                         and "names 'Bogus', which is not a variant "
                             "of LoadError" in r.stderr,
                         r.stderr.strip()):
                failures.append(f"unknown {mode}")

        # Missing variant: transitive caller flagged, and the
        # diagnostic is byte-identical in both compilers.
        diags = {}
        for mode, prefix in (("hosted", []), ("python", ["--python"])):
            r = forge(prefix, ["check", missing], td)
            diags[mode] = r.stderr
            want = ("fails clause on 'mid' does not declare 'NotFound' "
                    "(inferred error set {NotFound} is not covered by "
                    "fails {Other}; witness: mid -> leaf)")
            if not check(f"missing variant named + witness ({mode})",
                         r.returncode != 0 and want in r.stderr,
                         r.stderr.strip()):
                failures.append(f"missing {mode}")
        core = ("15:1: fails clause on 'mid' does not declare "
                "'NotFound'")
        if not check("missing-variant message+location parity",
                     core in diags["hosted"]
                     and "fails clause on 'mid' does not declare "
                         "'NotFound'" in diags["python"]
                     and "missing.fg:15:1" in diags["python"],
                     repr(diags)):
            failures.append("diag parity")

        # fmt round-trip: clause order preserved, idempotent,
        # formatted output still checks.
        fmt_p = write("fmtcase.fg", ACCEPT)
        r = forge([], ["fmt", fmt_p], td)
        with open(fmt_p) as f:
            once = f.read()
        r2 = forge([], ["fmt", fmt_p], td)
        with open(fmt_p) as f:
            twice = f.read()
        if not check("fmt keeps fails clause, idempotent",
                     r.returncode == 0 and r2.returncode == 0
                     and "fails { NotFound }" in once
                     and "fails { NotFound, Other }" in once
                     and once == twice, repr(once)):
            failures.append("fmt")
        r = forge([], ["check", fmt_p], td)
        if not check("formatted output checks", r.returncode == 0,
                     r.stderr.strip()):
            failures.append("fmt check")

        # IoError end-to-end from a random cwd (hosted): stdlib
        # imports resolve outside the repo root.
        io_p = write("io.fg", IO_PROG)
        with open(os.path.join(td, "present.txt"), "w") as f:
            f.write("hello io\n")
        for mode, prefix in (("hosted", []), ("python", ["--python"])):
            r = forge(prefix, ["run", io_p], td)
            if not check(f"IoError fails {{NotFound}} runs ({mode})",
                         r.returncode == 0
                         and r.stdout == "notfound\nhello io\n",
                         repr(r.stdout) + r.stderr.strip()):
                failures.append(f"io {mode}")

        # Trap locations, both compilers, exit 1, exact stderr.
        for name, src, want in TRAPS:
            p = write("trap.fg", src)
            for mode, prefix in (("hosted", []),
                                 ("python", ["--python"])):
                r = forge(prefix, ["run", p], td)
                if not check(f"trap {name} location ({mode})",
                             r.returncode == 1 and r.stderr == want,
                             f"rc={r.returncode} {r.stderr!r}"):
                    failures.append(f"trap {name} {mode}")

    if failures:
        print(f"FAIL: {len(failures)} check(s): {failures}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
