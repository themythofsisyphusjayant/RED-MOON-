#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#ifdef __APPLE__
/* macOS ucontext.h requires _XOPEN_SOURCE (deep-recursion handler). */
#ifndef _XOPEN_SOURCE
#define _XOPEN_SOURCE 700
#endif
#endif
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>
#include <stdint.h>
#include <math.h>
#include <pthread.h>
#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
#include <sys/types.h>
#include <process.h>
#else
#include <sys/socket.h>
#include <netdb.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <unistd.h>
#endif
#if (!defined(_WIN32) && !defined(FORGE_NO_OPENSSL)) || defined(FORGE_HAVE_OPENSSL)
#include <openssl/ssl.h>
#include <openssl/err.h>
#endif
#include <time.h>
#include <errno.h>
#include <setjmp.h>
#if !defined(_WIN32) && !defined(FORGE_NO_SEGV_HANDLER)
/* Deep recursion must fail readably, not segfault silently
   (external review, 28 Dec 2026). A SIGSEGV handler on an
   alternate stack distinguishes stack overflow (fault address
   near the stack pointer) from a genuine wild access:
   overflow prints a readable error and exits 1; anything else
   re-raises with the default handler so real bugs still crash
   visibly. The window extends above sp as well as below it:
   a frame larger than the remaining stack (the hosted
   compiler's cg_gen_call frame is over 2 MB at -O0) moves sp
   below the guard page in one `sub`, so the first faulting
   write lands a few KB ABOVE sp, not below it — the old
   addr < sp test missed exactly that case and the process
   died with a silent 139 (fuzz seed 189, 30 Dec 2026).
   Opt out with -DFORGE_NO_SEGV_HANDLER. */
#include <signal.h>
#include <ucontext.h>
static char forge_segv_altstack[65536];
static void forge_segv_handler(int sig, siginfo_t *info, void *uctx) {
    (void)sig;
    uintptr_t addr = (uintptr_t)(info ? info->si_addr : NULL);
    uintptr_t sp = 0;
#if defined(__APPLE__) && defined(__x86_64__)
    sp = (uintptr_t)((ucontext_t *)uctx)->uc_mcontext->__ss.__rsp;
#elif defined(__APPLE__) && defined(__arm64__)
    sp = (uintptr_t)((ucontext_t *)uctx)->uc_mcontext->__ss.__sp;
#elif defined(__x86_64__)
#if defined(__USE_GNU) || defined(REG_RSP)
    sp = (uintptr_t)((ucontext_t *)uctx)->uc_mcontext.gregs[REG_RSP];
#else
    /* _GNU_SOURCE above only takes effect if native.h is the
       first header included. When a translation unit includes
       system headers first (tests/test_runtime_c_v1.py does),
       glibc's features.h is already locked in and REG_RSP --
       a __USE_GNU enum constant, not a macro, so it cannot be
       #ifndef-tested -- is undeclared. The x86-64 gregset
       index of RSP is 15 in the kernel ucontext layout that
       glibc and musl both expose, so use it directly. */
    sp = (uintptr_t)((ucontext_t *)uctx)->uc_mcontext.gregs[15];
#endif
#elif defined(__aarch64__)
    sp = (uintptr_t)((ucontext_t *)uctx)->uc_mcontext.sp;
#endif
    if (sp && addr + (uintptr_t)64 * 1024 * 1024 >= sp
            && addr < sp + (uintptr_t)64 * 1024 * 1024) {
        const char msg[] = "qasida: runtime error: stack overflow "
            "(recursion too deep)\n";
        ssize_t w = write(2, msg, sizeof(msg) - 1);
        (void)w;
        _exit(1);
    }
    signal(SIGSEGV, SIG_DFL);
    raise(SIGSEGV);
    _exit(139);
}
__attribute__((constructor))
static void forge_install_segv_handler(void) {
    stack_t ss;
    ss.ss_sp = forge_segv_altstack;
    ss.ss_size = sizeof(forge_segv_altstack);
    ss.ss_flags = 0;
    if (sigaltstack(&ss, NULL) != 0) return;
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_sigaction = forge_segv_handler;
    sa.sa_flags = SA_SIGINFO | SA_ONSTACK;
    sigemptyset(&sa.sa_mask);
    sigaction(SIGSEGV, &sa, NULL);
}
#endif
#ifndef _WIN32
#include <sys/wait.h>
#include <sys/stat.h>
#include <sys/resource.h>
#include <dirent.h>
#endif

/* Big-stack main (30 Dec 2026): the hosted compiler's recursive
   check/infer/codegen walk needs well over the default 8 MB main
   thread stack on Linux/macOS (nested loops with an inner `if`,
   or importing strings.fg/stats.fg, segfaulted at ulimit -s 8192
   and passed at 12288). Codegen therefore emits the program entry
   as forge_qasida_main plus a thin C main that runs it on a
   dedicated thread with a 1 GB stack (virtual; pages commit on
   use), which behaves the same on Linux, macOS and MinGW.
   256 MB was not enough for the hosted compiler itself: its
   recursive codegen walk spends ~3.5 MB of stack per nesting
   level of a call expression at -O0 (cg_gen_expr ~1.2 MB +
   cg_gen_call ~2.2 MB frames, HCodegen threaded by value), so
   a valid program with calls nested 75 deep — fuzz seed 189
   nests 85 — overflowed and segfaulted while the Python
   compiler ran it fine. 1 GB raises that ceiling ~4x.
   RLIMIT_STACK is also raised best-effort so the initial thread
   and any child processes inherit the larger limit. If a
   platform refuses the full stack size, the size is quartered
   and retried down to 16 MB before falling back to running
   inline, so a huge virtual reservation can never make things
   worse than the old fixed size.
   Override the size with -DFORGE_MAIN_STACK_BYTES=<bytes>. */
#ifndef FORGE_MAIN_STACK_BYTES
#define FORGE_MAIN_STACK_BYTES ((size_t)1024 * 1024 * 1024)
#endif
/* Small-block cache ownership (gate fix L, 2 Jan 2027): the
   array ref-cell and small-string caches further down are
   unsynchronized freelists, so exactly one thread may touch
   them. That thread is identified positively, never by
   elimination: forge_run_main claims ownership for the
   thread that runs the program entry (its big-stack worker,
   or the caller on the inline fallback) with one atomic
   compare-exchange, and releases it when the entry returns.
   Every other thread -- a spawned task, a raw pthread_create
   or FFI thread that never went through a spawn API, a
   second concurrent forge_run_main -- sees
   forge_cache_owner == 0 and keeps the plain malloc/free
   path. The previous test (forge_in_task == 0) named the
   main thread by elimination, so a raw thread was mistaken
   for it and raced the freelists. A nested forge_run_main
   on the owner thread keeps the outer claim (claim returns
   0, release is then a no-op); a sequential later run
   reclaims. After a fork from a non-owner thread the claim
   stays taken in the child and the caches simply stay off:
   a performance loss, never a race. */
static int forge_cache_claimed = 0;
static _Thread_local int forge_cache_owner = 0;
static int forge_cache_claim(void) {
    if (forge_cache_owner) return 0;
    int expected = 0;
    if (__atomic_compare_exchange_n(&forge_cache_claimed,
            &expected, 1, 0, __ATOMIC_ACQ_REL,
            __ATOMIC_ACQUIRE)) {
        forge_cache_owner = 1;
        return 1;
    }
    return 0;
}
static void forge_cache_release(int claimed) {
    if (!claimed) return;
    forge_cache_owner = 0;
    __atomic_store_n(&forge_cache_claimed, 0,
                     __ATOMIC_RELEASE);
}
typedef int (*ForgeMainFn)(int, char **);
typedef struct {
    ForgeMainFn fn;
    int argc;
    char **argv;
    int rc;
} ForgeMainArgs;
static void *forge_main_thread(void *p) {
    ForgeMainArgs *a = (ForgeMainArgs *)p;
#if !defined(_WIN32) && !defined(FORGE_NO_SEGV_HANDLER)
    /* sigaltstack is per-thread: reinstall so a genuine overflow
       on this thread still reports readably. */
    forge_install_segv_handler();
#endif
    int claimed = forge_cache_claim();
    a->rc = a->fn(a->argc, a->argv);
    forge_cache_release(claimed);
    return NULL;
}
static int forge_run_main(ForgeMainFn fn, int argc, char **argv) {
#ifndef _WIN32
    struct rlimit rl;
    if (getrlimit(RLIMIT_STACK, &rl) == 0
            && rl.rlim_cur < (rlim_t)FORGE_MAIN_STACK_BYTES) {
        rl.rlim_cur = (rlim_t)FORGE_MAIN_STACK_BYTES;
        if (rl.rlim_max != RLIM_INFINITY && rl.rlim_cur > rl.rlim_max)
            rl.rlim_cur = rl.rlim_max;
        (void)setrlimit(RLIMIT_STACK, &rl);
    }
#endif
    ForgeMainArgs a;
    a.fn = fn;
    a.argc = argc;
    a.argv = argv;
    a.rc = 0;
    /* Fallback ladder: try the full size, quartering down to
       16 MB, before running inline on the caller's stack. */
    size_t stack_bytes = FORGE_MAIN_STACK_BYTES;
    for (;;) {
        pthread_attr_t attr;
        if (pthread_attr_init(&attr) != 0) break;
        int ok = pthread_attr_setstacksize(&attr, stack_bytes) == 0;
        pthread_t th;
        if (ok && pthread_create(&th, &attr, forge_main_thread,
                                 &a) == 0) {
            pthread_attr_destroy(&attr);
            pthread_join(th, NULL);
            return a.rc;
        }
        pthread_attr_destroy(&attr);
        if (stack_bytes <= (size_t)16 * 1024 * 1024) break;
        stack_bytes /= 4;
    }
    int claimed = forge_cache_claim();
    int rc = fn(argc, argv);
    forge_cache_release(claimed);
    return rc;
}

static void forge_free_str_slow(char *p);
/* Crash codes (Top-500 #60): the failure kind threaded through
   forge_fail. 0 is every other runtime failure (I/O, mmap,
   parse, ...); 1/2 are user fail()/assert() (freestanding
   lowerings only — hosted fail()/assert() print directly);
   3 is a float->int cast out of range; 4/5/6/7 are the checked-
   arithmetic and OOM faults. The freestanding hook receives
   the code; the hosted forge_fail ignores it. */
#define FORGE_FAIL_OTHER 0
#define FORGE_FAIL_USER 1
#define FORGE_FAIL_ASSERT 2
#define FORGE_FAIL_F2I 3
#define FORGE_FAIL_OVERFLOW 4
#define FORGE_FAIL_DIVZERO 5
#define FORGE_FAIL_BOUNDS 6
#define FORGE_FAIL_OOM 7
#define FORGE_FAIL_CONTRACT 8
/* Contracts v1: while a requires/ensures clause is being
   evaluated, this points at the blame message. Any forge_fail
   inside the clause (bounds, div-zero, overflow) is reported as
   that contract failure, never as the inner fault and never
   caught by try_call (forge_fail ignores the handler stack). */
#ifdef FORGE_CONTRACTS
static __thread const char *forge_contract_ctx = NULL;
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
static __thread char forge_blame_buf[1024];
static __thread int forge_blame_len = 0;
static __thread int forge_blame_count = 0;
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
static void forge_blame_uint(unsigned long long v) {
    char tmp[24];
    int n = 0;
    if (v == 0) { forge_blame_putc('0'); return; }
    while (v) { tmp[n++] = (char)('0' + (v % 10)); v /= 10; }
    while (n) forge_blame_putc(tmp[--n]);
}
static void forge_blame_int(const char *label, long long v) {
    forge_blame_sep(label);
    if (v < 0) {
        forge_blame_putc('-');
        forge_blame_uint((unsigned long long)(-(v + 1)) + 1);
    } else {
        forge_blame_uint((unsigned long long)v);
    }
}
static void forge_blame_bool(const char *label, int v) {
    forge_blame_sep(label);
    forge_blame_puts(v ? "true" : "false");
}
static void forge_blame_frac6(long long frac) {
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
        long long ip, frac;
        while (a >= 10) { a /= 10; e++; }
        while (a < 1) { a *= 10; e--; }
        ip = (long long)a;
        frac = (long long)((a - (double)ip) * 1000000 + 0.5);
        if (frac >= 1000000) { ip++; frac = 0; }
        if (ip >= 10) { ip = 1; e++; }
        forge_blame_uint((unsigned long long)ip);
        forge_blame_frac6(frac);
        forge_blame_putc('e');
        forge_blame_putc(e < 0 ? '-' : '+');
        if (e < 0) e = -e;
        if (e < 10) forge_blame_putc('0');
        forge_blame_uint((unsigned long long)e);
        return;
    }
    {
        long long ip = (long long)a;
        long long frac = (long long)((a - (double)ip) * 1000000 + 0.5);
        if (frac >= 1000000) { ip++; frac = 0; }
        forge_blame_uint((unsigned long long)ip);
        forge_blame_frac6(frac);
    }
}
static void forge_blame_str(const char *label, const char *s) {
    long long n = 0, i;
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
        forge_blame_uint((unsigned long long)n);
        forge_blame_putc(')');
    } else {
        forge_blame_putc('"');
    }
}
#endif
/* forge_fail never returns (it prints and exits): telling the C
   compiler lets it lay every check's failure branch out of line
   (cold) instead of assuming control comes back. FORGE_UNLIKELY
   marks the same failure branches for branch layout. Both are
   no-ops on compilers without the attributes/builtin. */
#if defined(__GNUC__) || defined(__clang__)
#define FORGE_NORETURN_COLD __attribute__((noreturn, cold))
#define FORGE_UNLIKELY(x) __builtin_expect(!!(x), 0)
#define FORGE_LIKELY(x) __builtin_expect(!!(x), 1)
#define FORGE_ALWAYS_INLINE __attribute__((always_inline)) inline
#else
#define FORGE_NORETURN_COLD
#define FORGE_UNLIKELY(x) (x)
#define FORGE_LIKELY(x) (x)
#define FORGE_ALWAYS_INLINE inline
#endif
FORGE_NORETURN_COLD static void forge_fail(const char *msg, int code);
/* Trap locations: codegen passes the trap site's source
   file (basename, so both compilers spell it identically)
   and line to the _loc variants for div-zero / overflow /
   bounds / parse traps. forge_fail_oob_loc also carries the
   offending index and length. Safe-mode traps still exit 1;
   fast mode emits none of these calls. */
FORGE_NORETURN_COLD static void forge_fail_loc(const char *msg, int code, const char *file, int line);
FORGE_NORETURN_COLD static void forge_fail_oob_loc(const char *kind, long long index, long long len, const char *file, int line);
/* Socket portability: Winsock sockets are 64-bit SOCKET handles, not
   ints; INVALID_SOCKET is not -1; close() is closesocket(); and
   WSAStartup must run before any socket call. POSIX builds keep the
   plain int fd path. */
#ifdef _WIN32
typedef SOCKET forge_sock_t;
#define FORGE_SOCK_INVALID INVALID_SOCKET
static int forge_sock_started = 0;
static void forge_sock_init(void) {
    if (!forge_sock_started) {
        WSADATA wsa;
        if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) forge_fail("WSAStartup failed", FORGE_FAIL_OTHER);
        forge_sock_started = 1;
    }
}
static void forge_sock_close(forge_sock_t s) { closesocket(s); }
#else
typedef int forge_sock_t;
#define FORGE_SOCK_INVALID (-1)
static void forge_sock_init(void) {}
static void forge_sock_close(forge_sock_t s) { close(s); }
#endif
typedef struct { long long *data; long long len; long long cap; long long *ref; } ForgeIntArray;
typedef struct { double *data; long long len; long long cap; long long *ref; } ForgeFloatArray;
typedef struct { bool *data; long long len; long long cap; long long *ref; } ForgeBoolArray;
typedef struct { char **data; long long len; long long cap; long long *ref; } ForgeStrArray;
/* Weak-table mutex (audit item A): serializes weak_new /
   weak_upgrade / weak_sync / the last drop of an [int] array, and
   the table itself. Declared here because forge_int_array_free
   (below) takes it on the last drop. */
static pthread_mutex_t forge_weak_mu = PTHREAD_MUTEX_INITIALIZER;
/* Live weak-entry count (perf slice, 30 Dec 2026): incremented at
   the very start of forge_weak_register (before the mutex, so a
   registration in progress is already visible) and decremented
   exactly once per entry in forge_weak_dead_locked, at the
   alive->dead transition under the mutex. forge_weak_sync reads
   it on every [int] push: when it is 0 there is no live weak
   entry and none being registered, so the mutex + table scan
   are skipped entirely -- the common case for programs that
   never call weak_new. */
static long long forge_weak_live = 0;
/* Set on spawned-task threads (forge_spawn): fail() on such
   a thread ends just that task instead of the process. It
   no longer gates the small-block caches -- a raw thread
   also has forge_in_task == 0, so cache access is gated on
   the positive forge_cache_owner claim above instead. */
static __attribute__((unused)) _Thread_local int forge_in_task = 0;
/* Thread-safety contract (gate fix L, 2 Jan 2027):
   array/closure refcounts, split-arena live counts and the
   weak-live count are atomic on every thread, unconditionally,
   and the alloc/free counters are sharded per thread (below).
   The perf slice of 1 Jan 2027 made them plain operations
   until the first spawned task (forge_ever_spawned, set
   before the runtime's own pthread_create calls) to save
   ~9 lock-prefixed instructions per analyzer CSV row. That
   contract only covered threads the runtime itself spawns:
   a raw pthread_create or FFI thread touching Qasida values
   never armed the flag, so its plain increments/decrements
   raced every other thread's, lost updates drove a refcount
   to 0 with holders remaining, and forge_int_array_free
   double-freed (tests/test_runtime_c_v1.fg
   threads_refcount, ASan). No flag can repair that: checking
   an atomic flag and then doing a plain operation still
   races a thread that arms the flag between the check and
   the operation, and interposing pthread_create cannot see
   threads created by separately compiled FFI code, C++
   std::thread, or platform APIs. So there is no flag: any
   thread that holds a counted reference may clone, drop,
   allocate and free Qasida values concurrently, and
   alloc_count/free_count stay exact under that use.
   Refcounts pay the atomic cost again; counters do not:
   a global atomic counter pair measured far more than the
   refcounts alone on the analyzer shape (locked operations
   on two adjacent global cache lines), so each thread
   increments its own shard and a read sums the shards.
   The owned-string equality/copy wins from the perf slice
   are unaffected. Callers
   must still hand each thread its own counted reference
   (clone before the handoff): concurrent use of one
   uncounted copy is a caller race, as with any refcounted
   API. */
/* Alloc/free counters, sharded per thread: the increment is
   a relaxed atomic store to the calling thread's own shard
   (a plain store on x86/ARM, no lock prefix), and
   forge_counter_load sums every shard with relaxed atomic
   loads, so alloc_count/free_count/arr_alloc_count/
   arr_free_count are exact at any quiescent point and never
   lose an update under concurrent allocation. A shard is
   allocated on a thread's first counted allocation or free,
   published on a lock-free list, and never freed: counts
   from exited threads persist, and retention is one padded
   shard per thread that ever counted. The padding keeps
   neighbouring shards off one cache line. */
#define FORGE_CTR_STR_ALLOCS 0
#define FORGE_CTR_STR_FREES 1
#define FORGE_CTR_ARR_ALLOCS 2
#define FORGE_CTR_ARR_FREES 3
typedef struct ForgeCtrShard {
    long long v[4];
    struct ForgeCtrShard *next;
    char pad[64 - 4 * sizeof(long long) - sizeof(void *)];
} ForgeCtrShard;
static ForgeCtrShard *forge_ctr_shards = NULL;
static _Thread_local ForgeCtrShard *forge_ctr_mine = NULL;
static ForgeCtrShard *forge_ctr_shard_slow(void) {
    ForgeCtrShard *sh =
        (ForgeCtrShard *)malloc(sizeof(ForgeCtrShard));
    if (!sh) forge_fail("out of memory", FORGE_FAIL_OOM);
    memset(sh, 0, sizeof(*sh));
    ForgeCtrShard *head =
        __atomic_load_n(&forge_ctr_shards, __ATOMIC_ACQUIRE);
    for (;;) {
        sh->next = head;
        if (__atomic_compare_exchange_n(&forge_ctr_shards,
                &head, sh, 0, __ATOMIC_ACQ_REL,
                __ATOMIC_ACQUIRE))
            break;
    }
    forge_ctr_mine = sh;
    return sh;
}
static FORGE_ALWAYS_INLINE void forge_counter_inc(int idx) {
    ForgeCtrShard *sh = forge_ctr_mine;
    if (!sh) sh = forge_ctr_shard_slow();
    __atomic_store_n(&sh->v[idx], sh->v[idx] + 1,
                     __ATOMIC_RELAXED);
}
static long long forge_counter_load(int idx) {
    long long total = 0;
    ForgeCtrShard *sh =
        __atomic_load_n(&forge_ctr_shards, __ATOMIC_ACQUIRE);
    for (; sh; sh = sh->next)
        total += __atomic_load_n(&sh->v[idx], __ATOMIC_RELAXED);
    return total;
}
static FORGE_ALWAYS_INLINE long long forge_ref_dec(long long *ref) {
    return __atomic_sub_fetch(ref, 1, __ATOMIC_ACQ_REL);
}
static FORGE_ALWAYS_INLINE long long forge_ref_load(long long *ref) {
    return __atomic_load_n(ref, __ATOMIC_ACQUIRE);
}
/* Array ref-cell freelist (perf slice, 31 Dec 2026): every
   array value owns a separate 8-byte refcount cell, so the
   analyzer profile paid a malloc/free pair per split() result
   (and per array literal / fill / range) for 8 bytes. Freed
   cells (wiped first, zero-on-free retained) go onto a bounded
   cache-owner-thread freelist and the next ref cell reuses one. A
   cell only reaches the freelist at refcount 0 -- no holders
   remain, and for [int] forge_weak_dead_locked has already
   nulled any weak entry naming it -- so reuse cannot alias a
   live array or a live weak entry. arr_alloc_count still
   counts logical ref cells, cached or not. */
