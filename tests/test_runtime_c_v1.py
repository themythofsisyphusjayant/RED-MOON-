"""C-level runtime checks (audit items C + I): compiles a small C
program against forge_lang/runtime/native.h under AddressSanitizer
and runs one case per process (forge_fail exits, so cases cannot
share a process).

  C — proxy parsing is bounded (item C):
    proxy_long_port: a 20-digit proxy port must be rejected (-1),
      not overflow the 16-byte port buffer.
    proxy_long_host: a 300-char proxy host must be rejected (-1).
    proxy_ok: a normal proxy parses (host/port/auth filled).
    proxy_auth: credentials produce a non-empty Basic auth token.
    https_long_port / http_long_port: a 20-digit URL port must fail
      with "...: port too long" (the old strcpy(portstr, colon+1)
      had no length check at all), not an ASan stack-buffer-overflow.
  I — weak-table dead-slot reuse (item I):
    weak_reuse: register 5, free all 5, register 5 more — the table
      high-water mark must stay 5 (dead slots reused), not grow to 10.
    weak_no_alias: an old dead id must NOT upgrade after its slot is
      reused (generation check), while the new id upgrades fine.
  A — threaded refcount churn (item A):
    threads_refcount: 8 threads x 20k iterations of inc + weak-upgrade
      + drop on one shared array — the final refcount must be exactly
      1 and the data intact (with non-atomic inc/dec, lost updates
      make the count wrong). Run 3 times; the binary is ASan-built.

Run: python3 tests/test_runtime_c_v1.py
"""
import os
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RT = os.path.join(ROOT, "forge_lang", "runtime")

C_SRC = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#include "native.h"

static int fails = 0;
#define CHECK(cond, ...) do { \
    if (!(cond)) { printf("FAIL: " __VA_ARGS__); printf("\n"); fails++; } \
} while (0)

static ForgeIntArray mkarr(long long v) {
    ForgeIntArray a;
    a.data = (long long *)malloc(sizeof(long long));
    a.data[0] = v; a.len = 1; a.cap = 1;
    a.ref = forge_arr_ref_new();
    return a;
}

static int t_proxy_long_port(void) {
    setenv("https_proxy", "http://user:pass@proxy:12345678901234567890", 1);
    char phost[256], pport[16], pauth[512];
    int r = forge_proxy_for("example.com", phost, pport, pauth);
    CHECK(r == -1, "proxy_long_port: got %d, want -1", r);
    return fails;
}

static int t_proxy_long_host(void) {
    char host[301];
    memset(host, 'h', 300); host[300] = '\0';
    char url[400];
    snprintf(url, sizeof(url), "http://%s:8080", host);
    setenv("https_proxy", url, 1);
    char phost[256], pport[16], pauth[512];
    int r = forge_proxy_for("example.com", phost, pport, pauth);
    CHECK(r == -1, "proxy_long_host: got %d, want -1", r);
    return fails;
}

static int t_proxy_ok(void) {
    setenv("https_proxy", "http://proxy:8080", 1);
    char phost[256], pport[16], pauth[512];
    int r = forge_proxy_for("example.com", phost, pport, pauth);
    CHECK(r == 1, "proxy_ok: got %d, want 1", r);
    CHECK(strcmp(phost, "proxy") == 0, "proxy_ok: phost=%s", phost);
    CHECK(strcmp(pport, "8080") == 0, "proxy_ok: pport=%s", pport);
    CHECK(pauth[0] == '\0', "proxy_ok: pauth should be empty");
    return fails;
}

static int t_proxy_auth(void) {
    setenv("https_proxy", "http://user:pass@proxy:3128", 1);
    char phost[256], pport[16], pauth[512];
    int r = forge_proxy_for("example.com", phost, pport, pauth);
    CHECK(r == 1, "proxy_auth: got %d, want 1", r);
    CHECK(pauth[0] != '\0', "proxy_auth: pauth empty");
    /* "user:pass" base64 is dXNlcjpwYXNz. */
    CHECK(strcmp(pauth, "dXNlcjpwYXNz") == 0, "proxy_auth: pauth=%s", pauth);
    return fails;
}

static int t_https_long_port(void) {
    /* Must forge_fail("https_get: port too long") before any
       network use; under ASan an overflow would abort first. */
    forge_https_get("https://example.invalid:12345678901234567890/");
    CHECK(0, "https_long_port: forge_https_get returned");
    return fails;
}

static int t_http_long_port(void) {
    forge_http_get("http://example.invalid:12345678901234567890/");
    CHECK(0, "http_long_port: forge_http_get returned");
    return fails;
}

static int t_weak_reuse(void) {
    long long ids[5];
    ForgeIntArray arrs[5];
    for (int i = 0; i < 5; i++) { arrs[i] = mkarr(i); ids[i] = forge_weak_register(arrs[i]); }
    CHECK(forge_weak_len == 5, "weak_reuse: len after 5 registers = %lld, want 5", forge_weak_len);
    for (int i = 0; i < 5; i++) forge_int_array_free(arrs[i]);
    for (int i = 0; i < 5; i++) { ForgeIntArray b = mkarr(100 + i); (void)forge_weak_register(b); }
    CHECK(forge_weak_len == 5, "weak_reuse: len after re-register = %lld, want 5 (dead slots reused)", forge_weak_len);
    return fails;
}

