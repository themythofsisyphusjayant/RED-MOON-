/* forge_cuda_stub.h — CPU stand-in for <cuda_runtime.h>.
 *
 * Lets an emitted .cu be compiled with plain gcc and run locally
 * (this VM has no GPU and no nvcc), so the emitted kernel logic
 * can be verified bit-exact against the CPU reference before the
 * hardware run on Kaggle.
 *
 * What it does:
 *   - cudaMalloc/cudaMemcpy/cudaFree/cudaGetLastError/
 *     cudaDeviceSynchronize/cudaGetErrorString: plain host
 *     implementations (device memory is just host memory).
 *   - The <<<blocks, threads>>> launch syntax is NOT valid C, so
 *     tools/simulate_cu.py rewrites each launch into a serial
 *     loop over thread indices before compiling (see that file).
 *     The globals below (threadIdx/blockIdx/blockDim/gridDim)
 *     are what the rewritten loop sets per thread.
 *   - Kernel functions are called as ordinary C functions.
 *
 * What it does NOT do: prove the program runs on a real GPU.
 * A stub run passing means the emitted logic is right; the
 * hardware run on Kaggle is the gate that proves the CUDA
 * toolchain accepts it and the T4 executes it. (The canned
 * kernels this backend replaces were proven on a T4 on 26 Oct
 * 2026, but this emitted .cu is new code.)
 *
 * Compile: gcc -ffp-contract=off -I tools <file>.cu -o <binary>
 * (the -ffp-contract=off matches nvcc -fmad=false: no fused
 * multiply-add, so results are bit-exact vs the CPU reference).
 */
#ifndef FORGE_CUDA_STUB_H
#define FORGE_CUDA_STUB_H

#include <stdlib.h>
#include <string.h>
#include <stdio.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    cudaSuccess = 0,
    cudaErrorMemoryAllocation = 2,
    cudaErrorInvalidValue = 11,
    cudaErrorInvalidMemcpyDirection = 21
} cudaError_t;

typedef enum {
    cudaMemcpyHostToHost = 0,
    cudaMemcpyHostToDevice = 1,
    cudaMemcpyDeviceToHost = 2,
    cudaMemcpyDeviceToDevice = 3,
    cudaMemcpyDefault = 4
} cudaMemcpyKind;

/* CUDA qualifiers are no-ops on the CPU: a __global__ kernel is
   just a C function the stub calls directly. */
#define __global__
#define __device__
#define __host__
#define __shared__
#define __constant__

/* Thread/block coordinates — set by the simulate_cu.py rewrite
   before each kernel call. */
typedef struct { unsigned int x, y, z; } forge_dim3;
extern forge_dim3 threadIdx;
extern forge_dim3 blockIdx;
extern forge_dim3 blockDim;
extern forge_dim3 gridDim;

static inline cudaError_t cudaMalloc(void **devPtr, size_t size) {
    *devPtr = malloc(size > 0 ? size : 1);
    return *devPtr ? cudaSuccess : cudaErrorMemoryAllocation;
}
static inline cudaError_t cudaFree(void *devPtr) {
    free(devPtr);
    return cudaSuccess;
}
static inline cudaError_t cudaMemcpy(void *dst, const void *src,
                                     size_t count, cudaMemcpyKind kind) {
    (void)kind;  /* the stub has one memory space */
    if (count > 0) memcpy(dst, src, count);
    return cudaSuccess;
}
static inline cudaError_t cudaGetLastError(void) { return cudaSuccess; }
static inline cudaError_t cudaDeviceSynchronize(void) { return cudaSuccess; }
static inline const char *cudaGetErrorString(cudaError_t error) {
    switch (error) {
        case cudaSuccess: return "no error";
        case cudaErrorMemoryAllocation: return "out of memory";
        case cudaErrorInvalidValue: return "invalid argument";
        case cudaErrorInvalidMemcpyDirection: return "invalid memcpy direction";
        default: return "unknown error";
    }
}

#ifdef __cplusplus
}
#endif

#endif /* FORGE_CUDA_STUB_H */