static long long *forge_ref_cache[256];
static int forge_ref_cache_n = 0;
static long long *forge_arr_ref_new(void) {
    long long *r;
    if (forge_cache_owner && forge_ref_cache_n > 0) {
        r = forge_ref_cache[--forge_ref_cache_n];
    } else {
        r = (long long *)malloc(sizeof(long long));
        if (!r) forge_fail("out of memory", FORGE_FAIL_OOM);
    }
    *r = 1;
    forge_counter_inc(FORGE_CTR_ARR_ALLOCS);
    return r;
}
static void forge_arr_ref_free(long long *ref) {
    if (!ref) return;
    memset(ref, 0, sizeof(long long));
    if (forge_cache_owner && forge_ref_cache_n < 256) {
        forge_ref_cache[forge_ref_cache_n++] = ref;
    } else {
        free(ref);
    }
}
static FORGE_ALWAYS_INLINE void forge_arr_inc(long long *ref) {
    if (!ref) return;
    __atomic_add_fetch(ref, 1, __ATOMIC_RELAXED);
}
static void forge_weak_dead(long long *ref);
static void forge_weak_dead_locked(long long *ref);
static void forge_int_array_free(ForgeIntArray a) {
    if (!a.ref) return;
    /* The weak mutex serializes the last drop against a concurrent
       weak_upgrade (audit item A): without it, a thread could inc
       the refcount from 0 after this thread decided to free. */
    /* The weak mutex is only needed when a weak entry exists
       or is being registered (forge_weak_register increments
       forge_weak_live before taking the mutex, so a nonzero
       atomic load here covers both); the common no-weak drop
       skips the lock entirely. A registration racing this
       load for a different array needs no lock here, and one
       for this array holds its own counted reference, so this
       drop cannot be the last one. */
    int need_lock =
        __atomic_load_n(&forge_weak_live, __ATOMIC_ACQUIRE) != 0;
    if (need_lock) pthread_mutex_lock(&forge_weak_mu);
    if (forge_ref_dec(a.ref) == 0) {
        if (need_lock) forge_weak_dead_locked(a.ref);
        if (a.data) { memset(a.data, 0, (size_t)a.cap * sizeof(*a.data)); }
        free(a.data);
        forge_arr_ref_free(a.ref);
        forge_counter_inc(FORGE_CTR_ARR_FREES);
    }
    if (need_lock) pthread_mutex_unlock(&forge_weak_mu);
}
static void forge_float_array_free(ForgeFloatArray a) {
    if (a.ref && forge_ref_dec(a.ref) == 0) { if (a.data) { memset(a.data, 0, (size_t)a.cap * sizeof(*a.data)); } free(a.data); forge_arr_ref_free(a.ref); forge_counter_inc(FORGE_CTR_ARR_FREES); }
}
static void forge_bool_array_free(ForgeBoolArray a) {
    if (a.ref && forge_ref_dec(a.ref) == 0) { if (a.data) { memset(a.data, 0, (size_t)a.cap * sizeof(*a.data)); } free(a.data); forge_arr_ref_free(a.ref); forge_counter_inc(FORGE_CTR_ARR_FREES); }
}
static void forge_str_array_free(ForgeStrArray a) {
    if (a.ref && forge_ref_dec(a.ref) == 0) {
        for (long long i = 0; i < a.len; i++) forge_free_str_slow(a.data[i]);
        if (a.data) { memset(a.data, 0, (size_t)a.cap * sizeof(*a.data)); }
        free(a.data);
        forge_arr_ref_free(a.ref);
        forge_counter_inc(FORGE_CTR_ARR_FREES);
    }
}

/* Closures (Top-500 #101): a closure value is {fn, env}; env is a
   heap struct whose first two fields are always (ref, drop), so
   inc/free work for every lambda's env without knowing its layout.
   A NULL env is a bare function value — inc/free are no-ops. */
typedef struct { long long ref; void (*drop)(void *); } ForgeClosureEnv;
static void forge_closure_inc(void *env) { if (env) forge_arr_inc(&((ForgeClosureEnv *)env)->ref); }
static void forge_closure_release(void *env) { if (env) { ForgeClosureEnv *h = (ForgeClosureEnv *)env; if (forge_ref_dec(&h->ref) == 0 && h->drop) h->drop(env); } }

/* Backtraces (Top-500 #47): a thread-local shadow stack of Qasida
   call frames. Debug builds only (#if FORGE_DEBUG): each function
   pushes {name, file, def-line} on entry and pops on return; every
   statement stamps the top frame's line with its own source line,
   so a caller frame shows the line of the call into the next
   frame. forge_fail and the fail()/assert lowerings print the
   stack (innermost first) after the failure message. Release
   builds emit no push/pop/stamp/print calls and define
   FORGE_DEBUG 0, so this whole block compiles out. */
#if FORGE_DEBUG
#define FORGE_BT_CAP 1024
typedef struct { const char *fn; const char *file; int line; } ForgeBtFrame;
static __thread ForgeBtFrame forge_bt_stack[FORGE_BT_CAP];
static __thread int forge_bt_depth = 0;
static __thread int forge_bt_dropped = 0;
static void forge_bt_push(const char *fn, const char *file, int line) {
    if (forge_bt_depth < FORGE_BT_CAP) {
        forge_bt_stack[forge_bt_depth].fn = fn;
        forge_bt_stack[forge_bt_depth].file = file;
        forge_bt_stack[forge_bt_depth].line = line;
        forge_bt_depth++;
    } else {
        forge_bt_dropped++;
    }
}
static void forge_bt_pop(void) {
    if (forge_bt_dropped > 0) { forge_bt_dropped--; }
    else if (forge_bt_depth > 0) { forge_bt_depth--; }
}
static void forge_bt_setline(int line) {
    if (forge_bt_depth > 0) { forge_bt_stack[forge_bt_depth - 1].line = line; }
}
static void forge_bt_print(void) {
    fprintf(stderr, "stack backtrace:\n");
    int i = forge_bt_depth - 1;
    int n = 0;
    while (i >= 0) {
        const char *f = forge_bt_stack[i].file;
        if (!f || !*f) f = "<unknown>";
        fprintf(stderr, "  %d: %s at %s:%d\n", n, forge_bt_stack[i].fn, f, forge_bt_stack[i].line);
        i--;
        n++;
    }
}
#endif

/* try/catch (Top-500 #48): a thread-local stack of setjmp
   handlers. try_call pushes a handler, calls the guarded
   function, and pops it; when the guarded function fail()s, the
   fail() lowering copies the message into the live handler's
   slot and longjmps back into try_call, which returns
   Err(message). Only fail() is caught in v1: forge_fail (bounds,
   overflow, div-by-zero, OOM, assert) never touches the handler
   stack. The handler is per-thread, like the backtrace stack, so
   a task spawned inside a guarded call starts with an empty
   stack (#44 behaviour: the task panics, it is not caught). Cap
   32: nesting try_call deeper than that is a programmer error,
   caught by an explicit fail at push time. The msg slot is
   volatile: it is written by the fail() lowering between the
   try_call's setjmp and its longjmp, and C11 leaves a
   non-volatile automatic modified in that window indeterminate.
   bt_depth/bt_dropped are written by push before setjmp, so
   plain ints are fine. */
#define FORGE_HANDLER_CAP 32
typedef struct { jmp_buf jb; volatile char *msg; int bt_depth; int bt_dropped; } ForgeHandler;
static __thread ForgeHandler *forge_handler_stack[FORGE_HANDLER_CAP];
static __thread int forge_handler_depth = 0;
static ForgeHandler *forge_handler_top(void) {
    if (forge_handler_depth > 0) return forge_handler_stack[forge_handler_depth - 1];
    return NULL;
}
static void forge_handler_push(ForgeHandler *h) {
    if (forge_handler_depth >= FORGE_HANDLER_CAP) forge_fail("try_call() nesting exceeds 32", FORGE_FAIL_OTHER);
    h->msg = NULL;
#if FORGE_DEBUG
    h->bt_depth = forge_bt_depth;
    h->bt_dropped = forge_bt_dropped;
#else
    h->bt_depth = 0;
    h->bt_dropped = 0;
#endif
    forge_handler_stack[forge_handler_depth++] = h;
}
static void forge_handler_pop(void) {
    if (forge_handler_depth > 0) forge_handler_depth--;
}
static void forge_handler_truncate_bt(ForgeHandler *h) {
#if FORGE_DEBUG
    forge_bt_depth = h->bt_depth;
    forge_bt_dropped = h->bt_dropped;
#else
    (void)h;
#endif
}

FORGE_NORETURN_COLD static void forge_fail(const char *msg, int code) {
#ifdef FORGE_CONTRACTS
    if (forge_contract_ctx) {
        msg = forge_contract_ctx;
        code = FORGE_FAIL_CONTRACT;
    }
#endif
    (void)code;
    fprintf(stderr, "qasida: runtime error: %s\n", msg);
#if FORGE_DEBUG
    forge_bt_print();
#endif
    exit(1);
}

FORGE_NORETURN_COLD static void forge_fail_loc(const char *msg, int code, const char *file, int line) {
#ifdef FORGE_CONTRACTS
    if (forge_contract_ctx) {
        msg = forge_contract_ctx;
        code = FORGE_FAIL_CONTRACT;
    }
#endif
    (void)code;
    if (file && *file) {
        fprintf(stderr, "qasida: runtime error: %s at %s:%d\n", msg, file, line);
    } else if (line > 0) {
        fprintf(stderr, "qasida: runtime error: %s at line %d\n", msg, line);
    } else {
        fprintf(stderr, "qasida: runtime error: %s\n", msg);
    }
#if FORGE_DEBUG
    forge_bt_print();
#endif
    exit(1);
}

FORGE_NORETURN_COLD static void forge_fail_oob_loc(const char *kind, long long index, long long len, const char *file, int line) {
#ifdef FORGE_CONTRACTS
    if (forge_contract_ctx) {
        forge_fail_loc(forge_contract_ctx, FORGE_FAIL_CONTRACT, file, line);
    }
#endif
    if (file && *file) {
        fprintf(stderr, "qasida: runtime error: %s index out of bounds (index %lld, len %lld) at %s:%d\n", kind, index, len, file, line);
    } else if (line > 0) {
        fprintf(stderr, "qasida: runtime error: %s index out of bounds (index %lld, len %lld) at line %d\n", kind, index, len, line);
    } else {
        fprintf(stderr, "qasida: runtime error: %s index out of bounds (index %lld, len %lld)\n", kind, index, len);
    }
#if FORGE_DEBUG
    forge_bt_print();
#endif
    exit(1);
}

/* Owned-string header (hardware slice, 30 Dec 2026): every OWNED
   str value (variable, parameter, field, element, fresh result)
   is a char* to NUL-terminated bytes with this header immediately
   BEFORE the bytes, so the char* surface (strcmp, printf, libc)
   is unchanged while len is O(1) and self-append grows
   geometrically instead of strlen + exact realloc per iteration
   (the old append was O(n^2) in strlen alone). cap is the byte
   capacity excluding the NUL. Foreign pointers -- string
   literals, extern-fn results, libc buffers -- have NO header and
   must never reach a _hdr entry point or forge_free_str; codegen
   picks the foreign-safe (strlen) variant for any expression
   that is not provably an owned value, and every runtime
   producer of an owned str allocates through forge_str_new_cap.
   The magic word is a debugging tripwire for that contract, not
   a runtime discriminator for foreign pointers: reading it on a
   foreign pointer would itself be out of bounds, so nothing
   branches on it except the two entry points that only ever
   receive owned values (forge_free_str and the self-append
   helper), where it distinguishes the split-arena pieces below.
   Split-arena pieces (perf slice, 30 Dec 2026): forge_split
   allocates every piece of one call in a single arena block
   instead of one malloc per piece (the analyzer profile: 30k
   piece mallocs for 10k CSV lines). An arena piece carries
   FORGE_STR_ARENA_MAGIC and the word before its header points
   back to the arena control block, whose live count is the
   number of pieces not yet freed; the last free wipes and
   releases the whole arena, so a piece copied out of the split
   array stays valid after the array itself is freed, exactly
   like an individually allocated piece. cap == len (no spare
   capacity): self-append on an arena piece detaches into a
   fresh owned allocation first. Small arenas (perf slice,
   1 Jan 2027): an arena that fits the largest small-string
   cache class is allocated from that cache (cached == 1,
   total == class size) and the last piece free returns the
   wiped block to the cache instead of free() -- the analyzer
   profile paid a malloc/free pair per CSV row for a ~96-byte
   two-piece arena. Cache-owner thread only, like the cache
   itself; a cached arena whose last piece is freed elsewhere
   is plain free()d (it is a real class-size malloc block). */
#define FORGE_STR_MAGIC 0x5141534944415354ULL
#define FORGE_STR_ARENA_MAGIC 0x5141534944414152ULL
#define FORGE_STR_CACHE_MAGIC 0x5141534944414348ULL
#define FORGE_STR_INTERN_MAGIC 0x514153494441494eULL
typedef struct { uint64_t magic; long long len; long long cap; } ForgeStrHdr;
typedef struct { long long live; long long total; long long cached; } ForgeStrArena;
static ForgeStrHdr *forge_str_hdr(char *p) { return ((ForgeStrHdr *)p) - 1; }
static const ForgeStrHdr *forge_str_chdr(const char *p) { return ((const ForgeStrHdr *)p) - 1; }
/* Small-string block cache (perf slice, 30 Dec 2026): the
   analyzer profile showed ~5 forge_copy_str + 4 other small
   string allocations per CSV row, each a malloc/free pair for
   a block of at most 128 bytes. Freed small blocks (wiped
   first, zero-on-free retained) go onto a bounded freelist
   by size class and the next small allocation reuses one.
   Cache-owner thread only (forge_cache_owner): every other
   thread keeps the plain malloc/free path, so the cache
   needs no locking
   and no per-thread teardown; retention is bounded at 128
   blocks per class (~47 KB). Blocks are allocated at class
   size, so a cached block always fits any request in its
   class; cap in the header still records the requested
   capacity, and the free path derives the class from it --
   cap never shrinks (append only grows it, via realloc to an
   exact size that the same formula reproduces), so a block
   is never filed under a class larger than its allocation.
   Class-allocated blocks carry FORGE_STR_CACHE_MAGIC: a block
   allocated exact-size elsewhere and freed on the owner thread
   must not enter the cache (it may be smaller than its
   class), and a realloc-grown block resets to the plain
   magic for the same reason. */
static void *forge_str_cache[5];
static int forge_str_cache_n[5];
static const size_t forge_str_cache_sizes[5] = {32, 48, 64, 96, 128};
static int forge_str_cache_class(size_t sz) {
    if (sz <= 32) return 0;
    if (sz <= 48) return 1;
    if (sz <= 64) return 2;
    if (sz <= 96) return 3;
    if (sz <= 128) return 4;
    return -1;
}
static char *forge_str_new_cap(long long len, long long cap) {
    if (cap < len) cap = len;
    if (cap < 0 || (uint64_t)cap > (uint64_t)SIZE_MAX - sizeof(ForgeStrHdr) - 1)
        forge_fail("out of memory", FORGE_FAIL_OOM);
    size_t sz = sizeof(ForgeStrHdr) + (size_t)cap + 1;
    int cls = forge_cache_owner ? forge_str_cache_class(sz) : -1;
    ForgeStrHdr *h = NULL;
    if (cls >= 0 && forge_str_cache_n[cls] > 0) {
        h = (ForgeStrHdr *)forge_str_cache[cls];
        forge_str_cache[cls] = *(void **)h;
        forge_str_cache_n[cls]--;
    } else {
        h = (ForgeStrHdr *)malloc(cls >= 0 ? forge_str_cache_sizes[cls] : sz);
    }
    if (!h) forge_fail("out of memory", FORGE_FAIL_OOM);
    h->magic = cls >= 0 ? FORGE_STR_CACHE_MAGIC : FORGE_STR_MAGIC;
    h->len = len; h->cap = cap;
    char *p = (char *)(h + 1);
    p[len] = '\0';
    return p;
}
static long long forge_str_len_hdr(const char *s) { return forge_str_chdr(s)->len; }

/* Interned single-char strings (perf slice, 31 Dec 2026): s[i]
   materialised a fresh 1-char owned string per read -- the
   analyzer profile paid an alloc/free/memset triple per CSV
   digit in its validation loop. There are only 256 byte
   values, so forge_str_at* now return a shared immortal
   table entry carrying a normal owned-string header
   (len == cap == 1): len/strcmp/concat/copy all read it
   exactly like a heap string, forge_free_str is a no-op on
   it, and self-append detaches into a fresh allocation
   first, exactly like a split-arena piece. Strings are
   immutable in the language, so sharing is unobservable
   from Qasida code; the one boundary that could write
   through the pointer is extern FFI, which must treat a
   1-char string as read-only (as it already must a literal
   passed the same way). alloc_count/free_count count real
   allocations only, so interned chars move neither. */
typedef struct { ForgeStrHdr h; char bytes[2]; } ForgeInternChar;
#define FORGE_INTERN_ENTRY(c) \
    { { FORGE_STR_INTERN_MAGIC, 1, 1 }, { (char)(c), '\0' } }
