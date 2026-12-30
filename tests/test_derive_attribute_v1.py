"""Own test: @derive attribute expansion (30 Dec 2026).

Checked existing first: srcgen.fg sg_derive_*_text generators
emitted derive code as text (no attribute syntax; arrays of
structs unsupported) and derive.fg was only a (type, trait)
registry. This slice adds @derive(Json, Eq, Debug, Cli) on a
struct in the token expansion layer of both compilers
(forge_lang/expand.py + examples/selfhost_expand.fg),
generating Name_default plus the requested Name_to_json /
Name_from_json (typed decode, named errors) / Name_eq /
Name_debug / Name_cli_help / Name_try_from_cli /
Name_from_cli functions over the dv_* helpers in stdlib
derive_runtime.fg. Field types: primitives, arrays of
primitives, a named struct, and an array of named structs
(the srcgen generators gain [Struct] support too). Unknown,
duplicate or misplaced derives and unsupported field types
are expansion errors naming the problem, in both compilers.
"""

import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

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


def run_cli(*args, python=True):
    env = dict(os.environ)
    env.pop("QASIDA_COMPILER", None)
    cmd = [sys.executable, os.path.join(REPO, "forge.py")]
    if python:
        cmd.append("--python")
    return subprocess.run(cmd + list(args), cwd=REPO,
                          capture_output=True, text=True,
                          check=False, env=env)


MAIN = r'''
@derive(Json, Eq, Debug, Cli)
struct Point { x: int; y: int; }

@derive(Json, Eq, Debug, Cli)
struct User {
    name: str;
    age: int;
    score: float;
    admin: bool;
    tags: [str];
    nums: [int];
    home: Point;
    points: [Point];
}

@derive(Eq)
struct Tag { name: str; n: int; }

@derive(Json)
struct Note { text: str; at: Point; }

fn show_err(text: str) -> int {
    let r: Result<User, str> = User_from_json(text);
    println(r.ok);
    println(r.error);
    return 0;
}

fn main() -> int {
    let u: User = User { name: "jay", age: 21, score: 1.5,
        admin: true, tags: ["a\"b", "c"], nums: [1, -2],
        home: Point { x: 1, y: 2 },
        points: [Point { x: 3, y: 4 }, Point { x: 5, y: 6 }] };
    let text: str = User_to_json(u);
    println(text);
    let r: Result<User, str> = User_from_json(text);
    println(r.ok);
    println(User_eq(r.value, u));
    println(User_eq(u, User_default()));
    println(User_debug(u));
    println(User_eq(User_default(), User_default()));
    println(Point_debug(Point_default()));
    println(Tag_eq(Tag { name: "a", n: 1 },
                   Tag { name: "a", n: 1 }));
    println(Tag_eq(Tag_default(), Tag { name: "", n: 0 }));
    let note: Result<Note, str> = Note_from_json(
        "{\"text\": \"hi\", \"at\": {\"x\": 7, \"y\": 8}}");
    println(note.ok);
    println(Note_to_json(note.value));
    show_err("{\"name\": \"x\"}");
    show_err("{\"name\": \"x\", \"age\": \"old\", \"score\": 1.0, \"admin\": true, \"tags\": [], \"nums\": [], \"home\": {\"x\": 1, \"y\": 2}, \"points\": []}");
    show_err("{\"name\": \"x\", \"age\": 3, \"score\": 1.0, \"admin\": true, \"tags\": [], \"nums\": [], \"home\": {\"x\": 1, \"y\": 2}, \"points\": [{\"x\": \"a\", \"y\": 2}]}");
    show_err("{\"name\": \"x\", \"age\": 3, \"score\": 1.0, \"admin\": true, \"tags\": [], \"nums\": [], \"home\": {\"x\": 1, \"y\": 2}, \"points\": [], \"extra\": 1}");
    show_err("{\"name\": \"x\", \"name\": \"y\", \"age\": 3, \"score\": 1.0, \"admin\": true, \"tags\": [], \"nums\": [], \"home\": {\"x\": 1, \"y\": 2}, \"points\": []}");
    show_err("[1, 2]");
    println(User_cli_help());
    let c: Result<User, str> = User_try_from_cli(
        ["-n", "jay", "--age", "3", "-s", "2.5",
         "--admin", "true"]);
    println(c.ok);
    println(User_to_json(c.value));
    let bad1: Result<User, str> =
        User_try_from_cli(["--bogus", "1"]);
    println(bad1.error);
    let bad2: Result<User, str> = User_try_from_cli(["--age"]);
    println(bad2.error);
    let bad3: Result<User, str> =
        User_try_from_cli(["--age", "old"]);
    println(bad3.error);
    let bad4: Result<User, str> =
        User_try_from_cli(["-a", "3"]);
    println(bad4.error);
    return 0;
}
'''

