# Debugging and Static Inspection

## Source-Level Debugging (`--debug`)

Compile with `--debug` to emit `#line` directives and build with `-g` so `gdb` / `lldb` step directly through `.fg` source:

```sh
qasida build program.fg -o program --debug
gdb ./program
```

Generated C locals keep the `.fg` variable names, so `print myvar` in `gdb` works directly.

## Leak Hunting with Allocation Counters

```qasida
println("allocs", arr_alloc_count(), "frees", arr_free_count());
```

If allocations climb across loop iterations while frees stay flat, something created inside the loop is never freed.

## Print Tracing

`println` is the everyday tool. Stdout is fully buffered when piped, so for a crashing binary run:

```sh
qasida build program.fg -o program
script -qec "stdbuf -o0 -e0 ./program"
```

## Safe-Mode Checks

Safe mode (the default) aborts on out-of-bounds access, integer overflow, division by zero, and contract/invariant violations with a message naming the failure kind and (for contracts/invariants) counterexample atom values.

## Static Check Dumps

`qasida check` exposes compiler-verified metadata for contracts, effects, capabilities, assurance levels, error sets, and tail calls:

```sh
qasida check program.fg --dump-contracts
qasida check program.fg --dump-effects
qasida check program.fg --dump-capabilities
qasida check program.fg --dump-assurance
qasida check program.fg --dump-error-sets
qasida check program.fg --dump-tail-calls
```

## Generated API Docs (`qasida doc`)

```sh
qasida doc forge_lang/stdlib/slice.fg
qasida doc forge_lang/stdlib/slice.fg --format json
```

## Compiler Proof Diagnostics

The loop-proof and hoisting pass (`forge_lang/loopproof.py`) stays total for end-user builds (on internal errors, runtime checks remain in place). For compiler development and CI:

```sh
# Log any internal proof-pass exception to stderr
QASIDA_DEBUG_PROOFS=1 python3 forge.py --python build program.fg

# Fail loudly on any internal proof-pass exception
QASIDA_STRICT_PROOFS=1 python3 forge.py --python test
```

## Build Cache Troubleshooting

The hosted compiler caches emitted C under `/tmp/qasida_cache/` keyed by compiler version and epoch (currently `step6k`). After rebuilding the hosted binary manually, clear stale cache entries:

```sh
rm -rf /tmp/qasida_cache
```
