"""axnative: a native realization of an AXIOM program's integer code (docs/NATIVE.md).

Usage: python3 compiler/axnative.py program.axiom -o lib.so [--c out.c] [--cc CC] [--report]
       python3 compiler/axnative.py program.axiom --c out.c        (only write the C source)
Then:  axiom-host --native lib.so program.axiom

It reads a validated format-2 program (the bytes axc wrote) and translates into C every function whose
values are integers, Booleans, records of those, function values (closures) created in native code, and
integer ranges (a..b by k): arithmetic, comparisons, bitwise operations, jumps, direct calls, calls of
function values (the loops of until and fold), need/fail and the N/U8/I checks. Records, function
values and ranges never exist as heap objects: a record is its fields, a function value is its target
and captures, a range is (first, step, count), each kept as separate int64 machine values. A loop-free
function may also read sequences the interpreter passes in (a borrowed packed table: len and indexing)
and return a range, which the engine builds.
The meaning never changes, because native code may only take the shortcut, never decide an outcome:
- values are int64; an operation whose exact result does not fit bails, and so does every failure;
- a bail abandons the whole native call and the engine interprets that call from its start (pure
  functions: nothing to undo), so results beyond int64 and failures come from the interpreter;
- steps are counted exactly like the interpreter does, so cost() and budgets agree; functions that
  would allocate in the interpreter (records, closures, ranges) are not entered natively while cells
  are observed (cost() or a cells budget), so the cell counts agree too.
A function is translated only if a type analysis of its bytecode proves the kind of every register it
reads; anything else (text, general sequences, effects, failure matching, calls into interpreted
functions) keeps it interpreted. Library format: axiom_adapter/axiom_native.h.
"""
import math
import re
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'tools'))
import flow  # noqa: E402  (format-2 decoder shared with tools/flow.py)

INT64_MIN, INT64_MAX = -(1 << 63), (1 << 63) - 1
MAX_PARAMS = 64                  # NAT_MAX_PARAMS in axiom_vm2.c (entry functions only)
MAX_SEQ = 1 << 28                # the interpreter's largest sequence
AXN_ALLOCATES = 1                # AxNatFn.flags

# Kinds. BOT: nothing known yet (optimistic start). TOP: conflicting kinds (not translatable).
# Concrete: 'i' integer, 'b' Boolean, ('rec', ((name, kind), ...)) sorted by name,
# ('clo', function, (capture kinds...)), ('rng',) an integer range.
BOT, TOP, I, B, RNG = 'bot', 'top', 'i', 'b', ('rng',)
# A sequence of integers borrowed from the interpreter (an entry argument in a packed layout: bytes,
# int64, bits or a range). One slot: a const AxNatSeq *. Native code only indexes it and takes its length.
SEQK = ('seq',)
# A sequence of integers built in native code ([a, b], xs ++ ys): (region, n, stamp), see the prelude's
# "Stack sequences". It never leaves the native call (no entry takes or returns one).
STK = ('stk',)
# A table built and updated in native code ([c | i <- r], t with t[i] = v, a scatter's table): a header
# pointer and the length, (AxnTab *, n), its items bytes or int64 (one width per function, chosen from the
# values stored). It lives in one function: a call passes it as a borrowed SEQK, and it is never returned
# or stored. PUSH and SETX change it in place where no other register that may hold it is still live
# (the interpreter's sole-owner rule, proven instead of counted); otherwise they copy.
TAB = ('tab',)

ARITH = {'ADD', 'SUB', 'MUL', 'IDIV', 'MOD', 'BAND', 'BOR', 'BXOR', 'SHL', 'SHR'}
SUPPORTED = ARITH | {'LINT', 'LBOOL', 'MOVE', 'NEG', 'EQ', 'LT', 'LE', 'NOT', 'JMP', 'JF', 'JT',
                     'CALLF', 'RET', 'FAIL', 'ASN', 'ASU8', 'ASI', 'EVEN', 'POWMOD', 'BITLEN', 'ISQRT',
                     'REC', 'GET', 'CLOS', 'CALL', 'RANGE', 'LEN', 'IDX', 'SEQ', 'CAT', 'PUSH', 'SETX'}
ALLOCATING = {'REC', 'CLOS', 'RANGE', 'SEQ', 'CAT', 'PUSH', 'SETX'}


def join(a, b):
    if a == BOT:
        return b
    if b == BOT or a == b:
        return a
    return TOP


def concrete(k):
    """A kind with no BOT or TOP inside."""
    if k in (BOT, TOP):
        return False
    if isinstance(k, tuple) and k[0] == 'rec':
        return all(concrete(v) for _, v in k[1])
    if isinstance(k, tuple) and k[0] == 'clo':
        return all(concrete(v) for v in k[2])
    return True


def compose(parts, make):
    """A compound kind from component kinds: TOP if any is TOP, BOT if any is BOT."""
    if any(p == TOP for p in parts):
        return TOP
    if any(p == BOT for p in parts):
        return BOT
    return make()


def nslots(k):
    if k in (I, B):
        return 1
    if k == RNG:
        return 3
    if k == SEQK:
        return 1
    if k == STK:
        return 3
    if k == TAB:
        return 2
    if k[0] == 'rec':
        return sum(nslots(v) for _, v in k[1])
    if k[0] == 'clo':
        return sum(nslots(v) for v in k[2])
    raise AssertionError(k)


def has_stk(k):
    if k == STK:
        return True
    if isinstance(k, tuple) and k[0] == 'rec':
        return any(has_stk(v) for _, v in k[1])
    if isinstance(k, tuple) and k[0] == 'clo':
        return any(has_stk(v) for v in k[2])
    return False


def field(k, name):
    """(offset, kind) of a record field, or None."""
    off = 0
    for n, v in k[1]:
        if n == name:
            return off, v
        off += nslots(v)
    return None


def show(k):
    if k in (I, B):
        return {I: 'Int', B: 'Bool'}[k]
    if k == RNG:
        return 'Range'
    if k == SEQK:
        return 'Seq'
    if k == STK:
        return 'Seq(native)'
    if k == TAB:
        return 'Table(native)'
    if isinstance(k, tuple) and k[0] == 'rec':
        return '{' + ', '.join(f'{n}: {show(v)}' for n, v in k[1]) + '}'
    if isinstance(k, tuple) and k[0] == 'clo':
        return f'fn{k[1]}(' + ', '.join(show(v) for v in k[2]) + ')'
    return k


class Func:
    def __init__(self, index, nparams, nregs, ins):
        self.index, self.nparams, self.nregs, self.ins = index, nparams, nregs, ins
        self.ok, self.why = True, ''
        self.params = [BOT] * nparams
        self.hint = [BOT] * nparams    # from the body's own scalar uses of each parameter
        self.seqhint = set()           # parameters indexed (or measured) by the body: a sequence if nothing else says
        self.unused = set()            # parameters no instruction reads
        self.ret = BOT
        self.regkind = {}              # final: one kind per register
        self.need_def = set()          # final: registers that may be read while unset
        self.allocates = False


def decode(data):
    """flow.decode, plus each function's register count and the constant texts."""
    ops = flow.load_ops()
    funcs, entry, consts, annex = flow.decode(data, ops)
    r = flow.Reader(data, 4)
    r.uv()
    for _ in range(r.uv()):
        r.take(r.uv())
    for _ in range(r.uv()):
        r.uv(); r.uv()
    out = []
    for i in range(r.uv()):
        nparams, nregs, n = r.uv(), r.uv(), r.uv()
        r.take(n)
        out.append(Func(i, nparams, nregs, funcs[i][1]))
    return out, consts, annex


def reads(name, a):
    """(register, required kind or None for any) for each register an instruction reads."""
    if name in ARITH or name in ('LT', 'LE'):
        return [(a[1], I), (a[2], I)]
    if name == 'POWMOD':
        return [(a[1], I), (a[2], I), (a[3], I)]
    if name in ('NEG', 'EVEN', 'ASN', 'ASU8', 'ASI', 'BITLEN', 'ISQRT'):
        return [(a[1], I)]
    if name == 'EQ':
        return [(a[1], None), (a[2], None)]
    if name == 'NOT':
        return [(a[1], B)]
    if name in ('JF', 'JT'):
        return [(a[0], B)]
    if name in ('MOVE', 'GET', 'LEN'):
        return [(a[1], None)]
    if name == 'RET':
        return [(a[0], None)]
    if name == 'CALLF':
        return [(r, None) for r in a[2]]
    if name == 'CALL':
        return [(a[1], None)] + [(r, None) for r in a[2]]
    if name == 'CLOS':
        return [(r, None) for r in a[2]]
    if name == 'REC':
        return [(r, None) for _, r in a[1]]
    if name == 'RANGE':
        return [(a[1], I), (a[2], I), (a[3], I)]
    if name == 'IDX':
        return [(a[1], None), (a[2], I)]
    if name == 'SEQ':
        return [(r, I) for r in a[1]]
    if name == 'CAT':
        return [(a[1], STK), (a[2], STK)]
    if name == 'PUSH':
        return [(a[1], TAB), (a[2], I)]
    if name == 'SETX':
        return [(a[1], TAB), (a[2], I), (a[3], I)]
    return []


def writes(name, a):
    if name in ('JMP', 'JF', 'JT', 'RET', 'FAIL'):
        return None
    return a[0]


