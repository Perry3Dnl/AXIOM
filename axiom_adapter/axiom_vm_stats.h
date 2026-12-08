/* Private, compile-time diagnostics. No counters or reporting in ordinary builds.
   This measures the hosted VM, not native-generated allocators or process RSS. */
#ifdef AX_MEMORY_STATS
#include <inttypes.h>
typedef struct {
    uint64_t objects, pool_hits, header_allocations, retains, releases;
    uint64_t backing_allocations, backing_reallocations, backing_requested_bytes;
    uint64_t backing_live_bytes, backing_peak_bytes;
    uint64_t frame_calls, frame_chunks, frame_reserved_bytes, frame_zeroed_bytes;
    uint64_t concats, concat_elements, concat_backing_bytes;
    uint64_t push_in_place, push_copies, set_in_place, set_copies, copy_elements_requested;
    uint64_t peak_vm_cells;
} VmMemoryStats;
static AX_TLS VmMemoryStats memory_stats;
#define MEM_ADD(field, amount) (memory_stats.field+=(uint64_t)(amount))
#define MEM_PEAK(cells) do { if ((uint64_t)(cells)>memory_stats.peak_vm_cells) memory_stats.peak_vm_cells=(uint64_t)(cells); } while (0)
#define MEM_RESIZE(old_bytes, new_bytes) do { \
    memory_stats.backing_live_bytes=memory_stats.backing_live_bytes-(uint64_t)(old_bytes)+(uint64_t)(new_bytes); \
    if (memory_stats.backing_live_bytes>memory_stats.backing_peak_bytes) \
        memory_stats.backing_peak_bytes=memory_stats.backing_live_bytes; \
} while (0)
static void memory_report(bool child) {
    const char *enabled=getenv("AXIOM_MEMORY_STATS");
    if (!enabled || strcmp(enabled,"1")) return;
    fprintf(stderr,"AXIOM_MEMORY {\"version\":1,\"child\":%s",child?"true":"false");
#define MEM_PRINT(field) fprintf(stderr,",\"" #field "\":%" PRIu64,memory_stats.field)
    MEM_PRINT(objects); MEM_PRINT(pool_hits); MEM_PRINT(header_allocations);
    MEM_PRINT(retains); MEM_PRINT(releases);
    MEM_PRINT(backing_allocations); MEM_PRINT(backing_reallocations); MEM_PRINT(backing_requested_bytes);
    MEM_PRINT(backing_live_bytes); MEM_PRINT(backing_peak_bytes);
    MEM_PRINT(frame_calls); MEM_PRINT(frame_chunks); MEM_PRINT(frame_reserved_bytes); MEM_PRINT(frame_zeroed_bytes);
    MEM_PRINT(concats); MEM_PRINT(concat_elements); MEM_PRINT(concat_backing_bytes);
    MEM_PRINT(push_in_place); MEM_PRINT(push_copies); MEM_PRINT(set_in_place); MEM_PRINT(set_copies);
    MEM_PRINT(copy_elements_requested); MEM_PRINT(peak_vm_cells);
#undef MEM_PRINT
    fputs("}\n",stderr);
}
#else
#define MEM_ADD(field, amount) ((void)0)
#define MEM_PEAK(cells) ((void)0)
#define MEM_RESIZE(old_bytes, new_bytes) ((void)0)
#endif
