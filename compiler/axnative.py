"""axnative: a native realization of an AXIOM program's integer functions (docs/NATIVE.md).

Usage: python3 compiler/axnative.py program.axiom -o lib.so [--c out.c] [--cc CC] [--report]
       python3 compiler/axnative.py program.axiom --c out.c        (only write the C source)
Then:  axiom-host --native lib.so program.axiom

It reads a validated format-2 program (the bytes axc wrote) and translates every function that only
computes with integers and Booleans into C: arithmetic, comparisons, bitwise operations, jumps, direct
calls between such functions, need/fail, and the N/U8/I representation checks. The meaning never
changes, because native code may only take the shortcut, never decide an outcome:
- values are int64; an operation whose exact result does not fit bails, and so does every failure;
- a bail abandons the whole native call and the engine interprets that call from its start (pure
  functions: nothing to undo), so results beyond int64 and failures come from the interpreter;
- steps are counted exactly like the interpreter does, so cost() and budgets agree.
A function is translated only if a type analysis of its bytecode proves every register it reads holds
an integer or a Boolean at that point; anything else (sequences, text, records, closures, effects,
calls to other functions) keeps it interpreted. Library format: axiom_adapter/axiom_native.h.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'tools'))
import flow  # noqa: E402  (format-2 decoder shared with tools/flow.py)

U, I, B, X = 1, 2, 4, 8          # type bits: undefined, integer (int64), Boolean, anything else
INT64_MIN, INT64_MAX = -(1 << 63), (1 << 63) - 1
MAX_PARAMS = 64                  # NAT_MAX_PARAMS in axiom_vm2.c

ARITH = {'ADD', 'SUB', 'MUL', 'IDIV', 'MOD', 'BAND', 'BOR', 'BXOR', 'SHL', 'SHR'}
SUPPORTED = ARITH | {'LINT', 'LBOOL', 'MOVE', 'NEG', 'EQ', 'LT', 'LE', 'NOT', 'JMP', 'JF', 'JT',
                     'CALLF', 'RET', 'FAIL', 'ASN', 'ASU8', 'ASI', 'EVEN'}


class Func:
    def __init__(self, index, nparams, nregs, ins):
        self.index, self.nparams, self.nregs, self.ins = index, nparams, nregs, ins
        self.ok = True
        self.why = ''
        self.params = [0] * nparams   # type bits per parameter (joined from hints and native callers)
        self.ret = 0                  # type bits of the result


def decode(data):
    """Like flow.decode, but keeping each function's register count."""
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
    return out, annex


def reads(name, a):
    """(register, required type or None for 'same as the other', role) for each register read."""
    if name in ARITH:
        return [(a[1], I), (a[2], I)]
    if name in ('NEG', 'EVEN', 'ASN', 'ASU8', 'ASI'):
        return [(a[1], I)]
    if name in ('LT', 'LE'):
        return [(a[1], I), (a[2], I)]
    if name == 'EQ':
        return [(a[1], None), (a[2], None)]
    if name == 'NOT':
        return [(a[1], B)]
    if name in ('JF', 'JT'):
        return [(a[0], B)]
    if name == 'MOVE':
        return [(a[1], None)]
    if name == 'RET':
        return [(a[0], None)]
    if name == 'CALLF':
        return [(r, None) for r in a[2]]
    return []


def single(t):
    return t in (I, B)


