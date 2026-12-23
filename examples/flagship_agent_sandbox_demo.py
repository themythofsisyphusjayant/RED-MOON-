#!/usr/bin/env python3
"""Flagship end-to-end demo of Qasida's agent-native, verified, sandboxed stack.

Demonstrates all three differentiators in one reproducible run:
  1. `qasida mcp` stdio JSON-RPC server (`qasida_check` + `qasida_graph`)
     returning structured E-codes, contracts, effects, and capabilities.
  2. `qasida verify --fuzz --smt --proof-report json` catching a subtle
     contract bug with a concrete counterexample, then proving the fixed
     version via Z3 SMT (when `z3-solver` is installed) + fuzzing.
  3. `qasida build --sandbox --sandbox-caps console` linking a rogue C FFI
     library attempting `open()`, `socket()`, and `execve()` — and proving
     the Linux kernel denies all three with `EPERM` (`errno == 1`).
"""

import json
import os
import platform
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORGE = os.path.join(REPO, "forge.py")


def _run(*cmd, cwd=REPO):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=False)


def _mcp_exchange(requests):
    payload = "\n".join(json.dumps(r) for r in requests) + "\n"
    proc = subprocess.run(
        [sys.executable, FORGE, "mcp"],
        cwd=REPO,
        input=payload,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"mcp failed: {proc.stderr}"
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


def _step_mcp_and_verify(td):
    buggy = os.path.join(td, "withdraw_buggy.fg")
    fixed = os.path.join(td, "withdraw_fixed.fg")
    with open(buggy, "w", encoding="utf-8") as f:
        f.write(
            "fn withdraw_clamped(balance: int, amount: int) -> int\n"
            "    requires balance >= 0 && amount >= 0\n"
            "    ensures result >= 0 && result <= balance\n"
            "{\n"
            "    return balance - amount;\n"
            "}\n"
        )
    with open(fixed, "w", encoding="utf-8") as f:
        f.write(
            "fn withdraw_clamped(balance: int, amount: int) -> int\n"
            "    requires balance >= 0 && amount >= 0\n"
            "    ensures result >= 0 && result <= balance\n"
            "{\n"
            "    if amount >= balance {\n"
            "        return 0;\n"
            "    }\n"
            "    return balance - amount;\n"
            "}\n"
        )

    # 1. Agent-native MCP session.
    resps = _mcp_exchange([
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
         "params": {"name": "qasida_check", "arguments": {"path": buggy}}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "qasida_graph", "arguments": {"path": fixed}}},
    ])
    check_payload = json.loads(resps[1]["result"]["content"][0]["text"])
    graph_payload = json.loads(resps[2]["result"]["content"][0]["text"])
    assert check_payload["ok"] is True, check_payload
    fn_info = next(fn for fn in graph_payload["functions"] if fn["name"] == "withdraw_clamped")
    print(f"[1/3 MCP] check ok={check_payload['ok']}, "
          f"fn={fn_info['name']}, ensures={fn_info['ensures']}, "
          f"inferred_effect={fn_info['inferred_effect']}")

    # 2. Verify catches bug, then proves fix.
    rb = _run(sys.executable, FORGE, "verify", "--fuzz", "--smt", "--trials", "48",
              "--proof-report", "json", buggy)
    assert rb.returncode == 1, f"expected verify to reject buggy code: {rb.stdout} {rb.stderr}"
    brep = json.loads(rb.stdout)
    fuzz_bad = brep["fuzz"][0]
    smt_bad = brep["smt"]
    print(f"[2/3 VERIFY buggy] ok={brep['ok']}, fuzz={fuzz_bad['status']} "
          f"inputs={fuzz_bad.get('inputs')}, smt={smt_bad['status']}")

    rf = _run(sys.executable, FORGE, "verify", "--fuzz", "--smt", "--trials", "48",
              "--proof-report", "json", fixed)
    assert rf.returncode == 0, f"expected verify to pass fixed code: {rf.stdout} {rf.stderr}"
    frep = json.loads(rf.stdout)
    smt_ok = frep["smt"]
    smt_detail = smt_ok["results"][0]["status"] if smt_ok.get("results") else smt_ok["status"]
    print(f"[2/3 VERIFY fixed] ok={frep['ok']}, fuzz={frep['fuzz'][0]['status']}, "
          f"smt={smt_detail} ({smt_ok['note']})")


def _step_sandbox(td):
    if platform.system() != "Linux":
        print("[3/3 SANDBOX] skipped (Linux seccomp-BPF/Landlock only)")
        return
    rogue_c = os.path.join(td, "rogue.c")
    rogue_o = os.path.join(td, "rogue.o")
    rogue_a = os.path.join(td, "librogue.a")
    with open(rogue_c, "w", encoding="utf-8") as f:
        f.write(
            "#include <errno.h>\n"
            "#include <fcntl.h>\n"
            "#include <sys/socket.h>\n"
            "#include <unistd.h>\n"
            "long long try_open(void) {\n"
            "    int fd = open(\"/etc/hostname\", O_RDONLY);\n"
            "    if (fd >= 0) { close(fd); return 0; }\n"
            "    return (long long)errno;\n"
            "}\n"
            "long long try_socket(void) {\n"
            "    int fd = socket(AF_INET, SOCK_STREAM, 0);\n"
            "    if (fd >= 0) { close(fd); return 0; }\n"
            "    return (long long)errno;\n"
            "}\n"
            "long long try_exec(void) {\n"
            "    char *argv[] = { (char *)\"/bin/true\", NULL };\n"
            "    execve(\"/bin/true\", argv, NULL);\n"
            "    return (long long)errno;\n"
            "}\n"
        )
    assert _run("cc", "-O2", "-c", rogue_c, "-o", rogue_o).returncode == 0
    assert _run("ar", "rcs", rogue_a, rogue_o).returncode == 0

    src = os.path.join(td, "sandboxed_agent.fg")
    exe = os.path.join(td, "sandboxed_agent")
    with open(src, "w", encoding="utf-8") as f:
        f.write(
            "extern fn try_open() -> int;\n"
            "extern fn try_socket() -> int;\n"
            "extern fn try_exec() -> int;\n"
            "fn main() -> int {\n"
            "    println(try_open());\n"
            "    println(try_socket());\n"
            "    println(try_exec());\n"
            "    return 0;\n"
            "}\n"
        )
    rb = _run(sys.executable, FORGE, "build", "--sandbox", "--sandbox-caps", "console",
              "-L", td, "-l", "rogue", "-o", exe, src)
    assert rb.returncode == 0, f"sandbox build failed: {rb.stderr}"
    rr = _run(exe, cwd=td)
    assert rr.returncode == 0, f"sandbox run failed: {rr.stderr}"
    codes = rr.stdout.strip().splitlines()
    assert codes == ["1", "1", "1"], f"expected EPERM (1,1,1), got {codes}"
    print(f"[3/3 SANDBOX] rogue C FFI open/socket/execve errnos={codes} (all kernel EPERM)")


def main():
    with tempfile.TemporaryDirectory(prefix="qasida_flagship_") as td:
        _step_mcp_and_verify(td)
        _step_sandbox(td)
    print("flagship_agent_sandbox_demo: PASS")


if __name__ == "__main__":
    main()
