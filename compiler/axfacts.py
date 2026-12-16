"""Facts about compiled AXIOM functions, shared by the native backends.

Reads format-2 bytecode (the .axiom file the checker produced) and proves, per function and per
instruction, what each register holds:
- kind: integer, Boolean, range, borrowed sequence, stack sequence, table, record of kinds, closure of
  a known function (Analysis);
- interval: exact bounds of every integer (Ranges), from literals, `need`, N, ranges and loop widening;
- table width: the values a table can hold (f.tabvals), so it can be stored as bits, bytes or int64;
- liveness (live_out per instruction) and alias classes of tables (seq_classes), from which a write
  in place is proven safe where no other live register may hold the same table;
- the call graph (call_edges, components).

Every fact is a proof about the bytecode. A backend may add runtime guards; what a failed guard does is
the backend's choice (a direct backend raises the AXIOM failure or rejects the program; there is no
interpreted fallback, core/native/NATIVE_ONLY.md). `python3 compiler/axfacts.py
prog.axiom --json` prints the facts. No code is generated here.
"""
import copy
import json
import math
from pathlib import Path
import sys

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
# Text: UTF-8 bytes that never change once made, (pointer, byte length). A literal points at the
# program's constant bytes; enc and ++ make new bytes. Text is never indexed in place or updated, so a
# text value can be copied and shared freely.
TXT = ('txt',)
# An exact rational: (numerator, denominator), int64 each, always normalized (denominator > 0, no common
# factor), as the interpreter keeps its rationals. A value that `/` made has this kind even when it is
# a whole number (4/2 is 2/1): enc, ==, < and `as I` give the interpreter's answers for it.
Q = ('q',)
QARITH = {'ADD', 'SUB', 'MUL'}            # the arithmetic that also takes rationals (an integer is n/1)

ARITH = {'ADD', 'SUB', 'MUL', 'IDIV', 'MOD', 'BAND', 'BOR', 'BXOR', 'SHL', 'SHR'}
SUPPORTED = ARITH | {'LINT', 'LBOOL', 'MOVE', 'NEG', 'EQ', 'LT', 'LE', 'NOT', 'JMP', 'JF', 'JT',
                     'CALLF', 'TRYOK', 'TRYCODE', 'RAISE', 'RET', 'FAIL', 'ASN', 'ASU8', 'ASI', 'EVEN', 'POWMOD', 'BITLEN', 'ISQRT',
                     'REC', 'GET', 'CLOS', 'CALL', 'RANGE', 'LEN', 'IDX', 'SEQ', 'CAT', 'PUSH', 'SETX', 'APP',
                     'LTXT', 'ENC', 'OUT', 'DEC', 'INLINE', 'DIV'}
ENC_DEC, ENC_BOOLTEXT = 1, 4     # compiler/axc_registry.py REPS: the enc forms with a native realization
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
    if k in (TXT, Q):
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


def has_kind(k, want):
    """k is want, or a record or closure holding a want anywhere."""
    if k == want:
        return True
    if isinstance(k, tuple) and k[0] == 'rec':
        return any(has_kind(v, want) for _, v in k[1])
    if isinstance(k, tuple) and k[0] == 'clo':
        return any(has_kind(v, want) for v in k[2])
    return False


def lend(k):
    """The kind a callee sees for an argument of kind k: every table in it is lent as a borrowed,
    read-only sequence (SEQK)."""
    if k == TAB:
        return SEQK
    if isinstance(k, tuple) and k[0] == 'rec':
        return ('rec', tuple((n, lend(v)) for n, v in k[1]))
    if isinstance(k, tuple) and k[0] == 'clo':
        return ('clo', k[1], tuple(lend(v) for v in k[2]))
    return k


def lent_ranges(kinds, vals):
    """Slot ranges vals of values of these kinds, as a callee sees them (lend): a table's two slots
    become its borrowed sequence's one, which may be anything."""
    out, off = [], 0
    for k in kinds:
        n = nslots(k)
        if k == TAB:
            out.append(FULL)
        elif isinstance(k, tuple) and k[0] == 'rec':
            out += lent_ranges([v for _, v in k[1]], vals[off:off + n])
        elif isinstance(k, tuple) and k[0] == 'clo':
            out += lent_ranges(list(k[2]), vals[off:off + n])
        else:
            out += vals[off:off + n]
        off += n
    return out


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
    if k == TXT:
        return 'Text'
    if k == Q:
        return 'Q'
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


def decode(data, chars=False):
    """flow.decode, plus each function's register count and the constant texts. chars: a character
    literal (LCH) is its Unicode scalar, an integer (for a backend whose values never return to the
    interpreter as such: bytecode_native, where only integers and Booleans reach main or the host)."""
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
        ins = funcs[i][1]
        if chars:
            ins = [(at, dict(e, name='LINT') if e['name'] == 'LCH' else e, a) for at, e, a in ins]
            ins = unit_returns(ins, nparams, ops[1])
            ins, nregs = try_calls(ins, nregs)
        out.append(Func(i, nparams, nregs, ins))
    return out, consts, annex


