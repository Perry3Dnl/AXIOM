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

INLINE_MAX = 64            # callee instructions
GROWTH = 4                 # a function may grow to GROWTH times its size (+ INLINE_MAX)
CALLER = (0, 1, 2, 3, 4, 5, 6, 7, 8)
CALLEE = (19, 20, 21, 22, 23, 24, 25, 26, 27)
JUMPS = ('JMP', 'JF', 'JT')
PURE = {'LINT', 'LBOOL', 'MOVE', 'NOT', 'EQ', 'LT', 'LE', 'BAND', 'BOR', 'BXOR', 'GET', 'REC', 'CLOS',
        'SLOTS', 'LEN', 'EVEN', 'ASI', 'RANGE_EMPTY', 'BIC'}
SAFE_PURE = {'ADD', 'SUB', 'MUL', 'NEG', 'SHL', 'SHR'}       # pure when proven unable to overflow


class Ins:
    __slots__ = ('name', 'a', 'safe', 'mask')

    def __init__(self, name, a, safe=False, mask=False):
        self.name, self.a, self.safe, self.mask = name, list(a), safe, mask

    def __repr__(self):
        return f'{self.name} {self.a}{" safe" if self.safe else ""}'


def reads(i):
    if i.name == 'BIC':
        return [i.a[1], i.a[2]]
    if i.name == 'RELEASE':
        return [i.a[0]]
    if i.name == 'MARK':
        return []
    if i.name == 'SLOTS':
        return [i.a[1]]
    if i.name == 'RET' and isinstance(i.a[0], list):
        return list(i.a[0])
    return [r for r, _ in F.reads(i.name, i.a)]


def defs(i):
    """The registers i sets (after scalar replacement a call sets one per value of its result)."""
    if i.name in ('SLOTS', 'MARK', 'BIC'):
        return [i.a[0]]
    if i.name == 'RELEASE':
        return []
    w = F.writes(i.name, i.a)
    return [] if w is None else list(w) if isinstance(w, list) else [w]


def rename(i, reg, tgt):
    """A copy of i with registers mapped by reg() and jump targets by tgt()."""
    n, a = i.name, i.a

    def regs(x):
        return [reg(y) for y in x] if isinstance(x, list) else reg(x)
    if n in ('LINT', 'LBOOL'):
        b = [reg(a[0]), a[1]]
    elif n == 'JMP':
        b = [tgt(a[0])]
    elif n in ('JF', 'JT'):
        b = [reg(a[0]), tgt(a[1])]
    elif n in ('CALLF', 'CLOS'):
        b = [regs(a[0]), a[1], [reg(r) for r in a[2]]]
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
    else:                                   # d, operands...: every operand a register
        b = [reg(x) for x in a]
    return Ins(n, b, i.safe, i.mask)


def from_bytecode(f):
    pos = {at: k for k, (at, e, a) in enumerate(f.ins)}
    out = []
    for k, (at, e, a) in enumerate(f.ins):
        i = Ins(e['name'], a, k in f.safe, k in getattr(f, 'mask_cand', {}))
        out.append(rename(i, lambda r: r, lambda t: pos[t]))
    return out


