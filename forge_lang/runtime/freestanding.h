#include <stdint.h>
#include <stdbool.h>

typedef struct { int64_t *data; int64_t len; int64_t cap; int64_t *ref; } ForgeIntArray;
typedef struct { double *data; int64_t len; int64_t cap; int64_t *ref; } ForgeFloatArray;
typedef struct { bool *data; int64_t len; int64_t cap; int64_t *ref; } ForgeBoolArray;
typedef struct { char **data; int64_t len; int64_t cap; int64_t *ref; } ForgeStrArray;

/* Closures (Top-500 #101): same env header as the hosted header
   (int64_t spelling here); freestanding fn values are always
   NULL-env (lambdas are rejected), so inc/free are no-ops — but
   the helpers must exist for the emitted C to link. */
typedef struct { int64_t ref; void (*drop)(void *); } ForgeClosureEnv;
static void forge_closure_inc(void *env) { if (env) ((ForgeClosureEnv *)env)->ref++; }
static void forge_closure_release(void *env) { if (env) { ForgeClosureEnv *h = (ForgeClosureEnv *)env; if (--(h->ref) == 0 && h->drop) h->drop(env); } }

/* Crash codes (Top-500 #60): same numbering as the hosted
   header (FORGE_FAIL_OTHER 0, USER 1, ASSERT 2, F2I 3,
   OVERFLOW 4, DIVZERO 5, BOUNDS 6, OOM 7). */
#define FORGE_FAIL_OTHER 0
#define FORGE_FAIL_USER 1
#define FORGE_FAIL_ASSERT 2
#define FORGE_FAIL_F2I 3
#define FORGE_FAIL_OVERFLOW 4
#define FORGE_FAIL_DIVZERO 5
#define FORGE_FAIL_BOUNDS 6
#define FORGE_FAIL_OOM 7
#define FORGE_FAIL_CONTRACT 8
/* Contracts v1: blame message for the clause being evaluated;
   a fault inside the clause reports as that contract failure
   (code 8 to the crash hook). */
#ifdef FORGE_CONTRACTS
static const char *forge_contract_ctx = NULL;
#endif
/* Counterexample errors v1: runtime blame values. Codegen
   builds the blame message in this buffer before evaluating
   the clause (forge_contract_ctx points at it, so a fault
   inside the clause reports the values too): the static
   blame string plus " [atom = value, ...]" for the clause's
   atoms. Ints/bools/floats in full, arrays as len(...) only
   (never dumped), strings as the first 32 chars (non-
   printable/quote/backslash shown as '?') with "..." and
   the total length when longer. Manual formatting (no
   snprintf) so native and freestanding spell values
   identically; float spelling is decimal with up to 6
   fractional digits (trailing zeros trimmed), scientific
   outside [0.0001, 1e15). The buffer truncates silently at
   1023 chars. Fast mode emits none of this. */