def rational(n, a, K):
    """An instruction on rationals (kinds K): `/`, or arithmetic, a comparison, `as I` or enc that
    reads or makes a Q."""
    if n == 'DIV':
        return True
    if n in QARITH or n in ('NEG', 'LT', 'LE', 'EQ', 'ASI'):
        return any(K.get(r) == Q for r in a[:3] if isinstance(r, int))
    if n == 'ENC':
        return K.get(a[2]) == Q
    return False


def try_calls(ins, nregs):
    """A match with failure arms (`e ? !F -> ...`) runs e as a function: TRYF out, ok, f, captures, then
    JT ok to the value arms; the failure arms compare out (then the failure's code) with each one's code
    and RAISE it if none matches. Here that is CALLF out, f, captures (the call), then TRYOK ok (true when
    the call returned, false when it failed) and TRYCODE c (the failure's code, a new register), and the
    failure arms read c: out keeps one kind (the result's), c is an integer."""
    pos = {at: k for k, (at, e, a) in enumerate(ins)}
    out = []
    rename = {}                                      # failure-arm instruction index -> (out, c)
    code = {}                                        # TRYF index -> c
    for k, (at, e, a) in enumerate(ins):
        if e['name'] != 'TRYF':
            continue
        r, ok, fid, caps = a
        c = code[k] = nregs
        nregs += 1
        jt = ins[k + 1] if k + 1 < len(ins) else None
        if jt is None or jt[1]['name'] != 'JT' or jt[2][0] != ok:
            return ins, nregs - 1                    # not the shape the compiler writes: left as TRYF
        for j in range(k + 2, pos[jt[2][1]]):
            rename[j] = (r, c)
    flags = {}                                       # the jump after a renamed EQ -> its new register
    for k, (at, e, a) in enumerate(ins):
        if e['name'] == 'TRYF':
            r, ok, fid, caps = a
            c = code[k]
            out.append((at, dict(e, name='CALLF'), [r, fid, list(caps)]))
            out.append((at + 0.25, dict(e, name='TRYOK'), [ok]))
            out.append((at + 0.5, dict(e, name='TRYCODE'), [c]))
            continue
        if k in rename and e['name'] in ('EQ', 'RAISE'):
            r, c = rename[k]
            a = [c if (q > 0 or e['name'] == 'RAISE') and x == r else x for q, x in enumerate(a)]
            nxt = ins[k + 1] if k + 1 < len(ins) else None
            if (e['name'] == 'EQ' and a[0] == a[1] and c in a and nxt and nxt[1]['name'] in ('JF', 'JT')
                    and nxt[2][0] == a[0]):
                # LINT t, code; EQ t, t, c; JF t: t would be an integer, then a Boolean
                flags[k + 1] = nregs
                a = [nregs, a[1], a[2]]
                nregs += 1
        elif k in flags:
            a = [flags[k]] + list(a[1:])
        out.append((at, e, a))
    return out, nregs


def unit_returns(ins, nparams, lint):
    """A function whose value is only its effects (`show(n) = >Out ...`) returns a register nothing
    sets. Here that register is set to 0 right before the return (taking the return's position, so a
    jump to the return sets it too): a value no AXIOM code reads, of one kind. A move of such a
    register (a match arm whose value is an effect's) moves 0."""
    written = {writes(e['name'], a) for at, e, a in ins}
    out = []
    for at, e, a in ins:
        if e['name'] == 'RET' and a[0] >= nparams and a[0] not in written:
            out.append((at, lint, [a[0], 0]))
            at += 0.5
        elif e['name'] == 'MOVE' and a[1] >= nparams and a[1] not in written:
            e, a = lint, [a[0], 0]        # the unit value of an effect (a match arm `-> >Out ...`)
        out.append((at, e, a))
    return out


def reads(name, a):
    """(register, required kind or None for any) for each register an instruction reads."""
    if name in QARITH or name in ('LT', 'LE', 'DIV'):   # integers or rationals (flow checks which)
        return [(a[1], None), (a[2], None)]
    if name in ARITH:
        return [(a[1], I), (a[2], I)]
    if name in ('NEG', 'ASI'):
        return [(a[1], None)]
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
    if name in ('SEQ', 'APP'):
        return [(r, I) for r in (a[1] if name == 'SEQ' else a[2])]
    if name == 'CAT':                  # two sequences or two texts (flow checks which)
        return [(a[1], None), (a[2], None)]
    if name == 'ENC':
        return [(a[2], None)]
    if name == 'DEC':
        return [(a[2], TXT)]
    if name == 'OUT':
        return [(a[0], TXT)]
    if name == 'RAISE':
        return [(a[0], I)]
    if name == 'PUSH':
        return [(a[1], TAB), (a[2], I)]
    if name == 'SETX':
        return [(a[1], TAB), (a[2], I), (a[3], I)]
    return []


