/* Qasida USDT probes (Top-500 #398).
 *
 * QASIDA_PROBE(provider, name) emits a real USDT probe site: a
 * nop sled at the call point plus a .note.stapsdt ELF note
 * describing it, so bpftrace / SystemTap / perf can attach to a
 * running binary without rebuilding it:
 *
 *   bpftrace -e 'usdt:./prog:qasida:tick { @n = count(); }'
 *
 * The note format is the SystemTap SDT v3 format (provider,
 * name, argument format, semaphore address 0 = always enabled
 * site). On non-ELF or non-x86_64/aarch64 targets the probe
 * degrades to a no-op. Include in generated C with
 *   #include "qasida_probe.h"
 * and place QASIDA_PROBE(qasida, event_name) on hot paths.
 */
#ifndef QASIDA_PROBE_H
#define QASIDA_PROBE_H

#if defined(__ELF__) && (defined(__x86_64__) || defined(__aarch64__))

#define QASIDA_PROBE(provider, name) do { \
    __asm__ volatile ( \
        ".pushsection .note.stapsdt,\"?\",\"note\"\n" \
        ".balign 4\n" \
        ".4byte 8f-7f, 9f-8f, 3\n" \
        "7: .asciz \"stapsdt\"\n" \
        "8: .balign 4\n" \
        ".8byte 1f\n" \
        ".8byte 0\n" \
        ".8byte 0\n" \
        ".asciz \"" #provider "\"\n" \
        ".asciz \"" #name "\"\n" \
        ".asciz \"\"\n" \
        "9: .balign 4\n" \
        ".popsection\n" \
        "1: nop\n" \
        : : : "memory"); \
} while (0)

#else
#define QASIDA_PROBE(provider, name) do { } while (0)
#endif

#endif /* QASIDA_PROBE_H */
