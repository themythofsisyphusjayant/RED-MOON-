"""Linux OS capability sandbox codegen (`--sandbox`).

Translates a Qasida program's effective capabilities into a kernel-enforced
sandbox installed at the start of `main()` before any user code runs:

  1. `prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)`
  2. Best-effort Linux Landlock filesystem restriction when `file` is denied
     and the running kernel reports Landlock ABI >= 1.
  3. Mandatory Linux seccomp-BPF syscall filter blocking denied capability
     groups with `EPERM`:
       - `net`     -> socket/connect/bind/listen/accept/sendto/recvfrom/socketpair
       - `process` -> execve/execveat/fork/vfork
       - `file`    -> open/openat/openat2/creat/unlink*/rename*/mkdir*/rmdir/
                      symlink*/chmod*/chown*/truncate
     If seccomp installation fails on Linux, the process fails closed (exit 126).
     On non-Linux targets, `--sandbox` fails closed at startup (exit 126) rather
     than silently running unsandboxed.
"""

from .checker import Checker, make_target
from .compiler import load_program
from .errors import ForgeError

_MAIN_HOOK = "for (long long __forge_arg_i = 0;"

_CAP_SYSCALLS = {
    "net": (
        "SYS_socket", "SYS_connect", "SYS_bind", "SYS_listen",
        "SYS_accept", "SYS_accept4", "SYS_sendto", "SYS_recvfrom",
        "SYS_socketpair",
    ),
    "process": (
        "SYS_execve", "SYS_execveat", "SYS_fork", "SYS_vfork",
    ),
    "file": (
        "SYS_open", "SYS_openat", "SYS_openat2", "SYS_creat",
        "SYS_unlink", "SYS_unlinkat", "SYS_rename", "SYS_renameat",
        "SYS_renameat2", "SYS_mkdir", "SYS_mkdirat", "SYS_rmdir",
        "SYS_symlink", "SYS_symlinkat", "SYS_chmod", "SYS_fchmod",
        "SYS_chown", "SYS_fchown", "SYS_truncate",
    ),
}


_KNOWN_CAPS = frozenset({"clock", "console", "file", "machine", "net", "process"})


def parse_sandbox_caps(spec):
    """Parse a comma-separated `--sandbox-caps` string into a frozenset."""
    raw = (spec or "").strip()
    if not raw or raw == "none":
        return frozenset()
    caps = set()
    for part in raw.split(","):
        name = part.strip()
        if not name:
            continue
        if name not in _KNOWN_CAPS:
            raise ForgeError(
                f"unknown capability '{name}' in --sandbox-caps "
                f"(expected: {', '.join(sorted(_KNOWN_CAPS))}, or none)")
        caps.add(name)
    return frozenset(caps)


def effective_sandbox_caps(path, mode="safe"):
    """Compute the allowed capability set for `path` under `--sandbox`.

    If `main` has an explicit capability ceiling (function or file-level),
    that ceiling governs strictly. Otherwise, the union of inferred
    capabilities across checked functions is used so implicit legitimate
    operations work while unused capability classes are kernel-blocked.
    """
    program = load_program(path)
    checker = Checker(program, target=make_target("native", mode=mode))
    checker.check(require_main=True)
    main_fn = next((fn for fn in program.funcs if fn.name == "main"), None)
    if main_fn is not None:
        declared = getattr(main_fn, "capabilities", None)
        if declared is not None and declared != "partial":
            return frozenset(declared)
        file_caps = getattr(main_fn, "file_capabilities", None)
        if file_caps is not None:
            return frozenset(file_caps)
    allowed = set()
    for caps in checker.capability_sets.values():
        allowed.update(caps)
    return frozenset(allowed)


def _bpf_deny_lines(denied_caps):
    lines = []
    for cap in denied_caps:
        for sc in _CAP_SYSCALLS[cap]:
            lines.append(f"#ifdef {sc}")
            lines.append(
                f"        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, {sc}, 0, 1),"
            )
            lines.append(
                "        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | (EPERM & SECCOMP_RET_DATA)),"
            )
            lines.append("#endif")
    return lines