PRELUDE = r'''/* Generated by compiler/axnative.py from an AXIOM program. Do not edit: regenerate.
   Every function computes on int64 and bails (axn_bail) whenever the exact result would differ;
   the engine then interprets the call (axiom_adapter/axiom_native.h, docs/NATIVE.md). */
#include <stdint.h>
#include <setjmp.h>
#include "axiom_native.h"

#if defined(__GNUC__) || defined(__clang__)
#define AXN_UNLIKELY(x) __builtin_expect(!!(x), 0)
#define AXN_NORETURN __attribute__((noreturn, cold, noinline))
#define AXN_INLINE static inline __attribute__((always_inline))
#define AXN_NOINLINE __attribute__((noinline))
#define AXN_ADD(a, b, r) __builtin_add_overflow(a, b, r)
#define AXN_SUB(a, b, r) __builtin_sub_overflow(a, b, r)
#define AXN_MUL(a, b, r) __builtin_mul_overflow(a, b, r)
#define AXN_FRAME() ((uintptr_t)__builtin_frame_address(0))
#define AXN_EXPORT __attribute__((visibility("default")))
#else
#define AXN_UNLIKELY(x) (x)
#define AXN_NORETURN __declspec(noreturn)
#define AXN_INLINE static __forceinline
#define AXN_NOINLINE __declspec(noinline)
static int AXN_ADD(int64_t a, int64_t b, int64_t *r) { if ((b > 0 && a > INT64_MAX - b) || (b < 0 && a < INT64_MIN - b)) return 1; *r = a + b; return 0; }
static int AXN_SUB(int64_t a, int64_t b, int64_t *r) { if ((b < 0 && a > INT64_MAX + b) || (b > 0 && a < INT64_MIN + b)) return 1; *r = a - b; return 0; }
static int AXN_MUL(int64_t a, int64_t b, int64_t *r) {
    if (a == 0 || b == 0) { *r = 0; return 0; }
    if ((a == -1 && b == INT64_MIN) || (b == -1 && a == INT64_MIN)) return 1;
    if (a > 0 ? (b > 0 ? a > INT64_MAX / b : b < INT64_MIN / a) : (b > 0 ? a < INT64_MIN / b : a < INT64_MAX / b)) return 1;
    *r = a * b; return 0;
}
static uintptr_t AXN_FRAME(void) { volatile char probe = 0; return (uintptr_t)&probe; }
#define AXN_EXPORT __declspec(dllexport)
#endif

static AXN_NORETURN void axn_bail(AxNatCtx *c) { longjmp(c->bail, 1); }

/* Steps. Every step is counted exactly, but not every step is checked against the budget: a step may
   take c->left below zero (as int64_t; the wrapper keeps it below 2^62 so it never wraps), and the next
   check bails. Checks sit where execution can repeat: every backward jump, the entry of every function
   on a call cycle, and every return to the engine or to a parallel sum. Between two checks a call runs
   a bounded acyclic path, so the overshoot is bounded and every run that takes more steps than the
   budget allows still stops at a check (and the engine fails the budget there, as the interpreter
   would at exactly the step where it ends). A run that returns has taken exactly c->left fewer steps, as before. */
/* Out of steps at a check, with nothing failed on the way: the interpreter would take the same steps,
   so the engine fails the budget itself (AXN_STEPS_OUT, axiom_native.h) instead of rerunning. */
#if defined(_WIN32)
static __declspec(thread) int axn_no_out;
#else
static __thread int axn_no_out;
#endif
/* axn_no_out: steps are being taken ahead of others not yet counted (see "Parallel until"), where a
   failure still to come would come first; then running out is an ordinary bail. */
static AXN_NORETURN void axn_steps_out(AxNatCtx *c) { longjmp(c->bail, axn_no_out ? 1 : AXN_STEPS_OUT); }
#define AXN_CHECK(c) do { if (AXN_UNLIKELY((int64_t)(c)->left < 0)) axn_steps_out(c); } while (0)
/* A function entry is a step, taken by the caller just before the call: unchecked. */
#define AXN_TICK(c) ((void)((c)->left--))
/* Entry of a function on a call cycle: depth, which also bounds the stack (see axn_room), and the steps
   so far. md covers the chain of acyclic functions it may call before the next checked entry, so those
   need no depth check (an early bail is always allowed). */
#define AXN_ENTER_CHECKED(c, depth, md) do { \
    if (AXN_UNLIKELY((depth) + (md) > (c)->max_depth)) axn_bail(c); \
    AXN_CHECK(c); \
} while (0)
/* Every native frame takes at most AXN_MAX_FRAME bytes (a conservative bound computed per library),
   and every native call is one level deeper. So at the engine's entry, lowering max_depth to what the
   remaining stack budget can hold makes the depth check also the stack check. */
static void axn_room(AxNatCtx *c) {
    uintptr_t fr = AXN_FRAME();
    if (AXN_UNLIKELY(fr <= c->stack_limit)) axn_bail(c);
    uintptr_t room = (fr - c->stack_limit) / AXN_MAX_FRAME;
    if (room < (uintptr_t)(c->max_depth - c->depth)) c->max_depth = c->depth + (uint32_t)room;
}
/* A backward jump is a step, and checked. */
#define AXN_STEP(c) do { if (AXN_UNLIKELY((int64_t)--(c)->left < 0)) axn_steps_out(c); } while (0)
/* The same step on a budget kept in a local (see local_budget in the translator). */
#define AXN_LSTEP(c, l) do { if (AXN_UNLIKELY(--(l) < 0)) { (c)->left = (uint64_t)(l); axn_steps_out(c); } } while (0)

static inline int64_t axn_add(AxNatCtx *c, int64_t a, int64_t b) { int64_t r; if (AXN_UNLIKELY(AXN_ADD(a, b, &r))) axn_bail(c); return r; }
static inline int64_t axn_sub(AxNatCtx *c, int64_t a, int64_t b) { int64_t r; if (AXN_UNLIKELY(AXN_SUB(a, b, &r))) axn_bail(c); return r; }
static inline int64_t axn_mul(AxNatCtx *c, int64_t a, int64_t b) { int64_t r; if (AXN_UNLIKELY(AXN_MUL(a, b, &r))) axn_bail(c); return r; }
static inline int64_t axn_neg(AxNatCtx *c, int64_t a) { if (AXN_UNLIKELY(a == INT64_MIN)) axn_bail(c); return -a; }
/* Euclidean: a = b*q + r, 0 <= r < |b|. b = 0 is !Div0 and INT64_MIN // -1 does not fit: bail. */
static inline int64_t axn_idiv(AxNatCtx *c, int64_t a, int64_t b) {
    if (AXN_UNLIKELY(b == 0 || (a == INT64_MIN && b == -1))) axn_bail(c);
    int64_t q = a / b, r = a % b;
    if (r < 0) q += b > 0 ? -1 : 1;
    return q;
}
static inline int64_t axn_mod(AxNatCtx *c, int64_t a, int64_t b) {
    if (AXN_UNLIKELY(b == 0 || (a == INT64_MIN && b == -1))) axn_bail(c);
    int64_t r = a % b;
    if (r < 0) r = (int64_t)((uint64_t)r + (b > 0 ? (uint64_t)b : (uint64_t)0 - (uint64_t)b));   /* |b| may be 2^63 */
    return r;
}
/* shl: a * 2^k; shr: floor(a / 2^k) (infinite two's complement); k < 0 is not N: bail. */
static inline int64_t axn_shl(AxNatCtx *c, int64_t a, int64_t k) {
    if (AXN_UNLIKELY(k < 0)) axn_bail(c);
    if (a == 0) return 0;
    if (AXN_UNLIKELY(k >= 63)) axn_bail(c);
    int64_t r = (int64_t)((uint64_t)a << k);
    if (AXN_UNLIKELY((r >> k) != a)) axn_bail(c);
    return r;
}
static inline int64_t axn_shr(AxNatCtx *c, int64_t a, int64_t k) {
    if (AXN_UNLIKELY(k < 0)) axn_bail(c);
    return k >= 63 ? (a < 0 ? -1 : 0) : (a >> k);
}
/* Forms with the check removed, used only where value ranges prove it can never fire (see Ranges). */
static inline int64_t axn_idivp(int64_t a, int64_t b) { int64_t q = a / b, r = a % b; if (r < 0) q -= 1; return q; }
static inline int64_t axn_modp(int64_t a, int64_t b) { int64_t r = a % b; if (r < 0) r += b; return r; }
static inline int64_t axn_shlu(int64_t a, int64_t k) { return (int64_t)((uint64_t)a << k); }
/* The low 64 bits of a * 2^k, for a shift whose only use is a band with a value >= 0. */
static inline int64_t axn_shlm(int64_t a, int64_t k) { return k >= 64 ? 0 : (int64_t)((uint64_t)a << k); }
static inline int64_t axn_shru(int64_t a, int64_t k) { return k >= 63 ? (a < 0 ? -1 : 0) : (a >> k); }
/* ---- Parallel sums (docs/NATIVE.md, "Parallel realization").
   A fold over a range whose step is s + t(x), with t independent of s, means acc0 + sum of t(x_i) over
   the items in order. The functions are pure, so the terms may be computed in any order, on any thread:
   exact integers make the sum independent of the order, and every term runs the same steps whatever
   the accumulator is. So the steps are counted per thread and added up, the sum is checked, and any
   bail (a failure, a value beyond int64, the depth limit, a budget) on any thread bails the whole call:
   the interpreter then runs the original loop and decides. Items first run on the calling thread until
   they have taken AXN_PAR_WARM steps (short loops never start a thread); the rest are taken from a
   shared counter by AXIOM_THREADS threads (default: the processors online; 1 turns this off). */
typedef int64_t (*axn_item_fn)(AxNatCtx *c, uint32_t depth, const int64_t *caps, int64_t x);
#define AXN_PAR_WARM 2000000u
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#if defined(_WIN32)
#include <windows.h>
#include <process.h>
static __declspec(thread) int axn_in_par;
#else
#include <pthread.h>
#include <unistd.h>
static __thread int axn_in_par;
#endif
/* ---- Stack sequences (docs/NATIVE.md, "Sequences built in native code").
   A sequence built in native code ([a, b], xs ++ ys) is (region, n, stamp): its items are the first n
   cells of a region. xs ++ ys writes ys after xs's n cells in xs's own region, in place, without copying
   xs: siblings in a search (xs ++ [a], then xs ++ [b]) reuse the same cells, as a mutable C array
   would, while every AXIOM value stays unchanged. That is only right while nothing still reads the
   value whose cells were overwritten, so it is checked: every write stamps its cells with the region's
   next clock value and sets the region's top (the end of the cells written last), and a sequence is
   intact exactly while it ends at or below the top and its last cell carries a stamp no newer than its
   own. (An overwrite below its end either lowers the top below it, or, to grow back past it, rewrites
   its last cell with a newer stamp.) Reading (or extending) a sequence that is not intact bails, and
   the interpreter, which copies, runs the call. Regions live in a per-thread arena that every entry
   from the engine starts empty; nothing native escapes the native call. */
typedef struct { int64_t v; uint64_t s; } AxnCell;
typedef struct AxnRegion { int64_t cap, top; uint64_t clock; struct AxnRegion *fwd; AxnCell c[]; } AxnRegion;
typedef struct AxnChunk { struct AxnChunk *next; size_t used, size; } AxnChunk;
#define AXN_ARENA_MAX ((size_t)1 << 28)
#if defined(_WIN32)
static __declspec(thread) AxnChunk *axn_arena;
static __declspec(thread) size_t axn_arena_total;
#else
static __thread AxnChunk *axn_arena;
static __thread size_t axn_arena_total;
#endif
static void axn_sfree(void) {
    while (axn_arena) { AxnChunk *n = axn_arena->next; free(axn_arena); axn_arena = n; }
    axn_arena_total = 0;
}
/* An entry from the engine: no native value is alive. Keep one chunk. */
static void axn_sreset(void) {
    if (!axn_arena) return;
    while (axn_arena->next) { AxnChunk *n = axn_arena->next; axn_arena_total -= axn_arena->size; free(axn_arena); axn_arena = n; }
    axn_arena->used = (sizeof(AxnChunk) + 15) & ~(size_t)15;
}
#define MAX_SEQ_ITEMS ((int64_t)1 << 28)
static void *axn_alloc(AxNatCtx *c, size_t need) {
    need = (need + 15) & ~(size_t)15;
    if (!axn_arena || axn_arena->size - axn_arena->used < need) {
        size_t head = (sizeof(AxnChunk) + 15) & ~(size_t)15;
        size_t size = need + head > ((size_t)1 << 16) ? need + head : ((size_t)1 << 16);
        if (axn_arena_total + size > AXN_ARENA_MAX) axn_bail(c);   /* the interpreter decides */
        AxnChunk *k = (AxnChunk *)malloc(size);
        if (!k) axn_bail(c);
        k->next = axn_arena; k->size = size; k->used = head;
        axn_arena = k; axn_arena_total += size;
    }
    void *r = (char *)axn_arena + axn_arena->used;
    axn_arena->used += need;
    return r;
}
static AxnRegion *axn_region(AxNatCtx *c, int64_t cap) {
    if (cap < 16) cap = 16;
    if (cap > 2 * MAX_SEQ_ITEMS) axn_bail(c);
    AxnRegion *r = (AxnRegion *)axn_alloc(c, sizeof(AxnRegion) + (size_t)cap * sizeof(AxnCell));
    r->cap = cap; r->top = 0; r->clock = 0; r->fwd = NULL;
    return r;
}
/* xs is intact: it ends at or below the top, and its last cell is no newer than xs. */
static inline int axn_sok(const AxnRegion *r, int64_t n, uint64_t t) { return n == 0 || (n <= r->top && r->c[n - 1].s <= t); }
/* Write m values at cell n of r (n <= top); the cells above are no longer part of any intact sequence.
   Returns the new stamp. */
static inline uint64_t axn_swrite(AxnRegion *r, int64_t n, int64_t m, const int64_t *v) {
    uint64_t t = ++r->clock;
    for (int64_t j = 0; j < m; j++) { r->c[n + j].v = v[j]; r->c[n + j].s = t; }
    r->top = n + m;
    return t;
}
/* [v0, ..., v(m-1)]: a new region. */
static inline void axn_slit(AxNatCtx *c, int64_t m, const int64_t *v, int64_t *o0, int64_t *o1, int64_t *o2) {
    if (m > MAX_SEQ_ITEMS) axn_bail(c);
    AxnRegion *r = axn_region(c, 2 * m);
    *o2 = (int64_t)axn_swrite(r, 0, m, v); *o0 = (int64_t)(intptr_t)r; *o1 = m;
}
/* xs ++ [v0, ..., v(m-1)]: written in place after xs. With no room, xs is copied to the start of the
   region's one larger successor (made once, then reused like any region: the copy overwrites what
   earlier copies left there), so a search that outgrows a region copies once per step across the
   boundary and allocates nothing more. */
static inline void axn_spush(AxNatCtx *c, int64_t x0, int64_t x1, int64_t x2, int64_t m, const int64_t *v,
                             int64_t *o0, int64_t *o1, int64_t *o2) {
    AxnRegion *r = (AxnRegion *)(intptr_t)x0;
    if (AXN_UNLIKELY(!axn_sok(r, x1, (uint64_t)x2))) axn_bail(c);
    if (AXN_UNLIKELY(x1 + m > r->cap)) {
        if (x1 + m > MAX_SEQ_ITEMS) axn_bail(c);
        AxnRegion *q = r->fwd;
        if (!q || q->cap < x1 + m) { q = axn_region(c, 2 * (x1 + m)); r->fwd = q; }
        uint64_t t = ++q->clock;
        for (int64_t j = 0; j < x1; j++) { q->c[j].v = r->c[j].v; q->c[j].s = t; }
        q->top = x1;
        r = q;
    }
    *o2 = (int64_t)axn_swrite(r, x1, m, v); *o0 = (int64_t)(intptr_t)r; *o1 = x1 + m;
}
/* xs ++ ys for two native sequences: ys is copied out first (it may share xs's region). */
static void axn_scat(AxNatCtx *c, int64_t x0, int64_t x1, int64_t x2, int64_t y0, int64_t y1, int64_t y2,
                     int64_t *o0, int64_t *o1, int64_t *o2) {
    const AxnRegion *ry = (const AxnRegion *)(intptr_t)y0;
    if (AXN_UNLIKELY(!axn_sok(ry, y1, (uint64_t)y2))) axn_bail(c);
    if (x1 + y1 > MAX_SEQ_ITEMS) axn_bail(c);
    int64_t *v = (int64_t *)axn_alloc(c, (size_t)(y1 ? y1 : 1) * sizeof(int64_t));
    for (int64_t j = 0; j < y1; j++) v[j] = ry->c[j].v;
    axn_spush(c, x0, x1, x2, y1, v, o0, o1, o2);
}
/* xs[i]: !Oob (bail) unless 0 <= i < n; a sequence that is not intact bails. */
static inline int64_t axn_stidx(AxNatCtx *c, int64_t x0, int64_t x1, int64_t x2, int64_t i) {
    const AxnRegion *r = (const AxnRegion *)(intptr_t)x0;
    if (AXN_UNLIKELY((uint64_t)i >= (uint64_t)x1 || x1 > r->top || r->c[x1 - 1].s > (uint64_t)x2)) axn_bail(c);
    return r->c[i].v;
}
/* len(xs), of an intact sequence (keeping every read checked keeps the rule simple). */
static inline int64_t axn_stlen(AxNatCtx *c, int64_t x0, int64_t x1, int64_t x2) {
    if (AXN_UNLIKELY(!axn_sok((const AxnRegion *)(intptr_t)x0, x1, (uint64_t)x2))) axn_bail(c);
    return x1;
}
/* ---- Native tables (kind TAB): [c | i <- r], PUSH and SETX, a scatter's table. A table is (header, n)
   with its items after the header, bytes (w = 1) or int64 (w = 8), the width chosen per function from
   the values it can hold. The translator proves where no other live register may hold the same table,
   and only there writes in place (inplace = 1), as the interpreter does when its count is 1; elsewhere it
   copies first. A call passes a table as a borrowed sequence (AxNatSeq) that the callee only reads. */
typedef struct { int64_t cap, pad; } AxnTab;
#define AXN_TDATA(h) ((unsigned char *)((AxnTab *)(intptr_t)(h) + 1))
/* Bytes holding n items of width w; w = 0 is one bit per item (a table of 0s and 1s, as the engine's
   bit tables: eight times fewer bytes, so a sieve's table stays in the processor's caches). */
static inline size_t axn_tbytes(int64_t n, int w) { return w ? (size_t)n * (size_t)w : ((size_t)n + 7) >> 3; }
static AxnTab *axn_tnew(AxNatCtx *c, int64_t cap, int w) {
    if (cap < 16) cap = 16;
    if (cap > MAX_SEQ_ITEMS) cap = MAX_SEQ_ITEMS;
    AxnTab *h = (AxnTab *)axn_alloc(c, sizeof(AxnTab) + axn_tbytes(cap, w));
    h->cap = cap;
    return h;
}
static inline void axn_tput(AxNatCtx *c, unsigned char *d, int64_t i, int64_t v, int w) {
    if (w == 0) {
        if (AXN_UNLIKELY((uint64_t)v > 1)) axn_bail(c);
        unsigned char m = (unsigned char)(1u << (i & 7));
        d[i >> 3] = (unsigned char)(v ? d[i >> 3] | m : d[i >> 3] & ~m);
    } else if (w == 1) { if (AXN_UNLIKELY((uint64_t)v > 255)) axn_bail(c); d[i] = (unsigned char)v; }
    else ((int64_t *)(void *)d)[i] = v;
}
static inline int64_t axn_tget(const unsigned char *d, int64_t i, int w) {
    return w == 0 ? (d[i >> 3] >> (i & 7)) & 1 : w == 1 ? (int64_t)d[i] : ((const int64_t *)(const void *)d)[i];
}
static inline void axn_tlit(AxNatCtx *c, int64_t m, const int64_t *v, int w, int64_t *o0, int64_t *o1) {
    AxnTab *h = axn_tnew(c, 2 * m, w);
    for (int64_t j = 0; j < m; j++) axn_tput(c, AXN_TDATA(h), j, v[j], w);
    *o0 = (int64_t)(intptr_t)h; *o1 = m;
}
/* xs ++ [v]: in place unless shared (or full), as PUSH */
static inline void axn_tpush(AxNatCtx *c, int64_t x0, int64_t n, int64_t v, int w, int inplace,
                             int64_t *o0, int64_t *o1) {
    AxnTab *h = (AxnTab *)(intptr_t)x0;
    if (AXN_UNLIKELY(n >= MAX_SEQ_ITEMS)) axn_bail(c);
    if (AXN_UNLIKELY(!inplace || n >= h->cap)) {
        AxnTab *g = axn_tnew(c, 2 * (n + 1), w);
        memcpy(AXN_TDATA(g), AXN_TDATA(h), axn_tbytes(n, w));
        h = g;
    }
    axn_tput(c, AXN_TDATA(h), n, v, w);
    *o0 = (int64_t)(intptr_t)h; *o1 = n + 1;
}
/* m more copies of v (a comprehension of a constant over a range, all at once): in place unless
   shared, with the capacity the pushes one by one would have reached. */
static inline void axn_tfill(AxNatCtx *c, int64_t x0, int64_t n, int64_t v, int64_t m, int w, int inplace,
                             int64_t *o0, int64_t *o1) {
    AxnTab *h = (AxnTab *)(intptr_t)x0;
    if (AXN_UNLIKELY(m > MAX_SEQ_ITEMS - n)) axn_bail(c);
    if (AXN_UNLIKELY((uint64_t)v > (w == 0 ? 1u : w == 1 ? 255u : UINT64_MAX))) axn_bail(c);
    if (AXN_UNLIKELY(!inplace || n + m > h->cap)) {
        int64_t cap = h->cap;
        while (cap < n + m) cap *= 2;
        AxnTab *g = axn_tnew(c, cap, w);
        memcpy(AXN_TDATA(g), AXN_TDATA(h), axn_tbytes(n, w));
        h = g;
    }
    unsigned char *d = AXN_TDATA(h);
    int64_t i = n, e = n + m;
    if (w == 0) {
        for (; i < e && (i & 7); i++) axn_tput(c, d, i, v, 0);
        int64_t whole = (e - i) >> 3;
        memset(d + (i >> 3), v ? 0xff : 0, (size_t)whole);
        for (i += whole * 8; i < e; i++) axn_tput(c, d, i, v, 0);
    } else if (w == 1) memset(d + n, (int)v, (size_t)m);
    else for (; i < e; i++) ((int64_t *)(void *)d)[i] = v;
    *o0 = (int64_t)(intptr_t)h; *o1 = e;
}
/* xs with xs[i] = v: !Oob (bail) unless 0 <= i < n; in place unless shared, as SETX */
static inline void axn_tset(AxNatCtx *c, int64_t x0, int64_t n, int64_t i, int64_t v, int w, int inplace,
                            int64_t *o0, int64_t *o1) {
    AxnTab *h = (AxnTab *)(intptr_t)x0;
    if (AXN_UNLIKELY((uint64_t)i >= (uint64_t)n)) axn_bail(c);
    if (!inplace) {
        AxnTab *g = axn_tnew(c, n, w);
        memcpy(AXN_TDATA(g), AXN_TDATA(h), axn_tbytes(n, w));
        h = g;
    }
    axn_tput(c, AXN_TDATA(h), i, v, w);
    *o0 = (int64_t)(intptr_t)h; *o1 = n;
}
static inline int64_t axn_tidx(AxNatCtx *c, int64_t x0, int64_t n, int64_t i, int w) {
    if (AXN_UNLIKELY((uint64_t)i >= (uint64_t)n)) axn_bail(c);
    return axn_tget(AXN_TDATA(x0), i, w);
}
/* A table lent to a call, as a borrowed sequence (s lives in the caller's statement). */
static inline int64_t axn_tlend(AxNatSeq *s, int64_t x0, int64_t n, int w) {
    s->data = AXN_TDATA(x0); s->n = (uint64_t)n; s->lo = 0; s->step = 0;
    s->layout = w == 0 ? AXN_SEQ_BIT : w == 1 ? AXN_SEQ_U8 : AXN_SEQ_I64;
    return (int64_t)(intptr_t)s;
}
/* The two counters every thread writes get their own cache lines, away from the fields every thread
   only reads, so a claim does not make the other processors reload the item description. */
typedef struct {
    AxNatCtx base; uint32_t depth; axn_item_fn fn; const int64_t *caps;
    int64_t first, step, count;
    long chunk;                      /* items per claim */
    int jumps;                       /* one backward jump per item */
    char pad0[64];
    volatile long next;
    char pad1[64 - sizeof(long)];
    volatile long failed;
    char pad2[64 - sizeof(long)];
} AxnPar;
typedef struct { AxnPar *p; int64_t sum; uint64_t steps; } AxnPart;

static long axn_par_next(AxnPar *p) {
#if defined(_WIN32)
    return InterlockedExchangeAdd(&p->next, p->chunk);
#else
    return __atomic_fetch_add(&p->next, p->chunk, __ATOMIC_RELAXED);
#endif
}
static void axn_par_fail(AxnPar *p) {
#if defined(_WIN32)
    InterlockedExchange(&p->failed, 1);
#else
    __atomic_store_n(&p->failed, 1, __ATOMIC_RELAXED);
#endif
}
static int axn_par_failed(AxnPar *p) {
#if defined(_WIN32)
    return InterlockedCompareExchange(&p->failed, 0, 0) != 0;
#else
    return __atomic_load_n(&p->failed, __ATOMIC_RELAXED) != 0;
#endif
}
static void axn_par_work(AxnPart *w) {
    AxnPar *p = w->p;
    AxNatCtx c = p->base;            /* own budget copy and bail point */
    /* sum and items are not read after a bail (the part is then dropped), so they need not be volatile */
    int64_t sum = 0;
    uint64_t items = 0;
    axn_in_par = 1;
    if (setjmp(c.bail)) { axn_par_fail(p); w->sum = 0; w->steps = 0; return; }
    const int64_t first = p->first, step = p->step, count = p->count;
    axn_item_fn fn = p->fn;
    for (;;) {
        if (axn_par_failed(p)) break;
        long i = axn_par_next(p);    /* claims items i .. i + chunk - 1 */
        if (i >= count) break;
        long end = count - i < p->chunk ? (long)count : i + p->chunk;
        items += (uint64_t)(end - i);
        for (; i < end; i++) {
            int64_t t = fn(&c, p->depth, p->caps, (int64_t)((uint64_t)first + (uint64_t)i * (uint64_t)step));
            if (AXN_UNLIKELY(AXN_ADD(sum, t, &sum))) axn_bail(&c);
        }
    }
    w->sum = sum;
    w->steps = (p->base.left - c.left) + (p->jumps ? items : 0);   /* the terms' steps, and any backward jumps */
}
#if defined(_WIN32)
static unsigned __stdcall axn_par_thread(void *arg) { axn_par_work((AxnPart *)arg); axn_sfree(); return 0; }
#else
static void *axn_par_thread(void *arg) { axn_par_work((AxnPart *)arg); axn_sfree(); return NULL; }
#endif
static int axn_threads(void) {
    const char *e = getenv("AXIOM_THREADS");
    long n = e && *e ? strtol(e, NULL, 10) : 0;
    if (n <= 0) {
#if defined(_WIN32)
        SYSTEM_INFO si; GetSystemInfo(&si); n = (long)si.dwNumberOfProcessors;
#else
        n = sysconf(_SC_NPROCESSORS_ONLN);
#endif
    }
    return n < 1 ? 1 : n > 256 ? 256 : (int)n;
}
static uint64_t axn_warm_g = UINT64_MAX;   /* AXN_PAR_WARM, or AXIOM_PAR_WARM; set at every entry */
static int axn_par_threads(void);
static uint64_t axn_par_warm(void);
/* Calls at most AXN_PAR_LEVELS deeper than the engine's entry use the versions of recursive functions
   whose until loops may go parallel (generate). */
#define AXN_PAR_LEVELS 12u
static uint32_t axn_pdepth_g;
static void axn_par_init(AxNatCtx *c) {
    if (axn_warm_g == UINT64_MAX) axn_warm_g = axn_par_warm();
    axn_pdepth_g = c->depth + 1 + AXN_PAR_LEVELS;
}
/* A loop that has taken axn_warm_g steps may go parallel: not inside a parallel part, and with threads. */
static int axn_par_now(void) { return !axn_in_par && axn_par_threads() > 1; }
static uint64_t axn_par_warm(void) {
    static volatile long long warm = -1;     /* AXIOM_PAR_WARM overrides (tests use 0) */
    if (warm < 0) { const char *e = getenv("AXIOM_PAR_WARM"); warm = e && *e ? atoll(e) : (long long)AXN_PAR_WARM; }
    return (uint64_t)warm;
}
static int axn_par_threads(void) {
    static volatile int nt = 0;
    if (!nt) nt = axn_threads();
    return nt;
}
static int64_t axn_par_run(AxNatCtx *c, uint32_t depth, axn_item_fn fn, const int64_t *caps,
                           int64_t first, int64_t step, int64_t count, int jumps, int warmup);
/* acc0 + the sum of fn(x_i) for the items of the range (first, step, count), with the loop's steps. */
static int64_t axn_par_sum(AxNatCtx *c, uint32_t depth, axn_item_fn fn, const int64_t *caps,
                           int64_t first, int64_t step, int64_t count) {
    return axn_par_run(c, depth, fn, caps, first, step, count, 1, 1);
}
/* The sum of fn(x_i); jumps: each item also takes one backward jump (a fold's loop); warmup: items
   first run on this thread until they have taken AXN_PAR_WARM steps. */
static int64_t axn_par_run(AxNatCtx *c, uint32_t depth, axn_item_fn fn, const int64_t *caps,
                           int64_t first, int64_t step, int64_t count, int jumps, int warmup) {
    uint64_t warm = warmup ? axn_par_warm() : 0;
    int64_t sum = 0, i = 0;
    uint64_t start = c->left;
    for (; i < count; i++) {          /* warm-up on this thread */
        if (start - c->left >= warm && !axn_in_par) break;
        sum = axn_add(c, sum, fn(c, depth, caps, (int64_t)((uint64_t)first + (uint64_t)i * (uint64_t)step)));
        if (jumps) AXN_STEP(c);
    }
    if (i == count) return sum;
    int nt = axn_par_threads();
    if (nt < 2) {
        for (; i < count; i++) {
            sum = axn_add(c, sum, fn(c, depth, caps, (int64_t)((uint64_t)first + (uint64_t)i * (uint64_t)step)));
            if (jumps) AXN_STEP(c);
        }
        return sum;
    }
    AxnPar p;
    p.base = *c; p.depth = depth; p.fn = fn; p.caps = caps;
    p.first = (int64_t)((uint64_t)first + (uint64_t)i * (uint64_t)step); p.step = step; p.count = count - i;
    p.jumps = jumps;
    p.next = 0; p.failed = 0;
    /* about 32 claims per thread: cheap items are not one shared write each, and uneven items still
       spread (a range of fewer than 32 items per thread is claimed one by one) */
    p.chunk = (long)(p.count / ((int64_t)nt * 32));
    if (p.chunk < 1) p.chunk = 1;
    AxnPart parts[256];
    for (int t = 0; t < nt; t++) { parts[t].p = &p; parts[t].sum = 0; parts[t].steps = 0; }
    /* each thread may go as deep as this one could, with frames of at most AXN_MAX_FRAME bytes */
    size_t stack = (size_t)(c->max_depth - depth + 64) * AXN_MAX_FRAME + ((size_t)1 << 20);
    int started = 1;
#if defined(_WIN32)
    HANDLE th[256];
    for (int t = 1; t < nt; t++) {
        th[t] = (HANDLE)_beginthreadex(NULL, (unsigned)stack, axn_par_thread, &parts[t], 0, NULL);
        if (!th[t]) break;
        started++;
    }
    axn_par_work(&parts[0]);
    for (int t = 1; t < started; t++) { WaitForSingleObject(th[t], INFINITE); CloseHandle(th[t]); }
#else
    pthread_t th[256];
    pthread_attr_t attr;
    pthread_attr_init(&attr);
    pthread_attr_setstacksize(&attr, stack);
    for (int t = 1; t < nt; t++) {
        if (pthread_create(&th[t], &attr, axn_par_thread, &parts[t]) != 0) break;
        started++;
    }
    pthread_attr_destroy(&attr);
    int was = axn_in_par;
    axn_par_work(&parts[0]);
    axn_in_par = was;
    for (int t = 1; t < started; t++) pthread_join(th[t], NULL);
#endif
    if (getenv("AXIOM_PAR_STATS"))
        fprintf(stderr, "{\"par\":{\"threads\":%d,\"warm\":%lld,\"items\":%lld}}\n", started, (long long)i, (long long)(count - i));
    if (p.failed) axn_bail(c);
    uint64_t steps = 0;
    for (int t = 0; t < started; t++) {
        sum = axn_add(c, sum, parts[t].sum);
        /* every item ran without failure, so the interpreter would too, and run out of steps */
        if (parts[t].steps > c->left - steps) axn_steps_out(c);
        steps += parts[t].steps;
    }
    c->left -= steps;
    return sum;
}
/* powmod(b, e, m): b^e mod |m| in 0..|m|-1, as the engine computes it. e < 0 (not N) and m = 0 (!Div0): bail. */
static inline uint64_t axn_mulmod(uint64_t a, uint64_t b, uint64_t m) {
#if defined(__SIZEOF_INT128__)
    __extension__ typedef unsigned __int128 axn_u128;
    return (uint64_t)(((axn_u128)a * b) % m);
#else
    uint64_t r = 0;
    while (b) {
        if (b & 1) r = r >= m - a ? r - (m - a) : r + a;
        b >>= 1;
        a = a >= m - a ? a - (m - a) : a + a;
    }
    return r;
#endif
}
static inline int64_t axn_powmod(AxNatCtx *c, int64_t b, int64_t e, int64_t m) {
    if (AXN_UNLIKELY(e < 0 || m == 0)) axn_bail(c);
    uint64_t M = m < 0 ? (uint64_t)0 - (uint64_t)m : (uint64_t)m;
    uint64_t x = b < 0 ? (uint64_t)0 - (uint64_t)b : (uint64_t)b;
    x %= M; if (b < 0 && x) x = M - x;
    uint64_t r = 1 % M, k = (uint64_t)e;
    for (; k; k >>= 1) { if (k & 1) r = axn_mulmod(r, x, M); x = axn_mulmod(x, x, M); }
    return (int64_t)r;
}
/* isqrt(n): the largest r with r * r <= n, for n >= 0, as the engine's ax_isqrt64. n < 0 (not N): bail. */
static inline int64_t axn_isqrt(AxNatCtx *c, int64_t a) {
    if (AXN_UNLIKELY(a < 0)) axn_bail(c);
    uint64_t n = (uint64_t)a;
    if (n < 2) return a;
#if defined(__GNUC__) && (defined(__x86_64__) || defined(__aarch64__)) && !defined(AX_NO_HW_SQRT)
    /* The processor's square root instruction gives a guess within 1 of the answer (the double is
       rounded twice); the two loops then make it exact, whatever the guess was. */
    double d = (double)n, s;
#if defined(__x86_64__)
    __asm__("sqrtsd %1, %0" : "=x"(s) : "x"(d));
#else
    __asm__("fsqrt %d0, %d1" : "=w"(s) : "w"(d));
#endif
    uint64_t r = s >= 4294967295.0 ? 4294967295u : (uint64_t)s;   /* floor(sqrt(n)) < 2^32 */
    while (r * r > n) r--;
    while (r < 4294967295u && (r + 1) * (r + 1) <= n) r++;
    return (int64_t)r;
#else
    /* Newton from above, integers only */
    unsigned bits = 0; uint64_t u = n;
    while (u) { ++bits; u >>= 1; }
    uint64_t x = (uint64_t)1 << ((bits + 1) / 2);
    for (;;) {
        uint64_t y = (x + n / x) / 2;
        if (y >= x) return (int64_t)x;
        x = y;
    }
#endif
}
/* bitlen(n): binary digits of n >= 0, bitlen(0) = 0. n < 0 (not N): bail. */
static inline int64_t axn_bitlen(AxNatCtx *c, int64_t a) {
    if (AXN_UNLIKELY(a < 0)) axn_bail(c);
    int64_t r = 0; uint64_t u = (uint64_t)a;
    while (u) { ++r; u >>= 1; }
    return r;
}
static inline int64_t axn_asn(AxNatCtx *c, int64_t a) { if (AXN_UNLIKELY(a < 0)) axn_bail(c); return a; }
static inline int64_t axn_asu8(AxNatCtx *c, int64_t a) { if (AXN_UNLIKELY(a < 0 || a > 255)) axn_bail(c); return a; }
/* a..b by k as (first, step, count), as RANGE: k <= 0 is !Range; more than 2^28 items is the
   interpreter's sequence limit; both bail. No list is built. */
static inline void axn_range(AxNatCtx *c, int64_t lo, int64_t hi, int64_t k, int64_t *first, int64_t *step, int64_t *count) {
    if (AXN_UNLIKELY(k <= 0)) axn_bail(c);
    uint64_t n = lo > hi ? 0 : ((uint64_t)hi - (uint64_t)lo) / (uint64_t)k + 1;
    if (AXN_UNLIKELY(n > (UINT64_C(1) << 28))) axn_bail(c);
    *first = lo; *step = k; *count = (int64_t)n;
}
/* xs[i] of a range: !Oob unless 0 <= i < count. */
static inline int64_t axn_idx(AxNatCtx *c, int64_t first, int64_t step, int64_t count, int64_t i) {
    if (AXN_UNLIKELY((uint64_t)i >= (uint64_t)count)) axn_bail(c);
    return (int64_t)((uint64_t)first + (uint64_t)i * (uint64_t)step);
}
/* xs[i] of a borrowed sequence (AxNatSeq): !Oob unless 0 <= i < n. */
static inline int64_t axn_sidx(AxNatCtx *c, const AxNatSeq *s, int64_t i) {
    if (AXN_UNLIKELY((uint64_t)i >= s->n)) axn_bail(c);
    switch (s->layout) {
    case AXN_SEQ_U8: return ((const unsigned char *)s->data)[i];
    case AXN_SEQ_I64: return ((const int64_t *)s->data)[i];
    case AXN_SEQ_BIT: return (((const unsigned char *)s->data)[(uint64_t)i >> 3] >> ((uint64_t)i & 7)) & 1;
    default: return (int64_t)((uint64_t)s->lo + (uint64_t)i * (uint64_t)s->step);
    }
}
/* acc + xs[i] + ... + xs[n-1] of a borrowed sequence (0 <= i < n = its length): a bit table counts its
   ones a word at a time, bytes add up without overflow (n < 2^56), and anything else adds item by item,
   bailing where the exact total leaves int64. */
static inline uint64_t axn_ones(uint64_t x) {
    x = x - ((x >> 1) & UINT64_C(0x5555555555555555));
    x = (x & UINT64_C(0x3333333333333333)) + ((x >> 2) & UINT64_C(0x3333333333333333));
    x = (x + (x >> 4)) & UINT64_C(0x0f0f0f0f0f0f0f0f);
    return (x * UINT64_C(0x0101010101010101)) >> 56;
}
static int64_t axn_ssum(AxNatCtx *c, const AxNatSeq *s, int64_t i, int64_t n, int64_t acc) {
    const unsigned char *d = (const unsigned char *)s->data;
    uint64_t t = 0;
    switch (s->layout) {
    case AXN_SEQ_BIT:
        for (; i < n && (i & 7); i++) t += (d[i >> 3] >> (i & 7)) & 1;
        for (; i + 64 <= n; i += 64) { uint64_t w; memcpy(&w, d + (i >> 3), 8); t += axn_ones(w); }
        for (; i < n; i++) t += (d[i >> 3] >> (i & 7)) & 1;
        break;
    case AXN_SEQ_U8:
        for (; i < n; i++) t += d[i];
        break;
    default:
        for (; i < n; i++) acc = axn_add(c, acc, axn_sidx(c, s, i));
        return acc;
    }
    if (AXN_UNLIKELY(t > (uint64_t)INT64_MAX)) axn_bail(c);
    return axn_add(c, acc, (int64_t)t);
}
'''


