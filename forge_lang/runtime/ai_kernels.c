/* Qasida Phase C — auditable native f32 / Q8_0 / Q4_0 CPU inference kernels.
 *
 * Compile standalone:
 *   cc -O3 -march=native -c forge_lang/runtime/ai_kernels.c -o ai_kernels.o
 * Compile with OpenBLAS acceleration for f32 GEMM/GEMV:
 *   cc -O3 -march=native -DQAS_USE_CBLAS -c forge_lang/runtime/ai_kernels.c -o ai_kernels.o
 */

#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#ifdef QAS_USE_CBLAS
extern void cblas_sgemm(int Order, int TransA, int TransB,
                        int M, int N, int K,
                        float alpha, const float *A, int lda,
                        const float *B, int ldb,
                        float beta, float *C, int ldc);
extern void cblas_sgemv(int Order, int TransA,
                        int M, int N,
                        float alpha, const float *A, int lda,
                        const float *X, int incX,
                        float beta, float *Y, int incY);
#endif

static float qas_f16_to_f32(uint16_t h) {
    uint32_t sign = (uint32_t)(h >> 15) & 1u;
    uint32_t exp = (uint32_t)(h >> 10) & 31u;
    uint32_t mant = (uint32_t)h & 1023u;
    if (exp == 0u) {
        if (mant == 0u) return sign ? -0.0f : 0.0f;
        float v = ldexpf((float)mant, -24);
        return sign ? -v : v;
    }
    if (exp == 31u) {
        return mant ? NAN : (sign ? -INFINITY : INFINITY);
    }
    float v = ldexpf(1.0f + (float)mant / 1024.0f, (int)exp - 15);
    return sign ? -v : v;
}

static uint16_t qas_f32_to_f16(float x) {
    uint32_t bits;
    memcpy(&bits, &x, sizeof(bits));
    uint32_t sign = (bits >> 16) & 0x8000u;
    int32_t exp = (int32_t)((bits >> 23) & 0xffu) - 127 + 15;
    uint32_t mant = bits & 0x7fffffu;
    if (exp <= 0) return (uint16_t)sign;
    if (exp >= 31) return (uint16_t)(sign | 0x7c00u);
    return (uint16_t)(sign | ((uint32_t)exp << 10) | (mant >> 13));
}

float qas_f32_dot(const float *a, const float *b, int64_t n) {
    float acc = 0.0f;
    for (int64_t i = 0; i < n; i++) {
        acc += a[i] * b[i];
    }
    return acc;
}

void qas_f32_matvec(const float *w, const float *x, float *out,
                    int64_t rows, int64_t cols) {
#ifdef QAS_USE_CBLAS
    /* CblasRowMajor=101, CblasNoTrans=111 */
    cblas_sgemv(101, 111, (int)rows, (int)cols, 1.0f, w, (int)cols, x, 1, 0.0f, out, 1);
#else
    for (int64_t r = 0; r < rows; r++) {
        const float *row = w + r * cols;
        float acc = 0.0f;
        for (int64_t c = 0; c < cols; c++) {
            acc += row[c] * x[c];
        }
        out[r] = acc;
    }
#endif
}

void qas_f32_matmul(const float *a, const float *b, float *c,
                    int64_t m, int64_t n, int64_t k) {
    if (m <= 0 || n <= 0 || k <= 0) return;
#ifdef QAS_USE_CBLAS
    cblas_sgemm(101, 111, 111, (int)m, (int)n, (int)k,
                1.0f, a, (int)k, b, (int)n, 0.0f, c, (int)n);
#else
    memset(c, 0, sizeof(float) * (size_t)(m * n));
    for (int64_t i = 0; i < m; i++) {
        for (int64_t p = 0; p < k; p++) {
            float aip = a[i * k + p];
            const float *brow = b + p * n;
            float *crow = c + i * n;
            for (int64_t j = 0; j < n; j++) {
                crow[j] += aip * brow[j];
            }
        }
    }
#endif
}

