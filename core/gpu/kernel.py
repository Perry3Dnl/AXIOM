"""AXIOM decides what runs on the GPU, and writes the GPU code itself.

Plain words first. A GPU is thousands of small, slow cores. It wins when the same short calculation
runs on millions of items that don't depend on each other. AXIOM already proves, about every compiled
function, which values each register can hold and what a loop touches (compiler/axfacts.py). This
file reads those proofs from the compiled bytecode and does three things:

1. find sites: loops of a known shape whose items are independent
     map   [ e(x) | x <- xs ]               each item written to its own place
     fold  fold(s0, xs, (s, x) -> s OP e(x))  OP is +, xor, or, and: the order of the items can't change
                                             the answer, so the GPU may add them up in any grouping
   where e is straight-line integer arithmetic (calls to straight-line functions are inlined) and xs
   is a range a..b (the GPU computes x itself, nothing is copied) or a list of integers;
2. choose the integer width from the proven intervals: 32 bits when every value provably fits, else
   64 bits; an operation whose result is not proven to fit gets an overflow check;
3. write a SPIR-V compute kernel (core/gpu/spirv.py) for the site.

Exactness. The GPU never decides a result on trust. Every check that fails (overflow, a zero
divisor, a value the width can't hold) sets a flag instead of stopping; when the flag is set the
host throws the GPU's answer away and the CPU runs the site exactly as the engine would (giving the
same big-integer result or the same failure at the same item). `//` and `%` are Euclidean, as in
the engine (axiom_vm2.c euclid).

Cost. plan() also says from which item count the GPU is worth it (cost_model). The count is usually
known only at run time, so a backend keeps both versions and compares `n >= breakeven`.

    python3 core/gpu/kernel.py prog.axiom [--spv DIR]   prints every site and the decision
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'compiler'))
sys.path.insert(0, str(HERE))
import axfacts  # noqa: E402
import spirv  # noqa: E402

LOCAL = 64                              # invocations per workgroup
BODY_OPS = {'LINT', 'MOVE', 'ADD', 'SUB', 'MUL', 'IDIV', 'MOD', 'NEG', 'BAND', 'BOR', 'BXOR', 'SHL',
            'SHR', 'CALLF'}
FOLD_OPS = {'ADD': 0, 'BXOR': 0, 'BOR': 0, 'BAND': -1}          # operation -> identity
MAX_CAPS = 8
MAX_INLINE = 8


def lim(w):
    return -(1 << (w - 1)), (1 << (w - 1)) - 1


def fits(iv, w):
    lo, hi = lim(w)
    return iv is not None and lo <= iv[0] and iv[1] <= hi


class Reject(Exception):
    pass


# ------------------------------------------------------------------ intervals (exact, per item)

def interval(op, x, y):
    """The exact interval of op over integer intervals x, y (None: unknown / unbounded)."""
    if x is None or (y is None and op not in ('NEG',)):
        return None
    if op == 'ADD':
        return (x[0] + y[0], x[1] + y[1])
    if op == 'SUB':
        return (x[0] - y[1], x[1] - y[0])
    if op == 'MUL':
        c = [a * b for a in x for b in y]
        return (min(c), max(c))
    if op == 'NEG':
        return (-x[1], -x[0])
    if op == 'MOD':                     # Euclidean: 0 <= r < |b|
        m = max(abs(y[0]), abs(y[1]))
        if m == 0:
            return None
        if x[0] >= 0 and y[0] > 0:
            return (0, min(x[1], m - 1))
        return (0, m - 1)
    if op == 'IDIV':
        if y[0] <= 0 <= y[1]:
            # a zero divisor fails; the others are at least 1 in size
            parts = [p for p in ((y[0], -1), (1, y[1])) if p[0] <= p[1]]
        else:
            parts = [y]
        c = [euclid_div(a, b) for a in x for p in parts for b in p]
        return (min(c), max(c)) if c else None
    if op in ('BAND', 'BOR', 'BXOR'):
        if x[0] >= 0 and y[0] >= 0:
            top = (1 << max(x[1], y[1]).bit_length()) - 1
            if op == 'BAND':
                return (0, min(x[1], y[1]))
            return (0, top)
        b = max(abs(x[0]), abs(x[1]), abs(y[0]), abs(y[1])).bit_length() + 1
        return (-(1 << b), (1 << b) - 1)
    if op == 'SHL':
        if y[0] < 0 or y[1] > 200:
            return None
        c = [a << k for a in x for k in y]
        return (min(c), max(c))
    if op == 'SHR':
        if y[0] < 0:
            return None
        c = [a >> min(k, 400) for a in x for k in y]
        return (min(c), max(c))
    raise Reject('no interval rule for ' + op)


def euclid_div(a, b):
    q, r = divmod(a, b)                 # Python: r has b's sign
    if r < 0:
        r -= b
        q += 1
    return q


def euclid(a, b):
    """AXIOM's // and %: a = q*b + r with 0 <= r < |b|."""
    r = a % abs(b)
    return (a - r) // b, r


