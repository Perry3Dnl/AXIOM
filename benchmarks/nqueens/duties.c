/* The C mirror solver with AXIOM's run-time duties added one at a time (the former docs/NATIVE.md (removed under native-only, #168; see Git history), "Where the time
   goes"). LEVEL 0: the reference; 1: until's bound and a rows parameter; 2: a context pointer and depth
   check; 3: steps counted, checked once per call; 4: overflow-checked sums. CHECK_EVERY_STEP checks
   every step instead, as AXIOM did before 2026-12-02.
   cc -O3 -DLEVEL=4 duties.c -o duties && ./duties 16 */
#include <setjmp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
typedef struct { uint64_t left; uint32_t max_depth; jmp_buf bail; } Ctx;
static __attribute__((noreturn, noinline, cold)) void bail(Ctx *c) { longjmp(c->bail, 1); }
#define UNL(x) __builtin_expect(!!(x), 0)
#if LEVEL >= 3
#ifdef CHECK_EVERY_STEP
#define STEP(c) do { if (UNL((c)->left-- == 0)) bail(c); } while (0)
#else
#define STEP(c) ((c)->left--)
#endif
#define CHECK(c) do { if (UNL((int64_t)(c)->left < 0)) bail(c); } while (0)
#else
#define STEP(c) (void)0
#endif
#if LEVEL >= 4
#define ADD(c, a, b) ({ int64_t r_; if (UNL(__builtin_add_overflow(a, b, &r_))) bail(c); r_; })
#else
#define ADD(c, a, b) ((a) + (b))
#endif
static int64_t rec(Ctx *c, uint32_t depth, int64_t full, int64_t cols, int64_t l, int64_t r, int64_t rows) {
#if LEVEL >= 2
    if (UNL(depth + 1 > c->max_depth)) bail(c);
#endif
#if LEVEL >= 3 && !defined(CHECK_EVERY_STEP)
    CHECK(c);
#endif
    int64_t free = full & ~(cols | l | r);
#if LEVEL >= 1
    if (rows == 1) return free != 0;
    int64_t n = 0, i = 0;
    for (;;) {
        STEP(c);                      /* the until's condition lambda */
        if (free == 0) break;
        if (UNL(i == rows)) bail(c);  /* the until's bound */
        STEP(c);                      /* the step lambda */
        int64_t b = free & -free;
        free &= free - 1;
        STEP(c);                      /* entry of the call */
        n = ADD(c, n, rec(c, depth + 1, full, cols | b, full & ((l | b) << 1), (r | b) >> 1, rows - 1));
        i = ADD(c, i, 1);
        STEP(c);                      /* the backward jump */
    }
    return n;
#else
    if (cols == full) return 1;
    int64_t n = 0;
    while (free) { int64_t b = free & -free; free ^= b; n += rec(c, depth + 1, full, cols | b, (l | b) << 1, (r | b) >> 1, rows - 1); }
    return n;
#endif
}
int main(int argc, char **argv) {
    int N = atoi(argv[1]);
    Ctx c; c.left = UINT64_MAX / 2; c.max_depth = 10000;
    if (setjmp(c.bail)) { puts("bail"); return 1; }
    int64_t full = (1LL << N) - 1, n = 0;
    for (int k = 0; k < N / 2; k++) { int64_t b = 1LL << k; n += rec(&c, 0, full, b, full & (b << 1), b >> 1, N - 1); }
    n *= 2;
    if (N & 1) { int64_t b = 1LL << (N / 2); n += rec(&c, 0, full, b, full & (b << 1), b >> 1, N - 1); }
    printf("%lld\n", (long long)n);
    return 0;
}
