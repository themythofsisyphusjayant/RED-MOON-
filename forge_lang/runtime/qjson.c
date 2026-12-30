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

#include "fstr.h"

typedef struct {
    int64_t id;
    QasFStr name;
    int64_t score;
    int active;
} QasJsonRow;

static inline const uint8_t *qj_parse_i64(const uint8_t *q, const uint8_t *end, int64_t *out) {
    int neg = 0;
    if (q < end && *q == '-') { neg = 1; q++; }
    uint64_t acc = 0;
    while (q < end && (unsigned)(*q - '0') <= 9u) {
        acc = acc * 10u + (uint64_t)(*q - '0');
        q++;
    }
    *out = neg ? -(int64_t)acc : (int64_t)acc;
    return q;
}

void qas_json_free_rows(QasJsonRow *rows, size_t count) {
    if (!rows) return;
    for (size_t i = 0; i < count; i++) {
        qas_fstr_free(&rows[i].name);
    }
    free(rows);
}

/* Materializes a typed array of {id, name (24B SSO QasFStr), score, active}. */
int qas_json_decode_rows(const char *path, QasJsonRow **out_rows, size_t *out_count) {
    if (!path || !out_rows || !out_count) return -1;
    *out_rows = NULL;
    *out_count = 0;
    int fd = open(path, O_RDONLY);
    if (fd < 0) return -1;
    struct stat st;
    if (fstat(fd, &st) != 0) { close(fd); return -1; }
    size_t fsize = (size_t)st.st_size;
    if (fsize == 0) { close(fd); return 0; }
    const uint8_t *base = (const uint8_t *)mmap(NULL, fsize, PROT_READ, MAP_PRIVATE, fd, 0);
    close(fd);
    if (base == MAP_FAILED) return -1;
#ifdef MADV_SEQUENTIAL
    madvise((void *)base, fsize, MADV_SEQUENTIAL);
#endif
    size_t cap = 64;
    size_t len = 0;
    QasJsonRow *rows = (QasJsonRow *)malloc(cap * sizeof(QasJsonRow));
    if (!rows) { munmap((void *)base, fsize); return -1; }

    const uint8_t *p = base;
    const uint8_t *end = base + fsize;
    int depth = 0;
    QasJsonRow cur;
    cur.id = 0; cur.name = qas_fstr_empty(); cur.score = 0; cur.active = 0;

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
                    if (klen == 2u && kstart[0] == 'i' && kstart[1] == 'd') {
                        p = qj_parse_i64(q, end, &cur.id);
                    } else if (klen == 5u && memcmp(kstart, "score", 5u) == 0) {
                        p = qj_parse_i64(q, end, &cur.score);
                    } else if (klen == 4u && memcmp(kstart, "name", 4u) == 0 && q < end && *q == '"') {
                        const uint8_t *vstart = q + 1;
                        const uint8_t *vend = qj_skip_str(vstart, end);
                        size_t vlen = (vend > vstart && vend[-1] == '"') ? (size_t)(vend - vstart - 1) : 0u;
                        qas_fstr_free(&cur.name);
                        cur.name = qas_fstr_from_bytes((const char *)vstart, vlen);
                        p = vend;
                    } else if (klen == 6u && memcmp(kstart, "active", 6u) == 0) {
                        if ((size_t)(end - q) >= 4u && memcmp(q, "true", 4u) == 0) {
                            cur.active = 1; p = q + 4;
                        } else if ((size_t)(end - q) >= 5u && memcmp(q, "false", 5u) == 0) {
                            cur.active = 0; p = q + 5;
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
                cur.id = 0; cur.name = qas_fstr_empty(); cur.score = 0; cur.active = 0;
            }
            p++;
        } else if (c == '}') {
            if (depth == 1) {
                if (len == cap) {
                    size_t ncap = cap * 2u;
                    QasJsonRow *nr = (QasJsonRow *)realloc(rows, ncap * sizeof(QasJsonRow));
                    if (!nr) {
                        qas_fstr_free(&cur.name);
                        qas_json_free_rows(rows, len);
                        munmap((void *)base, fsize);
                        return -1;
                    }
                    rows = nr;
                    cap = ncap;
                }
                rows[len++] = cur;
                cur.name = qas_fstr_empty();
            }
            if (depth > 0) depth--;
            p++;
        } else {
            p++;
        }
    }
    qas_fstr_free(&cur.name);
    munmap((void *)base, fsize);
    *out_rows = rows;
    *out_count = len;
    return 0;
}

#ifdef QAS_QJSON_MAIN
int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: qjson [--decode] <file.json> [int_key] [bool_key]\n");
        return 2;
    }
    if (strcmp(argv[1], "--decode") == 0) {
        if (argc < 3) return 2;
        QasJsonRow *rows = NULL;
        size_t count = 0;
        if (qas_json_decode_rows(argv[2], &rows, &count) != 0) return 1;
        int64_t ans = 0;
        for (size_t i = 0; i < count; i++) {
            if (rows[i].active) ans += rows[i].score;
        }
        qas_json_free_rows(rows, count);
        printf("%lld\n", (long long)ans);
        return 0;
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
