#!/usr/bin/env python3
"""Tests for Qasida Phase B runtime OS capability sandbox (`--sandbox`).

Verifies on Linux that:
  1. Pure programs built with `--sandbox` run cleanly and produce normal output.
  2. Denied OS capabilities (`net`, `file`, `process`) are ACTUALLY blocked by
     the Linux kernel (seccomp-BPF returning EPERM) even when invoked through
     a C FFI function linked into the binary.
  3. `--sandbox` refuses unsupported combinations (`--freestanding`, `--shared`).
"""

import os
import platform
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORGE = os.path.join(REPO, "forge.py")


def _run(*cmd, cwd=REPO):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=False)


def _test_reject_unsupported(td):
    src = os.path.join(td, "simple.fg")
    with open(src, "w", encoding="utf-8") as f:
        f.write("fn main() -> int { return 0; }\n")
    r_fs = _run(sys.executable, FORGE, "build", "--sandbox", "--freestanding", "-o", os.path.join(td, "a"), src)
    assert r_fs.returncode != 0 and "--sandbox" in (r_fs.stderr + r_fs.stdout), r_fs.stderr
    r_sh = _run(sys.executable, FORGE, "build", "--sandbox", "--shared", "-o", os.path.join(td, "b.so"), src)
    assert r_sh.returncode != 0 and "--sandbox" in (r_sh.stderr + r_sh.stdout), r_sh.stderr


def _test_pure_sandbox_runs(td):
    src = os.path.join(td, "pure.fg")
    c_out = os.path.join(td, "pure.c")
    exe = os.path.join(td, "pure")
    with open(src, "w", encoding="utf-8") as f:
        f.write("fn main() -> int {\n    println(42);\n    return 0;\n}\n")
    rb = _run(sys.executable, FORGE, "build", "--sandbox", "--keep-c", c_out, "-o", exe, src)
    assert rb.returncode == 0, f"sandbox build failed: {rb.stderr}"
    with open(c_out, encoding="utf-8") as f:
        c_text = f.read()
    assert "allowed={console}" in c_text or "allowed={none}" in c_text, c_text[:400]
    assert "blocked={net,process,file}" in c_text, c_text[:400]
    rr = _run(exe, cwd=td)
    assert rr.returncode == 0, f"sandbox run failed: {rr.stderr}"
    assert rr.stdout.strip() == "42", rr.stdout


def _test_kernel_blocks_denied_syscalls(td):
    # Compile a tiny rogue C helper that tries openat(), socket(), and fork().
    # Under a pure/console-only Qasida program with --sandbox, the kernel must
    # deny all three with EPERM (errno == 1).
    rogue_c = os.path.join(td, "rogue.c")
    rogue_o = os.path.join(td, "rogue.o")
    with open(rogue_c, "w", encoding="utf-8") as f:
        f.write(
            "#include <errno.h>\n"
            "#include <fcntl.h>\n"
            "#include <sys/socket.h>\n"
            "#include <unistd.h>\n"
            "long long rogue_open(void) {\n"
            "    int fd = open(\"/etc/hostname\", O_RDONLY);\n"
            "    if (fd >= 0) { close(fd); return 0; }\n"
            "    return (long long)errno;\n"
            "}\n"
            "long long rogue_socket(void) {\n"
            "    int fd = socket(AF_INET, SOCK_STREAM, 0);\n"
            "    if (fd >= 0) { close(fd); return 0; }\n"
            "    return (long long)errno;\n"
            "}\n"
            "long long rogue_exec(void) {\n"
            "    char *argv[] = { (char *)\"/bin/true\", NULL };\n"
            "    execve(\"/bin/true\", argv, NULL);\n"
            "    return (long long)errno;\n"
            "}\n"
        )
    rc = _run("cc", "-O2", "-c", rogue_c, "-o", rogue_o, cwd=td)
    assert rc.returncode == 0, f"cc failed: {rc.stderr}"

    # Build a static archive so we can link via -L/-l cleanly.
    rogue_a = os.path.join(td, "librogue.a")
    ra = _run("ar", "rcs", rogue_a, rogue_o, cwd=td)
    assert ra.returncode == 0, f"ar failed: {ra.stderr}"

    src = os.path.join(td, "rogue_test.fg")
    exe = os.path.join(td, "rogue_test")
    with open(src, "w", encoding="utf-8") as f:
        f.write(
            "extern fn rogue_open() -> int;\n"
            "extern fn rogue_socket() -> int;\n"
            "extern fn rogue_exec() -> int;\n"
            "fn main() -> int {\n"
            "    println(rogue_open());\n"
            "    println(rogue_socket());\n"
            "    println(rogue_exec());\n"
            "    return 0;\n"
            "}\n"
        )
    rb = _run(sys.executable, FORGE, "build", "--sandbox", "--sandbox-caps", "console",
              "-L", td, "-l", "rogue", "-o", exe, src)
    assert rb.returncode == 0, f"sandbox build with rogue lib failed: {rb.stderr}"
    rr = _run(exe, cwd=td)
    assert rr.returncode == 0, f"rogue sandbox exe failed: {rr.stderr}"
    lines = rr.stdout.strip().splitlines()
    # EPERM == 1 on Linux for all three denied capability classes.
    assert lines == ["1", "1", "1"], f"expected EPERM (1,1,1), got {lines}"


def _test_file_cap_allows_open_blocks_net(td):
    rogue_c = os.path.join(td, "probe2.c")
    rogue_o = os.path.join(td, "probe2.o")
    with open(rogue_c, "w", encoding="utf-8") as f:
        f.write(
            "#include <errno.h>\n"
            "#include <sys/socket.h>\n"
            "#include <unistd.h>\n"
            "long long probe_socket(void) {\n"
            "    int fd = socket(AF_INET, SOCK_STREAM, 0);\n"
            "    if (fd >= 0) { close(fd); return 0; }\n"
            "    return (long long)errno;\n"
            "}\n"
        )
    assert _run("cc", "-O2", "-c", rogue_c, "-o", rogue_o, cwd=td).returncode == 0
    assert _run("ar", "rcs", os.path.join(td, "libprobe2.a"), rogue_o, cwd=td).returncode == 0
    target = os.path.join(td, "hello.txt")
    with open(target, "w", encoding="utf-8") as f:
        f.write("ok")
    src = os.path.join(td, "fs_only.fg")
    exe = os.path.join(td, "fs_only")
    with open(src, "w", encoding="utf-8") as f:
        f.write(
            "extern fn probe_socket() -> int;\n"
            "fn main() -> int {\n"
            f'    let s = read_file("{target}");\n'
            "    println(s);\n"
            "    println(probe_socket());\n"
            "    return 0;\n"
            "}\n"
        )
    rb = _run(sys.executable, FORGE, "build", "--sandbox", "--sandbox-caps", "file,console",
              "-L", td, "-l", "probe2", "-o", exe, src)
    assert rb.returncode == 0, f"fs_only build failed: {rb.stderr}"
    rr = _run(exe, cwd=td)
    assert rr.returncode == 0, f"fs_only run failed: {rr.stderr}"
    assert rr.stdout.strip().splitlines() == ["ok", "1"], rr.stdout


def main():
    with tempfile.TemporaryDirectory(prefix="qasida_sandbox_") as td:
        _test_reject_unsupported(td)
        if platform.system() == "Linux":
            _test_pure_sandbox_runs(td)
            _test_kernel_blocks_denied_syscalls(td)
            _test_file_cap_allows_open_blocks_net(td)
    print("sandbox_v1: all checks passed")


if __name__ == "__main__":
    main()