MAX_KIND_DEPTH = 6


def depth(k):
    if isinstance(k, tuple) and k[0] == 'rec':
        return 1 + max((depth(v) for _, v in k[1]), default=0)
    if isinstance(k, tuple) and k[0] == 'clo':
        return 1 + max((depth(v) for v in k[2]), default=0)
    return 0


def bounded(k):
    return TOP if k not in (BOT, TOP) and depth(k) > MAX_KIND_DEPTH else k


def successors(ins, k, pos):
    at, e, a = ins[k]
    n = e['name']
    if n == 'JMP':
        return [pos[a[0]]]
    if n in ('JF', 'JT'):
        return [pos[a[1]], k + 1]
    if n in ('RET', 'FAIL'):
        return []
    return [k + 1] if k + 1 < len(ins) else []


def liveness(f):
    """live_out[k]: the registers read on some path after instruction k before being written."""
    ins = f.ins
    pos = {at: k for k, (at, e, a) in enumerate(ins)}
    succ = [successors(ins, k, pos) for k in range(len(ins))]
    use = [{r for r, _ in reads(e['name'], a)} for at, e, a in ins]
    dfn = [writes(e['name'], a) for at, e, a in ins]
    live_in = [set() for _ in ins]
    live_out = [set() for _ in ins]
    changed = True
    while changed:
        changed = False
        for k in reversed(range(len(ins))):
            out = set().union(*(live_in[s] for s in succ[k])) if succ[k] else set()
            inn = use[k] | (out - {dfn[k]})
            if out != live_out[k] or inn != live_in[k]:
                live_out[k], live_in[k] = out, inn
                changed = True
    return live_out