#ifdef FORGE_CONTRACTS
static char forge_blame_buf[1024];
static int forge_blame_len = 0;
static int forge_blame_count = 0;
static void forge_blame_putc(char c) {
    if (forge_blame_len < 1023) {
        forge_blame_buf[forge_blame_len++] = c;
        forge_blame_buf[forge_blame_len] = '\0';
    }
}
static void forge_blame_puts(const char *s) {
    while (*s) forge_blame_putc(*s++);
}
static void forge_blame_reset(const char *msg) {
    forge_blame_len = 0;
    forge_blame_count = 0;
    forge_blame_buf[0] = '\0';
    forge_blame_puts(msg);
}
static void forge_blame_sep(const char *label) {
    forge_blame_puts(forge_blame_count ? ", " : " [");
    forge_blame_count++;
    forge_blame_puts(label);
    forge_blame_puts(" = ");
}
static void forge_blame_done(void) {
    if (forge_blame_count) forge_blame_putc(']');
}
static void forge_blame_uint(unsigned int64_t v) {
    char tmp[24];
    int n = 0;
    if (v == 0) { forge_blame_putc('0'); return; }
    while (v) { tmp[n++] = (char)('0' + (v % 10)); v /= 10; }
    while (n) forge_blame_putc(tmp[--n]);
}
static void forge_blame_int(const char *label, int64_t v) {
    forge_blame_sep(label);
    if (v < 0) {
        forge_blame_putc('-');
        forge_blame_uint((uint64_t)(-(v + 1)) + 1);
    } else {
        forge_blame_uint((uint64_t)v);
    }
}
static void forge_blame_bool(const char *label, int v) {
    forge_blame_sep(label);
    forge_blame_puts(v ? "true" : "false");
}
static void forge_blame_frac6(int64_t frac) {
    char tmp[8];
    int i;
    if (!frac) return;
    forge_blame_putc('.');
    for (i = 5; i >= 0; i--) { tmp[i] = (char)('0' + (frac % 10)); frac /= 10; }
    tmp[6] = '\0';
    for (i = 5; i > 0 && tmp[i] == '0'; i--) tmp[i] = '\0';
    forge_blame_puts(tmp);
}
static void forge_blame_float(const char *label, double v) {
    double a;
    forge_blame_sep(label);
    if (v != v) { forge_blame_puts("nan"); return; }
    if (v > 1.7976931348623157e308) { forge_blame_puts("inf"); return; }
    if (v < -1.7976931348623157e308) { forge_blame_puts("-inf"); return; }
    if (v < 0) { forge_blame_putc('-'); a = -v; } else { a = v; }
    if (a == 0) { forge_blame_putc('0'); return; }
    if (a >= 1e15 || a < 0.0001) {
        int e = 0;
        int64_t ip, frac;
        while (a >= 10) { a /= 10; e++; }
        while (a < 1) { a *= 10; e--; }
        ip = (int64_t)a;
        frac = (int64_t)((a - (double)ip) * 1000000 + 0.5);
        if (frac >= 1000000) { ip++; frac = 0; }
        if (ip >= 10) { ip = 1; e++; }
        forge_blame_uint((uint64_t)ip);
        forge_blame_frac6(frac);
        forge_blame_putc('e');
        forge_blame_putc(e < 0 ? '-' : '+');
        if (e < 0) e = -e;
        if (e < 10) forge_blame_putc('0');
        forge_blame_uint((uint64_t)e);
        return;
    }
    {
        int64_t ip = (int64_t)a;
        int64_t frac = (int64_t)((a - (double)ip) * 1000000 + 0.5);
        if (frac >= 1000000) { ip++; frac = 0; }
        forge_blame_uint((uint64_t)ip);
        forge_blame_frac6(frac);
    }
}
static void forge_blame_str(const char *label, const char *s) {
    int64_t n = 0, i;
    forge_blame_sep(label);
    if (!s) s = "";
    while (s[n]) n++;
    forge_blame_putc('"');
    for (i = 0; i < n && i < 32; i++) {
        char c = s[i];
        if (c < 32 || c > 126 || c == '"' || c == '\\') c = '?';
        forge_blame_putc(c);
    }
    if (n > 32) {
        forge_blame_puts("...\" (len ");
        forge_blame_uint((uint64_t)n);
        forge_blame_putc(')');
    } else {
        forge_blame_putc('"');
    }
}
#endif

/* Top-500 #60 (stage C): native freestanding crash dump. Only
   the registers that survive a C call can be captured: the
   callee-saved rbx/rbp/r12-r15, rsp, and the return address as
   rip (via __builtin_return_address(0)). The caller-saved
   registers (rax/rcx/rdx/rsi/rdi/r8-r11) are gone before
   forge_fail runs, so the format carries a `partial` marker
   line — nobody may mistake this for a full dump. The dump goes
   to fd 2 via a raw write syscall (nr 1): visible under Linux,
   invisible on bare metal. Pinned transcript:
       qasida: crash: <msg>
       partial
       rip 0x<16 lowercase hex>
       rbx 0x<16>  rbp 0x<16>  r12 0x<16>  r13 0x<16>
       r14 0x<16>  r15 0x<16>  rsp 0x<16>
   rip is the return address at the fail handler: for a direct
   fail()/assert() it is the instruction after the fail call
   (the fail site); for a runtime fault it is inside the helper
   that detected it (e.g. forge_add). rsp is forge_fail's stack
   pointer at the snapshot. The formatter lives in every
   freestanding binary (forge_fail is in this header), failed
   or not — the .text cost is measured in the #60 slice. */
