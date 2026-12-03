"""Direct ARM64 executables from AXIOM format-2 bytecode, with the facts of compiler/axfacts.py.

This is the bytecode path of the plan in ../ROADMAP.md: the same bytecode and the same proven facts
(kinds, exact intervals, liveness) that compiler/axnative.py uses, turned into AArch64 instruction
words and a static ELF executable. No C, assembler, linker, libc or interpreter is involved.

What it compiles: a program whose `main` calls integer functions and prints their results
(`main = >Out enc(Dec, f(...))`), where every function reachable from main is one axfacts proves
native: integers, Booleans, records of those and closures of known functions (until, fold bodies),
with branches, loops, direct and closure calls and recursion. Each function becomes a real machine
function (BL/RET), every value an int64 machine value, a record its fields, a closure its captures.

Exactness. AXIOM integers are unbounded; here they are int64, so every operation whose exact result
might not fit is checked, except where axfacts' interval proof (f.safe) shows it cannot fail. A check
that fires never yields a wrong number: the program stops with exit code 3 and says the exact result
is beyond this native realization (the interpreter computes it). AXIOM failures (need, FAIL, division
by zero, a negative N) stop with exit code 1. The stack is checked at every function entry (exit 3).
Step budgets are not enforced (the console host's default budget is not part of this subset).
Unsupported programs are rejected at compile time, before an executable exists.
"""
import argparse
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / 'compiler'))
import axfacts as F  # noqa: E402
import direct  # noqa: E402
import lowering as L  # noqa: E402

need = direct.need
CompileError = direct.CompileError

