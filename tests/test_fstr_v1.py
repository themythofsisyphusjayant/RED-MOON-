#!/usr/bin/env python3
"""Tests & micro-benchmark for Qasida's 24-byte SSO NUL-safe string runtime (`fstr.h`).

Verifies under -Wall -Wextra -Wpedantic -fsanitize=address,undefined:
  - sizeof(QasFStr) == 24
  - Zero heap allocations for strings <= 22 bytes (inline SSO)
  - Embedded NUL preservation: len("ab\\0cd") == 5, memcmp equality
  - Zero-copy borrowed mmap-style slices (O(1), 0 heap allocs)
  - Out-of-bounds slice rejection
  - Self-append aliasing safety (s += s) and 1M-byte amortized O(1) append
"""

import os
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INC = os.path.join(ROOT, "forge_lang", "runtime")

DRIVER = r"""
#define _POSIX_C_SOURCE 199309L
#include "fstr.h"
#include <assert.h>
#include <stdio.h>
#include <time.h>

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1e3 + (double)ts.tv_nsec * 1e-6;
}

int main(void) {
    assert(sizeof(QasFStr) == 24);
    qas_fstr_heap_allocs = 0;

    /* 1. Embedded NUL safety inside inline SSO (0 heap allocs!). */
    QasFStr nul = qas_fstr_from_bytes("ab\0cd", 5);
    assert(qas_fstr_len(nul) == 5);
    assert(qas_fstr_tag(nul) == QAS_FSTR_TAG_SSO);
    assert(qas_fstr_heap_allocs == 0);
    QasFStr nul2 = qas_fstr_from_bytes("ab\0ce", 5);
    assert(!qas_fstr_eq(&nul, &nul2));
    assert(qas_fstr_eq(&nul, &nul));

    /* 2. Exact SSO boundary (22 bytes inline, 23 bytes heap). */
    QasFStr s22 = qas_fstr_from_bytes("0123456789012345678901", 22);
    assert(qas_fstr_tag(s22) == QAS_FSTR_TAG_SSO);
    assert(qas_fstr_heap_allocs == 0);
    QasFStr s23 = qas_fstr_from_bytes("01234567890123456789012", 23);
    assert(qas_fstr_tag(s23) == QAS_FSTR_TAG_HEAP);
    assert(qas_fstr_heap_allocs == 1);

    /* 3. Zero-copy borrowed slice (0 extra heap allocs) + OOB rejection. */
    uint64_t before = qas_fstr_heap_allocs;
    QasFStr big = qas_fstr_borrow("abcdefghijklmnopqrstuvwxyz0123456789", 36);
    QasFStr sub;
    assert(qas_fstr_slice(&big, 2, 30, &sub) == 0);
    assert(qas_fstr_len(sub) == 28);
    assert(qas_fstr_tag(sub) == QAS_FSTR_TAG_BORROW);
    assert(qas_fstr_data(&sub) == qas_fstr_data(&big) + 2);
    assert(qas_fstr_heap_allocs == before);
    assert(qas_fstr_slice(&big, 10, 5, &sub) == -1);
    assert(qas_fstr_slice(&big, 0, 99, &sub) == -1);
    /* Short slice fits in SSO cleanly. */
    assert(qas_fstr_slice(&big, 0, 5, &sub) == 0);
    assert(qas_fstr_tag(sub) == QAS_FSTR_TAG_SSO);
    assert(qas_fstr_heap_allocs == before);

    /* 4. Self-append aliasing safety across SSO -> heap promotion. */
    QasFStr sa = qas_fstr_from_bytes("hi\0!", 4);
    qas_fstr_push_bytes(&sa, qas_fstr_data(&sa), qas_fstr_len(sa)); /* 8 */
    qas_fstr_push_bytes(&sa, qas_fstr_data(&sa), qas_fstr_len(sa)); /* 16 */
    qas_fstr_push_bytes(&sa, qas_fstr_data(&sa), qas_fstr_len(sa)); /* 32 -> heap */
    assert(qas_fstr_len(sa) == 32);
    assert(qas_fstr_tag(sa) == QAS_FSTR_TAG_HEAP);
    assert(memcmp(qas_fstr_data(&sa), "hi\0!hi\0!hi\0!hi\0!", 16) == 0);
    qas_fstr_free(&sa);
    qas_fstr_free(&s23);

    /* 5. 1M-byte amortized O(1) append throughput check. */
    double t0 = now_ms();
    QasFStr buf = qas_fstr_empty();
    for (int i = 0; i < 125000; i++) {
        qas_fstr_push_bytes(&buf, "abcdefgh", 8);
    }
    double dt = now_ms() - t0;
    assert(qas_fstr_len(buf) == 1000000);
    qas_fstr_free(&buf);

    /* 6. 1M short SSO strings: 0 heap allocations! */
    uint64_t a0 = qas_fstr_heap_allocs;
    volatile size_t sink = 0;
    double t1 = now_ms();
    for (int i = 0; i < 1000000; i++) {
        QasFStr x = qas_fstr_from_bytes("hello world!", 12);
        sink += qas_fstr_len(x);
    }
    double dt_sso = now_ms() - t1;
    assert(qas_fstr_heap_allocs == a0);
    assert(sink == 12000000);
    printf("fstr_v1: PASS (sizeof=24, 1MB_append=%.2fms, 1M_sso=%.2fms, 0_sso_allocs)\n", dt, dt_sso);
    return 0;
}
"""


def main():
    with tempfile.TemporaryDirectory(prefix="qasida_fstr_") as td:
        src = os.path.join(td, "driver.c")
        bin_asan = os.path.join(td, "driver_asan")
        bin_opt = os.path.join(td, "driver_opt")
        with open(src, "w", encoding="utf-8") as f:
            f.write(DRIVER)
        subprocess.run(
            ["cc", "-std=c11", "-O1", "-Wall", "-Wextra", "-Wpedantic",
             "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
             f"-I{INC}", src, "-o", bin_asan],
            check=True,
        )
        ra = subprocess.run([bin_asan], capture_output=True, text=True, check=True)
        assert "fstr_v1: PASS" in ra.stdout, ra.stdout + ra.stderr
        subprocess.run(
            ["cc", "-std=c11", "-O3", "-Wall", "-Wextra", "-Wpedantic",
             f"-I{INC}", src, "-o", bin_opt],
            check=True,
        )
        ro = subprocess.run([bin_opt], capture_output=True, text=True, check=True)
        print(ro.stdout.strip())


if __name__ == "__main__":
    main()