# ------------------------------------------------------------------ sites

class Site:
    """One loop the GPU can run. body: [(op, dst, a, b)] over names: 'x', 'i', ('cap', k), ('c', v),
    ('t', n) (temporaries). result: the name the item computes."""
    def __init__(self, func, at, kind):
        self.func, self.at, self.kind = func, at, kind
        self.body, self.result, self.caps, self.cap_iv = [], None, [], []
        self.source = None              # ('range', lo, hi, step) registers or ('list', reg)
        self.x_iv = None
        self.fold_op = None
        self.ivs = {}                   # name -> interval
        self.width = None
        self.checks = 0

    def describe(self):
        src = 'range' if self.source[0] == 'range' else 'list'
        what = 'map' if self.kind == 'map' else 'fold(%s)' % self.fold_op
        return '%s over a %s, %d ops/item' % (what, src, len(self.body))


def definitions(f):
    d = {}
    for k, (at, e, a) in enumerate(f.ins):
        w = axfacts.writes(e['name'], a)
        if w is not None:
            d.setdefault(w, []).append(k)
    return d


def straight_body(funcs, fi, depth=0):
    """A function made of BODY_OPS only, ending in RET: its instructions and result register."""
    if depth > MAX_INLINE:
        raise Reject('calls nested too deep to inline')
    f = funcs[fi]
    ins = f.ins
    if not ins or ins[-1][1]['name'] != 'RET':
        raise Reject('callee %d does not end in a return' % fi)
    for at, e, a in ins[:-1]:
        if e['name'] not in BODY_OPS:
            raise Reject('callee %d uses %s' % (fi, e['name']))
    return f


class Lifter:
    """Turns bytecode instructions into the site's body, renaming registers and inlining calls."""
    def __init__(self, funcs, site):
        self.funcs, self.site, self.n = funcs, site, 0

    def temp(self):
        self.n += 1
        return ('t', self.n)

    def lift(self, ins, env, fi_for_calls, depth=0):
        """env: register -> name. Returns the env after the instructions."""
        for at, e, a in ins:
            n = e['name']
            if n == 'LINT':
                env[a[0]] = ('c', a[1])
            elif n == 'MOVE':
                env[a[0]] = self.name(env, a[1])
            elif n == 'NEG':
                t = self.temp()
                self.site.body.append(('NEG', t, self.name(env, a[1]), None))
                env[a[0]] = t
            elif n == 'CALLF':
                g = straight_body(self.funcs, a[1], depth + 1)
                inner = {p: self.name(env, r) for p, r in enumerate(a[2])}
                inner = self.lift(g.ins[:-1], inner, a[1], depth + 1)
                env[a[0]] = self.name(inner, g.ins[-1][2][0])
            elif n in BODY_OPS:
                t = self.temp()
                self.site.body.append((n, t, self.name(env, a[1]), self.name(env, a[2])))
                env[a[0]] = t
            else:
                raise Reject('the item uses ' + n)
        return env

    def name(self, env, r):
        if r in env:
            return env[r]
        raise Reject('reads register %d, which is not an item value, constant or capture' % r)


def find_sites(funcs):
    """Every map/fold loop in every function, as Site or (function, offset, reason) when rejected."""
    out = []
    for f in funcs:
        pos = {at: k for k, (at, e, a) in enumerate(f.ins)}
        for k, (at, e, a) in enumerate(f.ins):
            if e['name'] != 'JMP' or a[0] >= at:
                continue
            h = pos.get(a[0])
            try:
                out.append(loop_site(funcs, f, pos, h, k))
            except Reject as why:
                out.append((f.index, a[0], str(why)))
    return out