def writes(name, a):
    if name in ('JMP', 'JF', 'JT', 'RET', 'FAIL', 'RAISE', 'OUT') or not a:     # SEND has no operands
        return None
    return a[0]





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
    if n in ('RET', 'FAIL', 'RAISE'):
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


def seq_classes(f, force=None):
    """Register classes joined by MOVE, PUSH, SETX and CAT (the registers a sequence value flows
    through): {register: 'tab' | 'stk' | 'empty'} for registers that hold a SEQ, PUSH or SETX value.
    force: {(function, class root): 'stk' | 'tab'} for the empty classes whose value meets a built
    sequence or table elsewhere (through a call, a result or a loop), found by Analysis.run: [] is
    then that same kind of list, as it is one list type in the engine."""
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
    # A literal-only list class can use a table instead of a prefix
    # sequence, when a whole-program native caller needs the same borrowed
    # representation as a dynamically constructed table. CAT classes must
    # retain their prefix length; never reinterpret an actual range.
    cats = {find(a[0]) for at, e, a in f.ins if e['name'] == 'CAT'}
    f.seq_literal_classes = {r for r, t in tag.items() if t == 'stk' and r not in cats}
    for r, t in list(tag.items()):
        selected = (force or {}).get((f.index, r))
        if selected and (t == 'empty' or (selected == 'tab' and r in f.seq_literal_classes)):
            tag[r] = selected
    f.seqroot = {r: find(r) for r in list(parent)}
    return {r: tag[find(r)] for r in parent if find(r) in tag} | \
        {a[0]: tag[find(a[0])] for at, e, a in f.ins if e['name'] == 'SEQ' and find(a[0]) in tag}


def table_origins(f):
    """{register: the instructions that may have made the tables (or native stack sequences) it holds
    (itself, or inside a record or closure)}. A table is made by SEQ, a copying PUSH or SETX, or comes fresh from a call (a callee
    only returns tables it made: what it borrows is a SEQK, never a table). Two registers whose sets
    are disjoint never hold the same table. Flow-insensitive: one set per register."""
    K = f.regkind
    org = {}
    changed = True
    while changed:
        changed = False
        for k, (at, e, a) in enumerate(f.ins):
            n = e['name']
            d = writes(n, a)
            if d is None or not (has_kind(K.get(d), TAB) or has_stk(K.get(d))) or k in getattr(f, 'deadclear', ()):
                continue
            if n == 'SEQ' or n in ('CALL', 'CALLF'):
                new = {k}
            elif n == 'CAT':        # xs ++ ys writes in xs's region (and may reuse ys's)
                new = org.get(a[1], set()) | org.get(a[2], set()) | {k}
            elif n in ('PUSH', 'SETX'):
                new = org.get(a[1], set()) | {k}
            elif n == 'MOVE':
                new = set(org.get(a[1], set()))
            elif n == 'REC':
                new = set().union(*(org.get(r, set()) for _, r in a[1]))
            elif n == 'GET':
                new = set(org.get(a[1], set()))
            elif n == 'CLOS':
                new = set().union(*(org.get(r, set()) for r in a[2]))
            else:
                new = {k}
            if not new <= org.get(d, set()):
                org[d] = org.get(d, set()) | new
                changed = True
    return org