/* Quantize `n` (multiple of 32) f32 weights into GGML Q8_0 blocks (34 bytes / 32 weights). */
void qas_q8_0_quantize(const float *src, uint8_t *dst, int64_t n) {
    int64_t blocks = n / 32;
    for (int64_t b = 0; b < blocks; b++) {
        const float *x = src + b * 32;
        uint8_t *out = dst + b * 34;
        float amax = 0.0f;
        for (int i = 0; i < 32; i++) {
            float a = fabsf(x[i]);
            if (a > amax) amax = a;
        }
        float d = amax / 127.0f;
        float id = d > 0.0f ? 1.0f / d : 0.0f;
        uint16_t dh = qas_f32_to_f16(d);
        out[0] = (uint8_t)(dh & 0xffu);
        out[1] = (uint8_t)((dh >> 8) & 0xffu);
        for (int i = 0; i < 32; i++) {
            int32_t q = (int32_t)lrintf(x[i] * id);
            if (q > 127) q = 127;
            if (q < -127) q = -127;
            out[2 + i] = (uint8_t)(int8_t)q;
        }
    }
}

#if defined(__AVX2__) && defined(__FMA__)
#include <immintrin.h>
#include <pthread.h>

typedef struct {
    float d;
    int32_t xsum;
    int8_t qs[32];
} QasBlockQ8;

static inline float qas_f16_fast(uint16_t h) {
#if defined(__F16C__)
    return _cvtsh_ss(h);
#else
    return qas_f16_to_f32(h);
#endif
}

static inline int32_t qas_hsum256_epi32(__m256i v) {
    __m128i lo = _mm256_castsi256_si128(v);
    __m128i hi = _mm256_extracti128_si256(v, 1);
    __m128i s = _mm_add_epi32(lo, hi);
    s = _mm_add_epi32(s, _mm_shuffle_epi32(s, _MM_SHUFFLE(1, 0, 3, 2)));
    s = _mm_add_epi32(s, _mm_shuffle_epi32(s, _MM_SHUFFLE(2, 3, 0, 1)));
    return _mm_cvtsi128_si32(s);
}

static void qas_quantize_x_q8(const float *x, QasBlockQ8 *dst, int64_t nblocks) {
    const __m256 absmask = _mm256_castsi256_ps(_mm256_set1_epi32(0x7fffffff));
    const __m256i ones16 = _mm256_set1_epi16(1);
    for (int64_t b = 0; b < nblocks; b++) {
        const float *xb = x + b * 32;
        __m256 v0 = _mm256_loadu_ps(xb);
        __m256 v1 = _mm256_loadu_ps(xb + 8);
        __m256 v2 = _mm256_loadu_ps(xb + 16);
        __m256 v3 = _mm256_loadu_ps(xb + 24);
        __m256 m01 = _mm256_max_ps(_mm256_and_ps(v0, absmask), _mm256_and_ps(v1, absmask));
        __m256 m23 = _mm256_max_ps(_mm256_and_ps(v2, absmask), _mm256_and_ps(v3, absmask));
        __m256 mv = _mm256_max_ps(m01, m23);
        __m128 mh = _mm_max_ps(_mm256_castps256_ps128(mv), _mm256_extractf128_ps(mv, 1));
        mh = _mm_max_ps(mh, _mm_movehl_ps(mh, mh));
        mh = _mm_max_ss(mh, _mm_shuffle_ps(mh, mh, 1));
        float amax = _mm_cvtss_f32(mh);
        float d = amax * (1.0f / 127.0f);
        float id = d > 0.0f ? 1.0f / d : 0.0f;
        __m256 vid = _mm256_set1_ps(id);
        __m256i q0 = _mm256_cvtps_epi32(_mm256_mul_ps(v0, vid));
        __m256i q1 = _mm256_cvtps_epi32(_mm256_mul_ps(v1, vid));
        __m256i q2 = _mm256_cvtps_epi32(_mm256_mul_ps(v2, vid));
        __m256i q3 = _mm256_cvtps_epi32(_mm256_mul_ps(v3, vid));
        __m256i q01 = _mm256_packs_epi32(q0, q1);
        __m256i q23 = _mm256_packs_epi32(q2, q3);
        q01 = _mm256_permute4x64_epi64(q01, _MM_SHUFFLE(3, 1, 2, 0));
        q23 = _mm256_permute4x64_epi64(q23, _MM_SHUFFLE(3, 1, 2, 0));
        __m256i q8 = _mm256_packs_epi16(q01, q23);
        q8 = _mm256_permute4x64_epi64(q8, _MM_SHUFFLE(3, 1, 2, 0));
        _mm256_storeu_si256((__m256i *)dst[b].qs, q8);
        __m256i s16 = _mm256_add_epi16(q01, q23);
        dst[b].d = d;
        dst[b].xsum = qas_hsum256_epi32(_mm256_madd_epi16(s16, ones16));
    }
}