static ForgeInternChar forge_intern_chars[256] = {
    FORGE_INTERN_ENTRY(0), FORGE_INTERN_ENTRY(1), FORGE_INTERN_ENTRY(2), FORGE_INTERN_ENTRY(3), FORGE_INTERN_ENTRY(4), FORGE_INTERN_ENTRY(5), FORGE_INTERN_ENTRY(6), FORGE_INTERN_ENTRY(7),
    FORGE_INTERN_ENTRY(8), FORGE_INTERN_ENTRY(9), FORGE_INTERN_ENTRY(10), FORGE_INTERN_ENTRY(11), FORGE_INTERN_ENTRY(12), FORGE_INTERN_ENTRY(13), FORGE_INTERN_ENTRY(14), FORGE_INTERN_ENTRY(15),
    FORGE_INTERN_ENTRY(16), FORGE_INTERN_ENTRY(17), FORGE_INTERN_ENTRY(18), FORGE_INTERN_ENTRY(19), FORGE_INTERN_ENTRY(20), FORGE_INTERN_ENTRY(21), FORGE_INTERN_ENTRY(22), FORGE_INTERN_ENTRY(23),
    FORGE_INTERN_ENTRY(24), FORGE_INTERN_ENTRY(25), FORGE_INTERN_ENTRY(26), FORGE_INTERN_ENTRY(27), FORGE_INTERN_ENTRY(28), FORGE_INTERN_ENTRY(29), FORGE_INTERN_ENTRY(30), FORGE_INTERN_ENTRY(31),
    FORGE_INTERN_ENTRY(32), FORGE_INTERN_ENTRY(33), FORGE_INTERN_ENTRY(34), FORGE_INTERN_ENTRY(35), FORGE_INTERN_ENTRY(36), FORGE_INTERN_ENTRY(37), FORGE_INTERN_ENTRY(38), FORGE_INTERN_ENTRY(39),
    FORGE_INTERN_ENTRY(40), FORGE_INTERN_ENTRY(41), FORGE_INTERN_ENTRY(42), FORGE_INTERN_ENTRY(43), FORGE_INTERN_ENTRY(44), FORGE_INTERN_ENTRY(45), FORGE_INTERN_ENTRY(46), FORGE_INTERN_ENTRY(47),
    FORGE_INTERN_ENTRY(48), FORGE_INTERN_ENTRY(49), FORGE_INTERN_ENTRY(50), FORGE_INTERN_ENTRY(51), FORGE_INTERN_ENTRY(52), FORGE_INTERN_ENTRY(53), FORGE_INTERN_ENTRY(54), FORGE_INTERN_ENTRY(55),
    FORGE_INTERN_ENTRY(56), FORGE_INTERN_ENTRY(57), FORGE_INTERN_ENTRY(58), FORGE_INTERN_ENTRY(59), FORGE_INTERN_ENTRY(60), FORGE_INTERN_ENTRY(61), FORGE_INTERN_ENTRY(62), FORGE_INTERN_ENTRY(63),
    FORGE_INTERN_ENTRY(64), FORGE_INTERN_ENTRY(65), FORGE_INTERN_ENTRY(66), FORGE_INTERN_ENTRY(67), FORGE_INTERN_ENTRY(68), FORGE_INTERN_ENTRY(69), FORGE_INTERN_ENTRY(70), FORGE_INTERN_ENTRY(71),
    FORGE_INTERN_ENTRY(72), FORGE_INTERN_ENTRY(73), FORGE_INTERN_ENTRY(74), FORGE_INTERN_ENTRY(75), FORGE_INTERN_ENTRY(76), FORGE_INTERN_ENTRY(77), FORGE_INTERN_ENTRY(78), FORGE_INTERN_ENTRY(79),
    FORGE_INTERN_ENTRY(80), FORGE_INTERN_ENTRY(81), FORGE_INTERN_ENTRY(82), FORGE_INTERN_ENTRY(83), FORGE_INTERN_ENTRY(84), FORGE_INTERN_ENTRY(85), FORGE_INTERN_ENTRY(86), FORGE_INTERN_ENTRY(87),
    FORGE_INTERN_ENTRY(88), FORGE_INTERN_ENTRY(89), FORGE_INTERN_ENTRY(90), FORGE_INTERN_ENTRY(91), FORGE_INTERN_ENTRY(92), FORGE_INTERN_ENTRY(93), FORGE_INTERN_ENTRY(94), FORGE_INTERN_ENTRY(95),
    FORGE_INTERN_ENTRY(96), FORGE_INTERN_ENTRY(97), FORGE_INTERN_ENTRY(98), FORGE_INTERN_ENTRY(99), FORGE_INTERN_ENTRY(100), FORGE_INTERN_ENTRY(101), FORGE_INTERN_ENTRY(102), FORGE_INTERN_ENTRY(103),
    FORGE_INTERN_ENTRY(104), FORGE_INTERN_ENTRY(105), FORGE_INTERN_ENTRY(106), FORGE_INTERN_ENTRY(107), FORGE_INTERN_ENTRY(108), FORGE_INTERN_ENTRY(109), FORGE_INTERN_ENTRY(110), FORGE_INTERN_ENTRY(111),
    FORGE_INTERN_ENTRY(112), FORGE_INTERN_ENTRY(113), FORGE_INTERN_ENTRY(114), FORGE_INTERN_ENTRY(115), FORGE_INTERN_ENTRY(116), FORGE_INTERN_ENTRY(117), FORGE_INTERN_ENTRY(118), FORGE_INTERN_ENTRY(119),
    FORGE_INTERN_ENTRY(120), FORGE_INTERN_ENTRY(121), FORGE_INTERN_ENTRY(122), FORGE_INTERN_ENTRY(123), FORGE_INTERN_ENTRY(124), FORGE_INTERN_ENTRY(125), FORGE_INTERN_ENTRY(126), FORGE_INTERN_ENTRY(127),
    FORGE_INTERN_ENTRY(128), FORGE_INTERN_ENTRY(129), FORGE_INTERN_ENTRY(130), FORGE_INTERN_ENTRY(131), FORGE_INTERN_ENTRY(132), FORGE_INTERN_ENTRY(133), FORGE_INTERN_ENTRY(134), FORGE_INTERN_ENTRY(135),
    FORGE_INTERN_ENTRY(136), FORGE_INTERN_ENTRY(137), FORGE_INTERN_ENTRY(138), FORGE_INTERN_ENTRY(139), FORGE_INTERN_ENTRY(140), FORGE_INTERN_ENTRY(141), FORGE_INTERN_ENTRY(142), FORGE_INTERN_ENTRY(143),
    FORGE_INTERN_ENTRY(144), FORGE_INTERN_ENTRY(145), FORGE_INTERN_ENTRY(146), FORGE_INTERN_ENTRY(147), FORGE_INTERN_ENTRY(148), FORGE_INTERN_ENTRY(149), FORGE_INTERN_ENTRY(150), FORGE_INTERN_ENTRY(151),
    FORGE_INTERN_ENTRY(152), FORGE_INTERN_ENTRY(153), FORGE_INTERN_ENTRY(154), FORGE_INTERN_ENTRY(155), FORGE_INTERN_ENTRY(156), FORGE_INTERN_ENTRY(157), FORGE_INTERN_ENTRY(158), FORGE_INTERN_ENTRY(159),
    FORGE_INTERN_ENTRY(160), FORGE_INTERN_ENTRY(161), FORGE_INTERN_ENTRY(162), FORGE_INTERN_ENTRY(163), FORGE_INTERN_ENTRY(164), FORGE_INTERN_ENTRY(165), FORGE_INTERN_ENTRY(166), FORGE_INTERN_ENTRY(167),
    FORGE_INTERN_ENTRY(168), FORGE_INTERN_ENTRY(169), FORGE_INTERN_ENTRY(170), FORGE_INTERN_ENTRY(171), FORGE_INTERN_ENTRY(172), FORGE_INTERN_ENTRY(173), FORGE_INTERN_ENTRY(174), FORGE_INTERN_ENTRY(175),
    FORGE_INTERN_ENTRY(176), FORGE_INTERN_ENTRY(177), FORGE_INTERN_ENTRY(178), FORGE_INTERN_ENTRY(179), FORGE_INTERN_ENTRY(180), FORGE_INTERN_ENTRY(181), FORGE_INTERN_ENTRY(182), FORGE_INTERN_ENTRY(183),
    FORGE_INTERN_ENTRY(184), FORGE_INTERN_ENTRY(185), FORGE_INTERN_ENTRY(186), FORGE_INTERN_ENTRY(187), FORGE_INTERN_ENTRY(188), FORGE_INTERN_ENTRY(189), FORGE_INTERN_ENTRY(190), FORGE_INTERN_ENTRY(191),
    FORGE_INTERN_ENTRY(192), FORGE_INTERN_ENTRY(193), FORGE_INTERN_ENTRY(194), FORGE_INTERN_ENTRY(195), FORGE_INTERN_ENTRY(196), FORGE_INTERN_ENTRY(197), FORGE_INTERN_ENTRY(198), FORGE_INTERN_ENTRY(199),
    FORGE_INTERN_ENTRY(200), FORGE_INTERN_ENTRY(201), FORGE_INTERN_ENTRY(202), FORGE_INTERN_ENTRY(203), FORGE_INTERN_ENTRY(204), FORGE_INTERN_ENTRY(205), FORGE_INTERN_ENTRY(206), FORGE_INTERN_ENTRY(207),
    FORGE_INTERN_ENTRY(208), FORGE_INTERN_ENTRY(209), FORGE_INTERN_ENTRY(210), FORGE_INTERN_ENTRY(211), FORGE_INTERN_ENTRY(212), FORGE_INTERN_ENTRY(213), FORGE_INTERN_ENTRY(214), FORGE_INTERN_ENTRY(215),
    FORGE_INTERN_ENTRY(216), FORGE_INTERN_ENTRY(217), FORGE_INTERN_ENTRY(218), FORGE_INTERN_ENTRY(219), FORGE_INTERN_ENTRY(220), FORGE_INTERN_ENTRY(221), FORGE_INTERN_ENTRY(222), FORGE_INTERN_ENTRY(223),
    FORGE_INTERN_ENTRY(224), FORGE_INTERN_ENTRY(225), FORGE_INTERN_ENTRY(226), FORGE_INTERN_ENTRY(227), FORGE_INTERN_ENTRY(228), FORGE_INTERN_ENTRY(229), FORGE_INTERN_ENTRY(230), FORGE_INTERN_ENTRY(231),
    FORGE_INTERN_ENTRY(232), FORGE_INTERN_ENTRY(233), FORGE_INTERN_ENTRY(234), FORGE_INTERN_ENTRY(235), FORGE_INTERN_ENTRY(236), FORGE_INTERN_ENTRY(237), FORGE_INTERN_ENTRY(238), FORGE_INTERN_ENTRY(239),
    FORGE_INTERN_ENTRY(240), FORGE_INTERN_ENTRY(241), FORGE_INTERN_ENTRY(242), FORGE_INTERN_ENTRY(243), FORGE_INTERN_ENTRY(244), FORGE_INTERN_ENTRY(245), FORGE_INTERN_ENTRY(246), FORGE_INTERN_ENTRY(247),
    FORGE_INTERN_ENTRY(248), FORGE_INTERN_ENTRY(249), FORGE_INTERN_ENTRY(250), FORGE_INTERN_ENTRY(251), FORGE_INTERN_ENTRY(252), FORGE_INTERN_ENTRY(253), FORGE_INTERN_ENTRY(254), FORGE_INTERN_ENTRY(255),
};
#undef FORGE_INTERN_ENTRY
static char *forge_intern_char(unsigned char c) {
    return forge_intern_chars[c].bytes;
}

/* str_compare(s, "x") against a 1-byte literal (perf slice,
   31 Dec 2026): strcmp's answer is decided by the first two
   bytes -- s[0] vs the literal byte, then s[1] vs the
   literal's NUL -- so the call, its PLT hop and its vector
   setup are pure overhead in digit/letter validation loops.
   Byte-difference semantics match strcmp exactly, including
   the empty string and a NUL literal byte. */
static FORGE_ALWAYS_INLINE long long forge_str_cmp_char(
        const char *s, int c) {
    unsigned char a = (unsigned char)s[0];
    if (c == 0) return (long long)a;
    if (a != (unsigned char)c)
        return (long long)a - (long long)(unsigned char)c;
    return (long long)(unsigned char)s[1];
}

/* For generated code that fills a fresh buffer itself
   (try_read_file / try_readlink): publish the filled length. */
static void forge_str_set_len(char *p, long long n) { forge_str_hdr(p)->len = n; p[n] = '\0'; }

static char *forge_copy_str(const char *s) {
    size_t n = strlen(s);
    char *p = forge_str_new_cap((long long)n, (long long)n);
    memcpy(p, s, n + 1);
    forge_counter_inc(FORGE_CTR_STR_ALLOCS);
    return p;
}

/* Owned-string copy and equality (perf slice, 1 Jan 2027):
   codegen knows when both operands are provably owned,
   header-carrying strings (the same _str_has_header verdict
   that picks the _hdr len/index forms), yet copies still paid
   a strlen rescan and == still paid strcmp -- which rescans
   from byte 0, so a key search over names sharing a prefix
   (the analyzer's agg loop: 25M strcmp calls over 500k rows,
   ~18% of its CPU) re-read the shared prefix on every probe.
   The header forms read the length in O(1); equality rejects
   on length, then on the last and first bytes, before one
   memcmp of the known length. Semantics are strcmp equality
   exactly (embedded NULs cannot occur in an owned string:
   every producer NUL-terminates and lengths count bytes
   before it, as with the _hdr len form). Foreign operands
   (literals, extern results) keep forge_copy_str/strcmp. */
static char *forge_copy_str_hdr(const char *s) {
    size_t n = (size_t)forge_str_chdr(s)->len;
    char *p = forge_str_new_cap((long long)n, (long long)n);
    memcpy(p, s, n + 1);
    forge_counter_inc(FORGE_CTR_STR_ALLOCS);
    return p;
}
static FORGE_ALWAYS_INLINE int forge_str_eq_hdr(const char *a,
                                                const char *b) {
    long long na = forge_str_chdr(a)->len;
    if (na != forge_str_chdr(b)->len) return 0;
    if (na == 0) return 1;
    if (a[na - 1] != b[na - 1] || a[0] != b[0]) return 0;
    return memcmp(a, b, (size_t)na) == 0;
}

static void forge_free_str_slow(char *p) {
    if (p) {
        ForgeStrHdr *ah = forge_str_hdr(p);
        if (ah->magic == FORGE_STR_INTERN_MAGIC) return;
        if (ah->magic == FORGE_STR_ARENA_MAGIC) {
            /* Split-arena piece: wipe this piece, drop the
               arena live count, and let the last piece wipe
               and release the whole block (zero-on-free kept:
               every byte is wiped either by its own free or by
               the final whole-arena wipe). */
            ForgeStrArena *ar =
                *(ForgeStrArena **)((char *)ah - sizeof(void *));
            memset(p, 0, (size_t)ah->len + 1);
            memset((char *)ah - sizeof(void *), 0,
                   sizeof(void *) + sizeof(ForgeStrHdr));
            forge_counter_inc(FORGE_CTR_STR_FREES);
            if (forge_ref_dec(&ar->live) == 0) {
                long long total = ar->total;
                int cls = (ar->cached && forge_cache_owner)
                    ? forge_str_cache_class((size_t)total) : -1;
                memset(ar, 0, (size_t)total);
                if (cls >= 0 && forge_str_cache_n[cls] < 128) {
                    *(void **)ar = forge_str_cache[cls];
                    forge_str_cache[cls] = ar;
                    forge_str_cache_n[cls]++;
                } else {
                    free(ar);
                }
            }
            return;
        }
        /* Zero-on-free retained (shipped security feature): the
           live bytes plus NUL are wiped, then the header, so no
           length/capacity metadata survives either. Spare
           capacity past the NUL may hold stale bytes from an
           earlier, longer value of an appended string; wiping
           cap+1 instead of len+1 keeps the old guarantee whole
           for grown strings too. */
        ForgeStrHdr *h = forge_str_hdr(p);
        size_t sz = sizeof(ForgeStrHdr) + (size_t)h->cap + 1;
        int cls = (forge_cache_owner && h->magic == FORGE_STR_CACHE_MAGIC)
            ? forge_str_cache_class(sz) : -1;
        memset(p, 0, (size_t)h->cap + 1);
        memset(h, 0, sizeof(ForgeStrHdr));
        if (cls >= 0 && forge_str_cache_n[cls] < 128) {
            *(void **)h = forge_str_cache[cls];
            forge_str_cache[cls] = h;
            forge_str_cache_n[cls]++;
        } else {
            free(h);
        }
        forge_counter_inc(FORGE_CTR_STR_FREES);
    }
}

/* Inline free fast path (perf slice, 1 Jan 2027): the
   analyzer profile counted ~13 forge_free_str calls per CSV
   row, about half of them freeing interned 1-char strings
   (s[i] digit validation) whose free is a no-op -- each still
   paid a call/return and a header read in the callee. The
   null/intern check now inlines at the call site; everything
   else goes to forge_free_str_slow. Callers defined before
   this wrapper (forge_str_array_free) call the slow entry
   directly, which keeps the intern no-op. */
static FORGE_ALWAYS_INLINE void forge_free_str(char *p) {
    if (!p) return;
    if (forge_str_hdr(p)->magic == FORGE_STR_INTERN_MAGIC) return;
    forge_free_str_slow(p);
}

static char *forge_str_at(const char *s, long long i) {
    long long n = (long long)strlen(s);
    if (i < 0 || i >= n) forge_fail("string index out of bounds", FORGE_FAIL_BOUNDS);
    return forge_intern_char((unsigned char)s[i]);
}

static char *forge_str_at_loc(const char *s, long long i, const char *file, int line) {
    long long n = (long long)strlen(s);
    if (i < 0 || i >= n) forge_fail_oob_loc("string", i, n, file, line);
    return forge_intern_char((unsigned char)s[i]);
}

/* Owned-base index: the bounds check reads the header length
   instead of rescanning the string. */
static char *forge_str_at_loc_hdr(const char *s, long long i, const char *file, int line) {
    long long n = forge_str_chdr(s)->len;
    if (i < 0 || i >= n) forge_fail_oob_loc("string", i, n, file, line);
    return forge_intern_char((unsigned char)s[i]);
}

static char *forge_str_at_fast(const char *s, long long i) {
    return forge_intern_char((unsigned char)s[i]);
}

/* char_at(s, i): the byte at i as an int (0-255), zero
   allocation -- the analyzer-loop primitive s[i] cannot be,
   since s[i] materialises a fresh 1-char string per read.
   Safe mode bounds-traps exactly like s[i]; fast mode is
   unchecked, also like s[i]. The _hdr form reads the owned
   length; the plain form is foreign-safe (strlen). */
static long long forge_char_at_loc(const char *s, long long i, const char *file, int line) {
    long long n = (long long)strlen(s);
    if (i < 0 || i >= n) forge_fail_oob_loc("string", i, n, file, line);
    return (long long)(unsigned char)s[i];
}
static long long forge_char_at_loc_hdr(const char *s, long long i, const char *file, int line) {
    long long n = forge_str_chdr(s)->len;
    if (i < 0 || i >= n) forge_fail_oob_loc("string", i, n, file, line);
    return (long long)(unsigned char)s[i];
}
static long long forge_char_at_fast(const char *s, long long i) {
    return (long long)(unsigned char)s[i];
}

static char *forge_concat(const char *a, const char *b) {
    /* Either side may be foreign (a literal), so lengths come
       from strlen; the copy itself is O(na+nb) regardless. */
    size_t na = strlen(a), nb = strlen(b);
    char *p = forge_str_new_cap((long long)(na + nb), (long long)(na + nb));
    memcpy(p, a, na);
    memcpy(p + na, b, nb + 1);
    return p;
}

/* Self-append s = s + x: geometric growth through the header.
   The old form strlen'd the whole accumulator and realloc'd to
   the exact size on every iteration -- O(n^2) scanning even when
   realloc extended in place. Now the accumulator length is O(1),
   capacity doubles, and realloc happens O(log n) times. strlen(b)
   stays: b may be foreign, and copying it costs O(|b|) anyway.
   Alias-safe: b may point inside *a (s = s + s), so remember its
   offset before realloc moves it; nb is measured before the
   move, while b is still valid. */
static void forge_str_append_inplace(char **a, const char *b) {
    ForgeStrHdr *h = forge_str_hdr(*a);
    size_t na = (size_t)h->len, nb = strlen(b);
    long long alias_off = -1;
    if (b >= *a && b <= *a + na) alias_off = (long long)(b - *a);
    if (h->magic == FORGE_STR_ARENA_MAGIC ||
        h->magic == FORGE_STR_INTERN_MAGIC) {
        /* Arena piece or interned char: no spare capacity
           and the block is shared (sibling pieces / the
           intern table), so detach into a fresh
           owned allocation (geometric cap, as below), copy,
           then release this piece's arena hold. b may alias
           inside *a; it is read before the release. */
        size_t need = na + nb;
        size_t nc = need > 16 ? need : 16;
        if (na * 2 > nc) nc = na * 2;
        char *np = forge_str_new_cap((long long)need, (long long)nc);
        memcpy(np, *a, na);
        memcpy(np + na, b, nb);
        forge_free_str(*a);
        *a = np;
        return;
    }
    if (na + nb > (size_t)h->cap) {
        size_t nc = h->cap > 0 ? (size_t)h->cap * 2 : 16;
        while (nc < na + nb) nc *= 2;
        ForgeStrHdr *nh = (ForgeStrHdr *)realloc(h, sizeof(ForgeStrHdr) + nc + 1);
        if (!nh) forge_fail("out of memory", FORGE_FAIL_OOM);
        h = nh;
        h->magic = FORGE_STR_MAGIC;
        h->cap = (long long)nc;
        *a = (char *)(h + 1);
        if (alias_off >= 0) b = *a + alias_off;
    }
    memcpy(*a + na, b, nb + 1);
    h->len = (long long)(na + nb);
}

static long long forge_add(long long a, long long b) {
    long long r;
    if (FORGE_UNLIKELY(__builtin_add_overflow(a, b, &r))) forge_fail("integer overflow", FORGE_FAIL_OVERFLOW);
    return r;
}
static long long forge_sub(long long a, long long b) {
    long long r;
    if (FORGE_UNLIKELY(__builtin_sub_overflow(a, b, &r))) forge_fail("integer overflow", FORGE_FAIL_OVERFLOW);
    return r;
}
static long long forge_mul(long long a, long long b) {
    long long r;
    if (FORGE_UNLIKELY(__builtin_mul_overflow(a, b, &r))) forge_fail("integer overflow", FORGE_FAIL_OVERFLOW);
    return r;
}
static long long forge_neg(long long a) {
    if (FORGE_UNLIKELY(a == (-9223372036854775807LL - 1))) forge_fail("integer overflow", FORGE_FAIL_OVERFLOW);
    return -a;
}
static long long forge_div(long long a, long long b) {
    if (FORGE_UNLIKELY(b == 0)) forge_fail("division by zero", FORGE_FAIL_DIVZERO);
    if (FORGE_UNLIKELY(a == (-9223372036854775807LL - 1) && b == -1)) forge_fail("integer overflow", FORGE_FAIL_OVERFLOW);
    return a / b;
}
static long long forge_mod(long long a, long long b) {
    if (FORGE_UNLIKELY(b == 0)) forge_fail("division by zero", FORGE_FAIL_DIVZERO);
    if (FORGE_UNLIKELY(a == (-9223372036854775807LL - 1) && b == -1)) return 0;
    return a % b;
}
static long long forge_add_loc(long long a, long long b, const char *file, int line) {
    long long r;
    if (FORGE_UNLIKELY(__builtin_add_overflow(a, b, &r))) forge_fail_loc("integer overflow", FORGE_FAIL_OVERFLOW, file, line);
    return r;
}
static long long forge_sub_loc(long long a, long long b, const char *file, int line) {
    long long r;
    if (FORGE_UNLIKELY(__builtin_sub_overflow(a, b, &r))) forge_fail_loc("integer overflow", FORGE_FAIL_OVERFLOW, file, line);
    return r;
}
static long long forge_mul_loc(long long a, long long b, const char *file, int line) {
    long long r;
    if (FORGE_UNLIKELY(__builtin_mul_overflow(a, b, &r))) forge_fail_loc("integer overflow", FORGE_FAIL_OVERFLOW, file, line);
    return r;
}
static long long forge_neg_loc(long long a, const char *file, int line) {
    if (FORGE_UNLIKELY(a == (-9223372036854775807LL - 1))) forge_fail_loc("integer overflow", FORGE_FAIL_OVERFLOW, file, line);
    return -a;
}
static long long forge_div_loc(long long a, long long b, const char *file, int line) {
    if (FORGE_UNLIKELY(b == 0)) forge_fail_loc("division by zero", FORGE_FAIL_DIVZERO, file, line);
    if (FORGE_UNLIKELY(a == (-9223372036854775807LL - 1) && b == -1)) forge_fail_loc("integer overflow", FORGE_FAIL_OVERFLOW, file, line);
    return a / b;
}
static long long forge_mod_loc(long long a, long long b, const char *file, int line) {
    if (FORGE_UNLIKELY(b == 0)) forge_fail_loc("division by zero", FORGE_FAIL_DIVZERO, file, line);
    if (FORGE_UNLIKELY(a == (-9223372036854775807LL - 1) && b == -1)) return 0;
    return a % b;
}

