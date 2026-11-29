#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>
#include <cuda_runtime.h>

/* Every CUDA call is checked (the old stub left them unchecked). */
#define FORGE_CUDA_CHECK(call) do { cudaError_t _forge_e = (call); \
    if (_forge_e != cudaSuccess) { \
        fprintf(stderr, "cuda error at %s:%d: %s\n", __FILE__, __LINE__, \
                cudaGetErrorString(_forge_e)); exit(1); } } while (0)

/* Minimal host array runtime (v1 subset): plain {data, len, cap}
   structs, no refcounting — the .cu host code is a standalone
   translation, not the full native runtime. */
typedef struct { double *data; long long len; long long cap; } ForgeFloatArray;
typedef struct { long long *data; long long len; long long cap; } ForgeIntArray;
static ForgeFloatArray forge_float_array_from(const double *vals, long long n) {
    ForgeFloatArray a; a.len = n; a.cap = n;
    a.data = (double *)malloc(sizeof(double) * (n > 0 ? n : 1));
    if (n > 0) memcpy(a.data, vals, sizeof(double) * n);
    return a;
}
static ForgeIntArray forge_int_array_from(const long long *vals, long long n) {
    ForgeIntArray a; a.len = n; a.cap = n;
    a.data = (long long *)malloc(sizeof(long long) * (n > 0 ? n : 1));
    if (n > 0) memcpy(a.data, vals, sizeof(long long) * n);
    return a;
}
static void forge_float_array_free(ForgeFloatArray a) { free(a.data); }
static void forge_int_array_free(ForgeIntArray a) { free(a.data); }


__global__ void __forge_kernel_0(const double *a, const double *b, double *out, long long n, long long __forge_start_0, long long __forge_end_0) {
    long long idx = __forge_start_0 + (long long)blockIdx.x * (long long)blockDim.x + (long long)threadIdx.x;
    if (idx >= __forge_end_0) return;
    long long r = (idx / n);
    long long c = (idx % n);
    double s = 0.0;
    {
        for (long long k = 0LL; k < n; k++) {
            s = (s + (a[((r * n) + k)] * b[((k * n) + c)]));
        }
    }
    out[idx] = s;
}

int main(void) {
    long long n = 2LL;
    static const double __qasida_lit_0[] = {1.0, 2.0, 3.0, 4.0};
    ForgeFloatArray a = forge_float_array_from(__qasida_lit_0, 4);
    static const double __qasida_lit_1[] = {5.0, 6.0, 7.0, 8.0};
    ForgeFloatArray b = forge_float_array_from(__qasida_lit_1, 4);
    static const double __qasida_lit_2[] = {0.0, 0.0, 0.0, 0.0};
    ForgeFloatArray out = forge_float_array_from(__qasida_lit_2, 4);
    {
        long long __forge_start_0 = 0LL;
        long long __forge_end_0 = (n * n);
        double *__forge_d_a_0 = NULL;
        FORGE_CUDA_CHECK(cudaMalloc((void **)&__forge_d_a_0, sizeof(double) * (a.len > 0 ? a.len : 1)));
        FORGE_CUDA_CHECK(cudaMemcpy(__forge_d_a_0, a.data, sizeof(double) * a.len, cudaMemcpyHostToDevice));
        double *__forge_d_b_0 = NULL;
        FORGE_CUDA_CHECK(cudaMalloc((void **)&__forge_d_b_0, sizeof(double) * (b.len > 0 ? b.len : 1)));
        FORGE_CUDA_CHECK(cudaMemcpy(__forge_d_b_0, b.data, sizeof(double) * b.len, cudaMemcpyHostToDevice));
        double *__forge_d_out_0 = NULL;
        FORGE_CUDA_CHECK(cudaMalloc((void **)&__forge_d_out_0, sizeof(double) * (out.len > 0 ? out.len : 1)));
        int __forge_blocks_0 = (int)(((__forge_end_0 - __forge_start_0) + 255) / 256);
        if (__forge_blocks_0 < 1) __forge_blocks_0 = 1;
        __forge_kernel_0<<<__forge_blocks_0, 256>>>(__forge_d_a_0, __forge_d_b_0, __forge_d_out_0, n, __forge_start_0, __forge_end_0);
        FORGE_CUDA_CHECK(cudaGetLastError());
        FORGE_CUDA_CHECK(cudaDeviceSynchronize());
        FORGE_CUDA_CHECK(cudaFree(__forge_d_a_0));
        FORGE_CUDA_CHECK(cudaFree(__forge_d_b_0));
        FORGE_CUDA_CHECK(cudaMemcpy(out.data, __forge_d_out_0, sizeof(double) * out.len, cudaMemcpyDeviceToHost));
        FORGE_CUDA_CHECK(cudaFree(__forge_d_out_0));
    }
    printf("%.17g", out.data[0LL]);
    printf("\n");
    printf("%.17g", out.data[1LL]);
    printf("\n");
    printf("%.17g", out.data[2LL]);
    printf("\n");
    printf("%.17g", out.data[3LL]);
    printf("\n");
    forge_float_array_free(a);
    forge_float_array_free(b);
    forge_float_array_free(out);
    return 0;
}