typedef struct {
    const uint8_t *w;
    const QasBlockQ8 *xq;
    float *out;
    int64_t rlo;
    int64_t rhi;
    int64_t blocks_per_row;
    int64_t row_bytes;
} QasQuantTask;

static inline __m256i qas_dot32_ax(__m256i ax, __m256i vx, __m256i w, __m256i ones16) {
    __m256i sw = _mm256_sign_epi8(w, vx);
    return _mm256_madd_epi16(_mm256_maddubs_epi16(ax, sw), ones16);
}

static void qas_q8_0_rows(const QasQuantTask *t) {
    const __m256i ones16 = _mm256_set1_epi16(1);
    int64_t bpr = t->blocks_per_row;
    int64_t rb = t->row_bytes;
    int64_t r = t->rlo;
    for (; r + 3 < t->rhi; r += 4) {
        const uint8_t *r0 = t->w + (r + 0) * rb;
        const uint8_t *r1 = r0 + rb;
        const uint8_t *r2 = r1 + rb;
        const uint8_t *r3 = r2 + rb;
        float s0 = 0.0f, s1 = 0.0f, s2 = 0.0f, s3 = 0.0f;
        for (int64_t b = 0; b < bpr; b++) {
            const uint8_t *k0 = r0 + b * 34;
            const uint8_t *k1 = r1 + b * 34;
            const uint8_t *k2 = r2 + b * 34;
            const uint8_t *k3 = r3 + b * 34;
            if (b + 2 < bpr) {
                _mm_prefetch((const char *)(k0 + 68), _MM_HINT_T0);
                _mm_prefetch((const char *)(k1 + 68), _MM_HINT_T0);
                _mm_prefetch((const char *)(k2 + 68), _MM_HINT_T0);
                _mm_prefetch((const char *)(k3 + 68), _MM_HINT_T0);
            }
            __m256i vx = _mm256_loadu_si256((const __m256i *)t->xq[b].qs);
            /* Hoist |vx| once across all 4 rows; only 1 sign_epi8 per row below. */
            __m256i ax = _mm256_sign_epi8(vx, vx);
            float dx = t->xq[b].d;
            uint16_t d0, d1, d2, d3;
            memcpy(&d0, k0, 2); memcpy(&d1, k1, 2);
            memcpy(&d2, k2, 2); memcpy(&d3, k3, 2);
            __m256i p0 = qas_dot32_ax(ax, vx, _mm256_loadu_si256((const __m256i *)(k0 + 2)), ones16);
            __m256i p1 = qas_dot32_ax(ax, vx, _mm256_loadu_si256((const __m256i *)(k1 + 2)), ones16);
            __m256i p2 = qas_dot32_ax(ax, vx, _mm256_loadu_si256((const __m256i *)(k2 + 2)), ones16);
            __m256i p3 = qas_dot32_ax(ax, vx, _mm256_loadu_si256((const __m256i *)(k3 + 2)), ones16);
            s0 += (qas_f16_fast(d0) * dx) * (float)qas_hsum256_epi32(p0);
            s1 += (qas_f16_fast(d1) * dx) * (float)qas_hsum256_epi32(p1);
            s2 += (qas_f16_fast(d2) * dx) * (float)qas_hsum256_epi32(p2);
            s3 += (qas_f16_fast(d3) * dx) * (float)qas_hsum256_epi32(p3);
        }
        t->out[r + 0] = s0; t->out[r + 1] = s1;
        t->out[r + 2] = s2; t->out[r + 3] = s3;
    }
    for (; r < t->rhi; r++) {
        const uint8_t *row = t->w + r * rb;
        float sum = 0.0f;
        for (int64_t b = 0; b < bpr; b++) {
            const uint8_t *blk = row + b * 34;
            uint16_t dh;
            memcpy(&dh, blk, 2);
            __m256i vx = _mm256_loadu_si256((const __m256i *)t->xq[b].qs);
            __m256i ax = _mm256_sign_epi8(vx, vx);
            __m256i p = qas_dot32_ax(ax, vx, _mm256_loadu_si256((const __m256i *)(blk + 2)), ones16);
            sum += (qas_f16_fast(dh) * t->xq[b].d) * (float)qas_hsum256_epi32(p);
        }
        t->out[r] = sum;
    }
}

