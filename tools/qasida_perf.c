/* Qasida hardware performance counters (Top-500 #397).
 *
 * Counts CPU cycles and instructions for a workload via
 * perf_event_open(2) (PERF_TYPE_HARDWARE). When the kernel
 * refuses — perf_event_paranoid, container seccomp, or a VM
 * without a PMU — it falls back, by name, to clock_gettime +
 * getrusage software counters and says so in the output; the
 * fallback never pretends to be hardware counts.
 *
 * Build: cc -O2 -o qasida_perf tools/qasida_perf.c
 * Run:   ./qasida_perf [iterations]
 */
#define _GNU_SOURCE
#include <errno.h>
#include <linux/perf_event.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

static long perf_open(uint32_t type, uint64_t config) {
    struct perf_event_attr attr;
    memset(&attr, 0, sizeof(attr));
    attr.type = type;
    attr.size = sizeof(attr);
    attr.config = config;
    attr.disabled = 1;
    attr.exclude_kernel = 1;
    attr.exclude_hv = 1;
    return syscall(SYS_perf_event_open, &attr, 0, -1, -1, 0);
}

static volatile uint64_t sink;

static void workload(uint64_t n) {
    uint64_t acc = 0;
    for (uint64_t i = 0; i < n; i++)
        acc += i * 2654435761u >> 13;
    sink = acc;
}

int main(int argc, char **argv) {
    uint64_t n = argc > 1 ? strtoull(argv[1], NULL, 10) : 50000000ull;
    long cyc = perf_open(PERF_TYPE_HARDWARE, PERF_COUNT_HW_CPU_CYCLES);
    long ins = perf_open(PERF_TYPE_HARDWARE, PERF_COUNT_HW_INSTRUCTIONS);
    if (cyc < 0 || ins < 0) {
        int e = errno;
        struct timespec t0, t1;
        struct rusage r0, r1;
        clock_gettime(CLOCK_MONOTONIC, &t0);
        getrusage(RUSAGE_SELF, &r0);
        workload(n);
        clock_gettime(CLOCK_MONOTONIC, &t1);
        getrusage(RUSAGE_SELF, &r1);
        double wall = (t1.tv_sec - t0.tv_sec)
            + (t1.tv_nsec - t0.tv_nsec) / 1e9;
        double user = (r1.ru_utime.tv_sec - r0.ru_utime.tv_sec)
            + (r1.ru_utime.tv_usec - r0.ru_utime.tv_usec) / 1e6;
        printf("fallback=software-clock-rusage reason=perf_event_open "
               "errno=%d (%s)\n", e, strerror(e));
        printf("iterations=%llu wall_s=%.4f user_s=%.4f "
               "maxrss_kb=%ld sink=%llu\n",
               (unsigned long long)n, wall, user, r1.ru_maxrss,
               (unsigned long long)sink);
        return 0;
    }
    ioctl(cyc, PERF_EVENT_IOC_RESET, 0);
    ioctl(ins, PERF_EVENT_IOC_RESET, 0);
    ioctl(cyc, PERF_EVENT_IOC_ENABLE, 0);
    ioctl(ins, PERF_EVENT_IOC_ENABLE, 0);
    workload(n);
    ioctl(cyc, PERF_EVENT_IOC_DISABLE, 0);
    ioctl(ins, PERF_EVENT_IOC_DISABLE, 0);
    uint64_t cycles = 0, instrs = 0;
    if (read(cyc, &cycles, sizeof(cycles)) != (ssize_t)sizeof(cycles) ||
        read(ins, &instrs, sizeof(instrs)) != (ssize_t)sizeof(instrs)) {
        fprintf(stderr, "perf counter read failed: %s\n", strerror(errno));
        return 1;
    }
    close(cyc);
    close(ins);
    printf("source=perf_event_open iterations=%llu cycles=%llu "
           "instructions=%llu ipc=%.3f sink=%llu\n",
           (unsigned long long)n, (unsigned long long)cycles,
           (unsigned long long)instrs,
           cycles ? (double)instrs / (double)cycles : 0.0,
           (unsigned long long)sink);
    return 0;
}