/* Weak references over [int] (Top-500 #26): a runtime table
   of non-owning handles. weak_new registers the array's
   current buffer without gaining a holder; upgrade reads
   it back while it is alive, or reports dead after the
   last strong holder freed it. Push is the only operation
   that moves the buffer or changes len/cap (index
   assignment writes in place), so forge_int_push refreshes
   live entries after every push; a copy-on-write push
   gives the pusher a new ref, so the old entries (still
   pointing at the original array) are correctly untouched.
   Entries for dead arrays keep their ref pointer nulled
   (never dereferenced again) and their data pointer
   stale-but-unread: upgrade checks alive first. Dead slots are
   reused (audit item I), so the table is bounded by the peak LIVE
   weak count, not by the total number of weak_new calls; a weak id
   packs a generation with its slot index, so a reused slot never
   aliases a dead id a caller still holds. */
typedef struct { long long *ref; long long *data; long long len; long long cap; int alive; long long gen; } ForgeWeakEntry;
static ForgeWeakEntry *forge_weak_table = NULL;
static long long forge_weak_len = 0;
static long long forge_weak_cap = 0;
/* Every weak-table access is serialized by forge_weak_mu (audit
   item A): weak_new / weak_upgrade / weak_sync / last-drop can run
   in spawned tasks. forge_weak_get incs the refcount while holding
   the mutex, and the last drop (forge_int_array_free) marks the
   entry dead while holding it, so an upgrade can never resurrect
   an array that is being freed. */
static long long forge_weak_register(ForgeIntArray a) {
    __atomic_add_fetch(&forge_weak_live, 1, __ATOMIC_ACQ_REL);
    pthread_mutex_lock(&forge_weak_mu);
    long long id = -1;
    for (long long i = 0; i < forge_weak_len; i++) {
        if (!forge_weak_table[i].alive) { id = i; break; }
    }
    if (id < 0) {
        if (forge_weak_len >= forge_weak_cap) {
            long long nc = forge_weak_cap ? forge_weak_cap * 2 : 8;
            ForgeWeakEntry *nt = (ForgeWeakEntry *)realloc(forge_weak_table, sizeof(ForgeWeakEntry) * (size_t)nc);
            if (!nt) { pthread_mutex_unlock(&forge_weak_mu); forge_fail("out of memory", FORGE_FAIL_OOM); }
            forge_weak_table = nt; forge_weak_cap = nc;
        }
        id = forge_weak_len++;
        forge_weak_table[id].gen = 0;
    }
    ForgeWeakEntry *e = &forge_weak_table[id];
    e->ref = a.ref; e->data = a.data; e->len = a.len; e->cap = a.cap; e->alive = 1;
    e->gen++;
    long long out = (e->gen << 32) | id;
    pthread_mutex_unlock(&forge_weak_mu);
    return out;
}
static void forge_weak_sync(ForgeIntArray *a) {
    if (!a->ref) return;
    if (__atomic_load_n(&forge_weak_live, __ATOMIC_ACQUIRE) == 0)
        return;
    pthread_mutex_lock(&forge_weak_mu);
    for (long long i = 0; i < forge_weak_len; i++) {
        ForgeWeakEntry *e = &forge_weak_table[i];
        if (e->alive && e->ref == a->ref) { e->data = a->data; e->len = a->len; e->cap = a->cap; }
    }
    pthread_mutex_unlock(&forge_weak_mu);
}
static void forge_weak_dead_locked(long long *ref) {
    for (long long i = 0; i < forge_weak_len; i++) {
        ForgeWeakEntry *e = &forge_weak_table[i];
        if (e->alive && e->ref == ref) { e->alive = 0; e->ref = NULL;
            __atomic_sub_fetch(&forge_weak_live, 1, __ATOMIC_ACQ_REL); }
    }
}
static void forge_weak_dead(long long *ref) {
    if (!ref) return;
    pthread_mutex_lock(&forge_weak_mu);
    forge_weak_dead_locked(ref);
    pthread_mutex_unlock(&forge_weak_mu);
}
static int forge_weak_get(long long id, ForgeIntArray *out) {
    long long idx = id & 0xFFFFFFFFLL;
    long long gen = id >> 32;
    pthread_mutex_lock(&forge_weak_mu);
    if (idx >= forge_weak_len) { pthread_mutex_unlock(&forge_weak_mu); return 0; }
    ForgeWeakEntry *e = &forge_weak_table[idx];
    if (!e->alive || e->gen != gen) { pthread_mutex_unlock(&forge_weak_mu); return 0; }
    out->data = e->data; out->len = e->len; out->cap = e->cap; out->ref = e->ref;
    forge_arr_inc(out->ref);
    pthread_mutex_unlock(&forge_weak_mu);
    return 1;
}

/* Push fast path (perf slice, 30 Dec 2026): the sieve profile
   showed a non-inlined forge_int_push call per element (5M calls,
   each paying the COW atomic load, the weak-sync atomic load and
   the call/return register traffic). The wrapper below inlines
   the common case -- spare capacity, unshared buffer -- into the
   caller; COW detach, geometric growth and the weak sync stay in
   the out-of-line slow path. The refcount read is the same
   acquire atomic load the slow path uses, so a shared array
   still detaches before any write. SYNC_AFTER runs after a
   fast-path append: for [int] it is the weak-table sync check
   (an atomic load of the live count, the mutex + scan only when
   a weak entry exists), kept after the append so a weak_new
   racing the push still observes the new length. */
#define FORGE_ARRAY_HELPERS(CT, ST, FN, COPY, SYNC, SYNC_AFTER) \
static void FN##_push_slow(ST *a, CT v) { \
    if (a->ref && forge_ref_load(a->ref) > 1) { \
        /* Copy-on-write: this array is shared, so growing it
           in place would realloc the shared buffer and leave
           the other holders dangling on the freed pointer
           (a real double-free, found by the arena module).
           Duplicate the buffer under a fresh ref, then grow
           the private copy below. */ \
        long long oc = a->cap ? a->cap : 4; \
        CT *nd = (CT *)malloc(sizeof(CT) * (size_t)oc); \
        if (!nd) forge_fail("out of memory", FORGE_FAIL_OOM); \
        for (long long i = 0; i < a->len; i++) nd[i] = COPY; \
        forge_ref_dec(a->ref); \
        a->data = nd; a->cap = oc; a->ref = forge_arr_ref_new(); \
    } \
    if (a->len >= a->cap) { \
        long long nc = a->cap ? a->cap * 2 : 4; \
        CT *nd = (CT *)realloc(a->data, sizeof(CT) * (size_t)nc); \
        if (!nd) forge_fail("out of memory", FORGE_FAIL_OOM); \
        a->data = nd; a->cap = nc; \
    } \
    a->data[a->len++] = v; \
    SYNC \
} \
static FORGE_ALWAYS_INLINE void FN##_push(ST *a, CT v) { \
    if (FORGE_LIKELY(a->len < a->cap && \
            (!a->ref || \
             forge_ref_load(a->ref) <= 1))) { \
        a->data[a->len++] = v; \
        SYNC_AFTER \
        return; \
    } \
    FN##_push_slow(a, v); \
} \
static CT FN##_get(ST a, long long i) { \
    if (FORGE_UNLIKELY(i < 0 || i >= a.len)) forge_fail("array index out of bounds", FORGE_FAIL_BOUNDS); \
    return a.data[i]; \
} \
static CT FN##_get_loc(ST a, long long i, const char *file, int line) { \
    if (FORGE_UNLIKELY(i < 0 || i >= a.len)) forge_fail_oob_loc("array", i, a.len, file, line); \
    return a.data[i]; \
} \
static void FN##_set(ST *a, long long i, CT v) { \
    if (FORGE_UNLIKELY(i < 0 || i >= a->len)) forge_fail("array index out of bounds", FORGE_FAIL_BOUNDS); \
    a->data[i] = v; \
} \
static void FN##_set_loc(ST *a, long long i, CT v, const char *file, int line) { \
    if (FORGE_UNLIKELY(i < 0 || i >= a->len)) forge_fail_oob_loc("array", i, a->len, file, line); \
    a->data[i] = v; \
} \
static void FN##_reserve(ST *a, long long want) { \
    /* reserve(xs, n): capacity at least n, len unchanged. A \
       no-op when capacity already suffices (shared or not: \
       nothing is written). Growing a shared array detaches \
       first, exactly like push, so other holders keep their \
       buffer. Negative want traps in both modes. */ \
    if (FORGE_UNLIKELY(want < 0)) forge_fail("reserve: negative capacity", FORGE_FAIL_BOUNDS); \
    if (want <= a->cap) return; \
    if (a->ref && forge_ref_load(a->ref) > 1) { \
        CT *nd = (CT *)malloc(sizeof(CT) * (size_t)want); \
        if (!nd) forge_fail("out of memory", FORGE_FAIL_OOM); \
        for (long long i = 0; i < a->len; i++) nd[i] = COPY; \
        forge_ref_dec(a->ref); \
        a->data = nd; a->cap = want; a->ref = forge_arr_ref_new(); \
        SYNC \
        return; \
    } \
    CT *nd = (CT *)realloc(a->data, sizeof(CT) * (size_t)want); \
    if (!nd) forge_fail("out of memory", FORGE_FAIL_OOM); \
    a->data = nd; a->cap = want; \
    SYNC \
}

FORGE_ARRAY_HELPERS(long long, ForgeIntArray, forge_int, a->data[i], forge_weak_sync(a);, if (__atomic_load_n(&forge_weak_live, __ATOMIC_ACQUIRE) != 0) forge_weak_sync(a);)
FORGE_ARRAY_HELPERS(double, ForgeFloatArray, forge_float, a->data[i], , )
FORGE_ARRAY_HELPERS(bool, ForgeBoolArray, forge_bool, a->data[i], , )
FORGE_ARRAY_HELPERS(char *, ForgeStrArray, forge_str, forge_copy_str(a->data[i]), , )

/* fill(n, v): a fresh [T] of length n, every element v, in one
   allocation -- the sieve/DP-table constructor the push loop
   cannot be (push pays a bounds/refcount check and geometric
   realloc copying per element). Zero values go through calloc
   so the kernel/memset does the work. Non-zero 8-byte values
   seed one element then double with memcpy (perf slice,
   1 Jan 2027): glibc memcpy runs at full vector width with
   non-temporal stores on large buffers, where the scalar
   store loop it replaces was bound by store-port throughput
   on the 40 MB sieve table. Negative n traps in both modes
   (an explicit size request, unlike range's clamp). */
#define FORGE_FILL8(data, n, v) do { \
    if (n > 0) { \
        (data)[0] = (v); \
        long long _done = 1; \
        while (_done < (n)) { \
            long long _chunk = _done < (n) - _done ? _done : (n) - _done; \
            memcpy((data) + _done, (data), sizeof(*(data)) * (size_t)_chunk); \
            _done += _chunk; \
        } \
    } \
} while (0)
static ForgeIntArray forge_fill_int(long long n, long long v) {
    if (FORGE_UNLIKELY(n < 0)) forge_fail("fill: negative size", FORGE_FAIL_BOUNDS);
    ForgeIntArray a; a.len = n; a.cap = n; a.ref = forge_arr_ref_new();
    a.data = n ? (long long *)(v == 0 ? calloc((size_t)n, sizeof(long long))
                                      : malloc(sizeof(long long) * (size_t)n)) : NULL;
    if (n && !a.data) forge_fail("out of memory", FORGE_FAIL_OOM);
    if (v != 0) FORGE_FILL8(a.data, n, v);
    return a;
}
static ForgeFloatArray forge_fill_float(long long n, double v) {
    if (FORGE_UNLIKELY(n < 0)) forge_fail("fill: negative size", FORGE_FAIL_BOUNDS);
    ForgeFloatArray a; a.len = n; a.cap = n; a.ref = forge_arr_ref_new();
    a.data = n ? (double *)(v == 0.0 ? calloc((size_t)n, sizeof(double))
                                     : malloc(sizeof(double) * (size_t)n)) : NULL;
    if (n && !a.data) forge_fail("out of memory", FORGE_FAIL_OOM);
    if (v != 0.0) FORGE_FILL8(a.data, n, v);
    return a;
}
static ForgeBoolArray forge_fill_bool(long long n, bool v) {
    if (FORGE_UNLIKELY(n < 0)) forge_fail("fill: negative size", FORGE_FAIL_BOUNDS);
    ForgeBoolArray a; a.len = n; a.cap = n; a.ref = forge_arr_ref_new();
    a.data = n ? (bool *)(v == false ? calloc((size_t)n, sizeof(bool))
                                     : malloc(sizeof(bool) * (size_t)n)) : NULL;
    if (n && !a.data) forge_fail("out of memory", FORGE_FAIL_OOM);
    if (v) memset(a.data, 1, (size_t)n * sizeof(bool));
    return a;
}

static ForgeIntArray forge_range(long long n) {
    ForgeIntArray a;
    a.len = n > 0 ? n : 0;
    a.cap = a.len;
    a.data = a.len ? (long long *)malloc(sizeof(long long) * (size_t)a.len) : NULL;
    if (a.len && !a.data) forge_fail("out of memory", FORGE_FAIL_OOM);
    a.ref = forge_arr_ref_new();
    for (long long i = 0; i < a.len; i++) a.data[i] = i;
    return a;
}

static long long forge_clock_micros(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (long long)ts.tv_sec * 1000000LL + ts.tv_nsec / 1000;
}

static ForgeStrArray forge_args_global;

static bool forge_file_exists(const char *path) {
    FILE *f = fopen(path, "rb");
    if (!f) return false;
    fclose(f);
    return true;
}

static char *forge_read_file(const char *path) {
    FILE *f = fopen(path, "rb");
    if (!f) forge_fail("cannot read file", FORGE_FAIL_OTHER);
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    if (sz < 0) { fclose(f); forge_fail("cannot read file", FORGE_FAIL_OTHER); }
    fseek(f, 0, SEEK_SET);
    char *buf = forge_str_new_cap(0, sz);
    size_t got = fread(buf, 1, (size_t)sz, f);
    forge_str_set_len(buf, (long long)got);
    fclose(f);
    return buf;
}

static char *forge_getenv(const char *name) {
    /* getenv() builtin: the process environment value, or ""
       when unset (matching PvEnv's pvenv_get, so needs { env }
       code behaves the same against RealEnv and the fake).
       Returns a fresh header-carrying string; the environ
       entry itself is never handed out. */
    const char *v = getenv(name);
    if (!v) v = "";
    long long n = (long long)strlen(v);
    char *out = forge_str_new_cap(n, n);
    memcpy(out, v, (size_t)n + 1);
    return out;
}

static char *forge_read_line(void) {
    /* Chunked dynamic buffer (audit item B): the old static 8 KiB
       fgets buffer silently split or truncated any line longer than
       8 KiB, and was shared across threads. Reads until '\n' or
       EOF, growing as needed; a trailing carriage return is
       stripped, matching the old behaviour on CRLF input. */
    size_t cap = 256, n = 0;
    char *buf = (char *)malloc(cap);
    if (!buf) forge_fail("out of memory", FORGE_FAIL_OOM);
    int c;
    while ((c = fgetc(stdin)) != EOF && c != '\n') {
        if (n + 1 >= cap) {
            size_t nc = cap * 2;
            char *nb = (char *)realloc(buf, nc);
            if (!nb) { free(buf); forge_fail("out of memory", FORGE_FAIL_OOM); }
            buf = nb; cap = nc;
        }
        buf[n++] = (char)c;
    }
    while (n > 0 && buf[n-1] == '\r') buf[--n] = '\0';
    buf[n] = '\0';
    char *out = forge_str_new_cap((long long)n, (long long)n);
    memcpy(out, buf, n + 1);
    memset(buf, 0, cap);
    free(buf);
    return out;
}

// Raw 32-bit memory access for bare-metal code (Phase B of the
// freestanding track). Volatile so the compiler never optimises an
// MMIO access away, and deliberately UNCHECKED in every mode: a raw
// address is unsafe by definition, and safe-mode checks cannot judge
// whether an address is a valid device register.
static int64_t forge_peek32(int64_t addr) {
    return (int64_t)(*(volatile uint32_t *)(uintptr_t)addr);
}

static int64_t forge_poke32(int64_t addr, int64_t val) {
    *(volatile uint32_t *)(uintptr_t)addr = (uint32_t)val;
    return val;
}

/* Top-500 #46: errno of the most recent failed write (0 if no
   write has failed); read with the last_errno() builtin. Declared
   here, before its first user forge_write_file. */
static volatile long long forge_last_errno = 0;

static bool forge_write_file(const char *path, const char *content) {
    FILE *f = fopen(path, "wb");
    if (!f) { __atomic_store_n(&forge_last_errno, errno, __ATOMIC_SEQ_CST); return false; }
    fputs(content, f);
    fclose(f);
    return true;
}

static ForgeIntArray forge_read_bytes(const char *path) {
    FILE *f = fopen(path, "rb");
    if (!f) forge_fail("cannot read file", FORGE_FAIL_OTHER);
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    if (sz < 0) { fclose(f); forge_fail("cannot read file", FORGE_FAIL_OTHER); }
    fseek(f, 0, SEEK_SET);
    ForgeIntArray out; out.len = sz; out.cap = sz; out.ref = forge_arr_ref_new();
    out.data = sz ? (long long *)malloc(sizeof(long long) * (size_t)sz) : NULL;
    if (sz && !out.data) { fclose(f); forge_fail("out of memory", FORGE_FAIL_OOM); }
    unsigned char *raw = sz ? (unsigned char *)malloc((size_t)sz) : NULL;
    size_t got = sz ? fread(raw, 1, (size_t)sz, f) : 0;
    fclose(f);
    for (long i = 0; i < (long)got; i++) out.data[i] = raw[i];
    out.len = (long long)got;
    if (raw) memset(raw, 0, (size_t)sz);
    free(raw);
    return out;
}

static bool forge_write_bytes(const char *path, ForgeIntArray data) {
    FILE *f = fopen(path, "wb");
    if (!f) { __atomic_store_n(&forge_last_errno, errno, __ATOMIC_SEQ_CST); forge_int_array_free(data); return false; }
    bool ok = true;
    /* Buffered conversion (23 Dec 2026, ASCII-eyes port): the old
       fwrite(&byte, 1, 1, f) per byte cost ~106 ms per 1.46 MB
       frame and dominated framebuffer programs. Convert into a
       64 KiB stack chunk and fwrite the chunk; bytes written and
       failure shape are unchanged. */
    unsigned char chunk[65536];
    long long i = 0;
    while (ok && i < data.len) {
        long long n = data.len - i;
        if (n > 65536) n = 65536;
        for (long long j = 0; j < n; j++)
            chunk[j] = (unsigned char)(data.data[i + j] & 0xFF);
        if (fwrite(chunk, 1, (size_t)n, f) != (size_t)n) ok = false;
        i += n;
    }
    if (fclose(f) != 0) ok = false;
    /* Consume the param hold (mirrors Qasida fn params,
       which are freed at fn end): a fresh literal's hold
       is freed here, a shared array's param hold is just
       dec'd and the caller's hold survives. Without this,
       every write_bytes call leaked its input array. */
    forge_int_array_free(data);
    return ok;
}

/* Filesystem builtins (filesystem slice): thin libc
   wrappers. Error shapes follow the existing file builtins
   exactly (#46): bool ops record errno into forge_last_errno
   on failure; fatal ops forge_fail; stat_* return -1 on
   failure (errno via last_errno()); is_dir is false on any
   failure (file_exists shape). mkdir uses a fixed mode 0755
   (v1 limit, DESIGN.md FS-X3: umask still applies).
   POSIX-only, like the mmap block below. */