EXPECTED = (
    '{"name": "jay", "age": 21, "score": 1.5, "admin": true, '
    '"tags": ["a\\"b", "c"], "nums": [1, -2], '
    '"home": {"x": 1, "y": 2}, '
    '"points": [{"x": 3, "y": 4}, {"x": 5, "y": 6}]}\n'
    "true\n"
    "true\n"
    "false\n"
    'User { name: "jay", age: 21, score: 1.5, admin: true, '
    'tags: ["a\\"b", "c"], nums: [1, -2], '
    'home: Point { x: 1, y: 2 }, '
    'points: [Point { x: 3, y: 4 }, Point { x: 5, y: 6 }] }\n'
    "true\n"
    "Point { x: 0, y: 0 }\n"
    "true\n"
    "true\n"
    "true\n"
    '{"text": "hi", "at": {"x": 7, "y": 8}}\n'
    "false\nUser_from_json: missing field 'age'\n"
    "false\nUser_from_json: field 'age' expected int\n"
    "false\nUser_from_json: field 'points': "
    "Point_from_json: field 'x' expected int\n"
    "false\nUser_from_json: unknown field 'extra'\n"
    "false\nUser_from_json: duplicate field 'name'\n"
    "false\nUser_from_json: expected JSON object\n"
    "--name <str> (-n)\n--age <int>\n--score <float> (-s)\n"
    "--admin <bool>\n"
    "true\n"
    '{"name": "jay", "age": 3, "score": 2.5, "admin": true, '
    '"tags": [], "nums": [], "home": {"x": 0, "y": 0}, '
    '"points": []}\n'
    "User_from_cli: unknown flag '--bogus'\n"
    "User_from_cli: missing value for '--age'\n"
    "User_from_cli: field 'age' expected int\n"
    "User_from_cli: unknown flag '-a'\n")

REJECTS = [
    ("unknown derive",
     ("@derive(Http)\nstruct S { x: int; }\n"
     "fn main() -> int { return 0; }\n"),
     "unknown derive 'Http'"),
    ("duplicate derive",
     ("@derive(Json, Json)\nstruct S { x: int; }\n"
     "fn main() -> int { return 0; }\n"),
     "duplicate derive 'Json'"),
    ("empty derive",
     ("@derive()\nstruct S { x: int; }\n"
     "fn main() -> int { return 0; }\n"),
     "@derive needs at least one"),
    ("unknown attribute",
     ("@foo\nstruct S { x: int; }\n"
     "fn main() -> int { return 0; }\n"),
     "unknown attribute '@foo'"),
    ("derive on fn",
     "@derive(Json)\nfn main() -> int { return 0; }\n",
     "must be followed by a struct"),
    ("generic struct",
     ("@derive(Json)\nstruct S<T> { x: T; }\n"
     "fn main() -> int { return 0; }\n"),
     "does not support generic struct 'S'"),
    ("nested array field",
     ("@derive(Json)\nstruct S { xs: [[int]]; }\n"
     "fn main() -> int { return 0; }\n"),
     "unsupported type '[[int]]'"),
    ("embed item",
     ("struct A { x: int; }\n"
     "@derive(Json)\nstruct S { embed A; y: int; }\n"
     "fn main() -> int { return 0; }\n"),
     "may not contain embed/mixin/invariant"),
]

GEN = (
    'import "srcgen.fg";\n'
    "fn main() -> int {\n"
    '    println(sg_derive_supported(["p:[Point]"]));\n'
    '    println(sg_derive_supported(["p:[[int]]"]));\n'
    "    print(sg_derive_helper_text());\n"
    '    print(sg_derive_struct_text("Point",'
    ' ["x:int", "y:int"]));\n'
    '    print(sg_derive_struct_text("Team",'
    ' ["name:str", "members:[Point]"]));\n'
    "    return 0;\n}\n")

