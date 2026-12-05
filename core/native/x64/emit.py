"""x86-64 machine code for AXIOM's scalar native profile (core/native/android/direct.py ScalarCompiler).

ScalarCompiler is target-neutral: it calls the operations below, which the ARM64 emitter (direct.A64)
implements with ARM64 words and this class implements with x86-64 bytes. Same meaning, same faults:
every checked operation that faults on ARM64 faults here at the same call, and every result is the
same int64 (core/native/x64/test_parity.py runs both and compares call by call).

Registers. ScalarCompiler uses virtual registers; here they map onto the Win64 caller-saved set only
(rax rcx rdx r8 r9 r10 r11), so AXIOM code never touches a callee-saved register and the platform
layer may call any AXIOM function with the Win64 (or System V) convention without saving anything:
    0 rax (result)   1 rcx   2 rdx   3 r8   4 r9   5 r10   6 r11      call arguments 0..6
    9 r8   10 r9   11 r10   12 r11                                     operands / scratch
    31 rsp (frame base)
Arguments and operands share r8..r11; ScalarCompiler never holds both at once (arguments are loaded
from frame slots immediately before a call and saved to slots on entry). idiv uses rdx and shr uses
cl; neither is live there.

Conditions use the ARM64 numbering ScalarCompiler speaks (see COND); flags after cmp mean the same
signed/unsigned comparisons on both machines.

Frames. On entry rsp = 8 mod 16 (the return address is on the stack). frame_open reserves frame+8
bytes, so rsp is 16-byte aligned inside the function; slot offsets are those ScalarCompiler assigns
(slot 0, which holds LR on ARM64, is unused here). No callee-saved register is used and nothing is
pushed, so functions need no unwind codes beyond a fixed stack allocation.

Output. finish(base, labels) returns the code bytes for loading at address base; labels supplies
addresses outside the code (state, buffer, frame, iat:<name>, the platform's native_fault). Calls to
imports are `call [rip+iat:<name>]`. All references are rel32, so code and data must be within 2 GiB.
"""
import inspect
import struct

R = {0: 0, 1: 1, 2: 2, 3: 8, 4: 9, 5: 10, 6: 11, 9: 8, 10: 9, 11: 10, 12: 11, 31: 4}
RAX, RCX, RDX, RSP = 0, 1, 2, 4
# ARM64 condition number -> x86 condition code (low nibble of Jcc/SETcc).
COND = {0: 0x4, 1: 0x5, 2: 0x3, 3: 0x2, 6: 0x0, 7: 0x1, 8: 0x7, 9: 0x6, 10: 0xD, 11: 0xC, 12: 0xF, 13: 0xE}


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


