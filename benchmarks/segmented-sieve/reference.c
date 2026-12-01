/* Independent C reference: segmented, odd-only sieve of Eratosthenes, the
   same algorithm as solver.axc. Base primes up to isqrt(n) by a small odd
   sieve; one fixed window reset in place per segment; per-prime next offsets
   carried between segments. No wheel, no presieve, no AXIOM code.
     reference bits  N WORDS   window of WORDS 64-bit words, bit = odd number,
                               count by popcount (segbits)
     reference bytes N SPAN    window of SPAN byte flags, count by summing
                               the flags (segbytes)                        */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint64_t isqrt64(uint64_t n) {
    uint64_t x = 0;
    while ((x + 1) * (x + 1) <= n) ++x;   /* linear, as in the solver; at most 10^5 steps */
    return x;
}

int main(int argc, char **argv) {
    if (argc != 4 || (strcmp(argv[1], "bits") && strcmp(argv[1], "bytes"))) return 2;
    int bytes = !strcmp(argv[1], "bytes");
    uint64_t n = strtoull(argv[2], NULL, 10);
    uint64_t words = strtoull(argv[3], NULL, 10);
    if (words == 0) return 2;
    if (n < 2) { puts("0"); return 0; }
    uint64_t k = (n - 1) / 2;           /* odd numbers 3..n are bit indices 1..k */
    uint64_t r = isqrt64(n);
    uint64_t rk = r >= 3 ? (r - 1) / 2 : 0;
    /* base primes: odd sieve over indices 1..rk, byte flags */
    unsigned char *c = calloc(rk + 1, 1);
    uint64_t *pr = malloc((rk + 1) * sizeof *pr), *off = malloc((rk + 1) * sizeof *off);
    if (!c || !pr || !off) return 3;
    size_t np = 0;
    for (uint64_t i = 1; i <= rk; ++i) {
        if (c[i]) continue;
        uint64_t p = 2 * i + 1;
        for (uint64_t j = (p * p - 1) / 2; j <= rk; j += p) c[j] = 1;
        pr[np] = p; off[np] = (p * p - 1) / 2; ++np;
    }
    uint64_t count = 1;                 /* the prime 2 */
    if (bytes) {
        uint64_t span = words;
        unsigned char *f = malloc(span);
        if (!f) return 3;
        for (uint64_t lo = 0; lo <= k; lo += span) {
            uint64_t hi = lo + span - 1 < k ? lo + span - 1 : k;
            memset(f, 0, span);
            for (size_t q = 0; q < np; ++q) {
                uint64_t p = pr[q], j = off[q];
                for (; j <= hi; j += p) f[j - lo] = 1;
                off[q] = j;
            }
            uint64_t marked = 0;
            for (uint64_t i = 0; i < span; ++i) marked += f[i];
            count += hi - lo + 1 - marked - (lo == 0);
        }
        printf("%llu\n", (unsigned long long)count);
        free(c); free(pr); free(off); free(f);
        return 0;
    }
    uint64_t span = 64 * words, *w = malloc(words * sizeof *w);
    if (!w) return 3;
    for (uint64_t lo = 0; lo <= k; lo += span) {
        uint64_t hi = lo + span - 1 < k ? lo + span - 1 : k;   /* bits lo..hi */
        for (uint64_t i = 0; i < words; ++i) w[i] = 0;
        if (lo == 0) w[0] = 1;          /* index 0 is the number 1 */
        for (size_t q = 0; q < np; ++q) {
            uint64_t p = pr[q], j = off[q];
            for (; j <= hi; j += p) { uint64_t b = j - lo; w[b >> 6] |= (uint64_t)1 << (b & 63); }
            off[q] = j;
        }
        uint64_t bits = hi - lo + 1, full = bits >> 6;
        for (uint64_t i = 0; i < full; ++i) count += 64 - (uint64_t)__builtin_popcountll(w[i]);
        if (bits & 63) count += (bits & 63) - (uint64_t)__builtin_popcountll(w[full] & (((uint64_t)1 << (bits & 63)) - 1));
    }
    printf("%llu\n", (unsigned long long)count);
    free(c); free(pr); free(off); free(w);
    return 0;
}
