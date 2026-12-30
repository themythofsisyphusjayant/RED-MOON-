"""Own test: derive Json round-trip (30 Dec 2026).

Checked existing first: sg_derive_*_text in srcgen.fg was
encode-only (to_json/eq/debug/cli, primitive fields only, CLI
skipped unknown flags and defaulted missing ones), json2.fg is
a typed DOM with no struct decode, and there is no @derive
attribute syntax. This slice adds typed decode:
Name_from_json -> Result<Name, str> rejecting missing,
unknown, duplicate and wrong-typed fields with errors naming
the struct and field, nested struct fields and [prim] array
fields included; Name_default; CLI unique-first-letter short
flags plus Name_try_from_cli rejecting unknown flags, missing
values and wrong-typed values by name (Name_from_cli fail()s
with the same error). (@derive attribute expansion landed later; see
test_derive_attribute_v1.py.) Expansion here is
emitting sg_derive_helper_text once plus
sg_derive_struct_text per struct (sg_derive_all_text bundles
both for a single struct). Generated code is plain Qasida, so
both compilers run it identically; no parser/expand mirror is
touched.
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


GEN = (
    'import "srcgen.fg";\n'
    "fn main() -> int {\n"
    '    println(sg_derive_supported(["name:str", "tags:[str]",'
    ' "addr:Addr"]));\n'
    '    println(sg_derive_supported(["p:[Point]"]));\n'
    '    println(sg_derive_supported(["p:[[int]]"]));\n'
    "    print(sg_derive_helper_text());\n"
    '    print(sg_derive_struct_text("Addr",'
    ' ["city:str", "zip:int"]));\n'
    '    print(sg_derive_struct_text("User",'
    ' ["name:str", "age:int", "score:float", "admin:bool",'
    ' "tags:[str]", "nums:[int]", "addr:Addr"]));\n'
    "    return 0;\n}\n")

USE_MAIN = r'''
fn show_err(text: str) -> int {
    let r: Result<User, str> = User_from_json(text);
    println(r.ok);
    println(r.error);
    return 0;
}
fn main() -> int {
    let u: User = User { name: "jay", age: 21, score: 1.5,
        admin: true, tags: ["a\"b", "c"], nums: [1, -2],
        addr: Addr { city: "Pune", zip: 411001 } };
    let text: str = User_to_json(u);
    println(text);
    let r: Result<User, str> = User_from_json(text);
    println(r.ok);
    println(User_eq(r.value, u));
    println(User_debug(r.value));
    println(User_eq(User_default(), User_default()));
    let full: str = "{\"name\": \"x\", \"age\": 3, \"score\": 2, \"admin\": false, \"tags\": [], \"nums\": [], \"addr\": {\"city\": \"Goa\", \"zip\": 403001}}";
    let r2: Result<User, str> = User_from_json(full);
    println(r2.ok);
    println(User_to_json(r2.value));
    show_err("{\"name\": \"x\"}");
    show_err("{\"name\": \"x\", \"age\": \"old\", \"score\": 1.0, \"admin\": true, \"tags\": [], \"nums\": [], \"addr\": {\"city\": \"Goa\", \"zip\": 1}}");
    show_err("{\"name\": \"x\", \"age\": 3, \"score\": 1.0, \"admin\": true, \"tags\": [], \"nums\": [\"x\"], \"addr\": {\"city\": \"Goa\", \"zip\": 1}}");
    show_err("{\"name\": \"x\", \"age\": 3, \"score\": 1.0, \"admin\": true, \"tags\": [], \"nums\": [], \"addr\": {\"city\": \"Goa\", \"zip\": \"1\"}}");
    show_err("{\"name\": \"x\", \"age\": 3, \"score\": 1.0, \"admin\": true, \"tags\": [], \"nums\": [], \"addr\": {\"city\": \"Goa\", \"zip\": 1}, \"extra\": 1}");
    show_err("{\"name\": \"x\", \"name\": \"y\", \"age\": 3, \"score\": 1.0, \"admin\": true, \"tags\": [], \"nums\": [], \"addr\": {\"city\": \"Goa\", \"zip\": 1}}");
    show_err("[1, 2]");
    show_err("{} garbage");
    println(User_cli_help());
    let c: Result<User, str> = User_try_from_cli(["-n", "jay", "--age", "3", "-s", "2.5", "--admin", "true"]);
    println(c.ok);
    println(User_to_json(c.value));
    let bad1: Result<User, str> = User_try_from_cli(["--bogus", "1"]);
    println(bad1.error);
    let bad2: Result<User, str> = User_try_from_cli(["--age"]);
    println(bad2.error);
    let bad3: Result<User, str> = User_try_from_cli(["--age", "old"]);
    println(bad3.error);
    let bad4: Result<User, str> = User_try_from_cli(["-a", "3"]);
    println(bad4.error);
    return 0;
}
'''

EXPECTED = (
    '{"name": "jay", "age": 21, "score": 1.5, "admin": true, '
    '"tags": ["a\\"b", "c"], "nums": [1, -2], '
    '"addr": {"city": "Pune", "zip": 411001}}\n'
    "true\n"
    "true\n"
    'User { name: "jay", age: 21, score: 1.5, admin: true, '
    'tags: ["a\\"b", "c"], nums: [1, -2], '
    'addr: Addr { city: "Pune", zip: 411001 } }\n'
    "true\n"
    "true\n"
    '{"name": "x", "age": 3, "score": 2.0, "admin": false, '
    '"tags": [], "nums": [], '
    '"addr": {"city": "Goa", "zip": 403001}}\n'
    "false\nUser_from_json: missing field 'age'\n"
    "false\nUser_from_json: field 'age' expected int\n"
    "false\nUser_from_json: field 'nums' expected [int]\n"
    "false\nUser_from_json: field 'addr': "
    "Addr_from_json: field 'zip' expected int\n"
    "false\nUser_from_json: unknown field 'extra'\n"
    "false\nUser_from_json: duplicate field 'name'\n"
    "false\nUser_from_json: expected JSON object\n"
    "false\nUser_from_json: expected JSON object\n"
    "--name <str> (-n)\n--age <int>\n--score <float> (-s)\n"
    "--admin <bool>\n"
    "true\n"
    '{"name": "jay", "age": 3, "score": 2.5, "admin": true, '
    '"tags": [], "nums": [], '
    '"addr": {"city": "", "zip": 0}}\n'
    "User_from_cli: unknown flag '--bogus'\n"
    "User_from_cli: missing value for '--age'\n"
    "User_from_cli: field 'age' expected int\n"
    "User_from_cli: unknown flag '-a'\n")


def main():
    with tempfile.TemporaryDirectory() as td:
        gen_path = os.path.join(td, "gen.fg")
        with open(gen_path, "w", encoding="utf-8") as f:
            f.write(GEN)
        r = run_cli("run", gen_path)
        check("derive generator runs", r.returncode == 0,
              r.stderr[:300])
        lines = r.stdout.split("\n")
        check("supported prim/array/struct/[struct], not nested",
              lines[:3] == ["true", "true", "false"],
              r.stdout[:100])
        body = "\n".join(lines[3:])
        check("generated from_json present",
              "fn User_from_json(text: str) -> Result<User, str>"
              in body and "fn Addr_from_json" in body)
        use = ("struct Addr { city: str; zip: int; }\n"
               "struct User { name: str; age: int; score: float; "
               "admin: bool; tags: [str]; nums: [int]; "
               "addr: Addr; }\n" + body + USE_MAIN)
        use_path = os.path.join(td, "use.fg")
        with open(use_path, "w", encoding="utf-8") as f:
            f.write(use)
        for label, py in (("python", True), ("hosted", False)):
            r = run_cli("run", use_path, python=py)
            check(f"round-trip+rejects {label}",
                  r.returncode == 0 and r.stdout == EXPECTED,
                  f"rc={r.returncode} out={r.stdout!r} "
                  f"err={r.stderr[:300]}")
        # from_cli (non-try) fail()s naming the unknown flag.
        fail_src = use.replace(
            USE_MAIN,
            "\nfn main() -> int {\n"
            '    let u: User = User_from_cli(["--bogus", "1"]);\n'
            "    println(u.age);\n    return 0;\n}\n")
        fail_path = os.path.join(td, "fail.fg")
        with open(fail_path, "w", encoding="utf-8") as f:
            f.write(fail_src)
        for label, py in (("python", True), ("hosted", False)):
            r = run_cli("run", fail_path, python=py)
            check(f"from_cli unknown flag fails {label}",
                  r.returncode != 0
                  and "unknown flag '--bogus'"
                  in (r.stdout + r.stderr),
                  f"rc={r.returncode} out={r.stdout!r} "
                  f"err={r.stderr[:300]}")

    # fmt idempotent on the touched .fg file (copy, never in
    # place here so a fmt surprise cannot rewrite the stdlib).
    with tempfile.TemporaryDirectory() as td:
        copy = os.path.join(td, "srcgen.fg")
        with open(os.path.join(REPO, "forge_lang", "stdlib",
                               "srcgen.fg"), encoding="utf-8") as f:
            src = f.read()
        with open(copy, "w", encoding="utf-8") as f:
            f.write(src)
        run_cli("fmt", copy)
        with open(copy, encoding="utf-8") as f:
            once = f.read()
        run_cli("fmt", copy)
        with open(copy, encoding="utf-8") as f:
            twice = f.read()
        check("srcgen fmt idempotent", once == twice)

    print(f"{PASS}/{PASS + FAIL} PASS")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
