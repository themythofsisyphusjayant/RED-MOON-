# C FFI and BLAS Acceleration

Qasida compiles to C, so calling native C libraries uses `extern fn` declarations plus standard linker flags (`-l`, `-L`, `-I`) on `qasida build` and `qasida run`.

## Calling a C Library

Given a C library `libmathx.so` exposing:

```c
#include <stdint.h>
int64_t add_mul(int64_t a, int64_t b, int64_t k) {
    return (a + b) * k;
}
```

Declare and call it from Qasida:

```qasida
extern fn add_mul(a: int, b: int, k: int) -> int;

fn main() -> int {
    println(add_mul(3, 4, 6));
    return 0;
}
```

Build or run with linker flags (long forms `--link`, `--lib-dir`, `--include-dir` are also supported):

```sh
qasida build main.fg -o main -L ./lib -l mathx
LD_LIBRARY_PATH=./lib ./main

qasida run -L ./lib -l mathx main.fg
```

> **Note:** Invocations passing `-l`, `-L`, `-I`, or `--blas` automatically route through the Python compiler driver.

## Opt-in BLAS (`--blas` / `QASIDA_BLAS=1`)

By default, Qasida binaries have zero BLAS runtime dependency and use the built-in multi-threaded `forge_parallel_matmul`. To accelerate `parallel_matmul` using system CBLAS (`cblas_dgemm` from OpenBLAS or reference `libblas.so.3`):

```sh
qasida build matmul.fg -o matmul --blas
qasida run --blas matmul.fg
# or via environment:
QASIDA_BLAS=1 qasida run matmul.fg
```

The BLAS shim preserves dimension and buffer-length bounds checks before calling `cblas_dgemm` (row-major, `CblasNoTrans`).

## Safety Boundaries

- `extern fn` calls are outside Qasida's memory and overflow checks; the checker conservatively widens their inferred effect to `unconfined` and capability set to all six IO domains.
- Pass `--mode safe` (default) while validating FFI wrappers, and keep unsafe C surface area minimal.
