"""Per-function preparation for bytecode_native.py: the function's instructions after inlining and
cleanup, every register's machine slots, and a home for every slot (a machine register or a stack word).

Instructions are Ins(name, a, safe, mask): the bytecode operands, with jump targets as indices into the
list. `safe` and `mask` carry the interval facts of compiler/axfacts.py (Ranges: this instruction can
never overflow; a shift whose only use is a band with a value >= 0) from the instruction they came from.

1. Inlining. A call of a small function that is not on a call cycle with the caller is replaced by
   the callee's instructions, with its registers renamed. Facts stay valid: axfacts proves each
   callee instruction for every call of it. Callees that make sequences are not inlined (their
   sequences are released when they return; inlined, they would live until the caller returns).
2. Cleanup. `b == true` of a Boolean is b, `b == false` is not b; a register set once by a move of a
   register set once is that register; instructions whose result nobody reads and that cannot fail
   are dropped.
3. Homes. Linear scan over each slot's live interval: a value not live across a call (BL, or the
   arena copy) takes a caller-saved register (x0..x8), a value live across calls a callee-saved one
   (x19..x27); the most used values (by loop depth) win, the rest live in the frame.
"""
import axfacts as F
from direct import need

INLINE_MAX = 64            # callee instructions
GROWTH = 4                 # a function may grow to GROWTH times its size (+ INLINE_MAX)
CALLER = (0, 1, 2, 3, 4, 5, 6, 7, 8)
CALLEE = (19, 20, 21, 22, 23, 24, 25, 26, 27)
JUMPS = ('JMP', 'JF', 'JT', 'JEMPTY')
PURE = {'LINT', 'LBOOL', 'MOVE', 'NOT', 'EQ', 'LT', 'LE', 'BAND', 'BOR', 'BXOR', 'GET', 'REC', 'CLOS',
        'SLOTS', 'LEN', 'EVEN', 'ASI', 'RANGE_EMPTY', 'BIC', 'NE', 'IDXU', 'LTXT', 'ENC'}
SAFE_PURE = {'ADD', 'SUB', 'MUL', 'NEG', 'SHL', 'SHR'}       # pure when proven unable to overflow


class Ins:
    __slots__ = ('name', 'a', 'safe', 'mask')

    def __init__(self, name, a, safe=False, mask=False):
        self.name, self.a, self.safe, self.mask = name, list(a), safe, mask

    def __repr__(self):
        return f'{self.name} {self.a}{" safe" if self.safe else ""}'


def holds_arena(k):
    """A value of kind k may point into the arena: a sequence built here or a table."""
    return k is not None and (F.has_stk(k) or F.has_kind(k, F.TAB))


QOPS = {'QADD', 'QSUB', 'QMUL', 'QDIV', 'QLT', 'QLE', 'QEQ', 'QNEG', 'QASI', 'QENC'}


def reads(i):
    if i.name in QOPS:                       # rationals (axfacts.Q): d, operands (QENC: d, form, value)
        return [i.a[2]] if i.name == 'QENC' else list(i.a[1:])
    if i.name == 'FPUSH':
        return list(i.a[0])
    if i.name in ('FPOP', 'JEMPTY'):
        return []
    if i.name in ('BIC', 'NE'):
        return [i.a[1], i.a[2]]
    if i.name in ('RELEASE', 'REF', 'UNREF'):
        return [i.a[0]]
    if i.name == 'MARK':
        return []
    if i.name == 'COMPACT':
        return [i.a[0], i.a[1]]
    if i.name == 'SLOTS':
        return [i.a[1]]
    if i.name == 'RET' and isinstance(i.a[0], list):
        return list(i.a[0])
    if i.name == 'CALLR':
        return list(i.a[2])
    if i.name == 'IDXC':
        return [i.a[0], i.a[1]]
    if i.name == 'GPU':
        return [i.a[3], i.a[4]] + list(i.a[5]) + list(i.a[6])
    if i.name == 'GPUGET':
        return [i.a[1], i.a[2]]
    if i.name == 'TRYOK':
        return []
    return [r for r, _ in F.reads('IDX' if i.name == 'IDXU' else i.name, i.a)]


def defs(i):
    """The registers i sets (after scalar replacement a call sets one per value of its result)."""
    if i.name in ('SLOTS', 'MARK', 'BIC'):
        return [i.a[0]]
    if i.name in ('RELEASE', 'REF', 'UNREF'):
        return []
    if i.name == 'COMPACT':
        return [i.a[1]]
    if i.name == 'IDXC':
        return []
    if i.name in ('CALLR', 'FPOP'):
        return list(i.a[0])
    if i.name in ('FPUSH', 'JEMPTY'):
        return []
    if i.name in ('GPU', 'TRYOK'):
        return [i.a[0], i.a[1]]
    w = F.writes('IDX' if i.name == 'IDXU' else i.name, i.a)
    return [] if w is None else list(w) if isinstance(w, list) else [w]


def rename(i, reg, tgt):
    """A copy of i with registers mapped by reg() and jump targets by tgt()."""
    n, a = i.name, i.a

    def regs(x):
        return [reg(y) for y in x] if isinstance(x, list) else reg(x)
    if n in ('LINT', 'LBOOL', 'LTXT'):
        b = [reg(a[0]), a[1]]
    elif n in ('ENC', 'QENC'):              # d, form, value
        b = [reg(a[0]), a[1], reg(a[2])]
    elif n in ('JMP', 'JEMPTY'):
        b = [tgt(a[0])]
    elif n in ('FPUSH', 'FPOP'):
        b = [[reg(r) for r in a[0]]]
    elif n in ('JF', 'JT'):
        b = [reg(a[0]), tgt(a[1])]
    elif n in ('CALLF', 'CLOS', 'CALLR', 'APP'):
        b = [regs(a[0]), a[1], [reg(r) for r in a[2]]] + list(a[3:])    # CALLF ..., 'try': see TRYOK
    elif n == 'CALL':
        b = [reg(a[0]), reg(a[1]), [reg(r) for r in a[2]]]
    elif n == 'REC':
        b = [reg(a[0]), [(c, reg(r)) for c, r in a[1]]]
    elif n == 'GET':
        b = [reg(a[0]), reg(a[1]), a[2]]
    elif n == 'SLOTS':
        b = [reg(a[0]), reg(a[1]), a[2]]
    elif n == 'RET':
        b = [regs(a[0])]
    elif n == 'FAIL':
        b = list(a)
    elif n == 'SEQ':
        b = [reg(a[0]), [reg(r) for r in a[1]]]
    elif n == 'GPU':                        # ok, value, site number, range, count, captured values, lists
        b = [reg(a[0]), reg(a[1]), a[2], reg(a[3]), reg(a[4]), [reg(r) for r in a[5]], [reg(r) for r in a[6]]]
    elif n == 'GPUGET':                     # value, results address, index, width in bits
        b = [reg(a[0]), reg(a[1]), reg(a[2]), a[3]]
    else:                                   # d, operands...: every operand a register
        b = [reg(x) for x in a]
    return Ins(n, b, i.safe, i.mask)


def from_bytecode(f):
    pos = {at: k for k, (at, e, a) in enumerate(f.ins)}
    out = []
    origins = F.table_origins(f)
    live = F.liveness(f)
    for k, (at, e, a) in enumerate(f.ins):
        safe = k in f.safe
        if e['name'] in ('PUSH', 'SETX'):
            d, x = a[:2]
            mine = origins.get(x, set())
            safe = bool(mine) and not any(
                r != d and F.has_kind(f.regkind.get(r), F.TAB)
                and (not origins.get(r) or origins[r] & mine)
                for r in live[k])
        name = 'Q' + e['name'] if F.rational(e['name'], a, f.regkind) else e['name']
        if name == 'CALLF' and k + 1 < len(f.ins) and f.ins[k + 1][1]['name'] == 'TRYOK':
            a = list(a) + ['try']      # a call whose failure lands at the TRYOK after it (axfacts.try_calls)
        elif name == 'TRYOK':
            a = [a[0], f.ins[k + 1][2][0]]  # ok, and the failure's code (TRYCODE's register)
        elif name == 'TRYCODE':
            name, a = 'MOVE', [a[0], a[0]]  # set by TRYOK: nothing left to do here
        i = Ins(name, a, safe and name == e['name'], k in getattr(f, 'mask_cand', {}))
        if e['name'] != 'LINT' and k in getattr(f, 'folded', {}):
            i = Ins('LINT', [a[0], f.folded[k]])        # arithmetic of constants, computed exactly
        elif k in getattr(f, 'bigconst', {}):
            i = Ins('LINT', [a[0], 0])                  # beyond int64, read only by folded ones: unused
        out.append(rename(i, lambda r: r, lambda t: pos[t]))
    return out


def successors(code, k):
    i = code[k]
    if i.name == 'JMP':
        return [i.a[0]]
    if i.name in ('JF', 'JT'):
        return [k + 1, i.a[1]]
    if i.name == 'JEMPTY':
        return [k + 1, i.a[0]]
    if i.name in ('RET', 'FAIL', 'RAISE'):
        return []
    return [k + 1]


def liveness(code):
    succ = [successors(code, k) for k in range(len(code))]
    use = [set(reads(i)) for i in code]
    dfn = [set(defs(i)) for i in code]
    live_in = [set() for _ in code]
    live_out = [set() for _ in code]
    changed = True
    while changed:
        changed = False
        for k in reversed(range(len(code))):
            out = set().union(*(live_in[s] for s in succ[k])) if succ[k] else set()
            inn = use[k] | (out - dfn[k])
            if out != live_out[k] or inn != live_in[k]:
                live_out[k], live_in[k] = out, inn
                changed = True
    return live_in, live_out


def compact(code, keep):
    """The instructions with keep[k], jump targets moved to the next kept instruction."""
    new = {}
    n = 0
    for k in range(len(code)):
        new[k] = n
        n += keep[k]
    new[len(code)] = n
    out = []
    for k, i in enumerate(code):
        if keep[k]:
            out.append(rename(i, lambda r: r, lambda t: new[t]))
    return out