def seq_classes(f):
    """Register classes joined by MOVE, PUSH, SETX and CAT (the registers a sequence value flows
    through): {register: 'tab' | 'stk' | 'empty'} for registers that hold a SEQ, PUSH or SETX value."""
    parent = {}

    def find(r):
        while parent.setdefault(r, r) != r:
            parent[r] = parent[parent[r]]
            r = parent[r]
        return r

    def union(x, y):
        parent[find(x)] = find(y)
    for at, e, a in f.ins:
        n = e['name']
        if n == 'MOVE':
            union(a[0], a[1])
        elif n in ('PUSH', 'SETX', 'CAT'):
            union(a[0], a[1])
            if n == 'CAT':
                union(a[0], a[2])
    tag = {}
    for at, e, a in f.ins:
        n = e['name']
        r = find(a[0]) if n in ('PUSH', 'SETX', 'CAT', 'SEQ') else None
        if n in ('PUSH', 'SETX'):
            tag[r] = 'tab'
        elif n == 'CAT' or (n == 'SEQ' and a[1]):
            tag.setdefault(r, 'stk')
            if tag[r] == 'empty':
                tag[r] = 'stk'
        elif n == 'SEQ':
            tag.setdefault(r, 'empty')
    return {r: tag[find(r)] for r in parent if find(r) in tag} | \
        {a[0]: tag[find(a[0])] for at, e, a in f.ins if e['name'] == 'SEQ' and find(a[0]) in tag}


class Analysis:
    def __init__(self, funcs, consts):
        self.funcs, self.consts = funcs, consts
        self.by_index = {f.index: f for f in funcs}

    def reject(self, f, why):
        if f.ok:
            f.ok, f.why = False, why
            return True
        return False

    def screen(self):
        for f in self.funcs:
            for at, e, a in f.ins:
                if e['name'] not in SUPPORTED:
                    self.reject(f, f"uses {e['name']}")
                    break

    def hints(self):
        """Scalar parameter kinds from how the body itself uses them (directly or through copies)."""
        for f in self.funcs:
            if not f.ok:
                continue
            origin = {r: {r} for r in range(f.nparams)}
            for _ in range(3):
                for at, e, a in f.ins:
                    if e['name'] == 'MOVE' and a[1] in origin:
                        origin.setdefault(a[0], set()).update(origin[a[1]])
            used = set()
            # Sequence parameters only for loop-free functions (per-element callbacks such as a scatter
            # or comprehension step). A loop over a whole table stays interpreted, where the VM runs
            # its common shapes fused over the packed storage (a byte or bit sum, a constant scatter);
            # element-by-element native reads would be slower there.
            loops = any((e['name'] == 'JMP' and a[0] < at) or (e['name'] in ('JF', 'JT') and a[1] < at)
                        for at, e, a in f.ins)
            f.structural = set()
            for at, e, a in f.ins:
                for reg, want in reads(e['name'], a):
                    if reg in origin:
                        used.update(origin[reg])
                    if want is not None and reg in origin:
                        for p in origin[reg]:
                            f.hint[p] = join(f.hint[p], want)
                # read as a record, function value or range: never an integer
                if e['name'] in ('GET', 'CALL', 'LEN', 'IDX') and a[1] in origin:
                    f.structural |= origin[a[1]]
                if e['name'] in ('IDX', 'LEN') and a[1] in origin and not loops:
                    f.seqhint.update(origin[a[1]])
            f.unused = set(range(f.nparams)) - used

    @staticmethod
    def default(f, p):
        """The kind of a parameter nothing else determined: a sequence if the body indexes it, else an
        integer."""
        return SEQK if p in f.seqhint else I

    def run(self):
        self.screen()
        self.hints()
        for f in self.funcs:
            f.params = list(f.hint)
        for _ in range(1000):
            changed = False
            for f in self.funcs:
                if f.ok:
                    changed |= self.flow(f, final=False)
            if not changed:
                # Parameters nothing constrains: integers. First only in functions that no translatable
                # function refers to (entries from the interpreter), whose kinds then propagate to the
                # functions they call; only if that is not enough, everywhere.
                referenced = {a[1] for g in self.funcs if g.ok for at, e, a in g.ins
                              if e['name'] in ('CALLF', 'CLOS')}
                for scope in ('entries', 'all'):
                    for f in self.funcs:
                        if f.ok and BOT in f.params and (scope == 'all' or f.index not in referenced):
                            if any(k == BOT and p in f.structural and p not in f.seqhint for p, k in enumerate(f.params)):
                                # a record or function value nothing native passes in: not an
                                # integer, so not translatable (and it must not spread kinds)
                                self.reject(f, 'a structured parameter no native caller passes')
                            else:
                                f.params = [self.default(f, j) if p == BOT else p for j, p in enumerate(f.params)]
                            changed = True
                    if changed:
                        break
            if not changed:
                break
        for f in self.funcs:
            if not f.ok:
                continue
            f.params = [self.default(f, j) if p == BOT else p for j, p in enumerate(f.params)]
            if f.ret == BOT:
                f.ret = I               # never returns normally: any kind will do
            bad = [p for p, k in enumerate(f.params) if not concrete(k)]
            if bad:
                self.reject(f, f'parameter {bad[0]} has no single kind')
            elif not concrete(f.ret):
                self.reject(f, 'the result has no single kind')
        changed = True
        while changed:
            changed = False
            for f in self.funcs:
                if f.ok and not self.flow(f, final=True):
                    changed = True
        changed = True
        while changed:
            changed = False
            for f in self.funcs:
                if f.ok and not f.allocates:
                    for at, e, a in f.ins:
                        n = e['name']
                        g = None
                        if n == 'CALLF':
                            g = self.by_index[a[1]]
                        elif n == 'CALL':
                            g = self.by_index[f.regkind[a[1]][1]]
                        if n in ALLOCATING or (g is not None and g.allocates):
                            f.allocates = changed = True
                            break
        return [f for f in self.funcs if f.ok]

    def flow(self, f, final):
        """Forward kind analysis of f's bytecode. Not final: grow the kinds of parameters (from native
        call sites) and of results; returns True if anything grew. Final: verify against the fixed
        kinds and record each register's kind; on any doubt reject f and return False."""
        ins = f.ins
        pos = {at: k for k, (at, e, a) in enumerate(ins)}
        init = [(f.params[p], False) for p in range(f.nparams)] + [(BOT, True)] * (f.nregs - f.nparams)
        if not hasattr(f, 'live_out'):
            f.live_out = liveness(f)
            f.seqcls = seq_classes(f)
            # `LINT r, 0` into a register nothing reads afterwards: axc clears a reference so the
            # interpreter's count drops (the sole-owner rule). No value: it keeps r's kind, and no code.
            f.deadclear = {k for k, (at, e, a) in enumerate(ins)
                           if e['name'] == 'LINT' and a[1] == 0 and a[0] not in f.live_out[k]}
        states = [None] * len(ins)
        states[0] = init
        work = [0]
        changed = False
        need_def = set()
        written = {}

        def fail(why):
            return not self.reject(f, why)

        def bind(g, p, k):
            nonlocal changed
            new = bounded(join(g.params[p], k))
            if new != g.params[p]:
                g.params[p] = new
                changed = True

        while work:
            k = work.pop()
            st = list(states[k])
            at, e, a = ins[k]
            n = e['name']
            if final:
                for reg, want in reads(n, a):
                    kind, und = st[reg]
                    if kind in (BOT, TOP):
                        return fail(f'register {reg} has no single kind at {at}')
                    if want is not None and kind != want:
                        return fail(f'register {reg} is {show(kind)}, not {show(want)}, at {at}')
                    if und:
                        need_def.add(reg)
            out = None
            kind = lambda r: st[r][0]
            if k in f.deadclear:
                n = 'NOP'
            if n == 'NOP':
                pass
            elif n in ('LINT', 'LEN', 'IDX') or n in ARITH or n in ('NEG', 'ASN', 'ASU8', 'ASI', 'POWMOD', 'BITLEN', 'ISQRT'):
                out = I
                if final and n == 'LEN' and kind(a[1]) not in (RNG, SEQK, STK, TAB):
                    return fail(f'len of {show(kind(a[1]))} at {at}')
                if final and n == 'IDX' and kind(a[1]) not in (RNG, SEQK, STK, TAB):
                    return fail(f'indexing {show(kind(a[1]))} at {at}')
            elif n in ('LBOOL', 'EQ', 'LT', 'LE', 'NOT', 'EVEN'):
                out = B
                if final and n == 'EQ' and not (kind(a[1]) == kind(a[2]) and kind(a[1]) in (I, B)):
                    return fail(f'== on {show(kind(a[1]))} and {show(kind(a[2]))} at {at}')
            elif n == 'MOVE':
                out = kind(a[1])
            elif n == 'RANGE':
                out = RNG
            elif n == 'SEQ':
                cls = f.seqcls.get(a[0])
                out = TAB if cls == 'tab' else RNG if cls == 'empty' else STK
            elif n == 'CAT':
                out = STK
            elif n in ('PUSH', 'SETX'):
                out = TAB
            elif n == 'REC':
                parts = [kind(r) for _, r in a[1]]
                if TAB in parts:
                    return fail(f'a native table in a record at {at}')
                names = [self.consts[c] for c, _ in a[1]]
                out = bounded(compose(parts, lambda: ('rec', tuple(sorted(zip(names, parts))))))
            elif n == 'GET':
                rk, name = kind(a[1]), self.consts[a[2]]
                if isinstance(rk, tuple) and rk[0] == 'rec' and field(rk, name) is not None:
                    out = field(rk, name)[1]
                elif rk == BOT:
                    out = BOT
                else:
                    if final:
                        return fail(f'field {name} of {show(rk)} at {at}')
                    out = TOP
            elif n == 'CLOS':
                parts = [kind(r) for r in a[2]]
                if TAB in parts:
                    return fail(f'a native table captured at {at}')
                out = bounded(compose(parts, lambda: ('clo', a[1], tuple(parts))))
            elif n in ('CALLF', 'CALL'):
                if n == 'CALLF':
                    target, pre = a[1], []
                else:
                    ck = kind(a[1])
                    if not (isinstance(ck, tuple) and ck[0] == 'clo'):
                        if final:
                            return fail(f'calls {show(ck)} at {at}')
                        target = None
                    else:
                        target, pre = ck[1], list(ck[2])
                g = self.by_index.get(target) if target is not None else None
                if g is None or not g.ok:
                    if final:
                        return fail(f'calls interpreted function {target} at {at}')
                    out = TOP if target is not None else BOT
                else:
                    args = pre + [kind(r) for r in a[2]]
                    if len(args) != g.nparams:
                        return fail(f'arity at {at}')
                    for p, ak in enumerate(args):
                        if ak == TAB:
                            ak = SEQK        # passed borrowed, read-only
                        if final:
                            if ak != g.params[p]:
                                return fail(f'argument {p} of the call at {at} is {show(ak)}, '
                                            f'function {g.index} takes {show(g.params[p])}')
                        elif ak != BOT:
                            bind(g, p, ak)
                    out = g.ret
            elif n == 'RET':
                rk = kind(a[0])
                if rk == TAB:
                    return fail(f'returns a native table at {at}')
                if final:
                    if rk != f.ret:
                        return fail(f'returns {show(rk)} and {show(f.ret)}')
                else:
                    new = bounded(join(f.ret, rk))
                    if new != f.ret:
                        f.ret = new
                        changed = True
            d = writes(n, a) if n != 'NOP' else None
            if d is not None:
                st[d] = (out, False)
                if final:
                    written[d] = join(written.get(d, BOT), out)
            if n == 'JMP':
                succ = [pos[a[0]]]
            elif n in ('JF', 'JT'):
                succ = [pos[a[1]], k + 1]
            elif n in ('RET', 'FAIL'):
                succ = []
            else:
                succ = [k + 1]
            for s in succ:
                if s >= len(ins):
                    continue
                if states[s] is None:
                    states[s] = st
                    work.append(s)
                else:
                    merged = [(join(x[0], y[0]), x[1] or y[1]) for x, y in zip(states[s], st)]
                    if merged != states[s]:
                        states[s] = merged
                        work.append(s)
        if not final:
            return changed
        # one kind per register over the whole function (its C variables)
        regkind = dict(written)
        for st in states:
            if st is None:
                continue
            for r, (kd, _) in enumerate(st):
                if kd != BOT:
                    regkind[r] = join(regkind.get(r, BOT), kd)
        for r, kd in regkind.items():
            if not concrete(kd):
                return fail(f'register {r} holds different kinds')
        f.regkind, f.need_def = regkind, need_def
        return True


# ---------------------------------------------------------------- value ranges
# An interval [lo, hi] for every int64 slot, by abstract interpretation over the translated functions.
# A check is dropped only where the exact result is proven to lie in int64 (or a shift count is proven
# in 0..62): the C operation then computes the exact result, so nothing can differ from the checked
# code. Parameters of functions the engine may enter get the whole int64 range; others get the union of
# what their native callers pass. Widening (a bound that moves goes to the int64 limit) ends the fixpoint.

FULL = (INT64_MIN, INT64_MAX)
BOOL = (0, 1)


def ijoin(a, b):
    if a is None:
        return b
    if b is None:
        return a
    return (min(a[0], b[0]), max(a[1], b[1]))


def iwiden(old, new):
    """Join, but a bound that moves jumps: a lower bound to 1, 0 or the int64 limit (the first of those
    below it), an upper bound to the int64 limit. So every chain of widenings is short."""
    if old is None or new is None:
        return new if old is None else old
    j = ijoin(old, new)
    lo = old[0] if j[0] >= old[0] else max(t for t in (1, 0, INT64_MIN) if t <= j[0])
    return (lo, old[1] if j[1] <= old[1] else INT64_MAX)


def coarse(r):
    """The range an engine entry checks: only the sign part (>= 1, >= 0, or anything), so that the
    interpreter's own calls with other values of the same sign still run natively."""
    if r is None:
        return None
    return (max(t for t in (1, 0, INT64_MIN) if t <= r[0]), INT64_MAX)


def fits(lo, hi):
    return INT64_MIN <= lo and hi <= INT64_MAX


def clip(lo, hi):
    return (max(lo, INT64_MIN), min(hi, INT64_MAX))


def bitspan(hi):
    """Smallest 2^k - 1 >= hi, for hi >= 0."""
    return (1 << max(hi, 0).bit_length()) - 1


def entered_by_engine(f):
    return f.nparams <= MAX_PARAMS and all(p in (I, B) for p in f.params) and f.ret in (I, B)


def slot_ranges(k):
    """The ranges a value of kind k may have, one per slot, knowing nothing else."""
    if k == B:
        return [BOOL]
    if k == RNG:
        return [FULL, (1, INT64_MAX), (0, MAX_SEQ)]
    if k == STK:
        return [FULL, (0, MAX_SEQ), FULL]
    if k == TAB:
        return [FULL, (0, MAX_SEQ)]
    if isinstance(k, tuple) and k[0] == 'rec':
        return [x for _, v in k[1] for x in slot_ranges(v)]
    if isinstance(k, tuple) and k[0] == 'clo':
        return [x for v in k[2] for x in slot_ranges(v)]
    return [FULL]


