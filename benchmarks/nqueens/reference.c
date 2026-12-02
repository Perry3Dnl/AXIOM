/* N-Queens reference solvers in C, the baselines AXIOM is measured against (benchmarks/nqueens).

   cc -O3 -march=native -pthread reference.c -o nq-ref
   ./nq-ref N [mirror|sym|sym-mt] [threads]

   mirror  the classic bitboard DFS (Richards/Somers): first-row columns 0..N/2-1 count twice, and the
           middle column once for odd N. About 2x fewer nodes than the plain search.
   sym     all 8 board symmetries (Takaken's algorithm): only boards that are canonical under the
           dihedral group are searched to the end, each counted 2, 4 or 8 times. About 4x fewer nodes
           than mirror at N = 16; the strongest known exact single-thread CPU method of this family.
   sym-mt  sym, split into independent tasks (first-row choice x second-row choice) taken from a shared
           counter by worker threads: the same way record-holding solvers split the search (they go
           deeper, to millions of tasks, for GPUs/FPGAs).
   Prints: N total-solutions seconds. */
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

typedef uint64_t u64;
static int N;

/* ---- mirror ------------------------------------------------------------------------------------ */
static u64 mirror_rec(u64 full, u64 cols, u64 l, u64 r) {
    if (cols == full) return 1;
    u64 n = 0, free = full & ~(cols | l | r);
    while (free) {
        u64 b = free & -free;
        free ^= b;
        n += mirror_rec(full, cols | b, (l | b) << 1, (r | b) >> 1);
    }
    return n;
}
static u64 mirror(void) {
    u64 full = (1ull << N) - 1, n = 0;
    for (int c = 0; c < N / 2; c++) { u64 b = 1ull << c; n += mirror_rec(full, b, b << 1, b >> 1); }
    n *= 2;
    if (N & 1) { u64 b = 1ull << (N / 2); n += mirror_rec(full, b, b << 1, b >> 1); }
    return n;
}

/* ---- sym (Takaken) ----------------------------------------------------------------------------- */
typedef struct {
    u64 mask, topbit, sidemask, lastmask, endbit;
    int bound1, bound2, sizee;
    u64 board[64];
    u64 c8, c4, c2;
} S;

static void check(S *s) {
    u64 *B = s->board, *own, *you, bit, ptn;
    u64 *be = B + s->sizee;
    if (B[s->bound2] == 1) {                     /* 90 degrees */
        for (ptn = 2, own = B + 1; own <= be; own++, ptn <<= 1) {
            bit = 1;
            for (you = be; *you != ptn && *own >= bit; you--) bit <<= 1;
            if (*own > bit) return;
            if (*own < bit) break;
        }
        if (own > be) { s->c2++; return; }
    }
    if (*be == s->endbit) {                      /* 180 degrees */
        for (you = be - 1, own = B + 1; own <= be; own++, you--) {
            bit = 1;
            for (ptn = s->topbit; ptn != *you && *own >= bit; ptn >>= 1) bit <<= 1;
            if (*own > bit) return;
            if (*own < bit) break;
        }
        if (own > be) { s->c4++; return; }
    }
    if (B[s->bound1] == s->topbit) {             /* 270 degrees */
        for (ptn = s->topbit >> 1, own = B + 1; own <= be; own++, ptn >>= 1) {
            bit = 1;
            for (you = B; *you != ptn && *own >= bit; you++) bit <<= 1;
            if (*own > bit) return;
            if (*own < bit) break;
        }
    }
    s->c8++;
}

static void bt2(S *s, int y, u64 l, u64 d, u64 r) {
    u64 bm = s->mask & ~(l | d | r), bit;
    if (y == s->sizee) {
        if (bm && !(bm & s->lastmask)) { s->board[y] = bm; check(s); }
        return;
    }
    if (y < s->bound1) bm &= ~s->sidemask;
    else if (y == s->bound2) {
        if (!(d & s->sidemask)) return;
        if ((d & s->sidemask) != s->sidemask) bm &= s->sidemask;
    }
    while (bm) {
        bm ^= s->board[y] = bit = -bm & bm;
        bt2(s, y + 1, (l | bit) << 1, d | bit, (r | bit) >> 1);
    }
}

static void bt1(S *s, int y, u64 l, u64 d, u64 r) {
    u64 bm = s->mask & ~(l | d | r), bit;
    if (y == s->sizee) { if (bm) s->c8++; return; }
    if (y < s->bound1) bm &= ~(u64)2;
    while (bm) {
        bm ^= bit = -bm & bm;
        bt1(s, y + 1, (l | bit) << 1, d | bit, (r | bit) >> 1);
    }
}

