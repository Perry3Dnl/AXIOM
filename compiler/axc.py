#!/usr/bin/env python3
"""axc - AXIOM-C (manual v0.4.4) compiler to AXIOM engine binary format 2.

Host tooling: it analyses (domains, failures, effects, facts) and translates; it never evaluates
programs. Usage: axc.py source.axc -o program.axiom [--review] [--certs=FILE] [--path=DIR] | axc.py --interface module.axc|NAME | axc.py --modules
Modules (use / export, manual §14) are linked statically by axc_modules.py before analysis.
"""
import sys, os, re
from fractions import Fraction
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from axc_parse import parse_module, Node, CompileError
from axc_modules import Loader, module_roots, all_modules, header_line, closest, FULL_NAME, PIN_SHOWN
EXTRA_ROOTS = []                 # --path=DIR, searched before AXIOM_PATH and the bundled module root

# ====================================================================== types
NUM = ['U8', 'N', 'I', 'Q']
TEXT = ('Seq', 'Ch'); BYTES = ('Seq', 'U8')
RGB = ('Rec', (('b', 'U8'), ('g', 'U8'), ('r', 'U8')))
def isnum(t): return t in NUM
def isint(t): return t in ('U8', 'N', 'I')
def nmax(a, b): return NUM[max(NUM.index(a), NUM.index(b))]
def show(t):
    if t is None: return 'Never'
    if t == TEXT: return 'Text'
    if t == BYTES: return 'Bytes'
    if t == RGB: return 'Rgb'
    if isinstance(t, tuple):
        if t[0] == 'Seq': return f"Seq[{show(t[1])}]"
        if t[0] == 'Rec': return '{' + ', '.join(f"{n}:{show(x)}" for n, x in t[1]) + '}'
        if t[0] == 'Dev': return t[1]
        if t[0] == 'Fn': return 'Fn'
        if t[0] == 'Union': return ' | '.join(sorted(show(x) for x in t[1]))
    return str(t)
def join(a, b):
    if a is None: return b
    if b is None or a == b: return a
    if isnum(a) and isnum(b): return nmax(a, b)
    if isinstance(a, tuple) and isinstance(b, tuple) and a[0] == b[0] == 'Seq':
        if a[1] == 'Any': return b
        if b[1] == 'Any': return a
        j = join(a[1], b[1])
        if not (isinstance(j, tuple) and j[0] == 'Union'): return ('Seq', j)
    if isinstance(a, tuple) and isinstance(b, tuple) and a[0] == b[0] == 'Rec' and [n for n, _ in a[1]] == [n for n, _ in b[1]]:
        return ('Rec', tuple((n, join(x, y)) for (n, x), (_, y) in zip(a[1], b[1])))
    ua = a[1] if isinstance(a, tuple) and a[0] == 'Union' else {a}
    ub = b[1] if isinstance(b, tuple) and b[0] == 'Union' else {b}
    return ('Union', frozenset(ua) | frozenset(ub))
def sub(a, b):
    """a's values are all values of b."""
    if a == b or a is None: return True
    if isnum(a) and isnum(b): return NUM.index(a) <= NUM.index(b)
    if isinstance(a, tuple) and isinstance(b, tuple) and a[0] == b[0] == 'Seq':
        return a[1] == 'Any' or sub(a[1], b[1])
    if isinstance(a, tuple) and isinstance(b, tuple) and a[0] == b[0] == 'Rec':
        return [n for n, _ in a[1]] == [n for n, _ in b[1]] and all(sub(x, y) for (_, x), (_, y) in zip(a[1], b[1]))
    return False

BITOPS = ('band', 'bor', 'xor', 'shl', 'shr')

# ====================================================================== linear facts
class Lin:
    """Sum of integer coefficients times atoms, plus a constant."""
    __slots__ = ('c', 'k')
    def __init__(self, c=None, k=0): self.c, self.k = {a: v for a, v in (c or {}).items() if v}, Fraction(k)
    def __add__(s, o): d = dict(s.c); [d.__setitem__(a, d.get(a, 0) + v) for a, v in o.c.items()]; return Lin(d, s.k + o.k)
    def scale(s, f): return Lin({a: v * f for a, v in s.c.items()}, s.k * f)
    def __sub__(s, o): return s + o.scale(-1)
    def single(s): return next(iter(s.c)) if len(s.c) == 1 and s.k == 0 and next(iter(s.c.values())) == 1 else None
    def key(s): return (tuple(sorted(s.c.items(), key=repr)), s.k)
def atom(a): return Lin({a: 1})
def const(k): return Lin({}, k)

def fm_certificate(cons):
    """Fourier-Motzkin: is the conjunction of (Lin >= 0) infeasible over the rationals?
    Returns Farkas multipliers (one >= 0 per input constraint) whose combination has no atoms and a
    negative constant, or None when infeasibility is not shown (incomplete: bounded rounds and size)."""
    n = len(cons)
    rows = [(dict(l.c), l.k, {i: 1}) for i, l in enumerate(cons)]
    for _ in range(40):
        for c, k, m in rows:
            if not c and k < 0: return [m.get(i, 0) for i in range(n)]
        atoms = {a for c, _, _ in rows for a in c}
        if not atoms: return None
        a = min(sorted(atoms, key=repr), key=lambda x: sum(1 for c, _, _ in rows if x in c))  # deterministic tie-break
        pos = [x for x in rows if x[0].get(a, 0) > 0]; neg = [x for x in rows if x[0].get(a, 0) < 0]
        rest = [x for x in rows if not x[0].get(a, 0)]
        for pc, pk, pm in pos:
            for nc, nk, nm in neg:
                fp, fn = -nc[a], pc[a]
                c = {}
                for at in set(pc) | set(nc):
                    v = pc.get(at, 0) * fp + nc.get(at, 0) * fn
                    if v: c[at] = v
                m = {i: v * fp for i, v in pm.items()}
                for i, v in nm.items(): m[i] = m.get(i, 0) + v * fn
                rest.append((c, pk * fp + nk * fn, m))
        if len(rest) > 600: return None
        rows = rest
    return None
def fm_infeasible(cons): return fm_certificate(cons) is not None

def fact_text(l, names, rel):
    """'a + 2*b >= c + 3' for the fact l rel 0 (rel '>=', '==' or '!='), or None when an atom has no name."""
    if any(a not in names for a in l.c): return None
    def num(v): return str(v.numerator) if v.denominator == 1 else f"{v.numerator}/{v.denominator}"
    def side(terms, k):
        parts = [(names[a] if v == 1 else f"{num(v)}*{names[a]}") for a, v in terms]
        if k or not parts: parts.append(num(k))
        return ' + '.join(parts)
    terms = sorted(l.c.items(), key=lambda x: names[x[0]])
    left = [(a, v) for a, v in terms if v > 0]; right = [(a, -v) for a, v in terms if v < 0]
    k = l.k
    if not left: left, right, k, rel = right, left, -k, {'>=': '<=', '==': '==', '!=': '!='}[rel]
    return f"{side(left, 0)} {rel} {side(right, -k)}".replace('+ -', '- ')