#ifndef _WIN32
static bool forge_mkdir(const char *path) {
    if (mkdir(path, 0755) != 0) { __atomic_store_n(&forge_last_errno, errno, __ATOMIC_SEQ_CST); return false; }
    return true;
}
static ForgeStrArray forge_readdir(const char *path) {
    DIR *d = opendir(path);
    if (!d) forge_fail("cannot read directory", FORGE_FAIL_OTHER);
    ForgeStrArray out;
    out.len = 0; out.cap = 8; out.ref = forge_arr_ref_new();
    out.data = (char **)malloc(sizeof(char *) * 8);
    if (!out.data) { closedir(d); forge_fail("out of memory", FORGE_FAIL_OOM); }
    struct dirent *de;
    while ((de = readdir(d)) != NULL) {
        if (strcmp(de->d_name, ".") == 0 || strcmp(de->d_name, "..") == 0) continue;
        forge_str_push(&out, forge_copy_str(de->d_name));
    }
    closedir(d);
    return out;
}
static bool forge_rename(const char *oldp, const char *newp) {
    if (rename(oldp, newp) != 0) { __atomic_store_n(&forge_last_errno, errno, __ATOMIC_SEQ_CST); return false; }
    return true;
}
static bool forge_symlink(const char *target, const char *linkpath) {
    if (symlink(target, linkpath) != 0) { __atomic_store_n(&forge_last_errno, errno, __ATOMIC_SEQ_CST); return false; }
    return true;
}
static char *forge_readlink(const char *path) {
    struct stat st;
    if (lstat(path, &st) != 0) forge_fail("cannot read link", FORGE_FAIL_OTHER);
    long long cap = st.st_size > 0 ? (long long)st.st_size + 1 : 4096;
    char *buf = forge_str_new_cap(0, cap - 1);
    long long n = (long long)readlink(path, buf, (size_t)cap - 1);
    if (n < 0) { forge_free_str(buf); forge_fail("cannot read link", FORGE_FAIL_OTHER); }
    forge_str_set_len(buf, n);
    return buf;
}
static bool forge_chmod(const char *path, long long mode) {
    if (chmod(path, (mode_t)mode) != 0) { __atomic_store_n(&forge_last_errno, errno, __ATOMIC_SEQ_CST); return false; }
    return true;
}
static bool forge_chown(const char *path, long long uid, long long gid) {
    if (chown(path, (uid_t)uid, (gid_t)gid) != 0) { __atomic_store_n(&forge_last_errno, errno, __ATOMIC_SEQ_CST); return false; }
    return true;
}
static long long forge_stat_mode(const char *path) {
    struct stat st;
    if (stat(path, &st) != 0) { __atomic_store_n(&forge_last_errno, errno, __ATOMIC_SEQ_CST); return -1; }
    return (long long)st.st_mode;
}
static long long forge_stat_uid(const char *path) {
    struct stat st;
    if (stat(path, &st) != 0) { __atomic_store_n(&forge_last_errno, errno, __ATOMIC_SEQ_CST); return -1; }
    return (long long)st.st_uid;
}
static long long forge_stat_gid(const char *path) {
    struct stat st;
    if (stat(path, &st) != 0) { __atomic_store_n(&forge_last_errno, errno, __ATOMIC_SEQ_CST); return -1; }
    return (long long)st.st_gid;
}
static bool forge_is_dir(const char *path) {
    struct stat st;
    if (stat(path, &st) != 0) { __atomic_store_n(&forge_last_errno, errno, __ATOMIC_SEQ_CST); return false; }
    return S_ISDIR(st.st_mode);
}
#endif
/* Memory-mapped files (Top-500 #31): a runtime table
   of mappings, keyed by an int id (Qasida has no
   pointer type, so the mapping cannot be an array
   value — array frees call free(), which would
   corrupt mmap'd memory). Writes go through
   MAP_SHARED into the file; close munmaps (which
   flushes). The table itself is never freed (one
   entry per mmap_open, no user data) — the same
   documented limit as the weak table. */