class Ranges:
    def __init__(self, native, consts):
        self.native, self.consts = native, consts
        self.by_index = {f.index: f for f in native}
        called = {a[1] for f in native for at, e, a in f.ins if e['name'] in ('CALLF', 'CLOS')}
        for f in native:
            # Parameter slot ranges: the union of what native callers pass. A function no native code
            # calls gets the whole range. One that is also entered by the engine checks on entry that
            # its arguments lie in these ranges, and bails otherwise (see gen_wrapper).
            f.pr = [None] * sum(nslots(k) for k in f.params)
            if f.index not in called:
                f.pr = [x for k in f.params for x in slot_ranges(k)]
            f.rr = None                                         # result slot ranges
            f.safe = set()                                      # instruction positions needing no check
            self.masked_shifts(f)

    def run(self):
        for _ in range(200):
            changed = False
            for f in self.native:
                changed |= self.flow(f, final=False)
            if not changed:
                break
        else:                      # no fixpoint: claim nothing
            return
        for f in self.native:
            self.flow(f, final=True)

    def masked_shifts(self, f):
        uses, defs = {}, {}
        for k, (at, e, a) in enumerate(f.ins):
            for reg, _ in reads(e['name'], a):
                uses.setdefault(reg, []).append(k)
            d = writes(e['name'], a)
            if d is not None:
                defs.setdefault(d, []).append(k)
        f.mask_cand = {}
        for k, (at, e, a) in enumerate(f.ins):
            if e['name'] == 'SHL' and len(defs.get(a[0], [])) == 1 and len(uses.get(a[0], [])) == 1:
                u = uses[a[0]][0]
                ue, ua = f.ins[u][1]['name'], f.ins[u][2]
                if ue == 'BAND' and (ua[1] == a[0]) != (ua[2] == a[0]):
                    f.mask_cand[k] = (u, ua[2] if ua[1] == a[0] else ua[1])

    def flow(self, f, final):
        ins, K = f.ins, f.regkind
        pos = {at: k for k, (at, e, a) in enumerate(ins)}
        if any(x is None for x in f.pr):
            return False           # not reached from anything yet
        init, off = {}, 0
        for p in range(f.nparams):
            n = nslots(f.params[p])
            init[p] = list(f.pr[off:off + n])
            off += n
        for r, k in K.items():
            if r >= f.nparams:
                init[r] = [None] * nslots(k)     # unset: reading it bails, so no value to cover
        states = [None] * len(ins)
        facts = [None] * len(ins)  # Boolean register -> the comparison it holds, while its operands hold
        states[0] = init
        facts[0] = {}
        work = [0]
        changed = False
        operand = {}               # final: instruction -> the ranges of its operands

        def grow_params(g, vals):
            nonlocal changed
            new = [iwiden(o, v) for o, v in zip(g.pr, vals)]
            if entered_by_engine(g):
                new = [coarse(x) for x in new]
            if new != g.pr:
                g.pr = new
                changed = True

        while work:
            k = work.pop()
            st = {r: list(v) for r, v in states[k].items()}
            fa = dict(facts[k])
            at, e, a = ins[k]
            n = e['name']
            g1 = lambda r: st[r][0] if r in st and st[r] else FULL     # None: not known yet
            res = None
            if n == 'LINT':
                v = a[1]
                res = [(v, v)] if INT64_MIN <= v <= INT64_MAX else [FULL]
            elif n == 'LBOOL':
                res = [(1, 1) if a[1] else (0, 0)]
            elif n in ('EQ', 'LT', 'LE', 'NOT', 'EVEN'):
                res = [BOOL]
            elif n in ARITH or n in ('NEG', 'ASN', 'ASU8', 'ASI'):
                x = g1(a[1])
                y = g1(a[2]) if n in ARITH else None
                low = None
                if n == 'SUB' and x is not None and y is not None:
                    rel = fa.get('rel', frozenset())
                    if ('LE', a[2], a[1]) in rel or ('LT', a[2], a[1]) in rel:   # y <= x: x - y >= 0
                        low = 1 if ('LT', a[2], a[1]) in rel else 0
                if final:
                    operand[k] = (x, y, low)
                res = [self.arith(f, k, n, x, y)]
                if low is not None and res[0] is not None and res[0][1] >= low:
                    res = [(max(res[0][0], low), res[0][1])]
            elif n == 'MOVE':
                res = list(st.get(a[1], slot_ranges(K[a[0]])))
            elif n == 'REC':
                src = {self.consts[c]: r for c, r in a[1]}
                res = [x for name, _ in K[a[0]][1] for x in st.get(src[name], slot_ranges(K[src[name]]))]
            elif n == 'GET':
                o, fk = field(K[a[1]], self.consts[a[2]])
                res = st[a[1]][o:o + nslots(fk)]
            elif n == 'CLOS':
                res = [x for r in a[2] for x in st[r]]
            elif n in ('CALLF', 'CALL'):
                if n == 'CALLF':
                    g, pre = self.by_index[a[1]], []
                else:
                    g, pre = self.by_index[K[a[1]][1]], list(st[a[1]])
                args = pre + [x for r in a[2] for x in st[r]]
                if not final:
                    grow_params(g, args)
                if g.rr is not None:
                    res = list(g.rr)
                elif final:
                    res = slot_ranges(g.ret)       # never returns: no claims
                else:
                    res = [None] * nslots(g.ret)   # not known yet (optimistic, as the kinds)
            elif n == 'RANGE':
                lo, st_ = g1(a[1]), g1(a[3])
                res = [lo, None if st_ is None else (max(st_[0], 1), max(st_[1], 1)), (0, MAX_SEQ)]
            elif n == 'ISQRT':
                x = g1(a[1])
                res = [None if x is None else (math.isqrt(max(x[0], 0)), math.isqrt(max(x[1], 0)))]
            elif n == 'LEN':
                res = [(0, MAX_SEQ)]
            elif n == 'IDX':
                res = [FULL]
            if n in ('PUSH', 'SETX') or (n == 'SEQ' and K.get(a[0]) == TAB):
                # the values a native table holds: they choose its width (bytes or int64)
                vals = [a[2]] if n == 'PUSH' else [a[3]] if n == 'SETX' else list(a[1])
                for r in vals if final else ():
                    f.tabvals = ijoin(getattr(f, 'tabvals', None), g1(r) or FULL)
                res = [FULL, (0, MAX_SEQ)]
            elif n == 'RET':
                if not final:
                    new = list(st[a[0]]) if f.rr is None else [iwiden(o, v) for o, v in zip(f.rr, st[a[0]])]
                    if new != f.rr:
                        f.rr = new
                        changed = True
            d = writes(n, a) if k not in f.deadclear else None
            if d is not None and d in K:
                want = nslots(K[d])
                st[d] = res if res is not None and len(res) == want else slot_ranges(K[d])
                fa = {b: c for b, c in fa.items() if b == 'rel' or (b != d and d not in c[1:])}
                if 'rel' in fa:
                    fa['rel'] = frozenset(t for t in fa['rel'] if d not in t[1:])
                if n in ('LT', 'LE', 'EQ') and a[1] != d and a[2] != d and K.get(a[1]) in (I, B):
                    fa[d] = (n, a[1], a[2])
                elif n == 'NOT' and a[1] != d:
                    fa[d] = (n, a[1])
            if n == 'JMP':
                succ = [(pos[a[0]], st, fa)]
            elif n in ('JF', 'JT'):
                taken = n == 'JT'
                succ = [(pos[a[1]],) + self.assume(st, fa, a[0], taken),
                        (k + 1,) + self.assume(st, fa, a[0], not taken)]
            elif n in ('RET', 'FAIL'):
                succ = []
            else:
                succ = [(k + 1, st, fa)]
            for s, st2, fa2 in succ:
                if s >= len(ins):
                    continue
                if states[s] is None:
                    states[s], facts[s] = st2, fa2
                    work.append(s)
                else:
                    op = iwiden if s <= k else ijoin       # widen at loop heads only
                    merged = {r: [op(o, v) for o, v in zip(states[s][r], st2[r])] for r in states[s]}
                    mf = {b: c for b, c in facts[s].items() if b != 'rel' and fa2.get(b) == c}
                    if 'rel' in facts[s] and 'rel' in fa2:
                        mf['rel'] = facts[s]['rel'] & fa2['rel']
                    if merged != states[s] or mf != facts[s]:
                        states[s], facts[s] = merged, mf
                        work.append(s)
        if final:
            for k, (x, y, low) in operand.items():
                n = ins[k][1]['name']
                if n == 'SUB' and low is not None and x is not None and y is not None:
                    if fits(max(x[0] - y[1], low), x[1] - y[0]):     # y <= x is known here
                        f.safe.add(k)
                elif self.unchecked(f, k, n, x, y, operand):
                    f.safe.add(k)
        return changed

    def assume(self, st, fa, reg, truth, depth=0):
        """The state on the path where Boolean register reg is truth: narrow the ranges its comparison
        involves. Returns (ranges, facts); never wider than before."""
        st = {r: list(v) for r, v in st.items()}
        if reg in st:
            st[reg] = [(1, 1) if truth else (0, 0)]
        c = fa.get(reg)
        if c is None or depth > 8:
            return st, fa
        def get(r):
            return st[r][0] if r in st and len(st[r]) == 1 else None
        def put(r, lo, hi):
            old = get(r)
            if old is not None:
                st[r] = [(max(old[0], lo), min(old[1], hi))]
        if c[0] == 'NOT':
            return self.assume(st, fa, c[1], not truth, depth + 1)
        x, y = get(c[1]), get(c[2])
        if x is None or y is None:
            return st, fa
        if c[0] == 'LT' or c[0] == 'LE':
            e = 1 if c[0] == 'LT' else 0
            rel = (c[0], c[1], c[2]) if truth else ('LE' if e else 'LT', c[2], c[1])
            fa = dict(fa)
            fa['rel'] = fa.get('rel', frozenset()) | {rel}
            if truth:                                   # x < y (x <= y)
                put(c[1], INT64_MIN, y[1] - e)
                put(c[2], x[0] + e, INT64_MAX)
            else:                                       # x >= y (x > y)
                put(c[1], y[0] + (1 - e), INT64_MAX)
                put(c[2], INT64_MIN, x[1] - (1 - e))
        elif c[0] == 'EQ':
            if truth:
                lo, hi = max(x[0], y[0]), min(x[1], y[1])
                put(c[1], lo, hi)
                put(c[2], lo, hi)
                for a_, b_ in ((c[1], y), (c[2], x)):   # a Boolean compared with a constant
                    if b_[0] == b_[1] and a_ in fa:
                        st, fa = self.assume(st, fa, a_, b_[0] == 1, depth + 1)
            else:
                for a_, b_ in ((c[1], y), (c[2], x)):
                    if b_[0] == b_[1]:
                        v, cur = b_[0], get(a_)
                        if cur is not None and cur[0] == v:
                            put(a_, v + 1, INT64_MAX)
                        elif cur is not None and cur[1] == v:
                            put(a_, INT64_MIN, v - 1)
                        if a_ in fa and v in (0, 1):
                            st, fa = self.assume(st, fa, a_, v == 0, depth + 1)
        return st, fa

    def arith(self, f, k, n, x, y):
        """Range of the C result of instruction k (exact whenever the instruction did not bail)."""
        if x is None or (n in ARITH and y is None):
            return None
        if x[0] > x[1] or (y is not None and y[0] > y[1]):
            return None            # an empty range: this point is never reached
        if n == 'ADD':
            return clip(x[0] + y[0], x[1] + y[1])
        if n == 'SUB':
            return clip(x[0] - y[1], x[1] - y[0])
        if n == 'MUL':
            ps = [x[0] * y[0], x[0] * y[1], x[1] * y[0], x[1] * y[1]]
            return clip(min(ps), max(ps))
        if n == 'NEG':
            return clip(-x[1], -x[0])
        if n in ('ASN', 'ASU8'):
            return (max(x[0], 0), min(x[1], 255 if n == 'ASU8' else INT64_MAX))
        if n == 'ASI':
            return x
        if n == 'MOD':
            return (0, y[1] - 1) if y[0] > 0 else (0, INT64_MAX)
        if n == 'IDIV':
            if y[0] > 0 and x[0] >= 0:
                return (x[0] // y[1], x[1] // y[0])
            return FULL
        if n == 'BAND':
            if x[0] >= 0 and y[0] >= 0:
                return (0, min(x[1], y[1]))
            if x[0] >= 0:
                return (0, x[1])
            if y[0] >= 0:
                return (0, y[1])
            return FULL
        if n in ('BOR', 'BXOR'):
            if x[0] >= 0 and y[0] >= 0:
                return (max(x[0], y[0]) if n == 'BOR' else 0, bitspan(max(x[1], y[1])))
            return FULL
        if n == 'SHL':
            if k in getattr(f, 'mask_cand', {}) and y[0] >= 0:
                return FULL        # only bits below the mask are used (see masked_shifts)
            # otherwise checked: a count < 0 bails, and a nonzero value shifted by 63 or more does not fit
            lo, hi = max(y[0], 0), min(y[1], 62)
            if lo > hi:
                return (0, 0)
            ps = [x[0] << lo, x[0] << hi, x[1] << lo, x[1] << hi]
            return clip(min(ps + [0] if x[0] <= 0 <= x[1] else ps), max(ps))
        if n == 'SHR':
            if y[0] >= 0:
                lo, hi = min(y[1], 63), min(y[0], 63)
                return (min(x[0] >> lo, x[0] >> hi), max(x[1] >> lo, x[1] >> hi))
            return FULL
        return FULL

    def unchecked(self, f, k, n, x, y, operand):
        """True if instruction k can never bail, given its operand ranges."""
        if x is None or (n in ARITH and y is None):
            return False
        if x[0] > x[1] or (y is not None and y[0] > y[1]):
            return False
        if n == 'ADD':
            return fits(x[0] + y[0], x[1] + y[1])
        if n == 'SUB':
            return fits(x[0] - y[1], x[1] - y[0])
        if n == 'MUL':
            ps = [x[0] * y[0], x[0] * y[1], x[1] * y[0], x[1] * y[1]]
            return fits(min(ps), max(ps))
        if n == 'NEG':
            return x[0] > INT64_MIN
        if n == 'ASN':
            return x[0] >= 0
        if n == 'ASU8':
            return x[0] >= 0 and x[1] <= 255
        if n in ('IDIV', 'MOD'):
            return y[0] > 0
        if n == 'SHL':
            if k in getattr(f, 'mask_cand', {}):
                u, other = f.mask_cand[k]
                if u not in operand:
                    return False
                bx, by, _ = operand[u]
                o = bx if f.ins[u][2][1] == other else by
                return y[0] >= 0 and o is not None and o[0] >= 0
            if y[0] >= 0 and y[1] <= 62:
                ps = [x[0] << y[0], x[0] << y[1], x[1] << y[0], x[1] << y[1]]
                return fits(min(ps), max(ps))
            return False
        if n == 'SHR':
            return y[0] >= 0
        return False



# ---------------------------------------------------------------- entry checks
FRAME_BYTES = 256           # stack bound per native frame, on top of 16 bytes per value slot


def call_edges(native):
    """{function: the native functions it calls directly or through a closure of known kind}."""
    by_index = {f.index: f for f in native}
    edges = {}
    for f in native:
        out = set()
        for at, e, a in f.ins:
            if e['name'] == 'CALLF':
                out.add(a[1])
            elif e['name'] == 'CALL':
                out.add(f.regkind[a[1]][1])
        edges[f.index] = {g for g in out if g in by_index}
    return edges


def components(edges):
    """Tarjan's strongly connected components (iterative): {node: the root of its component}."""
    index, low, on, stack, comp, counter = {}, {}, set(), [], {}, [0]
    for root in edges:
        if root in index:
            continue
        work = [(root, iter(sorted(edges[root])))]
        index[root] = low[root] = counter[0]; counter[0] += 1
        stack.append(root); on.add(root)
        while work:
            v, it = work[-1]
            w = next(it, None)
            if w is not None:
                if w not in index:
                    index[w] = low[w] = counter[0]; counter[0] += 1
                    stack.append(w); on.add(w)
                    work.append((w, iter(sorted(edges[w]))))
                elif w in on:
                    low[v] = min(low[v], index[w])
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[v])
            if low[v] == index[v]:
                members = []
                while True:
                    w = stack.pop(); on.discard(w); members.append(w)
                    if w == v:
                        break
                for m in members:
                    comp[m] = v
    return comp