static void sym_init(S *s) {
    memset(s, 0, sizeof *s);
    s->sizee = N - 1;
    s->topbit = 1ull << (N - 1);
    s->mask = (1ull << N) - 1;
}

/* Task t of sym: t = first * N + k. first < N - 3: corner queen in row 0, bound1 = first + 2 (bt1);
   otherwise bound1 = first - (N - 3) + 1 (bt2). k: the k-th legal queen in row 1 (none: nothing). */
static int ntasks(void) { return (N - 3 + (N - 1) / 2) * N; }
static u64 sym_task(int t) {
    S s;
    sym_init(&s);
    int first = t / N, k = t % N;
    if (first < N - 3) {
        s.bound1 = first + 2;
        u64 bit = 1ull << s.bound1;
        s.board[0] = 1; s.board[1] = bit;
        /* row 2 is the first searched row; split on it */
        u64 l = (2 | bit) << 1, d = 1 | bit, r = bit >> 1;
        u64 bm = s.mask & ~(l | d | r);
        if (2 < s.bound1) bm &= ~(u64)2;
        if (N == 3) return 0;
        for (int i = 0; i < k && bm; i++) bm &= bm - 1;
        if (!bm) return 0;
        u64 b = bm & -bm;
        if (2 == s.sizee) { s.c8++; } else bt1(&s, 3, (l | b) << 1, d | b, (r | b) >> 1);
        return 8 * s.c8;
    }
    int b1 = first - (N - 3) + 1;
    s.sidemask = s.lastmask = s.topbit | 1;
    s.endbit = s.topbit >> 1;
    for (int i = 1; i < b1; i++) { s.lastmask |= s.lastmask >> 1 | s.lastmask << 1; s.endbit >>= 1; }
    s.bound1 = b1; s.bound2 = N - 1 - b1;
    if (s.bound1 >= s.bound2) return 0;
    u64 bit = 1ull << b1;
    s.board[0] = bit;
    u64 l = bit << 1, d = bit, r = bit >> 1;
    /* row 1, with the same rules as bt2 */
    u64 bm = s.mask & ~(l | d | r);
    if (1 == s.sizee) return 0;
    if (1 < s.bound1) bm &= ~s.sidemask;
    else if (1 == s.bound2) {
        if (!(d & s.sidemask)) return 0;
        if ((d & s.sidemask) != s.sidemask) bm &= s.sidemask;
    }
    for (int i = 0; i < k && bm; i++) bm &= bm - 1;
    if (!bm) return 0;
    u64 b = bm & -bm;
    s.board[1] = b;
    bt2(&s, 2, (l | b) << 1, d | b, (r | b) >> 1);
    return 8 * s.c8 + 4 * s.c4 + 2 * s.c2;
}

static u64 sym(void) {
    u64 n = 0;
    for (int t = 0; t < ntasks(); t++) n += sym_task(t);
    return n;
}

static int next_task;
static u64 total;
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static void *worker(void *arg) {
    (void)arg;
    u64 mine = 0;
    for (;;) {
        int t = __atomic_fetch_add(&next_task, 1, __ATOMIC_RELAXED);
        if (t >= ntasks()) break;
        mine += sym_task(t);
    }
    pthread_mutex_lock(&mu); total += mine; pthread_mutex_unlock(&mu);
    return NULL;
}
static u64 sym_mt(int threads) {
    pthread_t th[256];
    next_task = 0; total = 0;
    for (int i = 0; i < threads; i++) pthread_create(&th[i], NULL, worker, NULL);
    for (int i = 0; i < threads; i++) pthread_join(th[i], NULL);
    return total;
}

static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec * 1e-9; }

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "usage: %s N [mirror|sym|sym-mt] [threads]\n", argv[0]); return 2; }
    N = atoi(argv[1]);
    const char *mode = argc > 2 ? argv[2] : "mirror";
    int threads = argc > 3 ? atoi(argv[3]) : 4;
    if (N < 1 || N > 30 || threads < 1 || threads > 256) return 2;
    double t0 = now();
    u64 n;
    if (N < 4) n = N == 1 ? 1 : 0;
    else if (!strcmp(mode, "mirror")) n = mirror();
    else if (!strcmp(mode, "sym")) n = sym();
    else if (!strcmp(mode, "sym-mt")) n = sym_mt(threads);
    else return 2;
    printf("%d %llu %.3f\n", N, (unsigned long long)n, now() - t0);
    return 0;
}