#ifndef _WIN32
#include <fcntl.h>
#include <sys/mman.h>
typedef struct { void *ptr; long long len; int fd; int alive; int rw; } ForgeMmapEntry;
static ForgeMmapEntry *forge_mmap_table = NULL;
static long long forge_mmap_len = 0;
static long long forge_mmap_cap = 0;
static long long forge_mmap_open(const char *path) {
    int fd = open(path, O_RDWR);
    int rw = 1;
    if (fd < 0 && (errno == EACCES || errno == EROFS)) {
        fd = open(path, O_RDONLY);
        rw = 0;
    }
    if (fd < 0) forge_fail("mmap: cannot open file", FORGE_FAIL_OTHER);
    struct stat st;
    if (fstat(fd, &st) != 0) { close(fd); forge_fail("mmap: cannot stat file", FORGE_FAIL_OTHER); }
    if (st.st_size == 0) { close(fd); forge_fail("mmap: cannot map an empty file", FORGE_FAIL_OTHER); }
    void *ptr = mmap(NULL, (size_t)st.st_size, rw ? (PROT_READ | PROT_WRITE) : PROT_READ, MAP_SHARED, fd, 0);
    if (ptr == MAP_FAILED) { close(fd); forge_fail("mmap: mapping failed", FORGE_FAIL_OTHER); }
    if (forge_mmap_len >= forge_mmap_cap) {
        long long nc = forge_mmap_cap ? forge_mmap_cap * 2 : 8;
        ForgeMmapEntry *nt = (ForgeMmapEntry *)realloc(forge_mmap_table, sizeof(ForgeMmapEntry) * (size_t)nc);
        if (!nt) { munmap(ptr, (size_t)st.st_size); close(fd); forge_fail("out of memory", FORGE_FAIL_OOM); }
        forge_mmap_table = nt; forge_mmap_cap = nc;
    }
    ForgeMmapEntry *e = &forge_mmap_table[forge_mmap_len];
    e->ptr = ptr; e->len = (long long)st.st_size; e->fd = fd; e->alive = 1; e->rw = rw;
    return forge_mmap_len++;
}
static long long forge_mmap_get(long long id, long long i) {
    if (id < 0 || id >= forge_mmap_len || !forge_mmap_table[id].alive) forge_fail("mmap: unknown mapping", FORGE_FAIL_OTHER);
    ForgeMmapEntry *e = &forge_mmap_table[id];
    if (i < 0 || i >= e->len) forge_fail("mmap index out of bounds", FORGE_FAIL_BOUNDS);
    return (long long)((unsigned char *)e->ptr)[i];
}
static void forge_mmap_set(long long id, long long i, long long v) {
    if (id < 0 || id >= forge_mmap_len || !forge_mmap_table[id].alive) forge_fail("mmap: unknown mapping", FORGE_FAIL_OTHER);
    ForgeMmapEntry *e = &forge_mmap_table[id];
    if (!e->rw) forge_fail("mmap: mapping is read-only", FORGE_FAIL_OTHER);
    if (i < 0 || i >= e->len) forge_fail("mmap index out of bounds", FORGE_FAIL_BOUNDS);
    ((unsigned char *)e->ptr)[i] = (unsigned char)(v & 0xFF);
}
static long long forge_mmap_grow(long long id, long long new_len) {
    if (id < 0 || id >= forge_mmap_len || !forge_mmap_table[id].alive) forge_fail("mmap: unknown mapping", FORGE_FAIL_OTHER);
    ForgeMmapEntry *e = &forge_mmap_table[id];
    if (!e->rw) forge_fail("mmap: mapping is read-only", FORGE_FAIL_OTHER);
    if (new_len <= e->len) forge_fail("mmap: new size must be larger than current size", FORGE_FAIL_OTHER);
    if (ftruncate(e->fd, (off_t)new_len) != 0) forge_fail("mmap: cannot grow file", FORGE_FAIL_OTHER);
    /* Map the grown file first: if this fails the old mapping
       is still valid (only the file grew). Then drop the old
       mapping and point the entry at the new one — the id
       stays the same, so holders keep working. */
    void *ptr = mmap(NULL, (size_t)new_len, PROT_READ | PROT_WRITE, MAP_SHARED, e->fd, 0);
    if (ptr == MAP_FAILED) forge_fail("mmap: remap failed", FORGE_FAIL_OTHER);
    munmap(e->ptr, (size_t)e->len);
    e->ptr = ptr; e->len = new_len;
    return new_len;
}
static long long forge_mmap_get32(long long id, long long i) {
    if (id < 0 || id >= forge_mmap_len || !forge_mmap_table[id].alive) forge_fail("mmap: unknown mapping", FORGE_FAIL_OTHER);
    ForgeMmapEntry *e = &forge_mmap_table[id];
    if (i < 0 || i > e->len - 4) forge_fail("mmap index out of bounds", FORGE_FAIL_BOUNDS);
    /* Little-endian word, assembled byte by byte (no
       alignment assumption, portable across hosts). The
       value is zero-extended, matching forge_peek32. */
    unsigned char *b = (unsigned char *)e->ptr + i;
    return (long long)((uint32_t)b[0] | ((uint32_t)b[1] << 8) |
                       ((uint32_t)b[2] << 16) | ((uint32_t)b[3] << 24));
}
static void forge_mmap_set32(long long id, long long i, long long v) {
    if (id < 0 || id >= forge_mmap_len || !forge_mmap_table[id].alive) forge_fail("mmap: unknown mapping", FORGE_FAIL_OTHER);
    ForgeMmapEntry *e = &forge_mmap_table[id];
    if (!e->rw) forge_fail("mmap: mapping is read-only", FORGE_FAIL_OTHER);
    if (i < 0 || i > e->len - 4) forge_fail("mmap index out of bounds", FORGE_FAIL_BOUNDS);
    unsigned char *b = (unsigned char *)e->ptr + i;
    uint32_t w = (uint32_t)(v & 0xFFFFFFFFLL);
    b[0] = (unsigned char)(w & 0xFF); b[1] = (unsigned char)((w >> 8) & 0xFF);
    b[2] = (unsigned char)((w >> 16) & 0xFF); b[3] = (unsigned char)((w >> 24) & 0xFF);
}
static void forge_mmap_close(long long id) {
    if (id < 0 || id >= forge_mmap_len || !forge_mmap_table[id].alive) forge_fail("mmap: already closed", FORGE_FAIL_OTHER);
    ForgeMmapEntry *e = &forge_mmap_table[id];
    munmap(e->ptr, (size_t)e->len);
    close(e->fd);
    e->alive = 0;
}
#else
#include <windows.h>
typedef struct { void *ptr; long long len; HANDLE hFile; HANDLE hMap; int alive; int rw; } ForgeMmapEntry;
static ForgeMmapEntry *forge_mmap_table = NULL;
static long long forge_mmap_len = 0;
static long long forge_mmap_cap = 0;
static long long forge_mmap_open(const char *path) {
    int rw = 1;
    HANDLE hFile = CreateFileA(path, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
                               NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (hFile == INVALID_HANDLE_VALUE && GetLastError() == ERROR_ACCESS_DENIED) {
        rw = 0;
        hFile = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ,
                            NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    }
    if (hFile == INVALID_HANDLE_VALUE) forge_fail("mmap: cannot open file", FORGE_FAIL_OTHER);
    LARGE_INTEGER sz;
    if (!GetFileSizeEx(hFile, &sz)) { CloseHandle(hFile); forge_fail("mmap: cannot stat file", FORGE_FAIL_OTHER); }
    if (sz.QuadPart == 0) { CloseHandle(hFile); forge_fail("mmap: cannot map an empty file", FORGE_FAIL_OTHER); }
    HANDLE hMap = CreateFileMappingA(hFile, NULL, rw ? PAGE_READWRITE : PAGE_READONLY, 0, 0, NULL);
    if (!hMap) { CloseHandle(hFile); forge_fail("mmap: mapping failed", FORGE_FAIL_OTHER); }
    void *ptr = MapViewOfFile(hMap, rw ? FILE_MAP_ALL_ACCESS : FILE_MAP_READ, 0, 0, 0);
    if (!ptr) { CloseHandle(hMap); CloseHandle(hFile); forge_fail("mmap: mapping failed", FORGE_FAIL_OTHER); }
    if (forge_mmap_len >= forge_mmap_cap) {
        long long nc = forge_mmap_cap ? forge_mmap_cap * 2 : 8;
        ForgeMmapEntry *nt = (ForgeMmapEntry *)realloc(forge_mmap_table, sizeof(ForgeMmapEntry) * (size_t)nc);
        if (!nt) { UnmapViewOfFile(ptr); CloseHandle(hMap); CloseHandle(hFile); forge_fail("out of memory", FORGE_FAIL_OOM); }
        forge_mmap_table = nt; forge_mmap_cap = nc;
    }
    ForgeMmapEntry *e = &forge_mmap_table[forge_mmap_len];
    e->ptr = ptr; e->len = (long long)sz.QuadPart; e->hFile = hFile; e->hMap = hMap; e->alive = 1; e->rw = rw;
    return forge_mmap_len++;
}
static long long forge_mmap_get(long long id, long long i) {
    if (id < 0 || id >= forge_mmap_len || !forge_mmap_table[id].alive) forge_fail("mmap: unknown mapping", FORGE_FAIL_OTHER);
    ForgeMmapEntry *e = &forge_mmap_table[id];
    if (i < 0 || i >= e->len) forge_fail("mmap index out of bounds", FORGE_FAIL_BOUNDS);
    return (long long)((unsigned char *)e->ptr)[i];
}
static void forge_mmap_set(long long id, long long i, long long v) {
    if (id < 0 || id >= forge_mmap_len || !forge_mmap_table[id].alive) forge_fail("mmap: unknown mapping", FORGE_FAIL_OTHER);
    ForgeMmapEntry *e = &forge_mmap_table[id];
    if (!e->rw) forge_fail("mmap: mapping is read-only", FORGE_FAIL_OTHER);
    if (i < 0 || i >= e->len) forge_fail("mmap index out of bounds", FORGE_FAIL_BOUNDS);
    ((unsigned char *)e->ptr)[i] = (unsigned char)(v & 0xFF);
}
static long long forge_mmap_grow(long long id, long long new_len) {
    (void)id; (void)new_len;
    forge_fail("mmap: grow is not supported on Windows yet", FORGE_FAIL_OTHER);
    return -1;
}
static long long forge_mmap_get32(long long id, long long i) {
    if (id < 0 || id >= forge_mmap_len || !forge_mmap_table[id].alive) forge_fail("mmap: unknown mapping", FORGE_FAIL_OTHER);
    ForgeMmapEntry *e = &forge_mmap_table[id];
    if (i < 0 || i > e->len - 4) forge_fail("mmap index out of bounds", FORGE_FAIL_BOUNDS);
    unsigned char *b = (unsigned char *)e->ptr + i;
    return (long long)((uint32_t)b[0] | ((uint32_t)b[1] << 8) |
                       ((uint32_t)b[2] << 16) | ((uint32_t)b[3] << 24));
}
static void forge_mmap_set32(long long id, long long i, long long v) {
    if (id < 0 || id >= forge_mmap_len || !forge_mmap_table[id].alive) forge_fail("mmap: unknown mapping", FORGE_FAIL_OTHER);
    ForgeMmapEntry *e = &forge_mmap_table[id];
    if (!e->rw) forge_fail("mmap: mapping is read-only", FORGE_FAIL_OTHER);
    if (i < 0 || i > e->len - 4) forge_fail("mmap index out of bounds", FORGE_FAIL_BOUNDS);
    unsigned char *b = (unsigned char *)e->ptr + i;
    uint32_t w = (uint32_t)(v & 0xFFFFFFFFLL);
    b[0] = (unsigned char)(w & 0xFF); b[1] = (unsigned char)((w >> 8) & 0xFF);
    b[2] = (unsigned char)((w >> 16) & 0xFF); b[3] = (unsigned char)((w >> 24) & 0xFF);
}
static void forge_mmap_close(long long id) {
    if (id < 0 || id >= forge_mmap_len || !forge_mmap_table[id].alive) forge_fail("mmap: already closed", FORGE_FAIL_OTHER);
    ForgeMmapEntry *e = &forge_mmap_table[id];
    UnmapViewOfFile(e->ptr);
    CloseHandle(e->hMap);
    CloseHandle(e->hFile);
    e->alive = 0;
}
#endif

static double forge_parse_float(const char *s) {
    char *end = NULL;
    double v = strtod(s, &end);
    if (end == s || *end != '\0') forge_fail("parse_float: not a number", FORGE_FAIL_OTHER);
    return v;
}

/* parse_int without strtoll (perf slice, 30 Dec 2026): strtoll
   pays locale + errno machinery per call and the analyzer calls
   it per row. This loop preserves strtoll's observable
   semantics exactly: leading C-locale whitespace skipped, one
   optional sign, at least one digit required, any trailing
   character (including whitespace) rejects, and overflow
   clamps to LLONG_MAX / LLONG_MIN instead of trapping (the old
   code ignored errno, so the clamp was the behaviour). */
static int forge_parse_int_impl(const char *s, long long *out) {
    const unsigned char *p = (const unsigned char *)s;
    while (*p == ' ' || *p == '\t' || *p == '\n' || *p == '\v' ||
           *p == '\f' || *p == '\r') p++;
    int neg = 0;
    if (*p == '+' || *p == '-') { neg = (*p == '-'); p++; }
    if (*p < '0' || *p > '9') return 0;
    unsigned long long limit = neg ? 9223372036854775808ULL
                                   : 9223372036854775807ULL;
    unsigned long long acc = 0;
    while (*p >= '0' && *p <= '9') {
        unsigned long long d = (unsigned long long)(*p - '0');
        if (acc > (limit - d) / 10ULL) acc = limit;
        else acc = acc * 10ULL + d;
        p++;
    }
    if (*p != '\0') return 0;
    *out = neg ? (acc == limit ? (-9223372036854775807LL - 1)
                               : -(long long)acc)
               : (long long)acc;
    return 1;
}
static long long forge_parse_int(const char *s) {
    long long v;
    if (!forge_parse_int_impl(s, &v)) forge_fail("parse_int: not an integer", FORGE_FAIL_OTHER);
    return v;
}
static double forge_parse_float_loc(const char *s, const char *file, int line) {
    char *end = NULL;
    double v = strtod(s, &end);
    if (end == s || *end != '\0') forge_fail_loc("parse_float: not a number", FORGE_FAIL_OTHER, file, line);
    return v;
}
static long long forge_parse_int_loc(const char *s, const char *file, int line) {
    long long v;
    if (!forge_parse_int_impl(s, &v)) forge_fail_loc("parse_int: not an integer", FORGE_FAIL_OTHER, file, line);
    return v;
}

// Slice 5 driver builtin: run a shell command, return its exit code
// (0-255), or -1 if system() fails or the child dies by signal.
// POSIX body; the MinGW fallback returns system()'s status directly.
// SECURITY (audit item 5): this runs `cmd` through the shell
// (system()), unsandboxed, with the program's full privileges: any
// part of `cmd` built from untrusted input is a shell-injection
// hole (e.g. run_command("ls " + user_input)). Never pass untrusted
// strings here; prefer run_command_argv(prog, args) below.
static int forge_run_command(const char *cmd) {
#ifndef _WIN32
    int rc = system(cmd);
    if (rc == -1) return -1;
    if (WIFEXITED(rc)) return WEXITSTATUS(rc);
    return -1;
#else
    return system(cmd);
#endif
}

// Shell-free argv process runner: executes `prog` directly with `args`
// (no /bin/sh or cmd.exe interpretation). Returns child exit status
// (0-255), or -1 on fork/spawn/signal failure.
static int forge_run_command_argv(const char *prog, ForgeStrArray args) {
    size_t n = (size_t)args.len;
    char **argv = (char **)malloc(sizeof(char *) * (n + 2));
    if (!argv) forge_fail("out of memory", FORGE_FAIL_OOM);
    argv[0] = (char *)prog;
    for (size_t i = 0; i < n; i++) argv[i + 1] = args.data[i];
    argv[n + 1] = NULL;
#ifndef _WIN32
    pid_t pid = fork();
    if (pid < 0) { free(argv); return -1; }
    if (pid == 0) {
        execvp(prog, argv);
        _exit(127);
    }
    free(argv);
    int status = 0;
    while (waitpid(pid, &status, 0) < 0) {
        if (errno != EINTR) return -1;
    }
    if (WIFEXITED(status)) return WEXITSTATUS(status);
    return -1;
#else
    intptr_t rc = _spawnvp(_P_WAIT, prog, (const char *const *)argv);
    free(argv);
    return rc < 0 ? -1 : (int)rc;
#endif
}

/* split, single-allocation arena (perf slice, 30 Dec 2026):
   the old form malloc'd every piece separately and pushed it
   through the geometric-growth array (30k mallocs + 30k frees
   for the analyzer's 10k CSV lines, the largest measured
   allocation churn in that profile). Now one scan counts the
   pieces and sizes the arena, one malloc holds the control
   block plus every piece (back-pointer + header + bytes), and
   the result array is allocated exact-size. Piece semantics
   are unchanged: each piece is an owned header string, freeing
   pieces in any order is safe, a piece copied out of the array
   outlives the array, and the last piece free wipes and
   releases the arena (see forge_free_str). A 1-byte separator
   scans with memchr; longer separators keep strstr. Empty
   separator keeps the old single-copy behaviour. */
/* Arena block allocation: a small arena reuses a wiped
   small-string cache block (allocated at class size, so the
   last-free return in forge_free_str_slow can file it back
   under the same class); anything larger, and every arena on
   a task thread, is a plain malloc. */
static ForgeStrArena *forge_arena_new(size_t arena, long long *cached,
                                      long long *total) {
    int cls = forge_cache_owner ? forge_str_cache_class(arena) : -1;
    ForgeStrArena *ar;
    if (cls >= 0) {
        if (forge_str_cache_n[cls] > 0) {
            ar = (ForgeStrArena *)forge_str_cache[cls];
            forge_str_cache[cls] = *(void **)ar;
            forge_str_cache_n[cls]--;
        } else {
            ar = (ForgeStrArena *)malloc(forge_str_cache_sizes[cls]);
        }
        *cached = 1;
        *total = (long long)forge_str_cache_sizes[cls];
    } else {
        ar = (ForgeStrArena *)malloc(arena);
        *cached = 0;
        *total = (long long)arena;
    }
    if (!ar) forge_fail("out of memory", FORGE_FAIL_OOM);
    return ar;
}

static ForgeStrArray forge_split(const char *s, const char *sep) {
    size_t sl = strlen(sep);
    if (sl == 0) {
        ForgeStrArray out; out.len = 0; out.cap = 8;
        out.ref = forge_arr_ref_new();
        out.data = (char **)malloc(sizeof(char *) * 8);
        if (!out.data) forge_fail("out of memory", FORGE_FAIL_OOM);
        forge_str_push(&out, forge_copy_str(s));
        return out;
    }
    size_t total_len = strlen(s);
    /* Small-input fast path (perf slice, 1 Jan 2027): a short
       1-byte-separator split (the analyzer's per-row CSV split)
       fits one largest-class cache block, so it is built in a
       single scan into a reused block -- no counting scan, no
       second scan, no malloc/free pair for the arena. If the
       pieces do not fit (many separators), the wiped block
       goes back to the cache and the general path below runs
       unchanged. Piece semantics and alloc_count accounting
       are identical to the general path. */
    if (sl == 1 && forge_cache_owner && total_len <= 64) {
        size_t block = forge_str_cache_sizes[4];
        ForgeStrArena *ar;
        if (forge_str_cache_n[4] > 0) {
            ar = (ForgeStrArena *)forge_str_cache[4];
            forge_str_cache[4] = *(void **)ar;
            forge_str_cache_n[4]--;
        } else {
            ar = (ForgeStrArena *)malloc(block);
            if (!ar) forge_fail("out of memory", FORGE_FAIL_OOM);
        }
        char *cur = (char *)(ar + 1);
        char *end = (char *)ar + block;
        char *tmp[4];
        long long pieces = 0;
        const char *start = s;
        size_t rem = total_len;
        int fits = 1;
        for (;;) {
            const char *hit = (const char *)memchr(start, sep[0], rem);
            size_t n = hit ? (size_t)(hit - start) : rem;
            size_t slot = sizeof(void *) + sizeof(ForgeStrHdr) + n + 1;
            slot = (slot + 7) & ~(size_t)7;
            if (pieces >= 4 || slot > (size_t)(end - cur)) {
                fits = 0;
                break;
            }
            *(ForgeStrArena **)cur = ar;
            ForgeStrHdr *h = (ForgeStrHdr *)(cur + sizeof(void *));
            h->magic = FORGE_STR_ARENA_MAGIC;
            h->len = (long long)n;
            h->cap = (long long)n;
            char *piece = (char *)(h + 1);
            memcpy(piece, start, n);
            piece[n] = '\0';
            tmp[pieces++] = piece;
            cur += slot;
            if (!hit) break;
            start = hit + 1;
            rem -= n + 1;
        }
        if (fits) {
            ar->live = pieces;
            ar->total = (long long)block;
            ar->cached = 1;
            ForgeStrArray out;
            out.len = pieces; out.cap = pieces;
            out.ref = forge_arr_ref_new();
            out.data = (char **)malloc(sizeof(char *) * (size_t)pieces);
            if (!out.data) forge_fail("out of memory", FORGE_FAIL_OOM);
            memcpy(out.data, tmp, sizeof(char *) * (size_t)pieces);
            forge_counter_inc(FORGE_CTR_STR_ALLOCS);
            return out;
        }
        memset(ar, 0, block);
        if (forge_str_cache_n[4] < 128) {
            *(void **)ar = forge_str_cache[4];
            forge_str_cache[4] = ar;
            forge_str_cache_n[4]++;
        } else {
            free(ar);
        }
    }
    long long pieces = 1;
    size_t arena = sizeof(ForgeStrArena);
    const char *start = s;
    size_t rem = total_len;
    for (;;) {
        const char *hit = sl == 1
            ? (const char *)memchr(start, sep[0], rem)
            : strstr(start, sep);
        size_t n = hit ? (size_t)(hit - start) : rem;
        size_t slot = sizeof(void *) + sizeof(ForgeStrHdr) + n + 1;
        slot = (slot + 7) & ~(size_t)7;
        if (slot > SIZE_MAX - arena)
            forge_fail("out of memory", FORGE_FAIL_OOM);
        arena += slot;
        if (!hit) break;
        pieces++;
        start = hit + sl;
        rem -= n + sl;
    }
    long long cached, total;
    ForgeStrArena *ar = forge_arena_new(arena, &cached, &total);
    ar->live = pieces;
    ar->total = total;
    ar->cached = cached;
    ForgeStrArray out;
    out.len = pieces; out.cap = pieces;
    out.ref = forge_arr_ref_new();
    out.data = (char **)malloc(sizeof(char *) * (size_t)pieces);
    if (!out.data) forge_fail("out of memory", FORGE_FAIL_OOM);
    char *cur = (char *)(ar + 1);
    start = s;
    rem = total_len;
    for (long long i = 0; i < pieces; i++) {
        const char *hit = sl == 1
            ? (const char *)memchr(start, sep[0], rem)
            : strstr(start, sep);
        size_t n = hit ? (size_t)(hit - start) : rem;
        *(ForgeStrArena **)cur = ar;
        ForgeStrHdr *h = (ForgeStrHdr *)(cur + sizeof(void *));
        h->magic = FORGE_STR_ARENA_MAGIC;
        h->len = (long long)n;
        h->cap = (long long)n;
        char *piece = (char *)(h + 1);
        memcpy(piece, start, n);
        piece[n] = '\0';
        out.data[i] = piece;
        size_t slot = sizeof(void *) + sizeof(ForgeStrHdr) + n + 1;
        cur += (slot + 7) & ~(size_t)7;
        if (hit) { start = hit + sl; rem -= n + sl; }
    }
    /* Preserve the old alloc_count accounting: the old form
       counted exactly one string allocation per split (the
       final piece's forge_copy_str); frees still count per
       piece, as before. */
    forge_counter_inc(FORGE_CTR_STR_ALLOCS);
    return out;
}

static char *forge_join(ForgeStrArray arr, const char *sep) {
    /* Cursor + memcpy (22 Dec 2026): strcat rescanned the buffer
       on every piece, O(n^2) on many pieces. The buffer is still
       exact-sized (sum of piece lengths plus separators); the cursor
       writes each byte once. Empty array -> empty string. */
    size_t sl = strlen(sep), total = 0;
    for (long long i = 0; i < arr.len; i++) total += strlen(arr.data[i]) + (i ? sl : 0);
    char *buf = forge_str_new_cap((long long)total, (long long)total);
    char *cur = buf;
    for (long long i = 0; i < arr.len; i++) {
        if (i) { memcpy(cur, sep, sl); cur += sl; }
        size_t n = strlen(arr.data[i]);
        memcpy(cur, arr.data[i], n); cur += n;
    }
    *cur = '\0';
    return buf;
}

static char *forge_substr(const char *s, long long start, long long len) {
    long long sl = (long long)strlen(s);
    if (start < 0 || start > sl) forge_fail("substr: start out of range", FORGE_FAIL_OTHER);
    if (len < 0) forge_fail("substr: negative length", FORGE_FAIL_OTHER);
    if (start + len > sl) len = sl - start;
    char *buf = forge_str_new_cap(len, len);
    memcpy(buf, s + start, (size_t)len);
    return buf;
}

static bool forge_starts_with(const char *s, const char *prefix) {
    return strncmp(s, prefix, strlen(prefix)) == 0;
}

static bool forge_ends_with(const char *s, const char *suffix) {
    size_t sl = strlen(s), fl = strlen(suffix);
    return sl >= fl && strcmp(s + sl - fl, suffix) == 0;
}

static char *forge_trim(const char *s) {
    while (*s == ' ' || *s == '\t' || *s == '\n' || *s == '\r') s++;
    size_t n = strlen(s);
    while (n > 0 && (s[n-1] == ' ' || s[n-1] == '\t' || s[n-1] == '\n' || s[n-1] == '\r')) n--;
    char *buf = forge_str_new_cap((long long)n, (long long)n);
    memcpy(buf, s, n);
    return buf;
}

static pthread_t forge_threads[1024];
static long long forge_thread_count = 0;
static long long forge_thread_joined[1024];

/* Top-500 #44: panic vs recover boundary. fail() on a spawned
   task's thread ends just that task and counts one panic here;
   fail() on the main thread still exits the process. A program
   reads the count with the panicked_tasks() builtin after a join. */
/* forge_in_task is defined above; spawn wrappers set it
   per task (panic boundary only, not cache gating). */
static volatile long long forge_panicked_total = 0;

static void forge_join_scope(long long start) {
    for (long long i = start; i < forge_thread_count; i++) {
        if (!forge_thread_joined[i]) {
            pthread_join(forge_threads[i], NULL);
            forge_thread_joined[i] = 1;
        }
    }
}
static void forge_join_threads(void) {
    forge_join_scope(0);
    forge_thread_count = 0;
    for (long long i = 0; i < 1024; i++) forge_thread_joined[i] = 0;
}

/* Shared atomic cells, bounded channels, deterministic gate.
   Handles are plain ints (tagged registry indices), so a handle
   can be passed as the single int argument of a spawned worker
   and used from any thread. The registry mutex only guards slot
   allocation/free; cell operations themselves are lock-free
   __atomic builtins on a cache-line-padded cell, and channel
   operations use the channel's own mutex + condition variables.
   Freeing a handle while another thread may still use it is a
   program error: free only after the scope that spawned the
   users has joined. A stale, freed, or wrong-kind handle traps
   instead of dereferencing freed memory. */
#define FORGE_ATOMIC_CAP 256
#define FORGE_CHAN_CAP 256
#define FORGE_ATOMIC_TAG 0xA00000LL
#define FORGE_CHAN_TAG 0xC00000LL
typedef struct {
    _Alignas(64) volatile long long value;
    char _pad[64 - sizeof(long long)];
    int live;
} ForgeAtomicCell;
static ForgeAtomicCell forge_atomics[FORGE_ATOMIC_CAP];
static pthread_mutex_t forge_registry_mu = PTHREAD_MUTEX_INITIALIZER;

static ForgeAtomicCell *forge_atomic_cell(long long h) {
    long long idx = h - FORGE_ATOMIC_TAG;
    if (idx < 0 || idx >= FORGE_ATOMIC_CAP || !forge_atomics[idx].live)
        forge_fail("atomic handle is not live (freed or wrong kind)",
                   FORGE_FAIL_OTHER);
    return &forge_atomics[idx];
}
static long long forge_atomic_new(long long init) {
    pthread_mutex_lock(&forge_registry_mu);
    for (long long i = 0; i < FORGE_ATOMIC_CAP; i++) {
        if (!forge_atomics[i].live) {
            forge_atomics[i].live = 1;
            __atomic_store_n(&forge_atomics[i].value, init,
                             __ATOMIC_SEQ_CST);
            pthread_mutex_unlock(&forge_registry_mu);
            return FORGE_ATOMIC_TAG + i;
        }
    }
    pthread_mutex_unlock(&forge_registry_mu);
    forge_fail("too many live atomic cells (max 256)", FORGE_FAIL_OOM);
}
static long long forge_atomic_load(long long h) {
    return __atomic_load_n(&forge_atomic_cell(h)->value,
                           __ATOMIC_SEQ_CST);
}
static long long forge_atomic_store(long long h, long long v) {
    __atomic_store_n(&forge_atomic_cell(h)->value, v, __ATOMIC_SEQ_CST);
    return v;
}
static long long forge_atomic_fetch_add(long long h, long long delta) {
    return __atomic_fetch_add(&forge_atomic_cell(h)->value, delta,
                              __ATOMIC_SEQ_CST);
}
static bool forge_atomic_cas(long long h, long long expected,
                             long long desired) {
    long long exp = expected;
    return __atomic_compare_exchange_n(&forge_atomic_cell(h)->value,
                                       &exp, desired, false,
                                       __ATOMIC_SEQ_CST,
                                       __ATOMIC_SEQ_CST);
}
static bool forge_atomic_free(long long h) {
    long long idx = h - FORGE_ATOMIC_TAG;
    pthread_mutex_lock(&forge_registry_mu);
    bool ok = idx >= 0 && idx < FORGE_ATOMIC_CAP
              && forge_atomics[idx].live;
    if (ok) forge_atomics[idx].live = 0;
    pthread_mutex_unlock(&forge_registry_mu);
    return ok;
}

typedef struct {
    long long *buf;
    long long cap, head, len;
    int closed, live;
    pthread_mutex_t mu;
    pthread_cond_t not_full, not_empty;
} ForgeChan;
static ForgeChan forge_chans[FORGE_CHAN_CAP];

static ForgeChan *forge_chan(long long h) {
    long long idx = h - FORGE_CHAN_TAG;
    if (idx < 0 || idx >= FORGE_CHAN_CAP || !forge_chans[idx].live)
        forge_fail("channel handle is not live (freed or wrong kind)",
                   FORGE_FAIL_OTHER);
    return &forge_chans[idx];
}
static long long forge_chan_new(long long cap) {
    if (cap < 1)
        forge_fail("chan_new capacity must be at least 1",
                   FORGE_FAIL_OTHER);
    pthread_mutex_lock(&forge_registry_mu);
    for (long long i = 0; i < FORGE_CHAN_CAP; i++) {
        if (!forge_chans[i].live) {
            ForgeChan *c = &forge_chans[i];
            c->buf = (long long *)malloc((size_t)cap * sizeof(long long));
            if (!c->buf) {
                pthread_mutex_unlock(&forge_registry_mu);
                forge_fail("out of memory", FORGE_FAIL_OOM);
            }
            c->cap = cap; c->head = 0; c->len = 0;
            c->closed = 0; c->live = 1;
            pthread_mutex_init(&c->mu, NULL);
            pthread_cond_init(&c->not_full, NULL);
            pthread_cond_init(&c->not_empty, NULL);
            pthread_mutex_unlock(&forge_registry_mu);
            return FORGE_CHAN_TAG + i;
        }
    }
    pthread_mutex_unlock(&forge_registry_mu);
    forge_fail("too many live channels (max 256)", FORGE_FAIL_OOM);
}
/* Blocking send: waits for space; false if the channel is closed
   (the value is not queued). */
static bool forge_chan_send(long long h, long long v) {
    ForgeChan *c = forge_chan(h);
    pthread_mutex_lock(&c->mu);
    while (c->len == c->cap && !c->closed)
        pthread_cond_wait(&c->not_full, &c->mu);
    if (c->closed) { pthread_mutex_unlock(&c->mu); return false; }
    c->buf[(c->head + c->len) % c->cap] = v;
    c->len++;
    pthread_cond_signal(&c->not_empty);
    pthread_mutex_unlock(&c->mu);
    return true;
}
static bool forge_chan_try_send(long long h, long long v) {
    ForgeChan *c = forge_chan(h);
    pthread_mutex_lock(&c->mu);
    if (c->closed || c->len == c->cap) {
        pthread_mutex_unlock(&c->mu);
        return false;
    }
    c->buf[(c->head + c->len) % c->cap] = v;
    c->len++;
    pthread_cond_signal(&c->not_empty);
    pthread_mutex_unlock(&c->mu);
    return true;
}
/* Blocking receive: waits for a value; queued values are still
   delivered after close. Traps when closed and drained. */
static long long forge_chan_recv(long long h) {
    ForgeChan *c = forge_chan(h);
    pthread_mutex_lock(&c->mu);
    while (c->len == 0 && !c->closed)
        pthread_cond_wait(&c->not_empty, &c->mu);
    if (c->len == 0) {
        pthread_mutex_unlock(&c->mu);
        forge_fail("chan_recv on a closed, drained channel",
                   FORGE_FAIL_OTHER);
    }
    long long v = c->buf[c->head];
    c->head = (c->head + 1) % c->cap;
    c->len--;
    pthread_cond_signal(&c->not_full);
    pthread_mutex_unlock(&c->mu);
    return v;
}
/* Non-blocking receive: [value] if one was queued, [] otherwise
   (empty, or closed and drained). */
static ForgeIntArray forge_chan_try_recv(long long h) {
    ForgeChan *c = forge_chan(h);
    ForgeIntArray a;
    a.len = 0; a.cap = 1; a.ref = forge_arr_ref_new();
    a.data = (long long *)malloc(sizeof(long long));
    if (!a.data) forge_fail("out of memory", FORGE_FAIL_OOM);
    pthread_mutex_lock(&c->mu);
    if (c->len > 0) {
        a.data[0] = c->buf[c->head];
        c->head = (c->head + 1) % c->cap;
        c->len--;
        a.len = 1;
        pthread_cond_signal(&c->not_full);
    }
    pthread_mutex_unlock(&c->mu);
    return a;
}
/* Close: no further sends; blocked senders wake and return
   false, receivers drain what is queued. True only for the
   first close. */
static bool forge_chan_close(long long h) {
    ForgeChan *c = forge_chan(h);
    pthread_mutex_lock(&c->mu);
    bool first = !c->closed;
    c->closed = 1;
    pthread_cond_broadcast(&c->not_full);
    pthread_cond_broadcast(&c->not_empty);
    pthread_mutex_unlock(&c->mu);
    return first;
}
static long long forge_chan_len(long long h) {
    ForgeChan *c = forge_chan(h);
    pthread_mutex_lock(&c->mu);
    long long n = c->len;
    pthread_mutex_unlock(&c->mu);
    return n;
}
static bool forge_chan_free(long long h) {
    long long idx = h - FORGE_CHAN_TAG;
    pthread_mutex_lock(&forge_registry_mu);
    bool ok = idx >= 0 && idx < FORGE_CHAN_CAP && forge_chans[idx].live;
    if (ok) {
        ForgeChan *c = &forge_chans[idx];
        c->live = 0;
        free(c->buf); c->buf = NULL;
        pthread_mutex_destroy(&c->mu);
        pthread_cond_destroy(&c->not_full);
        pthread_cond_destroy(&c->not_empty);
    }
    pthread_mutex_unlock(&forge_registry_mu);
    return ok;
}

/* Deterministic gate: seeded, replayable interleavings for
   structured tasks. det_gate_begin(seed, parties) arms the gate.
   Each of the `parties` spawned workers brackets every chunk of
   work with det_yield(id) calls, id being its stable party id in
   0..parties-1 (pass it as the spawn argument):

       det_yield(id);  chunk();  det_yield(id);

   Calls alternate acquire/release per party: an acquire waits
   until the seeded order for this round reaches this party and
   the previous party has released, so exactly one chunk runs at
   a time and the chunk order is identical on every run with the
   same seed and party count (splitmix64 shuffle per round).
   Taking the id as an argument, instead of claiming a slot on
   arrival, is what makes this reproducible: arrival order is
   exactly what varies between runs. Returns 1 on acquire, 0 on
   release. All parties must run the same number of chunks and
   must not block on anything else inside a chunk (a blocking
   chan_send to a full channel would stall the round); call
   det_gate_end() after the scope joins. */
#define FORGE_DET_MAX 64
static pthread_mutex_t forge_det_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t forge_det_cv = PTHREAD_COND_INITIALIZER;
static long long forge_det_parties = 0;
static long long forge_det_pos = 0;
static long long forge_det_runner = -1;
static long long forge_det_order[FORGE_DET_MAX];
static long long forge_det_holding[FORGE_DET_MAX];
static unsigned long long forge_det_rng = 0;

static unsigned long long forge_det_next(void) {
    /* splitmix64: deterministic across platforms and runs. */
    unsigned long long z = (forge_det_rng += 0x9E3779B97F4A7C15ULL);
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}
static void forge_det_shuffle(void) {
    for (long long i = 0; i < forge_det_parties; i++)
        forge_det_order[i] = i;
    for (long long i = forge_det_parties - 1; i > 0; i--) {
        long long j = (long long)(forge_det_next()
                                  % (unsigned long long)(i + 1));
        long long t = forge_det_order[i];
        forge_det_order[i] = forge_det_order[j];
        forge_det_order[j] = t;
    }
}
static bool forge_det_gate_begin(long long seed, long long parties) {
    if (parties < 1 || parties > FORGE_DET_MAX)
        forge_fail("det_gate_begin parties must be 1..64",
                   FORGE_FAIL_OTHER);
    pthread_mutex_lock(&forge_det_mu);
    if (forge_det_parties != 0) {
        pthread_mutex_unlock(&forge_det_mu);
        return false;
    }
    forge_det_parties = parties;
    forge_det_pos = 0;
    forge_det_runner = -1;
    forge_det_rng = (unsigned long long)seed;
    for (long long i = 0; i < FORGE_DET_MAX; i++)
        forge_det_holding[i] = 0;
    forge_det_shuffle();
    pthread_mutex_unlock(&forge_det_mu);
    return true;
}
static long long forge_det_yield(long long party) {
    pthread_mutex_lock(&forge_det_mu);
    if (forge_det_parties == 0) {
        pthread_mutex_unlock(&forge_det_mu);
        forge_fail("det_yield without det_gate_begin", FORGE_FAIL_OTHER);
    }
    if (party < 0 || party >= forge_det_parties) {
        pthread_mutex_unlock(&forge_det_mu);
        forge_fail("det_yield party id out of range", FORGE_FAIL_OTHER);
    }
    if (forge_det_holding[party]) {
        /* Release: hand the token to the next party in order. */
        forge_det_holding[party] = 0;
        forge_det_runner = -1;
        forge_det_pos++;
        if (forge_det_pos == forge_det_parties) {
            forge_det_pos = 0;
            forge_det_shuffle();
        }
        pthread_cond_broadcast(&forge_det_cv);
        pthread_mutex_unlock(&forge_det_mu);
        return 0;
    }
    /* Acquire: wait for my turn and a free token. */
    while (forge_det_runner != -1
           || forge_det_order[forge_det_pos] != party)
        pthread_cond_wait(&forge_det_cv, &forge_det_mu);
    forge_det_runner = party;
    forge_det_holding[party] = 1;
    pthread_mutex_unlock(&forge_det_mu);
    return 1;
}
static bool forge_det_gate_end(void) {
    pthread_mutex_lock(&forge_det_mu);
    bool was = forge_det_parties != 0;
    forge_det_parties = 0;
    forge_det_runner = -1;
    pthread_cond_broadcast(&forge_det_cv);
    pthread_mutex_unlock(&forge_det_mu);
    return was;
}

/* Typed workers + typed/string channels. spawn_task runs a
   typed function on a thread with owned copies of its typed
   arguments; its return value (any payload type the checker
   admits: scalar, str, struct, enum, tuple, array) is
   copied bytewise into a heap result slot, and join_task
   blocks on the slot, copies the value out, and consumes
   the slot. Ownership of heap fields inside the value moves
   with the bytes: the worker's fresh return value is owned
   by the slot until join hands it to the joiner. A worker
   that fail()s unwinds through pthread_exit; the generated
   wrapper's cleanup handler marks the slot panicked so
   join_task traps instead of hanging. Task threads register
   in forge_threads, so an enclosing scope (or main) joins
   them like spawn threads. tchan is the same bytewise-slot
   idea as a bounded blocking queue with a fixed element
   size; schan is the str specialisation over an int handle
   (send copies, recv transfers ownership). Stale, freed, or
   wrong-kind handles trap; freeing a channel while another
   thread may still use it is a program error. */
#define FORGE_TASK_CAP 256
#define FORGE_SCHAN_CAP 256
#define FORGE_TCHAN_CAP 256
#define FORGE_TASK_TAG 0xB00000LL
#define FORGE_SCHAN_TAG 0xD00000LL
#define FORGE_TCHAN_TAG 0xE00000LL
typedef struct { long long handle; long long arg; } ForgeTaskArg;
/* 128-byte aligned so neighbouring workers' completion
   state/mutex do not share a cache line (false sharing). */
typedef struct {
    _Alignas(128) int live;
    int state; /* 0 running, 1 done, 2 panicked */
    void *result;
    size_t size;
    pthread_mutex_t mu;
    pthread_cond_t cv;
} ForgeTaskSlot;
static ForgeTaskSlot forge_tasks[FORGE_TASK_CAP];
static pthread_mutex_t forge_thread_mu = PTHREAD_MUTEX_INITIALIZER;

static ForgeTaskSlot *forge_task_slot(long long h) {
    long long idx = h - FORGE_TASK_TAG;
    if (idx < 0 || idx >= FORGE_TASK_CAP || !forge_tasks[idx].live)
        forge_fail("worker handle is not live (already joined or "
                   "wrong kind)", FORGE_FAIL_OTHER);
    return &forge_tasks[idx];
}
static long long forge_task_new(size_t size) {
    pthread_mutex_lock(&forge_registry_mu);
    for (long long i = 0; i < FORGE_TASK_CAP; i++) {
        if (!forge_tasks[i].live) {
            ForgeTaskSlot *s = &forge_tasks[i];
            s->result = malloc(size ? size : 1);
            if (!s->result) {
                pthread_mutex_unlock(&forge_registry_mu);
                forge_fail("out of memory", FORGE_FAIL_OOM);
            }
            s->size = size; s->state = 0; s->live = 1;
            pthread_mutex_init(&s->mu, NULL);
            pthread_cond_init(&s->cv, NULL);
            pthread_mutex_unlock(&forge_registry_mu);
            return FORGE_TASK_TAG + i;
        }
    }
    pthread_mutex_unlock(&forge_registry_mu);
    forge_fail("too many live workers (max 256)", FORGE_FAIL_OOM);
}
static long long forge_task_start(long long h,
                                  void *(*fn)(void *),
                                  long long arg) {
    ForgeTaskArg *a = (ForgeTaskArg *)malloc(sizeof(ForgeTaskArg));
    if (!a) forge_fail("out of memory", FORGE_FAIL_OOM);
    a->handle = h; a->arg = arg;
    pthread_t t;
    if (pthread_create(&t, NULL, fn, a) != 0)
        forge_fail("could not start worker thread", FORGE_FAIL_OTHER);
    pthread_mutex_lock(&forge_thread_mu);
    if (forge_thread_count < 1024)
        forge_threads[forge_thread_count++] = t;
    else
        pthread_detach(t);
    pthread_mutex_unlock(&forge_thread_mu);
    return h;
}
/* Typed/multi-argument spawn: blob is the generated
   ForgeTaskArgs_<callee> struct (handle first, then owned
   argument copies); the wrapper extracts and frees it. */
static long long forge_task_start_blob(long long h,
                                       void *(*fn)(void *),
                                       void *blob) {
    pthread_t t;
    if (pthread_create(&t, NULL, fn, blob) != 0)
        forge_fail("could not start worker thread", FORGE_FAIL_OTHER);
    pthread_mutex_lock(&forge_thread_mu);
    if (forge_thread_count < 1024)
        forge_threads[forge_thread_count++] = t;
    else
        pthread_detach(t);
    pthread_mutex_unlock(&forge_thread_mu);
    return h;
}
static void forge_task_complete(long long h, const void *value,
                                size_t size) {
    ForgeTaskSlot *s = forge_task_slot(h);
    pthread_mutex_lock(&s->mu);
    memcpy(s->result, value, size);
    s->state = 1;
    pthread_cond_broadcast(&s->cv);
    pthread_mutex_unlock(&s->mu);
}
static void forge_task_panicked(void *hp) {
    long long h = (long long)(intptr_t)hp;
    long long idx = h - FORGE_TASK_TAG;
    if (idx < 0 || idx >= FORGE_TASK_CAP || !forge_tasks[idx].live)
        return;
    ForgeTaskSlot *s = &forge_tasks[idx];
    pthread_mutex_lock(&s->mu);
    if (s->state == 0) s->state = 2;
    pthread_cond_broadcast(&s->cv);
    pthread_mutex_unlock(&s->mu);
}
static bool forge_task_done(long long h) {
    ForgeTaskSlot *s = forge_task_slot(h);
    pthread_mutex_lock(&s->mu);
    bool done = s->state != 0;
    pthread_mutex_unlock(&s->mu);
    return done;
}
static void forge_task_join(long long h, void *out, size_t size) {
    ForgeTaskSlot *s = forge_task_slot(h);
    pthread_mutex_lock(&s->mu);
    while (s->state == 0)
        pthread_cond_wait(&s->cv, &s->mu);
    int state = s->state;
    if (state == 1) memcpy(out, s->result, size);
    pthread_mutex_unlock(&s->mu);
    pthread_mutex_lock(&forge_registry_mu);
    s->live = 0;
    free(s->result); s->result = NULL;
    pthread_mutex_destroy(&s->mu);
    pthread_cond_destroy(&s->cv);
    pthread_mutex_unlock(&forge_registry_mu);
    if (state == 2)
        forge_fail("join_task: worker panicked (fail() in worker)",
                   FORGE_FAIL_OTHER);
}

typedef struct {
    char **buf;
    long long cap, head, len;
    int closed, live;
    pthread_mutex_t mu;
    pthread_cond_t not_full, not_empty;
} ForgeSChan;
static ForgeSChan forge_schans[FORGE_SCHAN_CAP];
static ForgeSChan *forge_schan(long long h) {
    long long idx = h - FORGE_SCHAN_TAG;
    if (idx < 0 || idx >= FORGE_SCHAN_CAP || !forge_schans[idx].live)
        forge_fail("string channel handle is not live (freed or "
                   "wrong kind)", FORGE_FAIL_OTHER);
    return &forge_schans[idx];
}
static long long forge_schan_new(long long cap) {
    if (cap < 1)
        forge_fail("schan_new capacity must be at least 1",
                   FORGE_FAIL_OTHER);
    pthread_mutex_lock(&forge_registry_mu);
    for (long long i = 0; i < FORGE_SCHAN_CAP; i++) {
        if (!forge_schans[i].live) {
            ForgeSChan *c = &forge_schans[i];
            c->buf = (char **)malloc((size_t)cap * sizeof(char *));
            if (!c->buf) {
                pthread_mutex_unlock(&forge_registry_mu);
                forge_fail("out of memory", FORGE_FAIL_OOM);
            }
            c->cap = cap; c->head = 0; c->len = 0;
            c->closed = 0; c->live = 1;
            pthread_mutex_init(&c->mu, NULL);
            pthread_cond_init(&c->not_full, NULL);
            pthread_cond_init(&c->not_empty, NULL);
            pthread_mutex_unlock(&forge_registry_mu);
            return FORGE_SCHAN_TAG + i;
        }
    }
    pthread_mutex_unlock(&forge_registry_mu);
    forge_fail("too many live string channels (max 256)",
               FORGE_FAIL_OOM);
}
static bool forge_schan_send(long long h, const char *v) {
    ForgeSChan *c = forge_schan(h);
    char *copy = forge_copy_str(v);
    pthread_mutex_lock(&c->mu);
    while (c->len == c->cap && !c->closed)
        pthread_cond_wait(&c->not_full, &c->mu);
    if (c->closed) {
        pthread_mutex_unlock(&c->mu);
        forge_free_str(copy);
        return false;
    }
    c->buf[(c->head + c->len) % c->cap] = copy;
    c->len++;
    pthread_cond_signal(&c->not_empty);
    pthread_mutex_unlock(&c->mu);
    return true;
}
static bool forge_schan_try_send(long long h, const char *v) {
    ForgeSChan *c = forge_schan(h);
    pthread_mutex_lock(&c->mu);
    if (c->closed || c->len == c->cap) {
        pthread_mutex_unlock(&c->mu);
        return false;
    }
    c->buf[(c->head + c->len) % c->cap] = forge_copy_str(v);
    c->len++;
    pthread_cond_signal(&c->not_empty);
    pthread_mutex_unlock(&c->mu);
    return true;
}
static char *forge_schan_recv(long long h) {
    ForgeSChan *c = forge_schan(h);
    pthread_mutex_lock(&c->mu);
    while (c->len == 0 && !c->closed)
        pthread_cond_wait(&c->not_empty, &c->mu);
    if (c->len == 0) {
        pthread_mutex_unlock(&c->mu);
        forge_fail("schan_recv on a closed, drained channel",
                   FORGE_FAIL_OTHER);
    }
    char *v = c->buf[c->head];
    c->head = (c->head + 1) % c->cap;
    c->len--;
    pthread_cond_signal(&c->not_full);
    pthread_mutex_unlock(&c->mu);
    return v;
}
static ForgeStrArray forge_schan_try_recv(long long h) {
    ForgeSChan *c = forge_schan(h);
    ForgeStrArray a;
    a.len = 0; a.cap = 1; a.ref = forge_arr_ref_new();
    a.data = (char **)malloc(sizeof(char *));
    if (!a.data) forge_fail("out of memory", FORGE_FAIL_OOM);
    pthread_mutex_lock(&c->mu);
    if (c->len > 0) {
        a.data[0] = c->buf[c->head];
        c->head = (c->head + 1) % c->cap;
        c->len--;
        a.len = 1;
        pthread_cond_signal(&c->not_full);
    }
    pthread_mutex_unlock(&c->mu);
    return a;
}
static bool forge_schan_close(long long h) {
    ForgeSChan *c = forge_schan(h);
    pthread_mutex_lock(&c->mu);
    bool first = !c->closed;
    c->closed = 1;
    pthread_cond_broadcast(&c->not_full);
    pthread_cond_broadcast(&c->not_empty);
    pthread_mutex_unlock(&c->mu);
    return first;
}
static long long forge_schan_len(long long h) {
    ForgeSChan *c = forge_schan(h);
    pthread_mutex_lock(&c->mu);
    long long n = c->len;
    pthread_mutex_unlock(&c->mu);
    return n;
}
static bool forge_schan_free(long long h) {
    long long idx = h - FORGE_SCHAN_TAG;
    pthread_mutex_lock(&forge_registry_mu);
    bool ok = idx >= 0 && idx < FORGE_SCHAN_CAP
              && forge_schans[idx].live;
    if (ok) {
        ForgeSChan *c = &forge_schans[idx];
        c->live = 0;
        for (long long i = 0; i < c->len; i++)
            forge_free_str(c->buf[(c->head + i) % c->cap]);
        free(c->buf); c->buf = NULL;
        pthread_mutex_destroy(&c->mu);
        pthread_cond_destroy(&c->not_full);
        pthread_cond_destroy(&c->not_empty);
    }
    pthread_mutex_unlock(&forge_registry_mu);
    return ok;
}

typedef struct {
    unsigned char *buf;
    size_t elem;
    long long cap, head, len;
    int closed, live;
    pthread_mutex_t mu;
    pthread_cond_t not_full, not_empty;
} ForgeTChan;
static ForgeTChan forge_tchans[FORGE_TCHAN_CAP];
static ForgeTChan *forge_tchan(long long h) {
    long long idx = h - FORGE_TCHAN_TAG;
    if (idx < 0 || idx >= FORGE_TCHAN_CAP || !forge_tchans[idx].live)
        forge_fail("typed channel handle is not live (freed or "
                   "wrong kind)", FORGE_FAIL_OTHER);
    return &forge_tchans[idx];
}
static long long forge_tchan_new(long long cap, size_t elem) {
    if (cap < 1)
        forge_fail("tchan_new capacity must be at least 1",
                   FORGE_FAIL_OTHER);
    pthread_mutex_lock(&forge_registry_mu);
    for (long long i = 0; i < FORGE_TCHAN_CAP; i++) {
        if (!forge_tchans[i].live) {
            ForgeTChan *c = &forge_tchans[i];
            c->buf = (unsigned char *)malloc((size_t)cap * elem);
            if (!c->buf) {
                pthread_mutex_unlock(&forge_registry_mu);
                forge_fail("out of memory", FORGE_FAIL_OOM);
            }
            c->elem = elem;
            c->cap = cap; c->head = 0; c->len = 0;
            c->closed = 0; c->live = 1;
            pthread_mutex_init(&c->mu, NULL);
            pthread_cond_init(&c->not_full, NULL);
            pthread_cond_init(&c->not_empty, NULL);
            pthread_mutex_unlock(&forge_registry_mu);
            return FORGE_TCHAN_TAG + i;
        }
    }
    pthread_mutex_unlock(&forge_registry_mu);
    forge_fail("too many live typed channels (max 256)",
               FORGE_FAIL_OOM);
}
static bool forge_tchan_send(long long h, const void *v, size_t elem) {
    ForgeTChan *c = forge_tchan(h);
    if (elem != c->elem)
        forge_fail("typed channel element size mismatch",
                   FORGE_FAIL_OTHER);
    pthread_mutex_lock(&c->mu);
    while (c->len == c->cap && !c->closed)
        pthread_cond_wait(&c->not_full, &c->mu);
    if (c->closed) { pthread_mutex_unlock(&c->mu); return false; }
    memcpy(c->buf + (size_t)((c->head + c->len) % c->cap) * elem,
           v, elem);
    c->len++;
    pthread_cond_signal(&c->not_empty);
    pthread_mutex_unlock(&c->mu);
    return true;
}
static bool forge_tchan_try_send(long long h, const void *v,
                                 size_t elem) {
    ForgeTChan *c = forge_tchan(h);
    if (elem != c->elem)
        forge_fail("typed channel element size mismatch",
                   FORGE_FAIL_OTHER);
    pthread_mutex_lock(&c->mu);
    if (c->closed || c->len == c->cap) {
        pthread_mutex_unlock(&c->mu);
        return false;
    }
    memcpy(c->buf + (size_t)((c->head + c->len) % c->cap) * elem,
           v, elem);
    c->len++;
    pthread_cond_signal(&c->not_empty);
    pthread_mutex_unlock(&c->mu);
    return true;
}
static void forge_tchan_recv(long long h, void *out, size_t elem) {
    ForgeTChan *c = forge_tchan(h);
    if (elem != c->elem)
        forge_fail("typed channel element size mismatch",
                   FORGE_FAIL_OTHER);
    pthread_mutex_lock(&c->mu);
    while (c->len == 0 && !c->closed)
        pthread_cond_wait(&c->not_empty, &c->mu);
    if (c->len == 0) {
        pthread_mutex_unlock(&c->mu);
        forge_fail("tchan_recv on a closed, drained channel",
                   FORGE_FAIL_OTHER);
    }
    memcpy(out, c->buf + (size_t)c->head * elem, elem);
    c->head = (c->head + 1) % c->cap;
    c->len--;
    pthread_cond_signal(&c->not_full);
    pthread_mutex_unlock(&c->mu);
}
static bool forge_tchan_try_recv(long long h, void *out, size_t elem) {
    ForgeTChan *c = forge_tchan(h);
    if (elem != c->elem)
        forge_fail("typed channel element size mismatch",
                   FORGE_FAIL_OTHER);
    pthread_mutex_lock(&c->mu);
    if (c->len == 0) {
        pthread_mutex_unlock(&c->mu);
        return false;
    }
    memcpy(out, c->buf + (size_t)c->head * elem, elem);
    c->head = (c->head + 1) % c->cap;
    c->len--;
    pthread_cond_signal(&c->not_full);
    pthread_mutex_unlock(&c->mu);
    return true;
}
static bool forge_tchan_close(long long h) {
    ForgeTChan *c = forge_tchan(h);
    pthread_mutex_lock(&c->mu);
    bool first = !c->closed;
    c->closed = 1;
    pthread_cond_broadcast(&c->not_full);
    pthread_cond_broadcast(&c->not_empty);
    pthread_mutex_unlock(&c->mu);
    return first;
}
static long long forge_tchan_len(long long h) {
    ForgeTChan *c = forge_tchan(h);
    pthread_mutex_lock(&c->mu);
    long long n = c->len;
    pthread_mutex_unlock(&c->mu);
    return n;
}
static bool forge_tchan_live(long long h) {
    long long idx = h - FORGE_TCHAN_TAG;
    return idx >= 0 && idx < FORGE_TCHAN_CAP
           && forge_tchans[idx].live;
}
static bool forge_tchan_free(long long h) {
    long long idx = h - FORGE_TCHAN_TAG;
    pthread_mutex_lock(&forge_registry_mu);
    bool ok = idx >= 0 && idx < FORGE_TCHAN_CAP
              && forge_tchans[idx].live;
    if (ok) {
        ForgeTChan *c = &forge_tchans[idx];
        c->live = 0;
        free(c->buf); c->buf = NULL;
        pthread_mutex_destroy(&c->mu);
        pthread_cond_destroy(&c->not_full);
        pthread_cond_destroy(&c->not_empty);
    }
    pthread_mutex_unlock(&forge_registry_mu);
    return ok;
}

/* HTTPS proxy (CONNECT) support, native backend only.
   Env: https_proxy (else HTTPS_PROXY), form http://[user[:pass]@]host[:port]
   (bare host[:port] also works; port defaults to 8080). Only plain HTTP
   proxies are honoured; any other scheme is ignored and the connection
   goes direct, as before. no_proxy (else NO_PROXY) lists hosts that
   bypass the proxy: comma-separated, exact match, leading-dot suffix
   match, or "*" for all. Plain http:// URLs never use a proxy.
   Caller provides phost[256], pport[16], pauth[512]. */
static int forge_ieq_n(const char *a, const char *b, size_t n) {
    for (size_t i = 0; i < n; i++) {
        char ca = a[i], cb = b[i];
        if (ca >= 'A' && ca <= 'Z') ca = (char)(ca - 'A' + 'a');
        if (cb >= 'A' && cb <= 'Z') cb = (char)(cb - 'A' + 'a');
        if (ca != cb) return 0;
    }
    return 1;
}

static int forge_ieq(const char *a, const char *b) {
    size_t la = strlen(a), lb = strlen(b);
    return la == lb && forge_ieq_n(a, b, la);
}

static void forge_b64(const unsigned char *in, size_t len, char *out) {
    static const char tbl[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    size_t i = 0, o = 0;
    while (i + 3 <= len) {
        out[o++] = tbl[in[i] >> 2];
        out[o++] = tbl[((in[i] & 3) << 4) | (in[i + 1] >> 4)];
        out[o++] = tbl[((in[i + 1] & 15) << 2) | (in[i + 2] >> 6)];
        out[o++] = tbl[in[i + 2] & 63];
        i += 3;
    }
    if (len - i == 1) {
        out[o++] = tbl[in[i] >> 2];
        out[o++] = tbl[(in[i] & 3) << 4];
        out[o++] = '='; out[o++] = '=';
    } else if (len - i == 2) {
        out[o++] = tbl[in[i] >> 2];
        out[o++] = tbl[((in[i] & 3) << 4) | (in[i + 1] >> 4)];
        out[o++] = tbl[(in[i + 1] & 15) << 2];
        out[o++] = '=';
    }
    out[o] = '\0';
}

/* 1 = use proxy (phost/pport/pauth filled, pauth may be ""), 0 = direct,
   -1 = proxy env present but unusable (caller fails loudly). */
static int forge_proxy_for(const char *host, char *phost, char *pport, char *pauth) {
    const char *np = getenv("no_proxy");
    if (!np) np = getenv("NO_PROXY");
    if (np) {
        const char *p = np;
        while (*p) {
            while (*p == ' ' || *p == '\t') p++;
            const char *e = p;
            while (*e && *e != ',') e++;
            size_t n = (size_t)(e - p);
            while (n > 0 && (p[n - 1] == ' ' || p[n - 1] == '\t')) n--;
            if (n == 1 && p[0] == '*') return 0;
            if (n > 0 && n < 256) {
                char entry[256];
                memcpy(entry, p, n); entry[n] = '\0';
                if (forge_ieq(entry, host)) return 0;
                if (entry[0] == '.') {
                    size_t hl = strlen(host), el = strlen(entry);
                    if ((hl >= el && forge_ieq_n(host + hl - el, entry, el)) ||
                        forge_ieq(entry + 1, host)) return 0;
                }
            }
            p = e;
            if (*p == ',') p++;
        }
    }
    const char *px = getenv("https_proxy");
    if (!px) px = getenv("HTTPS_PROXY");
    if (!px || !*px) return 0;
    const char *s = px;
    const char *scheme = strstr(px, "://");
    if (scheme) {
        if (!((scheme - px) == 4 && forge_ieq_n(px, "http", 4))) return 0;
        s = scheme + 3;
    }
    /* s = [user[:pass]@]host[:port][/...] */
    const char *slash = strchr(s, '/');
    size_t auth_len = slash ? (size_t)(slash - s) : strlen(s);
    if (auth_len == 0 || auth_len >= 512) return -1;
    char spec[512];
    memcpy(spec, s, auth_len); spec[auth_len] = '\0';
    pauth[0] = '\0';
    const char *at = strchr(spec, '@');
    const char *hp = spec;
    if (at) {
        size_t ulen = (size_t)(at - spec);
        if (ulen == 0 || ulen > 300) return -1;
        char userpass[301];
        memcpy(userpass, spec, ulen); userpass[ulen] = '\0';
        forge_b64((unsigned char *)userpass, ulen, pauth);
        /* Audit item 6: the credentials go to the proxy as a Basic
           auth header over a plain TCP CONNECT, i.e. in cleartext
           to the proxy. Warn once per process. */
        { static int warned = 0; if (!__atomic_exchange_n(&warned, 1, __ATOMIC_RELAXED)) fprintf(stderr, "qasida: warning: proxy credentials are sent in cleartext to the proxy (Basic auth over a plain TCP CONNECT); prefer a local proxy or a credentials-free proxy URL\n"); }
        hp = at + 1;
    }
    if (hp[0] == '[') return -1; /* IPv6 proxy literals not supported */
    if (hp[0] == '\0') return -1;
    const char *colon = strchr(hp, ':');
    if (colon) {
        size_t hn = (size_t)(colon - hp);
        if (hn == 0 || hn >= 256) return -1;
        memcpy(phost, hp, hn); phost[hn] = '\0';
        const char *pp = colon + 1;
        size_t pl = strlen(pp);
        if (pp[0] == '\0' || pl >= 16) return -1;
        memcpy(pport, pp, pl + 1);
    } else {
        size_t hl = strlen(hp);
        if (hl >= 256) return -1;
        memcpy(phost, hp, hl + 1);
        memcpy(pport, "8080", 5);
    }
    return 1;
}

static char *forge_https_get(const char *url) {
#if (defined(_WIN32) && !defined(FORGE_HAVE_OPENSSL)) || defined(FORGE_NO_OPENSSL)
    (void)url;
    forge_fail("https_get: HTTPS is not supported in this build (rebuild with OpenSSL to enable it)", FORGE_FAIL_OTHER);
    return NULL;
#else
    forge_sock_init();
    // https://host[:port]/path, with certificate verification on.
    const char *rest = url + 8;
    const char *slash = strchr(rest, '/');
    char hostport[256];
    const char *path = "/";
    if (slash) {
        size_t hl = (size_t)(slash - rest);
        if (hl >= sizeof(hostport)) forge_fail("https_get: host too long", FORGE_FAIL_OTHER);
        memcpy(hostport, rest, hl); hostport[hl] = '\0';
        path = slash;
    } else {
        if (strlen(rest) >= sizeof(hostport)) forge_fail("https_get: host too long", FORGE_FAIL_OTHER);
        memcpy(hostport, rest, strlen(rest) + 1);
    }
    char host[256]; char portstr[16] = "443";
    char *colon = strchr(hostport, ':');
    if (colon) { size_t hl = (size_t)(colon - hostport); memcpy(host, hostport, hl); host[hl] = '\0'; size_t pl = strlen(colon + 1); if (pl >= sizeof(portstr)) forge_fail("https_get: port too long", FORGE_FAIL_OTHER); memcpy(portstr, colon + 1, pl + 1); }
    else memcpy(host, hostport, strlen(hostport) + 1);
    /* Proxy: only HTTPS uses CONNECT. Plain http:// stays direct. */
    char phost[256]; char pport[16]; char pauth[512];
    int px = forge_proxy_for(host, phost, pport, pauth);
    if (px < 0) forge_fail("https_get: cannot parse https_proxy", FORGE_FAIL_OTHER);
    const char *conn_host = (px == 1) ? phost : host;
    const char *conn_port = (px == 1) ? pport : portstr;
    struct addrinfo hints; memset(&hints, 0, sizeof(hints));
    hints.ai_family = AF_UNSPEC; hints.ai_socktype = SOCK_STREAM;
    struct addrinfo *res = NULL;
    if (getaddrinfo(conn_host, conn_port, &hints, &res) != 0) forge_fail("https_get: cannot resolve host", FORGE_FAIL_OTHER);
    forge_sock_t sock = FORGE_SOCK_INVALID;
    for (struct addrinfo *ai = res; ai != NULL; ai = ai->ai_next) {
        sock = socket(ai->ai_family, ai->ai_socktype, ai->ai_protocol);
        if (sock == FORGE_SOCK_INVALID) continue;
        if (connect(sock, ai->ai_addr, ai->ai_addrlen) == 0) break;
        forge_sock_close(sock); sock = FORGE_SOCK_INVALID;
    }
    freeaddrinfo(res);
    if (sock == FORGE_SOCK_INVALID) forge_fail("https_get: cannot connect", FORGE_FAIL_OTHER);
    if (px == 1) {
        /* CONNECT handshake; afterwards the socket carries TLS as usual. */
        char creq[2048];
        int cn;
        if (pauth[0])
            cn = snprintf(creq, sizeof(creq), "CONNECT %s:%s HTTP/1.1\r\nHost: %s:%s\r\nProxy-Authorization: Basic %s\r\n\r\n", host, portstr, host, portstr, pauth);
        else
            cn = snprintf(creq, sizeof(creq), "CONNECT %s:%s HTTP/1.1\r\nHost: %s:%s\r\n\r\n", host, portstr, host, portstr);
        if (cn < 0 || (size_t)cn >= sizeof(creq)) { forge_sock_close(sock); forge_fail("https_get: proxy CONNECT request too long", FORGE_FAIL_OTHER); }
        if (send(sock, creq, (size_t)cn, 0) < 0) { forge_sock_close(sock); forge_fail("https_get: proxy CONNECT failed", FORGE_FAIL_OTHER); }
        char resp[8192]; size_t rlen = 0; int done = 0;
        while (rlen + 1024 < sizeof(resp)) {
            ssize_t got = recv(sock, resp + rlen, sizeof(resp) - rlen - 1, 0);
            if (got <= 0) break;
            rlen += (size_t)got; resp[rlen] = '\0';
            if (strstr(resp, "\r\n\r\n")) { done = 1; break; }
        }
        if (!done) { forge_sock_close(sock); forge_fail("https_get: proxy CONNECT failed (no response)", FORGE_FAIL_OTHER); }
        int status = 0;
        if (sscanf(resp, "HTTP/%*s %d", &status) != 1 || status != 200) { forge_sock_close(sock); forge_fail("https_get: proxy CONNECT refused", FORGE_FAIL_OTHER); }
    }
    SSL_CTX *ctx = SSL_CTX_new(TLS_client_method());
    if (!ctx) { forge_sock_close(sock); forge_fail("https_get: cannot create SSL context", FORGE_FAIL_OTHER); }
    SSL_CTX_set_default_verify_paths(ctx);
    /* Top-500 #452: verify the chain AND the hostname. Chain-only
       verification (the previous behaviour) accepts any valid
       certificate for any name; SSL_VERIFY_PEER plus
       SSL_set1_host makes OpenSSL check the leaf against the
       host we asked for, and SSL_get_verify_result below is the
       belt-and-braces check on the outcome. */
    SSL_CTX_set_verify(ctx, SSL_VERIFY_PEER, NULL);
    SSL *ssl = SSL_new(ctx);
    SSL_set_tlsext_host_name(ssl, host);
    if (SSL_set1_host(ssl, host) != 1) { SSL_free(ssl); SSL_CTX_free(ctx); forge_sock_close(sock); forge_fail("https_get: cannot set hostname for certificate verification", FORGE_FAIL_OTHER); }
    SSL_set_fd(ssl, (int)sock);
    if (SSL_connect(ssl) != 1) { SSL_free(ssl); SSL_CTX_free(ctx); forge_sock_close(sock); forge_fail("https_get: TLS handshake failed", FORGE_FAIL_OTHER); }
    if (SSL_get_verify_result(ssl) != X509_V_OK || SSL_get_peer_certificate(ssl) == NULL) { SSL_free(ssl); SSL_CTX_free(ctx); forge_sock_close(sock); forge_fail("https_get: certificate verification failed", FORGE_FAIL_OTHER); }
    char req[1024];
    snprintf(req, sizeof(req), "GET %s HTTP/1.0\r\nHost: %s\r\nConnection: close\r\n\r\n", path, host);
    SSL_write(ssl, req, (int)strlen(req));
    size_t cap = 8192, len = 0;
    char *buf = (char *)malloc(cap);
    int got;
    while ((got = SSL_read(ssl, buf + len, (int)(cap - len - 1))) > 0) {
        len += (size_t)got;
        if (len + 1024 >= cap) { cap *= 2; buf = (char *)realloc(buf, cap); }
    }
    SSL_free(ssl); SSL_CTX_free(ctx); forge_sock_close(sock);
    buf[len] = '\0';
    char *sep = strstr(buf, "\r\n\r\n");
    if (!sep) forge_fail("https_get: bad HTTP response", FORGE_FAIL_OTHER);
    { char *body = forge_copy_str(sep + 4); memset(buf, 0, (size_t)len); free(buf); return body; }
#endif
}

static char *forge_http_get(const char *url) {
    forge_sock_init();
    if (strncmp(url, "https://", 8) == 0) return forge_https_get(url);
    if (strncmp(url, "http://", 7) != 0) forge_fail("http_get: URL must start with http:// or https://", FORGE_FAIL_OTHER);
    const char *rest = url + 7;
    const char *slash = strchr(rest, '/');
    char hostport[256];
    const char *path = "/";
    if (slash) {
        size_t hl = (size_t)(slash - rest);
        if (hl >= sizeof(hostport)) forge_fail("http_get: host too long", FORGE_FAIL_OTHER);
        memcpy(hostport, rest, hl); hostport[hl] = '\0';
        path = slash;
    } else {
        if (strlen(rest) >= sizeof(hostport)) forge_fail("http_get: host too long", FORGE_FAIL_OTHER);
        memcpy(hostport, rest, strlen(rest) + 1);
    }
    char host[256]; char portstr[16] = "80";
    char *colon = strchr(hostport, ':');
    if (colon) { size_t hl = (size_t)(colon - hostport); memcpy(host, hostport, hl); host[hl] = '\0'; size_t pl = strlen(colon + 1); if (pl >= sizeof(portstr)) forge_fail("http_get: port too long", FORGE_FAIL_OTHER); memcpy(portstr, colon + 1, pl + 1); }
    else memcpy(host, hostport, strlen(hostport) + 1);
    struct addrinfo hints; memset(&hints, 0, sizeof(hints));
    hints.ai_family = AF_UNSPEC; hints.ai_socktype = SOCK_STREAM;
    struct addrinfo *res = NULL;
    if (getaddrinfo(host, portstr, &hints, &res) != 0) forge_fail("http_get: cannot resolve host", FORGE_FAIL_OTHER);
    forge_sock_t sock = FORGE_SOCK_INVALID;
    for (struct addrinfo *ai = res; ai != NULL; ai = ai->ai_next) {
        sock = socket(ai->ai_family, ai->ai_socktype, ai->ai_protocol);
        if (sock == FORGE_SOCK_INVALID) continue;
        if (connect(sock, ai->ai_addr, ai->ai_addrlen) == 0) break;
        forge_sock_close(sock); sock = FORGE_SOCK_INVALID;
    }
    freeaddrinfo(res);
    if (sock == FORGE_SOCK_INVALID) forge_fail("http_get: cannot connect", FORGE_FAIL_OTHER);
    char req[1024];
    snprintf(req, sizeof(req), "GET %s HTTP/1.0\r\nHost: %s\r\nConnection: close\r\n\r\n", path, host);
    if (send(sock, req, strlen(req), 0) < 0) { forge_sock_close(sock); forge_fail("http_get: send failed", FORGE_FAIL_OTHER); }
    size_t cap = 8192, len = 0;
    char *buf = (char *)malloc(cap);
    ssize_t got;
    while ((got = recv(sock, buf + len, cap - len - 1, 0)) > 0) {
        len += (size_t)got;
        if (len + 1024 >= cap) { cap *= 2; buf = (char *)realloc(buf, cap); }
    }
    forge_sock_close(sock);
    buf[len] = '\0';
    char *sep = strstr(buf, "\r\n\r\n");
    if (!sep) forge_fail("http_get: bad HTTP response", FORGE_FAIL_OTHER);
    { char *body = forge_copy_str(sep + 4); memset(buf, 0, (size_t)len); free(buf); return body; }
}

/* Minimal HTTP server (native backend only). One request per
   connection, single read up to 8191 bytes, no TLS, no chunked
   bodies, IPv4 0.0.0.0. Enough for small services, CLIs with a
   status page, and webhooks; not a production web server. */
static long long forge_http_listen(long long port) {
    forge_sock_init();
    forge_sock_t fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd == FORGE_SOCK_INVALID) forge_fail("http_listen: socket failed", FORGE_FAIL_OTHER);
    int one = 1;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, (const char *)&one, sizeof(one));
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_ANY);
    addr.sin_port = htons((unsigned short)port);
    if (bind(fd, (struct sockaddr *)&addr, sizeof(addr)) != 0) { forge_sock_close(fd); forge_fail("http_listen: bind failed (port in use?)", FORGE_FAIL_OTHER); }
    if (listen(fd, 16) != 0) { forge_sock_close(fd); forge_fail("http_listen: listen failed", FORGE_FAIL_OTHER); }
    return fd;
}
static long long forge_http_accept(long long fd) {
    forge_sock_t client = accept((forge_sock_t)fd, NULL, NULL);
    if (client == FORGE_SOCK_INVALID) forge_fail("http_accept: accept failed", FORGE_FAIL_OTHER);
    return client;
}
static char *forge_http_read_request(long long client) {
    char *buf = forge_str_new_cap(0, 8191);
    ssize_t n = recv((forge_sock_t)client, buf, 8191, 0);
    if (n < 0) { forge_free_str(buf); forge_fail("http_read_request: recv failed", FORGE_FAIL_OTHER); }
    forge_str_set_len(buf, (long long)n);
    return buf;
}
static long long forge_http_send_response(long long client, long long status, const char *reason, const char *body) {
    char head[256];
    int hl = snprintf(head, sizeof(head), "HTTP/1.1 %lld %s\r\nContent-Type: text/plain\r\nContent-Length: %zu\r\nConnection: close\r\n\r\n", status, reason, strlen(body));
    if (hl < 0 || hl >= (int)sizeof(head)) { forge_sock_close((forge_sock_t)client); forge_fail("http_respond: header failed", FORGE_FAIL_OTHER); }
    if (send((forge_sock_t)client, head, (size_t)hl, 0) < 0) { forge_sock_close((forge_sock_t)client); forge_fail("http_respond: send failed", FORGE_FAIL_OTHER); }
    if (send((forge_sock_t)client, body, strlen(body), 0) < 0) { forge_sock_close((forge_sock_t)client); forge_fail("http_respond: send failed", FORGE_FAIL_OTHER); }
    forge_sock_close((forge_sock_t)client);
    return (long long)hl + (long long)strlen(body);
}
static long long forge_http_respond(long long client, const char *body) {
    return forge_http_send_response(client, 200, "OK", body);
}
static long long forge_http_respond_status(long long client, long long status, const char *body) {
    const char *reason = "OK";
    if (status == 404) reason = "Not Found";
    else if (status == 500) reason = "Internal Server Error";
    else if (status == 400) reason = "Bad Request";
    else if (status == 401) reason = "Unauthorized";
    else if (status == 409) reason = "Conflict";
    else if (status == 201) reason = "Created";
    return forge_http_send_response(client, status, reason, body);
}
static long long forge_http_close(long long fd) {
    forge_sock_close((forge_sock_t)fd);
    return 0;
}