static void qas_q4_0_rows(const QasQuantTask *t) {
    const __m128i mask4 = _mm_set1_epi8(0x0f);
    const __m256i ones16 = _mm256_set1_epi16(1);
    int64_t bpr = t->blocks_per_row;
    int64_t rb = t->row_bytes;
    int64_t r = t->rlo;
    for (; r + 3 < t->rhi; r += 4) {
        const uint8_t *r0 = t->w + (r + 0) * rb;
        const uint8_t *r1 = r0 + rb;
        const uint8_t *r2 = r1 + rb;
        const uint8_t *r3 = r2 + rb;
        float s0 = 0.0f, s1 = 0.0f, s2 = 0.0f, s3 = 0.0f;
        for (int64_t b = 0; b < bpr; b++) {
            const uint8_t *k0 = r0 + b * 18;
            const uint8_t *k1 = r1 + b * 18;
            const uint8_t *k2 = r2 + b * 18;
            const uint8_t *k3 = r3 + b * 18;
            if (b + 2 < bpr) {
                _mm_prefetch((const char *)(k0 + 36), _MM_HINT_T0);
                _mm_prefetch((const char *)(k1 + 36), _MM_HINT_T0);
                _mm_prefetch((const char *)(k2 + 36), _MM_HINT_T0);
                _mm_prefetch((const char *)(k3 + 36), _MM_HINT_T0);
            }
            /* Unpacked nibbles are already unsigned [0..15]: skip sign_epi8
               entirely by subtracting 8 * xsum once per block! */
            __m256i vx = _mm256_loadu_si256((const __m256i *)t->xq[b].qs);
            float dx = t->xq[b].d;
            int32_t xoff = 8 * t->xq[b].xsum;
            uint16_t d0, d1, d2, d3;
            memcpy(&d0, k0, 2); memcpy(&d1, k1, 2);
            memcpy(&d2, k2, 2); memcpy(&d3, k3, 2);
            __m128i p0 = _mm_loadu_si128((const __m128i *)(k0 + 2));
            __m128i p1 = _mm_loadu_si128((const __m128i *)(k1 + 2));
            __m128i p2 = _mm_loadu_si128((const __m128i *)(k2 + 2));
            __m128i p3 = _mm_loadu_si128((const __m128i *)(k3 + 2));
            __m256i u0 = _mm256_set_m128i(_mm_and_si128(_mm_srli_epi16(p0, 4), mask4), _mm_and_si128(p0, mask4));
            __m256i u1 = _mm256_set_m128i(_mm_and_si128(_mm_srli_epi16(p1, 4), mask4), _mm_and_si128(p1, mask4));
            __m256i u2 = _mm256_set_m128i(_mm_and_si128(_mm_srli_epi16(p2, 4), mask4), _mm_and_si128(p2, mask4));
            __m256i u3 = _mm256_set_m128i(_mm_and_si128(_mm_srli_epi16(p3, 4), mask4), _mm_and_si128(p3, mask4));
            int32_t q0 = qas_hsum256_epi32(_mm256_madd_epi16(_mm256_maddubs_epi16(u0, vx), ones16)) - xoff;
            int32_t q1 = qas_hsum256_epi32(_mm256_madd_epi16(_mm256_maddubs_epi16(u1, vx), ones16)) - xoff;
            int32_t q2 = qas_hsum256_epi32(_mm256_madd_epi16(_mm256_maddubs_epi16(u2, vx), ones16)) - xoff;
            int32_t q3 = qas_hsum256_epi32(_mm256_madd_epi16(_mm256_maddubs_epi16(u3, vx), ones16)) - xoff;
            s0 += (qas_f16_fast(d0) * dx) * (float)q0;
            s1 += (qas_f16_fast(d1) * dx) * (float)q1;
            s2 += (qas_f16_fast(d2) * dx) * (float)q2;
            s3 += (qas_f16_fast(d3) * dx) * (float)q3;
        }
        t->out[r + 0] = s0; t->out[r + 1] = s1;
        t->out[r + 2] = s2; t->out[r + 3] = s3;
    }
    for (; r < t->rhi; r++) {
        const uint8_t *row = t->w + r * rb;
        float sum = 0.0f;
        for (int64_t b = 0; b < bpr; b++) {
            const uint8_t *blk = row + b * 18;
            uint16_t dh;
            memcpy(&dh, blk, 2);
            __m128i p = _mm_loadu_si128((const __m128i *)(blk + 2));
            __m256i u8 = _mm256_set_m128i(_mm_and_si128(_mm_srli_epi16(p, 4), mask4), _mm_and_si128(p, mask4));
            __m256i vx = _mm256_loadu_si256((const __m256i *)t->xq[b].qs);
            int32_t q = qas_hsum256_epi32(_mm256_madd_epi16(_mm256_maddubs_epi16(u8, vx), ones16)) - 8 * t->xq[b].xsum;
            sum += (qas_f16_fast(dh) * t->xq[b].d) * (float)q;
        }
        t->out[r] = sum;
    }
}