class Analysis:
    def __init__(self, funcs, consts, borrowable_literals=False):
        self.funcs, self.consts = funcs, consts
        self.borrowable_literals = borrowable_literals
        self.by_index = {f.index: f for f in funcs}
        self.force = {}                 # empty classes that are built lists (seq_classes)
        self.want = {}                  # ('param', g, p) | ('ret', f) | ('reg', f, root): kind met by an empty list

    def meets_empty(self, a, b):
        """Request a concrete allocation representation for conflicting sequence origins.
        Only whole-program native lowering may promote literal lists to tables.
        The final analysis still requires identical concrete kinds at every join."""
        if self.borrowable_literals and (
                (a == STK and b in (TAB, SEQK)) or
                (b == STK and a in (TAB, SEQK)) or
                (a == RNG and b == SEQK) or (b == RNG and a == SEQK)):
            return 'tab'
        if RNG in (a, b):
            o = b if a == RNG else a
            if o in (STK, TAB):
                return 'stk' if o == STK else 'tab'
        return None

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
        """The kinds, once more for every empty list found to meet a built one (seq_classes force)."""
        keep = [{k: copy.copy(v) for k, v in f.__dict__.items() if k != 'ins'} for f in self.funcs]
        for _ in range(8):
            self.want = {}
            out = self.run_once()
            new = self.forced()
            if not new:
                return out
            self.force.update(new)
            for f, d in zip(self.funcs, keep):
                ins = f.ins
                f.__dict__.clear()
                f.__dict__.update({k: copy.copy(v) for k, v in d.items()})
                f.ins = ins
        return out

    def forced(self):
        """Empty classes to make built lists, from the joins recorded in want: an argument for a
        parameter, a returned register, or a register of the join itself; through parameters and call
        results to the functions where the empty list is made."""
        new = {}
        work = list(self.want.items())
        seen = set()
        while work:
            w, kd = work.pop()
            if w in seen:
                continue
            seen.add(w)
            if w[0] == 'reg':
                f, r = self.by_index[w[1]], w[2]
                regs = [r]
            elif w[0] == 'param':
                regs = []
                for f in self.funcs:
                    for at, e, a in f.ins:
                        if e['name'] == 'CALLF' and a[1] == w[1] and w[2] < len(a[2]):
                            work.append((('reg', f.index, a[2][w[2]]), kd))
                        elif e['name'] == 'CLOS' and a[1] == w[1] and w[2] < len(a[2]):
                            work.append((('reg', f.index, a[2][w[2]]), kd))
                continue
            else:
                f = self.by_index[w[1]]
                regs = [a[0] for at, e, a in f.ins if e['name'] == 'RET']
            if not hasattr(f, 'seqroot'):
                continue
            for r in regs:
                cls = getattr(f, 'seqcls', {}).get(r)
                root = f.seqroot.get(r, r)
                literal = (self.borrowable_literals and kd == 'tab'
                           and cls == 'stk' and root in f.seq_literal_classes)
                if cls == 'empty' or literal:
                    key = (f.index, root)
                    if key not in self.force:
                        new[key] = kd
                if r < f.nparams:
                    work.append((('param', f.index, r), kd))
                for at, e, a in f.ins:
                    if e['name'] == 'CALLF' and a[0] == r:
                        work.append((('ret', a[1]), kd))
                    elif e['name'] == 'MOVE' and a[0] == r and a[1] != r:
                        work.append((('reg', f.index, a[1]), kd))
        return new

    def run_once(self):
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
                self.reject(f, f'parameter {bad[0]} has no single kind ({show(f.params[bad[0]])})')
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
            f.seqcls = seq_classes(f, self.force)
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
            m = self.meets_empty(g.params[p], k)
            if m:
                self.want[('param', g.index, p)] = m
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
            elif (n in QARITH or n == 'NEG') and BOT in (kind(a[1]), kind(a[-1])):
                out = BOT                                       # integer or rational: wait for the operand
            elif n == 'DIV' or ((n in QARITH or n == 'NEG') and Q in (kind(a[1]), kind(a[-1]))):
                out = Q
                if final and not all(kind(r) in (I, Q) for r in a[1:]):
                    return fail(f'{n} of {show(kind(a[1]))} at {at}')
            elif n in ('LINT', 'LEN', 'IDX', 'APP', 'TRYCODE') or n in ARITH or n in ('NEG', 'ASN', 'ASU8', 'ASI', 'POWMOD', 'BITLEN', 'ISQRT'):
                out = I
                if final and (n in QARITH or n in ('NEG', 'ASI')) and not all(kind(r) in (I, Q if n == 'ASI' else I) for r in a[1:]):
                    return fail(f'{n} of {show(kind(a[1]))} at {at}')
                if final and n == 'LEN' and kind(a[1]) not in (RNG, SEQK, STK, TAB, TXT):
                    return fail(f'len of {show(kind(a[1]))} at {at}')
                if final and n == 'IDX' and kind(a[1]) not in (RNG, SEQK, STK, TAB):
                    return fail(f'indexing {show(kind(a[1]))} at {at}')
            elif n in ('LBOOL', 'EQ', 'LT', 'LE', 'NOT', 'EVEN', 'TRYOK'):
                out = B
                if final and n in ('LT', 'LE') and not {kind(a[1]), kind(a[2])} <= {I, Q}:
                    return fail(f'{n} of {show(kind(a[1]))} and {show(kind(a[2]))} at {at}')
                if final and n == 'EQ' and {kind(a[1]), kind(a[2])} <= {I, Q}:
                    pass                                        # numbers: an integer is n/1
                elif final and n == 'EQ' and not (kind(a[1]) == kind(a[2]) and kind(a[1]) in (I, B, TXT)):
                    return fail(f'== on {show(kind(a[1]))} and {show(kind(a[2]))} at {at}')
            elif n == 'MOVE':
                out = kind(a[1])
            elif n == 'RANGE':
                out = RNG
            elif n == 'SEQ':
                cls = f.seqcls.get(a[0])
                out = TAB if cls == 'tab' else RNG if cls == 'empty' else STK
            elif n == 'CAT':
                ks = {kind(a[1]), kind(a[2])} - {BOT}
                out = TXT if TXT in ks else BOT if not ks else STK
                if final and not (kind(a[1]) == kind(a[2]) and kind(a[1]) in (STK, TXT)):
                    return fail(f'++ of {show(kind(a[1]))} and {show(kind(a[2]))} at {at}')
            elif n in ('LTXT', 'INLINE'):
                out = TXT
            elif n == 'DEC':
                out = I
                if final and a[1] != ENC_DEC:
                    return fail(f'dec form {a[1]} at {at}')
            elif n == 'ENC':
                out = TXT
                if final and (a[1], kind(a[2])) not in ((ENC_DEC, I), (ENC_DEC, Q), (ENC_BOOLTEXT, B)):
                    return fail(f'enc form {a[1]} of {show(kind(a[2]))} at {at}')
            elif n == 'OUT':
                pass
            elif n in ('PUSH', 'SETX'):
                out = TAB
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
                        ak = lend(ak)        # tables are passed borrowed, read-only
                        if final:
                            if ak != g.params[p]:
                                return fail(f'argument {p} of the call at {at} is {show(ak)}, '
                                            f'function {g.index} takes {show(g.params[p])}')
                        elif ak != BOT:
                            bind(g, p, ak)
                    out = g.ret
            elif n == 'RET':
                rk = kind(a[0])
                # A table may be returned (it was made by this call or the calls it made; a borrowed
                # sequence never becomes one), but a borrowed sequence may not: the caller's table
                # behind it could change in place, or its descriptor end, while the result lives on.
                if has_kind(rk, SEQK):
                    return fail(f'returns a borrowed sequence at {at}')
                if final:
                    if rk != f.ret:
                        return fail(f'returns {show(rk)} and {show(f.ret)}')
                else:
                    m = self.meets_empty(f.ret, rk)
                    if m:
                        self.want[('ret', f.index)] = m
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
            elif n in ('RET', 'FAIL', 'RAISE'):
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
                    for r, (x, y) in enumerate(zip(states[s], st)):
                        m = self.meets_empty(x[0], y[0])
                        if m:
                            self.want[('reg', f.index, r)] = m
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


