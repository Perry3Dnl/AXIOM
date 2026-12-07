#ifndef AXIOM_AXD_H
#define AXIOM_AXD_H
#include "axiom_num.h"

/* Experimental AXD1 scalar wire primitives. No file effects or allocator ownership
   changes. All lengths are canonical unsigned LEB128. */
size_t axd_length_write(unsigned char *dst, size_t value);
bool axd_length_read(const unsigned char **p, const unsigned char *end, size_t *value);
/* Integer payload: sign (0/1), magnitude length, minimal little-endian magnitude.
   Size excludes the value tag. Caller provides exactly axd_int_size bytes or more.
   Read: 1 success, 0 malformed, -1 allocation failure. On failure cursor unchanged. */
size_t axd_int_size(const AxBig *v);
size_t axd_int_write(unsigned char *dst, const AxBig *v);
int axd_int_read(const unsigned char **p, const unsigned char *end, AxBig *out);
#endif