def entry_checks(native):
    """Only functions on a call cycle check depth and stack at entry. A checked entry covers the chain of
    acyclic functions below it (at most chain_depth frames and chain_stack bytes before the next checked
    entry); the engine's entry into an acyclic function checks its own chain. So acyclic helpers, such as
    the lambdas of until and fold, carry no check and inline into their callers."""
    by_index = {f.index: f for f in native}
    edges = call_edges(native)
    comp = components(edges)
    # Checked functions: enough members of each call cycle that every cycle passes through one. Named
    # functions (direct-call targets) are preferred over lambdas, which then inline into their loops.
    direct = {a[1] for f in native for at, e, a in f.ins if e['name'] == 'CALLF'}
    checked = set()

    def cyclic(nodes):
        seen, done = set(), set()
        for r in nodes:
            if r in done:
                continue
            path = [(r, iter(sorted(edges[r] & nodes)))]
            seen.add(r)
            while path:
                v, it = path[-1]
                w = next(it, None)
                if w is None:
                    path.pop(); seen.discard(v); done.add(v)
                elif w in seen:
                    return True
                elif w not in done:
                    seen.add(w)
                    path.append((w, iter(sorted(edges[w] & nodes))))
        return False
    groups = {}
    for i in edges:
        groups.setdefault(comp[i], set()).add(i)
    for members in groups.values():
        free = set(members)
        order = sorted(members, key=lambda i: (i not in direct, i))
        for i in order:
            if not cyclic(free):
                break
            free.discard(i)
            checked.add(i)
    for f in native:
        f.recursive = f.index in checked
        # An unchecked function on a call cycle (the lambda of an until or fold that recurses) is
        # inlined into its callers, so the checked function it calls becomes directly self-recursive
        # in C and the C compiler can inline that recursion a few levels deep, as it does for C.
        grp = groups[comp[f.index]]
        f.inline = not f.recursive and (len(grp) > 1 or f.index in edges[f.index])
    for f in native:
        f.frame = FRAME_BYTES + 16 * (sum(nslots(k) for k in f.regkind.values()) + f.nparams)
    memo = {}

    def chain(i):
        """Frames in the longest chain of unchecked calls starting at unchecked function i."""
        if i not in memo:
            memo[i] = 1 + max((chain(g) for g in edges[i] if not by_index[g].recursive), default=0)
        return memo[i]
    for f in native:
        if f.recursive:
            f.chain_depth = max((chain(g) for g in edges[f.index] if not by_index[g].recursive), default=0)
        else:
            f.chain_depth = chain(f.index)


# ---------------------------------------------------------------- C generation

def c_lit(v):
    return '(-INT64_MAX - 1)' if v == INT64_MIN else f'INT64_C({v})'


def ctype(k):
    n = nslots(k)
    return 'int64_t' if n <= 1 else f'axn_r{n}'


def slots(r, k):
    return [f'r{r}_{j}' for j in range(nslots(k))]


def signature(f):
    params = ['AxNatCtx *c', 'uint32_t depth']
    for p in range(f.nparams):
        params += [f'int64_t {v}' for v in slots(p, f.params[p])]
    return f'{"AXN_INLINE" if f.inline else "static"} {ctype(f.ret)} f{f.index}({", ".join(params)})'


def sum_reducer(g):
    """True if function value g, called as g(captures..., s, x), returns s + t with t independent of s:
    s is read only by one ADD whose result is all g returns, and nothing writes s."""
    caps = g.nparams - 2
    if caps < 0 or g.params[caps] != I or g.params[caps + 1] != I or g.ret != I:
        return False
    sreg = caps
    readers, writers, rets, defs = [], [], [], {}
    for k, (at, e, a) in enumerate(g.ins):
        n = e['name']
        if any(r == sreg for r, _ in reads(n, a)):
            readers.append(k)
        d = writes(n, a)
        if d is not None:
            defs.setdefault(d, []).append(k)
            if d == sreg:
                writers.append(k)
        if n == 'RET':
            rets.append(a[0])
    if writers or len(readers) != 1:
        return False
    at, e, a = g.ins[readers[0]]
    if e['name'] != 'ADD' or (a[1] == sreg) == (a[2] == sreg):
        return False
    d = a[0]
    if len(defs.get(d, [])) != 1 or not rets or any(r != d for r in rets):
        return False
    # d itself is read only by RET
    for k, (at2, e2, a2) in enumerate(g.ins):
        if e2['name'] != 'RET' and any(r == d for r, _ in reads(e2['name'], a2)):
            return False
    return True


def par_sites(f, by_index):
    """Fold loops over a range with a sum reducer: {position of the loop's LT: site}. The shape is the one
    axc emits for fold: LT t i n; JF t END; IDX x xs i; CALL acc clo [acc, x]; ADD i i one; JMP LT."""
    ins, K = f.ins, f.regkind
    defs = {}
    for k, (at, e, a) in enumerate(ins):
        d = writes(e['name'], a)
        if d is not None:
            defs.setdefault(d, []).append(k)
    pos = {at: k for k, (at, e, a) in enumerate(ins)}
    sites = {}
    for k in range(len(ins) - 5):
        names = [ins[k + j][1]['name'] for j in range(6)]
        if names != ['LT', 'JF', 'IDX', 'CALL', 'ADD', 'JMP']:
            continue
        (_, _, lt), (_, _, jf), (_, _, ix), (_, _, cl), (_, _, ad), (_, _, jm) = ins[k:k + 6]
        t, i, n = lt
        x, xs, i2 = ix
        acc, clo, args = cl
        if not (jf[0] == t and i2 == i and args == [acc, x] and ad[0] == i and ad[1] == i
                and pos.get(jm[0]) == k and K.get(xs) == RNG and K.get(acc) == I and K.get(i) == I):
            continue
        ck = K.get(clo)
        if not (isinstance(ck, tuple) and ck[0] == 'clo') or has_stk(ck):
            continue        # (native sequences live in one thread's arena: such a sum stays serial)
        g = by_index.get(ck[1])
        if g is None or not g.ok or not sum_reducer(g):
            continue
        # n is the length of xs, i counts from 0 by the literal 1, xs and the closure are fixed
        ln = defs.get(n, [])
        one = defs.get(ad[2], [])
        idefs = defs.get(i, [])
        if not (len(ln) == 1 and ins[ln[0]][1]['name'] == 'LEN' and ins[ln[0]][2][1] == xs
                and len(one) == 1 and ins[one[0]][1]['name'] == 'LINT' and ins[one[0]][2][1] == 1
                and len(idefs) == 2 and k + 4 in idefs
                and ins[[d for d in idefs if d != k + 4][0]][1]['name'] == 'LINT'
                and ins[[d for d in idefs if d != k + 4][0]][2][1] == 0
                and len(defs.get(xs, [])) == 1 and len(defs.get(clo, [])) == 1
                and len(defs.get(acc, [])) >= 1):
            continue
        end = jf[1]
        sites[k] = dict(g=g, i=i, n=n, x=x, xs=xs, acc=acc, clo=clo, t=t, end=end, id=f'{f.index}_{k}')
    return sites


STEPPING = {'CALL', 'CALLF', 'CLOS', 'REC', 'SEQ', 'CAT', 'RANGE', 'JMP', 'JF', 'JT', 'FAIL', 'RET'}


def until_sites(f, by_index, consts):
    """until loops whose step adds to one field of the state a term that nothing else depends on:
    {position of the loop's cond CALL: site}. The shape is the one axc emits for until:
    CALL cnd cond [st]; JT cnd DONE; EQ e cnt lim; JT e FAIL; CALL st step [st]; ADD cnt cnt one; JMP.
    The step function must be straight-line and return REC(..., acc: ADD(GET(st, acc), t), ...), where
    the other fields do not depend on acc and are computed without calls (the driver), and acc is read
    nowhere else, by the step or by cond. Then the items are the driver's states, and the sum of the
    terms t can be taken in any order (docs/NATIVE.md, "Parallel until")."""
    ins, K = f.ins, f.regkind
    pos = {at: k for k, (at, e, a) in enumerate(ins)}
    defs = {}
    for k, (at, e, a) in enumerate(ins):
        d = writes(e['name'], a)
        if d is not None:
            defs.setdefault(d, []).append(k)
    sites = {}
    for k in range(len(ins) - 6):
        if [ins[k + j][1]['name'] for j in range(7)] != ['CALL', 'JT', 'EQ', 'JT', 'CALL', 'ADD', 'JMP']:
            continue
        (_, _, cl), (_, _, jt), (_, _, eq), (_, _, jt2), (_, _, sc), (_, _, ad), (_, _, jm) = [ins[k + j] for j in range(7)]
        cnd, cclo, cargs = cl
        st = cargs[0] if len(cargs) == 1 else None
        if not (st is not None and jt[0] == cnd and jt2[0] == eq[0] and eq[1] == ad[0] == ad[1]
                and sc[0] == st and sc[2] == [st] and pos.get(jm[0]) == k
                and pos.get(jt2[1]) is not None and ins[pos[jt2[1]]][1]['name'] == 'FAIL'):
            continue
        sk, ck, gk = K.get(st), K.get(cclo), K.get(sc[1])
        if not (isinstance(sk, tuple) and sk[0] == 'rec' and all(v in (I, B) for _, v in sk[1])
                and len(sk[1]) >= 2 and K.get(eq[1]) == I and K.get(eq[2]) == I and K.get(ad[2]) == I
                and isinstance(ck, tuple) and ck[0] == 'clo' and isinstance(gk, tuple) and gk[0] == 'clo'
                and not has_stk(ck) and not has_stk(gk)):
            continue
        gs, gc = by_index.get(gk[1]), by_index.get(ck[1])
        if gs is None or gc is None or not gs.ok or not gc.ok or gs.ret != sk:
            continue
        info = step_shape(gs, consts, sk)
        if info is None:
            continue
        acc_name, acc_slot, drv = info
        # cond reads the state only through GETs of other fields
        cs = gc.nparams - 1
        ok = True
        for at2, e2, a2 in gc.ins:
            for r, _ in reads(e2['name'], a2):
                if r == cs and not (e2['name'] == 'GET' and consts[a2[2]] != acc_name):
                    ok = False
        if not ok:
            continue
        sites[k] = dict(gs=gs, gc=gc, st=st, cnd=cnd, cclo=cclo, sclo=sc[1], cnt=eq[1], lim=eq[2], one=ad[2],
                        done=jt[1], acc_slot=acc_slot, drv=drv, id=f'{f.index}_{k}')
    return sites


def step_shape(g, consts, sk):
    """(acc field name, its slot, the instruction indexes of the driver) if g has the until-sum shape."""
    ins = g.ins
    if not ins or ins[-1][1]['name'] != 'RET' or any(e['name'] in ('JMP', 'JF', 'JT', 'FAIL') for _, e, _ in ins):
        return None
    sreg = g.nparams - 1
    last = {}                       # straight-line: the instruction that last wrote each register
    src_of = []                     # per instruction: the defining instruction of each register it reads
    for k, (at, e, a) in enumerate(ins):
        src_of.append([last.get(r) for r, _ in reads(e['name'], a)])
        d = writes(e['name'], a)
        if d is not None:
            if d == sreg:
                return None
            last[d] = k
    rk = last.get(ins[-1][2][0])
    if rk is None or ins[rk][1]['name'] != 'REC':
        return None
    rec = ins[rk][2][1]             # [(name const, register)]
    readers = {}
    for k, srcs in enumerate(src_of):
        for d in srcs:
            if d is not None:
                readers.setdefault(d, []).append(k)
    for j, (cn, r) in enumerate(rec):
        name = consts[cn]
        if dict(sk[1]).get(name) != I:
            continue
        # acc flows from its GET through a chain of ADDs (s + a + b ...) to this field, and nowhere else
        ak = src_of[rk][[x for x, _ in reads('REC', ins[rk][2])].index(r)]
        gets = [kk for kk, (_, e, a) in enumerate(ins) if e['name'] == 'GET' and a[1] == sreg and consts[a[2]] == name]
        if ak is None or len(gets) != 1:
            continue
        chain, cur, ok = [], gets[0], True
        while cur != ak:
            nxt = readers.get(cur, [])
            if len(nxt) != 1 or ins[nxt[0]][1]['name'] != 'ADD' or src_of[nxt[0]].count(cur) != 1:
                ok = False
                break
            cur = nxt[0]
            chain.append(cur)
        if not ok or not chain or readers.get(ak) != [rk] or [x for x in src_of[rk] if x == ak] != [ak]:
            continue
        # acc is read nowhere else
        if any(e['name'] == 'GET' and a[1] == sreg and consts[a[2]] == name and kk != gets[0]
               for kk, (_, e, a) in enumerate(ins)):
            continue
        if any(r2 == sreg and e['name'] != 'GET' for _, e, a in ins for r2, _ in reads(e['name'], a)):
            continue
        # the driver: everything the other fields need
        drv, todo = set(), [src_of[rk][x] for x, (cn2, r2) in enumerate(rec) if x != j]
        while todo:
            d = todo.pop()
            if d is None or d in drv:
                continue
            drv.add(d)
            todo += src_of[d]
        if gets[0] in drv or any(x in drv for x in chain) or any(ins[d][1]["name"] in STEPPING for d in drv):
            continue
        off = 0
        for n2, v in sk[1]:
            if n2 == name:
                break
            off += 1
        return name, off, drv | {rk, len(ins) - 1}
    return None


def until_block(st, V, call, extra, K, consts):
    """The parallel form of an until-sum site (until_sites), placed at its loop head: a cheap test there,
    and the loop that collects the states and sums the terms in a function of its own (x...), so the
    hot recursive function stays small."""
    gs, sid = st['gs'], st['id']
    W, acc = nslots(K[st['st']]), st['acc_slot']
    sv, caps, ccaps = V(st['st']), V(st['sclo']), V(st['cclo'])
    cnd, cnt, lim, one = V(st['cnd'])[0], V(st['cnt'])[0], V(st['lim'])[0], V(st['one'])[0]
    names = list(dict.fromkeys(caps + ccaps + sv + [cnt, lim, one]))
    if extra is not None:
        extra.append(gen_function(gs, None, consts, only=st['drv'], name=f'd{sid}'))
        cargs = ', '.join([f'k[{j}]' for j in range(len(caps))]
                          + [('0' if j == acc else f's[{j}]') for j in range(W)])
        extra.append(f'static int64_t u{sid}(AxNatCtx *c, uint32_t depth, const int64_t *k, int64_t i) {{\n'
                     f'    const int64_t *s = (const int64_t *)(intptr_t)k[{len(caps)}] + i * {W};\n'
                     f'    AXN_TICK(c); axn_r{W} t = f{gs.index}(c, depth, {cargs}); AXN_CHECK(c);\n'
                     f'    return t.v[{acc}];\n}}')
        drv_args = ', '.join(['c', 'depth'] + caps + sv)
        karr = '(const int64_t[]){' + ', '.join(caps + ['(int64_t)(intptr_t)ub']) + '}'
        store = ' '.join(f'ub[un * {W} + {j}] = {v};' for j, v in enumerate(sv))
        take = ' '.join(f'{v} = t.v[{j}];' for j, v in enumerate(sv) if j != acc)
        ret = ' '.join(f'r.v[{j}] = {v};' for j, v in enumerate(sv))
        extra.append('\n'.join([
            f'/* until adding terms independent of the sum: the states first, then the terms in parallel */',
            f'static AXN_NOINLINE axn_r{W} x{sid}(AxNatCtx *c, uint32_t depth, '
            + ', '.join(f'int64_t {v}' for v in names) + ') {',
            f'    int64_t {cnd} = 0, *ub = NULL, ucap = 0, un = 0;',
            '    axn_no_out = 1;   /* the terms come later: running out here is a plain bail */',
            '    for (;;) {',
            '        ' + call(st['cnd'], st['gc'], ccaps + sv).replace('depth + 1', 'depth'),
            f'        if ({cnd}) break;',
            f'        if ({cnt} == {lim}) axn_bail(c);',
            '        if (un == ucap) {',
            f'            int64_t nc = ucap ? 2 * ucap : 64; int64_t *nb = (int64_t *)axn_alloc(c, (size_t)nc * {W} * sizeof(int64_t));',
            f'            if (un) memcpy(nb, ub, (size_t)un * {W} * sizeof(int64_t));',
            '            ub = nb; ucap = nc;',
            '        }',
            f'        {store} un++;',
            f'        {{ axn_r{W} t = d{sid}({drv_args}); {take} }}',
            f'        {cnt} = axn_add(c, {cnt}, {one});',
            '        if (AXN_UNLIKELY((int64_t)--c->left < 0)) axn_bail(c);',
            '    }',
            '    axn_no_out = 0;',
            f'    if (un) {sv[acc]} = axn_add(c, {sv[acc]}, axn_par_run(c, depth, u{sid}, {karr}, 0, 1, un, 0, 0));',
            f'    axn_r{W} r; {ret} return r;',
            '}']))
    take = ' '.join(f'{v} = t.v[{j}];' for j, v in enumerate(sv))
    return '\n'.join([
        f'    if (ps{sid} == UINT64_MAX) ps{sid} = c->left;',
        f'    else if (AXN_UNLIKELY(ps{sid} - c->left >= axn_warm_g) && axn_par_now()) {{',
        f'        axn_r{W} t = x{sid}(c, depth + 1, {", ".join(names)}); {take} {cnd} = 1;',
        f'        goto L{st["done"]};',
        '    }'])


