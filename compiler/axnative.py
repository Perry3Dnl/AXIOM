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

ARITH = {'ADD', 'SUB', 'MUL', 'IDIV', 'MOD', 'BAND', 'BOR', 'BXOR', 'SHL', 'SHR'}
SUPPORTED = ARITH | {'LINT', 'LBOOL', 'MOVE', 'NEG', 'EQ', 'LT', 'LE', 'NOT', 'JMP', 'JF', 'JT',
                     'CALLF', 'RET', 'FAIL', 'ASN', 'ASU8', 'ASI', 'EVEN', 'POWMOD', 'BITLEN',
                     'REC', 'GET', 'CLOS', 'CALL', 'RANGE', 'LEN', 'IDX'}
ALLOCATING = {'REC', 'CLOS', 'RANGE'}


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
    if k[0] == 'rec':
        return sum(nslots(v) for _, v in k[1])
    if k[0] == 'clo':
        return sum(nslots(v) for v in k[2])
    raise AssertionError(k)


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
    if name in ('NEG', 'EVEN', 'ASN', 'ASU8', 'ASI', 'BITLEN'):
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
#define AXN_ADD(a, b, r) __builtin_add_overflow(a, b, r)
#define AXN_SUB(a, b, r) __builtin_sub_overflow(a, b, r)
#define AXN_MUL(a, b, r) __builtin_mul_overflow(a, b, r)
#define AXN_FRAME() ((uintptr_t)__builtin_frame_address(0))
#define AXN_EXPORT __attribute__((visibility("default")))
#else
#define AXN_UNLIKELY(x) (x)
#define AXN_NORETURN __declspec(noreturn)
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

/* Function entry, as exec(): stack, depth, then one step. */
#define AXN_ENTER(c, depth) do { \
    if (AXN_UNLIKELY(AXN_FRAME() < (c)->stack_limit || (depth) > (c)->max_depth || (c)->left-- == 0)) axn_bail(c); \
} while (0)
/* A backward jump is a step. */
#define AXN_STEP(c) do { if (AXN_UNLIKELY((c)->left-- == 0)) axn_bail(c); } while (0)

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
    if (r < 0) r += b > 0 ? b : -b;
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
            for at, e, a in f.ins:
                for reg, want in reads(e['name'], a):
                    if reg in origin:
                        used.update(origin[reg])
                    if want is not None and reg in origin:
                        for p in origin[reg]:
                            f.hint[p] = join(f.hint[p], want)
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
            if n in ('LINT', 'LEN', 'IDX') or n in ARITH or n in ('NEG', 'ASN', 'ASU8', 'ASI', 'POWMOD', 'BITLEN'):
                out = I
                if final and n == 'LEN' and kind(a[1]) not in (RNG, SEQK):
                    return fail(f'len of {show(kind(a[1]))} at {at}')
                if final and n == 'IDX' and kind(a[1]) not in (RNG, SEQK):
                    return fail(f'indexing {show(kind(a[1]))} at {at}')
            elif n in ('LBOOL', 'EQ', 'LT', 'LE', 'NOT', 'EVEN'):
                out = B
                if final and n == 'EQ' and not (kind(a[1]) == kind(a[2]) and kind(a[1]) in (I, B)):
                    return fail(f'== on {show(kind(a[1]))} and {show(kind(a[2]))} at {at}')
            elif n == 'MOVE':
                out = kind(a[1])
            elif n == 'RANGE':
                out = RNG
            elif n == 'REC':
                parts = [kind(r) for _, r in a[1]]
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
                        if final:
                            if ak != g.params[p]:
                                return fail(f'argument {p} of the call at {at} is {show(ak)}, '
                                            f'function {g.index} takes {show(g.params[p])}')
                        elif ak != BOT:
                            bind(g, p, ak)
                    out = g.ret
            elif n == 'RET':
                rk = kind(a[0])
                if final:
                    if rk != f.ret:
                        return fail(f'returns {show(rk)} and {show(f.ret)}')
                else:
                    new = bounded(join(f.ret, rk))
                    if new != f.ret:
                        f.ret = new
                        changed = True
            d = writes(n, a)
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
    return f'static {ctype(f.ret)} f{f.index}({", ".join(params)})'


