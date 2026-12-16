"""AXIOM decides what runs on the GPU, and writes the GPU code itself.

Plain words first. A GPU is thousands of small, slow cores. It wins when the same short calculation
runs on millions of items that don't depend on each other. AXIOM already proves, about every compiled
function, which values each register can hold and what a loop touches (compiler/axfacts.py). This
file reads those proofs from the compiled bytecode and does three things:

1. find sites: loops of a known shape whose items are independent
     map   [ e(x) | x <- xs ]               each item written to its own place
     fold  fold(s0, xs, (s, x) -> s OP e(x))  OP is +, xor, or, and, max, min: the order of the items
                                             can't change the answer, so the GPU may combine them in any grouping
   where e is integer arithmetic with choices (calls are inlined, choices become selects) that may
   read lists made before the loop by index (particle steps: ps[i - 1], ps[i + 1]), and xs is a
   range a..b (the GPU computes x itself, nothing is copied) or a list of integers;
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
            'SHR', 'CALLF', 'IDX', 'LEN'}
BRANCH_OPS = {'LBOOL', 'EQ', 'LT', 'LE', 'NOT', 'EVEN', 'JMP', 'JF', 'JT', 'FAIL'}
BOOL_OPS = {'LT', 'LE', 'EQ', 'NOT', 'EVEN', 'LAND', 'LOR'}
# operation -> identity (MAX/MIN: the width's limit, see identity())
FOLD_OPS = {'ADD': 0, 'BXOR': 0, 'BOR': 0, 'BAND': -1, 'MAX': None, 'MIN': None}


def identity(op, w=64):
    if op == 'MAX':
        return -(1 << (w - 1))
    if op == 'MIN':
        return (1 << (w - 1)) - 1
    return FOLD_OPS[op]
MAX_CAPS = 8
MAX_TABLES = 4                          # captured lists an item may read by index
MAX_INLINE = 8
CTL_WORDS = 8 + 2 * MAX_CAPS + 2 * MAX_TABLES   # range, count, fail, stride, captures, list lengths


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
        self.tables = []                # captured lists the item reads by index (registers)
        self.keep = None                # a filter: the Boolean name that says the item is kept
        self.source = None              # ('range', lo, hi, step) registers or ('list', reg)
        self.x_iv = None
        self.fold_op = None
        self.ivs = {}                   # name -> interval
        self.width = None
        self.checks = 0

    def describe(self):
        if self.kind == 'repeat':
            return 'repeated step (%s), %d ops/item' % (self.step.describe(), len(self.body))
        src = 'range' if self.source[0] == 'range' else 'list'
        what = ('filter' if self.keep is not None else 'map') if self.kind == 'map' else 'fold(%s)' % self.fold_op
        return '%s over a %s, %d ops/item' % (what, src, len(self.body))


def definitions(f):
    d = {}
    for k, (at, e, a) in enumerate(f.ins):
        w = axfacts.writes(e['name'], a)
        if w is not None:
            d.setdefault(w, []).append(k)
    return d


def callee(funcs, fi, depth=0):
    """A function the item may run: BODY_OPS plus choices (forward jumps, comparisons, FAIL)."""
    if depth > MAX_INLINE:
        raise Reject('calls nested too deep to inline')
    f = funcs[fi]
    for at, e, a in f.ins:
        if e['name'] not in BODY_OPS | BRANCH_OPS | {'RET'}:
            raise Reject('callee %d uses %s' % (fi, e['name']))
    return f


TRUE, FALSE = ('cb', 1), ('cb', 0)
GUARDED = {'IDIV', 'MOD', 'ADD', 'SUB', 'MUL', 'NEG', 'SHL', 'IDX'}      # their checks hold only where they run


class Lifter:
    """Turns bytecode into the site's body: registers renamed, calls inlined, and choices (forward
    jumps) turned into selects. Every instruction is computed; each carries the condition under which
    the engine would run it (its guard), so a check fails only where the engine would fail, and where
    the arms of a choice meet, a register takes the value of the arm that ran (SEL).

    The body: [(op, d, a, b, g)] over names 'x', 'i', 'acc' (a fold's state), ('cap', k),
    ('c', v) integer and ('cb', v) Boolean constants, ('t', n) temporaries; g is a Boolean name or
    None (always). SEL is (SEL, d, c, (x, y), None): c ? x : y. FAIL fails where a holds."""
    def __init__(self, funcs, site):
        self.funcs, self.site, self.n = funcs, site, 0
        self.memo, self.types, self.undef, self.defn = {}, {}, {}, {}

    def temp(self):
        self.n += 1
        return ('t', self.n)

    def kind(self, nm):
        if isinstance(nm, tuple) and nm[0] == 'cb':
            return 'b'
        return self.types.get(nm, 'i')

    def mk(self, op, a, b=None, g=None, kind='i'):
        """A body op, shared when the same op is asked again, with Boolean rules applied."""
        if op == 'NOT':
            if a in (TRUE, FALSE):
                return FALSE if a == TRUE else TRUE
            d = self.defn.get(a)
            if d and d[0] == 'NOT':
                return d[1]
        if op in ('LAND', 'LOR'):
            unit, zero = (TRUE, FALSE) if op == 'LAND' else (FALSE, TRUE)
            if a is None or b is None:                   # None: always true
                return (b if a is None else a) if op == 'LAND' else None
            if a == unit:
                return b
            if b == unit:
                return a
            if zero in (a, b):
                return zero
            if a == b:
                return a
            if self.defn.get(a) == ('NOT', b, None) or self.defn.get(b) == ('NOT', a, None):
                return zero
        if op == 'EQ' and self.kind(a) == 'b':
            if b == TRUE:
                return a
            if b == FALSE:
                return self.mk('NOT', a, kind='b')
        if op == 'SEL':
            c, (x, y) = a, b
            if x == y or c in (TRUE, None):
                return x
            if c == FALSE:
                return y
            dc = self.defn.get(c)
            if dc and dc[0] == 'NOT':                    # SEL(not c, x, y) = SEL(c, y, x)
                return self.mk('SEL', dc[1], (y, x), kind=kind)
        if op == 'FAIL' and a == FALSE:
            return None
        g = g if op in GUARDED and g != TRUE else None
        key = (op, a, b, g)
        if key in self.memo:
            return self.memo[key]
        d = self.temp()
        self.memo[key] = d
        self.defn[d] = (op, a, b)
        self.types[d] = kind
        self.site.body.append((op, d, a, b, g))
        return d

    def read(self, env, r, g):
        if r not in env:
            raise Reject('reads register %d, which is not an item value, constant or capture' % r)
        nm = env[r]
        u = self.undef.get(nm)
        if u is not None:          # unset on some path: the engine fails there
            self.mk('FAIL', self.mk('LAND', u, g, kind='b'))
        return nm

    def merge(self, edges):
        """(guard, env) of the instruction where these (guard, env) edges meet."""
        edges = [(p, e) for p, e in edges if p != FALSE]
        if not edges:
            return FALSE, {}
        if len(edges) == 1:
            return edges[0]
        g = edges[0][0]
        for p, _ in edges[1:]:
            g = self.mk('LOR', g, p, kind='b')
        env = type(edges[0][1])()
        keys = set().union(*(set(e) for _, e in edges))
        for r in sorted(keys, key=repr):
            have = [(p, dict.__getitem__(e, r)) for p, e in edges if dict.__contains__(e, r)]
            missing = [p for p, e in edges if not dict.__contains__(e, r)]
            v = have[0][1]
            for p, val in have[1:]:
                if val != v:
                    v = self.mk('SEL', p, (val, v), kind=self.kind(val))
            if missing:
                u = missing[0]
                for p in missing[1:]:
                    u = self.mk('LOR', u, p, kind='b')
                if u is None:
                    continue                             # unset on every path that matters
                if v in self.undef:
                    u = self.mk('LOR', u, self.undef[v], kind='b')
                if not (isinstance(v, tuple) and v[0] == 't'):
                    v = self.mk('MOVE', v, kind=self.kind(v))   # a name of its own for the condition
                self.undef[v] = u
            env[r] = v
        return g, env

    def region(self, ins, env, guard, depth=0, exit_at=None, skip_at=None):
        """Lift instructions with forward jumps only. Returns (guard, env, result) where control
        leaves: past the end, by a jump past the end, or at RET (result: its register's name). A jump
        to skip_at (a filter's 'next item') leaves too, but is not part of the result: the guard
        returned is then the condition under which the item is kept."""
        if not ins:
            return guard, env, None
        pos = {at: j for j, (at, e, a) in enumerate(ins)}
        into = {0: [(guard, env.copy())]}
        out = []

        def edge(target_at, p, e, j):
            if target_at in pos:
                t = pos[target_at]
                if t <= j:
                    raise Reject('a loop inside an item')
                into.setdefault(t, []).append((p, e.copy()))
            elif target_at == exit_at:
                out.append((p, e.copy(), None))
            elif skip_at is not None and target_at == skip_at:
                pass                                     # the item is left out on this path
            else:
                raise Reject('a jump out of the item (a filter or an early exit)')
        for j, (at, e, a) in enumerate(ins):
            g, env = self.merge(into.pop(j, []))
            if g == FALSE:
                continue
            n = e['name']
            last = j + 1 == len(ins)
            if n == 'JMP':
                edge(a[0], g, env, j)
                continue
            if n in ('JF', 'JT'):
                c = self.read(env, a[0], g)
                if n == 'JF':
                    c = self.mk('NOT', c, kind='b')
                edge(a[1], self.mk('LAND', g, c, kind='b'), env, j)
                fall = self.mk('LAND', g, self.mk('NOT', c, kind='b'), kind='b')
                if last:
                    out.append((fall, env.copy(), None))
                else:
                    into.setdefault(j + 1, []).append((fall, env.copy()))
                continue
            if n == 'RET':
                out.append((g, env.copy(), self.read(env, a[0], g)))
                continue
            if n == 'FAIL':
                self.mk('FAIL', g if g is not None else TRUE)
                continue
            self.one(n, a, env, g, depth)
            if last:
                out.append((g, env, None))
            else:
                into.setdefault(j + 1, []).append((g, env))
        rets = [(p, {'ret': r}) for p, e, r in out if r is not None]
        g, env = self.merge([(p, e) for p, e, _ in out])
        result = self.merge(rets)[1].get('ret') if rets else None
        return g, env, result

    def one(self, n, a, env, g, depth):
        R = lambda r: self.read(env, r, g)
        if n == 'LINT':
            env[a[0]] = ('c', a[1])
        elif n == 'LBOOL':
            env[a[0]] = TRUE if a[1] else FALSE
        elif n == 'MOVE':
            env[a[0]] = R(a[1])
        elif n in ('LT', 'LE'):
            env[a[0]] = self.mk(n, R(a[1]), R(a[2]), kind='b')
        elif n == 'EQ':
            x, y = R(a[1]), R(a[2])
            if isinstance(x, tuple) and x[0] == 'cb':
                x, y = y, x
            env[a[0]] = self.mk('EQ', x, y, kind='b')
        elif n == 'NOT':
            env[a[0]] = self.mk('NOT', R(a[1]), kind='b')
        elif n == 'EVEN':
            env[a[0]] = self.mk('EVEN', R(a[1]), kind='b')
        elif n == 'NEG':
            env[a[0]] = self.mk('NEG', R(a[1]), g=g)
        elif n == 'IDX':                                 # xs[j]: a captured list, read in place
            env[a[0]] = self.mk('IDX', R(a[1]), R(a[2]), g=g)
        elif n == 'LEN':
            env[a[0]] = self.mk('LEN', R(a[1]))
        elif n == 'CALLF':
            f = callee(self.funcs, a[1], depth + 1)
            inner = {p: R(r) for p, r in enumerate(a[2])}
            _, _, res = self.region(f.ins, inner, g, depth + 1)
            if res is None:
                raise Reject('callee %d returns nothing' % a[1])
            env[a[0]] = res
        elif n in BODY_OPS:
            env[a[0]] = self.mk(n, R(a[1]), R(a[2]), g=g)
        else:
            raise Reject('the item uses ' + n)

    def name(self, env, r):
        return self.read(env, r, None)


def depends(body, root):
    """Every body name computed from root."""
    out = {root}
    for op, d, a, b, g in body:
        if any(x in out for x in (a, g) + (tuple(b) if isinstance(b, tuple) and op == 'SEL' else (b,))):
            out.add(d)
    return out


def prune(body, roots):
    """The ops the roots need (FAIL ops are always needed), in order."""
    need = set(roots)
    keep = []
    for t in reversed(body):
        op, d, a, b, g = t
        if op == 'FAIL' or d in need:
            keep.append(t)
            need.update(operands(op, a, b))
            if g is not None:
                need.add(g)
    return keep[::-1]


def fold_shape(L, site, res):
    """The fold step's result res (over 'acc') as acc OP e: OP and e, with the ops that read acc taken
    out of the body. MAX/MIN: acc < e ? e : acc and its mirror images."""
    body = site.body = prune(site.body, [res])
    d = L.defn.get(res)
    tainted = depends(body, 'acc')
    if d and d[0] in ('ADD', 'BXOR', 'BOR', 'BAND') and 'acc' in (d[1], d[2]) and d[1] != d[2]:
        other = d[2] if d[1] == 'acc' else d[1]
        drop = {res}
        op = d[0]
    elif d and d[0] == 'SEL':
        c, (x, y) = d[1], d[2]
        dc = L.defn.get(c)
        if not dc or dc[0] not in ('LT', 'LE') or {x, y} != {dc[1], dc[2]} or 'acc' not in (x, y):
            raise Reject('fold step is not s + e(x), xor, or, and, min or max')
        other = y if x == 'acc' else x
        op = 'MAX' if x == dc[2] else 'MIN'        # c: p < q; c ? q : p is the larger
        drop = {res, c}
    else:
        raise Reject('fold step is not s + e(x), xor, or, and, min or max')
    if other in tainted or tainted - drop - {'acc'}:
        raise Reject('fold step reads the state more than once')
    site.body = prune([t for t in body if t[1] not in drop], [other])
    return op, other


def find_sites(funcs):
    """Every map/fold loop in every function, as Site or (function, offset, reason) when rejected.
    A fold whose step is a whole function that maps its state (a repeated step) is a Site too."""
    out, later = [], []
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
                later.append((f, pos, h, k, len(out) - 1))
    steps = {s.func: s for s in out if isinstance(s, Site) and s.kind == 'map'}
    for f, pos, h, k, q in later:
        try:
            out[q] = repeat_site(funcs, f, pos, h, k, steps)
        except Reject as why:
            if str(why) != 'not a repeated step':
                out[q] = (f.index, f.ins[h][0] if h is not None else 0, out[q][2] + '; as a repeated step: ' + str(why))
    return out


def repeat_site(funcs, f, pos, h, k, steps):
    """fold(ps, a..b, (s, t) -> step(s)) where step(p) is exactly [ e(p, i) | i <- 0..len(p)-1 ]: the
    GPU runs the step b-a+1 times, each reading the last one's output, and the list comes back once.
    The site: kind 'repeat', .step the map's Site, .state the fold's state register, .caps the
    registers handed to the step's captured values."""
    ins = f.ins
    name = lambda j: ins[j][1]['name']
    if h is None or k - 2 < h + 3 or name(h) != 'LT' or name(h + 2) != 'IDX' or name(k - 2) != 'CALL':
        raise Reject('not a repeated step')
    t, i, n = ins[h][2]
    x, xs, _ = ins[h + 2][2]
    st, clo, args = ins[k - 2][2]
    if args != [st, x] or k - 2 != h + 3:
        raise Reject('not a repeated step')
    defs = definitions(f)
    cdef = defs.get(clo, [])
    if len(cdef) != 1 or name(cdef[0]) != 'CLOS' or cdef[0] > h:
        raise Reject('not a repeated step')
    gi, ccaps = ins[cdef[0]][2][1], ins[cdef[0]][2][2]
    # the closure: params (captures..., s, t); it calls the step and returns what it gives
    g = funcs[gi]
    sp = len(ccaps)
    fi, fargs = None, None
    body = [(e['name'], a) for at, e, a in g.ins]
    if len(body) == 2 and body[0][0] == 'CALLF' and body[1] == ('RET', [body[0][1][0]]):
        fi, fargs = body[0][1][1], body[0][1][2]
    else:
        raise Reject('the fold step is not one call to a step function')
    step = steps.get(fi)
    if step is None or step.keep is not None or step.source[0] != 'range' or len(step.tables) != 1:
        raise Reject('the step function is not one map that reads its list')
    F = funcs[fi]
    fpos = {at: j for j, (at, e, a) in enumerate(F.ins)}
    fdefs = definitions(F)
    fname = lambda j: F.ins[j][1]['name']
    p = step.tables[0]
    if p >= F.nparams or p in fdefs:
        raise Reject('the step reads a list it did not get')
    lo, hi, one = step.source[1:4]
    lit = lambda r, v: [fname(j) for j in fdefs.get(r, [])] == ['LINT'] and F.ins[fdefs[r][0]][2][1] == v
    if not lit(lo, 0) or not lit(one, 1) or [fname(j) for j in fdefs.get(hi, [])] != ['SUB']:
        raise Reject('the step is not over 0..len(p)-1')
    sub = F.ins[fdefs[hi][0]][2]
    ln = sub[1]
    if not lit(sub[2], 1) or [fname(j) for j in fdefs.get(ln, [])] != ['LEN'] or F.ins[fdefs[ln][0]][2][1] != p:
        raise Reject('the step is not over 0..len(p)-1')
    sh, sk = step.loop
    out = F.ins[sk - 2][2][0]
    rest = [j for j in range(len(F.ins)) if not sh <= j <= sk]
    for j in rest:
        nm = fname(j)
        if nm == 'RET':
            if F.ins[j][2] != [out]:
                raise Reject('the step returns something other than its map')
        elif nm not in ('SEQ', 'LINT', 'LEN', 'SUB', 'RANGE'):
            raise Reject('the step does more than its map (%s)' % nm)
    # the step's parameters, as the fold sees them
    def outer(fp):
        if fp >= len(fargs):
            raise Reject('the step reads a list it did not get')
        gp = fargs[fp]
        if gp == sp:
            return 'state'
        if gp < sp:
            return ccaps[gp]
        raise Reject('the step depends on the fold counter')
    if outer(p) != 'state':
        raise Reject('the step reads a list other than the fold state')
    written = {axfacts.writes(ins[j][1]['name'], ins[j][2]) for j in range(h, k + 1)} - {None}
    caps = []
    for c in step.caps:
        if c >= F.nparams or c in fdefs:
            raise Reject('the step computes a value it captures')
        r = outer(c)
        if r == 'state' or r in written:
            raise Reject('a step value changes between steps')
        caps.append(r)
    xdef = defs.get(xs, [])
    site = Site(f.index, ins[h][0], 'repeat')
    if len(xdef) == 1 and name(xdef[0]) == 'RANGE' and xdef[0] < h:
        site.source = ('range',) + tuple(ins[xdef[0]][2][1:4])
        site.range_at = xdef[0]
    else:
        raise Reject('the steps are not counted by a range')
    site.step, site.state, site.caps, site.tables = step, st, caps, [st]
    site.body, site.result = step.body, step.result
    site.loop = (h, k)
    return site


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

    class Env(dict):           # a register the loop never sets: a captured value or list
        def __missing__(self, r):
            if r in written or r in inner:
                raise Reject('register %d changes inside the loop' % r)
            return ('ext', r)

        def __contains__(self, r):
            return True

        def copy(self):
            return Env(self)

    env = Env({x: 'x', i: 'i'})
    if site.kind == 'map':
        keep, env, _ = L.region(body, env, None, exit_at=ins[k - 2][0], skip_at=ins[k - 1][0])
        if keep == FALSE:
            raise Reject('the filter keeps no item')
        site.result = L.name(env, v)
        site.keep = None if keep == TRUE else keep      # None: every item is kept
        site.body = prune(site.body, [site.result] + ([keep] if keep is not None else []))
    else:
        cdef = defs.get(clo, [])
        if len(cdef) != 1 or name(cdef[0]) != 'CLOS' or cdef[0] > h:
            raise Reject('fold function is not a fixed closure')
        _, env, _ = L.region(body, env, None, exit_at=ins[k - 2][0])
        fi, ccaps = ins[cdef[0]][2][1], ins[cdef[0]][2][2]
        g = callee(funcs, fi)
        sp = len(ccaps)                                 # parameters: captures, then s, then x
        genv = {p: env[r] for p, r in enumerate(ccaps)}
        genv[sp], genv[sp + 1] = 'acc', env[x]
        _, _, res = L.region(g.ins, genv, None)
        if res is None:
            raise Reject('fold function returns nothing')
        site.fold_op, site.result = fold_shape(L, site, res)
    if any(isinstance(t[1], tuple) and L.kind(t[1]) == 'b' for t in [(None, site.result)]):
        raise Reject('the item is not an integer')
    site.types = L.types
    captures(site)
    site.loop = (h, k)
    return site


def captures(site):
    """Name the registers the item reads from outside the loop: a list it indexes (IDX, LEN) is a
    table ('tab', t), with its length ('tlen', t); any other is a captured value ('cap', k)."""
    tabs, caps = {}, {}
    for op, d, a, b, g in site.body:
        if op in ('IDX', 'LEN'):
            if not (isinstance(a, tuple) and a[0] == 'ext'):
                raise Reject('the item indexes a list made inside the loop')
            tabs.setdefault(a[1], ('tab', len(tabs)))
    reads = [(operands(op, a, b)[1:] if op in ('IDX', 'LEN') else operands(op, a, b)) + [g]
             for op, d, a, b, g in site.body]
    for names in reads + [[site.result, site.keep]]:   # the result may be a captured value itself
        for nm in names:
            if isinstance(nm, tuple) and nm[0] == 'ext':
                if nm[1] in tabs:
                    raise Reject('a list is used as a number')
                caps.setdefault(nm[1], ('cap', len(caps)))
    if len(caps) > MAX_CAPS:
        raise Reject('more than %d captured values' % MAX_CAPS)
    if len(tabs) > MAX_TABLES:
        raise Reject('more than %d captured lists' % MAX_TABLES)
    ren = lambda nm: (tabs.get(nm[1]) or caps[nm[1]]) if isinstance(nm, tuple) and nm[0] == 'ext' else nm
    body = []
    for op, d, a, b, g in site.body:
        b = (ren(b[0]), ren(b[1])) if op == 'SEL' else ren(b)
        body.append((op, d, ren(a), b, ren(g)))
    site.body, site.result, site.keep = body, ren(site.result), ren(site.keep)
    site.caps = [r for r, _ in sorted(caps.items(), key=lambda kv: kv[1][1])]
    site.tables = [r for r, _ in sorted(tabs.items(), key=lambda kv: kv[1][1])]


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
        if not isinstance(s, Site) or s.kind == 'repeat':      # a repeat uses its step's facts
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


def operands(op, a, b):
    """The value names an op reads (SEL: the condition and both arms)."""
    if op == 'SEL':
        return [a, b[0], b[1]]
    return [x for x in (a, b) if x is not None]


def is_bool(s, nm):
    return (isinstance(nm, tuple) and nm[0] == 'cb') or s.types.get(nm) == 'b'


def derive(s):
    """Intervals of every integer body value (None: unknown)."""
    s.ivs = {'x': s.x_iv, 'i': (0, axfacts.MAX_SEQ), 'acc': None}
    for k, v in enumerate(s.cap_iv):
        s.ivs[('cap', k)] = v
    for t in range(len(s.tables)):
        s.ivs[('tlen', t)] = (0, axfacts.MAX_SEQ)
    look = lambda nm: (nm[1], nm[1]) if isinstance(nm, tuple) and nm[0] == 'c' else s.ivs.get(nm)
    s.look = look
    for op, d, a, b, g in s.body:
        if op in BOOL_OPS or op == 'FAIL' or is_bool(s, d):
            continue
        if op == 'SEL':
            x, y = look(b[0]), look(b[1])
            s.ivs[d] = None if x is None or y is None else (min(x[0], y[0]), max(x[1], y[1]))
        elif op == 'MOVE':
            s.ivs[d] = look(a)
        elif op == 'LEN':
            s.ivs[d] = (0, axfacts.MAX_SEQ)
        elif op == 'IDX':
            s.ivs[d] = None                     # a list's items: no facts (the host checks the width)
        else:
            s.ivs[d] = interval(op, look(a), look(b) if b is not None else None)


def choose_width(s, int64=True):
    """32 bits when every value is proven to fit, else 64 (or checked 32 without Int64 support)."""
    names = ['x'] + [('cap', k) for k in range(len(s.caps))] + \
        [d for op, d, a, b, g in s.body if not (op in BOOL_OPS or op == 'FAIL' or is_bool(s, d))]
    consts = [nm for op, d, a, b, g in s.body for nm in operands(op, a, b)
              if isinstance(nm, tuple) and nm[0] == 'c']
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
        self.tabs = [self.buffer(tW, W // 8, 3 + t, readonly=True) for t in range(len(s.tables))]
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
        self.tlen = [self.word_int(ctl, pctl, 8 + 2 * MAX_CAPS + 2 * t) for t in range(len(s.tables))]
        header, body, cont, merge = m.id(), m.id(), m.id(), m.id()
        m.emit('Branch', header)
        m.label(header)
        # Phi operands from the continue block are known only after the body: patched below
        i_next = m.id()
        i = m.op('Phi', self.u32, gid, entry, i_next, cont)
        acc = None
        if s.kind == 'fold':
            acc = m.op('Phi', self.tA, self.c(identity(s.fold_op, self.A), self.tA, self.A), entry, 0, cont)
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
        for t, n in enumerate(self.tlen):
            vals[('tlen', t)] = n
        if s.kind == 'fold':
            vals['acc'] = acc
        for op, d, a, bb, g in s.body:
            self.guard = None if g is None else self.val(vals, g)
            if op == 'FAIL':
                self.guard = None
                self.flag(self.val(vals, a))
            elif op in BOOL_OPS:
                vals[d] = self.boolop(op, vals, a, bb)
            elif op == 'SEL':
                t = self.bool if is_bool(s, d) else tW
                vals[d] = m.op('Select', t, self.val(vals, a), self.val(vals, bb[0]), self.val(vals, bb[1]))
            elif op == 'MOVE':
                vals[d] = self.val(vals, a)
            elif op == 'LEN':
                vals[d] = vals[('tlen', a[1])]
            elif op == 'IDX':
                vals[d] = self.index(a[1], self.val(vals, bb), vals[('tlen', a[1])])
            else:
                vals[d] = self.arith(op, d, self.val(vals, a), self.val(vals, bb) if bb is not None else None, a, bb)
        self.guard = None
        r = self.val(vals, s.result)
        if s.kind == 'map' and s.keep is None:
            m.emit('Store', self.at(out, pout, i), r)
        elif s.kind == 'map':                  # a filter: (value, kept) pairs; the CPU places the kept ones
            two = m.op('IMul', self.u32, i, self.u(2))
            m.emit('Store', self.at(out, pout, two), r)
            kept = m.op('Select', tW, self.val(vals, s.keep), self.c(1), self.c(0))
            m.emit('Store', self.at(out, pout, m.op('IAdd', self.u32, two, self.u(1))), kept)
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
        if isinstance(nm, tuple) and nm[0] == 'cb':
            return self.m.true() if nm[1] else self.m.false()
        return vals[nm]

    def boolop(self, op, vals, a, b):
        m, B = self.m, self.bool
        x = self.val(vals, a)
        if op == 'NOT':
            return m.op('LogicalNot', B, x)
        if op == 'EVEN':
            return m.op('IEqual', B, m.op('BitwiseAnd', self.tW, x, self.c(1)), self.c(0))
        y = self.val(vals, b)
        if op == 'EQ':
            return m.op('LogicalEqual' if is_bool(self.s, a) else 'IEqual', B, x, y)
        return m.op({'LT': 'SLessThan', 'LE': 'SLessThanEqual', 'LAND': 'LogicalAnd', 'LOR': 'LogicalOr'}[op],
                    B, x, y)

    def flag(self, cond):
        """A failed check where the engine would run this op (self.guard), as the GPU's fail flag."""
        self.checks += 1
        if getattr(self, 'guard', None) is not None:
            cond = self.m.op('LogicalAnd', self.bool, cond, self.guard)
        self.bad = self.m.op('LogicalOr', self.bool, self.bad, cond)

    def index(self, t, j, n):
        """xs[j] of table t (n items): j outside 0..n-1 fails where the engine reads it (!Oob); the
        load itself then reads item 0, which the host always provides."""
        m, B = self.m, self.bool
        inside = m.op('ULessThan', B, j, n)                 # unsigned: a negative j is huge
        self.flag(m.op('LogicalNot', B, inside))
        safe = m.op('Select', self.tW, inside, j, self.c(0))
        k = m.op('UConvert', self.u32, safe) if self.W == 64 else m.op('Bitcast', self.u32, safe)
        var, pelem = self.tabs[t]
        return m.op('Load', self.tW, self.at(var, pelem, k))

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
        if op in ('MAX', 'MIN'):
            less = m.op('SLessThan', self.bool, acc, v)
            return m.op('Select', tA, less, v, acc) if op == 'MAX' else m.op('Select', tA, less, acc, v)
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


class Beyond(Exception):
    """A value the engine computes that doesn't fit the given width."""


def item(site, caps, x, i=0, width=None, tables=()):
    """One item, exactly, as the engine computes it (Python integers have no width). Ops whose guard
    is false are the arms the engine doesn't run: they can't fail. With width: Beyond when a value
    the engine computes doesn't fit."""
    vals = {'x': x, 'i': i}
    for k, v in enumerate(caps):
        vals[('cap', k)] = v
    get = lambda nm: nm[1] if isinstance(nm, tuple) and nm[0] in ('c', 'cb') else vals[nm]
    ok = lambda v: width is None or fits((v, v), width)
    if width is not None and not all(ok(v) for v in [x] + list(caps) + [v for t in tables for v in t]):
        raise Beyond()                  # the host hands over every item of a captured list
    for op, d, a, b, g in site.body:
        runs = g is None or bool(get(g))
        if op == 'LEN':
            vals[d] = len(tables[a[1]])
            continue
        if op == 'IDX':
            j, tab = get(b), tables[a[1]]
            if 0 <= j < len(tab):
                vals[d] = tab[j]
            elif runs:
                raise Failure('Oob')
            else:
                vals[d] = 0
            continue
        if op == 'FAIL':
            if get(a):
                raise Failure('Fail')
            continue
        if op == 'SEL':
            vals[d] = get(b[0]) if get(a) else get(b[1])
            continue
        if op == 'MOVE':
            vals[d] = get(a)
            continue
        p = get(a)
        q = get(b) if b is not None else None
        if op in BOOL_OPS:
            vals[d] = int({'LT': lambda: p < q, 'LE': lambda: p <= q, 'EQ': lambda: p == q,
                           'NOT': lambda: not p, 'EVEN': lambda: p % 2 == 0,
                           'LAND': lambda: p and q, 'LOR': lambda: p or q}[op]())
            continue
        if not runs:
            vals[d] = 0 if op in ('IDIV', 'MOD') and q == 0 else exact_op(op, p, q) if op not in ('SHL',) or 0 <= q < 4096 else 0
            continue
        vals[d] = exact_op(op, p, q)
        if not ok(vals[d]):
            raise Beyond()
    if site.keep is not None and not get(site.keep):
        return None                     # a filter left this item out
    return get(site.result)


def combine_exact(op, acc, v):
    return {'ADD': lambda: acc + v, 'BXOR': lambda: acc ^ v, 'BOR': lambda: acc | v, 'BAND': lambda: acc & v,
            'MAX': lambda: max(acc, v), 'MIN': lambda: min(acc, v)}[op]()


def reference(site, caps, xs, width=None, tables=()):
    """The whole site on the CPU, exactly: the list (map) or the fold of the items without s0
    (None for MAX/MIN over no items)."""
    if site.kind == 'map':
        got = (item(site, caps, x, i, width, tables) for i, x in enumerate(xs))
        return [v for v in got if v is not None]
    acc = FOLD_OPS[site.fold_op]
    for i, x in enumerate(xs):
        v = item(site, caps, x, i, width, tables)
        acc = v if acc is None else combine_exact(site.fold_op, acc, v)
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
    ops = 2 + sum(OP_COST.get(t[0], 1) for t in site.body) + site.checks
    gpu_ops = ops * (p['i64'] if site.width == 64 else 1)
    bytes_item = 0
    if site.kind == 'repeat':                              # copied once, for all the steps
        pass
    elif site.source[0] == 'list':
        bytes_item += site.width // 8
    if site.kind == 'repeat':
        pass
    elif site.kind == 'map':
        bytes_item += site.width // 8 * (2 if site.keep is not None else 1)
    if site.kind != 'repeat':
        bytes_item += len(site.tables) * site.width // 8     # a captured list: about one item per item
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
            if s.kind == 'repeat':          # the step's own kernel, run again and again
                spv = lower(s.step, int64)
                s.width, s.acc_width, s.checks, s.spirv_cache = s.step.width, s.step.width, s.step.checks, spv
            else:
                spv = lower(s, int64)
        except Reject as why:
            out.append(dict(func=s.func, at=s.at, gpu=False, why=str(why)))
            continue
        cm = cost_model(s, profile)
        nmax = None
        if s.source[0] == 'range' and s.x_iv is not None and s.kind != 'repeat':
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
