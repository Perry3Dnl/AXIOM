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
/* Canonical rational payload: nonzero signed numerator and positive denominator > 1,
   already reduced. Integer-valued rationals use the integer tag instead.
   Read: 1 success, 0 malformed/noncanonical, -1 allocation failure.
   Outputs and cursor unchanged on failure. Write accepts normalized runtime values. */
size_t axd_rat_size(const AxBig *num, const AxBig *den);
size_t axd_rat_write(unsigned char *dst, const AxBig *num, const AxBig *den);
int axd_rat_read(const unsigned char **p, const unsigned char *end, AxBig *num, AxBig *den);
/* Unicode scalar payload: canonical unsigned LEB128, excluding surrogate code points. */
size_t axd_char_write(unsigned char *dst, uint32_t scalar);
bool axd_char_read(const unsigned char **p, const unsigned char *end, uint32_t *scalar);
#endif