def _sandbox_helper_c(allowed_caps):
    denied = tuple(cap for cap in ("net", "process", "file") if cap not in allowed_caps)
    allowed_str = ",".join(sorted(allowed_caps)) or "none"
    denied_str = ",".join(denied) or "none"
    deny_block = "\n".join(_bpf_deny_lines(denied))
    landlock_block = ""
    if "file" not in allowed_caps:
        landlock_block = (
            "#if defined(SYS_landlock_create_ruleset) && defined(SYS_landlock_restrict_self) "
            "&& defined(__has_include)\n"
            "#if __has_include(<linux/landlock.h>)\n"
            "    {\n"
            "        long __ll_abi = syscall(SYS_landlock_create_ruleset, NULL, 0, 1U);\n"
            "        if (__ll_abi >= 1) {\n"
            "            struct landlock_ruleset_attr __ll_attr = {0};\n"
            "            __ll_attr.handled_access_fs =\n"
            "                LANDLOCK_ACCESS_FS_EXECUTE | LANDLOCK_ACCESS_FS_WRITE_FILE |\n"
            "                LANDLOCK_ACCESS_FS_READ_FILE | LANDLOCK_ACCESS_FS_READ_DIR |\n"
            "                LANDLOCK_ACCESS_FS_REMOVE_DIR | LANDLOCK_ACCESS_FS_REMOVE_FILE |\n"
            "                LANDLOCK_ACCESS_FS_MAKE_CHAR | LANDLOCK_ACCESS_FS_MAKE_DIR |\n"
            "                LANDLOCK_ACCESS_FS_MAKE_REG | LANDLOCK_ACCESS_FS_MAKE_SOCK |\n"
            "                LANDLOCK_ACCESS_FS_MAKE_FIFO | LANDLOCK_ACCESS_FS_MAKE_BLOCK |\n"
            "                LANDLOCK_ACCESS_FS_MAKE_SYM;\n"
            "            int __ll_fd = (int)syscall(SYS_landlock_create_ruleset, &__ll_attr, sizeof(__ll_attr), 0);\n"
            "            if (__ll_fd >= 0) {\n"
            "                (void)syscall(SYS_landlock_restrict_self, __ll_fd, 0);\n"
            "                close(__ll_fd);\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "#endif\n"
            "#endif\n"
        )
    header = (
        f"/* qasida --sandbox: allowed={{{allowed_str}}} blocked={{{denied_str}}} */\n"
        "#if defined(__linux__)\n"
        "#include <errno.h>\n"
        "#include <stddef.h>\n"
        "#include <sys/prctl.h>\n"
        "#include <sys/syscall.h>\n"
        "#include <unistd.h>\n"
        "#include <linux/filter.h>\n"
        "#include <linux/seccomp.h>\n"
        "#if defined(__has_include) && __has_include(<linux/landlock.h>)\n"
        "#include <linux/landlock.h>\n"
        "#endif\n"
        "static void __forge_install_sandbox(void) {\n"
        "    if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0) {\n"
        "        fprintf(stderr, \"qasida sandbox: PR_SET_NO_NEW_PRIVS failed: %s\\n\", strerror(errno));\n"
        "        exit(126);\n"
        "    }\n"
        f"{landlock_block}"
    )
    if denied:
        body = (
            "    struct sock_filter __filter[] = {\n"
            "        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, (offsetof(struct seccomp_data, nr))),\n"
            f"{deny_block}\n"
            "        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),\n"
            "    };\n"
            "    struct sock_fprog __prog = {\n"
            "        (unsigned short)(sizeof(__filter) / sizeof(__filter[0])),\n"
            "        __filter,\n"
            "    };\n"
            "    if (prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &__prog) != 0) {\n"
            "        fprintf(stderr, \"qasida sandbox: seccomp install failed: %s\\n\", strerror(errno));\n"
            "        exit(126);\n"
            "    }\n"
        )
    else:
        body = "    /* all tracked OS capability classes permitted */\n"
    footer = (
        "}\n"
        "#else\n"
        "static void __forge_install_sandbox(void) {\n"
        "    fprintf(stderr, \"qasida sandbox: OS capability sandbox requires Linux in v1\\n\");\n"
        "    exit(126);\n"
        "}\n"
        "#endif\n"
    )
    return header + body + footer


def apply_sandbox_shim(c_source, allowed_caps):
    """Inject `__forge_install_sandbox()` into emitted native C source."""
    main_sig = "int main(int __forge_argc, char **__forge_argv) {"
    main_idx = c_source.find(main_sig)
    if main_idx < 0:
        raise ForgeError("--sandbox requires a native program with fn main()")
    hook_idx = c_source.find(_MAIN_HOOK, main_idx)
    if hook_idx < 0:
        raise ForgeError("--sandbox could not locate main() startup hook")
    semi_idx = c_source.find(";", hook_idx)
    # Find the end of the `forge_copy_str(...);` statement in the argv loop.
    call_end = c_source.find("forge_copy_str(__forge_argv[__forge_arg_i + 1]);", hook_idx)
    if call_end < 0:
        raise ForgeError("--sandbox could not locate argv init end in main()")
    insert_at = call_end + len("forge_copy_str(__forge_argv[__forge_arg_i + 1]);")
    _ = semi_idx
    helper = _sandbox_helper_c(allowed_caps)
    return (
        c_source[:main_idx]
        + helper
        + c_source[main_idx:insert_at]
        + "\n    __forge_install_sandbox();"
        + c_source[insert_at:]
    )