typedef struct {
    pthread_mutex_t call_mu;
    pthread_mutex_t mu;
    pthread_cond_t cv_start;
    pthread_cond_t cv_done;
    int init_attempted;
    int nworkers;
    int stop;
    int64_t gen;
    int pending;
    void (*fn)(const QasQuantTask *);
    QasQuantTask tasks[3];
    pthread_t th[3];
} QasPool;

static QasPool g_qas_pool = {
    PTHREAD_MUTEX_INITIALIZER,
    PTHREAD_MUTEX_INITIALIZER,
    PTHREAD_COND_INITIALIZER,
    PTHREAD_COND_INITIALIZER,
    0, 0, 0, 0, 0, NULL, {{0}}, {0}
};

static void *qas_pool_worker(void *arg) {
    int id = *(int *)arg;
    free(arg);
    int64_t seen = 0;
    for (;;) {
        pthread_mutex_lock(&g_qas_pool.mu);
        while (!g_qas_pool.stop && g_qas_pool.gen == seen) {
            pthread_cond_wait(&g_qas_pool.cv_start, &g_qas_pool.mu);
        }
        if (g_qas_pool.stop) {
            pthread_mutex_unlock(&g_qas_pool.mu);
            return NULL;
        }
        seen = g_qas_pool.gen;
        void (*fn)(const QasQuantTask *) = g_qas_pool.fn;
        QasQuantTask task = g_qas_pool.tasks[id];
        pthread_mutex_unlock(&g_qas_pool.mu);
        fn(&task);
        pthread_mutex_lock(&g_qas_pool.mu);
        if (--g_qas_pool.pending == 0) {
            pthread_cond_signal(&g_qas_pool.cv_done);
        }
        pthread_mutex_unlock(&g_qas_pool.mu);
    }
}

static void qas_pool_ensure(void) {
    if (g_qas_pool.init_attempted) return;
    g_qas_pool.init_attempted = 1;
    for (int i = 0; i < 3; i++) {
        int *id = (int *)malloc(sizeof(int));
        if (!id) break;
        *id = i;
        if (pthread_create(&g_qas_pool.th[i], NULL, qas_pool_worker, id) != 0) {
            free(id);
            break;
        }
        pthread_detach(g_qas_pool.th[i]);
        g_qas_pool.nworkers++;
    }
}

static void qas_dispatch_rows(void (*direct)(const QasQuantTask *),
                              const uint8_t *w, const QasBlockQ8 *xq, float *out,
                              int64_t rows, int64_t bpr, int64_t rb) {
    int64_t work = rows * bpr;
    if (rows < 64 || work < 4096) {
        QasQuantTask t = { w, xq, out, 0, rows, bpr, rb };
        direct(&t);
        return;
    }
    pthread_mutex_lock(&g_qas_pool.call_mu);
    pthread_mutex_lock(&g_qas_pool.mu);
    qas_pool_ensure();
    int nw = g_qas_pool.nworkers;
    if (nw <= 0) {
        pthread_mutex_unlock(&g_qas_pool.mu);
        pthread_mutex_unlock(&g_qas_pool.call_mu);
        QasQuantTask t = { w, xq, out, 0, rows, bpr, rb };
        direct(&t);
        return;
    }
    int64_t nparts = (int64_t)nw + 1;
    int64_t chunk = (rows + nparts - 1) / nparts;
    for (int i = 0; i < nw; i++) {
        int64_t lo = (int64_t)i * chunk;
        int64_t hi = lo + chunk > rows ? rows : lo + chunk;
        g_qas_pool.tasks[i].w = w; g_qas_pool.tasks[i].xq = xq; g_qas_pool.tasks[i].out = out;
        g_qas_pool.tasks[i].rlo = lo; g_qas_pool.tasks[i].rhi = hi;
        g_qas_pool.tasks[i].blocks_per_row = bpr; g_qas_pool.tasks[i].row_bytes = rb;
    }
    int64_t main_lo = (int64_t)nw * chunk;
    QasQuantTask main_task = { w, xq, out, main_lo, rows, bpr, rb };
    g_qas_pool.fn = direct;
    g_qas_pool.pending = nw;
    g_qas_pool.gen++;
    pthread_cond_broadcast(&g_qas_pool.cv_start);
    pthread_mutex_unlock(&g_qas_pool.mu);
    if (main_task.rlo < main_task.rhi) direct(&main_task);
    pthread_mutex_lock(&g_qas_pool.mu);
    while (g_qas_pool.pending > 0) {
        pthread_cond_wait(&g_qas_pool.cv_done, &g_qas_pool.mu);
    }
    pthread_mutex_unlock(&g_qas_pool.mu);
    pthread_mutex_unlock(&g_qas_pool.call_mu);
}
#endif

