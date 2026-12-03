#ifndef AXIOM_NUM_H
#define AXIOM_NUM_H
#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>

/* Exact integers of any size: sign + magnitude in 32-bit limbs, least significant first.
   n == 0 means zero (neg is then false). Functions returning bool return false only when
   host memory is unavailable; outputs are then left empty and need no release. */
typedef struct { size_t n; uint32_t *d; bool neg; } AxBig;

void axb_free(AxBig *a);
bool axb_from_i64(AxBig *r, int64_t v);
bool axb_copy(AxBig *r, const AxBig *a);
bool axb_to_i64(const AxBig *a, int64_t *out);          /* true if it fits */
int  axb_cmp(const AxBig *a, const AxBig *b);
bool axb_add(AxBig *r, const AxBig *a, const AxBig *b);
bool axb_sub(AxBig *r, const AxBig *a, const AxBig *b);
bool axb_mul(AxBig *r, const AxBig *a, const AxBig *b);
/* Truncating division (b != 0): a = b*q + r, |r| < |b|, sign(r) = sign(a). */
bool axb_divmod_trunc(AxBig *q, AxBig *r, const AxBig *a, const AxBig *b);
bool axb_gcd(AxBig *r, const AxBig *a, const AxBig *b);   /* nonnegative */
bool axb_from_zigzag(AxBig *r, const unsigned char *p, size_t len);
/* Canonical decimal in ASCII ('-' then digits, "0" for zero); *out is malloc'ed. */
bool axb_to_decimal(const AxBig *a, char **out, size_t *len);
/* Parse -?[0-9]+ (caller has verified the grammar). */
bool axb_from_decimal(AxBig *r, const char *s, size_t len);
/* Bitwise and/or/xor in infinite two's complement (-1 is all ones); the result is exact. */
enum { AXB_AND, AXB_OR, AXB_XOR };
bool axb_bitop(AxBig *r, const AxBig *a, const AxBig *b, int op);
bool axb_shl(AxBig *r, const AxBig *a, uint64_t k);     /* a * 2^k */
bool axb_shr(AxBig *r, const AxBig *a, uint64_t k);     /* floor(a / 2^k) */
/* b^e mod |m| in 0..|m|-1 (e >= 0, m != 0; 0^0 = 1); never builds b^e. */
bool axb_powmod(AxBig *r, const AxBig *b, const AxBig *e, const AxBig *m);
/* Number of binary digits of |a| (0 for 0). */
size_t axb_bit_length(const AxBig *a);
/* floor(sqrt(a)) for a >= 0: the largest r with r * r <= a (Newton from above, exact). */
bool axb_isqrt(AxBig *r, const AxBig *a);
/* The same for one machine word. */
uint64_t ax_isqrt64(uint64_t n);
static inline bool axb_is_zero(const AxBig *a) { return a->n == 0; }
static inline bool axb_is_odd(const AxBig *a) { return a->n && (a->d[0] & 1u); }
#endif
