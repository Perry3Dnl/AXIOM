#include "axiom_memory.h"
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>
#include <limits.h>

typedef struct {
    size_t *blocks;
    size_t count, map_capacity, length;
    uint64_t generation;
    bool live;
} Allocation;

struct AxMemory {
    unsigned char *payload, *occupied, *initialized;
    size_t *free_blocks, *free_slots;
    Allocation *allocations;
    size_t block_size, block_count, slot_count;
    size_t free_block_count, free_slot_count;
};

static size_t bitmap_bytes(size_t n) { return n / CHAR_BIT + (n % CHAR_BIT != 0); }
static bool bit(const unsigned char *map, size_t index) {
    return (map[index / CHAR_BIT] & (1u << (index % CHAR_BIT))) != 0;
}
static void set_bit(unsigned char *map, size_t index, bool value) {
    unsigned char mask = (unsigned char)(1u << (index % CHAR_BIT));
    if (value) map[index / CHAR_BIT] |= mask;
    else map[index / CHAR_BIT] &= (unsigned char)~mask;
}
static Allocation *resolve(AxMemory *m, AxRef ref) {
    if (!m || ref.slot >= m->slot_count) return NULL;
    Allocation *a = &m->allocations[ref.slot];
    return a->live && a->generation == ref.generation ? a : NULL;
}
static size_t physical(AxMemory *m, Allocation *a, size_t logical) {
    return a->blocks[logical / m->block_size] * m->block_size
           + logical % m->block_size;
}
static bool bounds(Allocation *a, size_t offset, size_t n) {
    return offset <= a->length && n <= a->length - offset;
}

AxStatus ax_memory_create(size_t bs, size_t bc, size_t ac, AxMemory **out) {
    if (!out) return AX_F_ARGUMENT;
    *out = NULL;
    if (!bs || !bc || !ac || bc > SIZE_MAX / bs ||
        bc > SIZE_MAX / sizeof(size_t) || ac > SIZE_MAX / sizeof(size_t) ||
        ac > SIZE_MAX / sizeof(Allocation)) return AX_F_ARGUMENT;
    AxMemory *m = calloc(1, sizeof(*m));
    if (!m) return AX_F_NO_MEMORY;
    m->block_size = bs; m->block_count = bc; m->slot_count = ac;
    /* Deliberately do not initialize or erase payload storage. */
    m->payload = malloc(bs * bc);
    m->occupied = calloc(bitmap_bytes(bc), 1);
    m->initialized = calloc(bitmap_bytes(bs * bc), 1);
    m->free_blocks = malloc(bc * sizeof(size_t));
    m->free_slots = malloc(ac * sizeof(size_t));
    m->allocations = calloc(ac, sizeof(Allocation));
    if (!m->payload || !m->occupied || !m->initialized || !m->free_blocks ||
        !m->free_slots || !m->allocations) {
        ax_memory_destroy(m); return AX_F_NO_MEMORY;
    }
    m->free_block_count = bc; m->free_slot_count = ac;
    for (size_t i = 0; i < bc; ++i) m->free_blocks[i] = bc - 1 - i;
    for (size_t i = 0; i < ac; ++i) {
        m->free_slots[i] = ac - 1 - i;
        m->allocations[i].generation = 1;
    }
    *out = m; return AX_OK;
}

void ax_memory_destroy(AxMemory *m) {
    if (!m) return;
    if (m->allocations)
        for (size_t i = 0; i < m->slot_count; ++i) free(m->allocations[i].blocks);
    free(m->allocations); free(m->payload); free(m->occupied);
    free(m->initialized); free(m->free_blocks); free(m->free_slots); free(m);
}

AxStatus ax_resize(AxMemory *m, AxRef ref, size_t length) {
    Allocation *a = resolve(m, ref);
    if (!a) return AX_F_INVALID_REFERENCE;
    size_t count = length / m->block_size + (length % m->block_size != 0);
    if (count > a->count && count - a->count > m->free_block_count)
        return AX_F_NO_MEMORY;
    if (count > a->map_capacity) {
        /* Only mapping metadata can move here; payload blocks never move. */
        if (count > SIZE_MAX / sizeof(size_t)) return AX_F_NO_MEMORY;
        size_t capacity = a->map_capacity ? a->map_capacity : 1;
        while (capacity < count) {
            if (capacity > m->block_count / 2) { capacity = count; break; }
            capacity *= 2;
        }
        size_t *mapping = realloc(a->blocks, capacity * sizeof(size_t));
        if (!mapping) return AX_F_NO_MEMORY;
        a->blocks = mapping; a->map_capacity = capacity;
    }
    while (a->count < count) {
        size_t b = m->free_blocks[--m->free_block_count];
        set_bit(m->occupied, b, true);
        /* Reset validity metadata, not the old data. */
        for (size_t j = 0; j < m->block_size; ++j)
            set_bit(m->initialized, b * m->block_size + j, false);
        a->blocks[a->count++] = b;
    }
    while (a->count > count) {
        size_t b = a->blocks[--a->count];
        set_bit(m->occupied, b, false);
        m->free_blocks[m->free_block_count++] = b;
    }
    /* Truncated bytes in a retained partial block cannot reappear on regrowth. */
    if (length < a->length && count && length % m->block_size) {
        size_t b = a->blocks[count - 1];
        for (size_t j = length % m->block_size; j < m->block_size; ++j)
            set_bit(m->initialized, b * m->block_size + j, false);
    }
    a->length = length; return AX_OK;
}