void qas_q8_0_matvec(const uint8_t *w_q8, const float *x, float *out,
                     int64_t rows, int64_t cols) {
    int64_t blocks_per_row = cols / 32;
    int64_t row_bytes = blocks_per_row * 34;
#if defined(__AVX2__) && defined(__FMA__)
    QasBlockQ8 stack_x[128];
    QasBlockQ8 *xq = (blocks_per_row <= 128)
        ? stack_x
        : (QasBlockQ8 *)malloc(sizeof(QasBlockQ8) * (size_t)blocks_per_row);
    if (xq) {
        qas_quantize_x_q8(x, xq, blocks_per_row);
        qas_dispatch_rows(qas_q8_0_rows, w_q8, xq, out, rows, blocks_per_row, row_bytes);
        if (xq != stack_x) free(xq);
        return;
    }
#endif
    for (int64_t r = 0; r < rows; r++) {
        const uint8_t *row = w_q8 + r * row_bytes;
        float sum = 0.0f;
        for (int64_t b = 0; b < blocks_per_row; b++) {
            const uint8_t *blk = row + b * 34;
            uint16_t dh = (uint16_t)blk[0] | ((uint16_t)blk[1] << 8);
            float d = qas_f16_to_f32(dh);
            const float *xb = x + b * 32;
            float bsum = 0.0f;
            for (int i = 0; i < 32; i++) {
                bsum += (float)(int8_t)blk[2 + i] * xb[i];
            }
            sum += d * bsum;
        }
        out[r] = sum;
    }
}

/* Quantize `n` (multiple of 32) f32 weights into GGML Q4_0 blocks (18 bytes / 32 weights). */
void qas_q4_0_quantize(const float *src, uint8_t *dst, int64_t n) {
    int64_t blocks = n / 32;
    for (int64_t b = 0; b < blocks; b++) {
        const float *x = src + b * 32;
        uint8_t *out = dst + b * 18;
        float amax = 0.0f;
        for (int i = 0; i < 32; i++) {
            float a = fabsf(x[i]);
            if (a > amax) amax = a;
        }
        float d = amax / 7.0f;
        float id = d > 0.0f ? 1.0f / d : 0.0f;
        uint16_t dh = qas_f32_to_f16(d);
        out[0] = (uint8_t)(dh & 0xffu);
        out[1] = (uint8_t)((dh >> 8) & 0xffu);
        for (int i = 0; i < 16; i++) {
            int32_t q0 = (int32_t)lrintf(x[i] * id) + 8;
            int32_t q1 = (int32_t)lrintf(x[i + 16] * id) + 8;
            if (q0 < 0) q0 = 0;
            if (q0 > 15) q0 = 15;
            if (q1 < 0) q1 = 0;
            if (q1 > 15) q1 = 15;
            out[2 + i] = (uint8_t)((q0 & 0x0f) | ((q1 & 0x0f) << 4));
        }
    }
}