/* Top-500 #60 (stage B): the freestanding crash hook. A program
   may define `fn crash_handler(code: int, pc: int)` (validated
   by the checker: exactly that signature, freestanding only).
   The weak declaration resolves to NULL when the program defines
   no hook, so forge_fail calls it only when present. The hook
   runs AFTER the snapshot and BEFORE the dump print, so the
   dumped registers are the failure's own; it receives the
   failure code (FORGE_FAIL_* above) and the return address at
   the fail handler as plain ints. The hook must not fail()
   itself (the checker rejects that — it would recurse). */
__attribute__((weak)) void crash_handler(long long code, long long pc);
static void forge_crash_write(const char *buf, unsigned long len) {
    /* The return value is an "=a" output tied to the "0" input:
       syscall overwrites rax with its return value, so rax must
       be an output (not a plain input) or the compiler reuses
       the stale 1 across repeated writes and the second write
       executes the wrong syscall number. */
    long ret;
    __asm__ volatile ("syscall" : "=a" (ret) : "0" (1L), "D" (2L), "S" (buf), "d" (len) : "rcx", "r11", "memory");
    (void)ret;
}
static void forge_crash_hex(unsigned long v, char *out) {
    static const char digits[] = "0123456789abcdef";
    int i;
    for (i = 0; i < 16; i++) {
        out[i] = digits[(v >> (60 - 4 * i)) & 0xf];
    }
}
static void forge_crash_line(const char *label, unsigned long v) {
    char buf[32];
    int i = 0;
    buf[i++] = ' ';
    while (*label) buf[i++] = *label++;
    buf[i++] = ' ';
    buf[i++] = '0';
    buf[i++] = 'x';
    forge_crash_hex(v, buf + i);
    i += 16;
    buf[i++] = '\n';
    forge_crash_write(buf, (unsigned long)i);
}
static void forge_crash_msg(const char *msg) {
    unsigned long n = 0;
    forge_crash_write("qasida: crash: ", 15);
    while (msg[n]) n++;
    forge_crash_write(msg, n);
    forge_crash_write("\npartial\n", 9);
}
static __attribute__((noinline)) void forge_fail(const char *msg, int code) {
    /* noinline: rip must be the return address into the *caller*
       (the fail site for a direct fail(), inside the helper for
       a runtime fault). If forge_fail were inlined, rip would be
       the return address of the inlining function instead. */
#ifdef FORGE_CONTRACTS
    if (forge_contract_ctx) {
        msg = forge_contract_ctx;
        code = FORGE_FAIL_CONTRACT;
    }
#endif
    unsigned long snap[8];
    /* Snapshot the surviving registers into memory. Memory
       outputs (not register outputs) so the compiler cannot
       assign one output to a register another mov then reads.
       snap[0]=rbx, [1]=rbp, [2]=r12, [3]=r13, [4]=r14, [5]=r15,
       [6]=rsp, [7]=rip (return address, filled in below). The
       movs only read the registers; nothing here clobbers them. */
    __asm__ volatile (
        "movq %%rbx, %0\n\t"
        "movq %%rbp, %1\n\t"
        "movq %%r12, %2\n\t"
        "movq %%r13, %3\n\t"
        "movq %%r14, %4\n\t"
        "movq %%r15, %5\n\t"
        "movq %%rsp, %6\n\t"
        : "=m" (snap[0]), "=m" (snap[1]), "=m" (snap[2]), "=m" (snap[3]),
          "=m" (snap[4]), "=m" (snap[5]), "=m" (snap[6])
        :
        : "memory");
    snap[7] = (unsigned long)__builtin_return_address(0);
    /* Stage B: call the user hook (if defined) after the snapshot
       and before the dump. The weak declaration is NULL when the
       program defines no hook. */
    if (crash_handler) crash_handler((long long)code, (long long)snap[7]);
    forge_crash_msg(msg);
    forge_crash_line("rip", snap[7]);
    forge_crash_line("rbx", snap[0]);
    forge_crash_line("rbp", snap[1]);
    forge_crash_line("r12", snap[2]);
    forge_crash_line("r13", snap[3]);
    forge_crash_line("r14", snap[4]);
    forge_crash_line("r15", snap[5]);
    forge_crash_line("rsp", snap[6]);
    for (;;) {}
}
static int64_t forge_add(int64_t a, int64_t b) {
    int64_t r;
    if (__builtin_add_overflow(a, b, &r)) forge_fail("integer overflow", FORGE_FAIL_OVERFLOW);
    return r;
}
static int64_t forge_sub(int64_t a, int64_t b) {
    int64_t r;
    if (__builtin_sub_overflow(a, b, &r)) forge_fail("integer overflow", FORGE_FAIL_OVERFLOW);
    return r;
}
static int64_t forge_mul(int64_t a, int64_t b) {
    int64_t r;
    if (__builtin_mul_overflow(a, b, &r)) forge_fail("integer overflow", FORGE_FAIL_OVERFLOW);
    return r;
}
static int64_t forge_neg(int64_t a) {
    if (a == (-9223372036854775807LL - 1)) forge_fail("integer overflow", FORGE_FAIL_OVERFLOW);
    return -a;
}
static int64_t forge_div(int64_t a, int64_t b) {
    if (b == 0) forge_fail("division by zero", FORGE_FAIL_DIVZERO);
    if (a == (-9223372036854775807LL - 1) && b == -1) forge_fail("integer overflow", FORGE_FAIL_OVERFLOW);
    return a / b;
}
static int64_t forge_mod(int64_t a, int64_t b) {
    if (b == 0) forge_fail("division by zero", FORGE_FAIL_DIVZERO);
    if (a == (-9223372036854775807LL - 1) && b == -1) return 0;
    return a % b;
}
/* Trap locations: the freestanding crash dump has no
   file:line channel, so the _loc variants keep the message
   and code and drop the location (native prints it). */
