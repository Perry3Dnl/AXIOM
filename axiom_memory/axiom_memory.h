#ifndef AXIOM_MEMORY_H
#define AXIOM_MEMORY_H
#include <stddef.h>
#include <stdint.h>

/* Host implementation statuses; these are not assigned AXIOM wire F codes. */
typedef enum {
    AX_OK, AX_F_NO_MEMORY, AX_F_INVALID_REFERENCE, AX_F_BOUNDS,
    AX_F_UNINITIALIZED, AX_F_ARGUMENT
} AxStatus;

typedef struct AxMemory AxMemory;
typedef struct { size_t slot; uint64_t generation; } AxRef;

AxStatus ax_memory_create(size_t block_size, size_t block_count,
                          size_t max_allocations, AxMemory **out);
void ax_memory_destroy(AxMemory *memory);
AxStatus ax_allocate(AxMemory *memory, size_t length, AxRef *out);
AxStatus ax_resize(AxMemory *memory, AxRef ref, size_t length);
AxStatus ax_release(AxMemory *memory, AxRef ref);
AxStatus ax_read(AxMemory *memory, AxRef ref, size_t offset,
                 void *destination, size_t length);
AxStatus ax_write(AxMemory *memory, AxRef ref, size_t offset,
                  const void *source, size_t length);
AxStatus ax_length(AxMemory *memory, AxRef ref, size_t *out);

/* Established read: for allocations the caller has fully written since allocation (an invariant
   the caller guarantees, e.g. the runtime writes every value completely right after allocating it).
   Validates the reference and range once, then copies whole blocks; it skips the per-byte
   initialization check. Builds defining AX_VERIFY_ESTABLISHED still verify the invariant and
   return AX_F_UNINITIALIZED if it is violated. */
AxStatus ax_read_established(AxMemory *memory, AxRef ref, size_t offset,
                             void *destination, size_t length);

/* Read-only inspection used by the prototype tests and demo. */
size_t ax_free_blocks(const AxMemory *memory);
AxStatus ax_debug_block(AxMemory *memory, AxRef ref,
                        size_t logical_block, size_t *physical_block);
#endif
