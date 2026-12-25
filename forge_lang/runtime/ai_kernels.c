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

static inline int32_t qas_dot_s8_s8_32(__m256i a, __m256i b, __m256i ones16) {
    /* _mm256_maddubs_epi16 wants (unsigned, signed): flip signs via sign_epi8. */
    __m256i ax = _mm256_sign_epi8(a, a);
    __m256i sy = _mm256_sign_epi8(b, a);
    __m256i p16 = _mm256_maddubs_epi16(ax, sy);
    __m256i p32 = _mm256_madd_epi16(p16, ones16);
    return qas_hsum256_epi32(p32);
}

static void qas_quantize_x_q8(const float *x, QasBlockQ8 *dst, int64_t nblocks) {
    for (int64_t b = 0; b < nblocks; b++) {
        const float *xb = x + b * 32;
        float amax = 0.0f;
        for (int i = 0; i < 32; i++) {
            float a = fabsf(xb[i]);
            if (a > amax) amax = a;
        }
        float d = amax / 127.0f;
        float id = d > 0.0f ? 1.0f / d : 0.0f;
        dst[b].d = d;
        for (int i = 0; i < 32; i++) {
            int32_t q = (int32_t)lrintf(xb[i] * id);
            if (q > 127) q = 127;
            if (q < -127) q = -127;
            dst[b].qs[i] = (int8_t)q;
        }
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
            __m256i vx = _mm256_loadu_si256((const __m256i *)t->xq[b].qs);
            float dx = t->xq[b].d;
            uint16_t d0, d1, d2, d3;
            memcpy(&d0, k0, 2); memcpy(&d1, k1, 2);
            memcpy(&d2, k2, 2); memcpy(&d3, k3, 2);
            s0 += (qas_f16_fast(d0) * dx) * (float)qas_dot_s8_s8_32(_mm256_loadu_si256((const __m256i *)(k0 + 2)), vx, ones16);
            s1 += (qas_f16_fast(d1) * dx) * (float)qas_dot_s8_s8_32(_mm256_loadu_si256((const __m256i *)(k1 + 2)), vx, ones16);
            s2 += (qas_f16_fast(d2) * dx) * (float)qas_dot_s8_s8_32(_mm256_loadu_si256((const __m256i *)(k2 + 2)), vx, ones16);
            s3 += (qas_f16_fast(d3) * dx) * (float)qas_dot_s8_s8_32(_mm256_loadu_si256((const __m256i *)(k3 + 2)), vx, ones16);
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
            __m256i vw = _mm256_loadu_si256((const __m256i *)(blk + 2));
            __m256i vx = _mm256_loadu_si256((const __m256i *)t->xq[b].qs);
            sum += (qas_f16_fast(dh) * t->xq[b].d) * (float)qas_dot_s8_s8_32(vw, vx, ones16);
        }
        t->out[r] = sum;
    }
}

static void qas_q4_0_rows(const QasQuantTask *t) {
    const __m128i mask4 = _mm_set1_epi8(0x0f);
    const __m256i off8 = _mm256_set1_epi8(8);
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
            __m256i vx = _mm256_loadu_si256((const __m256i *)t->xq[b].qs);
            float dx = t->xq[b].d;
            uint16_t d0, d1, d2, d3;
            memcpy(&d0, k0, 2); memcpy(&d1, k1, 2);
            memcpy(&d2, k2, 2); memcpy(&d3, k3, 2);
            __m128i p0 = _mm_loadu_si128((const __m128i *)(k0 + 2));
            __m128i p1 = _mm_loadu_si128((const __m128i *)(k1 + 2));
            __m128i p2 = _mm_loadu_si128((const __m128i *)(k2 + 2));
            __m128i p3 = _mm_loadu_si128((const __m128i *)(k3 + 2));
            __m256i w0 = _mm256_sub_epi8(_mm256_set_m128i(_mm_and_si128(_mm_srli_epi16(p0, 4), mask4), _mm_and_si128(p0, mask4)), off8);
            __m256i w1 = _mm256_sub_epi8(_mm256_set_m128i(_mm_and_si128(_mm_srli_epi16(p1, 4), mask4), _mm_and_si128(p1, mask4)), off8);
            __m256i w2 = _mm256_sub_epi8(_mm256_set_m128i(_mm_and_si128(_mm_srli_epi16(p2, 4), mask4), _mm_and_si128(p2, mask4)), off8);
            __m256i w3 = _mm256_sub_epi8(_mm256_set_m128i(_mm_and_si128(_mm_srli_epi16(p3, 4), mask4), _mm_and_si128(p3, mask4)), off8);
            s0 += (qas_f16_fast(d0) * dx) * (float)qas_dot_s8_s8_32(w0, vx, ones16);
            s1 += (qas_f16_fast(d1) * dx) * (float)qas_dot_s8_s8_32(w1, vx, ones16);
            s2 += (qas_f16_fast(d2) * dx) * (float)qas_dot_s8_s8_32(w2, vx, ones16);
            s3 += (qas_f16_fast(d3) * dx) * (float)qas_dot_s8_s8_32(w3, vx, ones16);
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
            __m256i w8 = _mm256_sub_epi8(_mm256_set_m128i(_mm_and_si128(_mm_srli_epi16(p, 4), mask4), _mm_and_si128(p, mask4)), off8);
            __m256i vx = _mm256_loadu_si256((const __m256i *)t->xq[b].qs);
            sum += (qas_f16_fast(dh) * t->xq[b].d) * (float)qas_dot_s8_s8_32(w8, vx, ones16);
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