class Lowered:
    """The function as compiled: code, kinds, slots, flag slots, homes and frame."""

    def __init__(self, f, by_index, inline_ok, sccs, kinds_of, consts):
        self.f, self.consts = f, consts
        self.K = kinds_of(f)
        self.flagged = {r for r in f.need_def if r >= f.nparams}
        self.code = from_bytecode(f)
        self.nreg = max([f.nregs] + [r + 1 for r in self.K if isinstance(r, int)])
        for sid, site in sorted(getattr(f, 'gpu_sites', ()), key=lambda x: -x[1].loop[0]):
            self.gpu_site(sid, site)
        self.by_index = by_index
        self.inline(by_index, inline_ok, sccs, kinds_of)
        self.scalar_replace()
        self.cleanup()
        self.resume = None
        # Table lifetimes are not yet modeled by the stack-sequence loop and
        # recursion reclamation passes. Keep them out of those passes.
        if any(F.has_kind(k, F.TAB) or F.has_kind(k, F.SEQK) for k in self.K.values()):
            self.invariant = set()
            self.loopstack = False
            self.table_compact()                # before rotate: it needs a loop's jump back to its head
            for _ in range(16):                 # every loop, one at a time
                if not self.rotate():
                    break
                self.cleanup()
            for _ in range(4):
                if not (self.fold_branches() | self.drop_dead()):
                    break
            if self.prove_bounds():
                self.cleanup()
            return
        for _ in range(16):                     # every loop, one at a time
            if not self.rotate():
                break
            self.cleanup()
        self.invariant = self.recursion_invariants()
        self.self_inline()
        self.loop_release()
        if self.count_down() | self.arena_marks():
            self.cleanup()
        self.loopstack = False
        self.recursion_loop()
        self.arena_marks()
        self.arena_checked = True
        for _ in range(4):
            if not (self.fold_branches() | self.drop_dead()):
                break
        if self.prove_bounds():
            self.cleanup()

    def gpu_site(self, sid, site):
        """A loop core/gpu/kernel.py found (map or fold over a range) gets a GPU path in front of it:
            GPU ok, v <- site(range, count, captured values)
            JF ok -> the loop as it was (the CPU path: also taken whenever the GPU declines)
            fold:  s = s OP v; jump past the loop
            map:   for i in 0..n-1: out ++= results[i]   (the loop's own counter, list and append)
        The GPU path gives exactly the loop's result (core/gpu/README.md), so nothing after the loop
        can tell which path ran."""
        code = self.code
        h, k = site.loop
        lt, idx, last, inc = code[h], code[h + 2], code[k - 2], code[k - 1]
        i, n = lt.a[1], lt.a[2]
        xs = idx.a[1]
        end = k + 1

        def new(kind):
            r = self.nreg
            self.nreg += 1
            self.K[r] = kind
            return r
        ok, v = new(F.B), new(F.I)
        filt = site.kind == 'map' and site.keep is not None
        if site.kind == 'repeat':
            return self.gpu_repeat(sid, site)
        m = 13 if filt else 8 if site.kind == 'map' else 6 if site.fold_op in ('MAX', 'MIN') else 4
        block = [Ins('GPU', [ok, v, sid, xs, n, list(site.caps), list(site.tables)]), Ins('JF', [ok, h + m])]
        if site.kind == 'fold' and site.fold_op in ('MAX', 'MIN'):
            s = last.a[0]
            t = new(F.B)
            less = [t, s, v] if site.fold_op == 'MAX' else [t, v, s]   # take v when it wins
            block += [Ins('LT', less), Ins('JF', [t, end + m]), Ins('MOVE', [s, v]), Ins('JMP', [end + m])]
        elif site.kind == 'fold':
            s = last.a[0]
            block += [Ins(site.fold_op, [s, s, v]), Ins('JMP', [end + m])]
        elif filt:     # results are (value, kept) pairs: append the kept values, in order
            t, x, j, j1, kk, sk = new(F.B), new(F.I), new(F.I), new(F.I), new(F.I), new(F.B)
            out, one = last.a[0], inc.a[2]
            block += [Ins('LT', [t, i, n]), Ins('JF', [t, end + m]),
                      Ins('ADD', [j, i, i]), Ins('ADD', [j1, j, one]),
                      Ins('GPUGET', [kk, v, j1, site.width]), Ins('EVEN', [sk, kk]), Ins('JT', [sk, h + 11]),
                      Ins('GPUGET', [x, v, j, site.width]), Ins('PUSH', [out, out, x], last.safe, last.mask),
                      Ins('ADD', [i, i, one], inc.safe), Ins('JMP', [h + 2])]
        else:
            t, x = new(F.B), new(F.I)
            out = last.a[0]
            block += [Ins('LT', [t, i, n]), Ins('JF', [t, end + m]),
                      Ins('GPUGET', [x, v, i, site.width]), Ins('PUSH', [out, out, x], last.safe, last.mask),
                      Ins('ADD', [i, i, inc.a[2]], inc.safe), Ins('JMP', [h + 2])]
        shifted = [rename(x, lambda r: r, lambda tg: tg + m if tg >= h else tg) for x in code]
        self.code = shifted[:h] + block + shifted[h:]

    def gpu_repeat(self, sid, site):
        """fold(s, a..b, (s, t) -> step(s)) with a GPU path: every step runs on the GPU, and the list
        comes back once:
            GPU ok, v <- site(steps, captured values, s); JF ok -> the fold as it was
            out = []; for i in 0..len(s)-1: out ++= v[i]; s = out; jump past the fold"""
        code = self.code
        h, k = site.loop
        lt, last = code[h], code[k - 2]
        n, s, xs = lt.a[2], last.a[0], code[h + 2].a[1]
        end = k + 1
        m = 14

        def new(kind):
            r = self.nreg
            self.nreg += 1
            self.K[r] = kind
            return r
        ok, v, cnt, out, i, one, t, x = (new(kd) for kd in (F.B, F.I, F.I, self.K[s], F.I, F.I, F.B, F.I))
        block = [Ins('GPU', [ok, v, sid, xs, n, list(site.caps), [s]]), Ins('JF', [ok, h + m]),
                 Ins('LEN', [cnt, s]), Ins('SEQ', [out, []]), Ins('LINT', [i, 0]), Ins('LINT', [one, 1]),
                 Ins('LT', [t, i, cnt]), Ins('JF', [t, h + 12]),
                 Ins('GPUGET', [x, v, i, site.width]), Ins('PUSH', [out, out, x]),
                 Ins('ADD', [i, i, one], True), Ins('JMP', [h + 6]),
                 Ins('MOVE', [s, out]), Ins('JMP', [end + m])]
        shifted = [rename(y, lambda r: r, lambda tg: tg + m if tg >= h else tg) for y in code]
        self.code = shifted[:h] + block + shifted[h:]

    def borrowable(self):
        """Positions (in param_regs) of the sequence parameters this function only reads: the caller
        keeps its reference for the call and the function counts nothing for them, as the engine's
        callee does not own the frame slots it was handed. Only plain bodies (no resumed or pushed
        levels, no self-entry) and parameters never set again."""
        code = self.code
        if self.resume or any(i.name in ('CALLR', 'FPUSH', 'FPOP', 'JEMPTY') for i in code):
            return frozenset()
        set_ = {r for i in code for r in defs(i)}
        return frozenset(q for q, r in enumerate(self.param_regs)
                         if self.K.get(r) == F.STK and r not in set_ and r not in self.invariant)

    # ---- ownership: the engine's reference counts, placed by liveness
    def ownership(self, mine=frozenset(), lent=lambda f: frozenset()):
        """Every sequence or table value (owned_kind) is one object, freed when its last reference goes,
        as the engine frees its objects. Each register holding one owns one reference. An instruction
        that hands a value on (consumed: a move, a call's sequence argument, the list xs of xs ++ ys or
        of a write, a return, a pushed level) takes that register's reference; where the register is
        still read afterwards (or is handed on twice) an INC first makes the extra reference. Where a
        register's value is read for the last time, or is made and never read, or stops being live on
        one branch, a DEC drops it (DEC of the last reference frees the object). Arena marks of the
        older passes are dropped: no memory is given back by position any more."""
        if not getattr(self, 'arena_checked', False):
            # CAT.safe means "nothing made after xs is alive" only where arena_marks proved it
            self.code = [Ins('CAT', i.a) if i.name == 'CAT' else i for i in self.code]
        code = [i for i in self.code if i.name not in ('MARK', 'RELEASE', 'COMPACT')]
        keep = [i.name not in ('MARK', 'RELEASE', 'COMPACT') for i in self.code]
        if not all(keep):
            code = compact(self.code, keep)
            if self.resume:
                self.resume = (sum(keep[:self.resume[0]]), self.resume[1])
        K = self.K
        live_in, live_out = liveness(code)
        B = {self.param_regs[q] for q in mine}     # borrowed: the caller's reference, never dropped here
        own = lambda rs: [r for r in rs if owned_kind(K.get(r)) and r not in B]
        # definitely set registers (forward must): a DEC must never see an unset register
        n = len(code)
        allregs = set(own(K.keys()))
        setin = [None] * n
        entry = set(self.param_regs)
        if self.resume:
            entry |= set(self.resume[1])
        setin[0] = entry
        preds = [[] for _ in code]
        for k in range(n):
            for s_ in successors(code, k):
                if s_ < n:
                    preds[s_].append(k)
        changed = True
        while changed:
            changed = False
            for k in range(n):
                if k == 0 or (self.resume and k == self.resume[0]):
                    inn = entry if k == 0 else entry
                    if k and preds[k]:
                        inn = entry & set.intersection(*[(setin[p] or allregs) | set(defs(code[p])) for p in preds[k]])
                elif preds[k]:
                    inn = set.intersection(*[(setin[p] if setin[p] is not None else allregs) | set(defs(code[p]))
                                              for p in preds[k]])
                else:
                    inn = allregs
                if inn != setin[k]:
                    setin[k] = inn
                    changed = True
        before, after, edge = {}, {}, {}
        # [v...] only appended by the CAT right after it: no object is made (bytecode_native writes the
        # items straight into the result), so it is neither counted nor dropped (SEQ.mask marks it)
        targets = {i.a[-1] for i in code if i.name in JUMPS}
        if self.resume:
            targets.add(self.resume[0])
        fused = set()
        for k in range(n - 1):
            i, j = code[k], code[k + 1]
            r = i.a[0]
            if (i.name == 'SEQ' and j.name == 'CAT' and K.get(r) == F.STK and j.a[2] == r and j.a[1] != r
                    and k + 1 not in targets and r not in self.flagged
                    and not any(q not in (k, k + 1) and (r in reads(x) or r in defs(x)) for q, x in enumerate(code))):
                fused.add(k)
                code[k] = Ins('SEQ', i.a, i.safe, True)

        def dec(r, k):
            need(r in (setin[k] or set()) | set(defs(code[k])), f'ownership: {r} may be unset at {k}')
            return Ins('UNREF', [r])
        for k, i in enumerate(code):
            if k in fused:
                before[k], after[k] = [], []
                continue
            C = consumed(i, K, lent)
            d = set(defs(i))
            b, af = [], []

            clash = [r for r in set(own(reads(i))) if r not in C and r in d]
            ren = {}
            if clash and i.name in ('CALLF', 'CALLR'):
                # t = f(t) with t lent: the old t stays referenced by a fresh register until the call returns
                for r in clash:
                    t = self.nreg
                    self.nreg += 1
                    K[t] = K[r]
                    ren[r] = t
                    b.append(Ins('MOVE', [t, r]))
                i = code[k] = Ins(i.name, [i.a[0], i.a[1], [ren.get(r, r) for r in i.a[2]]], i.safe, i.mask)
                for r, t in ren.items():
                    live_out[k] = set(live_out[k])
                    setin[k] = (setin[k] or set()) | {t}
                    af.append(Ins('UNREF', [t]))
            for r in set(C):
                extra = (C.count(r) if r in B else
                         C.count(r) - 1 + (1 if r in live_out[k] and r not in d else 0))
                b += [Ins('REF', [r])] * extra
            for r in set(own(reads(i))):
                if r in C or r in ren.values() or (k - 1 in fused and r == code[k - 1].a[0]):
                    continue
                need(r not in d, f'ownership: {r} read and set by {i}')
                if r not in live_out[k]:
                    af.append(dec(r, k))
            for r in own(list(d)):
                if r not in live_out[k]:
                    af.append(Ins('UNREF', [r]))
            if i.name in JUMPS:
                need(not af, 'ownership: a jump releases')
                for s_ in successors(code, k):
                    gone = [r for r in own(live_out[k]) if r not in live_in[s_]]
                    if gone:
                        edge[(k, s_)] = [dec(r, k) for r in sorted(gone)]
            if k - 1 in fused:
                before[k - 1], b = b, []
            before[k], after[k] = b, af
        out, start, tramp = [], {}, []
        for k, i in enumerate(code):
            start[k] = len(out)
            out += [(x, None) for x in before[k]]
            if i.name in JUMPS and (k, i.a[-1]) in edge:
                tramp.append((k, i.a[-1]))
                out.append((i, ('tramp', len(tramp) - 1)))
            else:
                out.append((i, None))
            out += [(x, None) for x in after[k]]
            if i.name in ('JF', 'JT', 'JEMPTY') and (k, k + 1) in edge:
                out += [(x, None) for x in edge[(k, k + 1)]]
        start[n] = len(out)
        tstart = []
        for (k, t) in tramp:
            tstart.append(len(out))
            out += [(x, None) for x in edge[(k, t)]]
            out.append((Ins('JMP', [t]), 'orig'))
        res = []
        for idx, (i, tag) in enumerate(out):
            if tag is None:
                res.append(rename(i, lambda r: r, lambda t: start[t]))
            elif tag == 'orig':
                res.append(rename(i, lambda r: r, lambda t: start[t]))
            else:
                res.append(rename(i, lambda r: r, lambda t: tstart[tag[1]]))
        self.code = res
        if self.resume:
            self.resume = (start[self.resume[0]], self.resume[1])

    # ---- 1. inlining
    def inline(self, by_index, inline_ok, sccs, kinds_of):
        budget = GROWTH * len(self.code) + INLINE_MAX
        for _ in range(3):                       # callees inlined into inlined code, three levels
            out, start, bodies = [], {}, []
            for k, i in enumerate(self.code):
                start[k] = len(out)
                t = i.a[1] if i.name == 'CALLF' else self.K[i.a[1]][1] if i.name == 'CALL' else None
                if i.name == 'CALLF' and len(i.a) > 3:
                    t = None                     # a try call stays a call: its failure lands after it
                g = by_index.get(t) if t is not None else None
                args = None
                if (g is not None and inline_ok(g) and t != self.f.index
                        and len(self.code) + len(out) - k + 2 * len(g.ins) <= budget):
                    gk = kinds_of(g)
                    if gk['ret'] == self.K.get(i.a[0]):
                        args = self.call_args(i, g)
                if args is None:
                    out.append(rename(i, lambda r: r, lambda t: ('O', t)))
                    continue
                body, gk, used = self.callee_code(g, gk)
                base = self.nreg
                self.nreg += used
                mark = None
                if inline_ok(g) == 'mark':
                    # the callee's sequences die when it returns: keep that, with the arena's top saved
                    # before its body and put back on every way out
                    mark = self.nreg
                    self.nreg += 1
                    self.K[mark] = F.I
                for r, kk in gk.items():
                    if isinstance(r, int):
                        self.K[base + r] = kk
                out.extend(args(base))
                if mark is not None:
                    out.append(Ins('MARK', [mark]))
                bid = len(bodies)
                where = []
                for b in body:
                    where.append(len(out))
                    if b.name == 'RET':
                        out.append(Ins('MOVE', [i.a[0], base + b.a[0]]))
                        if mark is not None:
                            out.append(Ins('RELEASE', [mark]))
                        out.append(Ins('JMP', [('O', k + 1)]))
                    else:
                        out.append(rename(b, lambda r: base + r, lambda t: ('I', bid, t)))
                bodies.append(where)
            if not bodies:
                break
            start[len(self.code)] = len(out)

            def resolve(t):
                return start[t[1]] if t[0] == 'O' else bodies[t[1]][t[2]]
            self.code = [rename(x, lambda r: r, resolve) for x in out]

    def callee_code(self, g, gk):
        """A callee's code for inlining, with its GPU paths (gpu_site), its kinds and its register count."""
        class Body:
            pass
        b = Body()
        b.code, b.K = from_bytecode(g), dict(gk)
        b.nreg = max([g.nregs] + [r + 1 for r in gk if isinstance(r, int)])
        b.gpu_repeat = lambda sid, site: Lowered.gpu_repeat(b, sid, site)
        for sid, site in sorted(getattr(g, 'gpu_sites', ()), key=lambda x: -x[1].loop[0]):
            Lowered.gpu_site(b, sid, site)
        return b.code, b.K, b.nreg

    def call_args(self, i, g):
        """Moves of the call's values into the callee's parameter registers, or None if kinds differ."""
        K = self.K
        if i.name == 'CALLF':
            regs = i.a[2]
            if len(regs) != g.nparams or any(K.get(r) != g.params[p] for p, r in enumerate(regs)):
                return None
            return lambda base: [Ins('MOVE', [base + p, r]) for p, r in enumerate(regs)]
        clo = K[i.a[1]]
        caps = list(clo[2])
        regs = i.a[2]
        if len(caps) + len(regs) != g.nparams:
            return None
        if any(caps[p] != g.params[p] for p in range(len(caps))):
            return None
        if any(K.get(r) != g.params[len(caps) + p] for p, r in enumerate(regs)):
            return None

        def moves(base):
            out = []
            for p, ck in enumerate(caps):
                out.append(Ins('SLOTS', [base + p, i.a[1], p]))      # capture p of the closure
            out += [Ins('MOVE', [base + len(caps) + p, r]) for p, r in enumerate(regs)]
            return out
        return moves

    # ---- scalar replacement: records and closures become their values, one register each
    def scalar_replace(self):
        K = self.K
        leaves = {}

        def parts(k):
            return [v for _, v in k[1]] if k[0] == 'rec' else list(k[2])

        def expand(r, k):
            if isinstance(k, tuple) and k[0] in ('rec', 'clo'):
                out = []
                for pk in parts(k):
                    q = self.nreg
                    self.nreg += 1
                    out += expand(q, pk)
                return out
            newK[r] = k
            return [r]

        def width(k):
            return sum(width(v) for v in parts(k)) if isinstance(k, tuple) and k[0] in ('rec', 'clo') else 1
        newK = {}
        for r in sorted(x for x in K if isinstance(x, int)):
            leaves[r] = expand(r, K[r])
        newK['ret'] = K['ret']

        def L(r):
            return leaves.get(r, [r])

        def moves(ds, ss):
            return [Ins('MOVE', [d, s]) for d, s in zip(ds, ss)]
        out, start = [], {}
        for k, i in enumerate(self.code):
            start[k] = len(out)
            n, a = i.name, i.a
            if n == 'MOVE':
                out += moves(L(a[0]), L(a[1]))
            elif n == 'REC':
                src = {self.consts[c]: r for c, r in a[1]}
                out += moves(L(a[0]), [x for name, _ in K[a[0]][1] for x in L(src[name])])
            elif n == 'GET':
                off = 0
                for name, v in K[a[1]][1]:
                    if name == self.consts[a[2]]:
                        break
                    off += width(v)
                out += moves(L(a[0]), L(a[1])[off:off + len(L(a[0]))])
            elif n == 'CLOS':
                out += moves(L(a[0]), [x for r in a[2] for x in L(r)])
            elif n == 'SLOTS':
                caps = K[a[1]][2]
                off = sum(width(v) for v in caps[:a[2]])
                out += moves(L(a[0]), L(a[1])[off:off + len(L(a[0]))])
            elif n == 'CALLF':
                out.append(Ins('CALLF', [L(a[0]), a[1], [x for r in a[2] for x in L(r)]] + a[3:], i.safe, i.mask))
            elif n == 'APP':                       # an app call: integers in, one integer out, like a call
                out.append(Ins('APP', [L(a[0]), a[1], [x for r in a[2] for x in L(r)]]))
            elif n == 'CALL':                      # a closure of a known function: its captures, then the arguments
                out.append(Ins('CALLF', [L(a[0]), K[a[1]][1], L(a[1]) + [x for r in a[2] for x in L(r)]]))
            elif n == 'RET':
                out.append(Ins('RET', [L(a[0])]))
            elif n == 'EQ' and len(L(a[1])) > 1:
                ts = []
                for x, y in zip(L(a[1]), L(a[2])):
                    t = self.nreg
                    self.nreg += 1
                    newK[t] = F.B
                    out.append(Ins('EQ', [t, x, y]))
                    ts.append(t)
                acc = ts[0]
                for t in ts[1:]:
                    u = self.nreg
                    self.nreg += 1
                    newK[u] = F.B
                    out.append(Ins('BAND', [u, acc, t]))
                    acc = u
                out.append(Ins('MOVE', [L(a[0])[0], acc]))
            else:
                out.append(i)
        start[len(self.code)] = len(out)
        self.code = [rename(x, lambda r: r, lambda t: start[t]) for x in out]
        self.flagged = {x for r in self.flagged for x in leaves[r]}
        self.param_regs = [x for p in range(self.f.nparams) for x in leaves.get(p, [])]
        self.K = newK

    # ---- 2. cleanup
    def cleanup(self):
        self.params_set = set(self.param_regs)
        for _ in range(12):
            if not (self.fold_constants() | self.selects() | self.local_cse() | self.branch_nots() | self.not_compares() | self.bool_compares() | self.forward_moves() | self.backward_moves()
                    | self.thread_jumps() | self.invert_jumps()
                    | self.drop_dead() | self.prove_defined()):
                break

    # ---- 3. loops and recursion
    def rotate(self):
        """A loop's tests at its head (literals, comparisons, conditional jumps out) are repeated at
        its end instead of jumping back to them: one jump less per turn, and the first turn's tests
        stand before the loop, in straight-line code (which self_inline can copy)."""
        code = self.code
        for j, i in enumerate(code):
            if i.name != 'JMP' or i.a[0] > j:
                continue
            h = i.a[0]
            b = h
            last = None
            while b < len(code) and b - h < 10 and code[b].name in ('LINT', 'LBOOL', 'EQ', 'LT', 'LE', 'NOT', 'JF', 'JT'):
                if code[b].name in ('JF', 'JT'):
                    last = b
                b += 1
            if last is None or last >= j:
                continue
            b = last + 1
            head = code[h:b]
            # registers the head sets and only the head reads: the copy gets its own
            local = {}
            inside = set()
            for x in head:
                inside |= set(defs(x))
            for r in sorted(inside):
                if all(r not in reads(x) and r not in defs(x) for q, x in enumerate(code) if not h <= q < b):
                    if r not in self.flagged and r not in self.params_set:
                        local[r] = self.nreg
                        self.K[self.nreg] = self.K[r]
                        self.nreg += 1
            copy = [rename(x, lambda r: local.get(r, r), lambda t: t) for x in head] + [Ins('JMP', [b])]
            out, new = [], {}
            for k, x in enumerate(code):
                new[k] = len(out)
                if k == j:
                    out += [('copy', x) for x in copy]
                else:
                    out.append(('orig', x))
            new[len(code)] = len(out)
            self.code = [rename(x, lambda r: r, lambda t: new[t]) for _, x in out]
            return True
        return False

    def recursion_invariants(self):
        """Parameters every self-call passes on unchanged (and the function never sets): the same value
        in every frame of the recursion, so it lives in one global word instead of a register saved,
        restored and passed at every level (bytecode_native: the entry stores it, self-calls skip it)."""
        me = self.f.index
        sites = [i for i in self.code if i.name == 'CALLF' and i.a[1] == me]
        if not sites or self.flagged:
            return set()
        d = self.defs()
        out = set()
        for q, p in enumerate(self.param_regs):
            if d.get(p) or self.K.get(p) not in (F.I, F.B):
                continue
            if all(len(i.a[2]) == len(self.param_regs) and i.a[2][q] == p for i in sites):
                out.add(p)
        return out

    def self_inline(self):
        """A recursive call's first steps, up to the loop that does the work, copied into the caller:
        a call that ends there (a leaf, a dead end) is no call at all. Where the copy reaches that loop,
        the callee is entered right at it (its resume entry), with the values live there, so nothing is
        done twice."""
        code, me = self.code, self.f.index
        if self.flagged or not any(i.name == 'CALLF' and i.a[1] == me for i in code):
            return
        if F.has_stk(self.K['ret']) or F.has_kind(self.K['ret'], F.TAB):
            return                       # the result may hold the callee's sequences: keep them its own
        heads = sorted({i.a[-1] for k, i in enumerate(code) if i.name in JUMPS and i.a[-1] <= k})
        for b in heads:
            region, work, ok = set(), [0], b > 0
            while work and ok:
                k = work.pop()
                if k in region:
                    continue
                if k >= len(code) or code[k].name == 'CALLR' or len(region) > 80:
                    ok = False
                    break
                region.add(k)
                for t in successors(code, k):
                    if t == b:
                        continue
                    if t <= k:
                        ok = False
                    work.append(t)
            if ok and any(code[k].name == 'RET' for k in region):
                break
        else:
            return
        live_in, _ = liveness(code)
        live = sorted(live_in[b])
        regs = sorted({r for k in region for r in reads(code[k]) + defs(code[k])} | set(live) | set(self.param_regs))
        order = sorted(region)
        heavy = any(code[k].name in ('SEQ', 'CAT', 'CALLF', 'CALL', 'MARK') for k in region)
        out, new = [], {}                 # out: (instruction, its copy's context or None)
        for k, i in enumerate(code):
            new[k] = len(out)
            if not (i.name == 'CALLF' and i.a[1] == me and len(i.a[2]) == len(self.param_regs)):
                out.append((i, None))
                continue
            ren = {}
            for r in regs:
                if r in self.invariant:
                    ren[r] = r                # the same value in the copy: read where it lives
                    continue
                ren[r] = self.nreg
                self.K[self.nreg] = self.K[r]
                self.nreg += 1
            body = [Ins('MOVE', [ren[p], x]) for p, x in zip(self.param_regs, i.a[2]) if ren[p] != x]
            mark = None
            if heavy:
                # sequences the copy makes die where the callee would have returned
                mark = self.nreg
                self.K[mark] = F.I
                self.nreg += 1
                body.append(Ins('MARK', [mark]))
            at = {}
            for idx, q in enumerate(order):
                at[q] = len(body)
                x = code[q]
                if x.name == 'RET':
                    body += [Ins('MOVE', [dd, ren[rr]]) for dd, rr in zip(i.a[0], x.a[0])]
                    if mark is not None:
                        body.append(Ins('RELEASE', [mark]))
                    body.append(Ins('JMP', [('after',)]))
                    continue
                body.append(rename(x, lambda r: ren[r], lambda t: ('at', t)))
                if x.name not in ('JMP', 'FAIL', 'RAISE') and (idx + 1 == len(order) or order[idx + 1] != q + 1):
                    body.append(Ins('JMP', [('at', q + 1)]))
            stub = len(body)
            body.append(Ins('CALLR', [list(i.a[0]), me, [ren[r] for r in live]]))
            if mark is not None:
                body.append(Ins('RELEASE', [mark]))
            body.append(Ins('JMP', [('after',)]))
            ctx = {'start': len(out), 'at': at, 'stub': stub, 'after': k + 1}
            out += [(x, ctx) for x in body]
        new[len(code)] = len(out)

        def resolve(x, ctx):
            def tgt(t):
                if ctx is None:
                    return new[t]
                if t == ('after',):
                    return new[ctx['after']]
                return ctx['start'] + (ctx['stub'] if t[1] == b else ctx['at'][t[1]])
            return rename(x, lambda r: r, tgt)
        self.code = [resolve(x, ctx) for x, ctx in out]
        self.resume = (new[b], live)

    def recursion_loop(self):
        """The recursion as a loop: where the copy (self_inline) would enter the callee at its loop,
        the values still needed after the call are pushed on the machine stack and the code jumps to
        that loop with the callee's values; a return pops them back and goes on after the call, or
        returns for real when nothing is pushed. No call, no frame, no saved registers per level:
        every value can sit in any register. (bytecode_native: frame slots are addressed from x29.)"""
        code = self.code
        if not self.resume or self.flagged:
            return
        sites = [k for k, i in enumerate(code) if i.name == 'CALLR']
        if len(sites) != 1 or any(i.name == 'CALLF' and i.a[1] == self.f.index for i in code):
            return
        for i in code:
            if i.name in ('CALLF', 'CALL'):
                if sum(F.nslots(self.K[r]) for r in i.a[2]) + (F.nslots(self.K[i.a[1]]) if i.name == 'CALL' else 0) > 8:
                    return
        if sum(F.nslots(self.K[r]) for r in code[sites[0]].a[0]) > 8:
            return
        allocating = any(i.name in ('SEQ', 'CAT', 'CALLF', 'CALL') for i in code)
        m0 = None
        if allocating:
            # each level's arena space goes back where it returns: the top marked at the entry, put
            # back before each RET. Marks the level took at the same top are then copies of m0.
            m0 = self.nreg
            self.K[m0] = F.I
            self.nreg += 1
            # a list parameter that is appended to starts at the arena's top: if the caller's list
            # does not end there, it is copied there once (xs ++ []), so the appends find it at the top
            tips = []
            for p in self.param_regs:
                if self.K.get(p) == F.STK and any(i.name == 'CAT' and i.a[1] == p for i in code):
                    e = self.nreg
                    self.K[e] = F.STK
                    self.nreg += 1
                    tips += [Ins('SEQ', [e, []]), Ins('CAT', [p, p, e])]
            out, new = tips + [Ins('MARK', [m0])], {}
            for k, i in enumerate(code):
                new[k] = len(out)
                if i.name == 'RET':
                    out.append(Ins('RELEASE', [m0]))
                out.append(i)
            new[len(code)] = len(out)
            self.code = [rename(i, lambda r: r, lambda t: new[t]) for i in out]   # into a RET: its RELEASE
            self.resume = (new[self.resume[0]], self.resume[1])
            if self.arena_marks():
                self.cleanup()
            code = self.code
            sites = [k for k, i in enumerate(code) if i.name == 'CALLR']
            if len(sites) != 1 or not self.resume:
                raise AssertionError('recursion_loop: the call site went away')
        b, live = self.resume
        _, live_out = liveness(code)
        site = sites[0]
        dst = list(code[site].a[0])
        keep = sorted(live_out[site] - set(dst) - self.invariant)
        # recursion invariants: one register each, set once at the entry (no level changes them)
        cache = {}
        for p in sorted(self.invariant):
            cache[p] = self.nreg
            self.K[self.nreg] = self.K[p]
            self.nreg += 1
        code = [rename(i, lambda r: cache.get(r, r), lambda t: t) for i in code]
        for i, o in zip(code, self.code):
            if defs(o):
                i.a[0] = o.a[0]
        keep = [r for r in keep if r not in cache.values()]
        # a live value set only by one literal is that literal at every level: neither moved nor kept
        d = self.defs()
        lit = {r for r in set(live) | set(keep)
               if d.get(r) and all(code[q].name == 'LINT' for q in d[r])
               and len({code[q].a[1] for q in d[r]}) == 1}
        keep = [r for r in keep if r not in lit]
        out, new = [], {}
        out += [(Ins('MOVE', [q, p]), None) for p, q in cache.items()]
        for k, i in enumerate(code):
            new[k] = len(out)
            if k == site:
                out.append((Ins('FPUSH', [keep]), None))
                out += [(Ins('MOVE', [r, x]), None) for r, x in zip(live, i.a[2]) if r != x and r not in lit]
                if m0 is not None:
                    out.append((Ins('MARK', [m0]), None))
                out.append((Ins('JMP', [b]), None))
            elif i.name == 'RET':
                out.append((Ins('JEMPTY', [('real', k)]), 'x'))
                out += [(Ins('MOVE', [dd, r]), None) for dd, r in zip(dst, i.a[0])]
                out.append((Ins('FPOP', [keep]), None))
                out.append((Ins('JMP', [site + 1]), None))
                new[('real', k)] = len(out)
                out.append((i, None))
            else:
                out.append((i, None))
        new[len(code)] = len(out)
        self.code = [rename(i, lambda r: r, lambda t: new[t]) for i, _ in out]
        self.resume = None
        self.loopstack = True

    def loop_release(self):
        """A loop whose turns make sequences that no later turn reads (none is live at its head) gives
        their arena space back at the end of each turn: the arena's top is saved where the loop starts
        and put back before each jump to its head. So the next turn's xs ++ [v] finds xs at the top again
        and appends in place."""
        code = self.code
        live_in, _ = liveness(code)
        back = {}
        for j, i in enumerate(code):
            if i.name in JUMPS and i.a[-1] <= j:
                back.setdefault(i.a[-1], []).append(j)
        chosen = {}
        for h, js in back.items():
            end = max(js)
            body = range(h, end + 1)
            if h == 0 or code[h - 1].name in ('JMP', 'RET', 'FAIL', 'RAISE') or any(code[j].name != 'JMP' for j in js):
                continue
            made = {w for k in body for w in defs(code[k]) if self.K.get(w) == F.STK}
            if not made or made & live_in[h]:
                continue
            if any(i.name in JUMPS and not h <= k <= end and h <= i.a[-1] <= end for k, i in enumerate(code)):
                continue                              # entered other than at its head
            if any(i.name in JUMPS and i.a[-1] == h and not h <= k <= end for k, i in enumerate(code)):
                continue
            chosen[h] = js
        if not chosen:
            return
        backjumps = {j: h for h, js in chosen.items() for j in js}
        marks = {}
        out, new = [], {}
        for k, i in enumerate(code):
            if k in chosen:
                marks[k] = self.nreg
                self.K[self.nreg] = F.I
                self.nreg += 1
                new[k] = len(out)
                out.append((Ins('MARK', [marks[k]]), None))
                out.append((i, None))
                continue
            new[k] = len(out)
            if k in backjumps:
                out.append((Ins('RELEASE', [marks[backjumps[k]]]), None))
                out.append((i, 'back'))
                continue
            out.append((i, None))
        new[len(code)] = len(out)
        self.code = [rename(i, lambda r: r, (lambda t: new[t] + 1) if tag == 'back' else (lambda t: new[t]))
                     for i, tag in out]
        if self.resume:
            self.resume = (new[self.resume[0]], self.resume[1])

    def table_compact(self):
        """A loop whose turns make tables and sequences, of which at most one table is carried to the
        next turn (live at its head), gives their arena space back at the end of each turn: the top is
        saved where the loop starts (m); before each jump to its head, COMPACT m t keeps only t: a table
        made before the loop (below m) stays where it is; one already at m keeps its room; any other is
        copied down to m with its capacity (the copy never overwrites what it still reads), so a table
        that grows by doubling is copied once per doubling, not once per turn. A fold that makes a new
        table each turn, or fills one while making garbage, then runs in a fixed arena region."""
        code = self.code
        live_in, _ = liveness(code)
        cleared = {i.a[0] for i in code if i.name == 'LINT' and self.K.get(i.a[0]) == F.TAB}
        back = {}
        for j, i in enumerate(code):
            if i.name in JUMPS and i.a[-1] <= j:
                back.setdefault(i.a[-1], []).append(j)
        chosen = {}
        for h, js in back.items():
            end = max(js)
            body = range(h, end + 1)
            if h == 0 or code[h - 1].name in ('JMP', 'RET', 'FAIL', 'RAISE') or any(code[j].name != 'JMP' for j in js):
                continue
            made = {w for k in body for w in defs(code[k]) if holds_arena(self.K.get(w))}
            if not made:
                continue
            carried = made & live_in[h]
            # garbage: something made here and dropped, or a call's result made in the callee's arena
            calls = any(code[k].name == 'CALLF' and code[k].a[1] in self.by_index
                        and holds_arena(self.by_index[code[k].a[1]].ret) for k in body)
            if not (made - carried) and not calls:
                continue                              # nothing to give back
            if len(carried) > 1 or any(self.K.get(w) != F.TAB or w in self.flagged or w in cleared for w in carried):
                continue
            # a table appended to (or changed) by this loop's own turns, not by a loop inside it, would be
            # copied every turn: quadratic. Such a loop is left as it is.
            inner = {k for h2, js2 in back.items() if h < h2 and max(js2) < end
                     for k in range(h2, max(js2) + 1)}
            if any(code[k].name in ('PUSH', 'SETX') and code[k].a[0] in carried and k not in inner for k in body):
                continue
            if any(i.name in JUMPS and not h <= k <= end and h <= i.a[-1] <= end for k, i in enumerate(code)):
                continue                              # entered other than at its head
            if any(i.name in JUMPS and i.a[-1] == h and not h <= k <= end for k, i in enumerate(code)):
                continue
            chosen[h] = (js, sorted(carried))
        if not chosen:
            return
        backjumps = {j: h for h, (js, _) in chosen.items() for j in js}
        marks = {}
        out, new = [], {}
        for k, i in enumerate(code):
            if k in chosen:
                marks[k] = self.nreg
                self.K[self.nreg] = F.I
                self.nreg += 1
                new[k] = len(out)
                out.append((Ins('MARK', [marks[k]]), None))
                out.append((i, None))
                continue
            new[k] = len(out)
            if k in backjumps:
                h = backjumps[k]
                carried = chosen[h][1]
                if carried:
                    out.append((Ins('COMPACT', [marks[h], carried[0]]), None))
                else:
                    out.append((Ins('RELEASE', [marks[h]]), None))
                out.append((i, 'back'))
                continue
            out.append((i, None))
        new[len(code)] = len(out)
        self.code = [rename(i, lambda r: r, (lambda t: new[t] + 1) if tag == 'back' else (lambda t: new[t]))
                     for i, tag in out]

    def defs(self):
        d = {}
        for k, i in enumerate(self.code):
            for w in defs(i):
                d.setdefault(w, []).append(k)
        return d

    def literal(self, r, d):
        """The value of r if it is set once, by a literal (and is not a parameter or unset), else None."""
        ks = d.get(r, [])
        if len(ks) != 1 or r in self.params_set or r in self.flagged:
            return None
        i = self.code[ks[0]]
        return i.a[1] if i.name == 'LINT' and F.INT64_MIN <= i.a[1] <= F.INT64_MAX else None

    def fold_constants(self):
        """Arithmetic of literals is its exact value, when that fits; band(m, -1 - x) is one and-not."""
        d = self.defs()
        uses = {}
        for i in self.code:
            for r in reads(i):
                uses[r] = uses.get(r, 0) + 1
        changed = False
        ops = {'ADD': lambda x, y: x + y, 'SUB': lambda x, y: x - y, 'MUL': lambda x, y: x * y,
               'BAND': lambda x, y: x & y, 'BOR': lambda x, y: x | y, 'BXOR': lambda x, y: x ^ y}
        for k, i in enumerate(self.code):
            n, a = i.name, i.a
            if n in ops:
                x, y = self.literal(a[1], d), self.literal(a[2], d)
                if x is not None and y is not None:
                    v = ops[n](x, y)
                    if F.INT64_MIN <= v <= F.INT64_MAX:
                        self.code[k] = Ins('LINT', [a[0], v])
                        changed = True
                        continue
            if n == 'NEG':
                x = self.literal(a[1], d)
                if x is not None and -x <= F.INT64_MAX:
                    self.code[k] = Ins('LINT', [a[0], -x])
                    changed = True
                    continue
            if n == 'BAND' and a[0] not in self.flagged:
                for m, t in ((a[1], a[2]), (a[2], a[1])):
                    kt = d.get(t, [])
                    if len(kt) != 1 or uses.get(t) != 1 or t in self.params_set or t in self.flagged:
                        continue
                    j = self.code[kt[0]]
                    if (j.name == 'SUB' and self.literal(j.a[1], d) == -1 and j.a[2] != t
                            and (not d.get(j.a[2]) or self.stable(kt[0], set(d[j.a[2]]), t))):
                        # -1 - x is the complement of x (never overflows); m and not x
                        self.code[k] = Ins('BIC', [a[0], m, j.a[2]])
                        self.code[kt[0]] = Ins('SUB', j.a, True, j.mask)
                        changed = True
                        break
        return changed

    def selects(self):
        """b ? 1 : 0 is b, b ? 0 : 1 is not b: `JF b L; d = 1; JMP M; L: d = 0; M:` with nothing else
        jumping into it becomes one move (no branch)."""
        code = self.code
        targets = {}
        for k, i in enumerate(code):
            if i.name in JUMPS:
                targets.setdefault(i.a[-1], []).append(k)
        for k in range(len(code) - 3):
            j, x, m, y = code[k:k + 4]
            if not (j.name in ('JF', 'JT') and j.a[1] == k + 3 and x.name == 'LINT' and m.name == 'JMP'
                    and m.a[0] == k + 4 and y.name == 'LINT' and x.a[0] == y.a[0]):
                continue
            if {x.a[1], y.a[1]} != {0, 1} or j.a[0] in self.flagged or x.a[0] in self.flagged:
                continue
            if targets.get(k + 1) or targets.get(k + 2) or targets.get(k + 3) != [k]:
                continue
            # falling through means b is true for JF (false for JT): d takes x's value then
            same = (x.a[1] == 1) == (j.name == 'JF')
            code[k] = Ins('MOVE' if same else 'NOT', [x.a[0], j.a[0]])
            code[k + 1] = Ins('JMP', [k + 4])
            code[k + 2] = Ins('JMP', [k + 4])
            code[k + 3] = Ins('JMP', [k + 4])
            return True
        return False

    def local_cse(self):
        """An operation already done on the same registers on every path here (none of them set again
        since) is that earlier result: a move instead. Checked arithmetic too: it gave a value before,
        so it gives the same one now. Available expressions, met over all paths."""
        pure = F.ARITH | {'NEG', 'BIC', 'EQ', 'NE', 'LT', 'LE', 'NOT', 'EVEN', 'BITLEN', 'ASN', 'ASU8', 'ASI'}
        code = self.code
        n = len(code)

        def transfer(k, avail):
            i = code[k]
            ws = defs(i)
            out = dict(avail)
            if ws:
                out = {key: u for key, u in out.items() if u not in ws and not any(w in key[1] for w in ws)}
            if i.name in pure and i.a[0] not in i.a[1:] and i.a[0] not in self.flagged:
                out[(i.name, tuple(i.a[1:]))] = i.a[0]
            return out
        inn = [None] * n
        inn[0] = {}
        work = [0]
        while work:
            k = work.pop()
            out = transfer(k, inn[k])
            for t in successors(code, k):
                if t >= n:
                    continue
                if inn[t] is None:
                    inn[t] = dict(out)
                    work.append(t)
                else:
                    m = {key: u for key, u in inn[t].items() if out.get(key) == u}
                    if m != inn[t]:
                        inn[t] = m
                        work.append(t)
        changed = False
        for k, i in enumerate(code):
            if inn[k] is None or i.name not in pure or i.a[0] in self.flagged:
                continue
            u = inn[k].get((i.name, tuple(i.a[1:])))
            if u is not None and u != i.a[0] and self.K.get(u) == self.K.get(i.a[0]) and u not in self.flagged:
                code[k] = Ins('MOVE', [i.a[0], u])
                changed = True
        return changed

    def not_compares(self):
        """not (x == y) is x != y, not (x < y) is y <= x, not (x <= y) is y < x (the comparison read
        nowhere else)."""
        d = self.defs()
        uses = {}
        for i in self.code:
            for r in reads(i):
                uses[r] = uses.get(r, 0) + 1
        for k, i in enumerate(self.code):
            if i.name != 'NOT' or i.a[0] in self.flagged or i.a[1] in self.flagged:
                continue
            t = i.a[1]
            dt = d.get(t, [])
            if len(dt) != 1 or uses.get(t) != 1 or t in self.params_set:
                continue
            j = self.code[dt[0]]
            if j.name not in ('EQ', 'LT', 'LE') or self.K.get(j.a[1]) not in (F.I, F.B) or self.K.get(j.a[2]) != self.K.get(j.a[1]):
                continue
            x, y = j.a[1], j.a[2]
            if any(d.get(r) and not self.stable(dt[0], set(d[r]), t) for r in (x, y)):
                continue
            self.code[k] = Ins({'EQ': 'NE', 'LT': 'LE', 'LE': 'LT'}[j.name], [i.a[0], x, y] if j.name == 'EQ' else [i.a[0], y, x])
            return True
        return False

    def branch_nots(self):
        """t = not b; JF t: JT b (t read nowhere else)."""
        d = self.defs()
        uses = {}
        for i in self.code:
            for r in reads(i):
                uses[r] = uses.get(r, 0) + 1
        changed = False
        for k, i in enumerate(self.code):
            if i.name not in ('JF', 'JT') or i.a[0] in self.flagged:
                continue
            t = i.a[0]
            dt = d.get(t, [])
            if len(dt) != 1 or uses.get(t) != 1 or t in self.params_set:
                continue
            j = self.code[dt[0]]
            if j.name != 'NOT' or j.a[1] in self.flagged or j.a[1] == t:
                continue
            x = j.a[1]
            if d.get(x) and not self.stable(dt[0], set(d[x]), t):
                continue
            self.code[k] = Ins('JT' if i.name == 'JF' else 'JF', [x, i.a[1]])
            changed = True
        return changed

    def bool_compares(self):
        d = self.defs()
        changed = False
        for k, i in enumerate(self.code):
            if i.name != 'EQ':
                continue
            for x, y in ((i.a[1], i.a[2]), (i.a[2], i.a[1])):
                if self.K.get(x) != F.B or x in self.flagged or y in self.flagged:
                    continue
                dy = d.get(y, [])
                if len(dy) == 1 and self.code[dy[0]].name == 'LBOOL' and y not in self.params_set:
                    self.code[k] = Ins('MOVE' if self.code[dy[0]].a[1] else 'NOT', [i.a[0], x])
                    changed = True
                    break
        return changed

    def forward_moves(self):
        """u set once, by MOVE u x: every read of u may read x instead, if x is a parameter never set or
        is set once and that set is never between u's move and a read of u."""
        d = self.defs()
        sub = {}
        for u, ks in d.items():
            if len(ks) != 1 or u in self.flagged or u in self.params_set:
                continue
            i = self.code[ks[0]]
            if i.name != 'MOVE' or i.a[1] == u:
                continue
            x = i.a[1]
            if x in self.flagged or self.K.get(x) != self.K.get(u) or x in sub:
                continue
            dx = d.get(x, [])
            if x in self.params_set and not dx:
                sub[u] = x
            elif x not in self.params_set and dx and self.stable(ks[0], set(dx), u):
                sub[u] = x
        if not sub:
            return False
        sub = {u: x for u, x in sub.items() if x not in sub}       # one level; the next round does more
        for k, i in enumerate(self.code):
            new = rename(i, lambda r: sub.get(r, r), lambda t: t)
            if defs(i):
                new.a[0] = i.a[0]                 # what an instruction sets keeps its name
            self.code[k] = new
        return True

    def backward_moves(self):
        """t = op(...); ...; u = t, with t read only by that move and u neither read nor set between:
        the op sets u itself (an accumulator updated in place) and the move goes."""
        d = self.defs()
        uses = {}
        for i in self.code:
            for r in reads(i):
                uses[r] = uses.get(r, 0) + 1
        targets = {i.a[-1] for i in self.code if i.name in JUMPS}
        for k, i in enumerate(self.code):
            if i.name != 'MOVE':
                continue
            u, t = i.a
            if (u == t or uses.get(t) != 1 or len(d.get(t, [])) != 1 or t in self.flagged or u in self.flagged
                    or t in self.params_set or self.K.get(u) != self.K.get(t)):
                continue
            j = d[t][0]
            if j >= k or defs(self.code[j]) != [t] or self.code[j].name in CALL_LIKE + ('MARK',):
                continue
            between = self.code[j + 1:k]
            if any(x in targets for x in range(j + 1, k + 1)) or any(b.name in JUMPS + ('RET', 'FAIL', 'RAISE') for b in between):
                continue
            if any(u in reads(b) or u in defs(b) for b in between):
                continue
            self.code[j].a[0] = u
            self.code[k] = Ins('JMP', [k + 1])
            return True
        return False

    def stable(self, ku, kx, u):
        """No path from ku reaches a read of u after passing a set of x (kx, a set of positions),
        without passing ku again: x still holds what u copied wherever u is read."""
        seen = set()
        todo = [(s, False) for s in successors(self.code, ku)]
        while todo:
            k, passed = todo.pop()
            if k >= len(self.code) or (k, passed) in seen or k == ku:
                continue
            seen.add((k, passed))
            if passed and u in reads(self.code[k]):
                return False
            p = passed or k in kx
            todo += [(s, p) for s in successors(self.code, k)]
        return True

    def prove_bounds(self):
        """Indexes proven in bounds need no check. Facts that hold on every path (an intersection):
        ('len', L, r) L is the length of r; ('nn', i) i >= 0; ('in', i, r) 0 <= i < len(r);
        ('lt', b, x, y) b holds x < y. They come from LEN, literals, sums of non-negatives, an index
        that passed its check, and the edge where x < len(r) is true for an x >= 0; a write to a
        register drops the facts about it (SETX and PUSH keep their table's indexes: same or longer).
        An IDX proven in bounds becomes IDXU (no check; pure, so dropped when unread); a SETX
        proven in bounds gets mask set (no check)."""
        code = self.code
        n = len(code)
        if any(i.name in ('FPUSH', 'FPOP', 'JEMPTY', 'CALLR') for i in code):
            return False                          # frames of levels: not modelled here
        changed = False
        _, live_out = liveness(code)
        for k, i in enumerate(code):
            if i.name == 'IDX' and i.a[0] not in live_out[k] and i.a[0] not in self.flagged:
                code[k] = Ins('IDXC', [i.a[1], i.a[2]])      # read only for its check: the check alone
                changed = True

        def kill(st, w):
            return {f for f in st if w not in f[1:]}

        def step(k, st):
            i = code[k]
            nm, a = i.name, i.a
            st = set(st)
            old = set(st)
            ws = defs(i)
            for w in ws:
                st = kill(st, w)
            if nm == 'LT' and a[0] not in (a[1], a[2]):
                st.add(('lt', a[0], a[1], a[2]))
            elif nm == 'LEN' and a[0] != a[1]:
                st |= {('len', a[0], a[1]), ('nn', a[0])}
            elif nm == 'LINT' and isinstance(a[1], int) and a[1] >= 0 and self.K.get(a[0]) == F.I:
                st.add(('nn', a[0]))
                if a[1] == 1:
                    st.add(('one', a[0]))
                if a[1] == 0:
                    st.add(('zero', a[0]))
            elif nm == 'SUB' and a[0] not in (a[1], a[2]) and ('one', a[2]) in old:
                st.add(('pred', a[0], a[1]))             # a[0] = a[1] - 1
            elif nm == 'RANGE' and a[0] not in a[1:] and ('one', a[3]) in old:
                # lo .. hi by 1: every item lies in lo .. hi
                if ('nn', a[1]) in old:
                    st.add(('rnn', a[0]))
                if ('zero', a[1]) in old:
                    st.add(('rz', a[0]))                 # 0 .. hi by 1: item i is i
                st.add(('rhi', a[0], a[2]))
            elif nm == 'MOVE' and a[0] != a[1]:
                d, x = a
                for f in old:
                    if x in f[1:] and d not in f[1:]:
                        st.add(tuple(d if (q > 0 and v == x) else v for q, v in enumerate(f)))
            elif nm == 'ADD' and i.safe and ('nn', a[1]) in old and ('nn', a[2]) in old:
                st.add(('nn', a[0]))
            elif nm in ('IDX', 'IDXU') and a[0] not in (a[1], a[2]):
                st |= {('in', a[2], a[1]), ('nn', a[2])}
                if self.K.get(a[1]) == F.RNG:
                    # an item of lo .. len(xs) - 1 by 1, lo >= 0: an index of xs
                    if ('rnn', a[1]) in old:
                        st.add(('nn', a[0]))
                        for f in old:
                            if f[0] == 'rhi' and f[1] == a[1]:
                                for g in old:
                                    if g[0] == 'pred' and g[1] == f[2]:
                                        for h in old:
                                            if h[0] == 'len' and h[1] == g[2]:
                                                st.add(('in', a[0], h[2]))
            elif nm == 'IDXC':
                st |= {('in', a[1], a[0]), ('nn', a[1])}
            elif nm in ('SETX', 'PUSH'):
                d, t = a[0], a[1]
                for f in old:
                    if f[0] == 'in' and f[2] == t and f[1] != d:
                        st.add(('in', f[1], d))
                    if nm == 'SETX' and f[0] == 'len' and f[2] == t and f[1] != d:
                        st.add(('len', f[1], d))
                if nm == 'SETX' and a[2] != d:
                    st |= {('in', a[2], d), ('nn', a[2])}
            return st

        def edge(st, b, truth):
            if not truth:
                return st
            st = set(st)
            for f in list(st):
                if f[0] == 'lt' and f[1] == b and ('nn', f[2]) in st:
                    for g in list(st):
                        if g[0] == 'len' and g[1] == f[3]:
                            st.add(('in', f[2], g[2]))
            return st

        IN = [None] * n
        IN[0] = set()
        work = [0]
        while work:
            k = work.pop()
            out = step(k, IN[k])
            i = code[k]
            for s in successors(code, k):
                if s >= n:
                    continue
                st = out
                if i.name in ('JF', 'JT') and i.a[1] != k + 1:
                    st = edge(out, i.a[0], (i.name == 'JT') == (s == i.a[1]))
                new = st if IN[s] is None else (IN[s] & st)
                if IN[s] is None or new != IN[s]:
                    IN[s] = new
                    work.append(s)
        for k, i in enumerate(code):
            if IN[k] is None:
                continue
            if (i.name in ('IDX', 'IDXU') and ('rz', i.a[1]) in IN[k] and ('in', i.a[2], i.a[1]) in IN[k]
                    and not ({i.a[1], i.a[2]} & self.flagged)):
                code[k] = Ins('MOVE', [i.a[0], i.a[2]])       # item i of 0 .. hi by 1, in bounds: i
                changed = True
            elif i.name == 'IDX' and ('in', i.a[2], i.a[1]) in IN[k] and not ({i.a[1], i.a[2]} & self.flagged):
                code[k] = Ins('IDXU', list(i.a), i.safe, i.mask)
                changed = True
            elif i.name == 'IDXC' and ('in', i.a[1], i.a[0]) in IN[k]:
                code[k] = Ins('JMP', [k + 1])                   # proven: nothing left (drop_dead removes it)
                changed = True
            elif i.name == 'SETX' and not i.mask and ('in', i.a[2], i.a[1]) in IN[k] and not ({i.a[1], i.a[2]} & self.flagged):
                i.mask = True                     # for SETX: the index is proven in bounds
                changed = True
        return changed

    def invert_jumps(self):
        """JF b, k+2; JMP t (a rotated loop's test and its jump back) is JT b, t: one branch."""
        changed = False
        for k in range(len(self.code) - 1):
            i, j = self.code[k], self.code[k + 1]
            if (i.name in ('JF', 'JT') and i.a[1] == k + 2 and j.name == 'JMP' and i.a[0] not in self.flagged
                    and j.a[0] != k + 1):
                self.code[k] = Ins('JT' if i.name == 'JF' else 'JF', [i.a[0], j.a[0]], i.safe, i.mask)
                self.code[k + 1] = Ins('JMP', [k + 2])          # now a jump to the next instruction
                changed = True
        return changed

    def thread_jumps(self):
        """A jump on b whose target tests b again (or not b, set right there and read nowhere else) goes
        straight to where that test leads: on that edge b is known."""
        d = self.defs()
        uses = {}
        for i in self.code:
            for r in reads(i):
                uses[r] = uses.get(r, 0) + 1
        changed = False
        for k, i in enumerate(self.code):
            if i.name not in ('JF', 'JT') or i.a[0] in self.flagged:
                continue
            b, t = i.a[0], i.a[1]
            value = i.name == 'JT'                       # b's value on the jump's edge
            for _ in range(4):
                if t >= len(self.code):
                    break
                j = self.code[t]
                if j.name in ('JF', 'JT') and j.a[0] == b:
                    t = j.a[1] if (j.name == 'JT') == value else t + 1
                elif (j.name == 'NOT' and j.a[1] == b and t + 1 < len(self.code)
                      and self.code[t + 1].name in ('JF', 'JT') and self.code[t + 1].a[0] == j.a[0]
                      and uses.get(j.a[0]) == 1 and len(d.get(j.a[0], [])) == 1 and j.a[0] not in self.flagged):
                    jj = self.code[t + 1]
                    t = jj.a[1] if (jj.name == 'JT') == (not value) else t + 2
                elif j.name == 'JMP':
                    t = j.a[0]
                else:
                    break
            if t != i.a[1]:
                i.a[1] = t
                changed = True
        return changed

    def prove_defined(self):
        """Registers the facts could not prove set before a read, proven here on the cleaned code
        (paths that cannot happen are gone): they need no flag."""
        if not self.flagged:
            return False
        n = len(self.code)
        maybe = [None] * n                      # registers possibly unset on entry to k
        maybe[0] = set(self.flagged)
        work = [0]
        while work:
            k = work.pop()
            out = maybe[k] - set(defs(self.code[k]))
            for s in successors(self.code, k):
                if s < n and (maybe[s] is None or not out <= maybe[s]):
                    maybe[s] = out if maybe[s] is None else maybe[s] | out
                    work.append(s)
        need = set()
        for k, i in enumerate(self.code):
            if maybe[k] is not None:
                need |= set(reads(i)) & maybe[k]
        if need == self.flagged:
            return False
        self.flagged = need
        return True

    def drop_dead(self):
        _, live_out = liveness(self.code)
        reach, work = {0}, [0]
        while work:
            for s in successors(self.code, work.pop()):
                if s < len(self.code) and s not in reach:
                    reach.add(s)
                    work.append(s)
        keep = []
        for k, i in enumerate(self.code):
            if k not in reach:
                keep.append(False)
                continue
            if i.name in JUMPS and i.a[-1] == k + 1 and (i.name in ('JMP', 'JEMPTY') or i.a[0] not in self.flagged):
                keep.append(False)               # a jump to the next instruction
                continue
            ws = defs(i)
            dead = (ws and not any(w in live_out[k] or w in self.flagged for w in ws)
                    and (i.name in PURE or (i.name in SAFE_PURE and i.safe)
                         or (i.name == 'SEQ' and self.K.get(ws[0]) != F.STK)))
            keep.append(not dead)
        if getattr(self, 'resume', None):
            keep[self.resume[0]] = True
        if all(keep):
            return False
        if getattr(self, 'resume', None):
            self.resume = (sum(keep[:self.resume[0]]), self.resume[1])
        self.code = compact(self.code, keep)
        return True

    def count_down(self):
        """A step counter c (0, then c + 1 proven not to overflow) read only by c == L, with L the same
        value at every such read: the steps left, L - c, counts down to 0 instead. The test is a
        compare with zero and L need not stay live (or pushed) for it. Where L >= 0 is known at the
        start, L - c never goes below 0 and its step is unchecked; otherwise the step is checked."""
        changed = False
        while self._count_down_one():
            changed = True
        return changed

    def _count_down_one(self):
        code, K = self.code, self.K
        d = self.defs()
        for c, ks in d.items():
            if len(ks) != 2 or c in self.flagged or c in self.params_set or K.get(c) != F.I:
                continue
            init = [k for k in ks if code[k].name == 'LINT' and code[k].a[1] == 0]
            step = [k for k in ks if code[k].name == 'ADD' and code[k].safe and c in code[k].a[1:]]
            if len(init) != 1 or len(step) != 1:
                continue
            ki, kst = init[0], step[0]
            si = code[kst]
            one = si.a[2] if si.a[1] == c else si.a[1]
            if one == c or not (len(d.get(one, [])) == 1 and code[d[one][0]].name == 'LINT'
                                and code[d[one][0]].a[1] == 1):
                continue
            uses = [k for k, i in enumerate(code) if c in reads(i) and k != kst]
            if not uses or any(code[k].name != 'EQ' or c not in code[k].a[1:] or code[k].a[1] == code[k].a[2]
                               for k in uses):
                continue
            limits = {code[k].a[2] if code[k].a[1] == c else code[k].a[1] for k in uses}
            if len(limits) != 1:
                continue
            L = limits.pop()
            if L in self.flagged or K.get(L) != F.I or not self.stable(ki, set(d.get(L, [])), c):
                continue
            ranges = self.fold_branches(ranges_only=True)

            def at_least(k, r, v):
                st = ranges[k] if ranges else None
                if K.get(r) == F.I and len(d.get(r, [])) == 1 and code[d[r][0]].name == 'LINT':
                    return code[d[r][0]].a[1] >= v
                return st is not None and r in st and st[r][0] >= v

            # the loop entered again at the resume point (the recursion): c comes from the call's
            # arguments, so the call passes L - c instead; L must come along or be the same there
            resume_args = {}
            if self.resume and c in self.resume[1]:
                live = self.resume[1]
                if L not in live and not (L in self.invariant or (len(d.get(L, [])) == 1
                                                                  and code[d[L][0]].name == 'LINT')):
                    continue
                for k, i in enumerate(code):
                    if i.name == 'CALLR':
                        args = i.a[2]
                        resume_args[k] = (args[live.index(c)], args[live.index(L)] if L in live else L)
            # L >= 0 where the count starts: L - c stays >= 0 (it stops at 0), the step needs no check
            safe = at_least(ki, L, 0) and all(
                at_least(k, aL, 0) and ranges and ranges[k] is not None and ac in ranges[k]
                and ranges[k][ac][0] >= 0 and ranges[k][ac][1] <= 0 or
                (len(d.get(ac, [])) == 1 and code[d[ac][0]].name == 'LINT' and code[d[ac][0]].a[1] == 0
                 and at_least(k, aL, 0))
                for k, (ac, aL) in resume_args.items())
            zero = self.nreg
            self.K[zero] = F.I
            self.nreg += 1
            code[ki] = Ins('MOVE', [c, L])
            code[kst] = Ins('SUB', [c, c, one], safe)
            for k in uses:
                code[k] = Ins('EQ', [code[k].a[0], c, zero])
            out, new = [Ins('LINT', [zero, 0])], {}
            for k, i in enumerate(code):
                new[k] = len(out)
                if k in resume_args:
                    ac, aL = resume_args[k]
                    t = self.nreg
                    self.K[t] = F.I
                    self.nreg += 1
                    is_zero = len(d.get(ac, [])) == 1 and code[d[ac][0]].name == 'LINT' and code[d[ac][0]].a[1] == 0
                    out.append(Ins('MOVE', [t, aL]) if is_zero else Ins('SUB', [t, aL, ac]))
                    j = self.resume[1].index(c)
                    i = Ins('CALLR', [i.a[0], i.a[1], [t if q == j else r for q, r in enumerate(i.a[2])]])
                out.append(i)
            new[len(code)] = len(out)
            self.code = [rename(i, lambda r: r, lambda t: new[t]) for i in out]
            if self.resume:
                self.resume = (new[self.resume[0]], self.resume[1])
            return True
        return False

    def arena_marks(self):
        """Equalities with the arena's top. Where the top is known to equal a register (no sequence
        made since that register was marked or released to), a MARK is a copy of that register and a
        RELEASE to it does nothing; where a list is known to end at the top, its xs ++ ys appends in
        place without looking (the CAT is marked safe). Values known equal to each other are kept as
        classes, so a release to one of them puts the top back to all of them. A call whose result
        holds no sequence leaves the top where it was (the callee gives its space back); so does a
        level of the recursion loop: between FPUSH and its FPOP the level pushed releases to its own
        mark, which was the top at the FPUSH. Elements: a register (its value) or ('end', r) (where
        list r ends)."""
        code, K = self.code, self.K
        n = len(code)
        by_index = getattr(self, 'by_index', {})
        STK = F.STK

        def keeps_top(i):
            if i.name in ('SEQ', 'CAT'):
                return K.get(i.a[0]) != STK
            if i.name == 'CALLF':
                g = by_index.get(i.a[1])
                return len(i.a) == 3 and g is not None and not F.has_stk(g.ret) and not F.has_kind(g.ret, F.TAB)
            if i.name == 'CALLR':
                return not F.has_stk(self.f.ret) and not F.has_kind(self.f.ret, F.TAB)
            return i.name not in ('CALL', 'CLOS')

        def make(top, groups):
            return (frozenset(top), frozenset(frozenset(g) for g in groups if len(g) >= 2))

        def kill(st, elems):
            top, groups = st
            return make(top - elems, [g - elems for g in groups])

        def elems_of(regs):
            out = set()
            for r in regs:
                out.add(r)
                out.add(('end', r))
            return out

        def merge(a, b):
            (t1, g1), (t2, g2) = a, b
            groups = []
            for x in list(g1) + [t1]:
                for y in list(g2) + [t2]:
                    if x is t1 and y is t2:
                        continue
                    c = x & y
                    if len(c) >= 2:
                        groups.append(c)
            return make(t1 & t2, groups)

        def cls(st, e):
            top, groups = st
            if e in top:
                return top
            for g in groups:
                if e in g:
                    return g
            return None

        # [v...] read only by the xs ++ right after it: bytecode_native makes no list for it (the CAT
        # writes v... after xs), so it does not move the top
        nreads = {}
        for i in code:
            for r in reads(i):
                nreads[r] = nreads.get(r, 0) + 1
        fused = {k for k in range(n - 1)
                 if code[k].name == 'SEQ' and K.get(code[k].a[0]) == STK and code[k + 1].name == 'CAT'
                 and code[k + 1].a[2] == code[k].a[0] and code[k + 1].a[1] != code[k].a[0]
                 and nreads.get(code[k].a[0]) == 1}

        pushed = [None]                              # the classes among pushed values at FPUSH

        def transfer(k, st):
            i = code[k]
            nm = i.name
            top, groups = st
            if nm == 'MARK':
                st = kill(st, {i.a[0]})
                return make(st[0] | {i.a[0]}, st[1])
            if nm == 'RELEASE':
                m = i.a[0]
                if m in top:
                    return st
                g = cls(st, m)
                rest = [x for x in groups if x is not g]
                return make(g if g is not None else {m}, rest + [top])
            if nm == 'FPUSH':
                P = elems_of(i.a[0])
                snap = make(top & P, [g & P for g in groups])
                pushed[0] = snap if pushed[0] is None else merge(pushed[0], snap)
                return st
            if nm == 'FPOP':
                if pushed[0] is None:
                    return None                        # optimistic: the next round sees it
                st = kill(st, elems_of(i.a[0]))
                return make(st[0] | pushed[0][0], list(st[1]) + list(pushed[0][1]))
            if nm == 'MOVE' and i.a[0] != i.a[1]:
                r, x = i.a
                st = kill(st, elems_of([r]))
                e, f = (('end', r), ('end', x)) if K.get(r) == STK else (r, x)
                c = cls(st, f)
                if c is None:
                    return st
                top, groups = st
                if c is top:
                    return make(top | {e}, groups)
                return make(top, [g | {e} if g is c else g for g in groups])
            ws = defs(i)
            if k in fused:
                return kill(st, elems_of(ws))
            if not keeps_top(i):
                st = make((), list(groups) + [top])   # the top moves on; old equalities stay
                st = kill(st, elems_of(ws))
                if nm in ('SEQ', 'CAT') and K.get(i.a[0]) == STK:
                    st = make({('end', i.a[0])}, st[1])
                return st
            return kill(st, elems_of(ws)) if ws else st

        empty = make((), ())
        for _round in range(8):
            before = pushed[0]
            state = [None] * n
            state[0] = empty
            work = [0]
            while work:
                k = work.pop()
                out = transfer(k, state[k])
                if out is None:
                    continue
                for t in successors(code, k):
                    if t >= n:
                        continue
                    new = out if state[t] is None else merge(state[t], out)
                    if new != state[t]:
                        state[t] = new
                        work.append(t)
            if pushed[0] == before:
                break
        else:
            for k, i in enumerate(code):
                if i.name == 'CAT' and i.safe:
                    code[k] = Ins('CAT', i.a)
            return False
        changed = False
        for k, i in enumerate(code):
            st = state[k]
            if i.name == 'CAT' and K.get(i.a[0]) == STK:
                at_top = st is not None and ('end', i.a[1]) in st[0]
                if at_top != i.safe:
                    code[k] = Ins('CAT', i.a, at_top)
            if st is None:
                continue
            top = st[0]
            if i.name == 'MARK':
                others = sorted(e for e in top if isinstance(e, int) and e != i.a[0])
                if i.a[0] in top and not others:
                    code[k] = Ins('JMP', [k + 1])
                    changed = True
                elif others:
                    code[k] = Ins('MOVE', [i.a[0], others[0]])
                    changed = True
            elif i.name == 'RELEASE' and i.a[0] in top:
                code[k] = Ins('JMP', [k + 1])
                changed = True
        if changed and getattr(self, "loopstack", False):
            self.prune_levels()
        return changed

    def prune_levels(self):
        """A value pushed at FPUSH that nothing reads after the FPOP is not pushed."""
        code = self.code
        _, live_out = liveness(code)
        for k, i in enumerate(code):
            if i.name == 'FPOP':
                keep = [r for r in i.a[0] if r in live_out[k]]
                if keep != i.a[0]:
                    for q, j in enumerate(code):
                        if j.name in ('FPUSH', 'FPOP'):
                            code[q] = Ins(j.name, [list(keep)])

    def fold_branches(self, ranges_only=False):
        """Interval facts on the lowered code (literals, x + c, comparisons on each edge, parameter
        ranges from the facts): a comparison whose outcome they decide is no branch. This sees what
        the copies of inlining and self_inline know at their place (rows - 1 > 1 once rows - 1 != 1
        where rows >= 2), which the facts of the callee alone cannot."""
        code, K = self.code, self.K
        n = len(code)
        FULL = (F.INT64_MIN, F.INT64_MAX)
        entry = {}
        pr = getattr(self.f, 'pr', None) or []
        off = 0
        for p in range(self.f.nparams):
            w = F.nslots(self.f.params[p])
            if self.f.params[p] == F.I and off < len(pr) and pr[off] is not None and p in self.param_regs:
                entry[p] = tuple(pr[off])
            off += w

        def get(st, r):
            return st.get(r, FULL)

        def refine(st, cmp, truth):
            name, x, y = cmp.name, cmp.a[1], cmp.a[2]
            if K.get(x) != F.I or K.get(y) != F.I:
                return st
            if not truth:
                name, x, y = {'EQ': ('NE', x, y), 'NE': ('EQ', x, y), 'LT': ('LE', y, x), 'LE': ('LT', y, x)}[name]
            a, b = get(st, x), get(st, y)
            st = dict(st)
            if name == 'EQ':
                lo, hi = max(a[0], b[0]), min(a[1], b[1])
                if lo > hi:
                    return None                          # this edge is never taken
                st[x] = st[y] = (lo, hi)
            elif name == 'NE':
                for u, v, w in ((x, a, b), (y, b, a)):
                    if w[0] == w[1]:
                        if v[0] == w[0]:
                            v = (v[0] + 1, v[1])
                        if v[1] == w[0]:
                            v = (v[0], v[1] - 1)
                        if v[0] > v[1]:
                            return None
                        st[u] = v
            else:
                e = 1 if name == 'LT' else 0
                na, nb = (a[0], min(a[1], b[1] - e)), (max(b[0], a[0] + e), b[1])
                if na[0] > na[1] or nb[0] > nb[1]:
                    return None
                st[x], st[y] = na, nb
            return st

        def outcome(st, cmp):
            name, x, y = cmp.name, cmp.a[1], cmp.a[2]
            if K.get(x) != F.I or K.get(y) != F.I:
                return None
            a, b = get(st, x), get(st, y)
            if name in ('EQ', 'NE'):
                if a[0] == a[1] == b[0] == b[1]:
                    v = True
                elif a[1] < b[0] or b[1] < a[0]:
                    v = False
                else:
                    return None
                return v if name == 'EQ' else not v
            e = 1 if name == 'LT' else 0
            if a[1] + e <= b[0]:
                return True
            if a[0] + e > b[1]:
                return False
            return None

        pushed = {}                                    # register -> its range at FPUSH (what FPOP gives back)
        widen = [False]

        def transfer(k, st):
            i = code[k]
            if i.name == 'FPUSH':
                for r in i.a[0]:
                    if r in st:
                        old = pushed.get(r, st[r])
                        v = (min(old[0], st[r][0]), max(old[1], st[r][1]))
                        pushed[r] = v if not widen[0] or r not in pushed or v == old else FULL
                    else:
                        pushed[r] = FULL
            ws = defs(i)
            if not ws:
                return st
            st = {r: v for r, v in st.items() if r not in ws}
            nm, a = i.name, i.a
            if nm == 'FPOP':
                # optimistic: a value no FPUSH has given yet is not popped yet (the next round sees it)
                if any(r not in pushed for r in ws):
                    return None
                for r in ws:
                    if pushed[r] != FULL:
                        st[r] = pushed[r]
                return st
            if nm == 'LINT' and F.INT64_MIN <= a[1] <= F.INT64_MAX:
                st[a[0]] = (a[1], a[1])
            elif nm == 'MOVE' and a[1] in st and K.get(a[0]) == F.I:
                st[a[0]] = st[a[1]]
            elif nm in ('ADD', 'SUB') and K.get(a[0]) == F.I:
                x, y = get(st, a[1]), get(st, a[2])
                lo, hi = (x[0] + y[0], x[1] + y[1]) if nm == 'ADD' else (x[0] - y[1], x[1] - y[0])
                if (lo, hi) != (x[0] + y[0], x[1] + y[1]) or nm == 'SUB':
                    pass
                lo, hi = max(lo, F.INT64_MIN), min(hi, F.INT64_MAX)   # the result when it did not bail
                if (lo, hi) != FULL:
                    st[a[0]] = (lo, hi)
            return st

        for _round in range(6):
            widen[0] = _round >= 3                     # what still grows after three rounds is unknown
            before_push = dict(pushed)
            state = self._ranges(code, n, entry, transfer, refine, FULL)
            if pushed == before_push:
                break
        else:
            return None if ranges_only else False
        if ranges_only:
            return state                               # per position: register -> (lo, hi) before it
        changed = False
        for k, i in enumerate(code):
            if i.name not in ('JF', 'JT') or k == 0 or state[k - 1] is None:
                continue
            cmp = code[k - 1]
            if cmp.name not in ('EQ', 'NE', 'LT', 'LE') or cmp.a[0] != i.a[0]:
                continue
            v = outcome(state[k - 1], cmp)
            if v is None:
                continue
            taken = v == (i.name == 'JT')
            code[k] = Ins('JMP', [i.a[1] if taken else k + 1])
            changed = True
        return changed

    @staticmethod
    def _ranges(code, n, entry, transfer, refine, FULL):
        state = [None] * n
        visits = [0] * n
        state[0] = dict(entry)
        work = [0]
        while work:
            k = work.pop()
            st = transfer(k, state[k])
            if st is None:
                continue
            i = code[k]
            edges = []
            if i.name in ('JF', 'JT') and k > 0 and code[k - 1].name in ('EQ', 'NE', 'LT', 'LE') \
                    and code[k - 1].a[0] == i.a[0]:
                cmp = code[k - 1]
                before = state[k - 1] if state[k - 1] is not None else {}
                jt = refine(before, cmp, i.name == 'JT')
                ft = refine(before, cmp, i.name != 'JT')
                # the compare's operands are not changed by the compare itself (it sets only its flag)
                if jt is not None:
                    jt = {r: v for r, v in jt.items() if r != cmp.a[0]}
                if ft is not None:
                    ft = {r: v for r, v in ft.items() if r != cmp.a[0]}
                edges = [(i.a[1], jt), (k + 1, ft)]
            else:
                edges = [(t, st) for t in successors(code, k)]
            for t, s2 in edges:
                if t >= n or s2 is None:
                    continue
                if state[t] is None:
                    state[t] = dict(s2)
                    work.append(t)
                    continue
                old = state[t]
                m = {}
                for r in old:
                    if r in s2:
                        m[r] = (min(old[r][0], s2[r][0]), max(old[r][1], s2[r][1]))
                visits[t] += 1
                if visits[t] > 6:                         # widen: what still moves is unknown
                    m = {r: v for r, v in m.items() if v == old[r]}
                if m != old:
                    state[t] = m
                    work.append(t)
        return state