def iwiden(old, new, steps=()):
    """Join, but a bound that moves jumps: a lower bound to 1, 0 or the int64 limit (the first of those
    below it), an upper bound to the int64 limit. So every chain of widenings is short. steps: the
    function's literals (and their neighbours), sorted; a bound jumps to the nearest of those first
    (an accumulator kept below a mask or modulus stays there), so a chain is at most that long."""
    if old is None or new is None:
        return new if old is None else old
    j = ijoin(old, new)
    lo = old[0] if j[0] >= old[0] else max([t for t in (1, 0, INT64_MIN) if t <= j[0]] +
                                           [t for t in steps if t <= j[0]])
    hi = old[1] if j[1] <= old[1] else min([INT64_MAX] + [t for t in steps if t >= j[1]])
    return (lo, hi)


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
    if k == TXT:
        return [FULL, (0, INT64_MAX)]
    if k == Q:
        return [FULL, (1, INT64_MAX)]
    if isinstance(k, tuple) and k[0] == 'rec':
        return [x for _, v in k[1] for x in slot_ranges(v)]
    if isinstance(k, tuple) and k[0] == 'clo':
        return [x for v in k[2] for x in slot_ranges(v)]
    return [FULL]


FOLD = {'ADD': lambda x, y: x + y, 'SUB': lambda x, y: x - y, 'MUL': lambda x, y: x * y,
        'BAND': lambda x, y: x & y, 'BOR': lambda x, y: x | y, 'BXOR': lambda x, y: x ^ y,
        'SHL': lambda x, y: x << y if 0 <= y <= 4096 else None, 'SHR': lambda x, y: x >> y if y >= 0 else None,
        'NEG': lambda x: -x, 'ASN': lambda x: x if x >= 0 else None}


def fold_constants(f, targets):
    """Arithmetic on constants, computed exactly at translation time (Python integers, as the engine's
    unbounded ones), within a straight run of code. Returns ({k: value} for the instructions whose
    result is known, {k: ...} for the constants beyond int64 that only folded instructions read: they
    need no code, where an int64 slot would have bailed). E.g. `0 - shl(1, 63)` is -2^63."""
    ins, K = f.ins, f.regkind
    known, folded = {}, {}
    for k, (at, e, a) in enumerate(ins):
        n = e['name']
        if at in targets:
            known = {}
        d = writes(n, a)
        val = None
        if n == 'LINT' and K.get(a[0]) == I:
            val = a[1]
        elif n in FOLD and K.get(a[0]) == I:
            ops = a[1:3] if n not in ('NEG', 'ASN') else a[1:2]
            if all(r in known for r in ops):
                val = FOLD[n](*[known[r] for r in ops])
        if d is not None:
            known.pop(d, None)
        if val is not None and d is not None:
            known[d] = val
            folded[k] = val
        if n in ('JMP', 'JF', 'JT', 'RET', 'FAIL', 'RAISE'):
            known = {}
    # A value beyond int64 needs no code if every read of it (until it is rewritten, within its run) is
    # an instruction that itself needs no code: a folded result that fits, or another such value. Shrink
    # to a fixpoint: a big value read by anything else keeps its instruction, which bails as before.
    fits = {k: v for k, v in folded.items() if INT64_MIN <= v <= INT64_MAX}
    readers = {}
    for k, v in folded.items():
        if k in fits:
            continue
        d = ins[k][2][0]
        rs, ok = [], True
        j = k + 1
        while j < len(ins):
            at, e, a = ins[j]
            if at in targets:
                ok = d not in f.live_out[j - 1]
                break
            if any(r == d for r, _ in reads(e['name'], a)):
                rs.append(j)
            if writes(e['name'], a) == d:
                break
            if e['name'] in ('JMP', 'JF', 'JT', 'RET', 'FAIL', 'RAISE'):
                ok = d not in f.live_out[j]
                break
            j += 1
        else:
            ok = False
        if ok:
            readers[k] = rs
    big = set(readers)
    changed = True
    while changed:
        changed = False
        for k in list(big):
            if any(j not in fits and j not in big for j in readers[k]):
                big.discard(k)
                changed = True
    return fits, {k: folded[k] for k in big}



