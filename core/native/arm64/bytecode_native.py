"""Direct ARM64 executables from AXIOM format-2 bytecode, with the facts of compiler/axfacts.py.

This is the bytecode path of the plan in ../ROADMAP.md: format-2 bytecode and its proven facts
(kinds, exact intervals, liveness), turned into AArch64 instruction
words and a static ELF executable. No C, assembler, linker, libc or interpreter is involved.

What it compiles: a program whose `main` calls integer functions and prints their results
(`main = >Out enc(Dec, f(...))`), where every function reachable from main is one axfacts proves
native: integers, Booleans, text, records of those and closures of known functions (until, fold bodies),
with branches, loops, direct and closure calls and recursion. main is such a function too, called from
_start; a program whose main the facts do not prove native is rejected. Each function becomes a real machine
function (BL/RET), every value an int64 machine value, a record its fields, a closure its captures.

Exactness. AXIOM integers are unbounded; here they are int64, so every operation whose exact result
might not fit is checked, except where axfacts' interval proof (f.safe) shows it cannot fail. A check
that fires never yields a wrong number: the program stops with exit code 3 and says the exact result
is beyond this native realization. AXIOM failures (need, FAIL, division
by zero, a negative N) stop with exit code 1. The stack is checked at every function entry (exit 3).
Step budgets are not enforced (the console host's default budget is not part of this subset).
Unsupported programs are rejected at compile time, before an executable exists.

GPU. Loops core/gpu/kernel.py proves fit the GPU (a map or filter, or a fold with + xor or and min max, over
a range or a list of integers, each item integer arithmetic with choices, reading lists by index) get a GPU path in front of them (lowering.Lowered.gpu_site), run by
the Vulkan host core/gpu/host_arm64.py emits into the executable. Such an executable is dynamic:
it imports dlopen and dlsym from libc and opens libvulkan.so.1 itself; without it, the CPU path
runs. Results are the same either way (core/gpu/test_native_gpu.py).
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
sys.path.insert(0, str(HERE.parents[1] / 'gpu'))
from axc_registry import APP_CALLS, BUILTIN_FAIL  # noqa: E402  (app calls: code -> the platform's label)
import kernel as gpu_kernel  # noqa: E402  (core/gpu: which loops go to the GPU, and their kernels)
import host_arm64 as gpu_host  # noqa: E402  (the Vulkan host in machine code)

# Tests: GPU sites from this many items on (None: the cost model decides), and a 'G' on stderr each
# time the GPU answers.
GPU_MIN = None
GPU_TRACE = False
GPU_PROFILE = 'phone'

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
TOP = -8                          # [x28 - 8]: where the current memory chunk's unused part starts
LIMIT = -16                       # [x28 - 16]: the current chunk's end (globals live in the guard below the stack)
TXT_TOP = -24                     # [x28 - 24]: where the current text chunk's unused part starts (0: none yet)
TXT_LIMIT = -32                   # [x28 - 32]: the text chunk's end. Text bytes never change and are not
TXT_CHUNK = 1 << 16               # freed: they live in chunks of their own, apart from counted objects
TRY = -40                         # [x28 - 40]: the innermost try record (0: none), see try_call
TRY_BYTES = 112                   # a try record: x19..x27, x29, sp, the record before, the landing
LINE_MAX = 1 << 16                # @In.line: a longer line is beyond this realization (exit 3)
FREE = 1024                       # [x28 - FREE + 8c]: the first free object of size class c (capacity 2^c)
CHUNK_BYTES = 1 << 30             # memory is asked for chunk by chunk (reserved, pages made on first touch)
# Freed objects of at least RECLAIM_CELLS cells give their pages back to the system (madvise
# DONTNEED). Up to RECLAIM_KEEP_CELLS the newest free one of each size class keeps its pages, as it
# is the one taken next (the policy and its measurements: NATIVE_MEMORY.md). The address range stays
# reserved; only physical pages are returned.
RECLAIM_CELLS = 1 << 15
RECLAIM_KEEP_CELLS = 1 << 17      # larger free objects give their pages back at once, even the newest
RECLAIM_ALIGN = 1 << 16           # whole 64 KiB blocks: aligned on systems with 4, 16 or 64 KiB pages
RECLAIMED = -1                    # a free object's length word: its pages were given back already
# Measurement builds only (native_memory.py; never in ordinary executables): counters below the
# floor, and at a normal exit a report of them written to file descriptor 3, if it is open.
STATS = False
STATS_AT = 16384                  # the report's words start at x28 - STATS_AT (in the guard)
STATS_MAGIC = int.from_bytes(b'AXMEMST1', 'little')
STATS_TABLE = 64                  # chunks whose residency the report measures
(W_MAGIC, W_MAPPED, W_FRESH, W_FRESH_BYTES, W_REUSED, W_FREED, W_GIVEN, W_GIVEN_BYTES, W_CHUNKS,
 W_TAIL, W_TEXT_BYTES, W_TOP, W_LIMIT, W_RESIDENT, W_LIVE, W_PEAK) = range(16)
W_FREE = 16                       # 64 words: objects on the free list of each size class
W_TABLE = 80                      # (base, bytes) of each chunk, STATS_TABLE pairs
STATS_WORDS = W_TABLE + 2 * STATS_TABLE
MAX_RANGE = 1 << 28               # the interpreter's largest sequence
assert 2 * (ARENA_BYTES // 8) <= MAX_RANGE   # two arena lists joined never pass it (CAT checks no length)
MAX_FRAME = 4080
FAIL_EXIT, BEYOND_EXIT = 1, 3
SUPPORTED = (F.ARITH | {'LINT', 'LBOOL', 'MOVE', 'NEG', 'EQ', 'LT', 'LE', 'NOT', 'JMP', 'JF', 'JT',
                        'CALLF', 'CALL', 'CLOS', 'REC', 'GET', 'RET', 'FAIL', 'ASN', 'ASU8', 'ASI',
                        'EVEN', 'BITLEN', 'SEQ', 'CAT', 'LEN', 'IDX', 'RANGE', 'PUSH', 'SETX', 'ISQRT', 'APP',
                        'LTXT', 'ENC', 'OUT', 'DEC', 'INLINE', 'DIV', 'TRYOK', 'TRYCODE', 'RAISE'})
# made by lowering.py: BIC (band(m, -1 - x)), MARK, RELEASE, COMPACT, SLOTS


def nslots(k):
    """Machine words of a value of kind k here. A table (TAB) is one object: a pointer to its cells with
    its reference count, length and capacity in the three words before them. A sequence (STK) is a
    pointer to such an object and its own length: the list is the object's first n cells. Cells are
    never changed once written, so lists that share a prefix share one object (xs ++ [v] where xs
    ends at the object's filled length writes v there and both lists keep their own length)."""
    if k == F.STK:
        return 2
    if k in (F.TAB, F.SEQK):
        return 1
    if isinstance(k, tuple) and k[0] == 'rec':
        return sum(nslots(v) for _, v in k[1])
    if isinstance(k, tuple) and k[0] == 'clo':
        return sum(nslots(v) for v in k[2])
    return F.nslots(k)


def logical_immediate(v):
    """The (N, immr, imms) fields that make the 64-bit value v an AND/ORR/EOR immediate, or None: a
    run of ones, rotated, repeated in every element of 2, 4, ..., 64 bits."""
    v &= (1 << 64) - 1
    if v in (0, (1 << 64) - 1):
        return None
    e = 64
    while e > 2 and (v & ((1 << (e // 2)) - 1)) == (v >> (e // 2)) & ((1 << (e // 2)) - 1) \
            and all(((v >> q) & ((1 << e) - 1)) == (v & ((1 << e) - 1)) for q in range(0, 64, e)):
        e //= 2
    while not all(((v >> q) & ((1 << e) - 1)) == (v & ((1 << e) - 1)) for q in range(0, 64, e)):
        e *= 2
    elem = v & ((1 << e) - 1)
    ones = bin(elem).count('1')
    run = (1 << ones) - 1
    for r in range(e):
        if ((run >> r) | (run << (e - r))) & ((1 << e) - 1) == elem:
            n = 1 if e == 64 else 0
            imms = ((0x3F & ~((e << 1) - 1)) | (ones - 1)) & 0x3F
            return n, r, imms
    return None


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
    if k in (F.I, F.B, F.RNG, F.STK, F.TAB, F.SEQK, F.TXT, F.Q):
        return True
    if isinstance(k, tuple) and k[0] == 'rec':
        return all(scalar_kind(v) for _, v in k[1])
    if isinstance(k, tuple) and k[0] == 'clo':
        return all(scalar_kind(v) for v in k[2])
    return False


class Asm(direct.Code):
    """direct.Code plus calls (BL), conditional select and the register forms used here."""

    def bl(self, name):
        if name.startswith('ext:'):              # outside this code (library mode): the host links it
            self.externs = getattr(self, 'externs', []) + [(len(self.words), name[4:])]
        else:
            self.fixups.append((len(self.words), name, 'bl', 0))
        self.emit(0)

    def finish(self):
        calls = [x for x in self.fixups if x[2] in ('bl', 'adr')]
        self.fixups = [x for x in self.fixups if x[2] not in ('bl', 'adr')]
        for at, name, kind, arg in calls:
            need(name in self.labels, 'missing machine label')
            if kind == 'adr':                          # adr arg, label (within 1 MiB)
                delta = 4 * (self.labels[name] - at)
                need(-(1 << 20) <= delta < (1 << 20), 'adr too far')
                self.words[at] = 0x10000000 | ((delta & 3) << 29) | (((delta >> 2) & 0x7FFFF) << 5) | arg
                continue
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

    def pair(self, t1, t2, base, off, load):            # stp / ldp t1, t2, [base, #off]
        need(off % 8 == 0 and -512 <= off < 512, 'pair offset')
        self.emit((0xA9400000 if load else 0xA9000000) | (((off // 8) & 0x7F) << 15) | (t2 << 10) | (base << 5) | t1)

    def adr(self, reg, name):
        self.fixups.append((len(self.words), name, 'adr', reg))
        self.emit(0)


APP_LABEL = {code: name for name, (code, arity, effects, fails) in APP_CALLS.items()}

ADD, ADDS, SUB, SUBS = 0x8B000000, 0xAB000000, 0xCB000000, 0xEB000000
AND, ORR, EOR = 0x8A000000, 0xAA000000, 0xCA000000
MUL, SMULH, SDIV = 0x9B007C00, 0x9B407C00, 0x9AC00C00
LSLV, ASRV = 0x9AC02000, 0x9AC02800


def lsr_i(d, n, sh):
    return 0xD3400000 | (sh << 16) | (63 << 10) | (n << 5) | d


def lsl_i(d, n, sh):
    return 0xD3400000 | (((64 - sh) % 64) << 16) | ((63 - sh) << 10) | (n << 5) | d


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
        self.low = L.Lowered(f, by_index, inline_ok, sccs, kinds_of, consts)

    def setup(self, lent):
        """After every function is lowered: references placed (lowering.ownership, knowing which
        parameters each callee only borrows), then slots, homes and frame."""
        f, low = self.f, self.low
        self.lent = lent(f.index)
        low.ownership(self.lent, lent)
        self.code = low.code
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
        # lowering.ownership marked them (SEQ.mask): no object is made, the CAT writes the items
        self.fused = {k for k, i in enumerate(code) if i.name == 'SEQ' and i.mask}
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
        self.try_at = None
        if any(i.name == 'TRYOK' for i in self.code):     # one try record, reused by each try call
            self.try_at = at
            at += TRY_BYTES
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
    def __init__(self, data, library=None):
        """library: the names of the functions a host calls (an app's ui_* entries); None: a program
        run from its main."""
        funcs, consts, annex = F.decode(data, chars=True)
        self.consts = consts
        self.names = annex.get('names') or []
        native = F.Analysis(funcs, consts, borrowable_literals=True).run()
        ok = {f.index for f in native}
        # main is an ordinary function, called from _start: a program whose main the facts do not
        # prove native is rejected (compile)
        self.main_native = library is None and 0 in ok
        self.main_why = funcs[0].why
        if library is None:
            entries = {a[1] for f in funcs if f.index not in ok for at, e, a in f.ins if e['name'] in ('CALLF', 'CLOS')}
            if self.main_native:
                entries.add(0)
        else:
            where = {name: i for i, name in enumerate(self.names)}
            self.library = {name: where[name] for name in library if name in where}
            entries = set(self.library.values())
        F.Ranges(native, consts, engine=False, entries=entries).run()   # only native code and main (or the host) call them
        self.by_index = {f.index: f for f in funcs}
        self.main = funcs[0]
        self.c = Asm()
        self.gpu_sites(data, library=library is not None)   # an app's host: gpu_slot, gpu_dlopen, gpu_dlsym
        self.funcs = {}
        self.labels = 0
        self.stats = STATS and library is None
        self.trap = library is None          # failures carry their code (a try call may catch them)
        self.fail_codes = set()

    def failure(self, name):
        """The label a failure branches to: one that sets its code (BUILTIN_FAIL[name], or a number:
        a user failure's code, 0: a failure no AXIOM code can match) and goes to 'fail'."""
        if not self.trap:
            return 'fail'
        code = BUILTIN_FAIL[name] if isinstance(name, str) else name
        self.fail_codes.add(code)
        return f'fail-{code}'

    def stat(self, word, plus=None, minus=None, imm=1, peak=False):
        """Measurement builds: report word `word` += x[plus] (- x[minus]), or += imm. Keeps every
        register; uses 32 bytes below sp. `peak`: W_PEAK = max(W_PEAK, the new value), which changes
        the flags (only after an object is made or freed, where no flags are live)."""
        if not self.stats:
            return
        c = self.c
        a, b, d, e = [r for r in (10, 11, 12, 13, 14, 15) if r not in (plus, minus)][:4]
        for x, y in ((a, b), (d, e)):
            c.emit(0xA9800000 | (0x7E << 15) | (y << 10) | (31 << 5) | x)    # stp x, y, [sp, #-16]!
        c.mov(a, STATS_AT); c.rrr(SUB, a, FLOOR, a)
        c.ldr(b, 8 * word, base=a)
        if plus is None and minus is None:
            c.immediate(b, b, imm)
        if plus is not None:
            c.rrr(ADD, b, b, plus)
        if minus is not None:
            c.rrr(SUB, b, b, minus)
        c.str_(b, 8 * word, base=a)
        if peak:
            c.ldr(d, 8 * W_PEAK, base=a)
            c.cmp(b, d); c.csel(d, b, d, HI)
            c.str_(d, 8 * W_PEAK, base=a)
        for x, y in ((d, e), (a, b)):
            c.emit(0xA8C00000 | (2 << 15) | (y << 10) | (31 << 5) | x)        # ldp x, y, [sp], #16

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
        need(self.main_native, f'main: not native ({self.main_why})')
        self.prepare(self.reachable([0]))
        self.start()
        for i in sorted(self.funcs):
            self.function(self.funcs[i])
        self.exits()
        need(not getattr(self.c, 'externs', None), 'app calls (APP) need a platform host: not in a Linux executable')
        if self.host:
            self.host.emit(self.c)
        code, data = self.c.finish()
        return elf(code, data, self.host)

    def compile_library(self):
        """Library mode: the machine code of the entries and everything they call, for a host to place
        in its own image. Returns (code, {entry name: byte offset}, [(byte offset, label)]): each label
        is the host's (an app call's platform code, engine_fail, engine_beyond), called with BL from
        that offset. The host enters a function with x28 = the floor of memory set up as start() does
        (a stack of the engine's own, the memory chunk's TOP and LIMIT and the free lists below it)."""
        self.prepare(self.reachable(list(self.library.values())))
        for i in sorted(self.funcs):
            self.function(self.funcs[i])
        need(not getattr(self, 'text_used', False), 'library: text is not native in a host library yet')
        need(not getattr(self, 'q_used', False), 'library: rationals are not native in a host library yet')
        c = self.c
        self.heap_grow()
        self.reclaim()
        for label in ('fail', 'beyond', 'io-error'):
            c.mark(label)
            c.bl('ext:engine_' + ('beyond' if label == 'beyond' else 'fail'))
        if self.host:
            self.host.emit(c)
        code, data = c.finish()
        need(not data, 'library: constant data')
        return (code, {name: 4 * c.labels[f'f{i}'] for name, i in self.library.items()},
                [(4 * at, name) for at, name in getattr(c, 'externs', [])])

    def prepare(self, todo):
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
            # one that makes lists or tables too: its objects are counted and freed like any other
            # (lowering.ownership), so its body can stand in the caller's code. With a result holding
            # none, its lists die where it would have returned ('mark': lowering.arena_marks proves
            # appends in place from that)
            if ok and g.index in alloc and not arena_value(g.ret):
                return 'mark'
            return ok
        for i in todo:
            self.funcs[i] = Function(self.by_index[i], self.consts, self.by_index, self.names, inline_ok, sccs)
        borrow = {i: fn.low.borrowable() for i, fn in self.funcs.items()}
        lent = lambda i: borrow.get(i, frozenset())
        for i in todo:
            self.funcs[i].setup(lent)
        goff = TRY
        for i, fn in self.funcs.items():
            # Sequences made during a call die with it unless the result holds one: the arena's top
            # goes back to where it was at entry.
            fn.release = False                  # objects are freed by their counts (lowering.ownership)
            for s in fn.inv_slots:                  # recursion invariants: words below the arena's top
                goff -= 8
                need(goff >= -256, 'too many recursion invariants')
                fn.home[s] = ('g', goff)

    def reachable(self, roots=None):
        seen, stack = [], list(roots or [])
        for at, e, a in self.main.ins if roots is None else ():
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
        c.mov(10, ARENA_BYTES)
        c.rrr(ADD, 9, 0, 10)
        c.stur(9, LIMIT, FLOOR)                                          # the first chunk's end
        if self.stats:                    # the report: the first chunk is the arena
            c.mov(10, STATS_AT); c.rrr(SUB, 10, FLOOR, 10)
            c.mov(9, STATS_MAGIC); c.str_(9, 8 * W_MAGIC, base=10)
            c.mov(9, ARENA_BYTES); c.str_(9, 8 * W_MAPPED, base=10); c.str_(9, 8 * W_TABLE + 8, base=10)
            c.str_(0, 8 * W_TABLE, base=10)
            c.mov(9, 1); c.str_(9, 8 * W_CHUNKS, base=10)
        c.mov(10, STACK_BYTES)
        c.rrr(ADD, 9, FLOOR, 10)
        c.emit(0x9100013F)                # mov sp, x9
        c.bl('f0')
        if self.stats:
            c.bl('mem-report')
        c.mov(0, 0); c.mov(8, 94); c.svc()                          # exit_group(0)

    def rational(self, fn, n, a):
        """Rationals (axfacts.Q): two words, numerator and denominator, always normalized. An integer
        operand is n/1. The work is done by the shared routines q-* (rational_routines)."""
        c, S, K = self.c, fn.slots, fn.K

        def load(r, regs):
            for slot, reg in zip(S[r], regs):
                c.mov_r(reg, self.src(fn, slot, reg))
            if K[r] != F.Q:
                c.mov(regs[1], 1)
        self.q_used = True
        if n in ('QADD', 'QSUB', 'QMUL', 'QDIV', 'QLT', 'QLE', 'QEQ'):
            load(a[1], (9, 10)); load(a[2], (11, 12))
            c.bl({'QADD': 'q-add', 'QSUB': 'q-sub', 'QMUL': 'q-mul', 'QDIV': 'q-div'}.get(n, 'q-cmp'))
            if n in ('QLT', 'QLE', 'QEQ'):
                d = self.dst(fn, S[a[0]][0], 11)
                c.cmp(9, 31)                                         # x9 - 0: the comparison's sign
                c.cset(d, {'QLT': LT, 'QLE': LE, 'QEQ': EQ}[n])
                self.commit(fn, S[a[0]][0], d)
                return
        elif n == 'QNEG':
            load(a[1], (9, 10))
            c.rrr(SUBS, 9, 31, 9); c.branch('beyond', 'cond', VS)    # negs x9, x9
        elif n == 'QASI':                                            # as I: a whole number, else !Range
            load(a[1], (9, 10))
            c.cmp_i(10, 1); c.branch(self.failure('Range'), 'cond', NE)
            self.commit(fn, S[a[0]][0], 9)
            return
        else:                                                        # QENC: enc(Dec, q)
            load(a[2], (9, 10))
            self.text_used = True
            c.bl('q-enc')
        self.commit(fn, S[a[0]][0], 9)
        self.commit(fn, S[a[0]][1], 10)

    def rational_routines(self):
        """q-add, q-sub, q-mul, q-div: x9/x10 op x11/x12 into x9/x10, normalized; q-cmp: x9 = the sign of
        x9/x10 - x11/x12; q-enc: the decimal text of x9/x10 (\"n\" or \"n/d\"). A product or sum beyond int64
        is 'beyond' (exit 3), never a wrapped number; a zero divisor is !Div0. They keep x0..x8 and
        x18..x29 and may change x9..x17 (q-enc: x30 too, saved)."""
        if not getattr(self, 'q_used', False):
            return
        c = self.c
        RET = 0xD65F03C0

        def mul(d, n, m):                    # d = n * m, exactly, or 'beyond'
            c.rrr(SMULH, 16, n, m); c.rrr(MUL, d, n, m)
            c.emit(0xEB80FC1F | (d << 16) | (16 << 5))               # cmp x16, xd, asr #63
            c.branch('beyond', 'cond', NE)

        def norm(L):
            """x9/x10 (x10 not 0) in lowest terms with x10 > 0: Euclid on the magnitudes."""
            c.cmp_i(10, 0); c.branch(L + 'pos', 'cond', GE)
            c.rrr(SUBS, 9, 31, 9); c.branch('beyond', 'cond', VS)
            c.rrr(SUBS, 10, 31, 10); c.branch('beyond', 'cond', VS)
            c.mark(L + 'pos')
            c.emit(0xCB0003E0 | (9 << 16) | 13)                      # x13 = -x9 (unsigned |MIN| = 2^63)
            c.cmp_i(9, 0); c.csel(13, 9, 13, GE)
            c.mov_r(14, 10)
            c.mark(L + 'gcd')
            c.branch(L + 'done', 'zero', 14)
            c.rrr(0x9AC00800, 15, 13, 14)                            # udiv x15, x13, x14
            msub(c, 15, 15, 14, 13)                                  # x15 = x13 mod x14
            c.mov_r(13, 14); c.mov_r(14, 15)
            c.branch(L + 'gcd')
            c.mark(L + 'done')                                       # x13: the gcd, 1..den
            c.rrr(SDIV, 9, 9, 13); c.rrr(0x9AC00800, 10, 10, 13)
            c.emit(RET)

        for name in ('q-add', 'q-sub'):
            c.mark(name)
            mul(13, 9, 12); mul(14, 11, 10)                          # a*d, c*b
            c.rrr(ADDS if name == 'q-add' else SUBS, 9, 13, 14); c.branch('beyond', 'cond', VS)
            mul(10, 10, 12)                                          # b*d
            norm(name + '-')
        c.mark('q-mul')
        mul(9, 9, 11); mul(10, 10, 12)
        norm('q-mul-')
        c.mark('q-div')
        c.branch(self.failure('Div0'), 'zero', 11)                   # !Div0
        mul(13, 9, 12); mul(10, 10, 11)                              # a*d / (b*c), the sign normalized
        c.mov_r(9, 13)
        norm('q-div-')
        c.mark('q-cmp')                                              # a*d against c*b, as 128-bit numbers
        c.rrr(SMULH, 13, 9, 12); c.rrr(MUL, 14, 9, 12)
        c.rrr(SMULH, 15, 11, 10); c.rrr(MUL, 16, 11, 10)
        c.cmp(13, 15); c.branch('q-cmp-lt', 'cond', LT); c.branch('q-cmp-gt', 'cond', GT)
        c.cmp(14, 16); c.branch('q-cmp-lt', 'cond', LO); c.branch('q-cmp-gt', 'cond', HI)
        c.mov(9, 0); c.emit(RET)
        c.mark('q-cmp-lt')
        c.mov(9, (1 << 64) - 1); c.emit(RET)
        c.mark('q-cmp-gt')
        c.mov(9, 1); c.emit(RET)
        c.mark('q-enc')
        c.sp_sub(32); c.str_(30, 0); c.str_(10, 8)
        c.bl('txt-dec')                                              # the numerator
        c.ldr(11, 8); c.cmp_i(11, 1); c.branch('q-enc-done', 'cond', EQ)
        c.str_(9, 16); c.str_(10, 24)
        c.mov_r(9, 11); c.bl('txt-dec')                              # the denominator
        c.mov_r(11, 9); c.mov_r(12, 10)
        c.address(9, b'/'); c.mov(10, 1); c.bl('txt-cat')
        c.mov_r(11, 9); c.mov_r(12, 10)
        c.ldr(9, 16); c.ldr(10, 24); c.bl('txt-cat')
        c.mark('q-enc-done')
        c.ldr(30, 0); c.sp_add(32)
        c.emit(RET)

    def text_call(self, name):
        self.text_used = True
        self.c.bl(name)

    def text_routines(self):
        """Shared machine routines for text, emitted once when used. They keep x0..x8 and x18..x29
        and may change x9..x17 and x30. Text bytes are taken from chunks of their own (TXT_TOP,
        TXT_LIMIT below x28, zero at the start: the first use asks the system for a chunk)."""
        if not getattr(self, 'text_used', False):
            return
        c = self.c
        RET = 0xD65F03C0

        def take(L, size_reg):
            """x14 = the start of x[size_reg] fresh bytes (a multiple of 8); x15 = their end."""
            c.mark(L + 'room')
            c.ldur(14, TXT_TOP, FLOOR)
            c.rrr(ADD, 15, 14, size_reg)
            c.ldur(16, TXT_LIMIT, FLOOR)
            c.cmp(15, 16); c.branch(L + 'fits', 'cond', LS)
            c.branch(L + 'fits', 'zero', size_reg)                 # nothing wanted (no chunk yet either)
            c.bl('txt-chunk'); c.branch(L + 'room')
            c.mark(L + 'fits')
            c.stur(15, TXT_TOP, FLOOR)

        # txt-chunk: a new text chunk of max(TXT_CHUNK, x[size]) bytes. In: x17 = the size wanted.
        # Keeps x0..x8 (the system call's registers saved) and x9..x14.
        c.mark('txt-chunk')
        c.sp_sub(80)
        for q in range(0, 8, 2):
            c.emit(0xA9000000 | (((8 * q) // 8) << 15) | ((q + 1) << 10) | (31 << 5) | q)   # stp xq, xq+1, [sp, #8q]
        c.str_(8, 64)
        c.mov(16, TXT_CHUNK); c.cmp(17, 16); c.csel(1, 17, 16, HI)
        c.mov_r(16, 1)
        c.mov(0, 0); c.mov(2, 3); c.mov(3, 0x22 | 0x4000); c.mov(4, (1 << 64) - 1); c.mov(5, 0)
        c.mov(8, 222); c.svc()                                       # mmap
        c.mov(2, (1 << 64) - 4096); c.cmp(0, 2); c.branch('beyond', 'cond', HS)
        c.stur(0, TXT_TOP, FLOOR)
        c.rrr(ADD, 16, 0, 16); c.stur(16, TXT_LIMIT, FLOOR)
        for q in range(0, 8, 2):
            c.emit(0xA9400000 | (((8 * q) // 8) << 15) | ((q + 1) << 10) | (31 << 5) | q)   # ldp
        c.ldr(8, 64)
        c.sp_add(80)
        c.emit(RET)

        # txt-dec: x9 = the int64 to write in decimal; out x9 = the text's bytes, x10 = its length.
        L = 'txt-dec'
        c.mark(L)
        c.sp_sub(16); c.str_(30, 0)
        c.mov_r(13, 9)
        c.mov(17, 24)
        take(L + '-', 17)
        c.mov_r(10, 15); c.mov(11, 0); c.mov(12, 0)                 # digits backwards from the end
        c.cmp_i(13, 0); c.branch(L + 'pos', 'cond', GE)
        c.emit(0xCB0003E0 | (13 << 16) | 13)                         # neg x13, x13 (MIN stays 2^63 unsigned)
        c.mov(12, 1)
        c.mark(L + 'pos')
        c.mov(16, 10)
        c.mark(L + 'digit')
        c.rrr(0x9AC00800, 14, 13, 16)                                # udiv x14, x13, x16
        msub(c, 17, 14, 16, 13)                                      # x17 = x13 - x14*10
        c.immediate(17, 17, 48)
        c.immediate(10, 10, 1, True)
        c.emit(0x39000000 | (10 << 5) | 17)                         # strb w17, [x10]
        c.immediate(11, 11, 1)
        c.mov_r(13, 14)
        c.branch(L + 'digit', 'nonzero', 13)
        c.branch(L + 'done', 'zero', 12)
        c.immediate(10, 10, 1, True); c.mov(17, 45)
        c.emit(0x39000000 | (10 << 5) | 17); c.immediate(11, 11, 1)
        c.mark(L + 'done')
        c.mov_r(9, 10); c.mov_r(10, 11)
        c.ldr(30, 0); c.sp_add(16)
        c.emit(RET)

        # txt-cat: x9, x10 = the first text, x11, x12 = the second; out x9, x10 = both, one after the
        # other. A side that is empty gives the other one itself: no bytes are made.
        L = 'txt-cat'
        c.mark(L)
        c.branch(L + 'make', 'nonzero', 12)
        c.emit(RET)
        c.mark(L + 'make')
        c.branch(L + 'both', 'nonzero', 10)
        c.mov_r(9, 11); c.mov_r(10, 12)
        c.emit(RET)
        c.mark(L + 'both')
        c.sp_sub(16); c.str_(30, 0)
        c.rrr(ADD, 13, 10, 12)                                       # the length
        c.mov(17, MAX_RANGE); c.cmp(13, 17); c.branch('beyond', 'cond', HI)   # the interpreter's largest
        c.immediate(17, 13, 7); c.emit(0x927DF231)                   # x17 = (length + 7) & ~7
        take(L + '-', 17)
        c.mov_r(15, 14)                                              # the start
        for src, n, ld in ((9, 10, 0x38401530), (11, 12, 0x38401570)):   # ldrb w16, [x_src], #1
            c.mark(L + f'{n}-next')
            c.branch(L + f'{n}-done', 'zero', n)
            c.emit(ld)
            c.emit(0x380015D0)                                       # strb w16, [x14], #1
            c.immediate(n, n, 1, True)
            c.branch(L + f'{n}-next')
            c.mark(L + f'{n}-done')
        c.mov_r(9, 15); c.mov_r(10, 13)
        c.ldr(30, 0); c.sp_add(16)
        c.emit(RET)

        # txt-eq: x9, x10 == x11, x12 (the same bytes: the same characters, as both are UTF-8); out x9.
        L = 'txt-eq'
        c.mark(L)
        c.cmp(10, 12); c.branch(L + 'no', 'cond', NE)
        c.branch(L + 'yes', 'zero', 10)
        c.mark(L + 'next')
        c.emit(0x3840152D); c.emit(0x3840156E)                       # ldrb w13, [x9], #1; ldrb w14, [x11], #1
        c.cmp(13, 14); c.branch(L + 'no', 'cond', NE)
        c.emit(0xF100054A)                                           # subs x10, x10, #1
        c.branch(L + 'next', 'cond', NE)
        c.mark(L + 'yes')
        c.mov(9, 1); c.emit(RET)
        c.mark(L + 'no')
        c.mov(9, 0); c.emit(RET)

        # txt-len: the characters (code points) of the text x9, x10: its bytes but UTF-8 continuations.
        L = 'txt-len'
        c.mark(L)
        c.mov(11, 0)
        c.mark(L + 'next')
        c.branch(L + 'done', 'zero', 10)
        c.emit(0x3840152C)                                           # ldrb w12, [x9], #1
        c.emit(lsr_i(12, 12, 6)); c.cmp_i(12, 2)                     # 10xxxxxx: a continuation
        c.branch(L + 'cont', 'cond', EQ)
        c.immediate(11, 11, 1)
        c.mark(L + 'cont')
        c.immediate(10, 10, 1, True)
        c.branch(L + 'next')
        c.mark(L + 'done')
        c.mov_r(9, 11); c.emit(RET)

        # txt-parse: dec(Dec, text x9, x10): an optional '-' and one or more decimal digits, else the
        # failure !Parse; a well-formed value beyond int64 is 'beyond' (after the whole text is checked).
        L = 'txt-parse'
        c.mark(L)
        c.mov_r(11, 10); c.mov_r(10, 9)
        c.branch(self.failure('Parse'), 'zero', 11)                  # "": !Parse
        c.mov(12, 0); c.mov(13, 0); c.mov(14, 0); c.mov(15, 10); c.mov(17, 0)
        c.emit(0x39400149)                                           # ldrb w9, [x10]
        c.cmp_i(9, 45); c.branch(L + 'digit', 'cond', NE)            # '-'
        c.mov(12, 1); c.mov(13, 1)
        c.cmp_i(11, 1); c.branch(self.failure('Parse'), 'cond', EQ)  # "-" alone
        c.mark(L + 'digit')                                          # x14 = -(the value so far)
        c.emit(0x38606800 | (13 << 16) | (10 << 5) | 9)              # ldrb w9, [x10, x13]
        c.immediate(9, 9, 48, subtract=True)
        c.cmp_i(9, 9); c.branch(self.failure('Parse'), 'cond', HI)   # not a digit
        c.branch(L + 'next', 'nonzero', 17)                          # beyond int64 already: syntax only
        c.rrr(SMULH, 16, 14, 15); c.rrr(MUL, 14, 14, 15)
        c.emit(0xEB80FC1F | (14 << 16) | (16 << 5))                  # cmp x16, x14, asr #63
        c.branch(L + 'over', 'cond', NE)
        c.rrr(SUBS, 14, 14, 9); c.branch(L + 'next', 'cond', VC)
        c.mark(L + 'over')
        c.mov(17, 1)
        c.mark(L + 'next')
        c.immediate(13, 13, 1)
        c.cmp(13, 11); c.branch(L + 'digit', 'cond', LO)
        c.branch('beyond', 'nonzero', 17)
        c.branch(L + 'neg', 'nonzero', 12)
        c.rrr(SUBS, 14, 31, 14); c.branch('beyond', 'cond', VS)      # negs x14, x14
        c.mark(L + 'neg')
        c.mov_r(9, 14); c.emit(RET)

        # txt-line: @In.line, the bytes before the next newline (a final "\r" dropped) or the end of
        # input, read one at a time so later lines stay unread. No line at all: the failure !Empty;
        # bytes that are not UTF-8: !Parse; a read error or a line of LINE_MAX bytes: 'beyond'.
        # Out x9, x10. Keeps x0..x8.
        L = 'txt-line'
        c.mark(L)
        c.sp_sub(80)
        for q in range(0, 8, 2):
            c.emit(0xA9000000 | (((8 * q) // 8) << 15) | ((q + 1) << 10) | (31 << 5) | q)
        c.str_(8, 64); c.str_(30, 72)
        c.mov(17, LINE_MAX)
        take(L + '-', 17)                                            # x14: room for the longest line
        c.mov(13, 0)
        c.mark(L + 'read')
        c.mov(0, 0); c.rrr(ADD, 1, 14, 13); c.mov(2, 1); c.mov(8, 63); c.svc()   # read(0, x1, 1)
        c.mov(9, (1 << 64) - 4)
        c.cmp(0, 9); c.branch(L + 'read', 'cond', EQ)               # EINTR: again
        c.cmp_i(0, 1); c.branch(L + 'end', 'cond', NE)
        c.emit(0x38606800 | (13 << 16) | (14 << 5) | 9)              # ldrb w9, [x14, x13]
        c.cmp_i(9, 10); c.branch(L + 'eol', 'cond', EQ)
        c.immediate(13, 13, 1)
        c.mov(9, LINE_MAX); c.cmp(13, 9); c.branch('beyond', 'cond', HS)
        c.branch(L + 'read')
        c.mark(L + 'end')
        c.cmp_i(0, 0); c.branch('beyond', 'cond', NE)                # a read error
        c.branch(self.failure('Empty'), 'zero', 13)                  # no line at all: !Empty
        c.branch(L + 'got')
        c.mark(L + 'eol')                                            # "\r\n" ends a line as "\n" does
        c.branch(L + 'got', 'zero', 13)
        c.immediate(12, 13, 1, subtract=True)
        c.emit(0x38606800 | (12 << 16) | (14 << 5) | 9)              # ldrb w9, [x14, x12]
        c.cmp_i(9, 13); c.branch(L + 'got', 'cond', NE)
        c.mov_r(13, 12)
        c.mark(L + 'got')
        c.immediate(15, 13, 7); c.emit(0x927DF1EF)                   # keep only the line's bytes
        c.rrr(ADD, 15, 14, 15); c.stur(15, TXT_TOP, FLOOR)
        # UTF-8: each lead byte, its second byte's range, then 80..BF continuations
        c.mov_r(16, 14); c.rrr(ADD, 17, 14, 13)
        c.mark(L + 'char')
        c.cmp(16, 17); c.branch(L + 'valid', 'cond', HS)
        c.emit(0x38401609)                                           # ldrb w9, [x16], #1
        c.cmp_i(9, 0x80); c.branch(L + 'char', 'cond', LO)
        c.cmp_i(9, 0xC2); c.branch(self.failure('Parse'), 'cond', LO)
        c.mov(10, 0x80); c.mov(11, 0xBF); c.mov(12, 0)
        c.cmp_i(9, 0xE0); c.branch(L + 'second', 'cond', LO)
        c.mov(12, 1)
        c.cmp_i(9, 0xF0); c.branch(L + 'three', 'cond', LO)
        c.cmp_i(9, 0xF5); c.branch(self.failure('Parse'), 'cond', HS)
        c.mov(12, 2)
        c.mov(15, 0x90); c.cmp_i(9, 0xF0); c.csel(10, 15, 10, EQ)
        c.mov(15, 0x8F); c.cmp_i(9, 0xF4); c.csel(11, 15, 11, EQ)
        c.branch(L + 'second')
        c.mark(L + 'three')
        c.mov(15, 0xA0); c.cmp_i(9, 0xE0); c.csel(10, 15, 10, EQ)
        c.mov(15, 0x9F); c.cmp_i(9, 0xED); c.csel(11, 15, 11, EQ)
        c.mark(L + 'second')
        c.cmp(16, 17); c.branch(self.failure('Parse'), 'cond', HS)
        c.emit(0x38401609)
        c.cmp(9, 10); c.branch(self.failure('Parse'), 'cond', LO)
        c.cmp(9, 11); c.branch(self.failure('Parse'), 'cond', HI)
        c.mark(L + 'cont')
        c.branch(L + 'char', 'zero', 12)
        c.cmp(16, 17); c.branch(self.failure('Parse'), 'cond', HS)
        c.emit(0x38401609)
        c.cmp_i(9, 0x80); c.branch(self.failure('Parse'), 'cond', LO)
        c.cmp_i(9, 0xBF); c.branch(self.failure('Parse'), 'cond', HI)
        c.immediate(12, 12, 1, True)
        c.branch(L + 'cont')
        c.mark(L + 'valid')
        c.mov_r(9, 14); c.mov_r(10, 13)
        for q in range(0, 8, 2):
            c.emit(0xA9400000 | (((8 * q) // 8) << 15) | ((q + 1) << 10) | (31 << 5) | q)
        c.ldr(8, 64); c.ldr(30, 72)
        c.sp_add(80)
        c.emit(RET)

        # txt-out: >Out of the text x9, x10. Keeps x0..x8.
        L = 'txt-out'
        c.mark(L)
        c.sp_sub(80)
        for q in range(0, 8, 2):
            c.emit(0xA9000000 | (((8 * q) // 8) << 15) | ((q + 1) << 10) | (31 << 5) | q)
        c.str_(8, 64)
        c.mov_r(1, 9); c.mov_r(2, 10)
        self.write(1)
        for q in range(0, 8, 2):
            c.emit(0xA9400000 | (((8 * q) // 8) << 15) | ((q + 1) << 10) | (31 << 5) | q)
        c.ldr(8, 64)
        c.sp_add(80)
        c.emit(RET)

    def text(self, fn, n, a):
        """Text in a function: a value is two words, the bytes' address and their length."""
        c, S = self.c, fn.slots
        if n == 'LTXT':
            raw = self.consts[a[1]]
            raw = raw.encode() if isinstance(raw, str) else raw
            c.address(9, raw); c.mov(10, len(raw))
        elif n == 'ENC' and a[1] == F.ENC_DEC:
            c.mov_r(9, self.src(fn, S[a[2]][0], 9))
            self.text_call('txt-dec')
        elif n == 'ENC':                        # BoolText: "true" or "false", the program's own bytes
            need(a[1] == F.ENC_BOOLTEXT and fn.K[a[2]] == F.B, f'{fn.name}: enc form {a[1]}')
            b = self.src(fn, S[a[2]][0], 11)
            c.address(9, b'true'); c.address(10, b'false')
            c.mov(12, 4); c.mov(13, 5)
            c.cmp_i(b, 0)
            c.csel(9, 9, 10, NE); c.csel(10, 12, 13, NE)
        elif n in ('CAT', 'EQ'):
            for slot, reg in zip(S[a[1]] + S[a[2]], (9, 10, 11, 12)):
                c.mov_r(reg, self.src(fn, slot, reg))
            self.text_call('txt-cat' if n == 'CAT' else 'txt-eq')
            if n == 'EQ':
                self.commit(fn, S[a[0]][0], 9)
                return
        elif n in ('LEN', 'DEC'):               # code points; dec(Dec, text)
            src = a[1] if n == 'LEN' else a[2]
            for slot, reg in zip(S[src], (9, 10)):
                c.mov_r(reg, self.src(fn, slot, reg))
            self.text_call('txt-len' if n == 'LEN' else 'txt-parse')
            self.commit(fn, S[a[0]][0], 9)
            return
        elif n == 'INLINE':
            self.text_call('txt-line')
        else:                                   # OUT
            for slot, reg in zip(S[a[0]], (9, 10)):
                c.mov_r(reg, self.src(fn, slot, reg))
            self.text_call('txt-out')
            return
        self.commit(fn, S[a[0]][0], 9)
        self.commit(fn, S[a[0]][1], 10)

    def range_check(self, reg, rng):
        """Bail unless lo <= reg <= hi (an entry argument outside the range the facts assume)."""
        c = self.c
        lo, hi = rng
        if lo > F.INT64_MIN:
            c.mov(16, lo); c.cmp(reg, 16); c.branch('beyond', 'cond', LT)
        if hi < F.INT64_MAX:
            c.mov(16, hi); c.cmp(reg, 16); c.branch('beyond', 'cond', GT)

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

    def try_landing(self):
        """'fail', with the failure's code in x0: to the innermost try call's landing if there is one
        (its record gives back x19..x27, x29 and sp as they were at the call, and the record before
        it becomes the innermost), else the program stops with exit 1. 'fail-<code>' set x0 first;
        'fail-0' (a failure no AXIOM code can match) stops at once."""
        c = self.c
        for code in sorted(self.fail_codes):
            c.mark(f'fail-{code}')
            if code == 0:
                c.branch('fail-exit')
            else:
                c.mov(0, code)
                c.branch('fail')
        c.mark('fail')
        c.ldur(9, TRY, FLOOR)
        c.branch('fail-exit', 'zero', 9)
        for q, (t1, t2) in enumerate(((19, 20), (21, 22), (23, 24), (25, 26), (27, 29))):
            c.pair(t1, t2, 9, 16 * q, load=True)
        c.pair(10, 11, 9, 80, load=True)
        c.ldr(12, 96, base=9)
        c.stur(11, TRY, FLOOR)
        c.emit(0x91000000 | (10 << 5) | 31)          # mov sp, x10
        c.emit(0xD61F0000 | (12 << 5))                # br x12

    def try_call(self, fn, landing):
        """Before a try call: its record (in fn's frame at try_at) becomes the innermost."""
        c = self.c
        c.immediate(9, fn.base, fn.try_at)
        for q, (t1, t2) in enumerate(((19, 20), (21, 22), (23, 24), (25, 26), (27, 29))):
            c.pair(t1, t2, 9, 16 * q, load=False)
        c.emit(0x910003E0 | 10)                       # mov x10, sp
        c.ldur(11, TRY, FLOOR)
        c.pair(10, 11, 9, 80, load=False)
        c.adr(12, landing)
        c.str_(12, 96, base=9)
        c.stur(9, TRY, FLOOR)

    def try_return(self, fn):
        """After a try call that returned: the record before it is the innermost again."""
        c = self.c
        c.immediate(9, fn.base, fn.try_at)
        c.ldr(11, 88, base=9)
        c.stur(11, TRY, FLOOR)

    def exits(self):
        c = self.c
        self.heap_grow()
        self.rational_routines()
        self.text_routines()
        self.reclaim()
        if self.stats:
            self.mem_report()
        self.try_landing()
        for label, text, code in (('fail-exit', b'axiom: failure (an AXIOM failure was raised)\n', FAIL_EXIT),
                                  ('beyond', b'axiom: the exact result is beyond this native realization '
                                             b'(int64, native stack)\n', BEYOND_EXIT),
                                  ('io-error', b'', FAIL_EXIT)):
            c.mark(label)
            if text:
                c.address(1, text); c.mov(2, len(text))
                self.write(2)
            c.mov(0, code); c.mov(8, 94); c.svc()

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
            self.early_exit(fn)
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
        known = getattr(fn, 'known_test', None)
        if known and (known[0] in targets or known[0] + 1 in targets):
            known = None
        if known and known[1] and known[2] > known[0] + 1 and not any(j in targets for j in range(known[0] + 2, known[2])):
            fn.skip |= set(range(known[0] + 2, known[2]))   # the exit's side, reached only through the test: gone
            known = (known[0], False, known[2])
        for k, ins in enumerate(code):
            if k in targets:
                c.mark(self.jump(fn, k))
            if known and k == known[0]:
                continue                                  # the entry's test (early_exit), outcome known
            if known and k == known[0] + 1:
                if known[1]:
                    c.branch(self.jump(fn, known[2]))
                continue
            n, a = ins.name, ins.a
            carry = n == 'MOVE' and a[0] in fn.flag and a[1] in fn.flag
            if not carry:
                for r in dict.fromkeys(L.reads(ins)):
                    if r in fn.flag:
                        c.branch(self.failure(0), 'zero', self.src(fn, fn.flag[r], 9))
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

    def early_exit(self, fn):
        """A function that starts by comparing a parameter with a literal and on one side returns a
        parameter or a literal at once (a recursion's base case: n < 2 ? n) does that test first, on
        the argument registers, before it makes its frame: that path then costs a compare, a branch,
        a move and the return. The body repeats the test (it is the same code as before)."""
        code, S, K = fn.code, fn.slots, fn.K
        if fn.loopstack or fn.low.resume or fn.flag or len(fn.params) > 8:
            return
        argpos = {}
        for r in fn.low.param_regs:
            if len(S[r]) == 1 and K.get(r) in (F.I, F.B):
                argpos[r] = fn.params.index(S[r][0])
        consts = {}
        k = 0
        while k < len(code) and code[k].name in ('LINT', 'LBOOL') and code[k].a[0] not in argpos:
            consts[code[k].a[0]] = int(code[k].a[1])
            k += 1
        if k + 1 >= len(code) or code[k].name not in ('LT', 'LE', 'EQ') or code[k + 1].name not in ('JF', 'JT'):
            return
        cmp, jmp = code[k], code[k + 1]
        b, x, y = cmp.a
        if jmp.a[0] != b or b in argpos or not ({x, y} <= set(argpos) | set(consts)) or not ({x, y} & set(argpos)):
            return
        cond = {'LT': LT, 'LE': LE, 'EQ': EQ}[cmp.name]
        if x not in argpos:                               # k < p is p > k
            x, y, cond = y, x, {LT: GT, LE: GE, EQ: EQ}[cond]
        if y in consts and not (F.INT64_MIN <= consts[y] <= F.INT64_MAX):
            return

        def value(at):
            """What the path from `at` returns, if it only moves parameters and literals: ('p', i) |
            ('k', v), else None."""
            known = dict(consts)
            env = {}
            for _ in range(8):
                if at >= len(code):
                    return None
                i = code[at]
                if i.name in ('LINT', 'LBOOL') and i.a[0] not in argpos:
                    known[i.a[0]] = int(i.a[1]); env.pop(i.a[0], None); at += 1
                elif i.name == 'MOVE' and i.a[0] not in argpos and len(S[i.a[0]]) == 1:
                    src = i.a[1]
                    if src in env:
                        env[i.a[0]] = env[src]
                    elif src in argpos:
                        env[i.a[0]] = ('p', argpos[src])
                    elif src in known:
                        env[i.a[0]] = ('k', known[src])
                    else:
                        return None
                    at += 1
                elif i.name == 'JMP':
                    at = i.a[0]
                elif i.name == 'RET':
                    rs = i.a[0]
                    if len(rs) != 1 or len(S[rs[0]]) != 1:
                        return None
                    r = rs[0]
                    if r in env:
                        return env[r]
                    if r in argpos:
                        return ('p', argpos[r])
                    if r in known and F.INT64_MIN <= known[r] <= F.INT64_MAX:
                        return ('k', known[r])
                    return None
                else:
                    return None
            return None
        # the side of the jump that returns at once
        taken, fall = jmp.a[1], k + 2
        exit_on_true = None
        for side, where in ((jmp.name == 'JT', taken), (jmp.name != 'JT', fall)):
            v = value(where)
            if v is not None:
                exit_on_true, out = side, v
                break
        if exit_on_true is None:
            return
        c = self.c
        inverse = {LT: GE, LE: GT, EQ: NE, GT: LE, GE: LT}
        xr = argpos[x]
        if y in argpos:
            c.cmp(xr, argpos[y])
        elif 0 <= consts[y] < 4096:
            c.cmp_i(xr, consts[y])
        else:
            c.mov(9, consts[y]); c.cmp(xr, 9)
        body = self.label('frame')
        c.branch(body, 'cond', inverse[cond] if exit_on_true else cond)
        # the body starts with the same test, whose outcome is now known: it is left out there when
        # nothing else reaches it and the jump is its only reader
        reads = sum(1 for i in code for r in L.reads(i) if r == b)
        fn.known_test = None
        if reads == 1 and b not in fn.flag:
            fn.known_test = (k, (jmp.name == 'JT') != exit_on_true, jmp.a[1])
        if out[0] == 'p':
            c.mov_r(0, out[1])
        else:
            c.mov(0, out[1])
        c.emit(0xD65F03C0)                                # ret
        c.mark(body)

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
            return self.failure(i.a[0])
        if i.name == 'JMP':
            return self.jump(fn, i.a[0])
        return None

    def jump(self, fn, k):
        return f'f{fn.f.index}-{self.resolve(fn, k)}'

    def instruction(self, fn, k, ins):
        c, f, S, K = self.c, fn.f, fn.slots, fn.K
        n, a, safe = ins.name, ins.a, ins.safe
        if n in L.QOPS:
            self.rational(fn, n, a)
            return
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
        elif n == 'EQ' and K[a[1]] == F.TXT:
            self.text(fn, n, a)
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
        elif n == 'REF':                        # one more reference (lowering.ownership)
            p = self.src(fn, S[a[0]][0], 12)
            c.ldur(17, -24, p); c.immediate(17, 17, 1); c.stur(17, -24, p)
        elif n == 'UNREF':                      # one reference fewer; the last frees the object
            p = self.src(fn, S[a[0]][0], 12)
            self.drop(p)
        elif n == 'SLOTS':                      # an inlined closure's captures as parameters
            self.copy(fn, S[a[0]], S[a[1]][a[2]:a[2] + len(S[a[0]])])
        elif n == 'IDXC':                       # an index read only for its check (lowering.prove_bounds)
            i = self.src(fn, S[a[1]][0], 10)
            if K[a[0]] in (F.TAB, F.SEQK):
                c.ldur(13, -16, self.src(fn, S[a[0]][0], 12)); m = 13
            else:
                m = self.src(fn, S[a[0]][1 if K[a[0]] == F.STK else 2], 13)
            c.cmp(i, m); c.branch(self.failure('Oob'), 'cond', HS)             # !Oob
        elif n in ('LTXT', 'ENC', 'OUT', 'DEC', 'INLINE') or (n in ('CAT', 'EQ', 'LEN') and K[a[1]] == F.TXT):
            self.text(fn, n, a)
        elif n in ('SEQ', 'CAT', 'LEN', 'IDX', 'IDXU', 'RANGE', 'PUSH', 'SETX'):
            self.sequence(fn, k, n, a)
        elif n == 'GPU':
            self.gpu(fn, a)
        elif n == 'GPUGET':
            h = self.src(fn, S[a[1]][0], 9)
            i = self.src(fn, S[a[2]][0], 10)
            d = self.dst(fn, S[a[0]][0], 11)
            c.emit((0xF8607800 if a[3] == 64 else 0xB8A07800) | (i << 16) | (h << 5) | d)   # ldr / ldrsw, scaled
            self.commit(fn, S[a[0]][0], d)
        elif n == 'TRYOK':                      # ok: the try call before returned; on its landing, false
            done = self.label('tried')
            for slot, value in ((S[a[0]][0], 1), (S[a[1]][0], None)):
                if value is not None and fn.home[slot][1] is not None:
                    c.mov(9, value); self.commit(fn, slot, 9)
            c.branch(done)
            c.mark(fn.landing)                  # x0: the failure's code
            if fn.home[S[a[1]][0]][1] is not None:
                self.commit(fn, S[a[1]][0], 0)
            if fn.home[S[a[0]][0]][1] is not None:
                self.commit(fn, S[a[0]][0], 31)  # xzr
            c.mark(done)
        elif n == 'CALLF':
            target = a[1]
            mine = target == fn.f.index and fn.inv
            if len(a) > 3:                      # a try call: a failure inside lands at the TRYOK after it
                need(self.trap and fn.try_at is not None, f'{fn.name}: a try call needs a Linux executable')
                fn.landing = self.label('landing')
                self.try_call(fn, fn.landing)
            args = [s for r in (fn.call_regs(ins) if mine else a[2]) for s in S[r]]
            g = self.funcs[target]
            need(len(args) == len(g.params if mine else g.all_params), f'{fn.name}: call of {g.name} with {len(args)} values')
            self.parallel(fn, [(('r', i) if i < 8 else ('o', 8 * (i - 8)), self.where(fn, s))
                               for i, s in enumerate(args)])
            c.bl(f'f{target}-self' if mine else f'f{target}')
            if len(a) > 3:
                self.try_return(fn)
            self.parallel(fn, [(self.where(fn, s), ('r', i)) for i, s in enumerate(x for r in a[0] for x in S[r])])
        elif n == 'APP':                        # an app call: the platform's code, called like a function
            self.parallel(fn, [(('r', q), self.where(fn, s)) for q, s in enumerate(x for r in a[2] for x in S[r])])
            c.bl('ext:' + APP_LABEL[a[1]])
            self.parallel(fn, [(self.where(fn, s), ('r', 0)) for s in (x for r in a[0] for x in S[r])])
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
            if fn.lr == 0 and fn.frame < 256:
                c.emit(0xF8400400 | (fn.frame << 12) | (31 << 5) | 30)   # ldr x30, [sp], #frame: the return address and the frame at once
            else:
                c.ldr(30, fn.lr)
                c.sp_add(fn.frame)
            c.emit(0xD65F03C0)
        elif n == 'FAIL':
            c.branch(self.failure(a[0]))
        elif n == 'RAISE':                      # a failure no arm matched: on to the next try call
            c.mov_r(0, self.src(fn, S[a[0]][0], 9))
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

    def alloc(self, words_reg, words=None, loaded=False, grow=False):
        """x16 = a new object with room for x[words_reg] cells (or `words`, a literal), placed wherever
        memory is free, as the engine places its objects: its capacity is the power of two 2^c >= the
        cells wanted (at least 4), and it comes from the free list of size class c, or else from the
        unused part of the current memory chunk, or else from a new chunk (heap-grow). Count 1,
        capacity set; the caller writes the length. Leaves x[words_reg]; uses x9, x15, x17.
        More than the interpreter's largest sequence: exit 3. `grow`: a list outgrowing its object gets
        room for twice its cells, so the lists made from it next (the same prefix, longer) fit."""
        c = self.c
        L = self.label('new')
        if words is not None:
            c.mov(words_reg, words)
        c.mov(9, MAX_RANGE); c.cmp(words_reg, 9); c.branch('beyond', 'cond', HI)
        want = words_reg
        if grow:
            c.rrr(ADD, 9, words_reg, words_reg); want = 9
        c.mov(15, 4)
        c.cmp_i(want, 4); c.branch(L + 'cap', 'cond', LS)
        c.immediate(17, want, 1, True)                               # sub x17, n, #1
        c.emit(0xDAC01000 | (17 << 5) | 17)                          # clz x17, x17
        c.mov(9, 64); c.rrr(SUB, 17, 9, 17)                          # bits of n - 1
        c.mov(15, 1); c.rrr(LSLV, 15, 15, 17)                        # capacity 2^bits
        c.mark(L + 'cap')
        self.size_class(15, 17)                                       # x17 = &free[class]
        c.ldr(16, 0, base=17)
        c.branch(L + 'fresh', 'zero', 16)
        c.ldur(9, -24, 16); c.str_(9, 0, base=17)                    # unlink: the next free object
        self.stat(W_REUSED)
        c.branch(L + 'got')
        c.mark(L + 'fresh')
        c.ldur(16, TOP, FLOOR)
        c.emit(ADD | (15 << 16) | (3 << 10) | (16 << 5) | 17)        # x17 = top + 8 * capacity
        c.immediate(17, 17, 24)
        c.ldur(9, LIMIT, FLOOR)
        c.cmp(17, 9); c.branch(L + 'fits', 'cond', LS)
        c.mov_r(9, 30); c.bl('heap-grow'); c.mov_r(30, 9)             # a new chunk (keeps x10..x17)
        c.branch(L + 'fresh')
        c.mark(L + 'fits')
        self.stat(W_FRESH); self.stat(W_FRESH_BYTES, plus=17, minus=16)
        c.stur(17, TOP, FLOOR)
        c.immediate(16, 16, 24)
        c.mark(L + 'got')
        c.mov(9, 1); c.stur(9, -24, 16)                              # one reference: its maker's
        c.stur(15, -8, 16)
        if self.stats:
            c.mov(17, 24); c.emit(ADD | (15 << 16) | (3 << 10) | (17 << 5) | 17)   # x17 = 24 + 8 * capacity
            self.stat(W_LIVE, plus=17, peak=True)

    def size_class(self, cap, d):
        """x[d] = the address of the free list head of capacity x[cap] (a power of two)."""
        c = self.c
        c.emit(0xDAC01000 | (cap << 5) | d)                          # clz d, cap
        c.mov(9, 63); c.rrr(SUB, d, 9, d)                            # log2(capacity)
        c.immediate(9, FLOOR, FREE, True)                            # x9 = x28 - FREE
        c.emit(ADD | (d << 16) | (3 << 10) | (9 << 5) | d)           # d = x9 + 8 * class

    def drop(self, p, keep=None):
        """One reference of the object at x[p] goes; the last one frees it: the object joins the free
        list of its size class (its cells are not read again: every reader held a reference). Uses
        x9, x15, x17."""
        c = self.c
        L = self.label('dec')
        c.ldur(17, -24, p)
        c.emit(0xF1000400 | (17 << 5) | 17)                          # subs x17, x17, #1
        c.stur(17, -24, p)
        c.branch(L + 'kept', 'cond', NE)
        c.ldur(15, -8, p)
        self.size_class(15, 17)
        c.ldr(15, 0, base=17)
        c.stur(15, -24, p)                                            # link: the previous first free one
        c.str_(p, 0, base=17)
        if self.stats:
            self.stat(W_FREED)
            c.ldur(17, -8, p); c.emit(0xD37DF231)                     # lsl x17, x17, #3
            c.immediate(17, 17, 24)
            self.stat(W_LIVE, minus=17)
        # a large object gives its pages back: itself when larger than RECLAIM_KEEP_CELLS, else the
        # one it now lies on (the previous newest free one of its size, idle longer); once per free
        c.ldur(17, -8, p); c.mov(9, RECLAIM_CELLS); c.cmp(17, 9); c.branch(L + 'kept', 'cond', LO)
        c.mov(9, RECLAIM_KEEP_CELLS); c.cmp(17, 9); c.branch(L + 'older', 'cond', LS)
        c.mov_r(15, p); c.branch(L + 'give')
        c.mark(L + 'older')
        c.branch(L + 'kept', 'zero', 15)
        c.mark(L + 'give')
        c.ldur(17, -16, 15); c.cmp_i(17, 0); c.branch(L + 'kept', 'cond', LT)   # given back already
        c.mov_r(9, 30); c.bl('reclaim'); c.mov_r(30, 9)
        c.mark(L + 'kept')

    def heap_grow(self):
        """A new memory chunk: x15 = the capacity wanted. Asks the system for max(CHUNK_BYTES, the
        object) more bytes anywhere (mmap), and makes it the current chunk. Keeps every register but
        x16 and x17 (x0..x8 saved around the call). No memory: exit 3."""
        c = self.c
        c.mark('heap-grow')
        c.sp_sub(80)
        for q in range(0, 8, 2):
            c.emit(0xA9000000 | (((8 * q) // 8) << 15) | ((q + 1) << 10) | (31 << 5) | q)   # stp xq, xq+1, [sp, #8q]
        c.str_(8, 64)
        c.mov(1, 24); c.emit(ADD | (15 << 16) | (3 << 10) | (1 << 5) | 1)   # x1 = 24 + 8 * capacity
        c.mov(17, CHUNK_BYTES); c.cmp(1, 17); c.csel(1, 1, 17, HI)          # at least a chunk
        c.mov_r(16, 1)
        c.mov(0, 0); c.mov(2, 3); c.mov(3, 0x22 | 0x4000); c.mov(4, (1 << 64) - 1); c.mov(5, 0)
        c.mov(8, 222); c.svc()                                              # mmap
        c.mov(17, (1 << 64) - 4096); c.cmp(0, 17); c.branch('beyond', 'cond', HS)
        if self.stats:                    # the old chunk's unused tail, the new chunk (x0..x8 are saved)
            L = self.label('grow')
            c.mov(5, STATS_AT); c.rrr(SUB, 5, FLOOR, 5)
            c.ldur(1, TOP, FLOOR); c.ldur(2, LIMIT, FLOOR)
            c.cmp(2, 1); c.branch(L + 'tail', 'cond', LS)
            c.rrr(SUB, 3, 2, 1); c.ldr(4, 8 * W_TAIL, base=5); c.rrr(ADD, 4, 4, 3); c.str_(4, 8 * W_TAIL, base=5)
            c.mark(L + 'tail')
            c.ldr(4, 8 * W_MAPPED, base=5); c.rrr(ADD, 4, 4, 16); c.str_(4, 8 * W_MAPPED, base=5)
            c.ldr(4, 8 * W_CHUNKS, base=5)
            c.cmp_i(4, STATS_TABLE); c.branch(L + 'full', 'cond', HS)
            c.emit(ADD | (4 << 16) | (4 << 10) | (5 << 5) | 3)            # x3 = report + 16 * chunk
            c.str_(0, 8 * W_TABLE, base=3); c.str_(16, 8 * W_TABLE + 8, base=3)
            c.mark(L + 'full')
            c.immediate(4, 4, 1); c.str_(4, 8 * W_CHUNKS, base=5)
        c.stur(0, TOP, FLOOR)
        c.rrr(ADD, 16, 0, 16); c.stur(16, LIMIT, FLOOR)
        for q in range(0, 8, 2):
            c.emit(0xA9400000 | (((8 * q) // 8) << 15) | ((q + 1) << 10) | (31 << 5) | q)   # ldp
        c.ldr(8, 64)
        c.sp_add(80)
        c.emit(0xD65F03C0)

    def reclaim(self):
        """x15 = a free object of at least RECLAIM_CELLS cells: the system takes back the whole
        RECLAIM_ALIGN blocks inside its cells (madvise DONTNEED: they read 0 when touched again; the
        header and the address range stay), and its length word says so. Keeps every register but
        x15 and x17 (x9 holds the caller's return address)."""
        c = self.c
        L = 'reclaim-'
        sh = RECLAIM_ALIGN.bit_length() - 1
        c.mark('reclaim')
        c.sp_sub(32)
        c.emit(0xA9000000 | (1 << 10) | (31 << 5) | 0)                     # stp x0, x1, [sp]
        c.emit(0xA9000000 | (2 << 15) | (8 << 10) | (31 << 5) | 2)          # stp x2, x8, [sp, #16]
        c.ldur(17, -8, 15)
        c.emit(ADD | (17 << 16) | (3 << 10) | (15 << 5) | 1)               # x1 = the cells' end
        c.emit(lsr_i(1, 1, sh)); c.emit(lsl_i(1, 1, sh))                   # rounded down
        c.mov(17, RECLAIM_ALIGN - 1); c.rrr(ADD, 0, 15, 17)
        c.emit(lsr_i(0, 0, sh)); c.emit(lsl_i(0, 0, sh))                   # the cells' start, rounded up
        c.cmp(1, 0); c.branch(L + 'marked', 'cond', LS)                    # no whole block inside
        c.rrr(SUB, 1, 1, 0)
        c.mov(2, 4); c.mov(8, 233); c.svc()                                # madvise(MADV_DONTNEED)
        c.branch(L + 'marked', 'nonzero', 0)                               # refused: nothing given back
        self.stat(W_GIVEN); self.stat(W_GIVEN_BYTES, plus=1)
        c.mark(L + 'marked')
        c.mov(17, RECLAIMED & ((1 << 64) - 1)); c.stur(17, -16, 15)        # tried once per free
        c.emit(0xA9400000 | (1 << 10) | (31 << 5) | 0)                     # ldp x0, x1, [sp]
        c.emit(0xA9400000 | (2 << 15) | (8 << 10) | (31 << 5) | 2)          # ldp x2, x8, [sp, #16]
        c.sp_add(32)
        c.emit(0xD65F03C0)

    def mem_report(self):
        """Measurement builds: at a normal exit, the free lists counted, each chunk's resident pages
        (mincore, counted as 4 KiB pages), then the report's words written to file descriptor 3 (an
        error is ignored: no one asked for the report). Uses any register; returns to x30."""
        c = self.c
        L = 'mem-report-'
        B, R, I, N, CB, CL, VS, V = 20, 21, 22, 23, 24, 25, 26, 27
        c.mark('mem-report')
        c.mov(B, STATS_AT); c.rrr(SUB, B, FLOOR, B)
        c.ldur(1, TOP, FLOOR); c.str_(1, 8 * W_TOP, base=B)
        c.ldur(1, LIMIT, FLOOR); c.str_(1, 8 * W_LIMIT, base=B)
        c.immediate(6, FLOOR, FREE, True); c.mov(7, 0)
        c.mark(L + 'class')                                                  # each free list's length
        c.emit(ADD | (7 << 16) | (3 << 10) | (6 << 5) | 2); c.ldr(1, 0, base=2); c.mov(3, 0)
        c.mark(L + 'walk')
        c.branch(L + 'walked', 'zero', 1)
        c.immediate(3, 3, 1); c.ldur(1, -24, 1); c.branch(L + 'walk')
        c.mark(L + 'walked')
        c.emit(ADD | (7 << 16) | (3 << 10) | (B << 5) | 2); c.str_(3, 8 * W_FREE, base=2)
        c.immediate(7, 7, 1); c.cmp_i(7, 64); c.branch(L + 'class', 'cond', LO)
        c.mov(I, 0); c.mov(R, 0)
        c.ldr(N, 8 * W_CHUNKS, base=B); c.mov(9, STATS_TABLE); c.cmp(N, 9); c.csel(N, N, 9, LS)
        c.mark(L + 'chunk')                                                  # each chunk's resident pages
        c.cmp(I, N); c.branch(L + 'chunks', 'cond', HS)
        c.emit(ADD | (I << 16) | (4 << 10) | (B << 5) | 2)
        c.ldr(CB, 8 * W_TABLE, base=2); c.ldr(CL, 8 * W_TABLE + 8, base=2)
        c.mov(9, 4095); c.rrr(ADD, VS, CL, 9); c.emit(lsr_i(VS, VS, 12))      # one byte per page
        c.mov(0, 0); c.mov_r(1, VS); c.mov(2, 3); c.mov(3, 0x22); c.mov(4, (1 << 64) - 1); c.mov(5, 0)
        c.mov(8, 222); c.svc()                                               # mmap: the page vector
        c.mov(9, (1 << 64) - 4096); c.cmp(0, 9); c.branch(L + 'next', 'cond', HS)
        c.mov_r(V, 0)
        c.mov_r(0, CB); c.mov_r(1, CL); c.mov_r(2, V); c.mov(8, 232); c.svc()   # mincore
        c.branch(L + 'free', 'nonzero', 0)
        c.mov(3, 0)
        c.mark(L + 'page')
        c.cmp(3, VS); c.branch(L + 'free', 'cond', HS)
        c.emit(0x38606800 | (3 << 16) | (V << 5) | 1)                         # ldrb w1, [V, x3]
        c.emit(0x92400021)                                                   # and x1, x1, #1
        c.rrr(ADD, R, R, 1); c.immediate(3, 3, 1); c.branch(L + 'page')
        c.mark(L + 'free')
        c.mov_r(0, V); c.mov_r(1, VS); c.mov(8, 215); c.svc()                # munmap
        c.mark(L + 'next')
        c.immediate(I, I, 1); c.branch(L + 'chunk')
        c.mark(L + 'chunks')
        c.emit(lsl_i(R, R, 12)); c.str_(R, 8 * W_RESIDENT, base=B)
        c.mov(0, 3); c.mov_r(1, B); c.mov(2, 8 * STATS_WORDS); c.mov(8, 64); c.svc()   # write(3, ...)
        c.emit(0xD65F03C0)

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

    def copy_cells(self, dst, src, cnt, carry=17):
        """cnt words from [src] to [dst]; all three advance (cnt to 0); x[carry] carries each word."""
        c = self.c
        L = self.label('cp')
        c.branch(L + 'done', 'zero', cnt)
        c.mark(L + 'loop')
        c.emit(0xF8408400 | (src << 5) | carry)                          # ldr carry, [src], #8
        c.emit(0xF8008400 | (dst << 5) | carry)                          # str carry, [dst], #8
        c.emit(0xF1000400 | (cnt << 5) | cnt)                            # subs cnt, cnt, #1
        c.branch(L + 'loop', 'cond', NE)
        c.mark(L + 'done')

    def table(self, fn, k, n, a):
        """A table or sequence as one object: a pointer to its cells, with its reference count, length
        and capacity in the three words before them ([p-24], [p-16], [p-8]), so an index is one load.
        A write (PUSH, SETX) takes over the table's reference (lowering.ownership) and changes it in
        place when that is the only one (the engine's rule: count 1), or when the shared alias proof
        (lowering.from_bytecode, `safe`) shows no other reference can exist; otherwise it writes into a
        copy and drops the reference to the original. A full table moves to an object of the next size
        class and the old one is freed."""
        c, S, K = self.c, fn.slots, fn.K
        need(K[a[0]] in (F.TAB, F.STK) and (n == 'SEQ' or K[a[0]] == F.TAB), 'table result required')
        if n == 'SEQ':
            count = len(a[1])
            self.alloc(10, count)
            c.stur(10, -16, 16)
            for i, r in enumerate(a[1]):
                c.str_(self.src(fn, S[r][0], 9), 8 * i, base=16)
            self.commit(fn, S[a[0]][0], 16)
            if K[a[0]] == F.STK:
                self.commit(fn, S[a[0]][1], 10)
            return
        need(K[a[1]] == F.TAB, 'cannot modify borrowed sequence')
        safe = fn.code[k].safe
        label = self.label('table')
        c.mov_r(12, self.src(fn, S[a[1]][0], 12))
        c.ldur(13, -16, 12)
        if n == 'SETX':
            c.mov_r(11, self.src(fn, S[a[2]][0], 11))
            if not fn.code[k].mask:                       # mask: lowering.prove_bounds proved it in bounds
                c.cmp(11, 13); c.branch(self.failure('Oob'), 'cond', HS)       # !Oob
            if not safe:
                c.ldur(17, -24, 12); c.cmp_i(17, 1); c.branch(label + 'copy', 'cond', NE)
            c.mark(label + 'here')
        else:
            c.ldur(14, -8, 12)
            if not safe:
                c.ldur(17, -24, 12); c.cmp_i(17, 1); c.branch(label + 'copy', 'cond', NE)
            c.cmp(13, 14); c.branch(label + 'copy', 'cond', HS)               # full
            c.mov_r(11, 13)
            c.mark(label + 'here')
            c.immediate(13, 11, 1); c.stur(13, -16, 12)
        value = self.src(fn, S[a[2 if n == 'PUSH' else 3]][0], 9)
        c.emit(0xF8207800 | (11 << 16) | (12 << 5) | value)                  # str v, [p, i, lsl #3]
        self.commit(fn, S[a[0]][0], 12)
        c.branch(label + 'done')
        # a copy: a new object (the next size class when full), the cells, then the old reference goes
        c.mark(label + 'copy')
        if n == 'PUSH':
            c.mov(10, MAX_RANGE); c.cmp(13, 10); c.branch('beyond', 'cond', HS)
            c.immediate(10, 13, 1)
        else:
            c.mov_r(10, 13)
        self.alloc(10)
        c.stur(13, -16, 16)
        c.mov_r(14, 12)                                                    # the original
        c.mov_r(15, 16)
        c.mov_r(17, 12)
        c.mov_r(12, 16)                                                    # the copy
        c.mov_r(16, 13)
        self.copy_cells(15, 17, 16, carry=9)
        self.drop(14)
        if n == 'PUSH':
            c.mov_r(11, 13)
        c.branch(label + 'here')
        c.mark(label + 'done')

    def sequence(self, fn, k, n, a):
        c, S, K = self.c, fn.slots, fn.K
        if n in ('PUSH', 'SETX') or (n == 'SEQ' and K[a[0]] in (F.TAB, F.STK)):
            if not (n == 'SEQ' and k in fn.fused):     # [v...] made by the CAT that follows
                self.table(fn, k, n, a)
            return
        if n == 'SEQ':
            need(K[a[0]] == F.RNG, f'{fn.name}: sequence of kind {F.show(K[a[0]])}')
            for s_, v in zip(S[a[0]], (0, 1, 0)):      # [] where ranges flow: the empty range
                c.mov(9, v); self.commit(fn, s_, 9)
        elif n == 'CAT':
            # xs ++ ys takes over xs's reference (lowering.ownership) and only reads ys. Where xs ends at
            # its object's filled length and there is room, ys goes right after it in the same object
            # (lists sharing a prefix share the object; their cells never change); otherwise into a new
            # object, and the reference to xs's object goes (freeing it if it was the last).
            need(K[a[0]] == K[a[1]] == F.STK, f'{fn.name}: ++ of {F.show(K[a[1]])}')
            items = fn.code[k - 1].a[1] if k - 1 in fn.fused else None
            L = self.label('cat')
            c.mov_r(12, self.src(fn, S[a[1]][0], 12))
            c.mov_r(13, self.src(fn, S[a[1]][1], 13))
            if items is None:
                c.mov_r(14, self.src(fn, S[a[2]][0], 14))
                c.mov_r(11, self.src(fn, S[a[2]][1], 11))
                c.rrr(ADD, 10, 13, 11)                                     # the new length
            else:
                c.immediate(10, 13, len(items))
            if not fn.code[k].safe:
                # cells after xs may belong to a longer list still alive. `safe` (lowering.arena_marks)
                # proves no list made after xs is alive here, so those cells are free to write over.
                c.ldur(17, -16, 12); c.cmp(17, 13); c.branch(L + 'new', 'cond', NE)
            c.ldur(17, -8, 12); c.cmp(10, 17); c.branch(L + 'new', 'cond', HI)    # no room
            c.emit(ADD | (13 << 16) | (3 << 10) | (12 << 5) | 15)          # x15 = after xs's cells
            c.mov_r(16, 12)
            c.branch(L + 'tail')
            c.mark(L + 'new')
            self.alloc(10, grow=True)
            c.mov_r(15, 16)
            c.mov_r(9, 12)
            self.copy_cells(15, 9, 13)                                     # xs (x13 counts down)
            c.mark(L + 'tail')                                             # x15 = where ys goes, x16 = the object
            c.stur(10, -16, 16)                                            # filled
            if items is None:
                self.copy_cells(15, 14, 11)
            else:
                for i, r in enumerate(items):
                    c.str_(self.src(fn, S[r][0], 9), 8 * i, base=15)
            c.cmp(16, 12); c.branch(L + 'done', 'cond', EQ)               # the same object: xs's reference is the result's
            c.mov_r(14, 16)
            self.drop(12)
            c.mov_r(16, 14)
            c.mark(L + 'done')
            self.commit(fn, S[a[0]][0], 16)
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
                    c.cmp(i, 13); c.branch(self.failure('Oob'), 'cond', HS)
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
                    c.cmp(i, m); c.branch(self.failure('Oob'), 'cond', HS)  # !Oob
                c.emit(0xF8607800 | (i << 16) | (p << 5) | d)              # ldr d, [p, i, lsl #3]
            else:
                first, step = (self.src(fn, s, r) for s, r in zip(S[a[1]][:2], (12, 13)))
                if check:
                    count = self.src(fn, S[a[1]][2], 14)
                    c.cmp(i, count); c.branch(self.failure('Oob'), 'cond', HS)
                c.emit(0x9B000000 | (step << 16) | (first << 10) | (i << 5) | d)   # madd d, i, step, first
            self.commit(fn, S[a[0]][0], d)
        elif n == 'RANGE':
            lo, hi, st = (self.src(fn, S[r][0], q) for r, q in zip(a[1:4], (9, 10, 11)))
            L = self.label('range')
            c.cmp_i(st, 0); c.branch(self.failure('Range'), 'cond', LE)    # !Range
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

    def gpu(self, fn, a):
        """The GPU path of a site (core/gpu/host_arm64.py): gpu:block<k> gives the site's block in x17
        (0: no GPU memory, the CPU path); hand the range, count, captured values and lists to
        gpu:site<k> through it, then take ok and the value back. The host's routines keep every
        register but x16, x17 and x30 (gpu:block keeps x16 too, which holds x30 meanwhile)."""
        c, S, H = self.c, fn.slots, gpu_host
        ok, v, sid, xs, n, caps, tabs = a
        kx = fn.K.get(xs)
        need(kx in (F.RNG, F.TAB, F.SEQK, F.STK), f'{fn.name}: GPU site over {F.show(kx)}')
        L = self.label('gpu')
        c.mov_r(16, 30)
        c.bl(f'gpu:block{sid}')
        c.branch(L + 'none', 'zero', 17)
        c.str_(16, H.B_LR, base=17)
        # a range: its first value and step; a list: the address of its int64 cells (B_LO)
        src = [(S[xs][0], H.B_LO), (S[xs][1], H.B_STEP)] if kx == F.RNG else [(S[xs][0], H.B_LO)]
        for slot, off in src + [(S[n][0], H.B_N)] + \
                         [(S[r][0], H.B_CAPS + 8 * q) for q, r in enumerate(caps)]:
            r = self.src(fn, slot, 9)
            c.str_(r, off, base=17)
        for t, reg in enumerate(tabs):                    # captured lists: cells and length
            kt = fn.K.get(reg)
            need(kt in (F.TAB, F.SEQK, F.STK), f'{fn.name}: GPU reads a {F.show(kt)} by index')
            p = self.src(fn, S[reg][0], 9)
            c.str_(p, H.B_TAB + 8 * t, base=17)
            if kt == F.STK:
                m = self.src(fn, S[reg][1], 10)
            else:
                c.ldur(10, -16, p)
                m = 10
            c.str_(m, H.B_TLEN + 8 * t, base=17)
        c.bl(f'gpu:site{sid}')
        c.bl(f'gpu:block{sid}')
        c.ldr(30, H.B_LR, base=17)
        c.ldr(9, H.B_OK, base=17)
        c.ldr(10, H.B_VAL, base=17)
        c.branch(L + 'done')
        c.mark(L + 'none')
        c.mov_r(30, 16)
        c.mov(9, 0); c.mov(10, 0)
        c.mark(L + 'done')
        self.commit(fn, S[ok][0], 9)
        self.commit(fn, S[v][0], 10)

    def gpu_sites(self, data, library=False):
        """The loops that get a GPU path, numbered, on their functions (f.gpu_sites, read by
        lowering.Lowered.gpu_site), and the host for them."""
        chosen = []
        for r in gpu_kernel.plan(data, int64=True, profile=GPU_PROFILE):
            site = r.get('site')
            if site is None:
                continue
            be = r['breakeven'] if GPU_MIN is None else GPU_MIN
            if be is None or (GPU_MIN is None and not r['gpu']):
                continue
            f = self.by_index.get(site.func)
            if f is None or not f.ok:
                continue
            item_reg = f.ins[site.loop[0] + 2][2][0]          # IDX x xs i: a list's items must be integers
            if site.source[0] == 'list' and f.regkind.get(item_reg) != F.I:
                continue
            if any(f.regkind.get(r) not in (F.TAB, F.SEQK, F.STK) for r in site.tables):
                continue                                      # lists read by index: integer cells
            if site.kind == 'repeat' and f.regkind.get(site.state) not in (F.TAB, F.STK):
                continue                                      # the result is built where the state lives
            sid = len(chosen)
            chosen.append((site, r['spirv'], be))
            f.gpu_sites = getattr(f, 'gpu_sites', []) + [(sid, site)]
        self.host = gpu_host.Host([(s, spv) for s, spv, _ in chosen], [be for _, _, be in chosen],
                                  trace=GPU_TRACE, library=library) if chosen else None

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
        elif n in ('BAND', 'BOR', 'BXOR') and (xc is not None) != (yc is not None) and \
                logical_immediate(xc if xc is not None else yc):
            nf, immr, imms = logical_immediate(xc if xc is not None else yc)
            x = self.src(fn, S[a[2] if xc is not None else a[1]][0], 9)
            d = self.dst(fn, d_slot, 11)
            base = {'BAND': 0x92000000, 'BOR': 0xB2000000, 'BXOR': 0xD2000000}[n]
            c.emit(base | (nf << 22) | (immr << 16) | (imms << 10) | (x << 5) | d)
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
                c.cmp_i(x, 0); c.branch(self.failure('Range'), 'cond', LT)
                if n == 'ASU8':
                    c.cmp_i(x, 255); c.branch(self.failure('Range'), 'cond', GT)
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
            c.cmp_i(x, 0); c.branch(self.failure(0), 'cond', LT)        # the checker requires N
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
                c.rrr(SMULH, 12, x, y)                               # x and y read before d is set
                c.rrr(MUL, d, x, y)
                c.emit(0xEB00001F | (d << 16) | (12 << 5) | (2 << 22) | (63 << 10))   # cmp x12, d, asr #63
                c.branch('beyond', 'cond', NE)
        elif n in ('BAND', 'BOR', 'BXOR'):
            c.rrr({'BAND': AND, 'BOR': ORR, 'BXOR': EOR}[n], d, x, y)
        elif n in ('IDIV', 'MOD'):
            if not safe:
                c.branch(self.failure('Div0'), 'zero', y)            # !Div0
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
                c.cmp_i(y, 0); c.branch(self.failure(0), 'cond', LT)  # k not N (the checker requires N)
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
                c.cmp_i(y, 0); c.branch(self.failure(0), 'cond', LT)
            c.mov(12, 63)
            c.cmp(y, 12)
            c.csel(12, y, 12, LT)
            c.rrr(ASRV, d, x, 12)
        self.commit(fn, S[a[0]][0], d)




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


def elf(code, data, host=None):
    if host is not None:
        return dynamic_elf(code, data, host)
    size = direct.TEXT + len(code) + len(data)
    ident = b'\x7fELF' + bytes((2, 1, 1, 0, 0)) + b'\0' * 7
    entry = direct.BASE + direct.TEXT
    header = struct.pack('<16sHHIQQQIHHHHHH', ident, 2, 183, 1, entry, 64, 0, 0, 64, 56, 2, 0, 0, 0)
    load = struct.pack('<IIQQQQQQ', 1, 5, 0, direct.BASE, direct.BASE, size, size, 0x1000)
    stack = struct.pack('<IIQQQQQQ', 0x6474E551, 6, 0, 0, 0, 0, 0, 16)
    return (header + load + stack).ljust(direct.TEXT, b'\0') + code + data


def dynamic_elf(code, data, host):
    """The executable with a GPU host: the system's dynamic loader (PT_INTERP) fills two slots, dlopen
    and dlsym from libc, with which the host opens libvulkan.so.1 when a site first runs (no Vulkan:
    every site runs on the CPU). The code segment as before, then the read-only dynamic tables; the
    data segment at gpu_host.RW_BASE holds the Vulkan records, the kernels and the slots."""
    at = direct.BASE + direct.TEXT + len(code) + len(data)
    tables, interp, interp_len = host.dynamic_tables(at)
    rx = direct.TEXT + len(code) + len(data) + len(tables)
    rw = bytes(host.d.b)
    rw_off = (rx + 0xFFF) & ~0xFFF
    ident = b'\x7fELF' + bytes((2, 1, 1, 0, 0)) + b'\0' * 7
    ph = [(3, 4, interp - direct.BASE, interp, interp, interp_len, interp_len, 1),           # PT_INTERP
          (1, 5, 0, direct.BASE, direct.BASE, rx, rx, 0x1000),
          (1, 6, rw_off, gpu_host.RW_BASE, gpu_host.RW_BASE, len(rw), len(rw), 0x1000),
          (2, 6, rw_off + host.dynamic - gpu_host.RW_BASE, host.dynamic, host.dynamic, 256, 256, 8),
          (0x6474E551, 6, 0, 0, 0, 0, 0, 16)]
    need(64 + 56 * len(ph) <= direct.TEXT, 'program headers')
    header = struct.pack('<16sHHIQQQIHHHHHH', ident, 2, 183, 1, direct.BASE + direct.TEXT, 64, 0, 0, 64, 56,
                         len(ph), 0, 0, 0)
    phs = b''.join(struct.pack('<IIQQQQQQ', *p) for p in ph)
    image = (header + phs).ljust(direct.TEXT, b'\0') + code + data + tables
    return image.ljust(rw_off, b'\0') + rw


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