static void forge_fail_loc(const char *msg, int code, const char *file, int line) {
    (void)file; (void)line;
    forge_fail(msg, code);
}
static void forge_fail_oob_loc(const char *kind, long long index, long long len, const char *file, int line) {
    (void)index; (void)len; (void)file; (void)line;
    forge_fail(kind[0] == 's' ? "string index out of bounds" : "array index out of bounds", FORGE_FAIL_BOUNDS);
}
static int64_t forge_add_loc(int64_t a, int64_t b, const char *file, int line) {
    int64_t r;
    if (__builtin_add_overflow(a, b, &r)) forge_fail_loc("integer overflow", FORGE_FAIL_OVERFLOW, file, line);
    return r;
}
static int64_t forge_sub_loc(int64_t a, int64_t b, const char *file, int line) {
    int64_t r;
    if (__builtin_sub_overflow(a, b, &r)) forge_fail_loc("integer overflow", FORGE_FAIL_OVERFLOW, file, line);
    return r;
}
static int64_t forge_mul_loc(int64_t a, int64_t b, const char *file, int line) {
    int64_t r;
    if (__builtin_mul_overflow(a, b, &r)) forge_fail_loc("integer overflow", FORGE_FAIL_OVERFLOW, file, line);
    return r;
}
static int64_t forge_neg_loc(int64_t a, const char *file, int line) {
    if (a == (-9223372036854775807LL - 1)) forge_fail_loc("integer overflow", FORGE_FAIL_OVERFLOW, file, line);
    return -a;
}
static int64_t forge_div_loc(int64_t a, int64_t b, const char *file, int line) {
    if (b == 0) forge_fail_loc("division by zero", FORGE_FAIL_DIVZERO, file, line);
    if (a == (-9223372036854775807LL - 1) && b == -1) forge_fail_loc("integer overflow", FORGE_FAIL_OVERFLOW, file, line);
    return a / b;
}
static int64_t forge_mod_loc(int64_t a, int64_t b, const char *file, int line) {
    if (b == 0) forge_fail_loc("division by zero", FORGE_FAIL_DIVZERO, file, line);
    if (a == (-9223372036854775807LL - 1) && b == -1) return 0;
    return a % b;
}
static int64_t forge_peek32(int64_t addr) {
    return (int64_t)(*(volatile uint32_t *)(uintptr_t)addr);
}
static int64_t forge_poke32(int64_t addr, int64_t val) {
    *(volatile uint32_t *)(uintptr_t)addr = (uint32_t)val;
    return val;
}