AxStatus ax_allocate(AxMemory *m, size_t length, AxRef *out) {
    if (!m || !out) return AX_F_ARGUMENT;
    if (!m->free_slot_count) return AX_F_NO_MEMORY;
    size_t slot = m->free_slots[--m->free_slot_count];
    Allocation *a = &m->allocations[slot];
    a->live = true;
    AxRef ref = {slot, a->generation};
    AxStatus status = ax_resize(m, ref, length);
    if (status != AX_OK) {
        a->live = false; m->free_slots[m->free_slot_count++] = slot;
        return status;
    }
    *out = ref; return AX_OK;
}

AxStatus ax_release(AxMemory *m, AxRef ref) {
    Allocation *a = resolve(m, ref);
    if (!a) return AX_F_INVALID_REFERENCE;
    AxStatus status = ax_resize(m, ref, 0);
    if (status != AX_OK) return status;
    free(a->blocks); a->blocks = NULL; a->map_capacity = 0;
    a->live = false;
    /* Retire an exhausted identity instead of wrapping its generation. */
    if (a->generation != UINT64_MAX) {
        ++a->generation; m->free_slots[m->free_slot_count++] = ref.slot;
    }
    return AX_OK;
}

AxStatus ax_read(AxMemory *m, AxRef ref, size_t offset, void *dst, size_t n) {
    Allocation *a = resolve(m, ref);
    if (!a) return AX_F_INVALID_REFERENCE;
    if (!bounds(a, offset, n)) return AX_F_BOUNDS;
    if (n && !dst) return AX_F_ARGUMENT;
    for (size_t i = 0; i < n; ++i)
        if (!bit(m->initialized, physical(m, a, offset + i)))
            return AX_F_UNINITIALIZED;
    /* Validate the complete range before touching caller output. */
    unsigned char *bytes = dst;
    for (size_t i = 0; i < n; ++i) bytes[i] = m->payload[physical(m,a,offset+i)];
    return AX_OK;
}

AxStatus ax_write(AxMemory *m, AxRef ref, size_t offset, const void *src, size_t n) {
    Allocation *a = resolve(m, ref);
    if (!a) return AX_F_INVALID_REFERENCE;
    if (!bounds(a, offset, n)) return AX_F_BOUNDS;
    if (n && !src) return AX_F_ARGUMENT;
    const unsigned char *bytes = src;
    for (size_t i = 0; i < n; ++i) {
        size_t pos = physical(m, a, offset + i);
        m->payload[pos] = bytes[i]; set_bit(m->initialized, pos, true);
    }
    return AX_OK;
}

AxStatus ax_read_established(AxMemory *m, AxRef ref, size_t offset, void *dst, size_t n) {
    Allocation *a = resolve(m, ref);
    if (!a) return AX_F_INVALID_REFERENCE;
    if (!bounds(a, offset, n)) return AX_F_BOUNDS;
    if (n && !dst) return AX_F_ARGUMENT;
#ifdef AX_VERIFY_ESTABLISHED
    for (size_t i = 0; i < n; ++i)
        if (!bit(m->initialized, physical(m, a, offset + i))) return AX_F_UNINITIALIZED;
#endif
    unsigned char *out = dst;
    while (n) {   /* one contiguous copy per block */
        size_t within = offset % m->block_size, take = m->block_size - within;
        if (take > n) take = n;
        memcpy(out, m->payload + a->blocks[offset / m->block_size] * m->block_size + within, take);
        out += take; offset += take; n -= take;
    }
    return AX_OK;
}

AxStatus ax_length(AxMemory *m, AxRef ref, size_t *out) {
    Allocation *a = resolve(m, ref);
    if (!a) return AX_F_INVALID_REFERENCE;
    if (!out) return AX_F_ARGUMENT;
    *out = a->length; return AX_OK;
}
size_t ax_free_blocks(const AxMemory *m) { return m ? m->free_block_count : 0; }
AxStatus ax_debug_block(AxMemory *m, AxRef ref, size_t logical, size_t *out) {
    Allocation *a = resolve(m, ref);
    if (!a) return AX_F_INVALID_REFERENCE;
    if (!out) return AX_F_ARGUMENT;
    if (logical >= a->count) return AX_F_BOUNDS;
    *out = a->blocks[logical]; return AX_OK;
}