class Analysis:
    def __init__(self, funcs):
        self.funcs = funcs
        self.by_index = {f.index: f for f in funcs}

    def reject(self, f, why):
        if f.ok:
            f.ok, f.why = False, why
            return True
        return False

    def screen(self):
        for f in self.funcs:
            if f.nparams > MAX_PARAMS:
                self.reject(f, 'too many parameters')
            for at, e, a in f.ins:
                n = e['name']
                if n not in SUPPORTED:
                    self.reject(f, f'uses {n}')

    def hints(self):
        """Parameter kinds from how the body uses them (directly or through MOVE copies)."""
        for f in self.funcs:
            if not f.ok:
                continue
            origin = {r: {r} for r in range(f.nparams)}
            for _ in range(3):          # copies of copies
                for at, e, a in f.ins:
                    if e['name'] == 'MOVE' and a[1] in origin:
                        origin.setdefault(a[0], set()).update(origin[a[1]])
            for at, e, a in f.ins:
                for reg, need in reads(e['name'], a):
                    if need is not None and reg in origin:
                        for p in origin[reg]:
                            f.params[p] |= need

    def run(self):
        self.screen()
        self.hints()
        changed = True
        while changed:
            changed = False
            for f in self.funcs:
                if f.ok:
                    changed |= self.flow(f, final=False)
            for f in self.funcs:       # a native function may only call native functions
                if f.ok:
                    for at, e, a in f.ins:
                        if e['name'] == 'CALLF':
                            g = self.by_index.get(a[1])
                            if g is None or not g.ok:
                                changed |= self.reject(f, f'calls interpreted function {a[1]}')
                            elif len(a[2]) != g.nparams:
                                changed |= self.reject(f, 'arity')
        for f in self.funcs:
            if f.ok:
                f.params = [p if p else I for p in f.params]   # unused parameter: accept an integer
                if not all(single(p) for p in f.params):
                    self.reject(f, 'a parameter is used both as integer and Boolean')
        # rejecting one function can make its callers ineligible; repeat the final check to a fixpoint
        changed = True
        while changed:
            changed = False
            for f in self.funcs:
                if f.ok:
                    for at, e, a in f.ins:
                        if e['name'] == 'CALLF' and not self.by_index[a[1]].ok:
                            changed |= self.reject(f, f'calls interpreted function {a[1]}')
            for f in self.funcs:
                if f.ok and not self.flow(f, final=True):
                    changed = True
        return [f for f in self.funcs if f.ok]

    def flow(self, f, final):
        """Forward type analysis over f's bytecode. Not final: grow parameter/result kinds (returns
        True if something changed). Final: verify with fixed kinds, record per-read facts for codegen,
        reject f on any read that is not provably an integer or a Boolean (returns False then)."""
        ins = f.ins
        pos = {at: k for k, (at, e, a) in enumerate(ins)}
        start = [U] * f.nregs
        for p in range(f.nparams):
            start[p] = f.params[p] if f.params[p] else (I if final else 0)
        states = [None] * len(ins)
        states[0] = start
        work = [0]
        changed = False
        f.need_def = set()
        while work:
            k = work.pop()
            st = list(states[k])
            at, e, a = ins[k]
            n = e['name']
            succ = []
            # reads
            for reg, need in reads(n, a):
                t = st[reg]
                if t & X:
                    if final:
                        return not self.reject(f, f'register {reg} may hold a non-integer at {at}')
                    continue
                if need is not None and t & ~U & ~need and t & ~U:
                    if final:
                        return not self.reject(f, f'register {reg} has the wrong kind at {at}')
                if final and t & U:
                    f.need_def.add(reg)
            if n == 'EQ':
                ta, tb = st[a[1]] & ~U, st[a[2]] & ~U
                if final and (not single(ta) or ta != tb):
                    return not self.reject(f, f'== on mixed kinds at {at}')
            if n == 'CALLF':
                g = self.by_index.get(a[1])
                if g is not None and g.ok and len(a[2]) == g.nparams:
                    for p, reg in enumerate(a[2]):
                        t = st[reg] & ~U
                        if final:
                            if t and t != g.params[p]:
                                return not self.reject(f, f'argument {p} of call at {at} has the wrong kind')
                        elif t & ~g.params[p] and not t & X:
                            g.params[p] |= t; changed = True
            if n == 'RET':
                t = st[a[0]] & ~U
                if not final and t & ~f.ret:
                    f.ret |= t; changed = True
                if final and (not single(f.ret if f.ret else I) or (t and t != (f.ret or I))):
                    return not self.reject(f, 'result kind')
            # writes
            if n == 'LINT':
                st[a[0]] = I
            elif n == 'LBOOL':
                st[a[0]] = B
            elif n == 'MOVE':
                st[a[0]] = st[a[1]]
            elif n in ARITH or n in ('NEG', 'ASN', 'ASU8', 'ASI'):
                st[a[0]] = I
            elif n in ('EQ', 'LT', 'LE', 'NOT', 'EVEN'):
                st[a[0]] = B
            elif n == 'CALLF':
                g = self.by_index.get(a[1])
                st[a[0]] = (g.ret if g.ret else (I if final else 0)) if g is not None and g.ok else X
            # successors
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
                    states[s] = st; work.append(s)
                else:
                    merged = [x | y for x, y in zip(states[s], st)]
                    if merged != states[s]:
                        states[s] = merged; work.append(s)
        return True if final else changed