OWNED = (F.STK, F.TAB)


def owned_kind(k):
    """A value that is one object of its own: a sequence or table made in native code. It is placed
    anywhere in the object memory and counted (bytecode_native: [p-24] its count), as the engine counts
    its objects; a borrowed sequence (SEQK) is the lender's and is never counted here."""
    return k in OWNED


def consumed(i, K, lent=lambda f: frozenset()):
    """The registers whose reference instruction i takes over (one per listed occurrence). A call's
    argument in a position the callee only borrows (lent(callee)) stays the caller's."""
    n, a = i.name, i.a
    own = lambda rs: [r for r in rs if owned_kind(K.get(r))]
    if n == 'MOVE':
        return own([a[1]])
    if n in ('CAT', 'PUSH', 'SETX'):
        return own([a[1]])
    if n == 'CALLF':                     # a sequence is handed over; a table is only lent (SEQK)
        keep = lent(a[1])
        return [r for q, r in enumerate(a[2]) if K.get(r) == F.STK and q not in keep]
    if n == 'CALLR':                     # the callee carries on with these very values
        return own(a[2])
    if n in ('RET', 'FPUSH'):
        return own(a[0])
    return []


def loop_depth(code):
    depth = [0] * len(code)
    for k, i in enumerate(code):
        if i.name in JUMPS and i.a[-1] <= k:
            for j in range(i.a[-1], k + 1):
                depth[j] += 1
    return depth