def successors(code, k):
    i = code[k]
    if i.name == 'JMP':
        return [i.a[0]]
    if i.name in ('JF', 'JT'):
        return [k + 1, i.a[1]]
    if i.name in ('RET', 'FAIL'):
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
        self.inline(by_index, inline_ok, sccs, kinds_of)
        self.scalar_replace()
        self.cleanup()

    # ---- 1. inlining
    def inline(self, by_index, inline_ok, sccs, kinds_of):
        budget = GROWTH * len(self.code) + INLINE_MAX
        for _ in range(3):                       # callees inlined into inlined code, three levels
            out, start, bodies = [], {}, []
            for k, i in enumerate(self.code):
                start[k] = len(out)
                t = i.a[1] if i.name == 'CALLF' else self.K[i.a[1]][1] if i.name == 'CALL' else None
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
                base = self.nreg
                self.nreg += max([g.nregs] + [r + 1 for r in gk if isinstance(r, int)])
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
                body = from_bytecode(g)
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
                out.append(Ins('CALLF', [L(a[0]), a[1], [x for r in a[2] for x in L(r)]], i.safe, i.mask))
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
            if not (self.fold_constants() | self.bool_compares() | self.forward_moves() | self.backward_moves()
                    | self.thread_jumps()
                    | self.drop_dead() | self.prove_defined()):
                break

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
            if any(x in targets for x in range(j + 1, k + 1)) or any(b.name in JUMPS + ('RET', 'FAIL') for b in between):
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
            if i.name in JUMPS and i.a[-1] == k + 1 and (i.name == 'JMP' or i.a[0] not in self.flagged):
                keep.append(False)               # a jump to the next instruction
                continue
            ws = defs(i)
            dead = (ws and not any(w in live_out[k] or w in self.flagged for w in ws)
                    and (i.name in PURE or (i.name in SAFE_PURE and i.safe)
                         or (i.name == 'SEQ' and self.K.get(ws[0]) != F.STK)))
            keep.append(not dead)
        if all(keep):
            return False
        self.code = compact(self.code, keep)
        return True


def loop_depth(code):
    depth = [0] * len(code)
    for k, i in enumerate(code):
        if i.name in JUMPS and i.a[-1] <= k:
            for j in range(i.a[-1], k + 1):
                depth[j] += 1
    return depth


CALL_LIKE = ('CALL', 'CALLF')


def allocate(low, slots, flags, params):
    """{slot: ('r', reg) or None}: registers by linear scan; None means a stack word."""
    code = low.code
    live_in, live_out = liveness(code)
    depth = loop_depth(code)
    span, cross, weight = {}, set(), {}
    for k, i in enumerate(code):
        ws = defs(i)
        regs = set(live_in[k]) | set(live_out[k]) | set(ws)
        for r in regs:
            lo, hi = span.get(r, (k, k))
            span[r] = (min(lo, k), max(hi, k))
        for r in reads(i) + ws:
            weight[r] = weight.get(r, 0) + 8 ** min(depth[k], 6)
        if i.name in CALL_LIKE:
            cross |= {r for r in live_out[k] if r not in ws}
    for p in low.param_regs:                      # parameters are live from the entry
        span[p] = (-1, span[p][1] if p in span else -1)
    items = []
    for r, (lo, hi) in span.items():
        for s in slots.get(r, []):
            items.append((lo, hi, s, r))
    items.sort()
    home = {}
    active = []                                   # (hi, slot, reg, weight)
    free_caller, free_callee = list(CALLER), list(CALLEE)
    hint = {s: i for i, s in enumerate(params) if i < 8}
    for lo, hi, s, r in items:
        for a in [a for a in active if a[0] < lo]:
            active.remove(a)
            (free_caller if a[2] in CALLER else free_callee).append(a[2])
        wt = weight.get(r, 0)
        # a move's destination takes the register of a source that dies right there
        if 0 <= lo < len(code) and code[lo].name == 'MOVE' and code[lo].a[0] == r and len(slots.get(r, [])) == 1:
            x = code[lo].a[1]
            same = [a for a in active if a[0] == lo and slots.get(x) == [a[1]]]
            if same and (r not in cross or same[0][2] in CALLEE):
                active.remove(same[0])
                home[s] = ('r', same[0][2])
                active.append((hi, s, same[0][2], wt))
                continue
        if r in cross:
            pools = [free_callee]
        else:
            pools = [free_caller, free_callee]
        reg = None
        for pool in pools:
            if s in hint and hint[s] in pool:
                reg = hint[s]
            elif pool:
                reg = min(pool)
            if reg is not None:
                pool.remove(reg)
                break
        if reg is None:                           # take a register from a lighter value
            ok = [a for a in active if (a[2] in CALLEE or r not in cross) and a[3] < wt]
            if ok:
                victim = min(ok, key=lambda a: a[3])
                active.remove(victim)
                home[victim[1]] = None
                reg = victim[2]
        if reg is not None:
            home[s] = ('r', reg)
            active.append((hi, s, reg, wt))
        else:
            home[s] = None
    for s in flags:
        home[s] = None
    return home