class X64:
    def __init__(self):
        self.code = bytearray()
        self.labels = {}      # name -> offset in code
        self.fix = []         # (offset of rel32, label, kind)
        self.serial = 0
        self.faults = []
        self.context = ""

    # ---- encoding helpers -------------------------------------------------------------------
    def emit(self, *b):
        self.code.extend(b)

    def rex(self, reg, rm, index=0, w=True):
        v = 0x40 | (8 if w else 0) | ((reg >> 3) << 2) | ((index >> 3) << 1) | (rm >> 3)
        if v != 0x40:
            self.emit(v)

    def modrm_reg(self, op, reg, rm):
        """REX.W op /r with a register operand (mod 3)."""
        self.rex(reg, rm)
        self.emit(*op)
        self.emit(0xC0 | ((reg & 7) << 3) | (rm & 7))

    def modrm_mem(self, op, reg, base, disp):
        """REX.W op /r with [base+disp]; rsp/r12 bases need a SIB byte, disp8 or disp32."""
        self.rex(reg, base)
        self.emit(*op)
        mod = 1 if -128 <= disp < 128 else 2
        self.emit((mod << 6) | ((reg & 7) << 3) | (4 if (base & 7) == 4 else base & 7))
        if (base & 7) == 4:
            self.emit(0x24)
        self.code.extend(struct.pack("<b" if mod == 1 else "<i", disp))

    def rel32(self, label, kind):
        self.fix.append((len(self.code), label, kind))
        self.code.extend(b"\0\0\0\0")

    def mov_rr(self, d, s):
        if d != s:
            self.modrm_reg((0x89,), s, d)

    # ---- operations ScalarCompiler uses (same names and meaning as direct.A64) --------------
    def mark(self, n):
        require(n not in self.labels, "duplicate label " + n)
        self.labels[n] = len(self.code)

    def unique(self):
        self.serial += 1
        return "L" + str(self.serial)

    def mov(self, d, v):
        d = R[d]
        v = v & ((1 << 64) - 1)
        if v < (1 << 32):                         # mov r32, imm32 (zero-extends)
            if d >= 8:
                self.emit(0x41)
            self.emit(0xB8 + (d & 7))
            self.code.extend(struct.pack("<I", v))
        elif v >= (1 << 64) - (1 << 31):          # mov r64, simm32
            self.rex(0, d)
            self.emit(0xC7, 0xC0 | (d & 7))
            self.code.extend(struct.pack("<i", v - (1 << 64)))
        else:                                     # movabs r64, imm64
            self.rex(0, d)
            self.emit(0xB8 + (d & 7))
            self.code.extend(struct.pack("<Q", v))

    def reg(self, d, s):
        self.mov_rr(R[d], R[s])

    def ld(self, d, b, o=0):
        self.modrm_mem((0x8B,), R[d], R[b], o)

    def st(self, s, b, o=0):
        self.modrm_mem((0x89,), R[s], R[b], o)

    def cmp(self, a, b):
        self.modrm_reg((0x39,), R[b], R[a])       # cmp a, b  (flags of a - b)

    def cmpi(self, a, v):
        require(0 <= v < (1 << 31), "immediate")
        a = R[a]
        self.rex(0, a)
        if v < 128:
            self.emit(0x83, 0xF8 | (a & 7), v)
        else:
            self.emit(0x81, 0xF8 | (a & 7))
            self.code.extend(struct.pack("<i", v))

    def imm(self, d, s, v, sub=False):
        """d = s +/- v without flags (lea)."""
        require(0 <= v < 4096, "immediate")
        self.modrm_mem((0x8D,), R[d], R[s], -v if sub else v)

    def op(self, kind, d, a, b):
        d, a, b = R[d], R[a], R[b]
        if kind == "sdiv":
            require(d == RAX and b not in (RAX, RDX), "sdiv registers")
            self.mov_rr(RAX, a)
            self.emit(0x48, 0x99)                 # cqo
            self.rex(0, b)
            self.emit(0xF7, 0xF8 | (b & 7))       # idiv b
            return
        if kind in ("lsr", "asr"):
            require(d != RCX and a != RCX, "shift registers")
            self.mov_rr(RCX, b)
            self.mov_rr(d, a)
            self.rex(0, d)
            self.emit(0xD3, (0xE8 if kind == "lsr" else 0xF8) | (d & 7))   # shr / sar d, cl
            return
        require(d == a or d != b, "operand order")
        self.mov_rr(d, a)
        if kind == "mul":
            self.modrm_reg((0x0F, 0xAF), d, b)    # imul d, b (low 64 bits, as ARM64 mul)
        else:
            self.modrm_reg({"add": (0x01,), "sub": (0x29,), "and": (0x21,)}[kind], b, d)

    def cset(self, cond):
        self.emit(0x0F, 0x90 | COND[cond], 0xC0)  # setcc al
        self.emit(0x0F, 0xB6, 0xC0)               # movzx eax, al (clears the upper bits)

    def addsub_flags(self, plus, imm=None):
        """rax = r8 +/- (r9 or imm), overflow condition (6) set for branch()."""
        self.mov_rr(RAX, 8)
        if imm is None:
            self.modrm_reg((0x01 if plus else 0x29,), 9, RAX)
        else:
            self.emit(0x48, 0x05 if plus else 0x2D)   # add/sub rax, imm32
            self.code.extend(struct.pack("<i", imm))

    def neg_flags(self):
        self.emit(0x48, 0xF7, 0xD8)               # neg rax (OF exactly when rax = -2^63)

    def mul_checked(self):
        self.mov_rr(RAX, 8)
        self.modrm_reg((0x0F, 0xAF), RAX, 9)      # imul rax, r9: OF when the product leaves int64
        self.branch("native_fault", "cond", 6)

    def index_addr(self):
        self.emit(0x4D, 0x8D, 0x04, 0xC0)         # lea r8, [r8 + rax*8]

    def adr(self, d, n):
        d = R[d]
        self.rex(d, 0)
        self.emit(0x8D, 0x05 | ((d & 7) << 3))    # lea d, [rip + rel32]
        self.rel32(n, "rel")

    def call(self, n):
        if n.startswith("iat:"):
            self.emit(0xFF, 0x15)                 # call [rip + rel32]
            self.rel32(n, "rel")
        else:
            self.emit(0xE8)
            self.rel32(n, "rel")

    def ret(self):
        self.emit(0xC3)

    def branch(self, n, kind="b", arg=0):
        if n == "native_fault" and self.context != "fault":
            line = inspect.stack()[1].lineno
            n = "fault:%d" % len(self.faults)
            self.faults.append((n, "AXIOM native fault %d (x64 emit.py line %d%s)" % (
                len(self.faults), line, ", in " + self.context if self.context else "")))
        if kind == "b":
            self.emit(0xE9)
        elif kind == "bl":
            self.emit(0xE8)
        elif kind == "cond":
            self.emit(0x0F, 0x80 | COND[arg])
        else:                                     # zero / nonzero: test r, r; jz / jnz
            r = R[arg]
            self.modrm_reg((0x85,), r, r)
            self.emit(0x0F, 0x84 if kind == "zero" else 0x85)
        self.rel32(n, "rel")

    def frame_open(self):
        self.emit(0x48, 0x81, 0xEC)               # sub rsp, imm32 (patched)
        at = len(self.code)
        self.code.extend(b"\0\0\0\0")
        return at

    def frame_close(self, start, frame):
        self.code[start:start + 4] = struct.pack("<i", frame + 8)
        self.emit(0x48, 0x81, 0xC4)               # add rsp, imm32
        self.code.extend(struct.pack("<i", frame + 8))
        self.ret()

    def enter(self, size=256):                    # reference lowering: fixed frame
        self.emit(0x48, 0x81, 0xEC)
        self.code.extend(struct.pack("<i", size + 8))

    def leave(self, size=256):
        self.emit(0x48, 0x81, 0xC4)
        self.code.extend(struct.pack("<i", size + 8))
        self.ret()

    # ---- output --------------------------------------------------------------------------
    def finish(self, base, labels):
        """Code bytes for address base. Each fault site gets `lea rdx, [message]; jmp native_fault`
        (the platform's handler logs rdx and exits); messages follow the code."""
        self.context = "fault"
        for label, _ in self.faults:
            self.mark(label)
            self.emit(0x48, 0x8D, 0x15)           # lea rdx, [rip + rel32]
            self.rel32(label + ":text", "rel")
            self.emit(0xE9)
            self.rel32("native_fault", "rel")
        for label, message in self.faults:
            self.mark(label + ":text")
            self.code.extend(message.encode() + b"\0")
        addr = {n: base + v for n, v in self.labels.items()}
        for n, v in labels.items():
            require(n not in addr, "label defined twice " + n)
            addr[n] = v
        out = bytearray(self.code)
        for at, n, kind in self.fix:
            require(n in addr, "undefined label " + n)
            delta = addr[n] - (base + at + 4)
            require(-(1 << 31) <= delta < (1 << 31), "rel32 reach " + n)
            out[at:at + 4] = struct.pack("<i", delta)
        return bytes(out)


def memory_capabilities(c, buffer_words):
    """native_get/native_set (32 slots at state+256) and native_load/native_store (the buffer),
    with the ARM64 platform's bounds: an unsigned index check, so negatives fault too."""
    for name in ("native_get", "native_set"):
        c.mark(name)
        c.cmpi(0, 32)
        c.branch("native_fault", "cond", 2)
        c.adr(9, "state")
        c.imm(9, 9, 256)
        c.index_addr()
        if name == "native_get":
            c.ld(0, 9)
        else:
            c.st(1, 9)
            c.mov(0, 0)
        c.ret()
    if buffer_words:
        for name in ("native_load", "native_store"):
            c.mark(name)
            c.mov(10, buffer_words)
            c.cmp(0, 10)
            c.branch("native_fault", "cond", 2)
            c.adr(9, "buffer")
            c.index_addr()
            if name == "native_load":
                c.ld(0, 9)
            else:
                c.st(1, 9)
                c.mov(0, 0)
            c.ret()