# ---------------------------------------------------------------- C generation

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
static inline int64_t axn_asn(AxNatCtx *c, int64_t a) { if (AXN_UNLIKELY(a < 0)) axn_bail(c); return a; }
static inline int64_t axn_asu8(AxNatCtx *c, int64_t a) { if (AXN_UNLIKELY(a < 0 || a > 255)) axn_bail(c); return a; }
'''


def c_lit(v):
    return '(-INT64_MAX - 1)' if v == INT64_MIN else f'INT64_C({v})'


def gen_function(f, funcs_by_index):
    ins = f.ins
    targets = set()
    for at, e, a in ins:
        if e['name'] == 'JMP':
            targets.add(a[0])
        elif e['name'] in ('JF', 'JT'):
            targets.add(a[1])
    params = ', '.join(['AxNatCtx *c', 'uint32_t depth'] + [f'int64_t r{p}' for p in range(f.nparams)])
    out = [f'static int64_t f{f.index}({params}) {{']
    locs = [f'r{r}' for r in range(f.nparams, f.nregs)]
    used = set()
    for at, e, a in ins:
        for reg, _ in reads(e['name'], a):
            used.add(reg)
        if e['name'] in ('LINT', 'LBOOL', 'MOVE', 'NEG', 'EQ', 'LT', 'LE', 'NOT', 'EVEN', 'CALLF',
                         'ASN', 'ASU8', 'ASI') or e['name'] in ARITH:
            used.add(a[0])
    locs = [f'r{r} = 0' for r in range(f.nparams, f.nregs) if r in used]
    if locs:
        out.append('    int64_t ' + ', '.join(locs) + ';')
    flags = sorted(r for r in f.need_def if r >= f.nparams)
    if flags:
        out.append('    unsigned char ' + ', '.join(f'd{r} = 0' for r in flags) + ';')
    out.append('    AXN_ENTER(c, depth);')

    def chk(regs):
        return ''.join(f'if (AXN_UNLIKELY(!d{r})) axn_bail(c); ' for r in regs if r in f.need_def and r >= f.nparams)

    def setd(r):
        return f' d{r} = 1;' if r in f.need_def and r >= f.nparams else ''

    binop = {'ADD': 'axn_add(c, {}, {})', 'SUB': 'axn_sub(c, {}, {})', 'MUL': 'axn_mul(c, {}, {})',
             'IDIV': 'axn_idiv(c, {}, {})', 'MOD': 'axn_mod(c, {}, {})', 'BAND': '({} & {})',
             'BOR': '({} | {})', 'BXOR': '({} ^ {})', 'SHL': 'axn_shl(c, {}, {})', 'SHR': 'axn_shr(c, {}, {})',
             'EQ': '({} == {})', 'LT': '({} < {})', 'LE': '({} <= {})'}
    unop = {'NEG': 'axn_neg(c, {})', 'NOT': '(!{})', 'EVEN': '(!({} & 1))', 'ASN': 'axn_asn(c, {})',
            'ASU8': 'axn_asu8(c, {})', 'ASI': '{}', 'MOVE': '{}'}
    for k, (at, e, a) in enumerate(ins):
        n = e['name']
        line = ''
        if at in targets:
            out.append(f'L{at}:;')
        pre = chk([reg for reg, _ in reads(n, a)])
        if n == 'LINT' and not INT64_MIN <= a[1] <= INT64_MAX:
            line = 'axn_bail(c);   /* a literal beyond int64: the interpreter takes it from here */'
        elif n == 'LINT':
            line = f'r{a[0]} = {c_lit(a[1])};' + setd(a[0])
        elif n == 'LBOOL':
            line = f'r{a[0]} = {1 if a[1] else 0};' + setd(a[0])
        elif n in binop:
            line = f'r{a[0]} = ' + binop[n].format(f'r{a[1]}', f'r{a[2]}') + ';' + setd(a[0])
        elif n in unop:
            if n == 'MOVE' and a[1] in f.need_def and a[1] >= f.nparams and a[0] in f.need_def and a[0] >= f.nparams:
                pre = ''   # an undefined value may be copied; the flag travels with it
                line = f'r{a[0]} = r{a[1]}; d{a[0]} = d{a[1]};'
            else:
                line = f'r{a[0]} = ' + unop[n].format(f'r{a[1]}') + ';' + setd(a[0])
        elif n in ('JMP', 'JF', 'JT'):
            tgt = a[0] if n == 'JMP' else a[1]
            back = 'AXN_STEP(c); ' if tgt < at else ''
            go = f'{{ {back}goto L{tgt}; }}'
            if n == 'JMP':
                line = go
            else:
                line = f'if ({"!" if n == "JF" else ""}r{a[0]}) {go}'
        elif n == 'CALLF':
            args = ', '.join(['c', 'depth + 1'] + [f'r{r}' for r in a[2]])
            line = f'r{a[0]} = f{a[1]}({args});' + setd(a[0])
        elif n == 'RET':
            line = f'return r{a[0]};'
        elif n == 'FAIL':
            line = 'axn_bail(c);'
        else:
            raise AssertionError(n)
        out.append(f'    {pre}{line}')
    out.append('}')
    return '\n'.join(out)


def generate(data):
    funcs, annex = decode(data)
    native = Analysis(funcs).run()
    names = annex.get('names') or []
    parts = [PRELUDE]
    for f in native:
        params = ', '.join(['AxNatCtx *c', 'uint32_t depth'] + [f'int64_t r{p}' for p in range(f.nparams)])
        parts.append(f'static int64_t f{f.index}({params});')
    for f in native:
        if f.index < len(names):
            parts.append(f'/* {names[f.index]} */')
        parts.append(gen_function(f, None))
        args = ', '.join(['c', 'c->depth + 1'] + [f'a[{p}]' for p in range(f.nparams)])
        parts.append(f'static int64_t w{f.index}(AxNatCtx *c, const int64_t *a) {{ (void)a; return f{f.index}({args}); }}')
    kind = {I: 'i', B: 'b'}
    rows = [f'    {{{f.index}u, {f.nparams}u, "{"".join(kind[p] for p in f.params)}", '
            f"'{kind.get(f.ret, 'i')}', w{f.index}}}," for f in native]
    parts.append('static const AxNatFn fns[] = {\n' + ('\n'.join(rows) if rows else '    {0u, 0u, "", 0, 0},') + '\n};')
    lines = [','.join(str(b) for b in data[i:i + 32]) + ',' for i in range(0, len(data), 32)]
    parts.append('static const unsigned char program[] = {\n' + '\n'.join(lines) + '\n};')
    parts.append(f'AXN_EXPORT const AxNatModule *axiom_native_module(void) {{\n'
                 f'    static const AxNatModule m = {{AXN_ABI, sizeof program, program, {len(native)}u, fns}};\n'
                 f'    return &m;\n}}\n')
    return '\n'.join(parts), funcs, native, names


def main(argv):
    args = [a for a in argv[1:]]
    def opt(name):
        if name in args:
            i = args.index(name); v = args[i + 1]; del args[i:i + 2]; return v
        return None
    out, csrc, cc = opt('-o'), opt('--c'), opt('--cc') or os.environ.get('CC', 'cc')
    report = '--report' in args
    args = [a for a in args if a != '--report']
    if len(args) != 1 or not (out or csrc):
        print(__doc__, file=sys.stderr); return 2
    data = Path(args[0]).read_bytes()
    try:
        text, funcs, native, names = generate(data)
    except flow.FormatError as e:
        print(f'{args[0]}: {e}', file=sys.stderr); return 1
    if report:
        for f in funcs:
            nm = names[f.index] if f.index < len(names) else f'function {f.index}'
            print(f'  {"native " if f.ok else "interp "} {nm}' + ('' if f.ok else f'  ({f.why})'))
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
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0:
                print(r.stderr, file=sys.stderr); return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
