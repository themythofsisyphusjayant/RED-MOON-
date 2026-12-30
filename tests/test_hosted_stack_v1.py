#!/usr/bin/env python3
"""Hosted compiler stack regression (30 Dec 2026).

The hosted (self-hosted) compiler segfaulted with rc=139 on any
program containing an `if` inside a nested loop -- which includes
importing stdlib strings.fg/stats.fg (word_count/median) and
examples/ecosystem/word_stats.fg -- whenever the process stack
limit was the Linux/macOS default 8 MB. It passed at 12 MB: the
recursive check/infer/codegen walk simply needs more stack than
the default main thread gets. The Python compiler was unaffected.

Fix: codegen emits the entry as forge_qasida_main plus a thin C
main that runs it on a big-stack thread (forge_run_main in
forge_lang/runtime/native.h), mirrored in the selfhost codegen.

Second failure (fuzz seed 189, 30 Dec 2026): 256 MB was still
not enough for deeply nested call expressions. The hosted
codegen walk spends ~3.5 MB of stack per nesting level at -O0
(cg_gen_expr + cg_gen_call frames, HCodegen by value), so calls
nested 75 deep segfaulted silently (rc=139, empty output) while
the Python compiler ran the same program fine; seed 189 nests
85. Fix: the entry thread stack is 1 GB with a quartering
fallback ladder, the SIGSEGV handler also recognises the
large-frame overflow signature (fault address just above sp),
and the shipped hosted binary is rebuilt at -O1 (the documented
bootstrap flags), halving those frames. Case 3 below pins
160-deep nested calls, over twice the old ceiling.

This test pins the user-visible behaviour: the shipped hosted
binary must check/emit/run the nested-loop-if repro and a
strings.fg import under an explicit 8 MB stack limit (soft AND
hard, so the fix cannot pass merely by raising RLIMIT_STACK --
the big-stack thread has to carry it). Program content is unique
per run so the hosted compiler's /tmp/qasida_cache cannot mask a
crashing compile with a cached result.

Run: python3 tests/test_hosted_stack_v1.py
"""
import os
import subprocess
import tempfile
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOSTED = os.path.join(ROOT, "bin", "qasida-hosted")
if not os.path.isfile(HOSTED):
    HOSTED = os.path.join(ROOT, "forge_lang", "bin", "qasida-hosted")

STACK_8MB = 8 * 1024 * 1024


def _limit_stack():
    import resource
    resource.setrlimit(resource.RLIMIT_STACK, (STACK_8MB, STACK_8MB))


def run_hosted(args, timeout=300):
    kwargs = {}
    if os.name == "posix":
        kwargs["preexec_fn"] = _limit_stack
    return subprocess.run([HOSTED, *args], cwd=ROOT, capture_output=True,
                          text=True, timeout=timeout, check=False, **kwargs)


def main():
    if not os.path.isfile(HOSTED):
        print(f"FAIL: hosted binary missing at {HOSTED}")
        return 1
    token = uuid.uuid4().hex
    failures = []
    with tempfile.TemporaryDirectory(prefix="qasida_stack_") as td:
        # 1. Minimal repro: if inside nested for loops.
        repro = os.path.join(td, "nested_loop_if.fg")
        with open(repro, "w", encoding="utf-8") as f:
            f.write(
                f"// cache-bust {token}\n"
                "fn count_pos(a: [int], b: [int]) -> int {\n"
                "    let mut n: int = 0;\n"
                "    for x in a {\n"
                "        for y in b {\n"
                "            if y > 0 { n = n + x; }\n"
                "        }\n"
                "    }\n"
                "    return n;\n"
                "}\n"
                "fn main() -> int {\n"
                f"    println(\"{token}\");\n"
                "    println(count_pos([1, 2], [3, -1, 4]));\n"
                "    return 0;\n"
                "}\n"
            )
        for verb in ("check", "emit", "run"):
            r = run_hosted([verb, repro])
            if r.returncode != 0:
                failures.append(
                    f"hosted {verb} nested-loop-if rc={r.returncode} "
                    f"stderr={r.stderr[-300:]!r}")
            elif verb == "run" and r.stdout != f"{token}\n6\n":
                failures.append(f"hosted run wrong stdout: {r.stdout!r}")
            else:
                print(f"PASS: hosted {verb} nested-loop-if at 8 MB stack")

        # 2. Real-world trigger: importing stdlib strings.fg.
        imp = os.path.join(td, "import_strings.fg")
        with open(imp, "w", encoding="utf-8") as f:
            f.write(
                f"// cache-bust {token}\n"
                "import \"strings.fg\";\n"
                "fn main() -> int {\n"
                f"    println(word_count(\"hello {token} world\"));\n"
                "    return 0;\n"
                "}\n"
            )
        for verb in ("check", "run"):
            r = run_hosted([verb, imp])
            if r.returncode != 0:
                failures.append(
                    f"hosted {verb} import strings.fg rc={r.returncode} "
                    f"stderr={r.stderr[-300:]!r}")
            elif verb == "run" and r.stdout.strip() != "3":
                failures.append(
                    f"hosted run strings.fg wrong stdout: {r.stdout!r}")
            else:
                print(f"PASS: hosted {verb} import strings.fg at 8 MB stack")

        # 3. Fuzz seed 189 shape: calls nested far past the old
        # 75-deep ceiling (160 deep, unique token for cache).
        depth = 160
        expr = "1"
        for _ in range(depth):
            expr = f"h({expr}, 1)"
        nested = os.path.join(td, "nested_calls.fg")
        with open(nested, "w", encoding="utf-8") as f:
            f.write(
                f"// cache-bust {token}\n"
                "fn h(a: int, b: int) -> int { return a + b; }\n"
                "fn main() -> int {\n"
                f"    println({expr});\n"
                "    return 0;\n"
                "}\n"
            )
        for verb in ("emit", "run"):
            r = run_hosted([verb, nested])
            if r.returncode != 0:
                failures.append(
                    f"hosted {verb} nested-calls-{depth} "
                    f"rc={r.returncode} stderr={r.stderr[-300:]!r}")
            elif verb == "run" and r.stdout.strip() != str(depth + 1):
                failures.append(
                    f"hosted run nested-calls wrong stdout: "
                    f"{r.stdout!r}")
            else:
                print(f"PASS: hosted {verb} nested-calls-{depth} "
                      "at 8 MB stack")

    if failures:
        print(f"FAIL: {len(failures)} failure(s)")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