void qas_q4_0_matvec(const uint8_t *w_q4, const float *x, float *out,
                     int64_t rows, int64_t cols) {
    int64_t blocks_per_row = cols / 32;
    int64_t row_bytes = blocks_per_row * 18;
#if defined(__AVX2__) && defined(__FMA__)
    QasBlockQ8 stack_x[128];
    QasBlockQ8 *xq = (blocks_per_row <= 128)
        ? stack_x
        : (QasBlockQ8 *)malloc(sizeof(QasBlockQ8) * (size_t)blocks_per_row);
    if (xq) {
        qas_quantize_x_q8(x, xq, blocks_per_row);
        qas_dispatch_rows(qas_q4_0_rows, w_q4, xq, out, rows, blocks_per_row, row_bytes);
        if (xq != stack_x) free(xq);
        return;
    }
#endif
    for (int64_t r = 0; r < rows; r++) {
        const uint8_t *row = w_q4 + r * row_bytes;
        float sum = 0.0f;
        for (int64_t b = 0; b < blocks_per_row; b++) {
            const uint8_t *blk = row + b * 18;
            uint16_t dh = (uint16_t)blk[0] | ((uint16_t)blk[1] << 8);
            float d = qas_f16_to_f32(dh);
            const float *xb = x + b * 32;
            float bsum = 0.0f;
            for (int i = 0; i < 16; i++) {
                uint8_t p = blk[2 + i];
                bsum += (float)((int)(p & 0x0f) - 8) * xb[i];
                bsum += (float)((int)((p >> 4) & 0x0f) - 8) * xb[i + 16];
            }
            sum += d * bsum;
        }
        out[r] = sum;
    }
}

void qas_rmsnorm_f32(const float *x, const float *weight, float *out,
                     int64_t n, float eps) {
    float ss = 0.0f;
    for (int64_t i = 0; i < n; i++) {
        ss += x[i] * x[i];
    }
    float inv = 1.0f / sqrtf(ss / (float)n + eps);
    for (int64_t i = 0; i < n; i++) {
        out[i] = x[i] * inv * weight[i];
    }
}

void qas_softmax_f32(float *x, int64_t n) {
    if (n <= 0) return;
    float mx = x[0];
    for (int64_t i = 1; i < n; i++) {
        if (x[i] > mx) mx = x[i];
    }
    float sum = 0.0f;
    for (int64_t i = 0; i < n; i++) {
        x[i] = expf(x[i] - mx);
        sum += x[i];
    }
    float inv = 1.0f / sum;
    for (int64_t i = 0; i < n; i++) {
        x[i] *= inv;
    }
}

void qas_silu_f32(float *x, int64_t n) {
    for (int64_t i = 0; i < n; i++) {
        float v = x[i];
        x[i] = v / (1.0f + expf(-v));
    }
}

/* Zero-copy mmap entry points: read tensor weights straight from a mapped
 * file buffer without heap copying, returning 0 on success or -1 if the
 * requested byte range is out of bounds. */
int qas_f32_matvec_off(const uint8_t *base, int64_t byte_offset, int64_t file_len,
                       const float *x, float *out, int64_t rows, int64_t cols) {
    if (!base || rows < 0 || cols < 0 || byte_offset < 0) return -1;
    int64_t need = rows * cols * 4;
    if (byte_offset > file_len || need > file_len - byte_offset) return -1;
    float *w_copy = NULL;
    const float *w_ptr = (const float *)(base + byte_offset);
    if (((uintptr_t)w_ptr & 3u) != 0u) {
        w_copy = (float *)malloc((size_t)need);
        if (!w_copy) return -1;
        memcpy(w_copy, base + byte_offset, (size_t)need);
        w_ptr = w_copy;
    }
    qas_f32_matvec(w_ptr, x, out, rows, cols);
    free(w_copy);
    return 0;
}

int qas_q8_0_matvec_off(const uint8_t *base, int64_t byte_offset, int64_t file_len,
                        const float *x, float *out, int64_t rows, int64_t cols) {
    if (!base || rows < 0 || cols < 0 || (cols % 32) != 0 || byte_offset < 0) return -1;
    int64_t need = rows * (cols / 32) * 34;
    if (byte_offset > file_len || need > file_len - byte_offset) return -1;
    qas_q8_0_matvec(base + byte_offset, x, out, rows, cols);
    return 0;
}

int qas_q4_0_matvec_off(const uint8_t *base, int64_t byte_offset, int64_t file_len,
                        const float *x, float *out, int64_t rows, int64_t cols) {
    if (!base || rows < 0 || cols < 0 || (cols % 32) != 0 || byte_offset < 0) return -1;
    int64_t need = rows * (cols / 32) * 18;
    if (byte_offset > file_len || need > file_len - byte_offset) return -1;
    qas_q4_0_matvec(base + byte_offset, x, out, rows, cols);
    return 0;
}
