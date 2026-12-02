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
MAX_FRAME = 4080
FAIL_EXIT, BEYOND_EXIT = 1, 3
SUPPORTED = (F.ARITH | {'LINT', 'LBOOL', 'MOVE', 'NEG', 'EQ', 'LT', 'LE', 'NOT', 'JMP', 'JF', 'JT',
                        'CALLF', 'CALL', 'CLOS', 'REC', 'GET', 'RET', 'FAIL', 'ASN', 'ASU8', 'ASI',
                        'EVEN', 'BITLEN', 'SEQ', 'CAT', 'LEN', 'IDX', 'RANGE'})


def scalar_kind(k):
    """Kinds this backend represents: integers, Booleans, ranges, sequences built here (STK: a pointer
    into the arena and a length), records and closures of those."""
    if k in (F.I, F.B, F.RNG, F.STK):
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
    """One native function: its slots, their homes (a saved register or a stack word) and its frame."""

    def __init__(self, f, consts, by_index, names):
        self.f, self.consts, self.by_index = f, consts, by_index
        self.name = names[f.index] if f.index < len(names) else f'fn{f.index}'
        need(f.ok, f'{self.name}: not native ({f.why})')
        for k, (at, e, a) in enumerate(f.ins):
            need(e['name'] in SUPPORTED, f'{self.name}: unsupported instruction {e["name"]}')
        kinds = dict(f.regkind)
        for p, k in enumerate(f.params):
            kinds[p] = k
        for r, k in kinds.items():
            need(scalar_kind(k), f'{self.name}: unsupported value kind {F.show(k)}')
        need(scalar_kind(f.ret) and F.nslots(f.ret) <= 8, f'{self.name}: unsupported result {F.show(f.ret)}')
        self.K = kinds
        # Slots: every register's machine values, in order.
        self.slots, n = {}, 0
        for r in sorted(kinds):
            w = F.nslots(kinds[r])
            self.slots[r] = list(range(n, n + w))
            n += w
        # A register the facts cannot prove set before a read gets a flag slot: 0 until written, and a
        # read of it while 0 is the interpreter's failure for an unset register.
        self.flag = {}
        for r in sorted(x for x in f.need_def if x >= f.nparams):
            self.flag[r] = n
            n += 1
        self.nslots = n
        self.params = [s for p in range(f.nparams) for s in self.slots.get(p, [])]
        need(sum(F.nslots(k) for k in f.params) == len(self.params), f'{self.name}: parameter layout')
        self.home = self.assign_homes()
        self.allocates = any(e['name'] in ('SEQ', 'CAT') and kinds.get(a[0]) == F.STK for at, e, a in f.ins)
        # [v...] only appended (xs ++ [v...] next, the list itself read nowhere else): no list is made
        pos = {at: k for k, (at, e, a) in enumerate(f.ins)}
        targets = {a[-1] for at, e, a in f.ins if e['name'] in ('JMP', 'JF', 'JT')}
        self.fused = set()
        for k in range(len(f.ins) - 1):
            (at, e, a), (at2, e2, a2) = f.ins[k], f.ins[k + 1]
            if (e['name'] == 'SEQ' and e2['name'] == 'CAT' and kinds.get(a[0]) == F.STK and a2[2] == a[0]
                    and a2[1] != a[0] and at2 not in targets and a[0] not in self.flag):
                if not any(j != k + 1 and (any(r == a[0] for r, _ in F.reads(e3['name'], a3))
                                           or (j != k and F.writes(e3['name'], a3) == a[0]))
                           for j, (_, e3, a3) in enumerate(f.ins)):
                    self.fused.add(k)

    def callees(self):
        out = set()
        for at, e, a in self.f.ins:
            if e['name'] == 'CALLF':
                out.add(a[1])
            elif e['name'] == 'CLOS':
                out.add(a[1])
        return out

    def assign_homes(self):
        """The most used slots (uses weighted by loop depth) live in callee-saved registers."""
        f = self.f
        pos = {at: k for k, (at, e, a) in enumerate(f.ins)}
        depth = [0] * len(f.ins)
        for k, (at, e, a) in enumerate(f.ins):
            if e['name'] in ('JMP', 'JF', 'JT'):
                t = pos[a[-1]]
                if t <= k:
                    for j in range(t, k + 1):
                        depth[j] += 1
        weight = [0] * self.nslots
        for k, (at, e, a) in enumerate(f.ins):
            regs = [r for r, _ in F.reads(e['name'], a)]
            w = F.writes(e['name'], a)
            if w is not None:
                regs.append(w)
            for r in regs:
                for s in self.slots.get(r, []):
                    weight[s] += 8 ** min(depth[k], 6)
        order = sorted(range(self.nslots), key=lambda s: (-weight[s], s))
        home = {}
        self.saved = []
        for s in order:
            if weight[s] and len(self.saved) < len(SAVED):
                home[s] = ('r', SAVED[len(self.saved)])
                self.saved.append(SAVED[len(self.saved)])
        # Frame: [0, out) outgoing stack arguments, then x30, saved registers, then stack slots.
        self.out = 8 * max([0] + [max(0, n - 8) for n in self.call_widths()])
        at = self.out
        self.lr = at
        at += 8
        self.save_at = at
        at += 8 * len(self.saved)
        self.mark_at = at
        at += 8
        for s in range(self.nslots):
            if s not in home:
                home[s] = ('m', at)
                at += 8
        self.frame = (at + 15) // 16 * 16
        need(self.frame <= MAX_FRAME, f'{self.name}: frame too large')
        return home

    def call_widths(self):
        for at, e, a in self.f.ins:
            n = e['name']
            if n == 'CALLF':
                yield sum(len(self.slots[r]) for r in a[2])
            elif n == 'CALL':
                yield len(self.slots[a[1]]) + sum(len(self.slots[r]) for r in a[2])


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
        self.c.ldr(scratch, where)
        return scratch

    def dst(self, fn, s, scratch):
        kind, where = fn.home[s]
        return where if kind == 'r' else scratch

    def commit(self, fn, s, reg):
        kind, where = fn.home[s]
        if kind == 'r':
            self.c.mov_r(where, reg)
        else:
            self.c.str_(reg, where)

    def copy(self, fn, dsts, srcs):
        """dsts[i] = srcs[i], correct even when the two lists share slots."""
        if set(dsts) & set(srcs):
            need(len(srcs) <= len(SCRATCH) + 2, f'{fn.name}: overlapping move too wide')
            regs = list(SCRATCH) + [16, 17]
            vals = [self.src(fn, s, regs[i]) for i, s in enumerate(srcs)]
            # values already in saved registers may be overwritten below: take them to scratch first
            for i, v in enumerate(vals):
                if v != regs[i]:
                    self.c.mov_r(regs[i], v)
            for i, d in enumerate(dsts):
                self.commit(fn, d, regs[i])
        else:
            for d, s in zip(dsts, srcs):
                self.commit(fn, d, self.src(fn, s, 9))

    # ---- the program
    def compile(self):
        todo = self.reachable()
        for i in todo:
            self.funcs[i] = Function(self.by_index[i], self.consts, self.by_index, self.names)
        alloc = {i for i, fn in self.funcs.items() if fn.allocates}
        changed = True
        while changed:
            changed = False
            for i, fn in self.funcs.items():
                if i not in alloc and fn.callees() & alloc:
                    alloc.add(i)
                    changed = True
        for i, fn in self.funcs.items():
            # Sequences made during a call die with it unless the result holds one: the arena's top
            # goes back to where it was at entry.
            fn.release = i in alloc and not F.has_stk(fn.f.ret)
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
        frame_slots = f.nregs * 2
        bufs = sum(1 for at, e, a in f.ins if e['name'] == 'ENC')
        out = 8 * max([0] + [max(0, len(a[2]) - 8) for at, e, a in f.ins if e['name'] == 'CALLF'])
        base = out
        frame = (base + 16 * frame_slots // 2 + 32 * bufs + 15) // 16 * 16
        need(frame <= MAX_FRAME, 'main: frame too large')
        c.sp_sub(frame)

        def at(r, half=0):
            return base + 16 * r + 8 * half
        buf = base + 16 * f.nregs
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
                for h in (0, 1):
                    c.ldr(9, at(a[1], h)); c.str_(9, at(a[0], h))
                kinds[a[0]] = kinds[a[1]]
            elif n == 'CALLF':
                g = self.funcs[a[1]]
                need(all(kinds.get(r) in ('i', 'b') for r in a[2]), 'main: calls take integers or Booleans')
                need(len(g.params) == len(a[2]) and g.f.ret in (F.I, F.B), f'main: call of {g.name}')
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
                c.str_(0, at(a[0])); kinds[a[0]] = 'i' if g.f.ret == F.I else 'b'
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
        # copy-cells: x2 words from x1 to x0 (x0, x1 advance); uses x0..x3 only
        c.mark('copy-cells')
        c.branch('copy-done', 'zero', 2)
        c.mark('copy-loop')
        c.emit(0xF8408423)                # ldr x3, [x1], #8
        c.emit(0xF8008403)                # str x3, [x0], #8
        c.emit(0xF1000442)                # subs x2, x2, #1
        c.branch('copy-loop', 'cond', NE)
        c.mark('copy-done')
        c.emit(0xD65F03C0)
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
    def function(self, fn):
        f, c = fn.f, self.c
        c.mark(f'f{f.index}')
        c.sp_sub(fn.frame)
        c.emit(0xEB20601F | (FLOOR << 16) | (31 << 5))   # cmp sp, x28 (extended register: 31 is sp)
        c.branch('beyond', 'cond', LO)
        c.str_(30, fn.lr)
        for i, r in enumerate(fn.saved):
            c.str_(r, fn.save_at + 8 * i)
        for i, s in enumerate(fn.params):
            if i < 8:
                self.commit(fn, s, i)
            else:
                c.ldr(9, fn.frame + 8 * (i - 8))
                self.commit(fn, s, 9)
        if fn.release:
            c.emit(0xF8400000 | ((TOP & 0x1FF) << 12) | (FLOOR << 5) | 9)   # ldur x9, [x28, #TOP]
            c.str_(9, fn.mark_at)
        for r, s in fn.flag.items():
            self.commit(fn, s, 31)
        pos = {at: k for k, (at, e, a) in enumerate(f.ins)}
        targets = {pos[a[-1]] for at, e, a in f.ins if e['name'] in ('JMP', 'JF', 'JT')}
        for k, (at, e, a) in enumerate(f.ins):
            if k in targets:
                c.mark(f'f{f.index}-{at}')
            n = e['name']
            carry = n == 'MOVE' and a[0] in fn.flag and a[1] in fn.flag
            if not carry:
                for r in dict.fromkeys(r for r, _ in F.reads(n, a)):
                    if r in fn.flag:
                        c.branch('fail', 'zero', self.src(fn, fn.flag[r], 9))
            self.instruction(fn, k, n, a)
            w = F.writes(n, a)
            if w in fn.flag:
                if carry:
                    self.commit(fn, fn.flag[w], self.src(fn, fn.flag[a[1]], 9))
                else:
                    c.mov(9, 1); self.commit(fn, fn.flag[w], 9)

    def jump(self, fn, at):
        return f'f{fn.f.index}-{at}'

    def instruction(self, fn, k, n, a):
        c, f, S, K = self.c, fn.f, fn.slots, fn.K
        safe = k in f.safe
        if n == 'LINT' and not F.INT64_MIN <= a[1] <= F.INT64_MAX:
            c.branch('beyond')            # reached only if this literal is used: the interpreter's job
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
            self.arith(fn, n, a, safe, k)
        elif n in ('NEG', 'NOT', 'EVEN', 'ASN', 'ASU8', 'ASI', 'BITLEN'):
            self.unary(fn, n, a, safe)
        elif n in ('LT', 'LE'):
            x, y = self.src(fn, S[a[1]][0], 9), self.src(fn, S[a[2]][0], 10)
            d = self.dst(fn, S[a[0]][0], 11)
            c.cmp(x, y); c.cset(d, LT if n == 'LT' else LE)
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
            c.branch(self.jump(fn, a[0]))
        elif n in ('JF', 'JT'):
            x = self.src(fn, S[a[0]][0], 9)
            c.branch(self.jump(fn, a[1]), 'zero' if n == 'JF' else 'nonzero', x)
        elif n == 'REC':
            src = {self.consts[ci]: r for ci, r in a[1]}
            self.copy(fn, S[a[0]], [s for name, _ in K[a[0]][1] for s in S[src[name]]])
        elif n == 'GET':
            off, fk = F.field(K[a[1]], self.consts[a[2]])
            self.copy(fn, S[a[0]], S[a[1]][off:off + F.nslots(fk)])
        elif n == 'CLOS':
            self.copy(fn, S[a[0]], [s for r in a[2] for s in S[r]])
        elif n in ('SEQ', 'CAT', 'LEN', 'IDX', 'RANGE'):
            self.sequence(fn, k, n, a)
        elif n in ('CALLF', 'CALL'):
            if n == 'CALLF':
                target, args = a[1], [s for r in a[2] for s in S[r]]
            else:
                target = K[a[1]][1]
                args = S[a[1]] + [s for r in a[2] for s in S[r]]
            g = self.funcs[target]
            need(len(args) == len(g.params), f'{fn.name}: call of {g.name} with {len(args)} values')
            for i, s in enumerate(args):
                if i < 8:
                    c.mov_r(i, self.src(fn, s, i))
                else:
                    c.str_(self.src(fn, s, 9), 8 * (i - 8))
            c.bl(f'f{target}')
            for i, s in enumerate(S[a[0]]):
                self.commit(fn, s, i)
        elif n == 'RET':
            for i, s in enumerate(S[a[0]]):
                c.mov_r(i, self.src(fn, s, i))
            if fn.release:
                c.ldr(9, fn.mark_at)
                c.emit(0xF8000000 | ((TOP & 0x1FF) << 12) | (FLOOR << 5) | 9)   # stur x9, [x28, #TOP]
            for i, r in enumerate(fn.saved):
                c.ldr(r, fn.save_at + 8 * i)
            c.ldr(30, fn.lr)
            c.sp_add(fn.frame)
            c.emit(0xD65F03C0)
        elif n == 'FAIL':
            c.branch('fail')
        else:
            raise CompileError(f'{fn.name}: unsupported instruction {n}')

    def alloc(self, words_reg):
        """x16 = the arena's top, claimed for x[words_reg] words (exit 3 when the arena is full)."""
        c = self.c
        c.emit(0xF8400000 | ((TOP & 0x1FF) << 12) | (FLOOR << 5) | 16)    # ldur x16, [x28, #TOP]
        c.emit(ADD | (words_reg << 16) | (3 << 10) | (16 << 5) | 17)      # add x17, x16, xw, lsl #3
        c.emit(0xD1400000 | ((GUARD >> 12) << 10) | (FLOOR << 5) | 15)   # sub x15, x28, #GUARD
        c.cmp(17, 15)
        c.branch('beyond', 'cond', HI)
        c.emit(0xF8000000 | ((TOP & 0x1FF) << 12) | (FLOOR << 5) | 17)   # stur x17, [x28, #TOP]

    def sequence(self, fn, k, n, a):
        c, S, K = self.c, fn.slots, fn.K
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
            items = fn.f.ins[k - 1][2][1] if k - 1 in fn.fused else None
            L = self.label('cat')
            c.mov_r(12, self.src(fn, x[0], 12))
            c.mov_r(13, self.src(fn, x[1], 13))
            if items is None:
                y = S[a[2]]
                c.mov_r(14, self.src(fn, y[0], 14))
                c.mov_r(11, self.src(fn, y[1], 11))
            else:
                c.mov(11, len(items))
            c.rrr(ADD, 10, 13, 11)                                         # the new length
            c.mov(9, MAX_RANGE); c.cmp(10, 9); c.branch('beyond', 'cond', HI)
            # xs ends at the arena's top: ys goes right after it, xs's own cells stay as they are
            c.emit(0xF8400000 | ((TOP & 0x1FF) << 12) | (FLOOR << 5) | 16)
            c.emit(ADD | (13 << 16) | (3 << 10) | (12 << 5) | 17)          # x17 = xs end
            c.cmp(17, 16)
            c.branch(L + 'copy', 'cond', NE)
            self.alloc(11)
            c.branch(L + 'tail')
            c.mark(L + 'copy')                                             # otherwise a fresh copy of xs
            self.alloc(10)
            c.mov_r(0, 16); c.mov_r(1, 12); c.mov_r(2, 13)
            c.bl('copy-cells')
            c.mov_r(12, 16)
            c.mov_r(16, 0)                                                 # just after the copy of xs
            c.mark(L + 'tail')                                             # x16 = where ys goes
            if items is None:
                c.mov_r(0, 16); c.mov_r(1, 14); c.mov_r(2, 11)
                c.bl('copy-cells')
            else:
                for i, r in enumerate(items):
                    c.str_(self.src(fn, S[r][0], 9), 8 * i, base=16)
            self.commit(fn, S[a[0]][0], 12)
            self.commit(fn, S[a[0]][1], 10)
        elif n == 'LEN':
            need(K[a[1]] in (F.STK, F.RNG), f'{fn.name}: length of {F.show(K[a[1]])}')
            self.copy(fn, S[a[0]], [S[a[1]][1 if K[a[1]] == F.STK else 2]])
        elif n == 'IDX':
            need(K[a[1]] in (F.STK, F.RNG), f'{fn.name}: index into {F.show(K[a[1]])}')
            i = self.src(fn, S[a[2]][0], 10)
            d = self.dst(fn, S[a[0]][0], 11)
            if K[a[1]] == F.STK:
                p, m = self.src(fn, S[a[1]][0], 12), self.src(fn, S[a[1]][1], 13)
                c.cmp(i, m); c.branch('fail', 'cond', HS)                  # !Oob
                c.emit(0xF8607800 | (i << 16) | (p << 5) | d)              # ldr d, [p, i, lsl #3]
            else:
                first, step, count = (self.src(fn, s, r) for s, r in zip(S[a[1]], (12, 13, 14)))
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
        elif n == 'BITLEN':
            c.cmp_i(x, 0); c.branch('fail', 'cond', LT)
            c.emit(0xDAC01000 | (x << 5) | 12)         # clz x12, x
            c.mov(13, 64)
            c.rrr(SUB, d, 13, 12)
        self.commit(fn, S[a[0]][0], d)

    def arith(self, fn, n, a, safe, k):
        c, S, f = self.c, fn.slots, fn.f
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
                if k in getattr(f, 'mask_cand', {}):                 # low 64 bits; 0 for k >= 64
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