CALL_LIKE = ('CALL', 'CALLF', 'CALLR', 'APP')
# arith reads both operands before its first write to the destination, including
# checked division, remainder and shifts (their intermediates use reserved scratch).
# The final destination can therefore reuse either dead operand's machine register.
ONE_WRITE = ('ADD', 'SUB', 'MUL', 'BAND', 'BOR', 'BXOR', 'IDIV', 'MOD', 'SHL', 'SHR')


def allocate(low, slots, flags, params):
    """{slot: ('r', reg) or None}: registers by weighted coloring of live points. A value occupies
    the instructions where it is live on entry, live on exit or set; two values share a register when
    they never occupy the same instruction (a move's source that dies there leaves it to the
    destination). Heaviest values first (uses weighted by loop depth); a value live across a call
    takes a callee-saved register; hints (call argument and result positions, a move's other side)
    are tried before the lowest free register. None means a stack word."""
    code = low.code
    live_in, live_out = liveness(code)
    depth = loop_depth(code)
    occ, cross, weight, hint = {}, set(), {}, {}
    for k, i in enumerate(code):
        ws = defs(i)
        dying_move = i.a[1] if i.name == 'MOVE' and i.a[1] not in live_out[k] else None
        # a call's arguments are all moved into place before it writes its results: one that dies
        # there leaves its register to a result
        dying = set(i.a[2]) - set(live_out[k]) - set(ws) if i.name in CALL_LIKE else set()
        if i.name in ONE_WRITE:              # one instruction that reads its operands, then writes d
            dying = {r for r in i.a[1:3] if isinstance(r, int)} - set(live_out[k]) - set(ws)
        for r in set(live_in[k]) | set(live_out[k]) | set(ws):
            if (r == dying_move or r in dying) and r not in live_out[k] and r not in ws:
                continue
            occ.setdefault(r, set()).add(k)
        for r in reads(i) + ws:
            weight[r] = weight.get(r, 0) + 8 ** min(depth[k], 6)
        d = min(depth[k], 6)                 # hints: the most frequent first; a position before a move
        if i.name in ONE_WRITE:
            for r in sorted(dying):
                hint.setdefault(i.a[0], []).append((-d, 1, 'reg', r))
                hint.setdefault(r, []).append((-d, 1, 'reg', i.a[0]))
        if i.name in CALL_LIKE:
            cross |= {r for r in live_out[k] if r not in ws}
            for q, r in enumerate(i.a[2]):
                hint.setdefault(r, []).append((-d, 0, 'pos', q))
            for q, r in enumerate(i.a[0]):
                hint.setdefault(r, []).append((-d, 0, 'pos', q))
        elif i.name == 'RET':
            for q, r in enumerate(i.a[0]):
                hint.setdefault(r, []).append((-d, 0, 'pos', q))
        elif i.name == 'MOVE':
            hint.setdefault(i.a[0], []).append((-d, 1, 'reg', i.a[1]))
            hint.setdefault(i.a[1], []).append((-d, 1, 'reg', i.a[0]))
    for q, p in enumerate(low.param_regs):
        occ.setdefault(p, set()).add(-1)               # parameters arrive at the entry
    flags = set(flags)
    taken = {}                                     # machine register -> occupied instructions
    home = {}
    order = sorted(occ, key=lambda r: (-weight.get(r, 0), r))
    pslot = {s_: q for q, s_ in enumerate(params)}
    for r in order:
        rs = [x for x in slots.get(r, []) if x not in flags]
        if not rs:
            continue
        pool = list(CALLEE) if r in cross else list(CALLER) + list(CALLEE)
        for s_ in rs:
            want = []
            if s_ in pslot and pslot[s_] < 8:
                want.append(pslot[s_])
            for _, _, kind, v in sorted(hint.get(r, []), key=lambda h: h[:2]):
                if kind == 'pos' and len(rs) == 1 and v < 8:
                    want.append(v)
                elif kind == 'reg' and len(rs) == 1 and slots.get(v) and home.get(slots[v][0]):
                    want.append(home[slots[v][0]][1])
            reg = None
            for m in want + pool:
                if m in pool and not (taken.get(m, set()) & occ[r]):
                    reg = m
                    break
            if reg is None:
                home[s_] = None
                continue
            home[s_] = ('r', reg)
            taken[reg] = taken.get(reg, set()) | occ[r]
    for s_ in flags:
        home[s_] = None
    return home