def loop_site(funcs, f, pos, h, k):
    ins = f.ins
    name = lambda j: ins[j][1]['name']
    if h is None or k - 2 < h + 3 or name(h) != 'LT' or name(h + 1) != 'JF' or name(h + 2) != 'IDX':
        raise Reject('not a loop over a sequence')
    t, i, n = ins[h][2]
    if ins[h + 1][2][0] != t or (k + 1 < len(ins) and ins[h + 1][2][1] != ins[k + 1][0]):
        raise Reject('loop exit is not after the loop')
    x, xs, i2 = ins[h + 2][2]
    if i2 != i or name(k - 1) != 'ADD' or ins[k - 1][2][:2] != [i, i]:
        raise Reject('not a counting loop')
    defs = definitions(f)
    one = ins[k - 1][2][2]
    if [name(j) for j in defs.get(one, [])] != ['LINT'] or ins[defs[one][0]][2][1] != 1:
        raise Reject('step is not 1')
    if sorted(name(j) for j in defs.get(i, [])) != ['ADD', 'LINT'] or ins[min(defs[i])][2][1] != 0:
        raise Reject('counter does not start at 0')
    if [name(j) for j in defs.get(n, [])] != ['LEN'] or ins[defs[n][0]][2][1] != xs:
        raise Reject('bound is not the length of the sequence')
    last = ins[k - 2]
    if last[1]['name'] == 'PUSH':
        site = Site(f.index, ins[h][0], 'map')
        out, out2, v = last[2]
        if out != out2 or [name(j) for j in defs.get(out, [])] != ['SEQ', 'PUSH'] or ins[defs[out][0]][2][1]:
            raise Reject('map output is not a fresh list')
    elif last[1]['name'] == 'CALL':
        site = Site(f.index, ins[h][0], 'fold')
        s, clo, args = last[2]
        if args != [s, x]:
            raise Reject('not a fold call')
    else:
        raise Reject('loop ends in ' + last[1]['name'])
    loop = set(range(h, k + 1))
    body = ins[h + 3:k - 2]
    # loop invariance: nothing the body reads from outside is written inside the loop
    written = {axfacts.writes(ins[j][1]['name'], ins[j][2]) for j in loop} - {None}
    inner = {axfacts.writes(e['name'], a) for at, e, a in body} - {None}
    for j in range(len(ins)):
        if j in loop:
            continue
        for r, _ in axfacts.reads(ins[j][1]['name'], ins[j][2]):
            if r in inner:
                raise Reject('a value computed per item is read after the loop')
    # the sequence
    xdef = defs.get(xs, [])
    if len(xdef) == 1 and name(xdef[0]) == 'RANGE' and xdef[0] < h:
        site.source = ('range',) + tuple(ins[xdef[0]][2][1:4])
        site.range_at = xdef[0]
    elif not xdef or all(j < h for j in xdef):
        site.source = ('list', xs)
    else:
        raise Reject('the sequence changes inside the loop')
    L = Lifter(funcs, site)
    caps = {}

    def cap(r):
        if r in written or r in inner:
            raise Reject('register %d changes inside the loop' % r)
        if r not in caps:
            if len(caps) >= MAX_CAPS:
                raise Reject('more than %d captured values' % MAX_CAPS)
            caps[r] = ('cap', len(caps))
        return caps[r]

    class Env(dict):
        def __missing__(self, r):
            return cap(r)

        def __contains__(self, r):
            return True

    env = Env({x: 'x', i: 'i'})
    env = L.lift(body, env, f.index)
    if site.kind == 'map':
        site.result = env[v] if v in env else cap(v)
    else:
        cdef = defs.get(clo, [])
        if len(cdef) != 1 or name(cdef[0]) != 'CLOS' or cdef[0] > h:
            raise Reject('fold function is not a fixed closure')
        fi, ccaps = ins[cdef[0]][2][1], ins[cdef[0]][2][2]
        g = straight_body(funcs, fi)
        sp = len(ccaps)                                 # parameters: captures, then s, then x
        ret = g.ins[-1][2][0]
        gdefs = definitions(g)
        rdef = gdefs.get(ret, [])
        if len(rdef) != 1 or g.ins[rdef[0]][1]['name'] not in FOLD_OPS:
            raise Reject('fold step is not s + e(x) (or xor, or, and)')
        op, (_, a1, a2) = g.ins[rdef[0]][1]['name'], g.ins[rdef[0]][2]
        other = a2 if a1 == sp else a1 if a2 == sp else None
        if other is None or other == sp:
            raise Reject('fold step does not combine the state once')
        for at, e, a in g.ins[:-1]:
            if at != g.ins[rdef[0]][0] and any(r == sp for r, _ in axfacts.reads(e['name'], a)):
                raise Reject('fold step reads the state more than once')
            if e['name'] == 'MOVE' and a[1] == sp:
                raise Reject('fold step copies the state')
        genv = {p: env[r] for p, r in enumerate(ccaps)}
        genv[sp + 1] = env[x]
        steps = [ins_ for ins_ in g.ins[:-1] if ins_[0] != g.ins[rdef[0]][0]]
        genv = L.lift(steps, genv, fi)
        site.result = L.name(genv, other)
        site.fold_op = op
    site.caps = [r for r, _ in sorted(caps.items(), key=lambda kv: kv[1][1])]
    site.loop = (h, k)
    return site