USE_MAIN = r'''
fn main() -> int {
    let t: Team = Team { name: "core",
        members: [Point { x: 1, y: 2 }, Point { x: 3, y: 4 }] };
    let text: str = Team_to_json(t);
    println(text);
    let r: Result<Team, str> = Team_from_json(text);
    println(r.ok);
    println(Team_eq(r.value, t));
    println(Team_debug(t));
    println(Team_eq(Team_default(), Team_default()));
    let bad: Result<Team, str> = Team_from_json(
        "{\"name\": \"x\", \"members\": [{\"x\": \"a\", \"y\": 2}]}");
    println(bad.error);
    let c: Result<Team, str> = Team_try_from_cli(["-n", "core"]);
    println(Team_to_json(c.value));
    return 0;
}
'''

USE_EXPECTED = (
    '{"name": "core", "members": [{"x": 1, "y": 2}, '
    '{"x": 3, "y": 4}]}\n'
    "true\n"
    "true\n"
    'Team { name: "core", '
    'members: [Point { x: 1, y: 2 }, Point { x: 3, y: 4 }] }\n'
    "true\n"
    "Team_from_json: field 'members': "
    "Point_from_json: field 'x' expected int\n"
    '{"name": "core", "members": []}\n')


def main():
    with tempfile.TemporaryDirectory() as td:
        main_path = os.path.join(td, "main.fg")
        with open(main_path, "w", encoding="utf-8") as f:
            f.write(MAIN)
        for label, py in (("python", True), ("hosted", False)):
            r = run_cli("run", main_path, python=py)
            check(f"@derive round-trip+rejects {label}",
                  r.returncode == 0 and r.stdout == EXPECTED,
                  f"rc={r.returncode} out={r.stdout!r} "
                  f"err={r.stderr[:300]}")
        for name, src, needle in REJECTS:
            path = os.path.join(td, "reject.fg")
            with open(path, "w", encoding="utf-8") as f:
                f.write(src)
            for label, py in (("python", True),
                              ("hosted", False)):
                r = run_cli("check", path, python=py)
                check(f"reject {name} {label}",
                      r.returncode != 0
                      and needle in (r.stdout + r.stderr),
                      f"rc={r.returncode} "
                      f"out={(r.stdout + r.stderr)[:300]!r}")
        # srcgen generators: [Struct] fields.
        gen_path = os.path.join(td, "gen.fg")
        with open(gen_path, "w", encoding="utf-8") as f:
            f.write(GEN)
        r = run_cli("run", gen_path)
        check("srcgen generator runs", r.returncode == 0,
              r.stderr[:300])
        lines = r.stdout.split("\n")
        check("srcgen supported [Point], not [[int]]",
              lines[:2] == ["true", "false"], r.stdout[:100])
        body = "\n".join(lines[2:])
        use = ("struct Point { x: int; y: int; }\n"
               "struct Team { name: str; members: [Point]; }\n"
               + body + USE_MAIN)
        use_path = os.path.join(td, "use.fg")
        with open(use_path, "w", encoding="utf-8") as f:
            f.write(use)
        for label, py in (("python", True), ("hosted", False)):
            r = run_cli("run", use_path, python=py)
            check(f"srcgen [Struct] round-trip {label}",
                  r.returncode == 0
                  and r.stdout == USE_EXPECTED,
                  f"rc={r.returncode} out={r.stdout!r} "
                  f"err={r.stderr[:300]}")

    # fmt idempotent on the touched/new .fg files (copies).
    for rel in ("forge_lang/stdlib/derive_runtime.fg",
                "forge_lang/stdlib/srcgen.fg",
                "forge_lang/stdlib/derive.fg"):
        with tempfile.TemporaryDirectory() as td:
            copy = os.path.join(td, os.path.basename(rel))
            with open(os.path.join(REPO, rel),
                      encoding="utf-8") as f:
                src = f.read()
            with open(copy, "w", encoding="utf-8") as f:
                f.write(src)
            run_cli("fmt", copy)
            with open(copy, encoding="utf-8") as f:
                once = f.read()
            run_cli("fmt", copy)
            with open(copy, encoding="utf-8") as f:
                twice = f.read()
            check(f"fmt idempotent {os.path.basename(rel)}",
                  once == twice)

    print(f"{PASS}/{PASS + FAIL} PASS")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