def by_index_of(g):
    return g


def gen_function(f, by_index, consts, extra=None, only=None, name=None, clone=False):
    """f's C function. only/name: just the instructions in only, as a function called name (the driver
    of a parallel until). clone: the version used near the top of a recursion (f..._s), whose until
    loops may go parallel (see generate)."""
    ins, K = f.ins, f.regkind
    sites = par_sites(f, by_index) if only is None else {}
    usites = until_sites(f, by_index, consts) if only is None and (clone or not getattr(f, 'cloned', False)) else {}
    if clone:
        name = f'f{f.index}_s'
    targets = set()
    for at, e, a in ins:
        if e['name'] == 'JMP':
            targets.add(a[0])
        elif e['name'] in ('JF', 'JT'):
            targets.add(a[1])
    # A literal read only by the append right after it (xs ++ [v]) is never built: the append writes
    # its values directly.
    fills = fill_loops(f, targets) if only is None else {}
    sums = sum_loops(f, by_index, targets) if only is None else {}
    fused = set()
    for k in range(len(ins) - 1):
        (at, e, a), (at2, e2, a2) = ins[k], ins[k + 1]
        if (e['name'] == 'SEQ' and e2['name'] == 'CAT' and a2[2] == a[0] and a2[1] != a[0]
                and at2 not in targets and a[0] not in f.need_def):
            others = [j for j, (_, e3, a3) in enumerate(ins) if j != k + 1
                      and (any(r == a[0] for r, _ in reads(e3['name'], a3)) or (j != k and writes(e3['name'], a3) == a[0]))]
            if not others:
                fused.add(k)
    out = [signature(f) + ' {']
    if name is not None:
        out = [signature(f).replace(f' f{f.index}(', f' {name}(').replace('AXN_INLINE', 'static') + ' {']
    for k in usites:
        out.append(f'    uint64_t ps{usites[k]["id"]} = UINT64_MAX;')
    locs = [v for r in sorted(K) if r >= f.nparams for v in slots(r, K[r])]
    for i in range(0, len(locs), 12):
        out.append('    int64_t ' + ', '.join(f'{v} = 0' for v in locs[i:i + 12]) + ';')
    flagged = sorted(r for r in f.need_def if r >= f.nparams)
    if flagged:
        out.append('    unsigned char ' + ', '.join(f'd{r} = 0' for r in flagged) + ';')
    if f.recursive:
        out.append(f'    AXN_ENTER_CHECKED(c, depth, {f.chain_depth}u);')
    else:
        out.append('    (void)depth;   /* no cycle: depth and stack were checked above; the caller took the step */')

    def V(r):
        return slots(r, K[r])

    tv = getattr(f, 'tabvals', None)
    tw = 8 if tv is None or tv[0] < 0 or tv[1] > 255 else 1 if tv[1] > 1 else 0

    def A(r):
        """A call argument's slots: a table is lent as a borrowed sequence."""
        if K[r] != TAB:
            return V(r)
        x = V(r)
        return [f'axn_tlend(&(AxNatSeq){{0}}, {x[0]}, {x[1]}, {tw})']

    def inplace(k):
        """PUSH/SETX at k may write in place: no other register that may hold a table is live after it."""
        d = ins[k][2][0]
        return not any(r != d and K.get(r) == TAB for r in f.live_out[k])
    scats = {k: sc for k, sc in scatter_loops(f, by_index, targets).items() if inplace(sc['setx'])} if only is None else {}

    def chk(regs):
        return ''.join(f'if (AXN_UNLIKELY(!d{r})) axn_bail(c); ' for r in dict.fromkeys(regs) if r in flagged)

    def setd(r):
        return f' d{r} = 1;' if r in flagged else ''

    def assign(d, vals):
        """d's slots = vals, reading every value before writing any (d may be a source)."""
        dst = V(d)
        assert len(dst) == len(vals), (d, dst, vals)
        if not dst:
            return setd(d).strip()
        if len(dst) == 1:
            return f'{dst[0]} = {vals[0]};' + setd(d)
        tmp = ' '.join(f'int64_t t{j} = {v};' for j, v in enumerate(vals))
        put = ' '.join(f'{x} = t{j};' for j, x in enumerate(dst))
        return f'{{ {tmp} {put} }}' + setd(d)

    def call(d, g, args):
        n = nslots(g.ret)
        target = f'f{g.index}'
        if getattr(g, 'cloned', False) and only is None and (clone or not getattr(f, 'cloned', False)):
            # near the top of the recursion, the version whose until loops may go parallel
            target = f'(depth + 1 <= axn_pdepth_g ? f{g.index}_s : f{g.index})'
        expr = f'{target}(' + ', '.join(['c', 'depth + 1'] + args) + ')'
        if n <= 1:
            return 'AXN_TICK(c); ' + (assign(d, [expr]) if n == 1 else f'(void){expr};' + setd(d))
        return f'AXN_TICK(c); {{ axn_r{n} t = {expr}; ' + ' '.join(f'{x} = t.v[{j}];' for j, x in enumerate(V(d))) + ' }' + setd(d)

    binop = {'ADD': 'axn_add(c, {}, {})', 'SUB': 'axn_sub(c, {}, {})', 'MUL': 'axn_mul(c, {}, {})',
             'IDIV': 'axn_idiv(c, {}, {})', 'MOD': 'axn_mod(c, {}, {})', 'BAND': '({} & {})',
             'BOR': '({} | {})', 'BXOR': '({} ^ {})', 'SHL': 'axn_shl(c, {}, {})', 'SHR': 'axn_shr(c, {}, {})',
             'EQ': '({} == {})', 'LT': '({} < {})', 'LE': '({} <= {})'}
    unop = {'NEG': 'axn_neg(c, {})', 'NOT': '(!{})', 'EVEN': '(!({} & 1))', 'ASN': 'axn_asn(c, {})',
            'ASU8': 'axn_asu8(c, {})', 'ASI': '{}'}
    safe = {'ADD': '({} + {})', 'SUB': '({} - {})', 'MUL': '({} * {})', 'IDIV': 'axn_idivp({}, {})',
            'MOD': 'axn_modp({}, {})', 'SHL': 'axn_shlu({}, {})', 'SHR': 'axn_shru({}, {})',
            'NEG': '(-{})', 'ASN': '{}', 'ASU8': '{}'}
    for k, (at, e, a) in enumerate(ins):
        n = e['name']
        if at in targets:
            out.append(f'L{at}:;')
        if only is not None and k not in only:
            continue
        if k in getattr(f, 'deadclear', ()):
            continue            # a cleared reference: no value, no code
        if k in fills:
            t, i, nn, sq, x, v, cv, acc, one, kp = fills[k]
            iv, nv, ov = V(i)[0], V(nn)[0], V(one)[0]
            sv, dv = V(sq), V(acc)
            out.append(f'    if ({iv} >= 0 && {iv} < {nv} && {nv} == {sv[2]} && {ov} == 1 && (int64_t)@LEFT@ >= {nv} - {iv}) {{'
                       '   /* a constant comprehension: all its items at once, its steps up front */')
            out.append(f'        axn_tfill(c, {dv[0]}, {dv[1]}, {c_lit(cv)}, {nv} - {iv}, {tw}, {int(inplace(kp))}, &{dv[0]}, &{dv[1]});')
            out.append(f'        @LEFT@ -= {nv} - {iv}; {V(x)[0]} = (int64_t)((uint64_t){sv[0]} + (uint64_t)({nv} - 1) * (uint64_t){sv[1]}); '
                       f'{V(v)[0]} = {c_lit(cv)}; {iv} = {nv};' + ''.join(setd(r) for r in (x, v, acc, i)))
            out.append('    }')
        if k in sums:
            t, i, nn, sq, x, acc, one = sums[k]
            iv, nv, ov, sv, av = V(i)[0], V(nn)[0], V(one)[0], V(sq)[0], V(acc)[0]
            out.append(f'    if ({iv} >= 0 && {iv} < {nv} && (uint64_t){nv} == ((const AxNatSeq *)(intptr_t){sv})->n && {ov} == 1'
                       f' && (int64_t)@LEFT@ / 2 >= {nv} - {iv}) {{   /* a sum: all its items at once, its steps up front */')
            out.append(f'        {av} = axn_ssum(c, (const AxNatSeq *)(intptr_t){sv}, {iv}, {nv}, {av});')
            out.append(f'        @LEFT@ -= 2 * ({nv} - {iv}); {V(x)[0]} = axn_sidx(c, (const AxNatSeq *)(intptr_t){sv}, {nv} - 1); '
                       f'{iv} = {nv};' + ''.join(setd(r) for r in (x, acc, i)))
            out.append('    }')
        if k in scats:
            sc = scats[k]
            iv, nv, ov, jv, oldv, vv = (V(sc[r])[0] for r in ('i', 'n', 'one', 'j', 'old', 'v'))
            rv, dv = V(sc['rg']), V(sc['tab'])
            gargs = ', '.join(['c', 'depth + 1'] + V(sc['clo']) + ['o'] + [V(r)[0] for r in sc['args'][1:]])
            lo = f'(int64_t)((uint64_t){rv[0]} + (uint64_t){iv} * (uint64_t){rv[1]})'
            hi = f'(int64_t)((uint64_t){rv[0]} + (uint64_t)({nv} - 1) * (uint64_t){rv[1]})'
            out.append(f'    if ({iv} >= 0 && {iv} < {nv} && {nv} == {rv[2]} && {ov} == 1 && (int64_t)@LEFT@ / 2 >= {nv} - {iv}'
                       f' && (uint64_t){lo} < (uint64_t){dv[1]} && (uint64_t){hi} < (uint64_t){dv[1]}) {{'
                       '   /* a scatter over a range: both ends checked, so every index is */')
            out.append(f'        unsigned char *d = AXN_TDATA({dv[0]}); int64_t x = {lo}, o = 0, v = 0;')
            out.append(f'        for (int64_t q = {iv}; q < {nv}; q++, x += {rv[1]}) {{ o = axn_tget(d, x, {tw}); '
                       f'v = f{sc["g"].index}({gargs}); axn_tput(c, d, x, v, {tw}); }}')
            out.append(f'        @LEFT@ -= 2 * ({nv} - {iv}); {jv} = x - {rv[1]}; {oldv} = o; {vv} = v; {iv} = {nv};'
                       + ''.join(setd(sc[r]) for r in ('j', 'old', 'v', 'i')))
            out.append('    }')
        if k in usites:
            out.append(until_block(usites[k], V, call, extra, K, consts))
        if k in sites:
            st = sites[k]
            g = st['g']
            rs = V(st['xs'])
            caps = V(st['clo'])
            if extra is not None:
                ncap = g.nparams - 2
                cargs = ', '.join([f'k[{j}]' for j in range(len(caps))] + ['0', 'x'])
                extra.append(f'static int64_t p{st["id"]}(AxNatCtx *c, uint32_t depth, const int64_t *k, int64_t x) '
                             f'{{ (void)k; AXN_TICK(c); int64_t r = f{g.index}(c, depth, {cargs}); AXN_CHECK(c); return r; }}')
            karr = f'(const int64_t[]){{{", ".join(caps)}}}' if caps else 'NULL'
            iv, nv, xv, av = V(st['i'])[0], V(st['n'])[0], V(st['x'])[0], V(st['acc'])[0]
            out.append(f'    if ({iv} == 0 && {nv} >= 2) {{   /* a sum over a range: may run in parallel */')
            out.append(f'        {av} = axn_add(c, {av}, axn_par_sum(c, depth + 1, p{st["id"]}, {karr}, {rs[0]}, {rs[1]}, {rs[2]}));')
            out.append(f'        {xv} = (int64_t)((uint64_t){rs[0]} + (uint64_t)({nv} - 1) * (uint64_t){rs[1]}); {iv} = {nv}; {V(st["t"])[0]} = 0;')
            out.append(f'        goto L{st["end"]};')
            out.append('    }')
        pre = chk([reg for reg, _ in reads(n, a)])
        if n == 'LINT' and not INT64_MIN <= a[1] <= INT64_MAX:
            line = 'axn_bail(c);   /* a literal beyond int64: the interpreter takes it from here */'
        elif n == 'LINT':
            line = assign(a[0], [c_lit(a[1])])
        elif n == 'LBOOL':
            line = assign(a[0], ['1' if a[1] else '0'])
        elif n == 'BITLEN':
            line = assign(a[0], [f'axn_bitlen(c, {V(a[1])[0]})'])
        elif n == 'ISQRT':
            line = assign(a[0], [f'axn_isqrt(c, {V(a[1])[0]})'])
        elif n == 'POWMOD':
            line = assign(a[0], [f'axn_powmod(c, {V(a[1])[0]}, {V(a[2])[0]}, {V(a[3])[0]})'])
        elif n in binop:
            form = binop[n]
            if k in f.safe:
                form = 'axn_shlm({}, {})' if n == 'SHL' and k in f.mask_cand else safe[n]
            line = assign(a[0], [form.format(V(a[1])[0], V(a[2])[0])])
        elif n in unop:
            form = safe[n] if k in f.safe else unop[n]
            line = assign(a[0], [form.format(V(a[1])[0])])
        elif n == 'MOVE':
            if a[1] in flagged and a[0] in flagged:
                pre = ''   # an unset value may be copied; its flag travels with it
                line = assign(a[0], V(a[1])) + f' d{a[0]} = d{a[1]};'
            else:
                line = assign(a[0], V(a[1]))
        elif n == 'REC':
            src = {consts[c]: r for c, r in a[1]}
            line = assign(a[0], [v for name, _ in K[a[0]][1] for v in V(src[name])])
        elif n == 'GET':
            off, fk = field(K[a[1]], consts[a[2]])
            line = assign(a[0], V(a[1])[off:off + nslots(fk)])
        elif n == 'CLOS':
            line = assign(a[0], [v for r in a[2] for v in V(r)])
        elif n == 'CALLF':
            line = call(a[0], by_index[a[1]], [v for r in a[2] for v in A(r)])
        elif n == 'CALL':
            line = call(a[0], by_index[K[a[1]][1]], V(a[1]) + [v for r in a[2] for v in A(r)])
        elif n == 'SEQ' and K[a[0]] == TAB:
            d = V(a[0])
            vals = ', '.join(V(r)[0] for r in a[1])
            arr = f'(const int64_t[]){{{vals}}}' if a[1] else 'NULL'
            line = f'axn_tlit(c, {len(a[1])}, {arr}, {tw}, &{d[0]}, &{d[1]});' + setd(a[0])
        elif n == 'SEQ' and K[a[0]] == RNG:
            line = assign(a[0], ['0', '1', '0'])     # [] where ranges flow: the empty range
        elif n == 'PUSH':
            d, x = V(a[0]), V(a[1])
            line = (f'axn_tpush(c, {x[0]}, {x[1]}, {V(a[2])[0]}, {tw}, {int(inplace(k))}, &{d[0]}, &{d[1]});'
                    + setd(a[0]))
        elif n == 'SETX':
            d, x = V(a[0]), V(a[1])
            line = (f'axn_tset(c, {x[0]}, {x[1]}, {V(a[2])[0]}, {V(a[3])[0]}, {tw}, {int(inplace(k))}, '
                    f'&{d[0]}, &{d[1]});' + setd(a[0]))
        elif n == 'LEN' and K[a[1]] == TAB:
            line = assign(a[0], [V(a[1])[1]])
        elif n == 'IDX' and K[a[1]] == TAB:
            x = V(a[1])
            line = assign(a[0], [f'axn_tidx(c, {x[0]}, {x[1]}, {V(a[2])[0]}, {tw})'])
        elif n == 'RANGE':
            d = V(a[0])
            line = (f'axn_range(c, {V(a[1])[0]}, {V(a[2])[0]}, {V(a[3])[0]}, &{d[0]}, &{d[1]}, &{d[2]});'
                    + setd(a[0]))
        elif n == 'SEQ' and k in fused:
            continue            # [v...] only appended (xs ++ [v...], the next instruction): no region
        elif n == 'SEQ':
            d = V(a[0])
            vals = ', '.join(V(r)[0] for r in a[1])
            arr = f'(const int64_t[]){{{vals}}}' if a[1] else 'NULL'
            line = f'axn_slit(c, {len(a[1])}, {arr}, &{d[0]}, &{d[1]}, &{d[2]});' + setd(a[0])
        elif n == 'CAT':
            d, x = V(a[0]), V(a[1])
            if k - 1 in fused:
                elems = ins[k - 1][2][1]
                vals = ', '.join(V(r)[0] for r in elems)
                arr = f'(const int64_t[]){{{vals}}}' if elems else 'NULL'
                line = (f'axn_spush(c, {x[0]}, {x[1]}, {x[2]}, {len(elems)}, {arr}, &{d[0]}, &{d[1]}, &{d[2]});'
                        + setd(a[0]))
            else:
                y = V(a[2])
                line = (f'axn_scat(c, {x[0]}, {x[1]}, {x[2]}, {y[0]}, {y[1]}, {y[2]}, &{d[0]}, &{d[1]}, &{d[2]});'
                        + setd(a[0]))
        elif n == 'LEN' and K[a[1]] == STK:
            s_ = V(a[1])
            line = assign(a[0], [f'axn_stlen(c, {s_[0]}, {s_[1]}, {s_[2]})'])
        elif n == 'IDX' and K[a[1]] == STK:
            s_ = V(a[1])
            line = assign(a[0], [f'axn_stidx(c, {s_[0]}, {s_[1]}, {s_[2]}, {V(a[2])[0]})'])
        elif n == 'LEN' and K[a[1]] == SEQK:
            line = assign(a[0], [f'(int64_t)((const AxNatSeq *)(intptr_t){V(a[1])[0]})->n'])
        elif n == 'LEN':
            line = assign(a[0], [V(a[1])[2]])
        elif n == 'IDX' and K[a[1]] == SEQK:
            line = assign(a[0], [f'axn_sidx(c, (const AxNatSeq *)(intptr_t){V(a[1])[0]}, {V(a[2])[0]})'])
        elif n == 'IDX':
            s = V(a[1])
            line = assign(a[0], [f'axn_idx(c, {s[0]}, {s[1]}, {s[2]}, {V(a[2])[0]})'])
        elif n in ('JMP', 'JF', 'JT'):
            tgt = a[0] if n == 'JMP' else a[1]
            back = 'AXN_STEP(c); ' if tgt < at else ''
            go = f'{{ {back}goto L{tgt}; }}'
            line = go if n == 'JMP' else f'if ({"!" if n == "JF" else ""}{V(a[0])[0]}) {go}'
        elif n == 'RET':
            vals, ty = V(a[0]), ctype(f.ret)
            if len(vals) == 0:
                line = 'return 0;'
            elif len(vals) == 1:
                line = f'return {vals[0]};'
            else:
                line = f'{{ {ty} t; ' + ' '.join(f't.v[{j}] = {v};' for j, v in enumerate(vals)) + ' return t; }'
        elif n == 'FAIL':
            line = 'axn_bail(c);'
        else:
            raise AssertionError(n)
        out.append(f'    {pre}{line}')
    out.append('}')
    if only is None and not sites and not usites and any('AXN_STEP(c)' in x for x in out):
        out = local_budget(out)
    return '\n'.join(out).replace('@LEFT@', '(c)->left')