def jump_targets(ins):
    t = set()
    for at, e, a in ins:
        if e['name'] == 'JMP':
            t.add(a[0])
        elif e['name'] in ('JF', 'JT'):
            t.add(a[1])
    return t


class Ranges:
    def __init__(self, native, consts, engine=True, entries=()):
        """engine: the interpreter may enter any function with integer and Boolean parameters (the C
        tier's library), so their parameter ranges keep only the sign. False for a whole program
        compiled natively (bytecode_native), where only native code and the program's own entries
        (`entries`: the functions code outside `native` calls) are entered."""
        self.native, self.consts, self.engine = native, consts, engine
        self.by_index = {f.index: f for f in native}
        # calls of a function from itself do not reach it: one entered only by the engine and itself
        # (a plain recursion such as fib) starts from the whole range too
        called = {a[1] for f in native for at, e, a in f.ins if e['name'] in ('CALLF', 'CLOS') and a[1] != f.index}
        for f in native:
            # Parameter slot ranges: the union of what native callers pass. A function no native code
            # calls gets the whole range. One that is also entered by the engine checks on entry that
            # its arguments lie in these ranges, and bails otherwise (see gen_wrapper).
            f.pr = [None] * sum(nslots(k) for k in f.params)
            if f.index not in called or f.index in entries:
                f.pr = [x for k in f.params for x in slot_ranges(k)]
            f.rr = None                                         # result slot ranges
            f.folded, f.bigconst = fold_constants(f, jump_targets(f.ins))
            f.safe = set()                                      # instruction positions needing no check
            self.masked_shifts(f)
            # register pairs some comparison relates: the only order facts worth keeping (see close)
            f.cmp_pairs = {(a[1], a[2]) for at, e, a in f.ins if e['name'] in ('EQ', 'LT', 'LE')}
            f.cmp_pairs |= {(y, x) for x, y in f.cmp_pairs}
            lits = {a[1] for at, e, a in f.ins if e['name'] == 'LINT' and isinstance(a[1], int)}
            f.steps = sorted(t for v in lits for t in (v - 1, v, v + 1) if INT64_MIN <= t <= INT64_MAX)

    def run(self):
        for _ in range(200):
            changed = False
            for f in self.native:
                changed |= self.flow(f, final=False)
            if not changed:
                # a cycle of functions only reached from each other (entered by the engine): the
                # first of them starts from the whole range
                for f in self.native:
                    if any(x is None for x in f.pr):
                        f.pr = [x for k in f.params for x in slot_ranges(k)]
                        changed = True
                        break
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
        heads = {}
        states[0] = init
        facts[0] = {}
        work = [0]
        changed = False
        operand = {}               # final: instruction -> the ranges of its operands
        if final:
            f.intervals = {}       # instruction -> the slot ranges of every register before it (facts())
            f.tabcls = {}          # table class (seq_classes root) -> the values its tables hold

        def grow_params(g, vals):
            nonlocal changed
            # the first two growths join plainly (a value that settles in a turn or two keeps its
            # bound); later ones widen, so the fixpoint is reached in few rounds
            new = [ijoin(o, v) for o, v in zip(g.pr, vals)]
            if new != g.pr:
                g.grown = getattr(g, 'grown', 0) + 1
                if g.grown > 2:
                    new = [iwiden(o, v, g.steps) for o, v in zip(g.pr, vals)]
            if self.engine and entered_by_engine(g):
                new = [coarse(x) for x in new]
            if new != g.pr:
                g.pr = new
                changed = True

        while work:
            k = work.pop()
            st = {r: list(v) for r, v in states[k].items()}
            fa = dict(facts[k])
            if final:
                f.intervals[k] = {r: list(v) for r, v in st.items()}
            at, e, a = ins[k]
            n = e['name']
            if rational(n, a, K):
                n = 'Q' + n             # no interval of its own (its slots' ranges), never unchecked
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
                # what the callee sees: each table lent as a borrowed sequence (lend: one slot)
                caps = list(K[a[1]][2]) if n == 'CALL' else []
                args = lent_ranges(caps, pre) + [x for r in a[2] for x in lent_ranges([K[r]], st[r])]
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
            elif n in ('IDX', 'APP'):          # APP: what the platform answers (an app call) is any integer
                res = [FULL]
            if n in ('PUSH', 'SETX') or (n == 'SEQ' and K.get(a[0]) == TAB):
                # the values a native table holds: they choose its width (bytes or int64)
                vals = [a[2]] if n == 'PUSH' else [a[3]] if n == 'SETX' else list(a[1])
                for r in vals if final else ():
                    f.tabvals = ijoin(getattr(f, 'tabvals', None), g1(r) or FULL)
                    root = f.seqroot.get(a[0], a[0])
                    f.tabcls[root] = ijoin(f.tabcls.get(root), g1(r) or FULL)
                res = [FULL, (0, MAX_SEQ)]
            elif n == 'RET':
                if not final:
                    new = list(st[a[0]]) if f.rr is None else [iwiden(o, v, f.steps) for o, v in zip(f.rr, st[a[0]])]
                    if new != f.rr:
                        f.rr = new
                        changed = True
            if k in f.folded:      # computed exactly at translation time (fold_constants)
                res = [(f.folded[k], f.folded[k])]
            d = writes(n, a) if k not in f.deadclear else None
            if d is not None and d in K:
                want = nslots(K[d])
                st[d] = res if res is not None and len(res) == want else slot_ranges(K[d])
                fa = {b: c for b, c in fa.items() if b == 'rel' or (b != d and d not in c[1:])}
                step = self.stepped(n, a, g1, fa.get('rel', frozenset()), d)
                if 'rel' in fa:
                    fa['rel'] = frozenset(t for t in fa['rel'] if d not in t[1:])
                if step:
                    fa['rel'] = fa.get('rel', frozenset()) | step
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
            elif n in ('RET', 'FAIL', 'RAISE'):
                succ = []
            else:
                succ = [(k + 1, st, fa)]
            for s, st2, fa2 in succ:
                if s >= len(ins):
                    continue
                if states[s] is None:
                    states[s], facts[s] = st2, self.close(f, st2, fa2)
                    work.append(s)
                else:
                    # widen at loop heads only, and only after two plain joins there (a value that
                    # settles after a turn or two, such as one kept below a mask, keeps its bound)
                    heads[s] = heads.get(s, 0) + (s <= k)
                    op = (lambda o, v: iwiden(o, v, f.steps)) if s <= k and heads[s] > 2 else ijoin
                    merged = {r: [op(o, v) for o, v in zip(states[s][r], st2[r])] for r in states[s]}
                    mf = {b: c for b, c in facts[s].items() if b != 'rel' and fa2.get(b) == c}
                    # an order fact survives a merge when each side holds it or its ranges imply it
                    r1, r2 = facts[s].get('rel', frozenset()), self.close(f, st2, fa2).get('rel', frozenset())
                    keep = r1 & r2
                    if keep:
                        mf['rel'] = keep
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
                rel = fa.get('rel', frozenset())
                for p_, q_, pr, qr in ((c[1], c[2], x, y), (c[2], c[1], y, x)):
                    if ('LE', p_, q_) in rel:          # p <= q and p != q: p < q
                        fa = dict(fa)
                        fa['rel'] = rel = rel | {('LT', p_, q_)}
                        put(p_, INT64_MIN, qr[1] - 1)
                        put(q_, pr[0] + 1, INT64_MAX)
                x, y = get(c[1]), get(c[2])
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

    def close(self, f, st, fa):
        """fa with the order facts that the ranges in st imply, over the pairs comparisons relate. Every
        stored state is closed this way, so a merge (which keeps what both sides hold) only shrinks."""
        rel = set(fa.get('rel', ()))
        for x, y in f.cmp_pairs:
            rx, ry = st.get(x), st.get(y)
            if rx and ry and len(rx) == 1 and len(ry) == 1 and rx[0] and ry[0]:
                if rx[0][1] <= ry[0][0]:
                    rel.add(('LE', x, y))
                if rx[0][1] < ry[0][0]:
                    rel.add(('LT', x, y))
        if not rel:
            return fa
        fa = dict(fa)
        fa['rel'] = frozenset(rel)
        return fa

    @staticmethod
    def stepped(n, a, g1, rel, d):
        """Order facts about d = x + c (c a known range): a loop counter stepped by 1 below a bound
        stays at most the bound. From x < y and c <= 1: d <= y; from x <= y (x < y) and c <= 0: the same."""
        if n not in ('ADD', 'SUB'):
            return None
        for x, c in ((a[1], a[2]), (a[2], a[1])) if n == 'ADD' else ((a[1], a[2]),):
            cr = g1(c)
            if cr is None:
                continue
            hi = cr[1] if n == 'ADD' else -cr[0]
            out = set()
            for t in rel:
                if t[1] == x and t[2] != d:
                    if t[0] == 'LT' and hi <= 1:
                        out.add(('LE', d, t[2]))
                    if hi <= 0:
                        out.add((t[0], d, t[2]))
            if out:
                return out
        return None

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