def integer_witness(cons):
    """Integer values for the atoms that satisfy every (Lin >= 0) in cons, or None when none is found
    (none exists, or the search gives up: Fourier-Motzkin with bounded size, then back-substitution that
    picks the integer nearest 0 in each atom's interval). A returned witness is checked, so it is right."""
    rows, stages = [(dict(l.c), l.k) for l in cons], []
    for _ in range(40):
        if any(not c and k < 0 for c, k in rows): return None
        atoms = {a for c, _ in rows for a in c}
        if not atoms: break
        a = min(sorted(atoms, key=repr), key=lambda x: sum(1 for c, _ in rows if x in c))
        stages.append((a, rows))
        pos = [x for x in rows if x[0].get(a, 0) > 0]; neg = [x for x in rows if x[0].get(a, 0) < 0]
        rest = [x for x in rows if not x[0].get(a, 0)]
        for pc, pk in pos:
            for nc, nk in neg:
                fp, fn = -nc[a], pc[a]
                c = {at: pc.get(at, 0) * fp + nc.get(at, 0) * fn for at in set(pc) | set(nc)}
                rest.append(({at: v for at, v in c.items() if v}, pk * fp + nk * fn))
        if len(rest) > 600: return None
        rows = rest
    else:
        return None
    val = {}
    for a, rows in reversed(stages):
        lo = hi = None
        for c, k in rows:
            v = c.get(a, 0)
            if not v: continue
            r = k + sum(w * val.get(b, 0) for b, w in c.items() if b != a)
            bound = Fraction(-r) / v
            if v > 0: lo = bound if lo is None else max(lo, bound)
            else: hi = bound if hi is None else min(hi, bound)
        lo_i = None if lo is None else -((-lo.numerator) // lo.denominator)
        hi_i = None if hi is None else hi.numerator // hi.denominator
        if lo_i is not None and hi_i is not None and lo_i > hi_i: return None
        x = 0
        if lo_i is not None and x < lo_i: x = lo_i
        if hi_i is not None and x > hi_i: x = hi_i
        val[a] = x
    if all(l.k + sum(v * val.get(a, 0) for a, v in l.c.items()) >= 0 for l in cons): return val
    return None

def scope_names(env):
    """atom -> the name a reader knows it by, for the integer and sequence names in scope."""
    names = {}
    for n, b in env.items():
        if b.atom is not None:
            names[b.atom] = n; names[('len', b.atom)] = f"len({n})"
    return names

def explain_unproven(facts, names, goals, rel='>='):
    """Why the checker could not prove every goal (Lin rel 0): the goal, the facts it knew about the names
    involved, and values those facts allow that break the goal. Only named values take part, so the
    counterexample is stated over what the reader can see; it is a counterexample to the facts the checker
    had, which may be fewer than what is true of the program (then a need or 'as' supplies the missing fact)."""
    lines = []
    for g in goals:
        gt = fact_text(g, names, rel)
        if gt is None: continue
        known = []
        ge_keys = {h.key() for h in facts.ge}
        usable = []
        for h in facts.ge:
            if any(a not in names for a in h.c): continue
            usable.append(h)
            t = fact_text(h, names, '==' if h.scale(-1).key() in ge_keys else '>=')
            if t and t not in known and (h.scale(-1).key() not in ge_keys or fact_text(h.scale(-1), names, '==') not in known): known.append(t)
        for n in facts.ne:
            t = fact_text(n, names, '!=')
            if t and t not in known: known.append(t)
        # a counterexample to "g >= 0" is a value with g <= -1; to "g != 0", one with g == 0
        bad = [g.scale(-1) + const(-1)] if rel == '>=' else [g, g.scale(-1)]
        w = integer_witness(usable + bad)
        line = f"needs {gt}; known: {', '.join(known) if known else 'nothing about these names'}"
        if w is not None:
            shown = sorted((names[a], v) for a, v in w.items() if a in names and (a in g.c or any(a in h.c for h in usable)))
            if shown: line += f"; not ruled out: {', '.join(f'{n} = {v}' for n, v in shown)}"
        lines.append(line)
    return lines

# Certificates (opt-in, axc.py --certs=FILE): every linear obligation the checker discharges is logged
# with enough data for compiler/lincert_verify.py to re-check it without trusting this file.
CERT_SINK = None
def lin_json(l): return {'c': {repr(a): str(v) for a, v in sorted(l.c.items(), key=lambda x: repr(x[0]))}, 'k': str(l.k)}
def cert_log(rec, depth=2):
    if CERT_SINK is None: return
    f = sys._getframe(depth)                # the code that asked for the proof (informational only)
    CERT_SINK.append(dict(rec, site=f"{f.f_code.co_name}:{f.f_lineno}"))

class Facts:
    """ge: facts l >= 0 (why[i] names where ge[i] came from); ne: facts l != 0. Atoms are integers."""
    def __init__(self, ge=(), ne=(), why=None):
        self.ge, self.ne = list(ge), list(ne)
        self.why = list(why) if why is not None else ['?'] * len(self.ge)
    def copy(self): return Facts(self.ge, self.ne, self.why)
    def _farkas(self, kind, goal, side, target):
        """target >= 0 by refuting target <= -1 (integer rounding) together with the ge facts."""
        m = fm_certificate(self.ge + [target.scale(-1) + const(-1)])
        if m is None: return False
        if CERT_SINK is not None:
            hyps = [{'lin': lin_json(h), 'origin': w, 'mult': str(x)} for h, w, x in zip(self.ge, self.why, m) if x]
            cert_log({'kind': kind, 'goal': lin_json(goal), 'method': 'farkas', 'side': side, 'hyps': hyps, 'goal_mult': str(m[-1])}, 3)
        return True
    def ge0(self, l):                      # prove l >= 0 (integer atoms)
        if l is None: return False
        if not l.c:
            if l.k >= 0: cert_log({'kind': 'ge', 'goal': lin_json(l), 'method': 'const'})
            return l.k >= 0
        return self._farkas('ge', l, 1, l)
    def ne0(self, l):
        if l is None: return False
        if not l.c:
            if l.k != 0: cert_log({'kind': 'ne', 'goal': lin_json(l), 'method': 'const'})
            return l.k != 0
        if self._farkas('ne', l, 1, l + const(-1)) or self._farkas('ne', l, -1, l.scale(-1) + const(-1)): return True
        ks = {l.key(), l.scale(-1).key()}
        for n in self.ne:
            if n.key() in ks:
                cert_log({'kind': 'ne', 'goal': lin_json(l), 'method': 'hyp', 'hyp': lin_json(n)}); return True
        return False
    def add_ge(self, l, why=None):
        if l is not None: self.ge.append(l); self.why.append(why or sys._getframe(1).f_code.co_name)
    def add_eq(self, l, why=None):
        if l is not None:
            why = why or sys._getframe(1).f_code.co_name
            self.ge += [l, l.scale(-1)]; self.why += [why + ' (eq)', why + ' (eq)']
    def add_ne(self, l):
        if l is None: return
        if self.ge0(l): self.add_ge(l + const(-1), 'ne-strengthen')
        elif self.ge0(l.scale(-1)): self.add_ge(l.scale(-1) + const(-1), 'ne-strengthen')
        else: self.ne.append(l)

# ====================================================================== code building
# Opcodes, failure codes, representations, devices, services and builtin names come from
# registry/registry.json (generated: python3 tools/gen_registry.py). Shared with the engine.
from axc_registry import OPS, BUILTIN_FAIL, USER_FAILURE_BASE, REPS, DEVICES, SERVICES, BUILTINS, REGISTRY_DIGEST, BUILTIN_SIGS, FORMS, APP_CALLS, APP_CONTRACTS, KNOWN_EFFECTS

def uv(n):
    out = bytearray()
    while True:
        b, n = n & 127, n >> 7
        if n: out.append(b | 128)
        else: out.append(b); return bytes(out)
def zz(n): return uv(2 * n if n >= 0 else -2 * n - 1)

CUR_POS = [None]  # source position of the expression being generated (recorded per instruction for --annex)
EMITTED = set()   # mnemonics assembled into the output; logged for tools/evidence.py (AXC_OPCODE_LOG)

class FnCode:
    def __init__(self, nparams, name='?'):
        self.nparams, self.nregs, self.ins, self.labels = nparams, nparams, [], {}
        self.name, self.pos, self.offs = name, [], []
        self.exact_reuse = {}
        self.origins = {}   # ('F', name) / ('E', effect) -> first site in this body (diagnostics only)
    def reg(self): self.nregs += 1; return self.nregs - 1
    def label(self): return object()
    def place(self, l):
        self.labels[l] = len(self.ins)
        self.exact_reuse.clear()

    def emit(self, op, *a):
        # Only explicitly admitted scalar operations participate. Every other
        # instruction is a barrier, including calls, writes, effects and jumps.
        self.exact_reuse.clear()
        self.ins.append((op, a)); self.pos.append(CUR_POS[0])

    def truncate(self, mark):
        # Removed instructions may have defined registers the reuse table
        # still names; forget them so no MOVE copies a never-computed value.
        del self.ins[mark:]
        self.exact_reuse.clear()

    def emit_exact(self, op, dst, *args):
        """Reuse a completed exact integer operation within a straight-line run."""
        if op not in ('ADD', 'SUB', 'MUL', 'NEG') or dst in args:
            self.emit(op, dst, *args)
            return
        # A destination may be overwritten by a later instruction.
        if len(self.exact_reuse) >= 64:
            self.exact_reuse.clear()
        else:
            self.exact_reuse = {
                k: v for k, v in self.exact_reuse.items()
                if dst != v and dst not in k[1]
            }
        key = (op, tuple(sorted(args)) if op in ('ADD', 'MUL') else args)
        prev = self.exact_reuse.get(key)
        self.ins.append((op, (dst, *args)) if prev is None else ('MOVE', (dst, prev)))
        self.pos.append(CUR_POS[0])
        if prev is None:
            self.exact_reuse[key] = dst
    def assemble(self):
        offs = [0] * (len(self.ins) + 1)
        for _ in range(20):
            out, new = [], []
            for op, a in self.ins:
                new.append(sum(map(len, out)))
                out.append(self.encode(op, a, offs))
            new.append(sum(map(len, out)))
            if new == offs: self.offs = new; return b''.join(out)
            offs = new
        raise CompileError("internal: jump layout did not converge")
    def encode(self, op, a, offs):
        EMITTED.add(op)
        code, spec = OPS[op]; b = bytearray(uv(code)); a = list(a)
        for s in spec:
            v = a.pop(0)
            if s == 'i': b += zz(v)
            elif s == 'j': b += uv(offs[self.labels[v]])
            elif s == 'L': b += uv(len(v)) + b''.join(uv(x) for x in v)
            elif s == 'P': b += uv(len(v)) + b''.join(uv(c) + uv(r) for c, r in v)
            else: b += uv(v)
        return bytes(b)

# ====================================================================== analysis + generation
class ContextProbe:
    """axc --at (docs/CONTEXT.md): remembers, for one offset of the root source, the scope of the nearest
    expression or statement boundary at or before it, per compiled instance of the enclosing definition,
    and the checks there that the checker could not prove. Off (None) unless --at is given."""
    def __init__(self, target, owner):
        self.target, self.owner = target, owner
        self.stack, self.best, self.open = [], {}, {}
    def key(self):
        return next((k for k in reversed(self.stack) if k[0] == self.owner), self.stack[-1] if self.stack else None)
    def see(self, pos, sc):
        if pos is None or pos < 0 or pos > self.target or sc.owner != self.owner: return
        k = self.key(); cur = self.best.get(k)
        if cur is None or pos >= cur[0]: self.best[k] = (pos, {**sc.home, **sc.env}, sc.facts.copy())
    def obligation(self, sc, **o):
        if sc.owner == self.owner: self.open.setdefault(self.key(), []).append(o)
PROBE = [None]
class Bind:
    __slots__ = ('t', 'reg', 'atom', 'fn')
    def __init__(self, t, reg, atom=None, fn=None): self.t, self.reg, self.atom, self.fn = t, reg, atom, fn
class FnVal:
    """A function value known at compile time: a lambda (with its defining scope) or a definition."""
    def __init__(self, lam=None, scope=None, defn=None): self.lam, self.scope, self.defn = lam, scope, defn
class ParamFn:
    """A function value received as a parameter: a closure in a register, compiled for one signature."""
    def __init__(self, key): self.key = key
class Scope:
    def __init__(self, comp, code, owner, env=None, facts=None, dims=None):
        self.comp, self.code, self.owner = comp, code, owner
        self.env = dict(env or {}); self.facts = facts.copy() if facts else Facts(); self.dims = dims
        self.home = {}      # names of the defining scope a function value may still capture (axc --at only)
    def child(self):
        s = Scope(self.comp, self.code, self.owner, self.env, self.facts, self.dims); s.home = self.home; return s
class Spec:
    def __init__(self, fid): self.fid, self.result, self.F, self.E, self.pre, self.code, self.done = fid, None, frozenset(), frozenset(), [], None, False

class R:                                   # result of analysing an expression
    __slots__ = ('reg', 't', 'F', 'E', 'fn')
    def __init__(self, reg, t, F=frozenset(), E=frozenset(), fn=None): self.reg, self.t, self.F, self.E, self.fn = reg, t, frozenset(F), frozenset(E), fn

PRELUDE = r'''
sum(xs) = fold(0, xs, (s, x) -> s + x)
mean(xs) = need len(xs) > 0 !Empty; sum(xs) / len(xs)
split(t, c) =
  cuts = [i | i <- 0..len(t) - 1, t[i] == c];
  [slice(t, j == 0 ? true → 0 | false → cuts[j - 1] + 1, j == len(cuts) ? true → len(t) | false → cuts[j]) | j <- 0..len(cuts)]
join(xs, sep) = r = fold({out: "", first: true}, xs, (s, x) -> s.first ? true → {out: x, first: false} | false → {out: s.out ++ sep ++ x, first: false}); r.out
'''
BUDGET_LIMITS = ('steps', 'cells', 'ms')        # engine mask bits 1, 2, 4

class Compiler:
    def __init__(self, src, path=None, roots=None, fullname=None):
        self.src, self.fullname = src, fullname
        _, (pdefs, _) = parse_module(PRELUDE, base=-10**9)     # negative positions: reported as 'prelude'
        self.loader = Loader(BUILTINS, {d.name for d in pdefs}, roots if roots is not None else module_roots(EXTRA_ROOTS))
        self.root = self.loader.load(src, path, root=True)
        self.aliases = self.root.aliases
        udefs = self.root.defs
        mdefs = [d for m in self.loader.modules if m is not self.root for d in m.defs]
        self.defs = {}
        for d in pdefs + mdefs + udefs:
            if d.name in self.defs and d not in pdefs: self.err(d.pos, f"'{d.name}' defined twice")
            self.defs[d.name] = d
        for d in pdefs: d.f.setdefault('export', False)
        self.user = {d.name for d in udefs}
        self.imported = {d.name for d in mdefs}
        self.specs, self.order = {}, []
        self.funcs = []                       # FnCode or None, by fid
        self.consts, self.cidx = [], {}
        self.fails = {}                       # user failure name -> code
        self.need_at = {}                     # source offset of an unproven need -> (its text, its failure)
        self.warnings = []
        self.fnvals, self.demand = {}, {}     # function-value key -> FnVal / (fid, argument types)
        self.uniq = 0
        self.recursive_calls = []             # (caller def, callee def, [arg Lin], facts, scope atoms of caller params)
        self.scc = self.sccs()
    def err(self, pos, msg): raise CompileError(f"{self.loader.where(pos) if pos is not None and pos >= 0 else 'prelude'}: {msg}")
    def warn(self, pos, msg):
        w = f"{self.loader.where(pos)}: {msg}"
        if w not in self.warnings: self.warnings.append(w)
    def const(self, s):
        if s not in self.cidx: self.cidx[s] = len(self.consts); self.consts.append(s)
        return self.cidx[s]
    def fcode(self, name):
        if name in BUILTIN_FAIL: return BUILTIN_FAIL[name]
        if name not in self.fails: self.fails[name] = USER_FAILURE_BASE + len(self.fails)
        return self.fails[name]
    def fresh(self, base='v'): self.uniq += 1; return (base, self.uniq)
    # ------------------------------------------------------------ call graph for recursion
    def sccs(self):
        def calls(n, out):
            if isinstance(n, Node):
                if n.kind == 'call' and n.fn in self.defs: out.add(n.fn)
                if n.kind == 'name' and n.name in self.defs: out.add(n.name)
                for v in n.f.values(): calls(v, out)
            elif isinstance(n, (list, tuple)):
                for v in n: calls(v, out)
            return out
        g = {k: calls(d.body, set()) for k, d in self.defs.items()}
        comp, idx, low, st, on, n = {}, {}, {}, [], set(), [0]
        def visit(v):
            idx[v] = low[v] = n[0]; n[0] += 1; st.append(v); on.add(v)
            for w in g[v]:
                if w not in idx: visit(w); low[v] = min(low[v], low[w])
                elif w in on: low[v] = min(low[v], idx[w])
            if low[v] == idx[v]:
                group = set()
                while True:
                    w = st.pop(); on.discard(w); group.add(w)
                    if w == v: break
                rec = len(group) > 1 or v in g[v]
                for w in group: comp[w] = frozenset(group) if rec else None
        sys.setrecursionlimit(10000)
        for v in g:
            if v not in idx: visit(v)
        return comp
    # ------------------------------------------------------------ types from annotations
    def tyann(self, t, pos):
        if t is None: return None
        if t[0] == 'RecT': return ('Rec', tuple(sorted((n, self.tyann(x, pos)) for n, x in t[1])))
        if t[0] == 'SeqT':
            if t[1] != 'Seq': self.err(pos, f"unknown type constructor {t[1]}")
            return ('Seq', self.tyann(t[2], pos))
        n = t[1]
        base = {'N': 'N', 'I': 'I', 'Q': 'Q', 'U8': 'U8', 'B': 'B', 'Ch': 'Ch', 'Text': TEXT, 'Bytes': BYTES, 'Rgb': RGB, 'Unit': 'Unit'}
        if n in base: return base[n]
        if n in DEVICES: return ('Dev', n)
        if n in self.aliases: return self.tyann(self.aliases[n], pos)
        self.err(pos, f"unknown type '{n}'")
    # ------------------------------------------------------------ specializations
    def spec(self, name, argtypes, pos):
        d = self.defs[name]
        if len(argtypes) != len(d.params): self.err(pos, f"{name} takes {len(d.params)} argument(s), got {len(argtypes)}")
        pts = []
        for (pn, ann, ppos), at in zip(d.params, argtypes):
            t = self.tyann(ann, ppos)
            if t is not None:
                if not sub(at, t): self.err(pos, f"{name}: argument {pn} must be {show(t)}, got {show(at)}")
                pts.append(t)
            else: pts.append(at)
        key = (name, tuple(pts))
        sp = self.specs.get(key)
        if sp is None:
            sp = self.specs[key] = Spec(len(self.funcs)); self.funcs.append(None); self.order.append(key)
            sp.busy = False
            # A declared result domain is the assumption a recursive call starts from (instead of
            # Never); check_signature then proves the body stays within it, so the assumption holds.
            if d.ann is not None: sp.result = self.tyann(d.ann, d.pos)
        if sp.done or sp.busy: return sp, pts
        sp.busy = True
        summary = lambda: (sp.result, sp.F, sp.E, tuple((n, tuple(g.key() for g in ge), tuple(x.key() for x in ne)) for n, ge, ne in sp.pre))
        for _ in range(12):
            before = summary()
            self.gen_def(d, pts, sp)
            if summary() == before: break
        else:
            self.err(d.pos, f"{name}: result domain does not stabilize; annotate it")
        sp.busy = False; sp.done = True
        self.check_signature(d, sp)
        return sp, pts
    def check_signature(self, d, sp):
        """A declared result domain is checked for every definition. An exported definition's declared
        signature (result, failures !F, effects @E) is checked against what its body does, and is then
        all a caller sees: callers depend on the signature, not on the body (locality)."""
        shown = d.f.get('source_name', d.name)
        unknown = set(d.effects or ()) - KNOWN_EFFECTS
        if unknown:
            self.err(d.pos, 'unknown effect ' + ' '.join(sorted(unknown)))
        if d.ann is not None:
            want = self.tyann(d.ann, d.pos)
            if not sub(sp.result, want):
                self.err(d.pos, f"{shown}: result is {show(sp.result)}, which is not within the declared {show(want)}")
        exported = d.f.get('export', False)
        if not exported and d.fails is None and d.effects is None: return
        label = ('exported ' if exported else '') + shown
        pre_names = {p[0] for p in sp.pre}
        undeclared = sorted(set(sp.Fall) - (d.fails or set())) if exported or d.fails is not None else []
        if undeclared:
            self.err(d.pos, f"{label} can fail with {' '.join('!' + f for f in undeclared)}, which its signature does not declare"
                     f" (declared: {' '.join('!' + f for f in sorted(d.fails)) or 'none'}; inferred: {' '.join('!' + f for f in sorted(sp.Fall))})"
                     + ''.join(self.origin_lines(sp, 'F', f) for f in undeclared)
                     + f"\n  fix: add {' '.join('!' + f for f in undeclared)} to the signature, handle the failure inside, or prove the check")
        eff = sorted(set(sp.E) - (d.effects or set())) if exported or d.effects is not None else []
        if eff:
            self.err(d.pos, f"{label} has effect(s) {' '.join(eff)}, which its signature does not declare"
                     f" (declared: {' '.join(sorted(d.effects)) or 'none'}; inferred: {' '.join(sorted(sp.E))})"
                     + ''.join(self.origin_lines(sp, 'E', x) for x in eff)
                     + f"\n  fix: add {' '.join(eff)} to the signature, or remove the use")
        extra = sorted((d.fails or set()) - set(sp.Fall)) + sorted((d.effects or set()) - set(sp.E))
        if extra:
            self.warn(d.pos, f"{label} declares {' '.join(('!' + x) if x[0] not in '@>' else x for x in extra)} but cannot produce it (allowed: the signature may be wider than the body)")
        if exported and not getattr(sp, 'sealed', False):
            sp.result = want
            sp.F = frozenset(d.fails - (pre_names - set(sp.F)))   # precondition failures stay conditional on the call
            sp.Fall = frozenset(d.fails)
            sp.E = frozenset(d.effects)
            sp.sealed = True
    def gen_def(self, d, pts, sp):
        CUR_POS[0] = d.pos
        probe = PROBE[0]
        if probe:
            pk = (d.name, tuple(pts)); probe.stack.append(pk); probe.best[pk] = None; probe.open[pk] = []
        code = FnCode(len(pts), d.f.get('source_name', d.name)); sc = Scope(self, code, d.name)
        params = []
        for i, ((pn, _, _), t) in enumerate(zip(d.params, pts)):
            a = ('p', d.name, i)
            fnv = ParamFn(t[1]) if isinstance(t, tuple) and t[0] == 'Fn' and len(t) == 2 else None
            sc.env[pn] = Bind(t, i, a, fnv); params.append(a)
            self.domain_facts(sc, t, atom(a))
        lead, rest = [], list(d.body)
        while rest and rest[0].kind == 'need' and self.only_params(rest[0].cond, {p[0] for p in d.params}):
            lead.append(rest.pop(0))
        pre = []
        for nd in lead:
            ge, ne = self.cond_facts(nd.cond, sc, True)
            pre.append((nd.fail, tuple(ge), tuple(ne)))
        r, F_rest = self.body(d.body, sc, lead_skip=len(lead))
        code.emit('RET', r.reg)
        sp.code, sp.result, sp.E, sp.pre = code, r.t, r.E, pre
        sp.F = frozenset(r.F)
        sp.Fall = frozenset(F_rest | {p[0] for p in pre})
        self.funcs[sp.fid] = code
        if probe: probe.stack.pop()
    def only_params(self, n, names):
        if isinstance(n, Node):
            if n.kind == 'name' and n.name not in names: return False
            if n.kind == 'call' and n.fn != 'len': return False
            return all(self.only_params(v, names) for v in n.f.values())
        if isinstance(n, (list, tuple)): return all(self.only_params(v, names) for v in n)
        return True
    def origin_lines(self, sp, kind, name):
        """Lines naming where failure / effect `name` first arises in the body of sp, and for an unproven
        need, the predicate, the facts known there and values they allow."""
        o = getattr(sp.code, 'origins', {}).get((kind, name))
        label = ('!' if kind == 'F' else '') + name
        if o is None: return f"\n  {label}: from a precondition (a leading need on the parameters)"
        at = self.loader.where(o['pos']) if o['pos'] is not None and o['pos'] >= 0 else 'prelude'
        if o['kind'] == 'need':
            what = "is a precondition: a caller that cannot prove it gets " + label if o['pre'] else "is not proven"
            out = f"\n  {label}: `{o['text'].strip()}` at {at} {what}"
            if not o['pre']:
                ge, ne = o['goals']
                for l in explain_unproven(o['facts'], o['names'], ge) + explain_unproven(o['facts'], o['names'], ne, '!='):
                    out += f"\n    {l}"
            return out
        how = f"a call to {o['fn']}" if o['kind'] == 'call' and o['fn'] else self.snippet(o['pos'])
        return f"\n  {label}: from {how} at {at}"
    def snippet(self, pos):
        if pos is None or pos < 0: return 'the prelude'
        t = self.srctext(pos, pos + 60).split('\n')[0].strip()
        return f"`{t}`" if t else 'here'
    def why_not(self, sc, l, rel='>='):
        """'; needs ...; known: ...; not ruled out: ...' for a linear goal the checker could not prove."""
        if l is None: return ''
        lines = explain_unproven(sc.facts, scope_names({**sc.home, **sc.env}), [l], rel)
        return ''.join(f"\n  {x}" for x in lines)
    def domain_facts(self, sc, t, l):
        if t in ('N', 'U8'): sc.facts.add_ge(l)
        if t == 'U8': sc.facts.add_ge(const(255) - l)
    # ------------------------------------------------------------ bodies
    def body(self, items, sc, lead_skip=0):
        F, E = set(), set()
        last = None
        for k, it in enumerate(items):
            if it.kind == 'need':
                r = self.expr(it.cond, sc)
                if r.t != 'B': self.err(it.pos, f"need expects a condition (B), got {show(r.t)}")
                proven = self.cond_true(it.cond, sc)
                F |= r.F; E |= r.E
                if not proven:
                    goals = self.cond_facts(it.cond, sc, True)
                    if it.pos >= 0: self.need_at[it.pos] = (self.srctext(it.pos, it.end).strip(), it.fail)
                    sc.code.origins.setdefault(('F', it.fail), {
                        'pos': it.pos, 'kind': 'need', 'text': self.srctext(it.pos, it.end) if it.pos >= 0 else '',
                        'pre': k < lead_skip, 'facts': sc.facts.copy(), 'names': scope_names({**sc.home, **sc.env}), 'goals': goals})
                    outer, CUR_POS[0] = CUR_POS[0], it.pos   # the FAIL instruction maps back to this need (--where)
                    ok = sc.code.label(); sc.code.emit('JT', r.reg, ok); sc.code.emit('FAIL', self.fcode(it.fail)); sc.code.place(ok)
                    CUR_POS[0] = outer
                    if k >= lead_skip: F.add(it.fail)
                    if PROBE[0] and k >= lead_skip:
                        PROBE[0].obligation(sc, pos=it.pos, kind='need', fail=it.fail, text=self.src[it.pos:it.end] if it.pos >= 0 else '')
                ge, ne = self.cond_facts(it.cond, sc, True)
                for g in ge: sc.facts.add_ge(g)
                for n in ne: sc.facts.add_ne(n)
            elif it.kind == 'bind':
                if it.name in BUILTINS or it.name in self.defs: self.err(it.pos, f"'{it.name}' names a capability")
                r = self.expr(it.expr, sc)
                F |= r.F; E |= r.E
                b = Bind(r.t, r.reg, self.fresh(), r.fn)
                self.bind_facts(sc, b, it.expr)     # facts about the value, read before the name is (re)bound
                sc.env[it.name] = b
            else:
                r = self.expr(it.expr, sc)
                F |= r.F; E |= r.E
                last = r
            if PROBE[0] and 'after' in it.f: PROBE[0].see(it.after, sc)
        return R(last.reg, last.t, F | last.F, E | last.E), F
    def bind_facts(self, sc, b, e):
        if isint(b.t):
            self.domain_facts(sc, b.t, atom(b.atom))
            sc.facts.add_eq(self.lin(e, sc) - atom(b.atom) if self.lin(e, sc) is not None else None)
        if isinstance(b.t, tuple) and b.t[0] == 'Seq':
            ln = atom(('len', b.atom)); sc.facts.add_ge(ln)
            ext = self.extent(e, sc)
            if ext is not None: sc.facts.add_eq(ext - ln)
    # ------------------------------------------------------------ linear views
    def lin(self, e, sc):
        k = e.kind
        if k == 'int': return const(e.value)
        if k == 'name':
            b = sc.env.get(e.name)
            return atom(b.atom) if b and isint(b.t) and b.atom else None
        if k == 'neg':
            a = self.lin(e.a, sc); return a.scale(-1) if a else None
        if k == 'bin' and e.op in '+-*':
            a, b = self.lin(e.a, sc), self.lin(e.b, sc)
            if a is None or b is None: return None
            if e.op == '+': return a + b
            if e.op == '-': return a - b
            if not a.c: return b.scale(a.k)
            if not b.c: return a.scale(b.k)
            x, y = a.single(), b.single()
            return atom(('mul',) + tuple(sorted([x, y], key=repr))) if x and y else None
        if k == 'bin' and e.op == '%':           # the remainder as its own atom; its bounds are facts (x_bin)
            a, b = self.lin(e.a, sc), self.lin(e.b, sc)
            return atom(('mod', a.key(), b.key())) if a is not None and b is not None else None
        if k == 'bin' and e.op == '//' and e.b.kind == 'int' and e.b.value >= 2:   # quotient by a constant: facts in x_bin
            a = self.lin(e.a, sc)
            return atom(('idiv', a.key(), e.b.value)) if a is not None else None
        if k == 'call' and e.fn == 'len' and len(e.args) == 1: return self.extent(e.args[0], sc)
        if k == 'call' and e.fn == 'powmod' and len(e.args) == 3:   # its own atom; bounds in b_powmod
            xs = [self.lin(a, sc) for a in e.args]
            return atom(('powmod',) + tuple(x.key() for x in xs)) if all(x is not None for x in xs) else None
        if k == 'call' and e.fn == 'bitlen' and len(e.args) == 1:   # its own atom; bounds in b_bitlen
            a = self.lin(e.args[0], sc)
            return atom(('bitlen', a.key())) if a is not None else None
        if k == 'call' and e.fn == 'isqrt' and len(e.args) == 1:    # its own atom; bounds in b_isqrt
            a = self.lin(e.args[0], sc)
            return atom(('isqrt', a.key())) if a is not None else None
        if k == 'call' and e.fn in BITOPS and len(e.args) == 2:   # band/bor/xor/shl/shr as their own atom; bounds in bitop()
            a, b = self.lin(e.args[0], sc), self.lin(e.args[1], sc)
            return atom((e.fn, a.key(), b.key())) if a is not None and b is not None else None
        if k == 'field' and e.a.kind == 'name' and sc.dims and e.a.name == sc.dims[0] and e.name in ('w', 'h'):
            return atom(('dim', sc.dims[1], e.name))
        return None
    def extent(self, e, sc):
        k = e.kind
        if k == 'seq': return const(len(e.items))
        if k == 'text': return const(len(e.value))
        if k == 'name':
            b = sc.env.get(e.name)
            return atom(('len', b.atom)) if b and b.atom and isinstance(b.t, tuple) and b.t[0] == 'Seq' else None
        if k == 'range' and e.step is None:
            lo, hi = self.lin(e.lo, sc), self.lin(e.hi, sc)
            if lo is not None and hi is not None and sc.facts.ge0(hi - lo + const(1)): return hi - lo + const(1)
            return None
        if k == 'bin' and e.op == '++':
            a, b = self.extent(e.a, sc), self.extent(e.b, sc)
            return a + b if a is not None and b is not None else None
        if k == 'comp' and len(e.clauses) == 1 and e.clauses[0][0] == 'gen':
            return self.extent(e.clauses[0][2], sc)
        if k == 'call' and e.fn == 'sample' and len(e.args) == 2: return self.lin(e.args[1], sc)
        if k == 'call' and e.fn in ('shuffle',) and len(e.args) == 1: return self.extent(e.args[0], sc)
        if k == 'call' and e.fn == 'sort' and len(e.args) == 2: return self.extent(e.args[1], sc)
        if k == 'observe' and len(e.sel) == 2:
            inner = sc.child(); inner.dims = (e.dev, 'probe')
            xs, ys = self.extent(e.sel[0], inner), self.extent(e.sel[1], inner)
            if xs is not None and ys is not None:
                if not xs.c: return ys.scale(xs.k)
                if not ys.c: return xs.scale(ys.k)
        return None
    def cond_facts(self, e, sc, truth):
        k = e.kind
        if k == 'not': return self.cond_facts(e.a, sc, not truth)
        if k == 'and' and truth or k == 'or' and not truth:
            g1, n1 = self.cond_facts(e.a, sc, truth); g2, n2 = self.cond_facts(e.b, sc, truth)
            return g1 + g2, n1 + n2
        if k == 'cmp':
            a, b = self.lin(e.a, sc), self.lin(e.b, sc)
            if a is None or b is None: return [], []
            op = e.op if truth else {'==': '!=', '!=': '==', '<': '>=', '>=': '<', '>': '<=', '<=': '>'}[e.op]
            if op == '>=': return [a - b], []
            if op == '>': return [a - b - const(1)], []
            if op == '<=': return [b - a], []
            if op == '<': return [b - a - const(1)], []
            if op == '==': return [a - b, b - a], []
            return [], [a - b]
        return [], []
    def cond_true(self, e, sc):
        ge, ne = self.cond_facts(e, sc, True)
        if not ge and not ne: return False
        if e.kind not in ('cmp', 'and'): return False
        return all(sc.facts.ge0(g) for g in ge) and all(sc.facts.ne0(n) for n in ne)
    def refine(self, t, e, sc):
        if t == 'I' and sc.facts.ge0(self.lin(e, sc)): return 'N'
        return t
    # ------------------------------------------------------------ expressions
    def expr(self, e, sc):
        m = getattr(self, 'x_' + e.kind, None)
        if m is None: self.err(e.pos, f"'{e.kind}' is not supported")
        outer, CUR_POS[0] = CUR_POS[0], e.pos
        if PROBE[0]: PROBE[0].see(e.pos, sc)
        try:
            r = m(e, sc)
            if r is not None and (r.F or r.E):
                org = sc.code.origins
                for f in r.F: org.setdefault(('F', f), {'pos': e.pos, 'kind': e.kind, 'fn': e.f.get('fn')})
                for x in r.E: org.setdefault(('E', x), {'pos': e.pos, 'kind': e.kind, 'fn': e.f.get('fn')})
            return r
        finally: CUR_POS[0] = outer
    def x_int(self, e, sc):
        r = sc.code.reg(); sc.code.emit('LINT', r, e.value); return R(r, 'N' if e.value >= 0 else 'I')
    def x_bool(self, e, sc):
        r = sc.code.reg(); sc.code.emit('LBOOL', r, int(e.value)); return R(r, 'B')
    def x_text(self, e, sc):
        r = sc.code.reg(); sc.code.emit('LTXT', r, self.const(e.value)); return R(r, TEXT)
    def x_char(self, e, sc):
        r = sc.code.reg(); sc.code.emit('LCH', r, ord(e.value)); return R(r, 'Ch')
    def x_name(self, e, sc):
        b = sc.env.get(e.name)
        if b: return R(b.reg, b.t, fn=b.fn)
        if e.name == 'scr0':
            r = sc.code.reg(); sc.code.emit('DEV', r, DEVICES['Scr']); return R(r, ('Dev', 'Scr'))
        if e.name in self.defs: return R(None, ('Fn',), fn=FnVal(defn=e.name))
        self.err(e.pos, f"unknown name '{e.name}'")
    def x_neg(self, e, sc):
        a = self.expr(e.a, sc)
        if not isnum(a.t): self.err(e.pos, f"'-' expects a number, got {show(a.t)}")
        r = sc.code.reg(); (sc.code.emit_exact if isint(a.t) else sc.code.emit)('NEG', r, a.reg)
        return R(r, self.refine('Q' if a.t == 'Q' else 'I', e, sc), a.F, a.E)
    def x_not(self, e, sc):
        a = self.expr(e.a, sc)
        if a.t != 'B': self.err(e.pos, f"not expects B, got {show(a.t)}")
        r = sc.code.reg(); sc.code.emit('NOT', r, a.reg); return R(r, 'B', a.F, a.E)
    def x_bin(self, e, sc):
        a = self.expr(e.a, sc); b = self.expr(e.b, sc)
        F, E = a.F | b.F, a.E | b.E
        r = sc.code.reg(); op = e.op
        if op == '++':
            if not (isinstance(a.t, tuple) and a.t[0] == 'Seq' and isinstance(b.t, tuple) and b.t[0] == 'Seq'):
                self.err(e.pos, f"'++' joins sequences, got {show(a.t)} and {show(b.t)}")
            t = join(a.t, b.t)
            if t[0] == 'Union': self.err(e.pos, f"'++' of {show(a.t)} and {show(b.t)}")
            sc.code.emit('CAT', r, a.reg, b.reg); return R(r, t, F, E)
        if a.t in (None, 'Any') or b.t in (None, 'Any'):
            # A recursive result not known yet (fixpoint pass), or an element of a sequence with no known
            # element type: [] (manual 1: [] : Seq[T] for any T), whose elements are never reached.
            known = a.t if b.t in (None, 'Any') else b.t
            known = None if known == 'Any' else known
            sc.code.emit({'+': 'ADD', '-': 'SUB', '*': 'MUL', '/': 'DIV', '//': 'IDIV', '%': 'MOD'}[op], r, a.reg, b.reg)
            return R(r, None if known is None else ('Q' if op == '/' else known), F, E)
        if not (isnum(a.t) and isnum(b.t)): self.err(e.pos, f"'{op}' expects numbers, got {show(a.t)} and {show(b.t)}")
        if op in '+*':
            t = 'N' if sub(a.t, 'N') and sub(b.t, 'N') else 'I' if isint(a.t) and isint(b.t) else 'Q'
            (sc.code.emit_exact if isint(a.t) and isint(b.t) else sc.code.emit)('ADD' if op == '+' else 'MUL', r, a.reg, b.reg)
        elif op == '-':
            t = 'I' if isint(a.t) and isint(b.t) else 'Q'; (sc.code.emit_exact if t == 'I' else sc.code.emit)('SUB', r, a.reg, b.reg)
        elif op == '/':
            t = 'Q'; sc.code.emit('DIV', r, a.reg, b.reg)
            if not sc.facts.ne0(self.lin(e.b, sc)): F |= {'Div0'}; self.open_check(sc, e.pos, 'Div0', "divisor of '/' is not proven != 0")
        else:
            if not (isint(a.t) and isint(b.t)): self.err(e.pos, f"'{op}' needs integers, got {show(a.t)} and {show(b.t)}")
            if op == '//':
                t = 'N' if sub(a.t, 'N') and sub(b.t, 'N') else 'I'; sc.code.emit('IDIV', r, a.reg, b.reg)
                q, la = self.lin(e, sc), self.lin(e.a, sc)
                if q is not None and la is not None:   # a // c for a constant c >= 2 (Euclidean: 0 <= a - c*q <= c - 1)
                    c = e.b.value
                    sc.facts.add_ge(la - q.scale(c)); sc.facts.add_ge(q.scale(c) - la + const(c - 1))
                    if sc.facts.ge0(la): sc.facts.add_ge(q)
                    if sc.facts.ge0(la - const(1)): sc.facts.add_ge(la - q - const(1))   # a >= 1: a // c < a
            else:
                t = 'N'; sc.code.emit('MOD', r, a.reg, b.reg)
                m, lb = self.lin(e, sc), self.lin(e.b, sc)
                if m is not None:                   # manual 2, Euclidean: 0 <= a % b < |b|
                    sc.facts.add_ge(m)
                    if sc.facts.ge0(lb - const(1)): sc.facts.add_ge(lb - const(1) - m)
                    elif sc.facts.ge0(lb.scale(-1) - const(1)): sc.facts.add_ge(lb.scale(-1) - const(1) - m)
            if not sc.facts.ne0(self.lin(e.b, sc)): F |= {'Div0'}; self.open_check(sc, e.pos, 'Div0', f"divisor of '{op}' is not proven != 0")
        return R(r, self.refine(t, e, sc), F, E)
    def open_check(self, sc, pos, fail, what):
        if PROBE[0]: PROBE[0].obligation(sc, pos=pos, kind='check', fail=fail, text=what)
    def x_cmp(self, e, sc):
        if e.op in ('==', '!=') and e.a.kind == 'bin' and e.a.op == '%' and e.a.b.kind == 'int' and e.a.b.value == 2 and e.b.kind == 'int':
            self.warn(e.pos, "rebuilds the indexed capability even(n) (manual 10/11): use even(...)")
        a = self.expr(e.a, sc); b = self.expr(e.b, sc)
        if a.t is not None and b.t is not None:
            j = join(a.t, b.t)
            same = isnum(a.t) and isnum(b.t) or not (isinstance(j, tuple) and j[0] == 'Union')
            if e.op in ('==', '!='): ok = same
            else: ok = isnum(a.t) and isnum(b.t) or a.t == b.t == 'Ch' or (same and isinstance(j, tuple) and j[0] == 'Seq')
            if not ok or 'Unit' in (a.t, b.t) or (isinstance(j, tuple) and j[0] in ('Fn', 'Dev')):
                self.err(e.pos, f"cannot compare {show(a.t)} with {show(b.t)}")
        r = sc.code.reg(); op = e.op
        if op == '==': sc.code.emit('EQ', r, a.reg, b.reg)
        elif op == '!=': sc.code.emit('EQ', r, a.reg, b.reg); sc.code.emit('NOT', r, r)
        elif op == '<': sc.code.emit('LT', r, a.reg, b.reg)
        elif op == '<=': sc.code.emit('LE', r, a.reg, b.reg)
        elif op == '>': sc.code.emit('LT', r, b.reg, a.reg)
        else: sc.code.emit('LE', r, b.reg, a.reg)
        return R(r, 'B', a.F | b.F, a.E | b.E)
    def x_and(self, e, sc, is_or=False):
        a = self.expr(e.a, sc)
        if a.t != 'B': self.err(e.pos, f"{'or' if is_or else 'and'} expects B, got {show(a.t)}")
        r = sc.code.reg(); end = sc.code.label()
        sc.code.emit('MOVE', r, a.reg); sc.code.emit('JT' if is_or else 'JF', r, end)
        inner = sc.child()
        ge, ne = self.cond_facts(e.a, sc, not is_or)
        for g in ge: inner.facts.add_ge(g)
        for n in ne: inner.facts.add_ne(n)
        b = self.expr(e.b, inner)
        if b.t != 'B': self.err(e.pos, f"{'or' if is_or else 'and'} expects B, got {show(b.t)}")
        sc.code.emit('MOVE', r, b.reg); sc.code.place(end)
        return R(r, 'B', a.F | b.F, a.E | b.E)
    def x_or(self, e, sc): return self.x_and(e, sc, True)
    def x_seq(self, e, sc):
        rs = [self.expr(x, sc) for x in e.items]
        t = None
        for x in rs: t = join(t, x.t)
        if t is not None and isinstance(t, tuple) and t[0] == 'Union': self.err(e.pos, "sequence elements must share one domain")
        r = sc.code.reg(); sc.code.emit('SEQ', r, [x.reg for x in rs])
        return R(r, ('Seq', t if t is not None else 'Any'), frozenset().union(*[x.F for x in rs]), frozenset().union(*[x.E for x in rs]))
    def x_rec(self, e, sc):
        names = [n for n, _ in e.fields]
        if len(set(names)) != len(names): self.err(e.pos, "duplicate record field")
        rs = [(n, self.expr(x, sc)) for n, x in e.fields]
        r = sc.code.reg(); sc.code.emit('REC', r, [(self.const(n), x.reg) for n, x in rs])
        t = ('Rec', tuple(sorted((n, x.t) for n, x in rs)))
        return R(r, t, frozenset().union(*[x.F for _, x in rs]), frozenset().union(*[x.E for _, x in rs]))
    def x_field(self, e, sc):
        if sc.dims and e.a.kind == 'name' and e.a.name == sc.dims[0] and e.name in ('w', 'h'):
            return R(sc.dims[2] if e.name == 'w' else sc.dims[3], 'N')
        a = self.expr(e.a, sc)
        if isinstance(a.t, tuple) and a.t[0] == 'Dev':
            self.err(e.pos, f"device dimensions are observations: write @{e.a.name if e.a.kind == 'name' else 's'}.{e.name}, or use them inside @…[…]")
        if not (isinstance(a.t, tuple) and a.t[0] == 'Rec'): self.err(e.pos, f"'.{e.name}' needs a record, got {show(a.t)}")
        ft = dict(a.t[1]).get(e.name)
        if ft is None: self.err(e.pos, f"record {show(a.t)} has no field '{e.name}'")
        r = sc.code.reg(); sc.code.emit('GET', r, a.reg, self.const(e.name))
        return R(r, ft, a.F, a.E)
    def x_index(self, e, sc):
        a = self.expr(e.a, sc); i = self.expr(e.i, sc)
        if not (isinstance(a.t, tuple) and a.t[0] == 'Seq'): self.err(e.pos, f"indexing needs a sequence, got {show(a.t)}")
        if not isint(i.t): self.err(e.pos, f"index must be an integer, got {show(i.t)}")
        li = self.lin(e.i, sc)
        if i.t == 'I' and not sc.facts.ge0(li): self.err(e.pos, "index is I and not proven >= 0 (manual 3: needs a fact or as N)" + self.why_not(sc, li))
        F = a.F | i.F
        ext = self.extent(e.a, sc)
        if not (li is not None and ext is not None and sc.facts.ge0(li) and sc.facts.ge0(ext - li - const(1))):
            F |= {'Oob'}; self.open_check(sc, e.pos, 'Oob', "index is not proven within 0 .. len - 1")
        r = sc.code.reg(); sc.code.emit('IDX', r, a.reg, i.reg)
        return R(r, a.t[1], F, a.E | i.E)
    def x_range(self, e, sc):
        lo = self.expr(e.lo, sc); hi = self.expr(e.hi, sc)
        F, E = lo.F | hi.F, lo.E | hi.E
        if not (isint(lo.t) and isint(hi.t)): self.err(e.pos, "range bounds must be integers")
        if e.step is not None:
            k = self.expr(e.step, sc)
            if not isint(k.t): self.err(e.pos, "range step must be an integer")
            if not sc.facts.ge0(self.lin(e.step, sc) - const(1) if self.lin(e.step, sc) else None):
                ls = self.lin(e.step, sc)
                self.err(e.pos, "range step must be proven > 0 (manual 3)" + self.why_not(sc, ls - const(1) if ls is not None else None))
            F, E, kreg = F | k.F, E | k.E, k.reg
        else:
            kreg = sc.code.reg(); sc.code.emit('LINT', kreg, 1)
        r = sc.code.reg(); sc.code.emit('RANGE', r, lo.reg, hi.reg, kreg)
        return R(r, ('Seq', 'I'), F, E)
    def x_as(self, e, sc):
        a = self.expr(e.a, sc); t = self.tyann(e.t, e.pos)
        if not (isnum(a.t) and isnum(t)): self.err(e.pos, f"'as' narrows numbers, got {show(a.t)} as {show(t)}")
        if sub(a.t, t): return R(a.reg, a.t if t != 'Q' else a.t, a.F, a.E)
        l = self.lin(e.a, sc); F = set(a.F)
        r = sc.code.reg()
        if t == 'I': sc.code.emit('ASI', r, a.reg); F.add('Range'); self.open_check(sc, e.pos, 'Range', "'as I' of a Q needs an integral value")
        elif t == 'N':
            if a.t == 'Q': sc.code.emit('ASI', r, a.reg); sc.code.emit('ASN', r, r); F.add('Range'); self.open_check(sc, e.pos, 'Range', "'as N' of a Q needs an integral value >= 0")
            else:
                sc.code.emit('ASN', r, a.reg)
                if not sc.facts.ge0(l): F.add('Range'); self.open_check(sc, e.pos, 'Range', "'as N' value is not proven >= 0")
        else:
            src = a.reg
            if a.t == 'Q': sc.code.emit('ASI', r, a.reg); src = r
            sc.code.emit('ASU8', r, src)
            if a.t == 'Q' or not (sc.facts.ge0(l) and sc.facts.ge0(const(255) - l if l else None)):
                F.add('Range'); self.open_check(sc, e.pos, 'Range', "'as U8' value is not proven within 0 .. 255")
        return R(r, t, F, a.E)
    def x_assert(self, e, sc):
        a = self.expr(e.a, sc); t = self.tyann(e.t, e.pos)
        if not sub(a.t, t):
            why = self.why_not(sc, self.lin(e.a, sc)) if t in ('N', 'U8') and a.t == 'I' else ''
            self.err(e.pos, f"assertion failed: {show(a.t)} is not provably {show(t)}" + why)
        return a
    def json_desc(self, t, pos):
        if t == TEXT: return 't'
        if isint(t): return 'n'
        if t == 'Q': return 'q'
        if t == 'B': return 'b'
        if t == 'Ch': return 'c'
        if t == 'Any': return 'a'
        if isinstance(t, tuple) and t[0] == 'Seq': return '[' + self.json_desc(t[1], pos) + ']'
        if isinstance(t, tuple) and t[0] == 'Rec': return '{' + ','.join(f"{n}:{self.json_desc(x, pos)}" for n, x in t[1]) + '}'
        self.err(pos, f"{show(t)} has no JSON form")
    def json_read_desc(self, t, pos):
        """Descriptor for dec(Json[T], …): like json_desc, but N, U8 and I are told apart (the engine checks them)."""
        if t == TEXT: return 't'
        if t in ('N', 'U8', 'I'): return {'N': 'N', 'U8': 'u', 'I': 'i'}[t]
        if t == 'Q': return 'q'
        if t == 'B': return 'b'
        if t == 'Ch': return 'c'
        if isinstance(t, tuple) and t[0] == 'Seq' and t[1] != 'Any': return '[' + self.json_read_desc(t[1], pos) + ']'
        if isinstance(t, tuple) and t[0] == 'Rec': return '{' + ','.join(f"{n}:{self.json_read_desc(x, pos)}" for n, x in t[1]) + '}'
        self.err(pos, f"dec(Json[…]) cannot read into {show(t)} (domains: N, I, U8, Q, B, Ch, Text, Seq[…], records)")
    def json_target(self, ann, pos):
        """The domain of dec(Json[T], …) and its descriptor. Inside T, the name Json stands for any JSON
        value kept as its own text (domain Text, descriptor J): a part whose shape varies, read later."""
        if ann[0] == 'RecT':
            parts = sorted((n, self.json_target(x, pos)) for n, x in ann[1])
            if len({n for n, _ in parts}) != len(parts): self.err(pos, "a record domain names a field twice")
            return (('Rec', tuple((n, tx) for n, (tx, _) in parts)),
                    '{' + ','.join(f"{n}:{d}" for n, (_, d) in parts) + '}')
        if ann[0] == 'SeqT' and ann[1] == 'Seq':
            tx, d = self.json_target(ann[2], pos)
            return ('Seq', tx), '[' + d + ']'
        if ann[0] != 'SeqT' and ann[1] == 'Json': return TEXT, 'J'
        if ann[0] != 'SeqT' and ann[1] in self.aliases: return self.json_target(self.aliases[ann[1]], pos)
        t = self.tyann(ann, pos)
        return t, self.json_read_desc(t, pos)
    def x_enc(self, e, sc, is_dec=False):
        if getattr(e, 'target', None) is not None and not (is_dec and e.rep == 'Json'):
            self.err(e.pos, "only dec(Json[T], …) takes a domain in brackets")
        if e.rep == 'Json':
            if is_dec:
                if e.target is None:
                    self.err(e.pos, "dec(Json, …) needs the domain to read into: dec(Json[{name: Text, n: N}], text)")
                t, desc = self.json_target(e.target, e.pos)
                a = self.expr(e.a, sc)
                if a.t != TEXT: self.err(e.pos, f"dec(Json[…], t) reads Text, got {show(a.t)}")
                r = sc.code.reg(); sc.code.emit('JSONDEC', r, a.reg, self.const(desc))
                return R(r, t, a.F | {'Parse'}, a.E)
            a = self.expr(e.a, sc)
            r = sc.code.reg(); sc.code.emit('JSON', r, a.reg, self.const(self.json_desc(a.t, e.pos)))
            return R(r, TEXT, a.F, a.E)
        if e.rep not in REPS: self.err(e.pos, f"unknown representation '{e.rep}'")
        a = self.expr(e.a, sc)
        sig = {('enc', 'Dec'): (lambda t: isnum(t), TEXT), ('enc', 'Hex2'): (lambda t: t == 'U8', TEXT),
               ('enc', 'Utf8'): (lambda t: t == TEXT, BYTES), ('enc', 'BoolText'): (lambda t: t == 'B', TEXT),
               ('dec', 'Dec'): (lambda t: t == TEXT, 'I'), ('dec', 'Hex2'): (lambda t: t == TEXT, 'U8'),
               ('dec', 'Utf8'): (lambda t: sub(t, BYTES), TEXT), ('dec', 'BoolText'): (lambda t: t == TEXT, 'B')}
        okf, rt = sig[('dec' if is_dec else 'enc', e.rep)]
        if not okf(a.t): self.err(e.pos, f"{'dec' if is_dec else 'enc'}({e.rep}, …) does not accept {show(a.t)}")
        r = sc.code.reg(); sc.code.emit('DEC' if is_dec else 'ENC', r, REPS[e.rep], a.reg)
        return R(r, rt, a.F | ({'Parse'} if is_dec else set()), a.E)
    def x_dec(self, e, sc): return self.x_enc(e, sc, True)
    def x_write(self, e, sc):
        if e.dev == 'File':
            if e.target is None: self.err(e.pos, ">File needs a path: >File[\"name.json\"] text")
            p = self.expr(e.target, sc); a = self.expr(e.value, sc)
            if p.t != TEXT: self.err(e.pos, f">File[path] needs a Text path, got {show(p.t)}")
            if a.t != TEXT and not sub(a.t, BYTES):
                self.err(e.pos, f">File writes Text or Bytes, got {show(a.t)} (use enc(Json, …) for structured data)")
            sc.code.emit('FWRITE', p.reg, a.reg)
            return R(sc.code.reg(), 'Unit', p.F | a.F | {'Io', 'Deny'}, p.E | a.E | {'>File'})
        if e.dev != 'Out': self.err(e.pos, f"'>' writes to Out or File, not {e.dev}")
        if e.target is not None: self.err(e.pos, ">Out takes no target")
        a = self.expr(e.value, sc)
        if a.t != TEXT and not sub(a.t, BYTES): self.err(e.pos, f">Out expects Text or Bytes, got {show(a.t)}")
        sc.code.emit('OUT', a.reg)
        return R(sc.code.reg(), 'Unit', a.F | {'Io'}, a.E | {'>Out'})
    def x_block(self, e, sc):
        r, _ = self.body(e.items, sc.child()); return r
    def x_lam(self, e, sc):
        return R(None, ('Fn',), fn=FnVal(lam=e, scope=sc))
    # ------------------------------------------------------------ comprehension
    def x_comp(self, e, sc, count_only=False):
        gens = [c for c in e.clauses if c[0] == 'gen']
        if not gens: self.err(e.pos, "a comprehension needs a generator")
        for c in e.clauses:
            if c[0] == 'pred' and c[1].kind == 'call' and c[1].fn == 'even' and gens and gens[0][2].kind == 'range' and gens[0][2].step is None \
                    and len(c[1].args) == 1 and c[1].args[0].kind == 'name' and c[1].args[0].name == gens[0][1]:
                self.warn(e.pos, "filter over a contiguous range is a stride: use 'a..b by 2' (manual 9)")
        out = sc.code.reg()
        if count_only:                        # only the number of elements is used: count, build nothing
            sc.code.emit('LINT', out, 0); one_c = sc.code.reg(); sc.code.emit('LINT', one_c, 1)
        else: sc.code.emit('SEQ', out, [])
        F, E = set(), set()
        elem = [None]
        def level(i, s):
            nonlocal F, E
            if i == len(e.clauses):
                mark = len(s.code.ins)
                h = self.expr(e.head, s); F |= h.F; E |= h.E
                elem[0] = join(elem[0], h.t)
                if count_only:
                    if not h.F and not h.E: s.code.truncate(mark)   # cannot fail, no effect: not evaluated
                    s.code.emit('ADD', out, out, one_c)
                else: s.code.emit('PUSH', out, out, h.reg)
                return
            c = e.clauses[i]
            if c[0] == 'pred':
                p = self.expr(c[1], s); F |= p.F; E |= p.E
                if p.t != 'B': self.err(c[3], f"comprehension predicate must be B, got {show(p.t)}")
                skip = s.code.label(); s.code.emit('JF', p.reg, skip)
                inner = s.child(); ge, ne = self.cond_facts(c[1], s, True)
                for g in ge: inner.facts.add_ge(g)
                for n in ne: inner.facts.add_ne(n)
                level(i + 1, inner); s.code.place(skip); return
            _, name, src, pos = c
            sr = self.expr(src, s); F |= sr.F; E |= sr.E
            if sr.t is not None and not (isinstance(sr.t, tuple) and sr.t[0] == 'Seq'): self.err(pos, f"generator needs a sequence, got {show(sr.t)}")
            n = s.code.reg(); s.code.emit('LEN', n, sr.reg)
            i_r = s.code.reg(); s.code.emit('LINT', i_r, 0)
            one = s.code.reg(); s.code.emit('LINT', one, 1)
            top, end, cont = s.code.label(), s.code.label(), s.code.label()
            s.code.place(top); c_r = s.code.reg(); s.code.emit('LT', c_r, i_r, n); s.code.emit('JF', c_r, end)
            x = s.code.reg(); s.code.emit('IDX', x, sr.reg, i_r)
            inner = s.child(); et = sr.t[1] if sr.t is not None else None   # None: a recursive result not known yet
            b = Bind(et, x, self.fresh()); inner.env[name] = b
            if isint(et):
                if src.kind == 'range':
                    lo, hi = self.lin(src.lo, s), self.lin(src.hi, s)
                    if lo is not None: inner.facts.add_ge(atom(b.atom) - lo)
                    if hi is not None: inner.facts.add_ge(hi - atom(b.atom))
                self.domain_facts(inner, et, atom(b.atom))
                if et == 'I' and inner.facts.ge0(atom(b.atom)): b.t = 'N'
            level(i + 1, inner)
            s.code.place(cont); s.code.emit('ADD', i_r, i_r, one); s.code.emit('JMP', top); s.code.place(end)
        level(0, sc)
        if count_only: return R(out, 'N', F, E)
        return R(out, ('Seq', elem[0] if elem[0] is not None else 'Any'), F, E)
    # ------------------------------------------------------------ match
    def x_match(self, e, sc):
        has_fail = any(p[0][0] == 'fail' for p in e.arms)
        code = sc.code
        if has_fail:
            fv, caps = self.lift_thunk(e.subject, sc)
            s = self.call_lifted(fv, [], sc, thunk=True)
            subj_t, subjF, subjE = s.t, s.F, s.E
            val, ok = s.reg, s.ok
        else:
            s = self.expr(e.subject, sc); subj_t, subjF, subjE, val, ok = s.t, s.F, s.E, s.reg, None
        res = code.reg(); end = code.label()
        F, E = set(subjF), set(subjE); rt = None
        handled, value_cover, seen_lits = set(), False, []
        catch_all_fail = False
        # failure arms
        if has_fail:
            vals = code.label(); code.emit('JT', ok, vals)
            for pat, body, pos in e.arms:
                if pat[0] != 'fail': continue
                if catch_all_fail: self.err(pos, "unreachable arm after !_")
                if pat[1] is None:
                    catch_all_fail = True; handled |= set(subjF)
                    a = self.expr_scope(body, sc.child()); F |= a.F; E |= a.E; rt = join(rt, a.t)
                    code.emit('MOVE', res, a.reg); code.emit('JMP', end); break
                if pat[1] not in subjF: self.err(pos, f"unreachable arm: the subject cannot fail !{pat[1]} (its failures: {sorted('!'+f for f in subjF) or 'none'})")
                handled.add(pat[1])
                t = code.reg(); code.emit('LINT', t, self.fcode(pat[1])); code.emit('EQ', t, t, val)
                nxt = code.label(); code.emit('JF', t, nxt)
                a = self.expr_scope(body, sc.child()); F |= a.F; E |= a.E; rt = join(rt, a.t)
                code.emit('MOVE', res, a.reg); code.emit('JMP', end); code.place(nxt)
            if not catch_all_fail: code.emit('RAISE', val)
            code.place(vals)
        F -= handled
        # value arms
        for pat, body, pos in e.arms:
            kind = pat[0]
            if kind == 'fail': continue
            if value_cover: self.err(pos, "unreachable arm after a catch-all pattern")
            inner = sc.child()
            if kind in ('lit', 'litch'):
                v = pat[1]
                if kind == 'litch': lt = 'Ch'
                elif isinstance(v, bool): lt = 'B'
                elif isinstance(v, int): lt = 'N' if v >= 0 else 'I'
                else: lt = TEXT
                if not (sub(lt, subj_t) or (isnum(lt) and isnum(subj_t))) or (isint(subj_t) and lt == 'I' and subj_t in ('N', 'U8')):
                    self.err(pos, f"pattern {v!r} is outside the subject's domain {show(subj_t)}")
                if (kind, v) in seen_lits: self.err(pos, f"duplicate pattern {v!r}")
                seen_lits.append((kind, v))
                t = code.reg()
                if lt == 'B': code.emit('LBOOL', t, int(v))
                elif lt == 'Ch': code.emit('LCH', t, ord(v))
                elif lt == TEXT: code.emit('LTXT', t, self.const(v))
                else: code.emit('LINT', t, v)
                c = code.reg(); code.emit('EQ', c, val, t); nxt = code.label(); code.emit('JF', c, nxt)
                if lt == 'B' and e.subject.kind in ('cmp', 'and', 'or', 'not'):
                    ge, ne = self.cond_facts(e.subject, sc, v)
                    for g in ge: inner.facts.add_ge(g)
                    for n in ne: inner.facts.add_ne(n)
                a = self.expr_scope(body, inner); F |= a.F; E |= a.E; rt = join(rt, a.t)
                code.emit('MOVE', res, a.reg); code.emit('JMP', end); code.place(nxt)
                if subj_t == 'B' and {('lit', True), ('lit', False)} <= set(seen_lits): value_cover = True
            else:
                if kind == 'var':
                    b = Bind(subj_t, val, self.fresh(), None); inner.env[pat[1]] = b
                    if isint(subj_t):
                        sl = self.lin(e.subject, sc)
                        self.domain_facts(inner, subj_t, atom(b.atom))
                        if sl is not None: inner.facts.add_eq(sl - atom(b.atom))
                        for kk, v in seen_lits:
                            if isinstance(v, int) and not isinstance(v, bool): inner.facts.add_ne(atom(b.atom) - const(v))
                a = self.expr_scope(body, inner); F |= a.F; E |= a.E; rt = join(rt, a.t)
                code.emit('MOVE', res, a.reg); code.emit('JMP', end); value_cover = True
        if not value_cover:
            self.err(e.pos, f"match does not cover all values of {show(subj_t)}: add a variable or '_' arm")
        code.place(end)
        return R(res, rt, F, E)
    def expr_scope(self, body, sc):
        return self.expr(body, sc)
    # ------------------------------------------------------------ calls
    def x_call(self, e, sc):
        fn = e.fn
        if fn == '__fileop':   # internal primitive for axs.axc's own bootstrap: not a public call
            return self.priv_fileop(e, sc)
        if fn in BUILTINS: return getattr(self, 'b_' + fn)(e, sc)
        b = sc.env.get(fn)
        if b is not None:
            if b.fn is None: self.err(e.pos, f"'{fn}' is not a function")
            args = [self.expr(a, sc) for a in e.args]
            if isinstance(b.fn, ParamFn): return self.call_param(b, args, sc, e.pos)
            return self.call_fnval(b.fn, args, sc, e.pos)
        if fn not in self.defs and fn in APP_CALLS: return self.app_call(e, sc)
        if fn not in self.defs: self.err(e.pos, f"unknown capability '{fn}' (not in the capability index)")
        args = [self.expr(a, sc) for a in e.args]
        types = []
        for a in args:
            if a.fn is None: types.append(a.t)
            else:
                key = a.fn.key if isinstance(a.fn, ParamFn) else self.fnkey(a.fn, sc)
                types.append(('Fn', key))
        sp, pts = self.spec(fn, types, e.pos)
        for k, a in enumerate(args):              # function arguments: closures built here, compiled as the callee uses them
            if a.fn is None or isinstance(a.fn, ParamFn): continue
            d = self.demand.get(types[k][1])
            if d is None:
                a.reg = sc.code.reg(); sc.code.emit('LBOOL', a.reg, 0)     # never called by the callee
            else:
                fid, caps = d[0], self.captures(a.fn, sc)
                a.reg = sc.code.reg(); sc.code.emit('CLOS', a.reg, fid, [b.reg for b in caps])
        F = set().union(*[a.F for a in args]) | set(sp.F)
        for name, ge, ne in sp.pre:
            if not self.precondition_holds(fn, ge, ne, e.args, sc):
                F.add(name)
                if PROBE[0]:
                    nd = next((x for x in self.defs[fn].body if x.kind == 'need' and x.fail == name), None)
                    PROBE[0].obligation(sc, pos=e.pos, kind='precondition', fail=name, callee=self.defs[fn].f.get('source_name', fn),
                                        text=self.srctext(nd.pos, nd.end) if nd is not None else '')
        grp = self.scc.get(sc.owner)
        if grp and fn in grp:
            self.recursive_calls.append((sc.owner, fn, [self.lin(a, sc) for a in e.args], sc.facts.copy(), e.pos))
        r = sc.code.reg(); sc.code.emit('CALLF', r, sp.fid, [a.reg for a in args])
        return R(r, sp.result, F, set().union(*[a.E for a in args]) | set(sp.E))
    def precondition_holds(self, fn, ge, ne, args, sc):
        sub_map = {}
        for i, a in enumerate(args):
            sub_map[('p', fn, i)] = self.lin(a, sc)
            sub_map[('len', ('p', fn, i))] = self.extent(a, sc)
        def subst(l):
            out = const(l.k)
            for at, v in l.c.items():
                rep = sub_map.get(at)
                if rep is None: return None
                out = out + rep.scale(v)
            return out
        for g in ge:
            s = subst(g)
            if s is None or not sc.facts.ge0(s): return False
        for n in ne:
            s = subst(n)
            if s is None or not sc.facts.ne0(s): return False
        return bool(ge or ne)
    # lambdas are compiled as separate engine functions whose first parameters are their captures
    def free_names(self, lam):
        bound = set(lam.params); out = []
        def walk(n, bound):
            if isinstance(n, Node):
                if n.kind == 'name' and n.name not in bound and n.name not in out: out.append(n.name)
                if n.kind == 'call' and n.fn not in bound and n.fn not in out: out.append(n.fn)
                if n.kind == 'lam': walk(n.body, bound | set(n.params)); return
                if n.kind == 'comp':
                    b2 = set(bound)
                    for c in n.clauses:
                        if c[0] == 'gen': walk(c[2], b2); b2.add(c[1])
                        else: walk(c[1], b2)
                    walk(n.head, b2); return
                if n.kind == 'match':
                    walk(n.subject, bound)
                    for pat, body, _ in n.arms: walk(body, bound | ({pat[1]} if pat[0] == 'var' else set()))
                    return
                for v in n.f.values(): walk(v, bound)
            elif isinstance(n, list):
                b2 = set(bound)
                for it in n:
                    if isinstance(it, Node) and it.kind == 'bind': walk(it.expr, b2); b2.add(it.name)
                    else: walk(it, b2)
            elif isinstance(n, tuple):
                for v in n: walk(v, bound)
        walk(lam.body, bound)
        return out
    def lift_thunk(self, expr, sc):
        lam = Node('lam', expr.pos, params=[], body=[Node('stmt', expr.pos, expr=expr)])
        return FnVal(lam=lam, scope=sc), None
    def range_bounds(self, e, sc):
        """(lo, hi) as linear forms when e is literally a range lo..hi (by k or not), else None: every element
        x then has lo <= x <= hi. Used to give a lambda's element parameter the facts a comprehension gets."""
        if e.kind != 'range': return None
        return self.lin(e.lo, sc), self.lin(e.hi, sc)
    def call_lifted(self, fv, arg_types, sc, thunk=False, arg_regs=None, arg_ranges=None):
        """Compile fv for these argument types; return R with .reg holding the closure (or, for a thunk,
        the TRYF result with .ok set). arg_ranges[j], when given, is (lo, hi) from range_bounds for parameter j:
        lo <= p <= hi become facts of a lambda's body (a named definition is specialised by type only).
        Sound because the lambda sees the same immutable bindings that lo and hi are stated in."""
        if fv.defn is not None:
            sp, _ = self.spec(fv.defn, arg_types, sc.code and 0)
            r = sc.code.reg(); sc.code.emit('CLOS', r, sp.fid, [])
            return R(r, sp.result, sp.Fall, sp.E)
        lam, home = fv.lam, fv.scope
        if home.code is not sc.code: self.err(lam.pos, "a function value must be used in the function that defines it")
        caps = [n for n in self.free_names(lam) if n in home.env and home.env[n].reg is not None]
        cap_binds = [home.env[n] for n in caps]
        if len(lam.params) != len(arg_types): self.err(lam.pos, f"function value takes {len(lam.params)} argument(s), used with {len(arg_types)}")
        code = FnCode(len(caps) + len(arg_types), f'{sc.owner} (function value)')
        inner = Scope(self, code, sc.owner, {k: v for k, v in home.env.items() if v.reg is None or k in caps}, home.facts, home.dims)
        inner.home = {**home.home, **home.env}
        for i, (n, b) in enumerate(zip(caps, cap_binds)):
            inner.env[n] = Bind(b.t, i, b.atom, b.fn)
        for j, (p, t) in enumerate(zip(lam.params, arg_types)):
            b = Bind(t, len(caps) + j, self.fresh()); inner.env[p] = b
            if isint(t): self.domain_facts(inner, t, atom(b.atom))
            rb = arg_ranges[j] if arg_ranges else None
            if rb is not None and isint(t):
                lo, hi = rb
                if lo is not None: inner.facts.add_ge(atom(b.atom) - lo)
                if hi is not None: inner.facts.add_ge(hi - atom(b.atom))
                if t == 'I' and inner.facts.ge0(atom(b.atom)): b.t = 'N'
        if home.dims: self.err(lam.pos, "function values inside an observation selection are not supported")
        r, _ = self.body(lam.body, inner)
        code.emit('RET', r.reg)
        fid = len(self.funcs); self.funcs.append(code)
        if thunk:
            out, ok = sc.code.reg(), sc.code.reg()
            sc.code.emit('TRYF', out, ok, fid, [b.reg for b in cap_binds])
            res = R(out, r.t, r.F, r.E); res.__class__ = R; res2 = type('T', (), {})()
            res2.reg, res2.ok, res2.t, res2.F, res2.E = out, ok, r.t, r.F, r.E
            return res2
        out = sc.code.reg(); sc.code.emit('CLOS', out, fid, [b.reg for b in cap_binds])
        return R(out, r.t, r.F, r.E)
    def fnkey(self, fv, sc):
        if fv.defn is not None: key = ('def', fv.defn)
        else:
            caps = [n for n in self.free_names(fv.lam) if n in fv.scope.env and fv.scope.env[n].reg is not None]
            key = ('lam', id(fv.lam), tuple(fv.scope.env[n].t if not isinstance(fv.scope.env[n].t, tuple) or fv.scope.env[n].t[0] != 'Fn' else fv.scope.env[n].t for n in caps))
        self.fnvals[key] = fv
        return key
    def captures(self, fv, sc):
        if fv.defn is not None: return []
        if fv.scope.code is not sc.code: self.err(fv.lam.pos, "a function value must be passed on in the function that defines it")
        return [fv.scope.env[n] for n in self.free_names(fv.lam) if n in fv.scope.env and fv.scope.env[n].reg is not None]
    def lift(self, fv, arg_types):
        """Compile a function value for these argument types without building a closure: (fid, R)."""
        if fv.defn is not None:
            sp, _ = self.spec(fv.defn, arg_types, 0)
            return sp.fid, R(None, sp.result, sp.Fall, sp.E)
        lam, home = fv.lam, fv.scope
        caps = [n for n in self.free_names(lam) if n in home.env and home.env[n].reg is not None]
        if len(lam.params) != len(arg_types): self.err(lam.pos, f"function value takes {len(lam.params)} argument(s), used with {len(arg_types)}")
        code = FnCode(len(caps) + len(arg_types), f'{home.owner} (function value)')
        inner = Scope(self, code, home.owner, {k: v for k, v in home.env.items() if v.reg is None or k in caps}, home.facts, None)
        inner.home = {**home.home, **home.env}
        for i, n in enumerate(caps):
            b = home.env[n]; inner.env[n] = Bind(b.t, i, b.atom, b.fn)
        for j, (p, t) in enumerate(zip(lam.params, arg_types)):
            b = Bind(t, len(caps) + j, self.fresh()); inner.env[p] = b
            if isint(t): self.domain_facts(inner, t, atom(b.atom))
        r, _ = self.body(lam.body, inner)
        code.emit('RET', r.reg)
        fid = len(self.funcs); self.funcs.append(code)
        return fid, r
    def call_param(self, b, args, sc, pos):
        fv = self.fnvals[b.fn.key]
        types = tuple(a.t for a in args)
        fid, r = self.lift(fv, list(types))
        old = self.demand.get(b.fn.key)
        if old is not None and old[1] != types:
            self.err(pos, "a function value passed to a definition must always be called with the same argument domains")
        self.demand[b.fn.key] = (fid, types)
        out = sc.code.reg(); sc.code.emit('CALL', out, b.reg, [a.reg for a in args])
        return R(out, r.t, set(r.F).union(*[a.F for a in args]), set(r.E).union(*[a.E for a in args]))
    def call_fnval(self, fv, args, sc, pos):
        c = self.call_lifted(fv, [a.t for a in args], sc)
        r = sc.code.reg(); sc.code.emit('CALL', r, c.reg, [a.reg for a in args])
        return R(r, c.t, set(c.F).union(*[a.F for a in args]), set(c.E).union(*[a.E for a in args]))
    def fnarg(self, e, sc):
        a = self.expr(e, sc)
        if a.fn is None: self.err(e.pos, "expected a function value (x -> …)")
        return a.fn
    # ------------------------------------------------------------ built-in capabilities
    def app_call(self, e, sc):
        """An app's call to its screen, state or device (registry app_calls, opcode APP): integer
        arguments, an integer answer, the call's effects and its !Range for arguments outside what
        the call accepts. The engine runs it on a headless app host; native code calls the platform."""
        code, arity, effects, fails = APP_CALLS[e.fn]
        self.need_args(e, arity)
        args = [self.expr(a, sc) for a in e.args]
        for k, a in enumerate(args):
            if a.t is not None and not isint(a.t):
                self.err(e.pos, f"{e.fn}: argument {k + 1} must be an integer, got {show(a.t)}")
        r = sc.code.reg(); sc.code.emit('APP', r, code, [a.reg for a in args])
        F, E = set(fails), set(effects)
        for a in args: F |= a.F; E |= a.E
        return R(r, "I", F, E)
    def need_args(self, e, n):
        if len(e.args) != n: self.err(e.pos, f"{e.fn} takes {n} argument(s)")
    def b_net_send(self, e, sc):
        self.need_args(e, 2)
        p = self.expr(e.args[0], sc); a = self.expr(e.args[1], sc)
        if not sub(p.t, 'N') or a.t != TEXT: self.err(e.pos, "net_send needs (N, Text)")
        r = sc.code.reg(); sc.code.emit('NETSEND', r, p.reg, a.reg)
        return R(r, 'B', p.F | a.F | {'Deny', 'Io', 'Range'}, p.E | a.E | {'@Net'})
    def b_net_recv(self, e, sc):
        self.need_args(e, 1)
        p = self.expr(e.args[0], sc)
        if not sub(p.t, 'N'): self.err(e.pos, "net_recv needs N")
        r = sc.code.reg(); sc.code.emit('NETRECV', r, p.reg)
        return R(r, TEXT, p.F | {'Deny', 'Io', 'Range', 'Parse'}, p.E | {'@Net'})
    # ordinary internet (@Net, docs/INTERNET.md); provisional opcodes 78-82
    HEADERS = ('Seq', ('Rec', (('name', TEXT), ('value', TEXT))))
    def net_call(self, e, sc, op, types, result, F, nodes=None):
        if nodes is None: self.need_args(e, len(types)); nodes = e.args
        args = [self.expr(a, sc) for a in nodes]
        for a, t in zip(args, types):
            if not sub(a.t, t): self.err(e.pos, f"{e.fn} expects {show(t)}, got {show(a.t)}")
        r = sc.code.reg(); sc.code.emit(op, r, *(a.reg for a in args))
        F = set(F); E = {'@Net'}
        for a in args: F |= a.F; E |= a.E
        return R(r, result, F, E)
    def b_fileop(self, e, sc, code, n):
        """make_dir / remove_file / remove_dir / rename (docs/FILES.md): opcode 87 FOP code a b."""
        self.need_args(e, n)
        args = [self.expr(a, sc) for a in e.args]
        for a in args:
            if a.t != TEXT: self.err(e.pos, f"{e.fn} expects Text paths, got {show(a.t)}")
        b = args[1] if n == 2 else args[0]
        sc.code.emit('FOP', sc.code.reg(), code, args[0].reg, b.reg)
        F = {'Io', 'Deny'}; E = {'>File'}
        for a in args: F |= a.F; E |= a.E
        return R(sc.code.reg(), 'Unit', F, E)
    def priv_fileop(self, e, sc):
        """__fileop(op, a, b): the private primitive behind the prelude file calls and axs's own
        output mode set. Emits FOP (opcode 87) with the immediate op code; Text or Bytes paths."""
        self.need_args(e, 3)
        if e.args[0].kind != 'int' or not (1 <= e.args[0].value <= 5):
            self.err(e.pos, "__fileop expects a literal op 1..5")
        a = self.expr(e.args[1], sc); b = self.expr(e.args[2], sc)
        for x in (a, b):
            if not (sub(x.t, TEXT) or sub(x.t, BYTES)): self.err(e.pos, f"__fileop expects Text or Bytes paths, got {show(x.t)}")
        r = sc.code.reg(); sc.code.emit('FOP', r, e.args[0].value, a.reg, b.reg)
        return R(r, 'Unit', {'Io', 'Deny'} | a.F | b.F, {'>File'} | a.E | b.E)
    def b_make_dir(self, e, sc): return self.b_fileop(e, sc, 1, 1)
    def b_remove_file(self, e, sc): return self.b_fileop(e, sc, 2, 1)
    def b_remove_dir(self, e, sc): return self.b_fileop(e, sc, 3, 1)
    def b_rename(self, e, sc): return self.b_fileop(e, sc, 4, 2)
    def b_run_program(self, e, sc):
        """run_program(path, input, steps, cells) : {out: Text, status: Text, steps: N}.
        Runs the compiled AXIOM program in the file at path, isolated: input is its whole stdin, its
        stdout is returned, it has no other host service (no File, Net, Clock, Rnd, Scr, relay), and it
        stops after `steps` steps or `cells` net live cells (BUDGETS.md). status is "ok", the child's
        unhandled failure ("!Oob", ...) or the host issue that ended it ("F_RESOURCE_LIMIT", ...).
        Reading the file is an @File observation of this program."""
        self.need_args(e, 4)
        args = [self.expr(a, sc) for a in e.args]
        for a, t in zip(args, [TEXT, TEXT, 'N', 'N']):
            if not sub(a.t, t): self.err(e.pos, f"{e.fn} expects {show(t)}, got {show(a.t)}")
        r = sc.code.reg(); sc.code.emit('RUN', r, *(a.reg for a in args))
        F = {'Deny', 'Io', 'Range', 'Parse'}; E = {'@File'}
        for a in args: F |= a.F; E |= a.E
        return R(r, ('Rec', (('out', TEXT), ('status', TEXT), ('steps', 'N'))), F, E)
    def b_run_process(self, e, sc):
        """run_process(path, args, input) : {exit: I, out: Text, err: Text} (docs/PROCESSES.md).
        Starts the operating-system program at path with args and input as its whole stdin, waits
        for it, and answers its exit code (minus the signal that ended it) and what it wrote. Native
        only: the engine answers !Deny."""
        self.need_args(e, 3)
        args = [self.expr(a, sc) for a in e.args]
        for a, t in zip(args, [TEXT, ('Seq', TEXT), TEXT]):
            if not sub(a.t, t): self.err(e.pos, f"{e.fn} expects {show(t)}, got {show(a.t)}")
        r = sc.code.reg(); sc.code.emit('PROC', r, *(a.reg for a in args))
        F = {'Deny', 'Io', 'Parse'}; E = {'@Proc'}
        for a in args: F |= a.F; E |= a.E
        return R(r, ('Rec', (('err', TEXT), ('exit', 'I'), ('out', TEXT))), F, E)
    def b_program_args(self, e, sc):
        """program_args() : Seq[Text], the command-line arguments without the program's own name."""
        self.need_args(e, 0)
        r = sc.code.reg(); sc.code.emit('ARGS', r)
        return R(r, ('Seq', TEXT), {'Parse'}, {'@Env'})
    def b_dhmp_request(self, e, sc):
        """dhmp_request(method, url, headers, body[, timeoutMs]) : {status: N, headers: Seq[{name, value}], body: Text}.
        One request and its answer; the host picks the carrier (DHMP when the peer advertises it, else HTTPS/HTTP)."""
        if len(e.args) not in (4, 5): self.err(e.pos, f"{e.fn} takes (method, url, headers, body) or (method, url, headers, body, timeoutMs)")
        nodes = list(e.args) + ([Node('int', e.pos, value=30000)] if len(e.args) == 4 else [])
        result = ('Rec', (('body', TEXT), ('headers', self.HEADERS), ('status', 'N')))
        return self.net_call(e, sc, 'DHREQ', [TEXT, TEXT, self.HEADERS, TEXT, 'N'], result, {'Deny', 'Io', 'Range', 'Parse'}, nodes)
    def b_dhmp_serve(self, e, sc):
        """dhmp_serve(timeoutMs) : {body, headers, id, method, url}: the next request sent to this host over DHMP."""
        result = ('Rec', (('body', TEXT), ('headers', self.HEADERS), ('id', 'N'), ('method', TEXT), ('url', TEXT)))
        return self.net_call(e, sc, 'DHSERVE', ['N'], result, {'Deny', 'Io', 'Range', 'Empty', 'Parse'})
    def b_dhmp_answer(self, e, sc):
        """dhmp_answer(id, status, headers, body[, timeoutMs]) : B."""
        if len(e.args) not in (4, 5): self.err(e.pos, f"{e.fn} takes (id, status, headers, body) or (id, status, headers, body, timeoutMs)")
        nodes = list(e.args) + ([Node('int', e.pos, value=30000)] if len(e.args) == 4 else [])
        return self.net_call(e, sc, 'DHANSWER', ['N', 'N', self.HEADERS, TEXT, 'N'], 'B', {'Deny', 'Io', 'Range', 'Empty', 'Parse'}, nodes)
    def b_http(self, e, sc):   # the same call under its everyday name
        return self.b_dhmp_request(e, sc)
    def b_dhmp_connect(self, e, sc):
        """dhmp_connect("host:port", timeoutMs) : N, a stream for dhmp_send / dhmp_recv / dhmp_close."""
        return self.dhmp_call(e, sc, 'DHCONN', [TEXT, 'N'], 'N')
    def dhmp_call(self, e, sc, op, types, result):
        self.need_args(e, len(types))
        args = [self.expr(a, sc) for a in e.args]
        for a, t in zip(args, types):
            if not sub(a.t, t): self.err(e.pos, f"{e.fn} expects {show(t)}, got {show(a.t)}")
        r = sc.code.reg()
        sc.code.emit(op, r, *(a.reg for a in args))
        F = {'Deny', 'Io', 'Range', 'Empty', 'Parse'}
        E = {'@Net'}
        for a in args: F |= a.F; E |= a.E
        return R(r, result, F, E)
    def mbox_call(self, e, sc, op, types, result, F):
        self.need_args(e, len(types))
        args = [self.expr(a, sc) for a in e.args]
        for a, t in zip(args, types):
            if not sub(a.t, t): self.err(e.pos, f"{e.fn} expects {show(t)}, got {show(a.t)}")
        r = sc.code.reg(); sc.code.emit(op, r, *(a.reg for a in args))
        F = set(F); E = {'@Relay'}
        for a in args: F |= a.F; E |= a.E
        return R(r, result, F, E)
    def b_mbox_open(self, e, sc):   # relay mailbox (docs/DHMP_RELAY.md); provisional opcodes 62-64
        return self.mbox_call(e, sc, 'MBOPEN', ['N', 'N', BYTES, 'N'], 'N', {'Deny', 'Range', 'Io'})
    def b_mbox_send(self, e, sc):
        return self.mbox_call(e, sc, 'MBSEND', ['N', BYTES], 'B', {'Deny', 'Range', 'Io', 'Pending'})
    def b_mbox_recv(self, e, sc):
        return self.mbox_call(e, sc, 'MBRECV', ['N'], BYTES, {'Deny', 'Range', 'Io', 'Parse', 'Pending'})
    def b_dhmp_open(self, e, sc):
        return self.dhmp_call(e, sc, 'DHOPEN', ['N']*6 + [BYTES, 'N', 'N'], 'N')
    def b_dhmp_send(self, e, sc):
        return self.dhmp_call(e, sc, 'DHSEND', ['N', BYTES], 'B')
    def b_dhmp_recv(self, e, sc):
        return self.dhmp_call(e, sc, 'DHRECV', ['N', 'N'], BYTES)
    def b_dhmp_close(self, e, sc):
        return self.dhmp_call(e, sc, 'DHCLOSE', ['N'], 'B')
    def b_even(self, e, sc):
        self.need_args(e, 1); a = self.expr(e.args[0], sc)
        if not isint(a.t): self.err(e.pos, f"even expects an integer, got {show(a.t)}")
        r = sc.code.reg(); sc.code.emit('EVEN', r, a.reg); return R(r, 'B', a.F, a.E)
    def bitop(self, e, sc, op):
        """band/bor/xor (infinite two's complement: -1 is all ones) and shl/shr (a*2^k, floor(a/2^k)).
        Opcodes 68-72 (provisional). Integer arguments; the shift count must be N. No failures."""
        self.need_args(e, 2)
        a = self.expr(e.args[0], sc); b = self.expr(e.args[1], sc)
        for x in (a, b):
            if x.t is not None and not isint(x.t): self.err(e.pos, f"{e.fn} expects integers, got {show(x.t)}")
        isN = lambda x: x.t is not None and sub(x.t, 'N')
        if e.fn in ('shl', 'shr') and b.t is not None and not isN(b):
            self.err(e.pos, f"{e.fn}'s shift count must be N (not proven >= 0), got {show(b.t)}" + self.why_not(sc, self.lin(e.args[1], sc)))
        if e.fn == 'band': t = 'N' if isN(a) or isN(b) else 'I'
        elif e.fn in ('bor', 'xor'): t = 'N' if isN(a) and isN(b) else 'I'
        else: t = 'N' if isN(a) else 'I'
        r = sc.code.reg(); sc.code.emit(op, r, a.reg, b.reg)
        m = self.lin(e, sc)
        if m is not None and t == 'N':
            sc.facts.add_ge(m)
            la, lb = self.lin(e.args[0], sc), self.lin(e.args[1], sc)
            # 0 <= band(a, b) <= a for a >= 0 (and <= b for b >= 0); 0 <= shr(a, k) <= a for a >= 0
            if e.fn == 'band' and la is not None and isN(a): sc.facts.add_ge(la - m)
            if e.fn == 'band' and lb is not None and isN(b): sc.facts.add_ge(lb - m)
            if e.fn == 'shr' and la is not None: sc.facts.add_ge(la - m)
        return R(r, t, a.F | b.F, a.E | b.E)
    def b_powmod(self, e, sc):
        """powmod(b, e, m): b^e mod m, Euclidean (0 <= r < |m|), never building b^e. Opcode 75 (provisional).
        The exponent must be N; !Div0 unless m is proven != 0. Facts: r >= 0, and r <= m - 1 (or -m - 1)."""
        self.need_args(e, 3)
        b, x, m = (self.expr(a, sc) for a in e.args)
        for v in (b, x, m):
            if v.t is not None and not isint(v.t): self.err(e.pos, f"powmod expects integers, got {show(v.t)}")
        if x.t is not None and not sub(x.t, 'N'):
            self.err(e.pos, f"powmod's exponent must be N (not proven >= 0), got {show(x.t)}" + self.why_not(sc, self.lin(e.args[1], sc)))
        F, E = b.F | x.F | m.F, b.E | x.E | m.E
        r = sc.code.reg(); sc.code.emit('POWMOD', r, b.reg, x.reg, m.reg)
        lm, lr = self.lin(e.args[2], sc), self.lin(e, sc)
        if lr is not None:
            sc.facts.add_ge(lr)
            if lm is not None and sc.facts.ge0(lm - const(1)): sc.facts.add_ge(lm - const(1) - lr)
            elif lm is not None and sc.facts.ge0(lm.scale(-1) - const(1)): sc.facts.add_ge(lm.scale(-1) - const(1) - lr)
        if not sc.facts.ne0(lm): F |= {'Div0'}; self.open_check(sc, e.pos, 'Div0', "modulus of powmod is not proven != 0")
        return R(r, 'N', F, E)
    def b_bitlen(self, e, sc):
        """bitlen(n): the number of binary digits of n (Python's int.bit_length), bitlen(0) = 0. Opcode 76
        (provisional). n must be N. No failures. Facts: 0 <= r <= n, and r >= 1 for n >= 1."""
        self.need_args(e, 1)
        a = self.expr(e.args[0], sc)
        if a.t is not None and not isint(a.t): self.err(e.pos, f"bitlen expects an integer, got {show(a.t)}")
        elif a.t is not None and not sub(a.t, 'N'):
            self.err(e.pos, f"bitlen's argument must be N (not proven >= 0), got {show(a.t)}" + self.why_not(sc, self.lin(e.args[0], sc)))
        r = sc.code.reg(); sc.code.emit('BITLEN', r, a.reg)
        la, lr = self.lin(e.args[0], sc), self.lin(e, sc)
        if lr is not None:
            sc.facts.add_ge(lr)
            if la is not None:
                sc.facts.add_ge(la - lr)                                       # bitlen(n) <= n
                if sc.facts.ge0(la - const(1)): sc.facts.add_ge(lr - const(1))   # n >= 1: at least one digit
        return R(r, 'N', a.F, a.E)
    def b_isqrt(self, e, sc):
        """isqrt(n): the exact integer square root, the largest r with r * r <= n (Python's math.isqrt).
        Opcode 77 (provisional). n must be N. No failures. Facts: 0 <= r <= n, and r >= 1 for n >= 1."""
        self.need_args(e, 1)
        a = self.expr(e.args[0], sc)
        if a.t is not None and not isint(a.t): self.err(e.pos, f"isqrt expects an integer, got {show(a.t)}")
        elif a.t is not None and not sub(a.t, 'N'):
            self.err(e.pos, f"isqrt's argument must be N (not proven >= 0), got {show(a.t)}" + self.why_not(sc, self.lin(e.args[0], sc)))
        r = sc.code.reg(); sc.code.emit('ISQRT', r, a.reg)
        la, lr = self.lin(e.args[0], sc), self.lin(e, sc)
        if lr is not None:
            sc.facts.add_ge(lr)
            if la is not None:
                sc.facts.add_ge(la - lr)                                       # isqrt(n) <= n
                if sc.facts.ge0(la - const(1)): sc.facts.add_ge(lr - const(1))   # n >= 1: r >= 1
        return R(r, 'N', a.F, a.E)
    def b_band(self, e, sc): return self.bitop(e, sc, 'BAND')
    def b_bor(self, e, sc): return self.bitop(e, sc, 'BOR')
    def b_xor(self, e, sc): return self.bitop(e, sc, 'BXOR')
    def b_shl(self, e, sc): return self.bitop(e, sc, 'SHL')
    def b_shr(self, e, sc): return self.bitop(e, sc, 'SHR')
    def b_slice(self, e, sc):
        """slice(xs, a, b): the elements at positions a .. b-1 that exist; bounds clamp to 0 .. len(xs),
        so it is total (no !Oob). Opcode 74 (provisional). Text in, Text out."""
        self.need_args(e, 3)
        xs = self.expr(e.args[0], sc); a = self.expr(e.args[1], sc); b = self.expr(e.args[2], sc)
        if not (isinstance(xs.t, tuple) and xs.t[0] == 'Seq'): self.err(e.pos, f"slice needs a sequence, got {show(xs.t)}")
        for x in (a, b):
            if not isint(x.t): self.err(e.pos, f"slice bounds are integers, got {show(x.t)}")
        r = sc.code.reg(); sc.code.emit('SLICE', r, xs.reg, a.reg, b.reg)
        return R(r, xs.t, xs.F | a.F | b.F, xs.E | a.E | b.E)
    def b_len(self, e, sc):
        self.need_args(e, 1)
        if e.args[0].kind == 'comp': return self.x_comp(e.args[0], sc, count_only=True)
        a = self.expr(e.args[0], sc)
        if not (isinstance(a.t, tuple) and a.t[0] == 'Seq'): self.err(e.pos, f"len expects a sequence, got {show(a.t)}")
        r = sc.code.reg(); sc.code.emit('LEN', r, a.reg); return R(r, 'N', a.F, a.E)
    def b_fold(self, e, sc):
        self.need_args(e, 3)
        s0 = self.expr(e.args[0], sc); xs = self.expr(e.args[1], sc); fv = self.fnarg(e.args[2], sc)
        if not (isinstance(xs.t, tuple) and xs.t[0] == 'Seq'): self.err(e.pos, f"fold runs over a sequence, got {show(xs.t)}")
        st = s0.t; mark = len(sc.code.ins)
        for _ in range(6):
            sc.code.truncate(mark)
            c = self.call_lifted(fv, [st, xs.t[1]], sc, arg_ranges=[None, self.range_bounds(e.args[1], sc)])
            nst = join(st, c.t)
            if nst == st: break
            st = nst
        else:
            self.err(e.pos, "fold state domain keeps growing (manual 8c): annotate the initial state with s0 : T")
        code = sc.code
        s = code.reg(); code.emit('MOVE', s, s0.reg)
        n = code.reg(); code.emit('LEN', n, xs.reg); i = code.reg(); code.emit('LINT', i, 0)
        one = code.reg(); code.emit('LINT', one, 1)
        top, end = code.label(), code.label(); code.place(top)
        t = code.reg(); code.emit('LT', t, i, n); code.emit('JF', t, end)
        x = code.reg(); code.emit('IDX', x, xs.reg, i)
        code.emit('CALL', s, c.reg, [s, x]); code.emit('ADD', i, i, one); code.emit('JMP', top); code.place(end)
        return R(s, st, s0.F | xs.F | c.F, s0.E | xs.E | c.E)
    def b_scan(self, e, sc):
        """scan(s0, xs, f): every state fold passes through, [s0, f(s0,x0), ...] (len(xs)+1 elements).
        The loop owns its output list, so each PUSH appends in place: linear, unlike growing a list in a fold state."""
        self.need_args(e, 3)
        s0 = self.expr(e.args[0], sc); xs = self.expr(e.args[1], sc); fv = self.fnarg(e.args[2], sc)
        if not (isinstance(xs.t, tuple) and xs.t[0] == 'Seq'): self.err(e.pos, f"scan runs over a sequence, got {show(xs.t)}")
        st = s0.t; mark = len(sc.code.ins)
        for _ in range(6):
            sc.code.truncate(mark)
            c = self.call_lifted(fv, [st, xs.t[1]], sc, arg_ranges=[None, self.range_bounds(e.args[1], sc)])
            nst = join(st, c.t)
            if nst == st: break
            st = nst
        else:
            self.err(e.pos, "scan state domain keeps growing (manual 8c): annotate the initial state with s0 : T")
        code = sc.code
        s = code.reg(); code.emit('MOVE', s, s0.reg)
        out = code.reg(); code.emit('SEQ', out, []); code.emit('PUSH', out, out, s)
        n = code.reg(); code.emit('LEN', n, xs.reg); i = code.reg(); code.emit('LINT', i, 0)
        one = code.reg(); code.emit('LINT', one, 1)
        top, end = code.label(), code.label(); code.place(top)
        t = code.reg(); code.emit('LT', t, i, n); code.emit('JF', t, end)
        x = code.reg(); code.emit('IDX', x, xs.reg, i)
        code.emit('CALL', s, c.reg, [s, x]); code.emit('PUSH', out, out, s)
        code.emit('ADD', i, i, one); code.emit('JMP', top); code.place(end)
        return R(out, ('Seq', st), s0.F | xs.F | c.F, s0.E | xs.E | c.E)
    def b_until(self, e, sc):
        self.need_args(e, 4)
        pv = self.fnarg(e.args[0], sc); sv = self.fnarg(e.args[1], sc)
        s0 = self.expr(e.args[2], sc); m = self.expr(e.args[3], sc)
        if not sub(m.t, 'N'): self.err(e.pos, f"until's maximum must be N, got {show(m.t)}")
        st = s0.t; mark = len(sc.code.ins)
        for _ in range(6):
            sc.code.truncate(mark)
            pc = self.call_lifted(pv, [st], sc)
            if pc.t != 'B': self.err(e.pos, f"until's condition must return B, got {show(pc.t)}")
            stc = self.call_lifted(sv, [st], sc)
            nst = join(st, stc.t)
            if nst == st: break
            st = nst
        else:
            self.err(e.pos, "until state domain keeps growing (manual 8c): annotate the initial state")
        code = sc.code
        s = code.reg(); code.emit('MOVE', s, s0.reg); i = code.reg(); code.emit('LINT', i, 0)
        one = code.reg(); code.emit('LINT', one, 1)
        top, done, bound = code.label(), code.label(), code.label(); code.place(top)
        c = code.reg(); code.emit('CALL', c, pc.reg, [s]); code.emit('JT', c, done)
        q = code.reg(); code.emit('EQ', q, i, m.reg); code.emit('JT', q, bound)
        code.emit('CALL', s, stc.reg, [s]); code.emit('ADD', i, i, one); code.emit('JMP', top)
        code.place(bound); code.emit('FAIL', BUILTIN_FAIL['Bound']); code.place(done)
        return R(s, st, s0.F | m.F | pc.F | stc.F | {'Bound'}, s0.E | m.E | pc.E | stc.E)
    def b_grow(self, e, sc):
        """grow(p, f, xs0, m): the until of lists. While p(xs) is false, append f(xs); at most m appends, else !Bound.
        f sees the whole prefix, so a new entry can read any earlier one by index (dynamic programming).
        The loop owns its list: p and f only borrow it, so each PUSH appends in place (linear)."""
        self.need_args(e, 4)
        pv = self.fnarg(e.args[0], sc); fv = self.fnarg(e.args[1], sc)
        xs0 = self.expr(e.args[2], sc); m = self.expr(e.args[3], sc)
        if not (isinstance(xs0.t, tuple) and xs0.t[0] == 'Seq'):
            self.err(e.pos, f"grow builds a sequence: the initial value must be one, got {show(xs0.t)}")
        if not sub(m.t, 'N'): self.err(e.pos, f"grow's maximum must be N, got {show(m.t)}")
        st = xs0.t; mark = len(sc.code.ins)
        for _ in range(6):
            sc.code.truncate(mark)
            pc = self.call_lifted(pv, [st], sc)
            if pc.t != 'B': self.err(e.pos, f"grow's condition must return B, got {show(pc.t)}")
            fc = self.call_lifted(fv, [st], sc)
            nst = join(st, ('Seq', fc.t))
            if nst == st: break
            st = nst
        else:
            self.err(e.pos, "grow element domain keeps growing (manual 8c): annotate the initial list, e.g. [] : Seq[N]")
        code = sc.code
        out = code.reg(); code.emit('MOVE', out, xs0.reg); self.drop_temp(xs0.reg, sc); i = code.reg(); code.emit('LINT', i, 0)
        one = code.reg(); code.emit('LINT', one, 1)
        top, done, bound = code.label(), code.label(), code.label(); code.place(top)
        c = code.reg(); code.emit('CALL', c, pc.reg, [out]); code.emit('JT', c, done)
        q = code.reg(); code.emit('EQ', q, i, m.reg); code.emit('JT', q, bound)
        v = code.reg(); code.emit('CALL', v, fc.reg, [out]); code.emit('PUSH', out, out, v)
        code.emit('ADD', i, i, one); code.emit('JMP', top)
        code.place(bound); code.emit('FAIL', BUILTIN_FAIL['Bound']); code.place(done)
        return R(out, st, xs0.F | m.F | pc.F | fc.F | {'Bound'}, xs0.E | m.E | pc.E | fc.E)
    def drop_temp(self, r, sc):
        """The loop of grow/scatter/amend/settle took r's value with MOVE. When r is a temporary (the
        initial table was built right there, not named by a binding), clear it, so the loop's register is
        the table's only owner and the first write is in place instead of copying the whole table."""
        if r is not None and all(b.reg != r for b in sc.env.values()): sc.code.emit('LINT', r, 0)
    def b_scatter(self, e, sc):
        """scatter(t0, xs, g, f): a table that later steps write into. For each x in xs in order, every index i
        in g(t, x) gets t[i] = f(t[i], x). g borrows the current table (a sieve tests t[p]). The loop owns
        the table, so each SETX replaces in place: linear in len(t0) + len(xs) + all listed indices."""
        self.need_args(e, 4)
        t0 = self.expr(e.args[0], sc); xs = self.expr(e.args[1], sc)
        gv = self.fnarg(e.args[2], sc); fv = self.fnarg(e.args[3], sc)
        if not (isinstance(t0.t, tuple) and t0.t[0] == 'Seq'):
            self.err(e.pos, f"scatter writes into a table: the initial value must be a sequence, got {show(t0.t)}")
        if not (isinstance(xs.t, tuple) and xs.t[0] == 'Seq'): self.err(e.pos, f"scatter runs over a sequence, got {show(xs.t)}")
        st = t0.t; mark = len(sc.code.ins)
        for _ in range(6):
            sc.code.truncate(mark)
            xr = self.range_bounds(e.args[1], sc)
            gc = self.call_lifted(gv, [st, xs.t[1]], sc, arg_ranges=[None, xr])
            if not (isinstance(gc.t, tuple) and gc.t[0] == 'Seq' and sub(gc.t, ('Seq', 'I'))):
                self.err(e.pos, f"scatter's index function must return a sequence of integers, got {show(gc.t)}")
            fc = self.call_lifted(fv, [st[1], xs.t[1]], sc, arg_ranges=[None, xr])
            nst = join(st, ('Seq', fc.t))
            if nst == st: break
            st = nst
        else:
            self.err(e.pos, "scatter table domain keeps growing (manual 8c): annotate the initial table, e.g. t0 : Seq[I]")
        code = sc.code
        out = code.reg(); code.emit('MOVE', out, t0.reg); self.drop_temp(t0.reg, sc)
        n = code.reg(); code.emit('LEN', n, xs.reg); i = code.reg(); code.emit('LINT', i, 0)
        one = code.reg(); code.emit('LINT', one, 1)
        top, end, itop, iend = code.label(), code.label(), code.label(), code.label()
        code.place(top)
        t = code.reg(); code.emit('LT', t, i, n); code.emit('JF', t, end)
        x = code.reg(); code.emit('IDX', x, xs.reg, i)
        ks = code.reg(); code.emit('CALL', ks, gc.reg, [out, x])
        m = code.reg(); code.emit('LEN', m, ks); j = code.reg(); code.emit('LINT', j, 0)
        code.place(itop)
        u = code.reg(); code.emit('LT', u, j, m); code.emit('JF', u, iend)
        k = code.reg(); code.emit('IDX', k, ks, j)
        old = code.reg(); code.emit('IDX', old, out, k)
        v = code.reg(); code.emit('CALL', v, fc.reg, [old, x])
        code.emit('SETX', out, out, k, v)
        code.emit('ADD', j, j, one); code.emit('JMP', itop)
        code.place(iend)
        code.emit('LINT', ks, 0)   # drop the index list (it may alias the table) before the next step
        code.emit('ADD', i, i, one); code.emit('JMP', top)
        code.place(end)
        return R(out, st, t0.F | xs.F | gc.F | fc.F | {'Oob'}, t0.E | xs.E | gc.E | fc.E)
    def b_amend(self, e, sc):
        """amend(t0, s0, xs, f): a fold that owns a table (union-find, in-place DP, simulations). For each x in xs
        in order, r = f(t, s, x) with r : {s, w}; then s = r.s and each write {i, v} of r.w, in order, sets t[i] = v.
        Returns {s, t}. The meaning is the plain fold over {t, s} that rebuilds t from the writes; f only borrows
        t and hands its writes back as a value. The loop owns the table, so each write is one SETX in place:
        linear in len(t0) + len(xs) + all writes. Index outside the table: !Oob. Compiler-only (no opcode)."""
        self.need_args(e, 4)
        t0 = self.expr(e.args[0], sc); s0 = self.expr(e.args[1], sc); xs = self.expr(e.args[2], sc)
        fv = self.fnarg(e.args[3], sc)
        if not (isinstance(t0.t, tuple) and t0.t[0] == 'Seq'):
            self.err(e.pos, f"amend writes into a table: the initial value must be a sequence, got {show(t0.t)}")
        if not (isinstance(xs.t, tuple) and xs.t[0] == 'Seq'): self.err(e.pos, f"amend runs over a sequence, got {show(xs.t)}")
        def writes(t):
            """The value domain of a write list's domain (None for an empty list), or a compile error."""
            if isinstance(t, tuple) and t[0] == 'Seq':
                if t[1] == 'Any': return None
                w = t[1]
                if isinstance(w, tuple) and w[0] == 'Rec' and [n for n, _ in w[1]] == ['i', 'v'] and isint(dict(w[1])['i']):
                    return dict(w[1])['v']
            self.err(e.pos, f"amend's writes must be a sequence of {{i: N, v: T}} records, got {show(t)}")
        tt, st = t0.t, s0.t; mark = len(sc.code.ins)
        for _ in range(6):
            sc.code.truncate(mark)
            c = self.call_lifted(fv, [tt, st, xs.t[1]], sc, arg_ranges=[None, None, self.range_bounds(e.args[2], sc)])
            if not (isinstance(c.t, tuple) and c.t[0] == 'Rec' and [n for n, _ in c.t[1]] == ['s', 'w']):
                self.err(e.pos, f"amend's step must return a record {{s: S, w: Seq[{{i: N, v: T}}]}}, got {show(c.t)}")
            cs, cw = dict(c.t[1])['s'], dict(c.t[1])['w']
            v = writes(cw)
            ntt = tt if v is None else join(tt, ('Seq', v)); nst = join(st, cs)
            if ntt == tt and nst == st: break
            tt, st = ntt, nst
        else:
            self.err(e.pos, "amend's table or state domain keeps growing (manual 8c): annotate t0 : Seq[T] and s0 : S")
        if isinstance(tt, tuple) and tt[0] == 'Union' or isinstance(st, tuple) and st[0] == 'Union':
            self.err(e.pos, f"amend's table and state must keep one domain each, got {show(tt)} and {show(st)}")
        code = sc.code
        def reg(op, *a):
            r = code.reg(); code.emit(op, r, *a); return r
        t = reg('MOVE', t0.reg); self.drop_temp(t0.reg, sc); s = reg('MOVE', s0.reg)
        n = reg('LEN', xs.reg); j = reg('LINT', 0); one = reg('LINT', 1)
        top, end, wtop, wend = code.label(), code.label(), code.label(), code.label()
        code.place(top)
        x = reg('LT', j, n); code.emit('JF', x, end)
        xv = reg('IDX', xs.reg, j)
        r = reg('CALL', c.reg, [t, s, xv])
        code.emit('GET', s, r, self.const('s')); ws = reg('GET', r, self.const('w'))
        code.emit('LINT', r, 0)            # drop the step's record: only s and the write list stay alive
        wn = reg('LEN', ws); k = reg('LINT', 0)
        code.place(wtop)
        code.emit('LT', x, k, wn); code.emit('JF', x, wend)
        we = reg('IDX', ws, k)
        wi, wv = reg('GET', we, self.const('i')), reg('GET', we, self.const('v'))
        code.emit('LINT', we, 0)
        code.emit('SETX', t, t, wi, wv); code.emit('LINT', wv, 0)
        code.emit('ADD', k, k, one); code.emit('JMP', wtop)
        code.place(wend)
        code.emit('LINT', ws, 0)            # the write list may hold the table; drop it before the next step
        code.emit('ADD', j, j, one); code.emit('JMP', top)
        code.place(end)
        out = reg('REC', [(self.const('s'), s), (self.const('t'), t)])
        code.emit('LINT', t, 0); code.emit('LINT', s, 0)
        return R(out, ('Rec', (('s', st), ('t', tt))), t0.F | s0.F | xs.F | c.F | {'Oob'}, t0.E | s0.E | xs.E | c.E)
    def b_settle(self, e, sc):
        """settle(t0, q0, g, m): a priority-queue loop that owns its table and its heap (Dijkstra, BFS, A*).
        t0 is the table of best keys. An offer {k, i} is taken only if k < t[i]: then t[i] = k and it is queued.
        The seeds q0 are offered in order; then, while the queue is not empty, the smallest key is popped (equal
        keys first in, first out), an entry whose key is no longer t[i] is skipped (stale), and otherwise each
        candidate of g(t, k, i) is offered in order. At most m calls of g, else !Bound; an index outside the
        table is !Oob. The heap is three parallel lists (keys, push order, indices) in loop registers, so every
        SETX and PUSH on them is in place: O(log n) per queue operation. Compiler-only (no opcode)."""
        self.need_args(e, 4)
        t0 = self.expr(e.args[0], sc); q0 = self.expr(e.args[1], sc)
        gv = self.fnarg(e.args[2], sc); m = self.expr(e.args[3], sc)
        def entry(t, what):
            """(key domain, index domain) of a {k, i} entry domain, or a compile error."""
            if t == 'Any': return None, None
            if isinstance(t, tuple) and t[0] == 'Rec' and [n for n, _ in t[1]] == ['i', 'k']:
                it, kt = dict(t[1])['i'], dict(t[1])['k']
                if isint(it) and isint(kt): return kt, it
            self.err(e.pos, f"settle's {what} must be {{k: I, i: N}} records (integer key and index), got {show(t)}")
        if not (isinstance(t0.t, tuple) and t0.t[0] == 'Seq' and (t0.t[1] == 'Any' or isint(t0.t[1]))):
            self.err(e.pos, f"settle keeps a table of integer keys: the initial value must be Seq[I], got {show(t0.t)}")
        if not (isinstance(q0.t, tuple) and q0.t[0] == 'Seq'): self.err(e.pos, f"settle's seeds must be a sequence, got {show(q0.t)}")
        if not sub(m.t, 'N'): self.err(e.pos, f"settle's maximum must be N, got {show(m.t)}")
        qk, _ = entry(q0.t[1], 'seeds')
        st = t0.t if qk is None else join(t0.t, ('Seq', qk)); mark = len(sc.code.ins)
        for _ in range(6):
            sc.code.truncate(mark)
            if st[1] == 'Any': st = ('Seq', 'N')
            gc = self.call_lifted(gv, [st, st[1], 'N'], sc)
            if not (isinstance(gc.t, tuple) and gc.t[0] == 'Seq'):
                self.err(e.pos, f"settle's candidate function must return a sequence of {{k, i}} records, got {show(gc.t)}")
            gk, _ = entry(gc.t[1], 'candidates')
            nst = st if gk is None else join(st, ('Seq', gk))
            if nst == st: break
            st = nst
        else:
            self.err(e.pos, "settle key domain keeps growing (manual 8c): annotate the initial table, e.g. t0 : Seq[I]")
        code = sc.code
        def reg(op, *a):
            r = code.reg(); code.emit(op, r, *a); return r
        t = reg('MOVE', t0.reg); self.drop_temp(t0.reg, sc)
        hk, hs, hi = reg('SEQ', []), reg('SEQ', []), reg('SEQ', [])   # heap: keys, push order, indices
        hn, cnt, calls = reg('LINT', 0), reg('LINT', 0), reg('LINT', 0)
        zero, one, two = reg('LINT', 0), reg('LINT', 1), reg('LINT', 2)
        HEAP = (hk, hs, hi)
        def less(a, b, yes, no):
            """Jump to yes if heap entry a comes before entry b (key, then push order), else to no."""
            ka, kb = reg('IDX', hk, a), reg('IDX', hk, b)
            x = reg('LT', ka, kb); code.emit('JT', x, yes)
            code.emit('EQ', x, ka, kb); code.emit('JF', x, no)
            sa, sb = reg('IDX', hs, a), reg('IDX', hs, b)
            code.emit('LT', x, sa, sb); code.emit('JT', x, yes); code.emit('JMP', no)
        def swap(a, b):
            for h in HEAP:
                va, vb = reg('IDX', h, a), reg('IDX', h, b)
                code.emit('SETX', h, h, a, vb); code.emit('SETX', h, h, b, va)
        def offer(k, i):
            """If k < t[i]: t[i] = k, then push (k, cnt, i) and sift it up."""
            skip, app, put, up, upend, sw = (code.label() for _ in range(6))
            cur = reg('IDX', t, i)
            x = reg('LT', k, cur); code.emit('JF', x, skip)
            code.emit('SETX', t, t, i, k)
            n = reg('LEN', hk); code.emit('LT', x, hn, n); code.emit('JF', x, app)
            for h, v in zip(HEAP, (k, cnt, i)): code.emit('SETX', h, h, hn, v)
            code.emit('JMP', put); code.place(app)
            for h, v in zip(HEAP, (k, cnt, i)): code.emit('PUSH', h, h, v)
            code.place(put)
            c = reg('MOVE', hn); code.emit('ADD', hn, hn, one); code.emit('ADD', cnt, cnt, one)
            code.place(up)
            code.emit('LT', x, zero, c); code.emit('JF', x, upend)
            p = reg('SUB', c, one); code.emit('IDIV', p, p, two)
            less(c, p, sw, upend)
            code.place(sw); swap(c, p); code.emit('MOVE', c, p); code.emit('JMP', up)
            code.place(upend); code.place(skip)
        # seeds, in order
        n = reg('LEN', q0.reg); j = reg('LINT', 0)
        top, end = code.label(), code.label(); code.place(top)
        x = reg('LT', j, n); code.emit('JF', x, end)
        en = reg('IDX', q0.reg, j)
        offer(reg('GET', en, self.const('k')), reg('GET', en, self.const('i')))
        code.emit('ADD', j, j, one); code.emit('JMP', top); code.place(end)
        # main loop
        main, done, bound = code.label(), code.label(), code.label()
        code.place(main)
        x = reg('EQ', hn, zero); code.emit('JT', x, done)
        k, i = reg('IDX', hk, zero), reg('IDX', hi, zero)
        # pop: move the last entry to the root and sift it down
        code.emit('SUB', hn, hn, one)
        for h in HEAP:
            v = reg('IDX', h, hn); code.emit('SETX', h, h, zero, v)
        c = reg('LINT', 0)
        down, dend, nor, pick, sw = (code.label() for _ in range(5))
        code.place(down)
        l = reg('MUL', c, two); code.emit('ADD', l, l, one)
        code.emit('LT', x, l, hn); code.emit('JF', x, dend)
        s = reg('MOVE', l); r = reg('ADD', l, one)
        code.emit('LT', x, r, hn); code.emit('JF', x, nor)
        tr = code.label(); less(r, l, tr, nor)
        code.place(tr); code.emit('MOVE', s, r)
        code.place(nor); less(s, c, sw, dend)
        code.place(sw); swap(s, c); code.emit('MOVE', c, s); code.emit('JMP', down)
        code.place(dend)
        # stale entry: t[i] has improved since it was queued
        cur = reg('IDX', t, i); code.emit('LT', x, cur, k); code.emit('JT', x, main)
        code.emit('EQ', x, calls, m.reg); code.emit('JT', x, bound); code.emit('ADD', calls, calls, one)
        cs = reg('CALL', gc.reg, [t, k, i])
        cn = reg('LEN', cs); cj = reg('LINT', 0)
        ctop, cend = code.label(), code.label(); code.place(ctop)
        code.emit('LT', x, cj, cn); code.emit('JF', x, cend)
        ce = reg('IDX', cs, cj)
        offer(reg('GET', ce, self.const('k')), reg('GET', ce, self.const('i')))
        code.emit('ADD', cj, cj, one); code.emit('JMP', ctop); code.place(cend)
        code.emit('LINT', cs, 0); code.emit('LINT', ce, 0)
        code.emit('JMP', main)
        code.place(bound); code.emit('FAIL', BUILTIN_FAIL['Bound']); code.place(done)
        code.emit('LINT', hk, 0); code.emit('LINT', hs, 0); code.emit('LINT', hi, 0)
        return R(t, st, t0.F | q0.F | m.F | gc.F | {'Oob', 'Bound'}, t0.E | q0.E | m.E | gc.E)
    def b_sort(self, e, sc):
        self.need_args(e, 2)
        kv = self.fnarg(e.args[0], sc); xs = self.expr(e.args[1], sc)
        if not (isinstance(xs.t, tuple) and xs.t[0] == 'Seq'): self.err(e.pos, f"sort needs a sequence, got {show(xs.t)}")
        k = self.call_lifted(kv, [xs.t[1]], sc)
        if not (isnum(k.t) or k.t == TEXT or k.t == 'Ch'): self.err(e.pos, f"sort keys must be numbers or Text, got {show(k.t)}")
        r = sc.code.reg(); sc.code.emit('SORT', r, k.reg, xs.reg)
        return R(r, xs.t, xs.F | k.F, xs.E | k.E)
    def b_budget(self, e, sc):
        """budget(limits, () -> e): e under the limits it names; running out is !Budget, here (BUDGETS.md)."""
        self.need_args(e, 2)
        lim = self.expr(e.args[0], sc)
        if not (isinstance(lim.t, tuple) and lim.t[0] == 'Rec'):
            self.err(e.pos, f"budget's limits must be a record such as {{steps: 10000}}, got {show(lim.t)}")
        fields = dict(lim.t[1])
        for name, t in fields.items():
            if name not in BUDGET_LIMITS: self.err(e.pos, f"unknown budget limit '{name}' (limits: steps, cells, ms)")
            if not sub(t, 'N'): self.err(e.pos, f"budget limit '{name}' must be N, got {show(t)}")
        if not fields: self.err(e.pos, "budget needs at least one limit: steps, cells or ms")
        fv = self.fnarg(e.args[1], sc)
        if fv.lam is not None and fv.lam.params: self.err(e.pos, "budget runs a function value without arguments: () -> …")
        c = self.call_lifted(fv, [], sc)
        code = sc.code; regs, mask = [], 0
        for bit, name in enumerate(BUDGET_LIMITS):
            if name in fields:
                r = code.reg(); code.emit('GET', r, lim.reg, self.const(name)); regs.append(r); mask |= 1 << bit
            else: regs.append(lim.reg)                  # not read by the engine
        out = code.reg(); code.emit('BUDGET', out, c.reg, *regs, mask)
        F, E = set(lim.F | c.F) | {'Budget'}, set(lim.E | c.E)
        if 'ms' in fields: F.add('Deny'); E.add('@Clock')   # wall-clock time: not determined by the program
        return R(out, c.t, F, E)
    def b_cost(self, e, sc):
        """cost(() -> e): {value, steps, cells}, e's value with the steps and peak cells it used (BUDGETS.md)."""
        self.need_args(e, 1)
        fv = self.fnarg(e.args[0], sc)
        if fv.lam is not None and fv.lam.params: self.err(e.pos, "cost measures a function value without arguments: () -> …")
        c = self.call_lifted(fv, [], sc)
        code = sc.code
        v, st, ce = code.reg(), code.reg(), code.reg()
        code.emit('COST', v, st, ce, c.reg)
        out = code.reg()
        code.emit('REC', out, [(self.const('cells'), ce), (self.const('steps'), st), (self.const('value'), v)])
        t = ('Rec', tuple(sorted([('cells', 'N'), ('steps', 'N'), ('value', c.t)])))
        return R(out, t, c.F, c.E)                  # counting is deterministic: no effect added
    def b_sample(self, e, sc):
        self.need_args(e, 2); xs = self.expr(e.args[0], sc); n = self.expr(e.args[1], sc)
        if not (isinstance(xs.t, tuple) and xs.t[0] == 'Seq'): self.err(e.pos, f"sample needs a sequence, got {show(xs.t)}")
        if not sub(n.t, 'N'): self.err(e.pos, f"sample count must be N, got {show(n.t)}")
        F = set(xs.F | n.F | {'Deny'})
        ext = self.extent(e.args[0], sc)
        if not (ext is not None and sc.facts.ge0(ext - const(1))) and not (self.lin(e.args[1], sc) is not None and not self.lin(e.args[1], sc).c and self.lin(e.args[1], sc).k == 0):
            F.add('Empty')
        r = sc.code.reg(); sc.code.emit('SAMP', r, xs.reg, n.reg)
        return R(r, xs.t, F, xs.E | n.E | {'@Rnd'})
    def b_offers(self, e, sc):
        self.need_args(e, 1); a = e.args[0]
        if a.kind != 'text' or a.value not in SERVICES:
            self.err(e.pos, "offers takes a service name: " + ", ".join(f'"{n}"' for n in SERVICES))
        r = sc.code.reg(); sc.code.emit('OFFERS', r, SERVICES[a.value])
        return R(r, 'B', set(), {'@Env'})
    def b_shuffle(self, e, sc):
        self.need_args(e, 1); xs = self.expr(e.args[0], sc)
        if not (isinstance(xs.t, tuple) and xs.t[0] == 'Seq'): self.err(e.pos, f"shuffle needs a sequence, got {show(xs.t)}")
        r = sc.code.reg(); sc.code.emit('SHUF', r, xs.reg)
        return R(r, xs.t, xs.F | {'Deny'}, xs.E | {'@Rnd'})
    # ------------------------------------------------------------ observation
    def x_obsdim(self, e, sc):
        if e.dev == 'In':
            if e.dim not in ('line', 'secret'): self.err(e.pos, f"@In observes .line or .secret, not .{e.dim}")
            r = sc.code.reg(); sc.code.emit('INLINE' if e.dim == 'line' else 'INSECRET', r)
            return R(r, TEXT, {'Deny', 'Empty', 'Parse'}, {'@In'})
        if e.dim not in ('w', 'h'): self.err(e.pos, f"devices have dimensions w and h, not {e.dim}")
        self.device(e.dev, sc, e.pos, 'Scr')
        w, h = sc.code.reg(), sc.code.reg(); sc.code.emit('SBEG', w, h); sc.code.emit('SEND')
        return R(w if e.dim == 'w' else h, 'N', {'Deny'}, {'@Scr'})
    def device(self, name, sc, pos, want=None):
        if name == 'Rnd': kind = 'Rnd'
        elif name == 'scr0': kind = 'Scr'
        else:
            b = sc.env.get(name)
            if not b or not (isinstance(b.t, tuple) and b.t[0] == 'Dev'): self.err(pos, f"'{name}' is not a device")
            kind = b.t[1]
        if want and kind != want: self.err(pos, f"expected a {want} device, got {kind}")
        return kind
    def x_observe(self, e, sc):
        if e.dev == 'File':                     # @File[path]: one atomic read of the whole file (opcode 73)
            if len(e.sel) != 1: self.err(e.pos, "@File[path] takes one path")
            p = self.expr(e.sel[0], sc)
            if p.t != TEXT: self.err(e.pos, f"@File[path] needs a Text path, got {show(p.t)}")
            r = sc.code.reg(); sc.code.emit('FREAD', r, p.reg)
            return R(r, TEXT, p.F | {'Deny', 'Io', 'Parse'}, p.E | {'@File'})
        if e.dev == 'Bytes':                    # @Bytes[path]: a whole file's bytes (opcode 88, docs/FILES.md)
            if len(e.sel) != 1: self.err(e.pos, "@Bytes[path] takes one path")
            p = self.expr(e.sel[0], sc)
            if p.t != TEXT: self.err(e.pos, f"@Bytes[path] needs a Text path, got {show(p.t)}")
            r = sc.code.reg(); sc.code.emit('BREAD', r, p.reg)
            return R(r, BYTES, p.F | {'Deny', 'Io'}, p.E | {'@File'})
        if e.dev == 'Dir':                      # @Dir[path]: the sorted names in a folder (opcode 86, docs/FILES.md)
            if len(e.sel) != 1: self.err(e.pos, "@Dir[path] takes one path")
            p = self.expr(e.sel[0], sc)
            if p.t != TEXT: self.err(e.pos, f"@Dir[path] needs a Text path, got {show(p.t)}")
            r = sc.code.reg(); sc.code.emit('DLIST', r, p.reg)
            return R(r, ('Seq', TEXT), p.F | {'Deny', 'Io', 'Parse'}, p.E | {'@File'})
        kind = self.device(e.dev, sc, e.pos)
        code = sc.code
        if kind == 'Rnd':
            if len(e.sel) != 1: self.err(e.pos, "@Rnd[n] takes a count")
            n = self.expr(e.sel[0], sc)
            if not sub(n.t, 'N'): self.err(e.pos, f"@Rnd[n] needs n : N, got {show(n.t)}")
            r = code.reg(); code.emit('RND', r, n.reg); return R(r, BYTES, n.F | {'Deny'}, n.E | {'@Rnd'})
        if kind != 'Scr': self.err(e.pos, f"cannot observe {kind}")
        w, h = code.reg(), code.reg(); code.emit('SBEG', w, h)
        snap = self.fresh('snap')
        inner = sc.child(); inner.dims = (e.dev, snap, w, h)
        W, H = atom(('dim', snap, 'w')), atom(('dim', snap, 'h'))
        inner.facts.add_ge(W); inner.facts.add_ge(H); inner.facts.add_ge(atom(('mul',) + tuple(sorted([('dim', snap, 'w'), ('dim', snap, 'h')], key=repr))))
        parts = [self.expr(p, inner) for p in e.sel]
        F = set().union(*[p.F for p in parts]) | {'Deny'}; E = set().union(*[p.E for p in parts]) | {'@Scr'}
        r = code.reg(); proven = False
        if len(parts) == 2:
            seqs = [isinstance(p.t, tuple) and p.t[0] == 'Seq' for p in parts]
            if all(seqs):
                if not all(e.sel[k].kind == 'range' and e.sel[k].step is None for k in (0, 1)):
                    self.err(e.pos, "a region selection is two ranges a..b, c..d")
                regs = []
                for k in (0, 1):
                    lo = self.expr(e.sel[k].lo, inner); hi = self.expr(e.sel[k].hi, inner); regs += [lo.reg, hi.reg]
                code.emit('SREG', r, *regs)
                proven = all(self.in_bounds(e.sel[k].lo, e.sel[k].hi, (W if k == 0 else H) - const(1), inner) for k in (0, 1))
                t = ('Seq', RGB)
            elif not any(seqs) and all(isint(p.t) for p in parts):
                tmp = code.reg(); code.emit('SREG', tmp, parts[0].reg, parts[0].reg, parts[1].reg, parts[1].reg)
                zero = code.reg(); code.emit('LINT', zero, 0); code.emit('IDX', r, tmp, zero)
                proven = self.in_bounds(e.sel[0], e.sel[0], W - const(1), inner) and self.in_bounds(e.sel[1], e.sel[1], H - const(1), inner)
                t = RGB
            else: self.err(e.pos, "a selection is a region (two ranges), a position (x, y), or one index sequence")
        else:
            p = parts[0]
            WH = atom(('mul',) + tuple(sorted([('dim', snap, 'w'), ('dim', snap, 'h')], key=repr)))
            if isinstance(p.t, tuple) and p.t[0] == 'Seq' and isint(p.t[1]):
                code.emit('SIDX', r, p.reg); t = ('Seq', RGB)
                s = e.sel[0]
                if s.kind == 'range': proven = self.in_bounds(s.lo, s.hi, WH - const(1), inner)
            elif isint(p.t):
                tmp = code.reg(); code.emit('SEQ', tmp, [p.reg]); code.emit('SIDX', tmp, tmp)
                zero = code.reg(); code.emit('LINT', zero, 0); code.emit('IDX', r, tmp, zero); t = RGB
                proven = self.in_bounds(e.sel[0], e.sel[0], WH - const(1), inner)
            else: self.err(e.pos, "a flat selection is a sequence of indices")
        code.emit('SEND')
        if not proven: F.add('Oob'); self.open_check(sc, e.pos, 'Oob', "screen selection is not proven within the device")
        return R(r, t, F, E)
    def in_bounds(self, lo, hi, maxv, sc):
        a, b = self.lin(lo, sc), self.lin(hi, sc)
        return a is not None and b is not None and sc.facts.ge0(a) and sc.facts.ge0(maxv - b)
    # ------------------------------------------------------------ recursion measures
    def check_measures(self):
        by_group = {}
        for caller, callee, args, facts, pos in self.recursive_calls:
            by_group.setdefault(self.scc[caller], []).append((caller, callee, args, facts, pos))
        for grp, calls in by_group.items():
            n = min(len(self.defs[d].params) for d in grp)
            ok_pos = None
            for p in range(n):
                good = True
                for caller, callee, args, facts, pos in calls:
                    a = args[p]; P = atom(('p', caller, p))
                    if a is None or not facts.ge0(a) or not facts.ge0(P - a - const(1)): good = False; break
                if good: ok_pos = p; break
            if ok_pos is None:
                caller, callee, _, _, pos = calls[0]
                self.err(pos, f"recursion through {', '.join(sorted(grp))} has no strictly decreasing N measure (manual 8): use until")
    # ------------------------------------------------------------ program
    def prune_functions(self):
        """Drop function values nothing refers to. A definition's body is generated again until its
        summary is stable (spec), and fold/until/scan retry their callback while the state domain
        widens; each attempt lifts its lambdas into new functions, and only the last attempt's are
        referenced. Every specialised definition is kept (a root, used or not); a lifted function is
        kept if a kept function names it (operands 'f': CLOS, CALLF, TRYF). Order is preserved."""
        roots = [sp.fid for sp in self.specs.values() if self.funcs[sp.fid] is not None]
        keep, todo = set(), list(roots)
        while todo:
            i = todo.pop()
            if i in keep: continue
            keep.add(i)
            for op, a in self.funcs[i].ins:
                todo.extend(v for s, v in zip(OPS[op][1], a) if s == 'f')
        if len(keep) == len(self.funcs): return
        new = {old: k for k, old in enumerate(sorted(keep))}
        for i in keep:
            f = self.funcs[i]
            f.ins = [(op, tuple(new[v] if s == 'f' else v for s, v in zip(OPS[op][1], a)) + tuple(a[len(OPS[op][1]):]))
                     for op, a in f.ins]
        self.funcs = [self.funcs[i] for i in sorted(keep)]
        for sp in self.specs.values():
            sp.fid = new.get(sp.fid, sp.fid)

    def compile(self, annex=False):
        if 'main' not in self.user: raise CompileError("no 'main' definition")
        if self.defs['main'].params: self.err(self.defs['main'].pos, "main takes no parameters")
        self.spec('main', [], 0)
        for name in sorted(self.user):          # check every fully typed definition, used or not
            d = self.defs[name]
            if name != 'main' and all(ann is not None for _, ann, _ in d.params):
                self.spec(name, [self.tyann(ann, p) for _, ann, p in d.params], d.pos)
        self.check_measures()
        self.prune_functions()
        main_fid = self.specs[('main', ())].fid
        out = bytearray(b'AXM\x02') + uv(3 if annex else 2)
        funcs = [f.assemble() for f in self.funcs]
        names = {n: self.const('!' + n) for n in self.fails}
        out += uv(len(self.consts))
        for s in self.consts:
            b = s.encode('utf-8'); out += uv(len(b)) + b
        out += uv(len(self.fails)) + b''.join(uv(c) + uv(names[n]) for n, c in self.fails.items())
        out += uv(len(funcs))
        for f, code in zip(self.funcs, funcs):
            out += uv(f.nparams) + uv(f.nregs) + uv(len(code)) + code
        out += uv(main_fid)
        if annex: out += self.annex()
        return bytes(out)
    def annex(self):
        """Revision-3 annex (FORMAT.md): chunks for tools, ignored by the engine."""
        def text(t): b = t.encode('utf-8'); return uv(len(b)) + b
        def chunk(kind, body): return uv(kind) + uv(len(body)) + bytes(body)
        labels, lab_idx, lines = [], {}, bytearray(uv(len(self.funcs)))
        for f in self.funcs:
            rows, last = [], None
            for off, pos in zip(f.offs, f.pos):
                if pos is None or pos < 0: continue
                w = self.loader.where(pos)               # "label line L:C"
                head, _, lc = w.rpartition('line ')
                ln, _, col = lc.partition(':')
                key = (head.rstrip(': ').rstrip(), int(ln), int(col))
                if key[0] not in lab_idx: lab_idx[key[0]] = len(labels); labels.append(key[0])
                row = (lab_idx[key[0]], key[1], key[2])
                if row != last: rows.append((off,) + row); last = row
            lines += uv(len(rows)) + b''.join(uv(o) + uv(si) + uv(l) + uv(c) for o, si, l, c in rows)
        names = uv(len(self.funcs)) + b''.join(text(f.name) for f in self.funcs)
        sources = uv(len(labels)) + b''.join(text(l) for l in labels)
        return (chunk(1, names) + chunk(2, sources) + chunk(3, lines)
                + chunk(4, text(REGISTRY_DIGEST)))
    def interface(self):
        """Check every exported definition of the root module and describe the module: its identity, what
        it uses, and each exported signature with its preconditions (the leading needs on parameters)."""
        lines = [f"module identity {self.root.ident}"]
        if self.fullname:
            effects = set().union(*[d.effects for d in self.root.defs if d.export])
            lines.append(f"  name {self.fullname}")
            lines.append(f"  header {header_line(self.fullname.split('.')[-1], self.fullname, self.root.ident[:PIN_SHOWN], ())}"
                         + (f"   (add the effects of the exports you use: {' '.join(sorted(effects))})" if effects else ''))
        for p, ident in self.root.uses: lines.append(f"  uses {p}  {ident}")
        for path, digest in sorted(self.root.artifacts.items()): lines.append(f"  artifact {path}  sha256 {digest}")
        for d in self.root.defs:
            if not d.export: continue
            sp, pts = self.spec(d.name, [self.tyann(t, pp) for _, t, pp in d.params], d.pos)
            params = ', '.join(f"{pn}:{show(t)}" for (pn, _, _), t in zip(d.params, pts))
            tail = ''.join(' !' + f for f in sorted(d.fails)) + ''.join(' ' + e for e in sorted(d.effects))
            lines.append(f"export {d.source_name}({params}) : {show(sp.result)}{tail}")
            k = 0
            while k < len(d.body) and d.body[k].kind == 'need' and self.only_params(d.body[k].cond, {p[0] for p in d.params}):
                lines.append(f"    requires  {self.src[d.body[k].pos:d.body[k].end]}"); k += 1
        for n, t in self.root.type_exports.items():
            lines.append(f"export type {n} = {show(self.tyann(t, 0))}")
        return lines
    def srctext(self, a, b):
        if a < 0: return PRELUDE[a + 10**9:b + 10**9]
        for s in reversed(self.loader.sources):
            if s.base <= a <= s.base + len(s.src): return s.src[a - s.base:b - s.base]
        return ''
    def lc(self, pos):
        """{"line", "col"} of a root offset (1-based), or the module label and position elsewhere."""
        w = self.loader.where(pos) if pos is not None and pos >= 0 else 'prelude'
        head, _, rest = w.rpartition('line ')
        if not rest or ':' not in rest: return {'where': w}
        ln, _, col = rest.partition(':')
        out = {'line': int(ln), 'col': int(col)}
        if head.strip(': '): out['module'] = head.strip(': ').strip()
        return out
    def requires(self, d):
        out, k = [], 0
        while k < len(d.body) and d.body[k].kind == 'need' and self.only_params(d.body[k].cond, {p[0] for p in d.params}):
            out.append(self.srctext(d.body[k].pos, d.body[k].end)); k += 1
        return out
    def callable_info(self, d, shown, origin):
        info = {'name': shown, 'from': origin,
                'params': [{'name': pn, 'type': show(self.tyann(ann, pp)) if ann is not None else None} for pn, ann, pp in d.params],
                'result': show(self.tyann(d.ann, d.pos)) if d.ann is not None else None,
                'requires': self.requires(d)}
        if d.f.get('export') or d.fails is not None or d.effects is not None:
            info['declared'] = {'fails': sorted(d.fails) if d.fails is not None else None,
                                'effects': sorted(d.effects) if d.effects is not None else None}
        inst = []
        for key in self.order:
            if key[0] != d.name or not self.specs[key].done: continue
            sp = self.specs[key]
            inst.append({'args': [show(x) for x in key[1]], 'result': show(sp.result),
                         'fails': sorted(sp.Fall), 'effects': sorted(sp.E)})
        info['instances'] = inst
        return info
    def context(self, probe, error=None):
        """The JSON answer of axc --at (format axiom-context/1, docs/CONTEXT.md)."""
        out = {'format': 'axiom-context/1', 'at': self.lc(probe.target)}
        d = self.defs.get(probe.owner)
        if d is not None:
            out['function'] = self.callable_info(d, d.f.get('source_name', d.name), 'this module')
            del out['function']['instances']
            instances = []
            for key in self.order:
                if key[0] != probe.owner or key not in probe.best: continue
                snap = probe.best.get(key)
                sp = self.specs[key]
                inst = {'args': [show(x) for x in key[1]], 'result': show(sp.result) if sp.done else None,
                        'fails': sorted(getattr(sp, 'Fall', sp.F)), 'effects': sorted(sp.E)}
                if snap is not None:
                    pos, env, facts = snap
                    names, scope = {}, []
                    for n, b in env.items():
                        if b.atom is not None:
                            names[b.atom] = n; names[('len', b.atom)] = f"len({n})"
                        kind = 'parameter' if isinstance(b.atom, tuple) and b.atom[:1] == ('p',) else 'local'
                        if b.fn is not None: ty = 'function value' if isinstance(b.fn, FnVal) else 'function parameter'
                        else: ty = show(b.t)
                        scope.append({'name': n, 'type': ty, 'kind': kind})
                    seen, fl = set(), []
                    ge_keys = {g.key() for g in facts.ge}
                    for g in facts.ge:
                        neg = g.scale(-1)
                        if neg.key() in ge_keys:
                            if neg.key() in seen: continue
                            s = fact_text(g, names, '==')
                        else: s = fact_text(g, names, '>=')
                        seen.add(g.key())
                        if s and s not in fl: fl.append(s)
                    for n in facts.ne:
                        s = fact_text(n, names, '!=')
                        if s and s not in fl: fl.append(s)
                    inst['scope_at'] = self.lc(pos)
                    inst['names'] = scope
                    inst['facts'] = fl
                inst['open'] = [dict({k: v for k, v in o.items() if k != 'pos'}, **self.lc(o['pos'])) for o in probe.open.get(key, [])]
                instances.append(inst)
            out['instances'] = instances
            if not instances:
                out['note'] = f"{out['function']['name']} was not compiled: main does not reach it and its parameters are not all annotated"
        cs = []
        for dd in self.root.defs:
            cs.append(self.callable_info(dd, dd.f.get('source_name', dd.name), 'this module'))
        for local, (internal, path) in sorted(self.root.visible.items()):
            info = self.callable_info(self.defs[internal], local, path); cs.append(info)
        for name in sorted(n for n, dd in self.defs.items() if n not in self.user and n not in self.imported):
            cs.append(self.callable_info(self.defs[name], name, 'prelude'))
        out['callables'] = cs
        out['builtins'] = [{'sig': s, 'fails': list(f), 'effects': list(e), **({'note': n} if n else {})}
                           for _, (s, f, e, n) in sorted(BUILTIN_SIGS.items())]
        out['app_calls'] = [{'name': name, 'code': APP_CALLS[name][0], 'arity': APP_CALLS[name][1], **contract}
                            for name, contract in sorted(APP_CONTRACTS.items())]
        out['forms'] = [{'form': fm, 'sig': s, 'fails': list(f), 'effects': list(e), **({'note': n} if n else {})}
                        for fm, s, f, e, n in FORMS]
        out['failures'] = {'builtin': sorted(BUILTIN_FAIL, key=BUILTIN_FAIL.get), 'user': sorted(self.fails)}
        if error is not None: out['error'] = error
        return out
    def review(self):
        lines = []
        for key in self.order:
            name, pts = key
            if name not in self.user: continue
            sp = self.specs[key]
            F = sorted('!' + f for f in sp.F) + [f"!{n} (unless the call proves its need)" for n, _, _ in sp.pre if n not in sp.F]
            lines.append(f"  {name}({', '.join(show(t) for t in pts)}) : {show(sp.result)}   F {{{', '.join(F)}}}   E {{{', '.join(sorted(sp.E))}}}")
        return lines

def context_main(path, at):
    """axc FILE --at=LINE:COL: JSON on stdout describing what can be written there (docs/CONTEXT.md).
    Exit 0 when the program compiles, 1 when it does not (the JSON then also has "error" and whatever
    was learned before the error), 2 for a bad position."""
    import json
    src = open(path, encoding='utf-8').read()
    try:
        ln, _, col = at.partition(':'); ln, col = int(ln), int(col or 1)
        lines = src.split('\n')
        if not (1 <= ln <= len(lines) and 1 <= col <= len(lines[ln - 1]) + 1): raise ValueError
        target = sum(len(x) + 1 for x in lines[:ln - 1]) + col - 1
    except ValueError:
        print(f"{path}: --at needs LINE:COL inside the file, got {at!r}", file=sys.stderr); return 2
    error, c = None, None
    try:
        c = Compiler(src, path)
        owner = None
        for d in sorted(c.root.defs, key=lambda d: d.pos):
            if d.pos <= target: owner = d.name
        PROBE[0] = ContextProbe(target, owner)
        try: c.compile()
        except CompileError as e: error = str(e)
    except CompileError as e:
        print(json.dumps({'format': 'axiom-context/1', 'error': str(e)}, indent=1, ensure_ascii=False)); return 1
    finally:
        probe, PROBE[0] = PROBE[0], None
    print(json.dumps(c.context(probe, error), indent=1, ensure_ascii=False))
    return 1 if error else 0

def where_main(path, spec, program=None):
    """axc FILE --where=FUNCTION:OFFSET [--program=P]: the source check behind a runtime failure. The host
    reports {"issue": "!Range", "function": F, "at": OFFSET} for a failure; this recompiles FILE (the same
    source gives the same program; with --program the bytes are compared) and prints JSON naming the
    function, the source position and, for a failed need, its text. Exit 0, 1 (does not compile or does
    not match), 2 (bad position)."""
    import json
    try:
        fs, _, os_ = spec.partition(':'); fid, at = int(fs), int(os_)
    except ValueError:
        print(f"--where needs FUNCTION:OFFSET, got {spec!r}", file=sys.stderr); return 2
    try:
        c = Compiler(open(path, encoding='utf-8').read(), path); code = c.compile()
    except CompileError as e:
        print(f"{path}: {e}", file=sys.stderr); return 1
    if program is not None:
        with open(program, 'rb') as f: body = f.read()
        if not (body == code or (body[4:5] == b'\x03' and body[5:len(code)] == code[5:])):   # revision 3 adds an annex
            print(f"{program} was not compiled from {path} as it is now; recompile it", file=sys.stderr); return 1
    if not (0 <= fid < len(c.funcs)) or not (0 <= at < c.funcs[fid].offs[-1]):
        print(f"no function {fid} with an instruction at byte {at}", file=sys.stderr); return 2
    f = c.funcs[fid]
    i = max(k for k in range(len(f.ins)) if f.offs[k] <= at)
    pos = f.pos[i] if i < len(f.pos) else None
    out = {'format': 'axiom-where/1', 'function': f.name}
    if pos is not None and pos >= 0:
        out.update(c.lc(pos))
        if pos in c.need_at:
            text, fail = c.need_at[pos]; out.update(kind='need', check=text, fail='!' + fail)
        else:
            out.update(kind='expression', source=c.srctext(pos, pos + 80).split('\n')[0].strip())
    print(json.dumps(out, ensure_ascii=False))
    return 0

def interface_main(target):
    """--interface NAME: every module whose full name is NAME or starts with NAME. (a namespace), as plain text."""
    roots = module_roots(EXTRA_ROOTS)
    known = all_modules(roots)
    names = [n for n in sorted(known) if n == target or n.startswith(target + '.')]
    if not names:
        near = closest(target, list(known) + sorted({n.split('.')[0] for n in known}))
        print(f"no module or namespace named {target} in the module roots ({', '.join(roots)})."
              + (f" Did you mean: {', '.join(near)}?" if near else ''), file=sys.stderr)
        return 1
    status, out = 0, []
    for n in names:
        if len(known[n]) > 1:
            print(f"{n}: found in more than one module root ({', '.join(known[n])})", file=sys.stderr); status = 1; continue
        path = known[n][0]
        try:
            c = Compiler(open(path, encoding='utf-8').read(), path, roots, fullname=n); lines = c.interface(); c.check_measures()
        except CompileError as e:
            print(f"{n}: {e}", file=sys.stderr); status = 1; continue
        for w in c.warnings: print(f"{n}: warning: {w}", file=sys.stderr)
        if out: out.append('')
        out += lines
    print('\n'.join(out))
    return status

def main(argv):
    EXTRA_ROOTS[:] = [a[len('--path='):] for a in argv if a.startswith('--path=')]
    args = [a for a in argv[1:] if not a.startswith('--')]
    if '--modules' in argv and not args:
        roots = module_roots(EXTRA_ROOTS)
        for n, files in sorted(all_modules(roots).items()):
            print(f"{n}  {files[0]}" + (f"  (also in {', '.join(files[1:])}: ambiguous)" if len(files) > 1 else ''))
        return 0
    if '--interface' in argv and len(args) == 1 and not os.path.isfile(args[0]) and FULL_NAME.fullmatch(args[0] + '.x'):
        return interface_main(args[0])
    if '--interface' in argv and len(args) == 1:
        src = open(args[0], encoding='utf-8').read()
        try:
            c = Compiler(src, args[0]); lines = c.interface(); c.check_measures()
        except CompileError as e:
            print(f"{args[0]}: {e}", file=sys.stderr); return 1
        for w in c.warnings: print(f"{args[0]}: warning: {w}", file=sys.stderr)
        print('\n'.join(lines)); return 0
    at = next((a[len('--at='):] for a in argv if a.startswith('--at=')), None)
    if at is not None and len(args) == 1:
        return context_main(args[0], at)
    wh = next((a[len('--where='):] for a in argv if a.startswith('--where=')), None)
    if wh is not None and len(args) == 1:
        return where_main(args[0], wh, next((a[len('--program='):] for a in argv if a.startswith('--program=')), None))
    if len(args) != 3 or args[1] != '-o':
        print("usage: axc.py source.axc -o program.axiom [--review] [--certs=FILE] [--annex] [--path=DIR]…\n"
              "       axc.py --interface module.axc | --interface NAME (a module or a whole namespace, e.g. std)\n"
              "       axc.py --modules   (every module in the module roots)\n"
              "       axc.py source.axc --where=FUNCTION:OFFSET [--program=P]   (the check behind a runtime failure)", file=sys.stderr); return 2
    src = open(args[0], encoding='utf-8').read()
    if '--app' in argv:
        # an app: entries ui_init, ui_frame, ui_touch (and optional ui_move, ui_cancel, ui_lost), each
        # a fully typed root; the program's own main does nothing (the platform calls the entries)
        if not re.search(r'^main\s*=', src, re.M):
            src += '\nmain = 0\n'
    certs = next((a[len('--certs='):] for a in argv if a.startswith('--certs=')), None)
    global CERT_SINK
    if certs: CERT_SINK = []
    try:
        c = Compiler(src, args[0]); code = c.compile(annex='--annex' in argv)
    except CompileError as e:
        print(f"{args[0]}: {e}", file=sys.stderr); return 1
    open(args[2], 'wb').write(code)
    log = os.environ.get('AXC_OPCODE_LOG')
    if log:   # evidence collection only (tools/evidence.py): program hash, then its mnemonics
        import hashlib
        with open(log, 'a', encoding='utf-8') as f:
            f.write(hashlib.sha256(code).hexdigest() + ' ' + ' '.join(sorted(EMITTED)) + '\n')
    if certs:
        import json
        seen, obl = set(), []
        for rec in CERT_SINK:                  # a definition can be checked more than once (fixpoint)
            k = json.dumps(rec, sort_keys=True)
            if k not in seen: seen.add(k); obl.append(rec)
        with open(certs, 'w', encoding='utf-8') as f:
            json.dump({'format': 'axiom-lincert/1', 'source': os.path.basename(args[0]), 'obligations': obl}, f, indent=1)
    for w in c.warnings: print(f"{args[0]}: warning: {w}", file=sys.stderr)
    if '--review' in argv:
        print('\n'.join(c.review())); print(f"  {len(code)} bytes, {len(c.funcs)} engine functions")
    return 0

if __name__ == '__main__':
    sys.exit(main(sys.argv))
