#!/usr/bin/env python3
"""Typed JSON front door (tests/test_json_typed_v1.py).

forge_lang/stdlib/json.fg exposes Result-returning accessors
(json_get_str/num/int/bool and *_path variants for nested
objects) over the json2.fg parser: a missing key or a
wrong-typed value is a named error, never a silent "".
The legacy stringly json_get keeps its old behaviour
(string values only, "" otherwise) and is deprecated in
place. Also pins the http_server.fg fix: building a program
that calls http_serve_n must not leak a C unused-variable
warning for the discarded http_close result.

Every program runs under BOTH compilers (hosted default and
QASIDA_COMPILER=python) and must match exactly.
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]
ENV_HOSTED = {k: v for k, v in os.environ.items()
              if k != "QASIDA_COMPILER"}
ENV_PY = dict(os.environ, QASIDA_COMPILER="python")

FAILURES = []


def check(name, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'} {name} {detail}")
    if not cond:
        FAILURES.append(name)


def run_both(name, source, expected):
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "prog.fg")
        with open(path, "w") as f:
            f.write(source)
        for label, env in (("hosted", ENV_HOSTED), ("python", ENV_PY)):
            r = subprocess.run(FORGE + ["run", path], capture_output=True,
                               text=True, cwd=ROOT, env=env, check=False)
            check(f"{name} [{label}] rc0", r.returncode == 0,
                  r.stderr[-300:])
            check(f"{name} [{label}] exact stdout",
                  r.stdout == expected,
                  f"got {r.stdout!r}" if r.stdout != expected else "")


TYPED = '''import "json.fg";
fn main() -> int {
    let text: str = "{\\"name\\": \\"qasida\\", \\"age\\": 42, \\"admin\\": true, \\"user\\": {\\"score\\": 9.5, \\"active\\": false}, \\"tags\\": [1, 2], \\"nothing\\": null}";
    let age: Result<float, str> = json_get_num(text, "age");
    println(age.ok, age.value);
    let ai: Result<int, str> = json_get_int(text, "age");
    println(ai.ok, ai.value);
    let nm: Result<str, str> = json_get_str(text, "name");
    println(nm.ok, nm.value);
    let ad: Result<bool, str> = json_get_bool(text, "admin");
    println(ad.ok, ad.value);
    let sc: Result<float, str> = json_get_num_path(text, ["user", "score"]);
    println(sc.ok, sc.value);
    let act: Result<bool, str> = json_get_bool_path(text, ["user", "active"]);
    println(act.ok, act.value);
    let miss: Result<float, str> = json_get_num(text, "nope");
    println(miss.ok, miss.error);
    let miss2: Result<str, str> = json_get_str_path(text, ["user", "nope"]);
    println(miss2.ok, miss2.error);
    let wrong: Result<float, str> = json_get_num(text, "name");
    println(wrong.ok, wrong.error);
    let wrong2: Result<str, str> = json_get_str(text, "age");
    println(wrong2.ok, wrong2.error);
    let wrong3: Result<bool, str> = json_get_bool(text, "age");
    println(wrong3.ok, wrong3.error);
    let wrong4: Result<str, str> = json_get_str(text, "nothing");
    println(wrong4.ok, wrong4.error);
    let frac: Result<int, str> = json_get_int_path(text, ["user", "score"]);
    println(frac.ok, frac.error);
    let deep: Result<str, str> = json_get_str_path(text, ["age", "x"]);
    println(deep.ok, deep.error);
    let root: Result<str, str> = json_get_str("[1, 2]", "a");
    println(root.ok, root.error);
    let empty: Result<str, str> = json_get_str_path(text, []);
    println(empty.ok, empty.error);
    println("legacy=[", json_get(text, "age"), "]");
    println(json_get(text, "name"));
    println(json_make("lang", "qasida"));
    return 0;
}
'''

TYPED_EXPECTED = (
    "true 42\ntrue 42\ntrue qasida\ntrue true\ntrue 9.5\n"
    "true false\nfalse json: missing key 'nope'\n"
    "false json: missing key 'nope'\n"
    "false json: key 'name' is string, not number\n"
    "false json: key 'age' is number, not string\n"
    "false json: key 'age' is number, not bool\n"
    "false json: key 'nothing' is null, not string\n"
    "false json: key 'score' is not an integer in exact range\n"
    "false json: key 'age' is number, not object\n"
    "false json: root is array, not object\n"
    "false json: empty key path\n"
    "legacy=[  ]\nqasida\n{\"lang\": \"qasida\"}\n"
)

DEMO_EXPECTED = (
    "qasida\n42\ntrue\n9.5\njson: missing key 'version'\n"
    "json: key 'name' is string, not number\n"
    "{\"lang\": \"qasida\"}\nlegacy age=[  ]\n"
)

HTTP_PROBE = '''import "http_server.fg";
fn main() -> int {
    let a: [str] = args();
    if len(a) > 99 {
        println(http_serve_n(18766, "ok", 1));
    }
    println(http_get_path("GET /x HTTP/1.1\\r\\n\\r\\n"));
    return 0;
}
'''


def main():
    print("typed JSON front door + http warning fix")
    run_both("typed accessors", TYPED, TYPED_EXPECTED)

    demo = os.path.join(ROOT, "examples", "json_demo.fg")
    for label, env in (("hosted", ENV_HOSTED), ("python", ENV_PY)):
        r = subprocess.run(FORGE + ["run", demo], capture_output=True,
                           text=True, cwd=ROOT, env=env, check=False)
        check(f"json_demo [{label}] rc0", r.returncode == 0,
              r.stderr[-300:])
        check(f"json_demo [{label}] exact stdout",
              r.stdout == DEMO_EXPECTED,
              f"got {r.stdout!r}" if r.stdout != DEMO_EXPECTED else "")

    # Touched stdlib modules check standalone under the hosted
    # compiler; the Python compiler's check has no library mode
    # (it requires fn main), so its coverage is the run_both
    # programs above, which import json.fg / http_server.fg.
    for mod in ("json.fg", "http_server.fg"):
        path = os.path.join(ROOT, "forge_lang", "stdlib", mod)
        r = subprocess.run(FORGE + ["check", path],
                           capture_output=True, text=True, cwd=ROOT,
                           env=ENV_HOSTED, check=False)
        check(f"check {mod} [hosted] rc0", r.returncode == 0,
              (r.stdout + r.stderr)[-300:])
    run_both("http probe", HTTP_PROBE, "/x\n")

    # Building a caller of http_serve_n leaks no C warning.
    with tempfile.TemporaryDirectory() as td:
        src = os.path.join(td, "http_probe.fg")
        with open(src, "w") as f:
            f.write(HTTP_PROBE)
        out = os.path.join(td, "http_probe")
        r = subprocess.run(FORGE + ["build", src, "-o", out],
                           capture_output=True, text=True, cwd=ROOT,
                           env=ENV_HOSTED, check=False)
        combined = r.stdout + r.stderr
        check("http build rc0", r.returncode == 0, combined[-300:])
        check("http build no C warning", "warning:" not in combined,
              combined[-300:] if "warning:" in combined else "")
        if r.returncode == 0:
            run = subprocess.run([out], capture_output=True, text=True,
                                 check=False)
            check("http probe runs", run.returncode == 0
                  and run.stdout == "/x\n", run.stdout + run.stderr)

    if FAILURES:
        print(f"FAILURES: {FAILURES}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
