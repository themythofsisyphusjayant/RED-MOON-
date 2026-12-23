#!/usr/bin/env python3
"""Agent skill v1: skills/qasida/SKILL.md teaches AI models
to write correct Qasida, and this test keeps it honest —
every complete program fenced ```qasida in the skill is
extracted, compiled and run under BOTH compilers, and its
stdout/exit code must match the pinned `// expect:` /
`// expect-exit:` / `// expect-stderr-contains:` lines
(`// stdin:` feeds one line of stdin). Blocks fenced
```qasida-fragment are declared fragments: counted and
skipped, and they must not contain `fn main` (a runnable
program may not hide in a fragment). Any other qasida-*
fence, an unclosed fence, or a complete program without
pinned expectations fails here, so an example cannot rot
silently when the language changes.

Runs use cwd=repo root: the hosted compiler resolves stdlib
imports relative to the current directory (forge_lang/
stdlib/), which the skill itself documents. The file-IO
example writes agent_skill_example.txt in the repo root;
it is removed before and after every run.

Exits 0 only if every check passes.
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FORGE = [sys.executable, os.path.join(ROOT, "forge.py")]
SKILL_PATH = os.path.join(ROOT, "skills", "qasida", "SKILL.md")
EXAMPLE_FILE = os.path.join(ROOT, "agent_skill_example.txt")
FAILURES = []
CHECKS = [0]


def check(name, ok, detail=""):
    CHECKS[0] += 1
    if ok:
        print(f"ok: {name}")
    else:
        print(f"FAIL: {name} {detail}")
        FAILURES.append(name)


def extract(text):
    """Return (programs, fragments, problems).

    programs: list of dicts with code/expect/exit/stderr/stdin.
    Only ```qasida (complete) and ```qasida-fragment fences
    are allowed among qasida-* info strings.
    """
    programs, fragments, problems = [], [], []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        m = re.match(r"^```(\S*)\s*$", lines[i])
        if not m:
            i += 1
            continue
        info = m.group(1)
        start = i + 1
        j = start
        while j < len(lines) and not re.match(r"^```\s*$", lines[j]):
            j += 1
        if j >= len(lines):
            problems.append(f"unclosed fence at line {i + 1}")
            break
        body = "\n".join(lines[start:j]) + "\n"
        if info == "qasida":
            prog = {"code": body, "expect": [], "exit": 0,
                    "stderr": None, "stdin": "", "line": i + 1}
            for line in body.splitlines():
                if line.startswith("// expect: "):
                    prog["expect"].append(line[len("// expect: "):])
                elif line.startswith("// expect-exit: "):
                    prog["exit"] = int(line[len("// expect-exit: "):])
                elif line.startswith("// expect-stderr-contains: "):
                    prog["stderr"] = line[
                        len("// expect-stderr-contains: "):]
                elif line.startswith("// stdin: "):
                    prog["stdin"] += line[len("// stdin: "):] + "\n"
            programs.append(prog)
        elif info == "qasida-fragment":
            fragments.append({"code": body, "line": i + 1})
        elif info.startswith("qasida"):
            problems.append(
                f"unknown fence info {info!r} at line {i + 1} "
                "(only qasida / qasida-fragment)")
        i = j + 1
    return programs, fragments, problems


def run(args, stdin=""):
    env = dict(os.environ)
    env.pop("QASIDA_COMPILER", None)
    return subprocess.run(args, capture_output=True, text=True,
                          cwd=ROOT, env=env, timeout=180,
                          input=stdin, check=False)


def main():
    check("skills/qasida/SKILL.md exists",
          os.path.isfile(SKILL_PATH))
    with open(SKILL_PATH, encoding="utf-8") as f:
        skill = f.read()

    # Agent-skill frontmatter: name + description.
    check("frontmatter has name: qasida",
          skill.startswith("---\nname: qasida\n"))
    check("frontmatter has a description",
          "\ndescription: " in skill.split("\n---", 1)[0])

    programs, fragments, problems = extract(skill)
    check("extraction has no problems", not problems,
          "; ".join(problems))
    check(f"at least 10 complete programs extracted "
          f"(got {len(programs)})", len(programs) >= 10)
    check(f"fragments declared and few (got {len(fragments)})",
          1 <= len(fragments) <= 4)
    check("no fragment hides a runnable main",
          all("fn main" not in fr["code"] for fr in fragments))
    check("every complete program pins expected stdout",
          all(p["expect"] for p in programs),
          str([p["line"] for p in programs if not p["expect"]]))

    # Coverage: the extracted code itself must teach the
    # required surface, not just the prose around it.
    all_code = "\n".join(p["code"] for p in programs)
    for needle, label in [
            ("fn main", "hello/main"),
            ("struct ", "structs"),
            ("enum ", "enums"),
            ("match ", "match"),
            ("Result<", "Result"),
            ("half(n)?", "? propagation"),
            ("requires ", "contracts requires"),
            ("ensures ", "contracts ensures"),
            ("effect total", "effect levels"),
            ("write_file", "file IO write"),
            ("read_file", "file IO read"),
            ("read_line", "stdin/EOF"),
            ("fail(", "error handling fail"),
            ("assert(", "assert with message"),
            ("...int", "variadic"),
            ("push(", "arrays push")]:
        check(f"coverage: {label}", needle in all_code)

    # The skill must be discoverable from the repo docs.
    with open(os.path.join(ROOT, "README.md"),
              encoding="utf-8") as f:
        readme = f.read()
    check("README points at skills/qasida/SKILL.md",
          "skills/qasida/SKILL.md" in readme)

    # Run every complete program under both compilers and
    # pin stdout/exit/stderr; fmt --check each extracted
    # program so examples stay canonical. The pin comments
    # are test metadata (fmt strips leading comments), so
    # they are removed for the fmt check only.
    for idx, prog in enumerate(programs, 1):
        label = f"example {idx} (skill line {prog['line']})"
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, f"example_{idx}.fg")
            with open(path, "w", encoding="utf-8") as f:
                f.write(prog["code"])
            fmt_path = os.path.join(td, f"example_{idx}_fmt.fg")
            with open(fmt_path, "w", encoding="utf-8") as f:
                f.write("\n".join(
                    line for line in prog["code"].splitlines()
                    if not line.startswith("// expect")
                    and not line.startswith("// stdin: ")) + "\n")
            r = run(FORGE + ["--python", "fmt", "--check",
                             fmt_path])
            check(f"{label}: fmt --check clean",
                  r.returncode == 0,
                  (r.stdout + r.stderr).strip()[:200])
            want_out = "".join(line + "\n"
                               for line in prog["expect"])
            for mode, prefix in (("hosted", []),
                                 ("python", ["--python"])):
                if os.path.exists(EXAMPLE_FILE):
                    os.unlink(EXAMPLE_FILE)
                try:
                    r = run(FORGE + prefix + ["run", path],
                            stdin=prog["stdin"])
                finally:
                    if os.path.exists(EXAMPLE_FILE):
                        os.unlink(EXAMPLE_FILE)
                ok = (r.returncode == prog["exit"]
                      and r.stdout == want_out)
                if prog["stderr"] is not None:
                    ok = ok and prog["stderr"] in r.stderr
                check(f"{label}: {mode} run matches pinned "
                      f"output", ok,
                      f"rc={r.returncode} want {prog['exit']}, "
                      f"stdout={r.stdout!r} want {want_out!r}, "
                      f"stderr={r.stderr.strip()[:200]!r}")

    print(f"{CHECKS[0] - len(FAILURES)}/{CHECKS[0]} checks pass")
    if FAILURES:
        print("FAILURES:", ", ".join(FAILURES))
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