def semantic_integer_intervals(f):
    """Conservative intraprocedural mathematical facts before each instruction.

    Reuse the decoded CFG and register definitions. Unlike Ranges, these facts
    assume neither a native entry guard nor successful fixed-width arithmetic.
    Only integer registers are tracked; parameters, calls and unsupported
    transfers start unknown. No branch narrowing or unchecked claims yet.
    """
    from axrepresentation import IntegerInterval
    unknown = IntegerInterval()
    ins = f.ins
    if not ins:
        return {}
    pos = {at: k for k, (at, _, _) in enumerate(ins)}
    regs = {r for r, kind in f.regkind.items() if kind == I}
    states = {0: {r: unknown for r in regs}}
    work = [0]
    while work:
        k = work.pop()
        st = dict(states[k])
        _, e, a = ins[k]
        n = e['name']
        d = writes(n, a)
        if d in regs:
            value = unknown
            if n == 'LINT' and isinstance(a[1], int):
                value = IntegerInterval(a[1], a[1])
            elif n in ('MOVE', 'NEG', 'ADD', 'SUB', 'MUL'):
                x = st.get(a[1], unknown)
                if n == 'MOVE':
                    value = x
                elif n == 'NEG':
                    value = x.neg()
                else:
                    y = st.get(a[2], unknown)
                    value = {'ADD': x.add, 'SUB': x.sub, 'MUL': x.mul}[n](y)
            elif n in ('IDIV', 'MOD'):
                x, y = st.get(a[1], unknown), st.get(a[2], unknown)
                if y.lo == y.hi and y.lo is not None and y.lo != 0:
                    # AXIOM uses Euclidean remainder, including a negative
                    # divisor. Division by zero stays unknown; never turn a
                    # value fact into a proof that a checked operation succeeds.
                    value = x.floor_div(abs(y.lo)) if n == 'IDIV' else x.mod(abs(y.lo))
                    if n == 'IDIV' and y.lo < 0:
                        value = value.neg()
            elif n == 'ISQRT':
                x = st.get(a[1], unknown)
                if x.lo is not None and x.lo >= 0:
                    value = x.isqrt()
            st[d] = value
        for s in successors(ins, k, pos):
            if s >= len(ins):
                continue
            old = states.get(s)
            new = st if old is None else {
                r: (old[r].widen(st[r]) if s <= k else old[r].join(st[r]))
                for r in regs
            }
            if old != new:
                states[s] = dict(new)
                work.append(s)
    return states