# Condition codes.
EQ, NE, HS, LO, MI, PL, VS, VC, HI, LS, GE, LT, GT, LE = range(14)
SCRATCH = (9, 10, 11, 12, 13, 14, 15)
SAVED = (19, 20, 21, 22, 23, 24, 25, 26, 27)   # x28 holds the stack floor
FLOOR = 28
STACK_BYTES = 256 << 20
ARENA_BYTES = 1 << 30
GUARD = 64 << 10
TOP = -8                          # [x28 - 8]: the arena's top (globals live in the guard below the stack)
MAX_RANGE = 1 << 28               # the interpreter's largest sequence
assert 2 * (ARENA_BYTES // 8) <= MAX_RANGE   # two arena lists joined never pass it (CAT checks no length)
MAX_FRAME = 4080
FAIL_EXIT, BEYOND_EXIT = 1, 3
SUPPORTED = (F.ARITH | {'LINT', 'LBOOL', 'MOVE', 'NEG', 'EQ', 'LT', 'LE', 'NOT', 'JMP', 'JF', 'JT',
                        'CALLF', 'CALL', 'CLOS', 'REC', 'GET', 'RET', 'FAIL', 'ASN', 'ASU8', 'ASI',
                        'EVEN', 'BITLEN', 'SEQ', 'CAT', 'LEN', 'IDX', 'RANGE', 'PUSH', 'SETX', 'ISQRT'})
# made by lowering.py: BIC (band(m, -1 - x)), MARK, RELEASE, COMPACT, SLOTS


def nslots(k):
    """Machine words of a value of kind k here: a sequence built here (STK) is a pointer and a length;
    the facts' third word of it is not used by this backend, so it is neither kept nor moved."""
    if k == F.STK:
        return 2
    if k in (F.TAB, F.SEQK):
        return 1
    if isinstance(k, tuple) and k[0] == 'rec':
        return sum(nslots(v) for _, v in k[1])
    if isinstance(k, tuple) and k[0] == 'clo':
        return sum(nslots(v) for v in k[2])
    return F.nslots(k)


def arena_value(k):
    return F.has_stk(k) or F.has_kind(k, F.TAB)


def field(k, name):
    """The first word and the kind of field `name` of record kind k, in this backend's words."""
    off = 0
    for n, v in k[1]:
        if n == name:
            return off, v
        off += nslots(v)
    raise AssertionError(name)


def scalar_kind(k):
    """Kinds this backend represents: integers, Booleans, ranges, sequences built here (STK: a pointer
    into the arena and a length), records and closures of those."""
    if k in (F.I, F.B, F.RNG, F.STK, F.TAB, F.SEQK):
        return True
    if isinstance(k, tuple) and k[0] == 'rec':
        return all(scalar_kind(v) for _, v in k[1])
    if isinstance(k, tuple) and k[0] == 'clo':
        return all(scalar_kind(v) for v in k[2])
    return False


class Asm(direct.Code):
    """direct.Code plus calls (BL), conditional select and the register forms used here."""

    def bl(self, name):
        self.fixups.append((len(self.words), name, 'bl', 0))
        self.emit(0)

    def finish(self):
        calls = [x for x in self.fixups if x[2] == 'bl']
        self.fixups = [x for x in self.fixups if x[2] != 'bl']
        for at, name, _, _ in calls:
            need(name in self.labels, 'missing machine label')
            self.words[at] = 0x94000000 | ((self.labels[name] - at) & ((1 << 26) - 1))
        return super().finish()

    def rrr(self, base, d, n, m):
        self.emit(base | (m << 16) | (n << 5) | d)

    def mov_r(self, d, s):
        if d != s:
            self.emit(0xAA0003E0 | (s << 16) | d)

    def cmp(self, n, m):
        self.emit(0xEB00001F | (m << 16) | (n << 5))

    def cmp_i(self, n, imm):
        need(0 <= imm < 4096, 'compare immediate')
        self.emit(0xF100001F | (imm << 10) | (n << 5))

    def csel(self, d, n, m, cond):           # d = cond ? n : m
        self.emit(0x9A800000 | (m << 16) | (cond << 12) | (n << 5) | d)

    def cset(self, d, cond):
        self.emit(0x9A9F07E0 | ((cond ^ 1) << 12) | d)

    def ldr(self, t, off, base=31):
        need(off % 8 == 0 and 0 <= off < 32768, 'stack offset')
        self.emit(0xF9400000 | ((off // 8) << 10) | (base << 5) | t)

    def str_(self, t, off, base=31):
        need(off % 8 == 0 and 0 <= off < 32768, 'stack offset')
        self.emit(0xF9000000 | ((off // 8) << 10) | (base << 5) | t)

    def ldur(self, t, off, base):
        need(-256 <= off < 256, 'unscaled offset')
        self.emit(0xF8400000 | ((off & 0x1FF) << 12) | (base << 5) | t)

    def stur(self, t, off, base):
        need(-256 <= off < 256, 'unscaled offset')
        self.emit(0xF8000000 | ((off & 0x1FF) << 12) | (base << 5) | t)

    def sp_sub(self, n):
        need(0 <= n < 4096, 'frame size')
        self.emit(0xD1000000 | (n << 10) | (31 << 5) | 31)

    def sp_add(self, n):
        need(0 <= n < 4096, 'frame size')
        self.emit(0x91000000 | (n << 10) | (31 << 5) | 31)

    def svc(self):
        self.emit(0xD4000001)


ADD, ADDS, SUB, SUBS = 0x8B000000, 0xAB000000, 0xCB000000, 0xEB000000
AND, ORR, EOR = 0x8A000000, 0xAA000000, 0xCA000000
MUL, SMULH, SDIV = 0x9B007C00, 0x9B407C00, 0x9AC00C00
LSLV, ASRV = 0x9AC02000, 0x9AC02800


def msub(c, d, n, m, a):       # d = a - n*m
    c.emit(0x9B008000 | (m << 16) | (a << 10) | (n << 5) | d)


class Function:
    """One native function: its code after inlining and cleanup (lowering.py), its slots, their homes
    (a machine register or a stack word) and its frame."""

    def __init__(self, f, consts, by_index, names, inline_ok, sccs):
        self.f, self.consts, self.by_index = f, consts, by_index
        self.name = names[f.index] if f.index < len(names) else f'fn{f.index}'
        need(f.ok, f'{self.name}: not native ({f.why})')
        for k, (at, e, a) in enumerate(f.ins):
            need(e['name'] in SUPPORTED, f'{self.name}: unsupported instruction {e["name"]}')
        kinds = kinds_of(f)
        for r, k in kinds.items():
            need(scalar_kind(k), f'{self.name}: unsupported value kind {F.show(k)}')
        need(nslots(f.ret) <= 8, f'{self.name}: result too wide')
        low = L.Lowered(f, by_index, inline_ok, sccs, kinds_of, consts)
        self.low, self.code = low, low.code
        kinds = {r: k for r, k in low.K.items() if isinstance(r, int)}
        self.K = kinds
        # Slots: every register's machine values, in order.
        self.slots, n = {}, 0
        for r in sorted(kinds):
            w = nslots(kinds[r])
            self.slots[r] = list(range(n, n + w))
            n += w
        # A register the facts cannot prove set before a read gets a flag slot: 0 until written, and a
        # read of it while 0 is the interpreter's failure for an unset register.
        self.flag = {}
        for r in sorted(low.flagged):
            self.flag[r] = n
            n += 1
        self.nslots = n
        self.all_params = [s for r in low.param_regs for s in self.slots[r]]
        need(sum(nslots(k) for k in f.params) == len(self.all_params), f'{self.name}: parameter layout')
        # recursion invariants (lowering.recursion_invariants) live in global words: the body's own
        # parameters are the others
        self.inv = [r for r in low.param_regs if r in low.invariant]
        self.inv_slots = [s for r in self.inv for s in self.slots[r]]
        self.params = [s for r in low.param_regs if r not in low.invariant for s in self.slots[r]]
        self.self_pos = [q for q, r in enumerate(low.param_regs) if r not in low.invariant]
        self.loopstack = low.loopstack
        self.base = 29 if self.loopstack else 31       # frame slots: from x29 while levels are pushed
        code = self.code
        self.allocates = any(i.name in ('SEQ', 'CAT', 'PUSH', 'SETX') and kinds.get(i.a[0]) in (F.STK, F.TAB) for i in code)
        # [v...] only appended (xs ++ [v...] next, the list itself read nowhere else): no list is made
        targets = {i.a[-1] for i in code if i.name in L.JUMPS} | {resolve(code, i.a[-1]) for i in code if i.name in L.JUMPS}
        if low.resume:
            targets.add(low.resume[0])
        self.fused = set()
        for k in range(len(code) - 1):
            i, j = code[k], code[k + 1]
            if (i.name == 'SEQ' and j.name == 'CAT' and kinds.get(i.a[0]) == F.STK and j.a[2] == i.a[0]
                    and j.a[1] != i.a[0] and k + 1 not in targets and i.a[0] not in self.flag):
                if not any(q != k + 1 and (i.a[0] in L.reads(x) or (q != k and i.a[0] in L.defs(x)))
                           for q, x in enumerate(code)):
                    self.fused.add(k)
        # a comparison read only by the jump right after it: one compare-and-branch
        uses = {}
        defs = {}
        for k, i in enumerate(code):
            for r in L.reads(i):
                uses[r] = uses.get(r, 0) + 1
            for w in L.defs(i):
                defs[w] = defs.get(w, 0) + 1
        self.branch_fused = set()
        for k in range(len(code) - 1):
            i, j = code[k], code[k + 1]
            if (i.name in ('LT', 'LE', 'EQ', 'NE') and j.name in ('JF', 'JT') and j.a[0] == i.a[0]
                    and uses.get(i.a[0]) == 1 and defs.get(i.a[0]) == 1 and i.a[0] not in self.flag
                    and k + 1 not in targets and F.nslots(kinds[i.a[1]]) == 1 and plain(kinds[i.a[1]])):
                self.branch_fused.add(k)
        # registers set once, by a literal: their value where read (never unset: not flagged)
        self.const = {}
        for i in code:
            if (i.name == 'LINT' and defs.get(i.a[0]) == 1 and i.a[0] not in self.flag
                    and F.INT64_MIN <= i.a[1] <= F.INT64_MAX):
                self.const[i.a[0]] = i.a[1]
        self.home = self.assign_homes()

    def callees(self):
        return {i.a[1] for i in self.code if i.name in ('CALLF', 'CLOS')}

    def assign_homes(self):
        konst = {self.slots[r][0]: v for r, v in self.const.items()}
        regs = L.allocate(self.low, self.slots, list(self.flag.values()) + list(konst) + self.inv_slots, self.params)
        self.saved = sorted({h[1] for h in regs.values() if h and h[1] in L.CALLEE} | ({29} if self.loopstack else set()))
        # Frame: [0, out) outgoing stack arguments, then x30, saved registers, the arena mark, stack slots.
        self.out = 8 * max([0] + [max(0, n - 8) for n in self.call_widths()])
        at = self.out
        self.lr = at
        at += 8
        self.save_at = at
        at += 8 * len(self.saved)
        self.mark_at = at
        at += 8
        home = {}
        used = set(self.params) | set(self.flag.values())
        for i in self.code:
            for r in L.reads(i) + L.defs(i):
                used |= set(self.slots.get(r, []))
        for s in range(self.nslots):
            if s not in used:
                home[s] = ('m', None)             # in no instruction: no stack word
            elif s in konst:
                home[s] = ('k', konst[s])         # a literal: made where it is read, never stored
            elif s in self.inv_slots:
                home[s] = ('g', None)             # a global word, placed by the compiler
            elif regs.get(s):
                home[s] = regs[s]
            else:
                home[s] = ('m', at)
                at += 8
        self.frame = (at + 15) // 16 * 16
        need(self.frame <= MAX_FRAME, f'{self.name}: frame too large')
        need(not self.loopstack or self.out == 0, f'{self.name}: stack arguments with pushed levels')
        return home

    def resume_pairs(self, args):
        """(live slot, argument slot) for a resume call: the values live where the callee resumes,
        but not its literals (made where read on both sides)."""
        out = []
        for r, x in zip(self.low.resume[1], args):
            if r not in self.const and r not in self.low.invariant:
                out += list(zip(self.slots[r], self.slots[x]))
        return out

    def call_regs(self, i):
        """The registers a CALLF passes: a self-call leaves out the recursion invariants."""
        if i.a[1] == self.f.index and self.inv:
            return [i.a[2][q] for q in self.self_pos]
        return i.a[2]

    def call_widths(self):
        for i in self.code:
            if i.name == 'CALLR':
                yield len(self.resume_pairs(i.a[2]))
            if i.name == 'CALLF':
                yield sum(len(self.slots[r]) for r in self.call_regs(i))
            elif i.name == 'CALL':
                yield len(self.slots[i.a[1]]) + sum(len(self.slots[r]) for r in i.a[2])


def resolve(code, k):
    """Where a jump to k really goes: through any jumps there."""
    for _ in range(8):
        if k < len(code) and code[k].name == 'JMP' and code[k].a[0] != k:
            k = code[k].a[0]
    return k


def kinds_of(f):
    kinds = dict(f.regkind)
    for p, k in enumerate(f.params):
        kinds[p] = k
    kinds['ret'] = f.ret
    return kinds


class Compiler:
    def __init__(self, data):
        funcs, consts, annex = F.decode(data)
        self.consts = consts
        self.names = annex.get('names') or []
        native = F.Analysis(funcs, consts).run()
        F.Ranges(native, consts).run()
        self.by_index = {f.index: f for f in funcs}
        self.main = funcs[0]
        self.c = Asm()
        self.funcs = {}
        self.labels = 0

    def label(self, what):
        self.labels += 1
        return f'L{self.labels}-{what}'

    # ---- values in homes
    def src(self, fn, s, scratch):
        kind, where = fn.home[s]
        if kind == 'r':
            return where
        if kind == 'k':
            self.c.mov(scratch, where)
            return scratch
        if kind == 'g':
            self.c.emit(0xF8400000 | ((where & 0x1FF) << 12) | (FLOOR << 5) | scratch)   # ldur scratch, [x28, #where]
            return scratch
        self.c.ldr(scratch, where, base=fn.base)
        return scratch

    def dst(self, fn, s, scratch):
        kind, where = fn.home[s]
        return where if kind == 'r' else scratch

    def commit(self, fn, s, reg):
        kind, where = fn.home[s]
        if kind == 'r':
            self.c.mov_r(where, reg)
        else:
            self.c.str_(reg, where, base=fn.base)

    def copy(self, fn, dsts, srcs):
        """dsts[i] = srcs[i] at once: correct when homes are shared (a register's value moving to the
        next slot's register, say)."""
        self.parallel(fn, [(fn.home[d], fn.home[s]) for d, s in zip(dsts, srcs)])

    # ---- the program
    def compile(self):
        todo = self.reachable()
        calls = {i: {a[1] for at, e, a in self.by_index[i].ins if e['name'] in ('CALLF', 'CLOS')} for i in todo}
        alloc = {i for i in todo if any(e['name'] in ('SEQ', 'CAT', 'PUSH', 'SETX') and self.by_index[i].regkind.get(a[0]) in (F.STK, F.TAB)
                                        for at, e, a in self.by_index[i].ins)}
        changed = True
        while changed:
            changed = False
            for i in todo:
                if i not in alloc and calls[i] & alloc:
                    alloc.add(i)
                    changed = True
        sccs = F.components({i: calls[i] for i in todo})

        def inline_ok(g):
            # small, native, every value representable, no unset reads; one that makes sequences only
            # if its result holds none ('mark': they are released where it would have returned)
            ok = (g.ok and g.index in calls and len(g.ins) <= L.INLINE_MAX
                  and not any(r >= g.nparams for r in g.need_def)
                  and all(scalar_kind(k) for k in kinds_of(g).values())
                  and all(e['name'] in SUPPORTED for at, e, a in g.ins))
            if ok and g.index in alloc:
                return 'mark' if not arena_value(g.ret) else False
            return ok
        for i in todo:
            self.funcs[i] = Function(self.by_index[i], self.consts, self.by_index, self.names, inline_ok, sccs)
        goff = TOP
        for i, fn in self.funcs.items():
            # Sequences made during a call die with it unless the result holds one: the arena's top
            # goes back to where it was at entry.
            fn.release = i in alloc and not arena_value(fn.f.ret) and not fn.loopstack
            for s in fn.inv_slots:                  # recursion invariants: words below the arena's top
                goff -= 8
                need(goff >= -256, 'too many recursion invariants')
                fn.home[s] = ('g', goff)
        self.start()
        for i in sorted(self.funcs):
            self.function(self.funcs[i])
        self.exits()
        code, data = self.c.finish()
        return elf(code, data)

    def reachable(self):
        seen, stack = [], []
        for at, e, a in self.main.ins:
            if e['name'] == 'CALLF':
                stack.append(a[1])
        while stack:
            i = stack.pop()
            if i in seen:
                continue
            seen.append(i)
            f = self.by_index[i]
            for at, e, a in f.ins:
                if e['name'] in ('CALLF', 'CLOS'):
                    stack.append(a[1])
        return sorted(seen)

    def start(self):
        """Entry: a stack of our own (mmap), the floor register, then main's instructions."""
        c = self.c
        c.mark('_start')
        c.mov(0, 0)
        c.mov(1, ARENA_BYTES + GUARD + STACK_BYTES)
        c.mov(2, 3)                       # PROT_READ | PROT_WRITE
        c.mov(3, 0x22 | 0x4000)           # MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE
        c.mov(4, (1 << 64) - 1)
        c.mov(5, 0)
        c.mov(8, 222)                     # mmap
        c.svc()
        c.mov(9, (1 << 64) - 4096)
        c.cmp(0, 9)
        c.branch('beyond', 'cond', HS)    # no memory for the stack and arena
        # [x0, +ARENA) arena | [+ARENA, +GUARD) globals, never stack | x28 = floor | stack | top
        c.mov(10, ARENA_BYTES + GUARD)
        c.rrr(ADD, FLOOR, 0, 10)
        c.emit(0xF8000000 | ((TOP & 0x1FF) << 12) | (FLOOR << 5) | 0)   # stur x0, [x28, #TOP]
        c.mov(10, STACK_BYTES)
        c.rrr(ADD, 9, FLOOR, 10)
        c.emit(0x9100013F)                # mov sp, x9
        self.entry()

    def entry(self):
        """main: integer literals, calls of native functions, enc(Dec, n), >Out, RET."""
        f, c = self.main, self.c
        kinds, known = {}, {}
        # each register gets W words: two for text, or a call's whole result (a record of scalars)
        W = max([2] + [nslots(self.funcs[a[1]].f.ret) for at, e, a in f.ins
                       if e['name'] == 'CALLF' and a[1] in self.funcs])
        bufs = sum(1 for at, e, a in f.ins if e['name'] in ('ENC', 'INLINE'))
        out = 8 * max([0] + [max(0, len(a[2]) - 8) for at, e, a in f.ins if e['name'] == 'CALLF'])
        base = out
        frame = (base + 8 * W * f.nregs + 32 * bufs + 15) // 16 * 16
        need(frame <= MAX_FRAME, 'main: frame too large')
        c.sp_sub(frame)

        def at(r, half=0):
            return base + 8 * W * r + 8 * half
        buf = base + 8 * W * f.nregs
        for k, (pos, e, a) in enumerate(f.ins):
            n = e['name']
            if n == 'LINT' or (n in MAIN_FOLD and all(r in known for r in a[1:])):
                # literals, and arithmetic of literals (main's arguments, such as 0 - 5), exactly
                v = a[1] if n == 'LINT' else MAIN_FOLD[n](*(known[r] for r in a[1:]))
                need(v is not None and F.INT64_MIN <= v <= F.INT64_MAX, 'main: value beyond int64')
                known[a[0]] = v
                c.mov(9, v); c.str_(9, at(a[0])); kinds[a[0]] = 'i'
            elif n == 'LBOOL':
                c.mov(9, 1 if a[1] else 0); c.str_(9, at(a[0])); kinds[a[0]] = 'b'
            elif n == 'LTXT':
                raw = self.consts[a[1]]
                raw = raw.encode() if isinstance(raw, str) else raw
                c.address(9, raw); c.str_(9, at(a[0]))
                c.mov(9, len(raw)); c.str_(9, at(a[0], 1)); kinds[a[0]] = 't'
            elif n == 'MOVE':
                need(a[1] in kinds, 'main: read of an unset register')
                if a[1] in known:
                    known[a[0]] = known[a[1]]
                for h in range(W):
                    c.ldr(9, at(a[1], h)); c.str_(9, at(a[0], h))
                kinds[a[0]] = kinds[a[1]]
            elif n == 'GET':
                rk = kinds.get(a[1])
                need(isinstance(rk, tuple) and rk[0] == 'rec', 'main: field of a non-record')
                off, fk = field(rk, self.consts[a[2]])
                need(fk in (F.I, F.B), 'main: only integer or Boolean fields')
                c.ldr(9, at(a[1], off)); c.str_(9, at(a[0]))
                kinds[a[0]] = 'i' if fk == F.I else 'b'
            elif n == 'CALLF':
                g = self.funcs[a[1]]
                need(all(kinds.get(r) in ('i', 'b') for r in a[2]), 'main: calls take integers or Booleans')
                plain = isinstance(g.f.ret, tuple) and g.f.ret[0] == 'rec' and all(v in (F.I, F.B) for _, v in g.f.ret[1])
                need(len(g.all_params) == len(a[2]) and (g.f.ret in (F.I, F.B) or plain), f'main: call of {g.name}')
                for i, r in enumerate(a[2]):
                    want = F.I if kinds[r] == 'i' else F.B
                    need(g.f.params[i] == want, f'main: argument {i} of {g.name}')
                    reg = i if i < 8 else 9
                    c.ldr(reg, at(r))
                    rng = g.f.pr[i] if getattr(g.f, 'pr', None) else None
                    if want == F.I and rng is not None and rng != (F.INT64_MIN, F.INT64_MAX):
                        self.range_check(reg, rng)
                    if i >= 8:
                        c.str_(9, 8 * (i - 8))
                c.bl(f'f{a[1]}')
                if plain:                       # a record of integers and Booleans: one word each
                    for h in range(nslots(g.f.ret)):
                        c.str_(h, at(a[0], h))
                    kinds[a[0]] = g.f.ret
                else:
                    c.str_(0, at(a[0])); kinds[a[0]] = 'i' if g.f.ret == F.I else 'b'
            elif n == 'INLINE':
                end = buf + 32
                self.read_line(buf, at(a[0]), at(a[0], 1))
                buf = end
                kinds[a[0]] = 't'
            elif n == 'DEC':
                need(a[1] == 1 and kinds.get(a[2]) == 't', 'main: only dec(Dec, text)')
                self.parse_decimal(at(a[2]), at(a[2], 1), at(a[0]))
                kinds[a[0]] = 'i'
            elif n == 'ASN' and kinds.get(a[1]) == 'i':
                c.ldr(9, at(a[1]))
                c.cmp_i(9, 0); c.branch('fail', 'cond', LT)         # a negative value as N
                c.str_(9, at(a[0])); kinds[a[0]] = 'i'
            elif n == 'ENC':
                need(a[1] == 1 and kinds.get(a[2]) == 'i', 'main: only enc(Dec, integer)')
                end = buf + 32
                buf = end
                self.decimal(at(a[2]), end, at(a[0]), at(a[0], 1))
                kinds[a[0]] = 't'
            elif n == 'OUT':
                need(kinds.get(a[0]) == 't', 'main: >Out takes text')
                c.ldr(1, at(a[0])); c.ldr(2, at(a[0], 1))
                self.write(1)
            elif n == 'RET':
                c.mov(0, 0); c.mov(8, 93); c.svc()
            else:
                raise CompileError(f'main: unsupported instruction {n}')

    def range_check(self, reg, rng):
        """Bail unless lo <= reg <= hi (an entry argument outside the range the facts assume)."""
        c = self.c
        lo, hi = rng
        if lo > F.INT64_MIN:
            c.mov(16, lo); c.cmp(reg, 16); c.branch('beyond', 'cond', LT)
        if hi < F.INT64_MAX:
            c.mov(16, hi); c.cmp(reg, 16); c.branch('beyond', 'cond', GT)

    def read_line(self, buf, ptr, length):
        """@In.line: the bytes before the next newline (or the end of input) into the 32 bytes at
        [sp+buf], one read at a time so later lines stay unread. What this exact path does not cover
        (no input at all, a read error, a line of 32 bytes or more) bails, so the engine decides."""
        c = self.c
        L = self.label('line')
        c.mov(11, 0)
        c.mark(L + 'next')
        c.emit(0x910003EA | (buf << 10))                       # add x10, sp, #buf
        c.mov(0, 0); c.rrr(ADD, 1, 10, 11); c.mov(2, 1); c.mov(8, 63); c.svc()   # read(0, x1, 1)
        c.mov(9, (1 << 64) - 4)
        c.cmp(0, 9); c.branch(L + 'next', 'cond', EQ)          # EINTR: again
        c.cmp_i(0, 1); c.branch(L + 'end', 'cond', NE)         # end of input (or an error)
        c.emit(0x38606800 | (11 << 16) | (10 << 5) | 9)        # ldrb w9, [x10, x11]
        c.cmp_i(9, 10); c.branch(L + 'eol', 'cond', EQ)
        c.immediate(11, 11, 1)
        c.cmp_i(11, 32); c.branch('beyond', 'cond', HS)
        c.branch(L + 'next')
        c.mark(L + 'end')
        c.cmp_i(0, 0); c.branch('beyond', 'cond', NE)          # a read error
        c.branch('beyond', 'zero', 11)                         # no line at all (!Empty): the engine's
        c.branch(L + 'done')
        c.mark(L + 'eol')                                      # "\r\n" ends a line as "\n" does
        c.branch(L + 'done', 'zero', 11)
        c.immediate(12, 11, 1, subtract=True)
        c.emit(0x38606800 | (12 << 16) | (10 << 5) | 9)        # ldrb w9, [x10, x12]
        c.cmp_i(9, 13); c.branch(L + 'done', 'cond', NE)
        c.mov_r(11, 12)
        c.mark(L + 'done')
        c.str_(10, ptr); c.str_(11, length)

    def parse_decimal(self, ptr, length, dst):
        """dec(Dec, text) for text of an optional '-' and decimal digits whose value fits int64; any
        other text bails, so the engine gives its own answer (a !Parse, or a big integer)."""
        c = self.c
        L = self.label('dec')
        c.ldr(10, ptr); c.ldr(11, length)
        c.branch('beyond', 'zero', 11)
        c.mov(12, 0); c.mov(13, 0); c.mov(14, 0); c.mov(15, 10)
        c.emit(0x39400149)                                     # ldrb w9, [x10]
        c.cmp_i(9, 45); c.branch(L + 'digit', 'cond', NE)      # '-'
        c.mov(12, 1); c.mov(13, 1)
        c.cmp_i(11, 1); c.branch('beyond', 'cond', EQ)
        c.mark(L + 'digit')                                    # x14 = -(the value so far), never > 0
        c.emit(0x38606800 | (13 << 16) | (10 << 5) | 9)        # ldrb w9, [x10, x13]
        c.immediate(9, 9, 48, subtract=True)
        c.cmp_i(9, 9); c.branch('beyond', 'cond', HI)
        c.rrr(SMULH, 16, 14, 15); c.rrr(MUL, 14, 14, 15)
        c.emit(0xEB80FC1F | (14 << 16) | (16 << 5))            # cmp x16, x14, asr #63
        c.branch('beyond', 'cond', NE)
        c.rrr(SUBS, 14, 14, 9); c.branch('beyond', 'cond', VS)
        c.immediate(13, 13, 1)
        c.cmp(13, 11); c.branch(L + 'digit', 'cond', LO)
        c.branch(L + 'pos', 'zero', 12)                        # negative: as accumulated
        c.branch(L + 'store')
        c.mark(L + 'pos')
        c.rrr(SUBS, 14, 31, 14); c.branch('beyond', 'cond', VS)    # negs x14, x14
        c.mark(L + 'store')
        c.str_(14, dst)

    def decimal(self, src, end, ptr, length):
        """Signed decimal text of the int64 at [sp+src] into the bytes before [sp+end]."""
        c = self.c
        L = self.label('dec')
        c.ldr(9, src)
        c.emit(0x910003EA | (end << 10))       # add x10, sp, #end
        c.mov(11, 0); c.mov(12, 0)
        c.cmp_i(9, 0)
        c.branch(L + 'pos', 'cond', GE)
        c.emit(0xCB0003E0 | (9 << 16) | 9)     # neg x9, x9 (unsigned magnitude; MIN stays 2^63)
        c.mov(12, 1)
        c.mark(L + 'pos')
        c.mov(13, 10)
        c.mark(L + 'digit')
        c.rrr(0x9AC00800, 14, 9, 13)           # udiv x14, x9, x13
        msub(c, 15, 14, 13, 9)                 # x15 = x9 - x14*10
        c.immediate(15, 15, 48)
        c.immediate(10, 10, 1, True)
        c.emit(0x39000000 | (10 << 5) | 15)    # strb w15, [x10]
        c.immediate(11, 11, 1)
        c.mov_r(9, 14)
        c.branch(L + 'digit', 'nonzero', 9)
        c.branch(L + 'done', 'zero', 12)
        c.immediate(10, 10, 1, True); c.mov(15, 45)
        c.emit(0x39000000 | (10 << 5) | 15); c.immediate(11, 11, 1)
        c.mark(L + 'done')
        c.str_(10, ptr); c.str_(11, length)

    def write(self, fd):
        """write(fd, x1, x2) until done; EINTR retried; an error exits 1."""
        c = self.c
        L = self.label('wr')
        c.mark(L + 'again')
        c.branch(L + 'done', 'zero', 2)
        c.mov(0, fd); c.mov(8, 64); c.svc()
        c.mov(9, (1 << 64) - 4)
        c.cmp(0, 9); c.branch(L + 'again', 'cond', EQ)
        c.cmp_i(0, 0); c.branch('io-error', 'cond', LE)
        c.rrr(ADD, 1, 1, 0); c.rrr(SUB, 2, 2, 0)
        c.branch(L + 'again')
        c.mark(L + 'done')

    def exits(self):
        c = self.c
        for label, text, code in (('fail', b'axiom: failure (an AXIOM failure was raised)\n', FAIL_EXIT),
                                  ('beyond', b'axiom: the exact result is beyond this native realization '
                                             b'(int64, native stack); run it with the interpreter\n', BEYOND_EXIT),
                                  ('io-error', b'', FAIL_EXIT)):
            c.mark(label)
            if text:
                c.address(1, text); c.mov(2, len(text))
                self.write(2)
            c.mov(0, code); c.mov(8, 93); c.svc()

    # ---- functions
    def parallel(self, fn, moves, base=None):
        """Simultaneous moves [(dst, src)]: dst ('r', reg), ('m', off) or ('o', off) (outgoing stack
        argument); src ('r', reg) or ('m', off). Sources are all read before any is overwritten."""
        c = self.c
        base = fn.base if base is None else base
        moves = [(d, s) for d, s in moves if d != s]
        for d, s in [m for m in moves if m[0][0] in ('m', 'o')]:
            r = s[1] if s[0] == 'r' else 17
            if s[0] == 'm':
                c.ldr(17, s[1], base=base)
            elif s[0] == 'k':
                c.mov(17, s[1])
            elif s[0] == 'g':
                c.emit(0xF8400000 | ((s[1] & 0x1FF) << 12) | (FLOOR << 5) | 17)
            c.str_(r, d[1], base=base if d[0] == 'm' else 31)
        pend = [m for m in moves if m[0][0] == 'r']
        while pend:
            srcs = {s[1] for d, s in pend if s[0] == 'r'}
            ready = [m for m in pend if m[0][1] not in srcs or (m[1] == m[0])]
            if ready:
                d, s = ready[0]
                pend.remove(ready[0])
                if s[0] == 'r':
                    c.mov_r(d[1], s[1])
                elif s[0] == 'k':
                    c.mov(d[1], s[1])
                elif s[0] == 'g':
                    c.emit(0xF8400000 | ((s[1] & 0x1FF) << 12) | (FLOOR << 5) | d[1])
                else:
                    c.ldr(d[1], s[1], base=base)
                continue
            d, s = pend[0]                                 # a cycle: one value through x17
            c.mov_r(17, s[1])
            pend = [(dd, ('r', 17) if ss == s else ss) for dd, ss in pend]

    def save_pairs(self, fn, store):
        """The callee-saved registers this function uses, two per instruction (stp/ldp)."""
        c = self.c
        regs = fn.saved
        for i in range(0, len(regs), 2):
            off = fn.save_at + 8 * i
            if i + 1 < len(regs) and off <= 504:
                c.emit((0xA9000000 if store else 0xA9400000) | ((off // 8) << 15) | (regs[i + 1] << 10)
                       | (31 << 5) | regs[i])
            else:
                for j in range(i, min(i + 2, len(regs))):
                    (c.str_ if store else c.ldr)(regs[j], fn.save_at + 8 * j)

    def where(self, fn, s):
        return fn.home[s]

    def wrapper(self, fn):
        """The entry of a function with recursion invariants: their global words take the arguments
        (the values there before are kept and put back), then the body runs with the other ones."""
        c = self.c
        inv = [(fn.all_params.index(s), fn.home[s][1]) for s in fn.inv_slots]
        body = [i for i, s in enumerate(fn.all_params) if s not in fn.inv_slots]
        out = 8 * max(0, len(body) - 8)
        fw = (out + 8 + 8 * len(inv) + 15) // 16 * 16
        c.mark(f'f{fn.f.index}')
        c.sp_sub(fw)
        c.emit(0xEB20601F | (FLOOR << 16) | (31 << 5))
        c.branch('beyond', 'cond', LO)
        c.str_(30, out)
        for j, (i, off) in enumerate(inv):
            c.emit(0xF8400000 | ((off & 0x1FF) << 12) | (FLOOR << 5) | 9)       # ldur x9, [x28, #off]
            c.str_(9, out + 8 + 8 * j)
            if i < 8:
                reg = i
            else:
                c.ldr(9, fw + 8 * (i - 8))
                reg = 9
            c.emit(0xF8000000 | ((off & 0x1FF) << 12) | (FLOOR << 5) | reg)     # stur reg, [x28, #off]
        self.parallel(fn, [(('r', j) if j < 8 else ('o', 8 * (j - 8)), ('r', i) if i < 8 else ('m', fw + 8 * (i - 8)))
                           for j, i in enumerate(body)], base=31)
        c.bl(f'f{fn.f.index}-self')
        for j, (i, off) in enumerate(inv):
            c.ldr(9, out + 8 + 8 * j)
            c.emit(0xF8000000 | ((off & 0x1FF) << 12) | (FLOOR << 5) | 9)
        c.ldr(30, out)
        c.sp_add(fw)
        c.emit(0xD65F03C0)

    def function(self, fn):
        f, c = fn.f, self.c
        if fn.inv:
            self.wrapper(fn)
            c.mark(f'f{f.index}-self')
        else:
            c.mark(f'f{f.index}')
        c.sp_sub(fn.frame)
        c.emit(0xEB20601F | (FLOOR << 16) | (31 << 5))   # cmp sp, x28 (extended register: 31 is sp)
        c.branch('beyond', 'cond', LO)
        c.str_(30, fn.lr)
        self.save_pairs(fn, store=True)
        if fn.loopstack:
            c.emit(0x910003FD)                            # mov x29, sp: the frame, while levels are pushed below
        self.parallel(fn, [(self.where(fn, s), ('r', i) if i < 8 else ('m', fn.frame + 8 * (i - 8)))
                           for i, s in enumerate(fn.params)])
        if fn.release:
            c.emit(0xF8400000 | ((TOP & 0x1FF) << 12) | (FLOOR << 5) | 9)   # ldur x9, [x28, #TOP]
            c.str_(9, fn.mark_at)
        for r, s in fn.flag.items():
            self.commit(fn, s, 31)
        code = fn.code
        targets = {self.resolve(fn, i.a[-1]) for i in code if i.name in L.JUMPS}
        if fn.low.resume:
            targets.add(self.resolve(fn, fn.low.resume[0]))
        fn.targets, fn.skip = targets, set()
        for k, ins in enumerate(code):
            if k in targets:
                c.mark(self.jump(fn, k))
            n, a = ins.name, ins.a
            carry = n == 'MOVE' and a[0] in fn.flag and a[1] in fn.flag
            if not carry:
                for r in dict.fromkeys(L.reads(ins)):
                    if r in fn.flag:
                        c.branch('fail', 'zero', self.src(fn, fn.flag[r], 9))
            if k - 1 in fn.branch_fused or k in fn.skip:
                continue                                  # emitted with the instruction before it
            self.instruction(fn, k, ins)
            for w in L.defs(ins):
                if w in fn.flag:
                    if carry:
                        self.commit(fn, fn.flag[w], self.src(fn, fn.flag[a[1]], 9))
                    else:
                        c.mov(9, 1); self.commit(fn, fn.flag[w], 9)
        if fn.low.resume:
            self.resume_entry(fn)

    def resume_entry(self, fn):
        """The second entry: the same frame, the values live at the loop's start from the caller."""
        c = self.c
        c.mark(f'f{fn.f.index}-resume')
        c.sp_sub(fn.frame)
        c.emit(0xEB20601F | (FLOOR << 16) | (31 << 5))
        c.branch('beyond', 'cond', LO)
        c.str_(30, fn.lr)
        self.save_pairs(fn, store=True)
        live = [s for s, _ in fn.resume_pairs(fn.low.resume[1])]
        self.parallel(fn, [(self.where(fn, s), ('r', i) if i < 8 else ('m', fn.frame + 8 * (i - 8)))
                           for i, s in enumerate(live)])
        if fn.release:
            c.emit(0xF8400000 | ((TOP & 0x1FF) << 12) | (FLOOR << 5) | 9)
            c.str_(9, fn.mark_at)
        c.branch(self.jump(fn, fn.low.resume[0]))

    @staticmethod
    def resolve(fn, k):
        """Where a jump to k really goes: through jumps, and through moves and literals that make no
        code (a move between values in the same homes, a literal made where it is read)."""
        code, S = fn.code, fn.slots
        for _ in range(16):
            if k >= len(code):
                break
            i = code[k]
            if i.name == 'JMP' and i.a[0] != k:
                k = i.a[0]
                continue
            if any(r in fn.flag for r in L.reads(i) + L.defs(i)):
                break
            if i.name == 'MOVE' and len(S[i.a[0]]) == len(S[i.a[1]]) and all(
                    fn.home[x] == fn.home[y] for x, y in zip(S[i.a[0]], S[i.a[1]])):
                k += 1
                continue
            if i.name == 'LINT' and F.INT64_MIN <= i.a[1] <= F.INT64_MAX and fn.home[S[i.a[0]][0]][0] == 'k':
                k += 1
                continue
            break
        return k

    def over(self, fn, k, t):
        """The jump at k + 1 that the conditional jump at k skips (its target is k + 2), as a label:
        then one inverted conditional jump to that label does both (no taken branch on the way on)."""
        code = fn.code
        if self.resolve(fn, t) != k + 2 or k + 1 >= len(code) or k + 1 in fn.targets:
            return None
        i = code[k + 1]
        if i.name == 'FAIL':
            return 'fail'
        if i.name == 'JMP':
            return self.jump(fn, i.a[0])
        return None

    def jump(self, fn, k):
        return f'f{fn.f.index}-{self.resolve(fn, k)}'

    def instruction(self, fn, k, ins):
        c, f, S, K = self.c, fn.f, fn.slots, fn.K
        n, a, safe = ins.name, ins.a, ins.safe
        if k in fn.branch_fused:
            j = fn.code[k + 1]
            cond = {'LT': LT, 'LE': LE, 'EQ': EQ, 'NE': NE}[n]
            xc, yc = fn.const.get(a[1]), fn.const.get(a[2])
            if n in ('EQ', 'NE') and 0 in (xc, yc) and xc != yc:     # against zero: cbz / cbnz
                x = self.src(fn, S[a[2] if xc == 0 else a[1]][0], 9)
                zero = (n == 'EQ') == (j.name == 'JT')               # the jump is taken when x == 0
                over = self.over(fn, k + 1, j.a[1])
                if over:
                    fn.skip.add(k + 2)
                    c.branch(over, 'nonzero' if zero else 'zero', x)
                else:
                    c.branch(self.jump(fn, j.a[1]), 'zero' if zero else 'nonzero', x)
                return
            if yc is not None and 0 <= yc < 4096:
                c.cmp_i(self.src(fn, S[a[1]][0], 9), yc)
            elif xc is not None and 0 <= xc < 4096:          # c < y is y > c: swap the condition
                c.cmp_i(self.src(fn, S[a[2]][0], 10), xc)
                cond = {LT: GT, LE: GE, EQ: EQ, NE: NE}[cond]
            else:
                c.cmp(self.src(fn, S[a[1]][0], 9), self.src(fn, S[a[2]][0], 10))
            cond = cond if j.name == 'JT' else cond ^ 1
            over = self.over(fn, k + 1, j.a[1])
            if over:                                      # a branch over a jump: the jump, conditional
                fn.skip.add(k + 2)
                c.branch(over, 'cond', cond ^ 1)
            else:
                c.branch(self.jump(fn, j.a[1]), 'cond', cond)
            return
        if n == 'LINT' and not F.INT64_MIN <= a[1] <= F.INT64_MAX:
            c.branch('beyond')            # reached only if this literal is used: the interpreter's job
        elif n == 'LINT' and fn.home[S[a[0]][0]][0] == 'k':
            pass                          # made where it is read
        elif n == 'LINT':
            d = self.dst(fn, S[a[0]][0], 9)
            c.mov(d, a[1]); self.commit(fn, S[a[0]][0], d)
        elif n == 'LBOOL':
            d = self.dst(fn, S[a[0]][0], 9)
            c.mov(d, 1 if a[1] else 0); self.commit(fn, S[a[0]][0], d)
        elif n == 'MOVE':
            need(len(S[a[0]]) == len(S[a[1]]), f'{fn.name}: move between kinds')
            self.copy(fn, S[a[0]], S[a[1]])
        elif n in F.ARITH:
            self.arith(fn, n, a, safe, ins.mask)
        elif n == 'BIC':                        # a[1] and not a[2]
            m, x = self.src(fn, S[a[1]][0], 9), self.src(fn, S[a[2]][0], 10)
            d = self.dst(fn, S[a[0]][0], 11)
            c.emit(0x8A200000 | (x << 16) | (m << 5) | d)
            self.commit(fn, S[a[0]][0], d)
        elif n in ('NEG', 'NOT', 'EVEN', 'ASN', 'ASU8', 'ASI', 'BITLEN', 'ISQRT'):
            self.unary(fn, n, a, safe)
        elif n in ('LT', 'LE', 'NE') or (n == 'EQ' and len(S[a[1]]) == 1 and plain(K[a[1]]) and K[a[1]] == K[a[2]]):
            cond = {'LT': LT, 'LE': LE, 'EQ': EQ, 'NE': NE}[n]
            xc, yc = fn.const.get(a[1]), fn.const.get(a[2])
            d = self.dst(fn, S[a[0]][0], 11)
            if yc is not None and 0 <= yc < 4096:
                c.cmp_i(self.src(fn, S[a[1]][0], 9), yc)
            elif xc is not None and 0 <= xc < 4096:
                c.cmp_i(self.src(fn, S[a[2]][0], 10), xc)
                cond = {LT: GT, LE: GE, EQ: EQ, NE: NE}[cond]
            else:
                c.cmp(self.src(fn, S[a[1]][0], 9), self.src(fn, S[a[2]][0], 10))
            c.cset(d, cond)
            self.commit(fn, S[a[0]][0], d)
        elif n == 'EQ':
            need(K[a[1]] == K[a[2]] and plain(K[a[1]]), f'{fn.name}: equality of {F.show(K[a[1]])}')
            d = self.dst(fn, S[a[0]][0], 11)
            for i, (s, t) in enumerate(zip(S[a[1]], S[a[2]])):
                x, y = self.src(fn, s, 9), self.src(fn, t, 10)
                c.cmp(x, y)
                if i == 0:
                    c.cset(d, EQ)
                else:
                    c.cset(12, EQ); c.rrr(AND, d, d, 12)
            self.commit(fn, S[a[0]][0], d)
        elif n == 'JMP':
            if self.resolve(fn, a[0]) != k + 1:
                c.branch(self.jump(fn, a[0]))
        elif n in ('JF', 'JT'):
            x = self.src(fn, S[a[0]][0], 9)
            over = self.over(fn, k, a[1])
            if over:
                fn.skip.add(k + 1)
                c.branch(over, 'nonzero' if n == 'JF' else 'zero', x)
            else:
                c.branch(self.jump(fn, a[1]), 'zero' if n == 'JF' else 'nonzero', x)
        elif n == 'REC':
            src = {self.consts[ci]: r for ci, r in a[1]}
            self.copy(fn, S[a[0]], [s for name, _ in K[a[0]][1] for s in S[src[name]]])
        elif n == 'GET':
            off, fk = field(K[a[1]], self.consts[a[2]])
            self.copy(fn, S[a[0]], S[a[1]][off:off + nslots(fk)])
        elif n == 'CLOS':
            self.copy(fn, S[a[0]], [s for r in a[2] for s in S[r]])
        elif n == 'MARK':
            d = self.dst(fn, S[a[0]][0], 9)
            c.emit(0xF8400000 | ((TOP & 0x1FF) << 12) | (FLOOR << 5) | d)      # ldur d, [x28, #TOP]
            self.commit(fn, S[a[0]][0], d)
        elif n == 'RELEASE':
            x = self.src(fn, S[a[0]][0], 9)
            c.emit(0xF8000000 | ((TOP & 0x1FF) << 12) | (FLOOR << 5) | x)      # stur x, [x28, #TOP]
        elif n == 'COMPACT':                    # lowering.table_compact: keep only the carried table above the mark
            L_ = self.label('compact')
            c.mov_r(16, self.src(fn, S[a[0]][0], 16))
            c.mov_r(12, self.src(fn, S[a[1]][0], 12))
            c.cmp(12, 16); c.branch(L_ + 'below', 'cond', LO)                # made before the loop
            c.immediate(17, 16, 16)
            c.cmp(12, 17); c.branch(L_ + 'keep', 'cond', EQ)                 # already at the mark
            c.ldur(13, -16, 12); c.ldur(14, -8, 12)                            # n, capacity
            c.immediate(10, 14, 2)
            self.alloc(10, loaded=True)
            c.immediate(16, 16, 16)
            c.stur(13, -16, 16); c.stur(14, -8, 16)
            c.mov_r(15, 16); c.mov_r(10, 13)
            self.copy_loop(15, 12, 10)                                         # forward: the copy is never above its source
            self.commit(fn, S[a[1]][0], 16)
            c.branch(L_ + 'done')
            c.mark(L_ + 'keep')
            c.ldur(14, -8, 12)
            c.emit(ADD | (14 << 16) | (3 << 10) | (12 << 5) | 17)             # x17 = its cells' end
            c.stur(17, TOP, FLOOR)
            c.branch(L_ + 'done')
            c.mark(L_ + 'below')
            c.stur(16, TOP, FLOOR)
            c.mark(L_ + 'done')
        elif n == 'SLOTS':                      # an inlined closure's captures as parameters
            self.copy(fn, S[a[0]], S[a[1]][a[2]:a[2] + len(S[a[0]])])
        elif n == 'IDXC':                       # an index read only for its check (lowering.prove_bounds)
            i = self.src(fn, S[a[1]][0], 10)
            if K[a[0]] in (F.TAB, F.SEQK):
                c.ldur(13, -16, self.src(fn, S[a[0]][0], 12)); m = 13
            else:
                m = self.src(fn, S[a[0]][1 if K[a[0]] == F.STK else 2], 13)
            c.cmp(i, m); c.branch('fail', 'cond', HS)                          # !Oob
        elif n in ('SEQ', 'CAT', 'LEN', 'IDX', 'IDXU', 'RANGE', 'PUSH', 'SETX'):
            self.sequence(fn, k, n, a)
        elif n == 'CALLF':
            target = a[1]
            mine = target == fn.f.index and fn.inv
            args = [s for r in (fn.call_regs(ins) if mine else a[2]) for s in S[r]]
            g = self.funcs[target]
            need(len(args) == len(g.params if mine else g.all_params), f'{fn.name}: call of {g.name} with {len(args)} values')
            self.parallel(fn, [(('r', i) if i < 8 else ('o', 8 * (i - 8)), self.where(fn, s))
                               for i, s in enumerate(args)])
            c.bl(f'f{target}-self' if mine else f'f{target}')
            self.parallel(fn, [(self.where(fn, s), ('r', i)) for i, s in enumerate(x for r in a[0] for x in S[r])])
        elif n == 'JEMPTY':                     # no level pushed: the real return
            c.emit(0xEB20601F | (29 << 16) | (31 << 5))   # cmp sp, x29
            c.branch(self.jump(fn, a[0]), 'cond', EQ)
        elif n in ('FPUSH', 'FPOP'):
            self.levels(fn, n == 'FPUSH', [x for r in a[0] for x in S[r] if fn.home[x][0] in ('r', 'm')])
        elif n == 'CALLR':                      # the callee entered where its loop starts (lowering.self_inline)
            args = [x for _, x in fn.resume_pairs(a[2])]
            self.parallel(fn, [(('r', i) if i < 8 else ('o', 8 * (i - 8)), self.where(fn, s))
                               for i, s in enumerate(args)])
            c.bl(f'f{a[1]}-resume')
            self.parallel(fn, [(self.where(fn, s), ('r', i)) for i, s in enumerate(x for r in a[0] for x in S[r])])
        elif n == 'RET':
            self.parallel(fn, [(('r', i), self.where(fn, s)) for i, s in enumerate(x for r in a[0] for x in S[r])])
            if fn.release:
                c.ldr(9, fn.mark_at)
                c.emit(0xF8000000 | ((TOP & 0x1FF) << 12) | (FLOOR << 5) | 9)   # stur x9, [x28, #TOP]
            self.save_pairs(fn, store=False)
            c.ldr(30, fn.lr)
            c.sp_add(fn.frame)
            c.emit(0xD65F03C0)
        elif n == 'FAIL':
            c.branch('fail')
        else:
            raise CompileError(f'{fn.name}: unsupported instruction {n}')

    def levels(self, fn, push, slots):
        """The values a level keeps, pushed (two per stp, sp moving down) or popped in reverse."""
        c = self.c
        pairs = [slots[i:i + 2] for i in range(0, len(slots), 2)]
        if push:
            for pr in pairs:
                regs = [self.src(fn, x, 9 + j) for j, x in enumerate(pr)]
                if len(regs) == 2:
                    c.emit(0xA9800000 | ((-2 & 0x7F) << 15) | (regs[1] << 10) | (31 << 5) | regs[0])  # stp a, b, [sp, #-16]!
                else:
                    c.emit(0xF8000C00 | ((-16 & 0x1FF) << 12) | (31 << 5) | regs[0])            # str a, [sp, #-16]!
            c.emit(0xEB20601F | (FLOOR << 16) | (31 << 5))                                      # cmp sp, x28
            c.branch('beyond', 'cond', LO)
        else:
            for pr in reversed(pairs):
                regs = [self.dst(fn, x, 9 + j) for j, x in enumerate(pr)]
                if len(regs) == 2:
                    c.emit(0xA8C00000 | (2 << 15) | (regs[1] << 10) | (31 << 5) | regs[0])        # ldp a, b, [sp], #16
                else:
                    c.emit(0xF8400400 | (16 << 12) | (31 << 5) | regs[0])                         # ldr a, [sp], #16
                for x, r in zip(pr, regs):
                    if fn.home[x][0] == 'm':
                        self.commit(fn, x, r)

    def alloc(self, words_reg, words=None, loaded=False):
        """x16 = the arena's top, claimed for x[words_reg] words, or `words` words when that literal is
        given (exit 3 when the arena is full). loaded: x16 holds the top already."""
        c = self.c
        if not loaded:
            c.emit(0xF8400000 | ((TOP & 0x1FF) << 12) | (FLOOR << 5) | 16)    # ldur x16, [x28, #TOP]
        if words is not None and 8 * words < 4096:
            c.immediate(17, 16, 8 * words)                                 # add x17, x16, #8 * words
        else:
            if words is not None:
                c.mov(words_reg, words)
            c.emit(ADD | (words_reg << 16) | (3 << 10) | (16 << 5) | 17)  # add x17, x16, xw, lsl #3
        c.emit(0xD1400000 | ((GUARD >> 12) << 10) | (FLOOR << 5) | 15)   # sub x15, x28, #GUARD
        c.cmp(17, 15)
        c.branch('beyond', 'cond', HI)
        c.emit(0xF8000000 | ((TOP & 0x1FF) << 12) | (FLOOR << 5) | 17)   # stur x17, [x28, #TOP]

    def copy_loop(self, dst, src, cnt):
        """cnt words from [src] to [dst]; all three advance (cnt to 0); x9 carries each word. Only
        scratch registers: a value in x0..x8 stays where it is."""
        c = self.c
        L = self.label('cp')
        c.branch(L + 'done', 'zero', cnt)
        c.mark(L + 'loop')
        c.emit(0xF8408400 | (src << 5) | 9)                                # ldr x9, [src], #8
        c.emit(0xF8008400 | (dst << 5) | 9)                                # str x9, [dst], #8
        c.emit(0xF1000400 | (cnt << 5) | cnt)                              # subs cnt, cnt, #1
        c.branch(L + 'loop', 'cond', NE)
        c.mark(L + 'done')

    def table(self, fn, k, n, a):
        """General int64 table: a pointer to its cells, with its length and capacity in the two words
        before them ([p-16], [p-8]), so an index is one load. No borrowed writes. The shared alias
        proof (lowering.from_bytecode) travels on PUSH / SETX as safe: such a write changes the table in
        place; otherwise it copies. A full table doubles. Arena bounds checked."""
        c, S, K = self.c, fn.slots, fn.K
        need(K[a[0]] == F.TAB, 'table result required')
        if n == 'SEQ':
            count = len(a[1])
            cap = max(4, count)
            c.mov(12, cap + 2); self.alloc(12)
            c.immediate(16, 16, 16)
            c.mov(9, count); c.stur(9, -16, 16)
            c.mov(9, cap); c.stur(9, -8, 16)
            for i, r in enumerate(a[1]):
                c.str_(self.src(fn, S[r][0], 9), 8 * i, base=16)
            self.commit(fn, S[a[0]][0], 16)
            return
        need(K[a[1]] == F.TAB, 'cannot modify borrowed sequence')
        if n == 'SETX' and fn.code[k].safe:
            # in place (the alias proof): the store alone, after the bounds check unless proven
            p = self.src(fn, S[a[1]][0], 12)
            i = self.src(fn, S[a[2]][0], 11)
            if not fn.code[k].mask:
                c.ldur(13, -16, p)
                c.cmp(i, 13); c.branch('fail', 'cond', HS)                     # !Oob
            v = self.src(fn, S[a[3]][0], 9)
            c.emit(0xF8207800 | (i << 16) | (p << 5) | v)                      # str v, [p, i, lsl #3]
            self.commit(fn, S[a[0]][0], p)
            return
        c.mov_r(12, self.src(fn, S[a[1]][0], 12))
        c.ldur(13, -16, 12); c.ldur(14, -8, 12)
        label = self.label('table')
        fast = n == 'PUSH' and fn.code[k].safe
        if fast:
            # in place with room (n < capacity <= what the arena holds): store, count, done
            c.cmp(13, 14); c.branch(label + 'grow', 'cond', HS)
            v = self.src(fn, S[a[2]][0], 9)
            c.emit(0xF8207800 | (13 << 16) | (12 << 5) | v)                   # str v, [p, n, lsl #3]
            c.immediate(13, 13, 1); c.stur(13, -16, 12)
            self.commit(fn, S[a[0]][0], 12)
            c.branch(label + 'done')
            c.mark(label + 'grow')
        if n == 'SETX':
            c.mov_r(11, self.src(fn, S[a[2]][0], 11))
            if not fn.code[k].mask:                       # mask: lowering.prove_bounds proved it in bounds
                c.cmp(11, 13); c.branch('fail', 'cond', HS)
        else:
            c.mov(10, MAX_RANGE); c.cmp(13, 10); c.branch('beyond', 'cond', HS)
        if fn.code[k].safe and n == 'SETX':
            c.branch(label + 'reuse')
        # Copy into a fresh allocation. A full table doubles; an aliased table
        # keeps its capacity. All allocated tables fit in the bounded arena.
        if n == 'PUSH':
            c.cmp(13, 14); c.branch(label + 'cap', 'cond', LO)
            c.rrr(ADD, 14, 14, 14)
            c.mark(label + 'cap')
        c.immediate(10, 14, 2)
        self.alloc(10)
        c.immediate(16, 16, 16)
        c.stur(13, -16, 16); c.stur(14, -8, 16)
        c.mov_r(15, 16)
        c.mov_r(10, 13)
        self.copy_loop(15, 12, 10)
        c.mov_r(12, 16)
        c.mark(label + 'reuse')
        if n == 'PUSH':
            c.mov_r(11, 13)
            c.immediate(13, 13, 1); c.stur(13, -16, 12)
        value = self.src(fn, S[a[2 if n == 'PUSH' else 3]][0], 9)
        c.emit(0xF8207800 | (11 << 16) | (12 << 5) | value)          # str v, [p, i, lsl #3]
        self.commit(fn, S[a[0]][0], 12)
        if fast:
            c.mark(label + 'done')

    def sequence(self, fn, k, n, a):
        c, S, K = self.c, fn.slots, fn.K
        if n in ('PUSH', 'SETX') or (n == 'SEQ' and K[a[0]] == F.TAB):
            self.table(fn, k, n, a)
            return
        if n == 'SEQ':
            if K[a[0]] == F.RNG:                       # [] where ranges flow: the empty range
                for s, v in zip(S[a[0]], (0, 1, 0)):
                    c.mov(9, v); self.commit(fn, s, 9)
                return
            need(K[a[0]] == F.STK, f'{fn.name}: sequence of kind {F.show(K[a[0]])}')
            if k in fn.fused:
                return                                 # made by the CAT that follows
            c.mov(12, len(a[1]))
            self.alloc(12)
            for i, r in enumerate(a[1]):
                c.str_(self.src(fn, S[r][0], 9), 8 * i, base=16)
            self.commit(fn, S[a[0]][0], 16)
            self.commit(fn, S[a[0]][1], 12)
        elif n == 'CAT':
            need(K[a[0]] == K[a[1]] == F.STK, f'{fn.name}: ++ of {F.show(K[a[1]])}')
            x = S[a[1]]
            items = fn.code[k - 1].a[1] if k - 1 in fn.fused else None
            L = self.label('cat')
            c.mov_r(12, self.src(fn, x[0], 12))
            c.mov_r(13, self.src(fn, x[1], 13))
            if items is None:
                y = S[a[2]]
                c.mov_r(14, self.src(fn, y[0], 14))
                c.mov_r(11, self.src(fn, y[1], 11))
                c.rrr(ADD, 10, 13, 11)                                     # the new length
            else:
                c.immediate(10, 13, len(items))
            # No check of the new length against the largest sequence: every list lives in the
            # arena, so each part has at most ARENA_BYTES / 8 cells and both together fit.
            prev = fn.code[k - 1] if k else None
            unfused_seq = items is None and prev is not None and prev.name == 'SEQ' and prev.a[0] == a[2]
            if fn.code[k].safe and not unfused_seq:
                # lowering proved xs ends at the arena's top (arena_marks; [v...] made by this CAT)
                self.alloc(11, None if items is None else len(items))
            else:
                # xs ends at the arena's top: ys goes right after it, xs's own cells stay as they are
                c.emit(0xF8400000 | ((TOP & 0x1FF) << 12) | (FLOOR << 5) | 16)
                c.emit(ADD | (13 << 16) | (3 << 10) | (12 << 5) | 17)      # x17 = xs end
                c.cmp(17, 16)
                c.branch(L + 'copy', 'cond', NE)
                self.alloc(11, None if items is None else len(items), loaded=True)
                c.branch(L + 'tail')
                c.mark(L + 'copy')                                         # otherwise a fresh copy of xs
                self.alloc(10)
                c.mov_r(15, 16)
                self.copy_loop(15, 12, 13)
                c.mov_r(12, 16)
                c.mov_r(16, 15)                                            # just after the copy of xs
                c.mark(L + 'tail')                                         # x16 = where ys goes
            if items is None:
                c.mov_r(15, 16)
                self.copy_loop(15, 14, 11)
            else:
                for i, r in enumerate(items):
                    c.str_(self.src(fn, S[r][0], 9), 8 * i, base=16)
            self.commit(fn, S[a[0]][0], 12)
            self.commit(fn, S[a[0]][1], 10)
        elif n == 'LEN':
            if K[a[1]] in (F.TAB, F.SEQK):
                d = self.dst(fn, S[a[0]][0], 9)
                c.ldur(d, -16, self.src(fn, S[a[1]][0], 10))
                self.commit(fn, S[a[0]][0], d)
                return
            need(K[a[1]] in (F.STK, F.RNG), f'{fn.name}: length of {F.show(K[a[1]])}')
            self.copy(fn, S[a[0]], [S[a[1]][1 if K[a[1]] == F.STK else 2]])
        elif n in ('IDX', 'IDXU'):              # IDXU: lowering.prove_bounds proved 0 <= i < len
            check = n == 'IDX'
            if K[a[1]] in (F.TAB, F.SEQK):
                p = self.src(fn, S[a[1]][0], 12)
                i = self.src(fn, S[a[2]][0], 10)
                d = self.dst(fn, S[a[0]][0], 9)
                if check:
                    c.ldur(13, -16, p)
                    c.cmp(i, 13); c.branch('fail', 'cond', HS)
                c.emit(0xF8607800 | (i << 16) | (p << 5) | d)          # ldr d, [p, i, lsl #3]
                self.commit(fn, S[a[0]][0], d)
                return
            need(K[a[1]] in (F.STK, F.RNG), f'{fn.name}: index into {F.show(K[a[1]])}')
            i = self.src(fn, S[a[2]][0], 10)
            d = self.dst(fn, S[a[0]][0], 11)
            if K[a[1]] == F.STK:
                p = self.src(fn, S[a[1]][0], 12)
                if check:
                    m = self.src(fn, S[a[1]][1], 13)
                    c.cmp(i, m); c.branch('fail', 'cond', HS)              # !Oob
                c.emit(0xF8607800 | (i << 16) | (p << 5) | d)              # ldr d, [p, i, lsl #3]
            else:
                first, step = (self.src(fn, s, r) for s, r in zip(S[a[1]][:2], (12, 13)))
                if check:
                    count = self.src(fn, S[a[1]][2], 14)
                    c.cmp(i, count); c.branch('fail', 'cond', HS)
                c.emit(0x9B000000 | (step << 16) | (first << 10) | (i << 5) | d)   # madd d, i, step, first
            self.commit(fn, S[a[0]][0], d)
        elif n == 'RANGE':
            lo, hi, st = (self.src(fn, S[r][0], q) for r, q in zip(a[1:4], (9, 10, 11)))
            L = self.label('range')
            c.cmp_i(st, 0); c.branch('fail', 'cond', LE)                   # !Range
            c.mov(12, 0)
            c.cmp(lo, hi); c.branch(L + 'done', 'cond', GT)
            c.rrr(SUB, 12, hi, lo)
            c.rrr(0x9AC00800, 12, 12, st)                                  # udiv
            c.immediate(12, 12, 1)
            c.mov(13, MAX_RANGE); c.cmp(12, 13); c.branch('beyond', 'cond', HI)
            c.mark(L + 'done')
            d = S[a[0]]
            c.mov_r(13, lo); c.mov_r(14, st)
            self.commit(fn, d[0], 13); self.commit(fn, d[1], 14); self.commit(fn, d[2], 12)

    def immediate_form(self, fn, n, a, safe, mask):
        """An operation with a literal operand, as one instruction with that literal inside it."""
        c, S, K = self.c, fn.slots, fn.const
        xc, yc = K.get(a[1]), K.get(a[2])
        if n == 'ADD' and xc is not None and yc is None:
            a = [a[0], a[2], a[1]]
            xc, yc = yc, xc
        d_slot = S[a[0]][0]
        if n in ('ADD', 'SUB') and yc is not None and 0 <= yc < 4096:
            x = self.src(fn, S[a[1]][0], 9)
            d = self.dst(fn, d_slot, 11)
            base = (0x91000000 if n == 'ADD' else 0xD1000000) | (0 if safe else 1 << 29)   # add/sub(s) imm
            c.emit(base | (yc << 10) | (x << 5) | d)
            if not safe:
                c.branch('beyond', 'cond', VS)
        elif n == 'SUB' and xc == -1:                     # -1 - y: the complement of y, never overflows
            y = self.src(fn, S[a[2]][0], 10)
            d = self.dst(fn, d_slot, 11)
            c.emit(0xAA2003E0 | (y << 16) | d)             # mvn d, y
        elif n == 'SUB' and xc == 0:
            y = self.src(fn, S[a[2]][0], 10)
            d = self.dst(fn, d_slot, 11)
            c.rrr(SUB if safe else SUBS, d, 31, y)
            if not safe:
                c.branch('beyond', 'cond', VS)
        elif n == 'SHL' and safe and yc is not None and yc >= 0 and (mask or yc < 64):
            x = self.src(fn, S[a[1]][0], 9)
            d = self.dst(fn, d_slot, 11)
            if yc >= 64:
                c.mov(d, 0)
            else:
                c.emit(0xD3400000 | (((64 - yc) % 64) << 16) | ((63 - yc) << 10) | (x << 5) | d)   # lsl
        elif n == 'SHR' and safe and yc is not None and yc >= 0:
            x = self.src(fn, S[a[1]][0], 9)
            d = self.dst(fn, d_slot, 11)
            c.emit(0x9340FC00 | (min(yc, 63) << 16) | (x << 5) | d)                           # asr
        else:
            return False
        self.commit(fn, d_slot, d)
        return True

    def unary(self, fn, n, a, safe):
        c, S = self.c, fn.slots
        x = self.src(fn, S[a[1]][0], 9)
        d = self.dst(fn, S[a[0]][0], 11)
        if n == 'NEG':
            if safe:
                c.rrr(SUB, d, 31, x)
            else:
                c.rrr(SUBS, d, 31, x); c.branch('beyond', 'cond', VS)
        elif n == 'NOT':
            c.emit(0xD2400000 | (x << 5) | d)          # eor d, x, #1
        elif n == 'EVEN':
            c.emit(0x92400000 | (x << 5) | d)          # and d, x, #1
            c.emit(0xD2400000 | (d << 5) | d)          # eor d, d, #1
        elif n in ('ASN', 'ASU8'):
            if not safe:
                c.cmp_i(x, 0); c.branch('fail', 'cond', LT)
                if n == 'ASU8':
                    c.cmp_i(x, 255); c.branch('fail', 'cond', GT)
            c.mov_r(d, x)
        elif n == 'ASI':
            c.mov_r(d, x)
        elif n == 'ISQRT':
            # The FP square root gives a guess within 1 (the double is rounded twice); the two loops
            # make it exact whatever the guess, comparing squares as unsigned 128-bit products.
            L = self.label('isqrt')
            c.cmp_i(x, 0); c.branch('beyond', 'cond', LT)
            c.emit(0x9E620000 | (x << 5))              # scvtf d0, x
            c.emit(0x1E61C000)                         # fsqrt d0, d0
            c.emit(0x9E790000 | 12)                    # fcvtzu x12, d0
            c.mark(L + 'down')                         # while x12^2 > x: x12 -= 1
            c.rrr(0x9BC07C00, 14, 12, 12)              # umulh x14, x12, x12
            c.rrr(MUL, 13, 12, 12)
            c.branch(L + 'dec', 'nonzero', 14)
            c.cmp(13, x); c.branch(L + 'up', 'cond', LS)
            c.mark(L + 'dec')
            c.immediate(12, 12, 1, subtract=True)
            c.branch(L + 'down')
            c.mark(L + 'up')                           # while (x12+1)^2 <= x: x12 += 1
            c.immediate(15, 12, 1)
            c.rrr(0x9BC07C00, 14, 15, 15)
            c.rrr(MUL, 13, 15, 15)
            c.branch(L + 'done', 'nonzero', 14)
            c.cmp(13, x); c.branch(L + 'done', 'cond', HI)
            c.mov_r(12, 15)
            c.branch(L + 'up')
            c.mark(L + 'done')
            c.mov_r(d, 12)
        elif n == 'BITLEN':
            c.cmp_i(x, 0); c.branch('fail', 'cond', LT)
            c.emit(0xDAC01000 | (x << 5) | 12)         # clz x12, x
            c.mov(13, 64)
            c.rrr(SUB, d, 13, 12)
        self.commit(fn, S[a[0]][0], d)

    def arith(self, fn, n, a, safe, mask):
        c, S, f = self.c, fn.slots, fn.f
        if self.immediate_form(fn, n, a, safe, mask):
            return
        x = self.src(fn, S[a[1]][0], 9)
        y = self.src(fn, S[a[2]][0], 10)
        d = self.dst(fn, S[a[0]][0], 11)
        L = self.label(n.lower())
        if n in ('ADD', 'SUB'):
            if safe:
                c.rrr(ADD if n == 'ADD' else SUB, d, x, y)
            else:
                c.rrr(ADDS if n == 'ADD' else SUBS, d, x, y); c.branch('beyond', 'cond', VS)
        elif n == 'MUL':
            if safe:
                c.rrr(MUL, d, x, y)
            else:
                c.rrr(SMULH, 12, x, y)
                c.rrr(MUL, 13, x, y)
                c.emit(0xEB00001F | (13 << 16) | (12 << 5) | (2 << 22) | (63 << 10))  # cmp x12, x13, asr #63
                c.branch('beyond', 'cond', NE)
                c.mov_r(d, 13)
        elif n in ('BAND', 'BOR', 'BXOR'):
            c.rrr({'BAND': AND, 'BOR': ORR, 'BXOR': EOR}[n], d, x, y)
        elif n in ('IDIV', 'MOD'):
            if not safe:
                c.branch('fail', 'zero', y)                          # !Div0
            if not safe and n == 'IDIV':                             # MIN // -1 = 2^63; MIN % -1 = 0 fits
                c.emit(0xB100041F | (y << 5))                        # cmn y, #1
                c.branch(L + 'ok', 'cond', NE)
                c.mov(16, 1 << 63); c.cmp(x, 16); c.branch('beyond', 'cond', EQ)
                c.mark(L + 'ok')
            c.rrr(SDIV, 12, x, y)
            msub(c, 13, 12, y, x)                                    # r = x - q*y
            if n == 'IDIV':
                if safe:                                             # y > 0: q - (r < 0)
                    c.cmp_i(13, 0); c.cset(14, LT); c.rrr(SUB, d, 12, 14)
                else:                                                # r < 0: q += y > 0 ? -1 : 1
                    c.cmp_i(y, 0)
                    c.mov(14, 1); c.mov(15, (1 << 64) - 1)
                    c.csel(14, 15, 14, GT)
                    c.cmp_i(13, 0)
                    c.csel(14, 14, 31, LT)
                    c.rrr(ADD, d, 12, 14)
            else:
                if safe:
                    c.rrr(ADD, 14, 13, y)
                else:                                                # |y| (2^63 as unsigned)
                    c.cmp_i(y, 0)
                    c.emit(0xDA800400 | (y << 16) | (GE << 12) | (y << 5) | 14)   # csneg x14, y, y, ge
                    c.rrr(ADD, 14, 13, 14)
                c.cmp_i(13, 0)
                c.csel(d, 14, 13, LT)
        elif n == 'SHL':
            if safe:
                if mask:                                             # low 64 bits; 0 for k >= 64
                    c.rrr(LSLV, 12, x, y)
                    c.cmp_i(y, 64)
                    c.csel(d, 31, 12, HS)
                else:
                    c.rrr(LSLV, d, x, y)
            else:
                c.cmp_i(y, 0); c.branch('fail', 'cond', LT)           # k not N
                c.mov(12, 0)
                c.branch(L + 'done', 'zero', x)
                c.cmp_i(y, 63); c.branch('beyond', 'cond', GE)
                c.rrr(LSLV, 12, x, y)
                c.rrr(ASRV, 13, 12, y)
                c.cmp(13, x); c.branch('beyond', 'cond', NE)
                c.mark(L + 'done')
                c.mov_r(d, 12)
        elif n == 'SHR':
            if not safe:
                c.cmp_i(y, 0); c.branch('fail', 'cond', LT)
            c.mov(12, 63)
            c.cmp(y, 12)
            c.csel(12, y, 12, LT)
            c.rrr(ASRV, d, x, 12)
        self.commit(fn, S[a[0]][0], d)


MAIN_FOLD = {
    'ADD': lambda x, y: x + y, 'SUB': lambda x, y: x - y, 'MUL': lambda x, y: x * y, 'NEG': lambda x: -x,
    'IDIV': lambda x, y: None if y == 0 else (x - x % abs(y)) // y,
    'MOD': lambda x, y: None if y == 0 else x % abs(y),
}


def plain(k):
    """Integers, Booleans and records of those: compared field by field."""
    if k in (F.I, F.B):
        return True
    return isinstance(k, tuple) and k[0] == 'rec' and all(plain(v) for _, v in k[1])


def has_closure(k):
    if isinstance(k, tuple) and k[0] == 'clo':
        return True
    if isinstance(k, tuple) and k[0] == 'rec':
        return any(has_closure(v) for _, v in k[1])
    return False


def elf(code, data):
    size = direct.TEXT + len(code) + len(data)
    ident = b'\x7fELF' + bytes((2, 1, 1, 0, 0)) + b'\0' * 7
    entry = direct.BASE + direct.TEXT
    header = struct.pack('<16sHHIQQQIHHHHHH', ident, 2, 183, 1, entry, 64, 0, 0, 64, 56, 2, 0, 0, 0)
    load = struct.pack('<IIQQQQQQ', 1, 5, 0, direct.BASE, direct.BASE, size, size, 0x1000)
    stack = struct.pack('<IIQQQQQQ', 0x6474E551, 6, 0, 0, 0, 0, 0, 16)
    return (header + load + stack).ljust(direct.TEXT, b'\0') + code + data


def compile_program(data):
    return Compiler(data).compile()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('program', type=Path)
    parser.add_argument('-o', '--output', required=True, type=Path)
    args = parser.parse_args()
    try:
        image = compile_program(args.program.read_bytes())
    except CompileError as error:
        print(f'bytecode-arm64: {error}', file=sys.stderr)
        return 2
    args.output.write_bytes(image)
    args.output.chmod(0o755)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
