/* Qasida Phase 1 Fat-String Runtime (`forge_lang/runtime/fstr.h`).
 *
 * 24-byte NUL-safe, length-prefixed string with 22-byte inline SSO
 * (matching modern systems layouts like Blood's 24-byte `str`), zero-copy
 * borrowed slices (for mmap'd safetensors/GGUF/logs), O(1) length, and
 * amortized O(1) growth — zero heap allocations for strings <= 22 bytes.
 *
 * Layout (little-endian 64-bit, sizeof(QasFStr) == 24):
 *   tag == 0x00 (inline SSO):  bytes[0..21] data (up to 22 bytes), bytes[22] len, bytes[23] = 0x00
 *   tag == 0x40 (borrowed):    ptr, len, cap_tag = (0 | (0x40ULL << 56))
 *   tag == 0x80 (owned heap):  ptr, len, cap_tag = (cap | (0x80ULL << 56))
 */

#ifndef QAS_FSTR_H
#define QAS_FSTR_H

#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define QAS_FSTR_SSO_CAP 22u
#define QAS_FSTR_TAG_SSO 0x00u
#define QAS_FSTR_TAG_BORROW 0x40u
#define QAS_FSTR_TAG_HEAP 0x80u
#define QAS_FSTR_CAP_MASK ((1ULL << 56) - 1ULL)

typedef union {
    struct {
        uint8_t data[22];
        uint8_t len;
        uint8_t tag;
    } sso;
    struct {
        const char *ptr;
        uint64_t len;
        uint64_t cap_tag;
    } heap;
} QasFStr;

_Static_assert(sizeof(QasFStr) == 24, "QasFStr must be exactly 24 bytes");

/* Global allocation counter for leak/SSO verification tests. */
static uint64_t qas_fstr_heap_allocs = 0;

static inline uint8_t qas_fstr_tag(QasFStr s) {
    return s.sso.tag;
}

static inline size_t qas_fstr_len(QasFStr s) {
    return (qas_fstr_tag(s) == QAS_FSTR_TAG_SSO) ? (size_t)s.sso.len : (size_t)s.heap.len;
}

static inline const char *qas_fstr_data(const QasFStr *s) {
    return (s->sso.tag == QAS_FSTR_TAG_SSO) ? (const char *)s->sso.data : s->heap.ptr;
}

static inline QasFStr qas_fstr_empty(void) {
    QasFStr s;
    memset(&s, 0, sizeof(s));
    return s;
}

static inline QasFStr qas_fstr_from_bytes(const char *data, size_t len) {
    QasFStr s = qas_fstr_empty();
    if (len <= QAS_FSTR_SSO_CAP) {
        if (len > 0) memcpy(s.sso.data, data, len);
        s.sso.len = (uint8_t)len;
        s.sso.tag = QAS_FSTR_TAG_SSO;
        return s;
    }
    size_t cap = len + 1u;
    if (cap > (size_t)QAS_FSTR_CAP_MASK) abort();
    char *buf = (char *)malloc(cap);
    if (!buf) abort();
    memcpy(buf, data, len);
    buf[len] = '\0';
    qas_fstr_heap_allocs++;
    s.heap.ptr = buf;
    s.heap.len = (uint64_t)len;
    s.heap.cap_tag = ((uint64_t)cap & QAS_FSTR_CAP_MASK) | ((uint64_t)QAS_FSTR_TAG_HEAP << 56);
    return s;
}

static inline QasFStr qas_fstr_from_cstr(const char *cstr) {
    return cstr ? qas_fstr_from_bytes(cstr, strlen(cstr)) : qas_fstr_empty();
}

static inline QasFStr qas_fstr_borrow(const char *data, size_t len) {
    if (len <= QAS_FSTR_SSO_CAP) return qas_fstr_from_bytes(data, len);
    QasFStr s = qas_fstr_empty();
    s.heap.ptr = data;
    s.heap.len = (uint64_t)len;
    s.heap.cap_tag = (uint64_t)QAS_FSTR_TAG_BORROW << 56;
    return s;
}

static inline void qas_fstr_free(QasFStr *s) {
    if (s && s->sso.tag == QAS_FSTR_TAG_HEAP && s->heap.ptr) {
        free((void *)s->heap.ptr);
    }
    if (s) *s = qas_fstr_empty();
}