def facts(data):
    """The facts of every function a native backend may translate, as plain JSON-ready data."""
    funcs, consts, annex = decode(data)
    native = Analysis(funcs, consts).run()
    Ranges(native, consts).run()
    names = annex.get('names') or []
    out = []
    for f in native:
        regs = {str(r): show(f.regkind[r]) for r in sorted(f.regkind)}
        before = {}
        for k, st in sorted(getattr(f, 'intervals', {}).items()):
            known = {str(r): [list(x) if x is not None else None for x in v]
                     for r, v in sorted(st.items()) if v and any(x is not None and x != FULL for x in v)}
            if known:
                before[str(f.ins[k][0])] = known
        tv = getattr(f, 'tabvals', None)
        semantic = semantic_integer_intervals(f)
        out.append({
            'index': f.index,
            'name': names[f.index] if f.index < len(names) else None,
            'params': [show(k) for k in f.params],
            'result': show(f.ret),
            'param_intervals': [list(r) if r is not None else None for r in getattr(f, 'pr', [])],
            'kinds': regs,
            'semantic_integer_intervals_before': {
                str(f.ins[k][0]): {str(r): [v.lo, v.hi] for r, v in sorted(st.items())
                                   if v.lo is not None or v.hi is not None}
                for k, st in sorted(semantic.items())
            },
            'intervals_before': before,      # bytecode offset -> register -> slot intervals (unbounded left out)
            'table_values': list(tv) if tv is not None else None,
            'table_width': None if tv is None else ('i64' if tv[0] < 0 or tv[1] > 255 else 'u8' if tv[1] > 1 else 'bit'),
            'live_out': {str(f.ins[k][0]): sorted(v) for k, v in enumerate(getattr(f, 'live_out', []) or [])},
            'calls': sorted(call_edges(native).get(f.index, ())),
            'unchecked': sorted(f.ins[k][0] for k in f.safe),   # bytecode offsets proven never to bail
        })
    return out


def main(argv):
    if len(argv) < 2 or argv[1] in ('-h', '--help'):
        print('usage: python3 compiler/axfacts.py prog.axiom [--json]', file=sys.stderr)
        return 2
    data = Path(argv[1]).read_bytes()
    print(json.dumps(facts(data), indent=1, default=str))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
