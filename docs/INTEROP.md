# Interop toolkit (Top-500 #283–#293, #295, #296)

Qasida compiles to C and exposes `extern fn`, so every bridge
here is a generated C-ABI shim plus Qasida bindings, produced
by `tools/interop.py` from small signatures. Proof:
`tests/test_interop_v1.py` (49/49, both compilers, ASan clean).

Boundary facts: `extern fn f(x: int) -> int` is C
`int f(int)` (32-bit, zero-extended on return — negative
sentinels do not survive, use INT_MAX); a Qasida-defined
`fn f(x: int) -> int` is `long long f(long long)` under its
plain name; `float` is C `double`; `str` is `const char*`.
Pointers never cross as `int` — handle tables live in C.

| # | Bridge | Mechanism | Limit |
|---|--------|-----------|-------|
| 283 | C++ | `extern "C"` shim over namespaced class + Itanium mangler | mangler subset: no templates/const/ref |
| 284 | Python | embedded CPython (`libpython`), scalar/str results copied out | one interpreter, GIL held by caller thread |
| 285 | WASM component | `forge_lang/wit_component.py` encodes component-type bytes, decoder validates | type encoding only; no canonical-ABI lift of a core module yet |
| 286 | Node N-API | generated addon, arity/type checks, loaded by `node` | int/float args in v1 |
| 287 | Java JNI | generated Java class + JNI shim (`Java_pkg_Class_method`) | no JDK in dev env: compile-checked vs stub `jni.h`; run needs a JDK |
| 288 | Go | `//export` c-shared source + Qasida bindings | no Go toolchain in dev env: ABI proven via C stand-in; build needs Go |
| 289 | Safe wrappers | generated `.fg` wrappers check bounds/range before raw C call | wrapper kinds: bounded_copy, checked_int |
| 290 | Win32 | generated bindings + shim (real calls under `_WIN32`, stub elsewhere) | cannot run on Linux; compile-checked only |
| 291 | Objective-C | generated `.m` message-send wrappers + bindings | needs macOS/Foundation to build+run; codegen checked here |
| 292 | Stable ABI | versioned JSON manifest of exported symbols + drift checker (`abi-manifest`/`abi-check` CLI) | symbol-level, not type-level |
| 293 | Bit-exact floats | hi/lo int32 halves, memcpy only — NaN payloads, -0.0, denormals survive | — |
| 295 | Callback lifetimes | generation-stamped registry; stale token refused (INT_MAX), trampolines check liveness | arity ≤ 4 via registry args |
| 296 | dlopen | handle table over `dlopen`/`dlsym`, typed call helpers | helper shapes: f64→f64, (i32,i32)→i32 |

Example (dlopen, #296):

```qasida
extern fn dl_open(path: str) -> int;
extern fn dl_sym(lib: int, name: str) -> int;
extern fn dl_call_f64(sym: int, x: float) -> float;

fn main() -> int {
    let lib: int = dl_open("libm.so.6");
    let cos_fn: int = dl_sym(lib, "cos");
    println(dl_call_f64(cos_fn, 0.0));  // 1
    return 0;
}
```