/* Zero-copy slice view (copies into inline SSO when <= 22 bytes; zero heap alloc). */
static inline int qas_fstr_slice(const QasFStr *s, size_t lo, size_t hi, QasFStr *out) {
    size_t n = qas_fstr_len(*s);
    if (lo > hi || hi > n) return -1;
    size_t slen = hi - lo;
    const char *p = qas_fstr_data(s) + lo;
    if (slen <= QAS_FSTR_SSO_CAP) {
        *out = qas_fstr_from_bytes(p, slen);
        return 0;
    }
    *out = qas_fstr_borrow(p, slen);
    return 0;
}

static inline int qas_fstr_eq(const QasFStr *a, const QasFStr *b) {
    size_t na = qas_fstr_len(*a);
    size_t nb = qas_fstr_len(*b);
    if (na != nb) return 0;
    if (na == 0) return 1;
    return memcmp(qas_fstr_data(a), qas_fstr_data(b), na) == 0;
}

/* Amortized O(1) append, safe for self-append and embedded NUL bytes. */
static inline void qas_fstr_push_bytes(QasFStr *dst, const char *src, size_t add_len) {
    if (add_len == 0) return;
    size_t cur_len = qas_fstr_len(*dst);
    size_t new_len = cur_len + add_len;
    if (new_len < cur_len || new_len + 1u > (size_t)QAS_FSTR_CAP_MASK) abort();

    const char *old_data = qas_fstr_data(dst);
    int src_aliases = (src >= old_data && src < old_data + cur_len);
    size_t src_off = src_aliases ? (size_t)(src - old_data) : 0u;

    if (dst->sso.tag == QAS_FSTR_TAG_SSO && new_len <= QAS_FSTR_SSO_CAP) {
        if (src_aliases) {
            memmove(dst->sso.data + cur_len, dst->sso.data + src_off, add_len);
        } else {
            memcpy(dst->sso.data + cur_len, src, add_len);
        }
        dst->sso.len = (uint8_t)new_len;
        return;
    }

    if (dst->sso.tag == QAS_FSTR_TAG_HEAP) {
        size_t cap = (size_t)(dst->heap.cap_tag & QAS_FSTR_CAP_MASK);
        if (new_len + 1u <= cap) {
            char *buf = (char *)dst->heap.ptr;
            if (src_aliases) {
                memmove(buf + cur_len, buf + src_off, add_len);
            } else {
                memcpy(buf + cur_len, src, add_len);
            }
            buf[new_len] = '\0';
            dst->heap.len = (uint64_t)new_len;
            return;
        }
        size_t new_cap = cap * 2u;
        if (new_cap < new_len + 1u) new_cap = new_len + 1u;
        char *buf = (char *)realloc((void *)dst->heap.ptr, new_cap);
        if (!buf) abort();
        if (src_aliases) {
            memcpy(buf + cur_len, buf + src_off, add_len);
        } else {
            memcpy(buf + cur_len, src, add_len);
        }
        buf[new_len] = '\0';
        dst->heap.ptr = buf;
        dst->heap.len = (uint64_t)new_len;
        dst->heap.cap_tag = ((uint64_t)new_cap & QAS_FSTR_CAP_MASK) | ((uint64_t)QAS_FSTR_TAG_HEAP << 56);
        return;
    }

    /* Promote from SSO or borrowed slice to owned heap buffer. */
    size_t new_cap = new_len + 1u;
    if (new_cap < 64u) new_cap = 64u;
    char *buf = (char *)malloc(new_cap);
    if (!buf) abort();
    if (cur_len > 0) memcpy(buf, old_data, cur_len);
    if (src_aliases) {
        memcpy(buf + cur_len, buf + src_off, add_len);
    } else {
        memcpy(buf + cur_len, src, add_len);
    }
    buf[new_len] = '\0';
    qas_fstr_heap_allocs++;
    dst->heap.ptr = buf;
    dst->heap.len = (uint64_t)new_len;
    dst->heap.cap_tag = ((uint64_t)new_cap & QAS_FSTR_CAP_MASK) | ((uint64_t)QAS_FSTR_TAG_HEAP << 56);
}

#endif /* QAS_FSTR_H */