CALL_RE = re.compile(r'\bf\d+(?:_s)?\(c, ')


def fill_loops(f, targets):
    """Comprehensions of a constant over a range: the loop
         top: LT t i n; JF t end; IDX x s i; LINT v c; PUSH acc acc v; ADD i i one; JMP top
    appends n - i copies of c. Keyed by the LT's index: (t, i, n, s, x, v, c, acc, one, push index)."""
    ins, K = f.ins, f.regkind
    found = {}
    for k in range(len(ins) - 6):
        w = [(e['name'], a) for _, e, a in ins[k:k + 7]]
        names = [x[0] for x in w]
        if names != ['LT', 'JF', 'IDX', 'LINT', 'PUSH', 'ADD', 'JMP']:
            continue
        (_, (t, i, n)), (_, (t2, end)), (_, (x, sq, i2)), (_, (v, c)), (_, (acc, acc2, v2)), \
            (_, (i3, i4, one)), (_, (top,)) = w
        at0 = ins[k][0]
        if not (t2 == t and i2 == i and acc2 == acc and v2 == v and i3 == i and i4 == i and top == at0
                and at0 in targets and K.get(sq) == RNG and K.get(acc) == TAB
                and all(K.get(r) in (I, B) for r in (t, i, n, x, v, one))
                and len({t, i, n, x, v, acc, one, sq}) == 8 and 0 <= c <= INT64_MAX
                and not any(ins[j][0] in targets for j in range(k + 1, k + 7))):
            continue
        found[k] = (t, i, n, sq, x, v, c, acc, one, k + 4)
    return found


def sum_loops(f, by_index, targets):
    """Sums over a borrowed sequence: the loop
         top: LT t i n; JF t end; IDX x s i; CALL acc g [acc, x]; ADD i i one; JMP top
    where g is a closure with no captures whose body is ADD of its two parameters. Keyed by the LT's
    index: (t, i, n, s, x, acc, one)."""
    ins, K = f.ins, f.regkind
    found = {}
    for k in range(len(ins) - 5):
        w = [(e['name'], a) for _, e, a in ins[k:k + 6]]
        if [x[0] for x in w] != ['LT', 'JF', 'IDX', 'CALL', 'ADD', 'JMP']:
            continue
        (_, (t, i, n)), (_, (t2, end)), (_, (x, sq, i2)), (_, (acc, clo, args)), \
            (_, (i3, i4, one)), (_, (top,)) = w
        at0 = ins[k][0]
        kc = K.get(clo)
        if not (isinstance(kc, tuple) and len(kc) >= 2 and kc[1] in by_index):
            continue
        g = by_index[kc[1]]
        body = [(e['name'], a) for _, e, a in g.ins]
        adds = g.nparams == 2 and len(body) == 2 and body[0][0] == 'ADD' and sorted(body[0][1][1:]) == [0, 1] \
            and body[1] == ('RET', [body[0][1][0]])
        if not (adds and t2 == t and i2 == i and args == [acc, x] and i3 == i and i4 == i and top == at0
                and at0 in targets and K.get(sq) == SEQK and not slots(clo, kc)
                and all(K.get(r) in (I, B) for r in (t, i, n, x, one)) and K.get(acc) == I
                and len({t, i, n, x, acc, one, sq, clo}) == 8
                and not any(ins[j][0] in targets for j in range(k + 1, k + 6))):
            continue
        found[k] = (t, i, n, sq, x, acc, one)
    return found


def scatter_loops(f, by_index, targets):
    """A scatter's writes over a range: the loop
         top: LT t i n; JF t end; IDX j r i; IDX old tab j; CALL v g [old, p...]; SETX tab tab j v;
              ADD i i one; JMP top
    with r a range, tab a table and g a function that takes no steps of its own (no loop, no call).
    A range runs one way, so checking its two ends proves every index; the loop then reads, calls
    and writes with no check per item. Keyed by the LT's index."""
    ins, K = f.ins, f.regkind
    found = {}
    for k in range(len(ins) - 7):
        w = [(e['name'], a) for _, e, a in ins[k:k + 8]]
        if [x[0] for x in w] != ['LT', 'JF', 'IDX', 'IDX', 'CALL', 'SETX', 'ADD', 'JMP']:
            continue
        (_, (t, i, n)), (_, (t2, end)), (_, (j, rg, i2)), (_, (old, tab, j2)), (_, (v, clo, args)), \
            (_, (tab2, tab3, j3, v2)), (_, (i3, i4, one)), (_, (top,)) = w
        at0 = ins[k][0]
        kc = K.get(clo)
        if not (isinstance(kc, tuple) and len(kc) >= 2 and kc[1] in by_index):
            continue
        g = by_index[kc[1]]
        quiet = all(e['name'] not in ('CALL', 'CALLF') and not (e['name'] == 'JMP' and a[0] <= at)
                    and not (e['name'] in ('JF', 'JT') and a[1] <= at) for at, e, a in g.ins)
        written = {t, i, j, old, v, tab}
        if not (quiet and g.ok and g.ret in (I, B) and t2 == t and i2 == i and j2 == j and tab2 == tab and tab3 == tab
                and j3 == j and v2 == v and i3 == i and i4 == i and top == at0 and at0 in targets
                and K.get(rg) == RNG and K.get(tab) == TAB
                and all(K.get(r) in (I, B) for r in (t, i, n, j, old, v, one))
                and len({t, i, n, j, old, v, one, rg, tab, clo}) == 10
                and args and args[0] == old and all(r not in written and K.get(r) in (I, B) for r in args[1:])
                and not any(ins[q][0] in targets for q in range(k + 1, k + 8))):
            continue
        found[k] = dict(t=t, i=i, n=n, j=j, rg=rg, old=old, tab=tab, v=v, clo=clo, g=g, args=args, one=one, setx=k + 5)
    return found


def local_budget(out):
    """Keep a looping function's step budget in a local (lft) instead of c->left. A table write is a
    byte store, which C lets alias anything, so with the budget in memory every iteration would store
    it, then load it back after the write: a chain of memory round trips the loop waits on. The local
    is written back before each call (the callee counts on from it), before a return, and before a
    steps-out; a bail needs nothing, as the engine reruns the call from its own count."""
    body = out[1:-1]
    k = next(i for i, x in enumerate(body) if not x.startswith(('    int64_t ', '    unsigned char ', '    uint64_t ')))
    res = [out[0]] + body[:k] + ['    int64_t lft = (int64_t)c->left;']
    for x in body[k:]:
        x = x.replace('AXN_STEP(c)', 'AXN_LSTEP(c, lft)').replace('@LEFT@', 'lft')
        if CALL_RE.search(x) and 'AXN_TICK(c); ' in x:
            x = x.replace('AXN_TICK(c); ', 'lft--; c->left = (uint64_t)lft; ', 1) + ' lft = (int64_t)c->left;'
        x = x.replace('AXN_TICK(c)', 'lft--')
        x = x.replace('return ', 'c->left = (uint64_t)lft; return ')
        res.append(x)
    return res + [out[-1]]


def generate(data):
    funcs, consts, annex = decode(data)
    native = Analysis(funcs, consts).run()
    Ranges(native, consts).run()
    entry_checks(native)
    by_index = {f.index: f for f in funcs}
    names = annex.get('names') or []
    parts = [PRELUDE]
    for width in sorted({nslots(f.ret) for f in native if nslots(f.ret) > 1}):
        parts.append(f'typedef struct {{ int64_t v[{width}]; }} axn_r{width};')
    maxframe = max([f.frame for f in native], default=FRAME_BYTES)
    parts[0] = parts[0].replace('#include "axiom_native.h"\n', f'#include "axiom_native.h"\n#define AXN_MAX_FRAME {maxframe}u\n', 1)
    # Recursions with until loops that may go parallel get a second version of each function on the
    # cycle (f..._s), with the parallel test at those loops. Calls within depth AXN_PAR_LEVELS of the
    # engine's entry go to it; deeper calls go to the plain version, which has no test, so the bulk of
    # a recursion runs exactly the code it ran before.
    edges = call_edges(native)
    comp = components(edges)
    groups = {}
    for i in edges:
        groups.setdefault(comp[i], set()).add(i)
    for f in native:
        f.cloned = False
    for members in groups.values():
        cyc = len(members) > 1 or any(i in edges[i] for i in members)
        if cyc and any(until_sites(by_index[i], by_index, consts) for i in members):
            for i in members:
                by_index[i].cloned = True
    for f in native:
        parts.append(signature(f) + ';')
        if f.cloned:
            parts.append(signature(f).replace(f' f{f.index}(', f' f{f.index}_s(').replace('AXN_INLINE', 'static') + ';')
    kind = {I: 'i', B: 'b', SEQK: 's', RNG: 'r'}
    stk = any(has_stk(k) or k == TAB for f in native for k in f.regkind.values())
    rows = []
    extra = []
    bodies = {f.index: gen_function(f, by_index, consts, extra) for f in native}
    for f in native:
        if f.cloned:
            bodies[f.index] += '\n' + gen_function(f, by_index, consts, extra, clone=True)
    parts += extra          # item functions of parallel sums (declared before the bodies use them)
    for f in native:
        if f.index < len(names):
            parts.append(f'/* {names[f.index]} */')
        parts.append(bodies[f.index])
        if f.nparams <= MAX_PARAMS and all(p in (I, B, SEQK) for p in f.params) and f.ret in (I, B, RNG):
            # A parameter the body never reads may be any value at entry ('x'): the engine passes 0.
            pk = ''.join('x' if p in f.unused and k == I else kind[k] for p, k in enumerate(f.params))
            args = ', '.join(['c', 'c->depth + 1'] + [f'a[{p}]' for p in range(f.nparams)])
            fname = f'f{f.index}_s' if f.cloned else f'f{f.index}'
            guard0 = 'axn_room(c); axn_no_out = 0; axn_par_init(c); ' + ('axn_sreset(); ' if stk else '')
            if not f.recursive:     # an acyclic function: its whole chain below is checked here
                guard0 += f'if (c->depth + {f.chain_depth}u > c->max_depth) axn_bail(c); '
            guard = guard0 + ''.join(f'if (a[{p}] < {c_lit(r[0])} || a[{p}] > {c_lit(r[1])}) axn_bail(c); '
                            for p, r in enumerate(f.pr)
                            if f.params[p] == I and p not in f.unused and r is not None and r != FULL)
            # the budget beyond AXN_LEFT_MAX is set aside for the call, so c->left cannot wrap
            spare = ('uint64_t spare = c->left > AXN_LEFT_MAX ? c->left - AXN_LEFT_MAX : 0; '
                     'c->left -= spare; AXN_TICK(c); ')
            if f.ret == RNG:
                body = (spare + f'axn_r3 t = {fname}({args}); AXN_CHECK(c); c->left += spare; '
                        f'c->out[0] = t.v[0]; c->out[1] = t.v[1]; c->out[2] = t.v[2]; return 0;')
            else:
                body = spare + f'int64_t r = {fname}({args}); AXN_CHECK(c); c->left += spare; return r;'
            parts.append(f'static int64_t w{f.index}(AxNatCtx *c, const int64_t *a) {{ (void)a; {guard}{body} }}')
            rows.append(f'    {{{f.index}u, {f.nparams}u, "{pk}", '
                        f"'{kind[f.ret]}', {AXN_ALLOCATES if f.allocates else 0}u, w{f.index}}},")
    parts.append('static const AxNatFn fns[] = {\n' + ('\n'.join(rows) if rows else '    {0u, 0u, "", 0, 0u, 0},')
                 + '\n};')
    lines = [','.join(str(b) for b in data[i:i + 32]) + ',' for i in range(0, len(data), 32)]
    parts.append('static const unsigned char program[] = {\n' + '\n'.join(lines) + '\n};')
    parts.append(f'AXN_EXPORT const AxNatModule *axiom_native_module(void) {{\n'
                 f'    static const AxNatModule m = {{AXN_ABI, sizeof program, program, {len(rows)}u, fns}};\n'
                 f'    return &m;\n}}\n')
    return '\n'.join(parts), funcs, native, names


def main(argv):
    args = list(argv[1:])

    def opt(name):
        if name in args:
            i = args.index(name)
            v = args[i + 1]
            del args[i:i + 2]
            return v
        return None
    out, csrc, cc = opt('-o'), opt('--c'), opt('--cc') or os.environ.get('CC', 'cc')
    report = '--report' in args
    args = [a for a in args if a != '--report']
    if len(args) != 1 or not (out or csrc):
        print(__doc__, file=sys.stderr)
        return 2
    data = Path(args[0]).read_bytes()
    try:
        text, funcs, native, names = generate(data)
    except flow.FormatError as e:
        print(f'{args[0]}: {e}', file=sys.stderr)
        return 1
    if report:
        for f in funcs:
            nm = names[f.index] if f.index < len(names) else f'function {f.index}'
            if f.ok:
                sig = ', '.join(show(p) for p in f.params) + ' -> ' + show(f.ret)
                print(f'  native  {f.index} {nm} ({sig})' + ('  allocates' if f.allocates else ''))
            else:
                print(f'  interp  {f.index} {nm}  ({f.why})')
        print(f'  {len(native)} of {len(funcs)} functions native')
    if csrc:
        Path(csrc).write_text(text, encoding='utf-8')
    if out:
        with tempfile.TemporaryDirectory(prefix='axnative-') as tmp:
            src = Path(csrc) if csrc else Path(tmp) / 'native.c'
            if not csrc:
                src.write_text(text, encoding='utf-8')
            cmd = [cc, '-std=c11', '-O3', '-shared', '-fPIC', '-fvisibility=hidden', '-pthread',
                   '-I', str(ROOT / 'axiom_adapter'), str(src), '-o', out]
            cmd += os.environ.get('AXNATIVE_CFLAGS', '').split()   # e.g. -fsanitize=undefined for testing
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0:
                print(r.stderr, file=sys.stderr)
                return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