static int t_weak_no_alias(void) {
    ForgeIntArray a = mkarr(7);
    long long old_id = forge_weak_register(a);
    forge_int_array_free(a);  /* entry dead */
    ForgeIntArray b = mkarr(8);
    long long new_id = forge_weak_register(b);  /* reuses slot 0 */
    ForgeIntArray out;
    CHECK(forge_weak_get(old_id, &out) == 0,
          "weak_no_alias: dead id upgraded after slot reuse");
    CHECK(forge_weak_get(new_id, &out) == 1,
          "weak_no_alias: new id did not upgrade");
    CHECK(out.data[0] == 8, "weak_no_alias: upgraded value %lld, want 8", out.data[0]);
    return fails;
}

static ForgeIntArray g_arr;
static long long g_wid;

static void *churn(void *arg) {
    (void)arg;
    for (int i = 0; i < 20000; i++) {
        /* Clone the shared array (inc), upgrade the weak ref
           (inc under the weak mutex), drop both (dec). Net zero
           per iteration; with non-atomic inc/dec, lost updates
           make the final count wrong. */
        ForgeIntArray c = g_arr;
        forge_arr_inc(c.ref);
        ForgeIntArray out;
        if (forge_weak_get(g_wid, &out)) forge_int_array_free(out);
        forge_int_array_free(c);
    }
    return NULL;
}

static int t_threads_refcount(void) {
    g_arr = mkarr(42);
    g_wid = forge_weak_register(g_arr);
    pthread_t th[8];
    for (int i = 0; i < 8; i++) pthread_create(&th[i], NULL, churn, NULL);
    for (int i = 0; i < 8; i++) pthread_join(th[i], NULL);
    CHECK(*g_arr.ref == 1, "threads: final refcount %lld, want 1", *g_arr.ref);
    CHECK(g_arr.data[0] == 42, "threads: data corrupted");
    ForgeIntArray out;
    CHECK(forge_weak_get(g_wid, &out) == 1, "threads: weak id dead after churn");
    forge_int_array_free(out);
    forge_int_array_free(g_arr);
    return fails;
}

int main(int argc, char **argv) {
    if (argc < 2) { printf("usage: case\n"); return 2; }
    if (!strcmp(argv[1], "proxy_long_port")) return t_proxy_long_port();
    if (!strcmp(argv[1], "proxy_long_host")) return t_proxy_long_host();
    if (!strcmp(argv[1], "proxy_ok")) return t_proxy_ok();
    if (!strcmp(argv[1], "proxy_auth")) return t_proxy_auth();
    if (!strcmp(argv[1], "https_long_port")) return t_https_long_port();
    if (!strcmp(argv[1], "http_long_port")) return t_http_long_port();
    if (!strcmp(argv[1], "weak_reuse")) return t_weak_reuse();
    if (!strcmp(argv[1], "weak_no_alias")) return t_weak_no_alias();
    if (!strcmp(argv[1], "threads_refcount")) return t_threads_refcount();
    printf("unknown case %s\n", argv[1]);
    return 2;
}
"""

# (case, want_rc, want_stderr_substr_or_None, forbid_stderr_substr)
CASES = [
    ("proxy_long_port", 0, None, "AddressSanitizer"),
    ("proxy_long_host", 0, None, "AddressSanitizer"),
    ("proxy_ok", 0, None, "AddressSanitizer"),
    ("proxy_auth", 0, None, "AddressSanitizer"),
    ("https_long_port", 1, "port too long", "AddressSanitizer"),
    ("http_long_port", 1, "port too long", "AddressSanitizer"),
    ("weak_reuse", 0, None, "AddressSanitizer"),
    ("weak_no_alias", 0, None, "AddressSanitizer"),
    ("threads_refcount", 0, None, "AddressSanitizer"),
]


def main():
    with tempfile.TemporaryDirectory() as td:
        c_path = os.path.join(td, "t.c")
        exe = os.path.join(td, "t")
        with open(c_path, "w", encoding="utf-8") as f:
            f.write(C_SRC)
        cc = subprocess.run(
            ["cc", "-fsanitize=address", "-g", "-O1", "-std=gnu11",
             "-pthread", "-Wno-unused-function", "-I", RT,
             "-o", exe, c_path, "-lm", "-lssl", "-lcrypto"],
            capture_output=True, text=True, check=False)
        if cc.returncode != 0:
            print(f"FAIL: C test did not compile:\n{cc.stderr}")
            return 1
        failures = []
        for name, want_rc, want_err, forbid_err in CASES:
            # The churn case is probabilistic: run it 3 times.
            reps = 3 if name == "threads_refcount" else 1
            for rep in range(reps):
                env = dict(os.environ)
                env.pop("https_proxy", None)
                env.pop("HTTPS_PROXY", None)
                env.pop("no_proxy", None)
                env.pop("NO_PROXY", None)
                r = subprocess.run([exe, name], capture_output=True, text=True,
                                   env=env, timeout=120, check=False)
                ok = r.returncode == want_rc
                if want_err is not None and want_err not in r.stderr:
                    ok = False
                if forbid_err is not None and forbid_err in (r.stderr + r.stdout):
                    ok = False
                label = f"{name}#{rep + 1}" if reps > 1 else name
                print(f"  {'PASS' if ok else 'FAIL'} {label} "
                      f"(rc={r.returncode}, want {want_rc})")
                if not ok:
                    failures.append(label)
                    print(f"    stdout={r.stdout!r} stderr={r.stderr!r}")
        if failures:
            print(f"FAIL: {failures}")
            return 1
    print("PASS: runtime C checks (proxy bounds + weak reuse, ASan-clean)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