def gen_function(f, by_index, consts):
    ins, K = f.ins, f.regkind
    targets = set()
    for at, e, a in ins:
        if e['name'] == 'JMP':
            targets.add(a[0])
        elif e['name'] in ('JF', 'JT'):
            targets.add(a[1])
    out = [signature(f) + ' {']
    locs = [v for r in sorted(K) if r >= f.nparams for v in slots(r, K[r])]
    for i in range(0, len(locs), 12):
        out.append('    int64_t ' + ', '.join(f'{v} = 0' for v in locs[i:i + 12]) + ';')
    flagged = sorted(r for r in f.need_def if r >= f.nparams)
    if flagged:
        out.append('    unsigned char ' + ', '.join(f'd{r} = 0' for r in flagged) + ';')
    out.append('    AXN_ENTER(c, depth);')

    def V(r):
        return slots(r, K[r])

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
        expr = f'f{g.index}(' + ', '.join(['c', 'depth + 1'] + args) + ')'
        if n <= 1:
            return assign(d, [expr] if n == 1 else []) if n == 1 else f'(void){expr};' + setd(d)
        return f'{{ axn_r{n} t = {expr}; ' + ' '.join(f'{x} = t.v[{j}];' for j, x in enumerate(V(d))) + ' }' + setd(d)

    binop = {'ADD': 'axn_add(c, {}, {})', 'SUB': 'axn_sub(c, {}, {})', 'MUL': 'axn_mul(c, {}, {})',
             'IDIV': 'axn_idiv(c, {}, {})', 'MOD': 'axn_mod(c, {}, {})', 'BAND': '({} & {})',
             'BOR': '({} | {})', 'BXOR': '({} ^ {})', 'SHL': 'axn_shl(c, {}, {})', 'SHR': 'axn_shr(c, {}, {})',
             'EQ': '({} == {})', 'LT': '({} < {})', 'LE': '({} <= {})'}
    unop = {'NEG': 'axn_neg(c, {})', 'NOT': '(!{})', 'EVEN': '(!({} & 1))', 'ASN': 'axn_asn(c, {})',
            'ASU8': 'axn_asu8(c, {})', 'ASI': '{}'}
    for at, e, a in ins:
        n = e['name']
        if at in targets:
            out.append(f'L{at}:;')
        pre = chk([reg for reg, _ in reads(n, a)])
        if n == 'LINT' and not INT64_MIN <= a[1] <= INT64_MAX:
            line = 'axn_bail(c);   /* a literal beyond int64: the interpreter takes it from here */'
        elif n == 'LINT':
            line = assign(a[0], [c_lit(a[1])])
        elif n == 'LBOOL':
            line = assign(a[0], ['1' if a[1] else '0'])
        elif n == 'BITLEN':
            line = assign(a[0], [f'axn_bitlen(c, {V(a[1])[0]})'])
        elif n == 'POWMOD':
            line = assign(a[0], [f'axn_powmod(c, {V(a[1])[0]}, {V(a[2])[0]}, {V(a[3])[0]})'])
        elif n in binop:
            line = assign(a[0], [binop[n].format(V(a[1])[0], V(a[2])[0])])
        elif n in unop:
            line = assign(a[0], [unop[n].format(V(a[1])[0])])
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
            line = call(a[0], by_index[a[1]], [v for r in a[2] for v in V(r)])
        elif n == 'CALL':
            line = call(a[0], by_index[K[a[1]][1]], V(a[1]) + [v for r in a[2] for v in V(r)])
        elif n == 'RANGE':
            d = V(a[0])
            line = (f'axn_range(c, {V(a[1])[0]}, {V(a[2])[0]}, {V(a[3])[0]}, &{d[0]}, &{d[1]}, &{d[2]});'
                    + setd(a[0]))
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
    return '\n'.join(out)


def generate(data):
    funcs, consts, annex = decode(data)
    native = Analysis(funcs, consts).run()
    by_index = {f.index: f for f in funcs}
    names = annex.get('names') or []
    parts = [PRELUDE]
    for width in sorted({nslots(f.ret) for f in native if nslots(f.ret) > 1}):
        parts.append(f'typedef struct {{ int64_t v[{width}]; }} axn_r{width};')
    for f in native:
        parts.append(signature(f) + ';')
    kind = {I: 'i', B: 'b', SEQK: 's', RNG: 'r'}
    rows = []
    for f in native:
        if f.index < len(names):
            parts.append(f'/* {names[f.index]} */')
        parts.append(gen_function(f, by_index, consts))
        if f.nparams <= MAX_PARAMS and all(p in (I, B, SEQK) for p in f.params) and f.ret in (I, B, RNG):
            # A parameter the body never reads may be any value at entry ('x'): the engine passes 0.
            pk = ''.join('x' if p in f.unused and k == I else kind[k] for p, k in enumerate(f.params))
            args = ', '.join(['c', 'c->depth + 1'] + [f'a[{p}]' for p in range(f.nparams)])
            if f.ret == RNG:
                body = (f'axn_r3 t = f{f.index}({args}); c->out[0] = t.v[0]; c->out[1] = t.v[1]; '
                        f'c->out[2] = t.v[2]; return 0;')
            else:
                body = f'return f{f.index}({args});'
            parts.append(f'static int64_t w{f.index}(AxNatCtx *c, const int64_t *a) {{ (void)a; {body} }}')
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
            cmd = [cc, '-std=c11', '-O3', '-shared', '-fPIC', '-fvisibility=hidden',
                   '-I', str(ROOT / 'axiom_adapter'), str(src), '-o', out]
            cmd += os.environ.get('AXNATIVE_CFLAGS', '').split()   # e.g. -fsanitize=undefined for testing
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0:
                print(r.stderr, file=sys.stderr)
                return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