/* GPU-style parallel kernels, run on CPU threads here (no GPU in
   this VM, no CUDA/OpenCL). Each kernel splits its work into
   blocks, one pthread per block, like a GPU grid. Results are
   bit-identical to the serial version; no speedup is claimed
   on this 2-core VM, only correctness and the kernel shape. */
typedef struct { ForgeFloatArray a; ForgeFloatArray b; long long lo; long long hi; double partial; } ForgeDotTask;
static void *forge_dot_worker(void *arg) {
    ForgeDotTask *t = (ForgeDotTask *)arg;
    double s = 0.0;
    for (long long i = t->lo; i < t->hi; i++) s += t->a.data[i] * t->b.data[i];
    t->partial = s;
    return NULL;
}
static double forge_parallel_dot(ForgeFloatArray a, ForgeFloatArray b) {
    if (a.len != b.len) forge_fail("parallel_dot: length mismatch", FORGE_FAIL_OTHER);
    if (a.len == 0) return 0.0;
    int nthreads = a.len < 4 ? (int)a.len : 4;
    pthread_t th[4];
    ForgeDotTask tasks[4];
    long long chunk = (a.len + nthreads - 1) / nthreads;
    for (int i = 0; i < nthreads; i++) {
        tasks[i].a = a; tasks[i].b = b;
        tasks[i].lo = (long long)i * chunk;
        tasks[i].hi = tasks[i].lo + chunk > a.len ? a.len : tasks[i].lo + chunk;
        tasks[i].partial = 0.0;
        pthread_create(&th[i], NULL, forge_dot_worker, &tasks[i]);
    }
    double total = 0.0;
    for (int i = 0; i < nthreads; i++) { pthread_join(th[i], NULL); total += tasks[i].partial; }
    return total;
}
typedef struct { ForgeFloatArray a; ForgeFloatArray b; ForgeFloatArray out; long long n; long long rlo; long long rhi; } ForgeMatTask;
static void *forge_mat_worker(void *arg) {
    ForgeMatTask *t = (ForgeMatTask *)arg;
    for (long long r = t->rlo; r < t->rhi; r++) {
        for (long long c = 0; c < t->n; c++) {
            double s = 0.0;
            for (long long k = 0; k < t->n; k++) s += t->a.data[r * t->n + k] * t->b.data[k * t->n + c];
            t->out.data[r * t->n + c] = s;
        }
    }
    return NULL;
}
static ForgeFloatArray forge_parallel_matmul(ForgeFloatArray a, ForgeFloatArray b, long long n) {
    ForgeFloatArray out;
    out.len = n * n; out.cap = n * n;
    out.data = (double *)malloc(sizeof(double) * (size_t)(n * n > 0 ? n * n : 1));
    if (!out.data) forge_fail("out of memory", FORGE_FAIL_OOM);
    out.ref = forge_arr_ref_new();
    if (n == 0) return out;
    int nthreads = n < 4 ? (int)n : 4;
    pthread_t th[4];
    ForgeMatTask tasks[4];
    long long chunk = (n + nthreads - 1) / nthreads;
    for (int i = 0; i < nthreads; i++) {
        tasks[i].a = a; tasks[i].b = b; tasks[i].out = out; tasks[i].n = n;
        tasks[i].rlo = (long long)i * chunk;
        tasks[i].rhi = tasks[i].rlo + chunk > n ? n : tasks[i].rlo + chunk;
        pthread_create(&th[i], NULL, forge_mat_worker, &tasks[i]);
    }
    for (int i = 0; i < nthreads; i++) pthread_join(th[i], NULL);
    return out;
}