# ------------------------------------------------------------------ facts -> intervals, width

def attach_facts(sites, funcs, consts):
    """Interval facts for captures and items, from compiler/axfacts.py (Ranges)."""
    try:
        native = axfacts.Analysis(funcs, consts).run()
        axfacts.Ranges(native, consts).run()
        by = {f.index: f for f in native}
    except Exception:          # no facts: every value unknown, every operation checked
        by = {}
    for s in sites:
        if not isinstance(s, Site):
            continue
        f = by.get(s.func)
        before = (getattr(f, 'intervals', {}) or {}) if f else {}

        def iv(k, r):
            st = before.get(k, {})
            v = st.get(r)
            return v[0] if v and v[0] is not None and v[0] != axfacts.FULL else None

        h = s.loop[0]
        s.cap_iv = [iv(h, r) for r in s.caps]
        if s.source[0] == 'range':
            lo, hi = iv(s.range_at, s.source[1]), iv(s.range_at, s.source[2])
            if lo is not None and hi is not None:
                s.x_iv = (lo[0], max(hi[1], lo[1]))
        derive(s)


def derive(s):
    """Intervals of every body value (None: unknown)."""
    s.ivs = {'x': s.x_iv, 'i': (0, axfacts.MAX_SEQ)}
    for k, v in enumerate(s.cap_iv):
        s.ivs[('cap', k)] = v
    look = lambda nm: (nm[1], nm[1]) if isinstance(nm, tuple) and nm[0] == 'c' else s.ivs.get(nm)
    s.look = look
    for op, d, a, b in s.body:
        s.ivs[d] = interval(op, look(a), look(b) if b is not None else None)


def choose_width(s, int64=True):
    """32 bits when every value is proven to fit, else 64 (or checked 32 without Int64 support)."""
    names = ['x'] + [('cap', k) for k in range(len(s.caps))] + [d for _, d, _, _ in s.body]
    consts = [nm for _, _, a, b in s.body for nm in (a, b) if isinstance(nm, tuple) and nm[0] == 'c']
    if all(fits(s.ivs.get(nm), 32) for nm in names) and all(fits(s.look(c), 32) for c in consts):
        return 32
    if any(not fits(s.look(c), 64 if int64 else 32) for c in consts):
        raise Reject('a constant needs more bits than the device has')
    return 64 if int64 else 32


# ------------------------------------------------------------------ SPIR-V

