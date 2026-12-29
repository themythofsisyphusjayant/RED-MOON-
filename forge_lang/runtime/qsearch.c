/* Qasida zero-copy mmap parallel literal line searcher (`qsearch.c`).
 *
 * Uses mmap(PROT_READ, MAP_PRIVATE) + 4-thread line-aligned partitioning +
 * AVX2/SSE2 first-byte/last-byte vectorized scanning (via memchr + memcmp)
 * to count matching lines in large logs with zero line allocations.
 */

#define _GNU_SOURCE
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#if defined(__AVX2__)
#include <immintrin.h>
#endif

typedef struct {
    const uint8_t *base;
    size_t lo;
    size_t hi;
    const uint8_t *pat;
    size_t plen;
    uint64_t matches;
} QsTask;

static inline const uint8_t *qs_find_bytes(const uint8_t *p, const uint8_t *end,
                                           const uint8_t *pat, size_t plen) {
    if (plen == 0) return p;
    if (plen == 1) return (const uint8_t *)memchr(p, pat[0], (size_t)(end - p));
    uint8_t first = pat[0];
    uint8_t last = pat[plen - 1];
#if defined(__AVX2__)
    const __m256i vfirst = _mm256_set1_epi8((char)first);
    const __m256i vlast = _mm256_set1_epi8((char)last);
    while ((size_t)(end - p) >= 32u + plen - 1u) {
        __m256i bf = _mm256_loadu_si256((const __m256i *)p);
        __m256i bl = _mm256_loadu_si256((const __m256i *)(p + plen - 1u));
        uint32_t mask = (uint32_t)_mm256_movemask_epi8(
            _mm256_and_si256(_mm256_cmpeq_epi8(bf, vfirst), _mm256_cmpeq_epi8(bl, vlast))
        );
        while (mask) {
            int bit = __builtin_ctz(mask);
            const uint8_t *cand = p + bit;
            if (plen <= 2u || memcmp(cand + 1u, pat + 1u, plen - 2u) == 0) {
                return cand;
            }
            mask &= mask - 1u;
        }
        p += 32u;
    }
#endif
    while ((size_t)(end - p) >= plen) {
        size_t avail = (size_t)(end - p) - plen + 1u;
        const uint8_t *hit = (const uint8_t *)memchr(p, first, avail);
        if (!hit) return NULL;
        if (hit[plen - 1u] == last && (plen <= 2u || memcmp(hit + 1u, pat + 1u, plen - 2u) == 0)) {
            return hit;
        }
        p = hit + 1u;
    }
    return NULL;
}

static void *qs_worker(void *arg) {
    QsTask *t = (QsTask *)arg;
    const uint8_t *p = t->base + t->lo;
    const uint8_t *end = t->base + t->hi;
    uint64_t count = 0;
    if (t->plen == 1u && t->pat[0] == '\n') {
#if defined(__AVX2__)
        const __m256i vnl = _mm256_set1_epi8('\n');
        while ((size_t)(end - p) >= 128u) {
            uint32_t m0 = (uint32_t)_mm256_movemask_epi8(_mm256_cmpeq_epi8(_mm256_loadu_si256((const __m256i *)(p + 0)), vnl));
            uint32_t m1 = (uint32_t)_mm256_movemask_epi8(_mm256_cmpeq_epi8(_mm256_loadu_si256((const __m256i *)(p + 32)), vnl));
            uint32_t m2 = (uint32_t)_mm256_movemask_epi8(_mm256_cmpeq_epi8(_mm256_loadu_si256((const __m256i *)(p + 64)), vnl));
            uint32_t m3 = (uint32_t)_mm256_movemask_epi8(_mm256_cmpeq_epi8(_mm256_loadu_si256((const __m256i *)(p + 96)), vnl));
            count += (uint64_t)(__builtin_popcount(m0) + __builtin_popcount(m1) + __builtin_popcount(m2) + __builtin_popcount(m3));
            p += 128u;
        }
#endif
        while (p < end) {
            if (*p++ == '\n') count++;
        }
        t->matches = count;
        return NULL;
    }
    while (p < end) {
        const uint8_t *hit = qs_find_bytes(p, end, t->pat, t->plen);
        if (!hit) break;
        count++;
        const uint8_t *nl = (const uint8_t *)memchr(hit, '\n', (size_t)(end - hit));
        if (!nl) break;
        p = nl + 1u;
    }
    t->matches = count;
    return NULL;
}

int64_t qas_search_count_lines(const char *path, const char *needle, int nthreads) {
    if (!path || !needle) return -1;
    size_t plen = strlen(needle);
    if (plen == 0) return -1;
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
        return 0;
    }
    uint8_t *base = (uint8_t *)mmap(NULL, fsize, PROT_READ, MAP_PRIVATE, fd, 0);
    close(fd);
    if (base == MAP_FAILED) return -1;
#ifdef MADV_SEQUENTIAL
    madvise(base, fsize, MADV_SEQUENTIAL);
#endif
    if (nthreads < 1) nthreads = 1;
    if (nthreads > 8) nthreads = 8;
    if (fsize < (size_t)1024 * 1024) nthreads = 1;

    QsTask tasks[8];
    pthread_t th[8];
    size_t chunk = fsize / (size_t)nthreads;
    size_t prev = 0;
    int active = 0;
    for (int i = 0; i < nthreads; i++) {
        size_t lo = prev;
        size_t hi = (i + 1 == nthreads) ? fsize : (size_t)(i + 1) * chunk;
        if (hi < lo) hi = lo;
        if (hi < fsize) {
            const uint8_t *nl = (const uint8_t *)memchr(base + hi, '\n', fsize - hi);
            hi = nl ? (size_t)(nl - base) + 1u : fsize;
        }
        prev = hi;
        if (lo >= hi) continue;
        tasks[active].base = base;
        tasks[active].lo = lo;
        tasks[active].hi = hi;
        tasks[active].pat = (const uint8_t *)needle;
        tasks[active].plen = plen;
        tasks[active].matches = 0;
        active++;
    }
    for (int i = 1; i < active; i++) {
        pthread_create(&th[i], NULL, qs_worker, &tasks[i]);
    }
    if (active > 0) qs_worker(&tasks[0]);
    uint64_t total = active > 0 ? tasks[0].matches : 0;
    for (int i = 1; i < active; i++) {
        pthread_join(th[i], NULL);
        total += tasks[i].matches;
    }
    munmap(base, fsize);
    return (int64_t)total;
}

#ifdef QAS_QSEARCH_MAIN
int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr, "usage: qgrep <pattern> <file> [threads]\n");
        return 2;
    }
    int nthreads = (argc >= 4) ? atoi(argv[3]) : 4;
    int64_t count = qas_search_count_lines(argv[2], argv[1], nthreads);
    if (count < 0) return 1;
    printf("%lld\n", (long long)count);
    return 0;
}
#endif
