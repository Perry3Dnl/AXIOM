/* Benchmark observer only: the AXIOM VM performs every simulation operation. */
#define _POSIX_C_SOURCE 200809L
#include "../../axiom_adapter/axiom_runtime.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <sys/resource.h>
#include <stdint.h>
#include <dlfcn.h>
#include "../../axiom_adapter/axiom_native.h"

typedef struct { uint64_t marks[128]; size_t count; } Observer;
static uint64_t now_ns(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) exit(3);
    return (uint64_t)t.tv_sec * UINT64_C(1000000000) + (uint64_t)t.tv_nsec;
}
static int output(void *context, const unsigned char *p, size_t n) {
    Observer *o = context;
    if (n == 10 && memcmp(p, "@artp:mark", 10) == 0) {
        if (o->count >= 128 || fflush(stdout)) return 0;
        o->marks[o->count++] = now_ns();
        return 1;
    }
    return fwrite(p, 1, n, stdout) == n;
}
int main(int argc, char **argv) {
    if (argc != 2 && argc != 3) return 2;
    if (argc == 3) {
        void *lib = dlopen(argv[2], RTLD_NOW | RTLD_LOCAL);
        if (!lib) { fprintf(stderr, "%s\n", dlerror()); return 2; }
        AxNatModuleFn module = NULL;
        void *sym = dlsym(lib, AXN_SYMBOL);
        if (!sym || sizeof module != sizeof sym) return 2;
        memcpy(&module, &sym, sizeof module);
        ax_native_attach(module());
    }
    FILE *f = fopen(argv[1], "rb");
    if (!f || fseek(f, 0, SEEK_END)) return 2;
    long len = ftell(f);
    if (len <= 0 || len > 4 * 1024 * 1024 || fseek(f, 0, SEEK_SET)) return 2;
    unsigned char *bytes = malloc((size_t)len);
    if (!bytes || fread(bytes, 1, (size_t)len, f) != (size_t)len) return 2;
    fclose(f);
    Observer o = {0};
    AxHost host = {.write_text = output, .context = &o};
    uint64_t start = now_ns();
    AxRunResult result = ax_run(bytes, (size_t)len, host);
    uint64_t end = now_ns();
    free(bytes);
    struct rusage usage;
    if (getrusage(RUSAGE_SELF, &usage)) return 2;
    /* VmHWM belongs to this post-exec address space. ru_maxrss can include
       the Python launcher's inherited pre-exec address space. */
    long vm_hwm = 0;
    FILE *status = fopen("/proc/self/status", "r");
    char line[256];
    if (!status) return 2;
    while (fgets(line, sizeof line, status)) {
        long value;
        if (sscanf(line, "VmHWM: %ld kB", &value) == 1) vm_hwm = value;
    }
    fclose(status);
    if (vm_hwm <= 0) return 2;
    fprintf(stderr, "{\"status\":%d,\"failure\":\"%s\",\"vm_total_ns\":%llu,\"peak_rss_kib\":%ld,\"marks_ns\":[",
        (int)result.status, result.failure ? result.failure : "",
        (unsigned long long)(end-start), vm_hwm);
    for (size_t i=0; i<o.count; ++i)
        fprintf(stderr, "%s%llu", i ? "," : "", (unsigned long long)o.marks[i]);
    uint64_t entries, bails, outs;
    ax_native_stats(&entries, &bails); ax_native_budget_stats(&outs);
    fprintf(stderr, "],\"entries\":%llu,\"bails\":%llu,\"steps_out\":%llu}\n",
        (unsigned long long)entries, (unsigned long long)bails, (unsigned long long)outs);
    return result.status == AX_RUN_OK ? 0 : 1;
}