class Lower:
    def __init__(self, s, width, int64):
        self.s, self.W, self.int64 = s, width, int64
        self.A = 64 if (int64 and s.kind == 'fold' and s.fold_op == 'ADD') else width
        m = self.m = spirv.Module()
        self.u32 = m.int(32, 0)
        self.tW = m.int(width)
        self.tA = m.int(self.A)
        self.bool = m.bool()
        self.checks = 0

    def c(self, v, t=None, w=None):
        return self.m.const(t or self.tW, w or self.W, v)

    def u(self, v):
        return self.m.const(self.u32, 32, v)

    def buffer(self, elem, stride, binding, readonly=False):
        m = self.m
        arr = m.runtime_array(elem, stride)
        st = m.struct([arr], [0])
        var = m.variable(m.ptr(spirv.SC_STORAGE_BUFFER, st), spirv.SC_STORAGE_BUFFER)
        m.decorate(var, spirv.DEC_SET, 0)
        m.decorate(var, spirv.DEC_BINDING, binding)
        return var, m.ptr(spirv.SC_STORAGE_BUFFER, elem)

    def at(self, var, pelem, idx):
        return self.m.op('AccessChain', pelem, var, self.u(0), idx)

    def word_int(self, ctl, pctl, k):
        """ctl words k, k+1 as one integer of width W (low word alone when W is 32)."""
        m = self.m
        lo = m.op('Load', self.u32, self.at(ctl, pctl, self.u(k)))
        if self.W == 32:
            return m.op('Bitcast', self.tW, lo)
        hi = m.op('Load', self.u32, self.at(ctl, pctl, self.u(k + 1)))
        u64 = m.int(64, 0)
        lo64 = m.op('UConvert', u64, lo)
        hi64 = m.op('ShiftLeftLogical', u64, m.op('UConvert', u64, hi), m.const(u64, 64, 32))
        return m.op('Bitcast', self.tW, m.op('BitwiseOr', u64, lo64, hi64))

    def kernel(self):
        s, m, W = self.s, self.m, self.W
        tW, b = self.tW, self.bool
        ctl, pctl = self.buffer(self.u32, 4, 0)
        if s.source[0] == 'list':
            inp, pin = self.buffer(tW, W // 8, 1)
        out, pout = self.buffer(self.tA if s.kind == 'fold' else tW, (self.A if s.kind == 'fold' else W) // 8, 2)
        v3 = m.vec(self.u32, 3)
        gidv = m.variable(m.ptr(spirv.SC_INPUT, v3), spirv.SC_INPUT)
        m.decorate(gidv, spirv.DEC_BUILTIN, spirv.BUILTIN_GLOBAL_INVOCATION_ID)
        void = m.void()
        fn = m.id()
        m.emit('Function', void, fn, 0, m.fn_type(void))
        entry = m.label()
        gid = m.op('CompositeExtract', self.u32, m.op('Load', v3, gidv), 0)
        count = m.op('Load', self.u32, self.at(ctl, pctl, self.u(4)))
        stride = m.op('Load', self.u32, self.at(ctl, pctl, self.u(6)))
        lo = step = None
        if s.source[0] == 'range':
            lo, step = self.word_int(ctl, pctl, 0), self.word_int(ctl, pctl, 2)
        self.caps = [self.word_int(ctl, pctl, 8 + 2 * k) for k in range(len(s.caps))]
        header, body, cont, merge = m.id(), m.id(), m.id(), m.id()
        m.emit('Branch', header)
        m.label(header)
        # Phi operands from the continue block are known only after the body: patched below
        i_next = m.id()
        i = m.op('Phi', self.u32, gid, entry, i_next, cont)
        acc = None
        if s.kind == 'fold':
            acc = m.op('Phi', self.tA, self.c(FOLD_OPS[s.fold_op], self.tA, self.A), entry, 0, cont)
            acc_patch = len(m.code) - 2
        bad = m.op('Phi', b, m.false(), entry, 0, cont)
        bad_patch = len(m.code) - 2
        more = m.op('ULessThan', b, i, count)
        m.emit('LoopMerge', merge, cont, 0)
        m.emit('BranchConditional', more, body, merge)
        m.label(body)
        self.bad = bad
        iW = m.op('UConvert', m.int(W, 0), i) if W == 64 else i
        iW = m.op('Bitcast', tW, iW)
        if s.source[0] == 'range':
            # wrapping arithmetic: exact whenever the true element fits W, which the host checks
            x = m.op('IAdd', tW, lo, m.op('IMul', tW, iW, step))
        else:
            x = m.op('Load', tW, self.at(inp, pin, i))
        vals = {'x': x, 'i': iW}
        for k, cv in enumerate(self.caps):
            vals[('cap', k)] = cv
        for op, d, a, bb in s.body:
            vals[d] = self.arith(op, d, self.val(vals, a), self.val(vals, bb) if bb is not None else None, a, bb)
        r = self.val(vals, s.result)
        if s.kind == 'map':
            m.emit('Store', self.at(out, pout, i), r)
        else:
            rv = r if self.A == W else m.op('SConvert', self.tA, r)
            nxt = self.combine(s.fold_op, acc, rv)
        m.emit('Branch', cont)
        m.label(cont)
        m.ins(m.code, 'IAdd', self.u32, i_next, i, stride)
        if s.kind == 'fold':
            m.code[acc_patch] = nxt
        m.code[bad_patch] = self.bad
        m.emit('Branch', header)
        m.label(merge)
        if s.kind == 'fold':
            m.emit('Store', self.at(out, pout, gid), acc)
        fail, done = m.id(), m.id()
        m.emit('SelectionMerge', done, 0)
        m.emit('BranchConditional', bad, fail, done)
        m.label(fail)
        m.op('AtomicOr', self.u32, self.at(ctl, pctl, self.u(5)), self.u(spirv.SCOPE_DEVICE),
             self.u(spirv.SEM_RELAXED), self.u(1))
        m.emit('Branch', done)
        m.label(done)
        m.emit('Return')
        m.emit('FunctionEnd')
        return m.binary(fn, 'main', [gidv], (LOCAL, 1, 1), int64=self.int64 and (W == 64 or self.A == 64))

    def val(self, vals, nm):
        if isinstance(nm, tuple) and nm[0] == 'c':
            return self.c(nm[1])
        return vals[nm]

    def flag(self, cond):
        self.checks += 1
        self.bad = self.m.op('LogicalOr', self.bool, self.bad, cond)

    def neg(self, v):
        return self.m.op('SLessThan', self.bool, v, self.c(0))

    def arith(self, op, d, x, y, a, b):
        m, tW, B = self.m, self.tW, self.bool
        sure = fits(self.s.ivs.get(d), self.W)          # the exact result provably fits: no check
        lo, hi = lim(self.W)
        civ = self.s.look
        if op == 'ADD':
            r = m.op('IAdd', tW, x, y)
            if not sure:   # signs of x and y agree and r's differs
                self.flag(self.neg(m.op('BitwiseAnd', tW, m.op('BitwiseXor', tW, x, r), m.op('BitwiseXor', tW, y, r))))
            return r
        if op == 'SUB':
            r = m.op('ISub', tW, x, y)
            if not sure:
                self.flag(self.neg(m.op('BitwiseAnd', tW, m.op('BitwiseXor', tW, x, y), m.op('BitwiseXor', tW, x, r))))
            return r
        if op == 'NEG':
            r = m.op('SNegate', tW, x)
            if not sure:
                self.flag(m.op('IEqual', B, x, self.c(lo)))
            return r
        if op == 'MUL':
            if sure:
                return m.op('IMul', tW, x, y)
            # the full 2W-bit product: it overflowed when the high half is not the low half's sign
            pair = m.struct([tW, tW], [], block=False)
            e = m.op('SMulExtended', pair, x, y)
            low, high = m.op('CompositeExtract', tW, e, 0), m.op('CompositeExtract', tW, e, 1)
            sign = m.op('ShiftRightArithmetic', tW, low, self.c(self.W - 1))
            self.flag(m.op('INotEqual', B, high, sign))
            return low
        if op in ('BAND', 'BOR', 'BXOR'):
            return m.op({'BAND': 'BitwiseAnd', 'BOR': 'BitwiseOr', 'BXOR': 'BitwiseXor'}[op], tW, x, y)
        if op in ('IDIV', 'MOD'):
            yv = civ(b)
            if yv is None or yv[0] <= 0 <= yv[1]:
                zero = m.op('IEqual', B, y, self.c(0))
                self.flag(zero)
                y = m.op('Select', tW, zero, self.c(1), y)
            xv = civ(a)
            if op == 'IDIV' and (xv is None or xv[0] <= lo) and (yv is None or yv[0] <= -1 <= yv[1]):
                ovf = m.op('LogicalAnd', B, m.op('IEqual', B, x, self.c(lo)), m.op('IEqual', B, y, self.c(-1)))
                self.flag(ovf)
                y = m.op('Select', tW, ovf, self.c(1), y)
            q0 = m.op('SDiv', tW, x, y)              # truncates toward zero
            r0 = m.op('ISub', tW, x, m.op('IMul', tW, q0, y))   # sign of x, |r0| < |y|: fits
            under = self.neg(r0)
            ypos = m.op('SGreaterThan', B, y, self.c(0))
            if op == 'MOD':   # r0 + |y| when r0 < 0 (r0 - y for negative y): stays in (0, |y|)
                fix = m.op('Select', tW, ypos, m.op('IAdd', tW, r0, y), m.op('ISub', tW, r0, y))
                return m.op('Select', tW, under, fix, r0)
            fix = m.op('Select', tW, ypos, m.op('ISub', tW, q0, self.c(1)), m.op('IAdd', tW, q0, self.c(1)))
            return m.op('Select', tW, under, fix, q0)
        if op in ('SHL', 'SHR'):
            kv = civ(b)
            W = self.W
            big = m.op('SGreaterThanEqual', B, y, self.c(W - 1))
            k = m.op('Select', tW, big, self.c(W - 1), y)
            if kv is not None and kv[0] < 0:
                raise Reject('shift by a negative amount')
            if op == 'SHR':     # floor(x / 2^k): arithmetic shift, saturating at W-1
                return m.op('ShiftRightArithmetic', tW, x, k)
            r = m.op('ShiftLeftLogical', tW, x, k)
            if not sure:
                back = m.op('ShiftRightArithmetic', tW, r, k)
                lost = m.op('INotEqual', B, back, x)
                nz = m.op('INotEqual', B, x, self.c(0))
                self.flag(m.op('LogicalOr', B, lost, m.op('LogicalAnd', B, big, nz)))
                r = m.op('Select', tW, m.op('LogicalAnd', B, big, m.op('LogicalNot', B, nz)), self.c(0), r)
            return r
        raise Reject('cannot lower ' + op)

    def combine(self, op, acc, v):
        m, tA = self.m, self.tA
        if op == 'ADD':
            r = m.op('IAdd', tA, acc, v)
            self.flag(m.op('SLessThan', self.bool,
                           m.op('BitwiseAnd', tA, m.op('BitwiseXor', tA, acc, r), m.op('BitwiseXor', tA, v, r)),
                           self.c(0, tA, self.A)))
            return r
        return m.op({'BAND': 'BitwiseAnd', 'BOR': 'BitwiseOr', 'BXOR': 'BitwiseXor'}[op], tA, acc, v)


def lower(site, int64=True):
    """The SPIR-V binary for a site, and its width and check count."""
    w = choose_width(site, int64)
    L = Lower(site, w, int64)
    data = L.kernel()
    site.width, site.acc_width, site.checks = w, L.A, L.checks
    site.spirv_cache = data
    return data


class Failure(Exception):
    """An AXIOM failure while computing an item (the engine's !Div0)."""


def exact_op(op, p, q):
    if op in ('IDIV', 'MOD'):
        if q == 0:
            raise Failure('Div0')
        return euclid(p, q)[op == 'MOD']
    return {'ADD': lambda: p + q, 'SUB': lambda: p - q, 'MUL': lambda: p * q, 'NEG': lambda: -p,
            'BAND': lambda: p & q, 'BOR': lambda: p | q, 'BXOR': lambda: p ^ q,
            'SHL': lambda: p << q, 'SHR': lambda: p >> q}[op]()


def item(site, caps, x, i=0):
    """One item, exactly, as the engine computes it (Python integers have no width)."""
    vals = {'x': x, 'i': i}
    for k, v in enumerate(caps):
        vals[('cap', k)] = v
    get = lambda nm: nm[1] if isinstance(nm, tuple) and nm[0] == 'c' else vals[nm]
    for op, d, a, b in site.body:
        p = get(a)
        q = get(b) if b is not None else None
        vals[d] = exact_op(op, p, q)
    return get(site.result)


def reference(site, caps, xs):
    """The whole site on the CPU, exactly: the list (map) or the fold of the items without s0."""
    if site.kind == 'map':
        return [item(site, caps, x, i) for i, x in enumerate(xs)]
    acc = FOLD_OPS[site.fold_op]
    for i, x in enumerate(xs):
        v = item(site, caps, x, i)
        acc = acc + v if site.fold_op == 'ADD' else acc ^ v if site.fold_op == 'BXOR' else \
            acc | v if site.fold_op == 'BOR' else acc & v
    return acc


# ------------------------------------------------------------------ cost model

# Per-item cost, in "simple operations": an add is 1. A device profile says how many simple
# operations per microsecond each side runs and what one GPU launch costs. These are starting
# figures; the host measures the real device on first use and replaces them (see README).
OP_COST = {'ADD': 1, 'SUB': 1, 'NEG': 1, 'BAND': 1, 'BOR': 1, 'BXOR': 1, 'SHL': 1, 'SHR': 1,
           'MUL': 2, 'IDIV': 20, 'MOD': 20}
PROFILES = {
    # cpu_ops_us: one native core; gpu_ops_us: whole GPU, 32-bit; i64: 64-bit slowdown on the GPU;
    # launch_us: submit + wait; bytes_us: copy (unified memory on phones: mapping, not copying)
    'phone':   dict(cpu_ops_us=1500, cores=4, gpu_ops_us=150000, i64=4, launch_us=250, bytes_us=8000),
    'desktop': dict(cpu_ops_us=3000, cores=8, gpu_ops_us=4000000, i64=2, launch_us=60, bytes_us=12000),
}


def cost_model(site, profile):
    p = PROFILES[profile] if isinstance(profile, str) else profile
    ops = 2 + sum(OP_COST.get(op, 1) for op, _, _, _ in site.body) + site.checks
    gpu_ops = ops * (p['i64'] if site.width == 64 else 1)
    bytes_item = 0
    if site.source[0] == 'list':
        bytes_item += site.width // 8
    if site.kind == 'map':
        bytes_item += site.width // 8
    cpu_us = ops / (p['cpu_ops_us'] * p['cores'])          # the CPU path is itself parallel
    gpu_us = gpu_ops / p['gpu_ops_us'] + bytes_item / p['bytes_us']
    gain = cpu_us - gpu_us
    breakeven = None if gain <= 0 else int(p['launch_us'] / gain) + 1
    return dict(ops_per_item=ops, cpu_us_per_item=cpu_us, gpu_us_per_item=gpu_us, breakeven=breakeven)


def plan(data, int64=True, profile='desktop'):
    """Every loop the GPU could run, with the decision and its reasons."""
    funcs, consts, annex = axfacts.decode(data)
    found = find_sites(funcs)
    attach_facts(found, funcs, consts)
    out = []
    for s in found:
        if not isinstance(s, Site):
            out.append(dict(func=s[0], at=s[1], gpu=False, why=s[2]))
            continue
        try:
            spv = lower(s, int64)
        except Reject as why:
            out.append(dict(func=s.func, at=s.at, gpu=False, why=str(why)))
            continue
        cm = cost_model(s, profile)
        nmax = None
        if s.source[0] == 'range' and s.x_iv is not None:
            nmax = s.x_iv[1] - s.x_iv[0] + 1
        never = cm['breakeven'] is None or (nmax is not None and nmax < cm['breakeven'])
        out.append(dict(func=s.func, at=s.at, gpu=not never, what=s.describe(), width=s.width,
                        acc_width=getattr(s, 'acc_width', None), checks=s.checks, max_items=nmax,
                        site=s, spirv=spv,
                        why=('the facts cap it at %s items, below the break-even' % nmax) if never and cm['breakeven']
                        else 'the CPU is always faster here' if never else
                        'GPU from %d items on' % cm['breakeven'], **cm))
    return out


def main(argv):
    if len(argv) < 2:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    data = Path(argv[1]).read_bytes()
    spv_dir = Path(argv[argv.index('--spv') + 1]) if '--spv' in argv else None
    profile = argv[argv.index('--profile') + 1] if '--profile' in argv else 'desktop'
    rows = plan(data, profile=profile)
    for r in rows:
        if spv_dir and 'spirv' in r:
            spv_dir.mkdir(parents=True, exist_ok=True)
            (spv_dir / ('f%d_%d.spv' % (r['func'], r['at']))).write_bytes(r['spirv'])
        r.pop('site', None)
        r.pop('spirv', None)
    print(json.dumps(rows, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
