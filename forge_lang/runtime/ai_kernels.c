/* Qasida Phase C — auditable native f32 / Q8_0 / Q4_0 CPU inference kernels.
 *
 * Compile standalone:
 *   cc -O3 -march=native -c forge_lang/runtime/ai_kernels.c -o ai_kernels.o
 * Compile with OpenBLAS acceleration for f32 GEMM/GEMV:
 *   cc -O3 -march=native -DQAS_USE_CBLAS -c forge_lang/runtime/ai_kernels.c -o ai_kernels.o
 */

#include <math.h>
#include <stdint.h>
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

static inline float qas_hsum256_ps(__m256 v) {
    __m128 lo = _mm256_castps256_ps128(v);
    __m128 hi = _mm256_extractf128_ps(v, 1);
    __m128 s = _mm_add_ps(lo, hi);
    __m128 shuf = _mm_movehdup_ps(s);
    __m128 sums = _mm_add_ps(s, shuf);
    shuf = _mm_movehl_ps(shuf, sums);
    sums = _mm_add_ss(sums, shuf);
    return _mm_cvtss_f32(sums);
}
#endif

void qas_q8_0_matvec(const uint8_t *w_q8, const float *x, float *out,
                     int64_t rows, int64_t cols) {
    int64_t blocks_per_row = cols / 32;
    int64_t row_bytes = blocks_per_row * 34;
    for (int64_t r = 0; r < rows; r++) {
        const uint8_t *row = w_q8 + r * row_bytes;
        float sum = 0.0f;
#if defined(__AVX2__) && defined(__FMA__)
        __m256 acc = _mm256_setzero_ps();
        for (int64_t b = 0; b < blocks_per_row; b++) {
            const uint8_t *blk = row + b * 34;
            uint16_t dh = (uint16_t)blk[0] | ((uint16_t)blk[1] << 8);
            __m256 vd = _mm256_set1_ps(qas_f16_to_f32(dh));
            const uint8_t *qs = blk + 2;
            const float *xb = x + b * 32;
            __m256 bacc = _mm256_setzero_ps();
            for (int i = 0; i < 32; i += 8) {
                __m128i raw = _mm_loadl_epi64((const __m128i *)(qs + i));
                __m256 fqs = _mm256_cvtepi32_ps(_mm256_cvtepi8_epi32(raw));
                __m256 fx = _mm256_loadu_ps(xb + i);
                bacc = _mm256_fmadd_ps(fqs, fx, bacc);
            }
            acc = _mm256_fmadd_ps(vd, bacc, acc);
        }
        sum = qas_hsum256_ps(acc);
#else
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
#endif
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
    for (int64_t r = 0; r < rows; r++) {
        const uint8_t *row = w_q4 + r * row_bytes;
        float sum = 0.0f;
#if defined(__AVX2__) && defined(__FMA__)
        const __m256i mask_lo = _mm256_set1_epi32(0x0f);
        const __m256i offset8 = _mm256_set1_epi32(8);
        __m256 acc = _mm256_setzero_ps();
        for (int64_t b = 0; b < blocks_per_row; b++) {
            const uint8_t *blk = row + b * 18;
            uint16_t dh = (uint16_t)blk[0] | ((uint16_t)blk[1] << 8);
            __m256 vd = _mm256_set1_ps(qas_f16_to_f32(dh));
            const uint8_t *qs = blk + 2;
            const float *xb = x + b * 32;
            __m256 bacc = _mm256_setzero_ps();
            for (int i = 0; i < 16; i += 8) {
                __m128i raw = _mm_loadl_epi64((const __m128i *)(qs + i));
                __m256i bytes32 = _mm256_cvtepu8_epi32(raw);
                __m256i qlo = _mm256_sub_epi32(_mm256_and_si256(bytes32, mask_lo), offset8);
                __m256i qhi = _mm256_sub_epi32(_mm256_srli_epi32(bytes32, 4), offset8);
                bacc = _mm256_fmadd_ps(_mm256_cvtepi32_ps(qlo), _mm256_loadu_ps(xb + i), bacc);
                bacc = _mm256_fmadd_ps(_mm256_cvtepi32_ps(qhi), _mm256_loadu_ps(xb + i + 16), bacc);
            }
            acc = _mm256_fmadd_ps(vd, bacc, acc);
        }
        sum = qas_hsum256_ps(acc);
#else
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
#endif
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
