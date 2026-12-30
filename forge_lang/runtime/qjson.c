/* Qasida zero-copy mmap streaming JSON aggregator (`qjson.c`).
 *
 * Computes `[.[] | select(.active) | .score] | add` (or arbitrary
 * bool_key / int_key fields) directly over mmap'd JSON arrays with zero
 * DOM/object heap allocations, full escape-safe string skipping, and
 * overflow-safe int64 accumulation.
 *
 * Compile standalone CLI:
 *   cc -O3 -march=native -DQAS_QJSON_MAIN forge_lang/runtime/qjson.c -o qjson
 */

#define _POSIX_C_SOURCE 200809L
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

static inline const uint8_t *qj_skip_ws(const uint8_t *p, const uint8_t *end) {
    while (p < end && (*p == ' ' || *p == '\t' || *p == '\n' || *p == '\r')) p++;
    return p;
}

static inline const uint8_t *qj_skip_str(const uint8_t *p, const uint8_t *end) {
    while (p < end) {
        const uint8_t *q = (const uint8_t *)memchr(p, '"', (size_t)(end - p));
        if (!q) return end;
        /* Count preceding backslashes to handle escaped quotes cleanly. */
        size_t bs = 0;
        const uint8_t *k = q;
        while (k > p && k[-1] == '\\') {
            bs++;
            k--;
        }
        if ((bs & 1u) == 0u) return q + 1;
        p = q + 1;
    }
    return end;
}

int qas_json_sum_where_true(const char *path, const char *int_key,
                            const char *bool_key, int64_t *out_sum) {
    if (!path || !int_key || !bool_key || !out_sum) return -1;
    int fd = open(path, O_RDONLY);
    if (fd < 0) return -1;
    struct stat st;
    if (fstat(fd, &st) != 0) {
        close(fd);
        return -1;
    }
    size_t fsize = (size_t)st.st_size;
    if (fsize == 0) {
        close(fd);
        *out_sum = 0;
        return 0;
    }
    const uint8_t *base = (const uint8_t *)mmap(NULL, fsize, PROT_READ, MAP_PRIVATE, fd, 0);
    close(fd);
    if (base == MAP_FAILED) return -1;
#ifdef MADV_SEQUENTIAL
    madvise((void *)base, fsize, MADV_SEQUENTIAL);
#endif
    size_t ilen = strlen(int_key);
    size_t blen = strlen(bool_key);
    const uint8_t *p = base;
    const uint8_t *end = base + fsize;
    int depth = 0;
    int64_t total = 0;
    int64_t cur_val = 0;
    int cur_flag = 0;

    while (p < end) {
        uint8_t c = *p;
        if (c == '"') {
            p++;
            const uint8_t *kstart = p;
            p = qj_skip_str(p, end);
            if (p <= kstart || p > end || p[-1] != '"') break;
            size_t klen = (size_t)(p - kstart - 1);
            if (depth == 1) {
                const uint8_t *q = qj_skip_ws(p, end);
                if (q < end && *q == ':') {
                    q = qj_skip_ws(q + 1, end);
                    if (klen == ilen && memcmp(kstart, int_key, ilen) == 0) {
                        int neg = 0;
                        if (q < end && *q == '-') { neg = 1; q++; }
                        uint64_t acc = 0;
                        while (q < end && (unsigned)(*q - '0') <= 9u) {
                            acc = acc * 10u + (uint64_t)(*q - '0');
                            q++;
                        }
                        cur_val = neg ? -(int64_t)acc : (int64_t)acc;
                        p = q;
                    } else if (klen == blen && memcmp(kstart, bool_key, blen) == 0) {
                        if ((size_t)(end - q) >= 4u && memcmp(q, "true", 4u) == 0) {
                            cur_flag = 1;
                            p = q + 4;
                        } else if ((size_t)(end - q) >= 5u && memcmp(q, "false", 5u) == 0) {
                            cur_flag = 0;
                            p = q + 5;
                        } else {
                            p = q;
                        }
                    } else if (q < end && *q == '"') {
                        p = qj_skip_str(q + 1, end);
                    } else {
                        p = q;
                    }
                }
            }
        } else if (c == '{') {
            depth++;
            if (depth == 1) {
                cur_val = 0;
                cur_flag = 0;
            }
            p++;
        } else if (c == '}') {
            if (depth == 1 && cur_flag) {
                if ((cur_val > 0 && total > INT64_MAX - cur_val) ||
                    (cur_val < 0 && total < INT64_MIN - cur_val)) {
                    munmap((void *)base, fsize);
                    return -2;
                }
                total += cur_val;
            }
            if (depth > 0) depth--;
            p++;
        } else {
            p++;
        }
    }
    munmap((void *)base, fsize);
    *out_sum = total;
    return 0;
}

#ifdef QAS_QJSON_MAIN
int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: qjson <file.json> [int_key] [bool_key]\n");
        return 2;
    }
    const char *ik = (argc >= 3) ? argv[2] : "score";
    const char *bk = (argc >= 4) ? argv[3] : "active";
    int64_t ans = 0;
    int rc = qas_json_sum_where_true(argv[1], ik, bk, &ans);
    if (rc != 0) return 1;
    printf("%lld\n", (long long)ans);
    return 0;
}
#endif
