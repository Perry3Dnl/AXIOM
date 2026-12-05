"""SPIR-V words, written by AXIOM's own tool (no glslang, no shader language).

SPIR-V is the machine code Vulkan GPUs load. A module is a list of 32-bit words: a five-word header,
then instructions, each `(word count << 16) | opcode` followed by its operands. This file only knows
how to spell the instructions core/gpu/kernel.py uses; it makes no decisions.

Layout rules the validator (spirv-val) enforces, which Module.words() follows: capabilities, memory
model, entry point, execution mode, decorations, then types/constants/global variables, then
functions. Types and constants are interned, so asking twice for i64 returns the same id.
"""
import struct

MAGIC = 0x07230203
VERSION_1_3 = 0x00010300          # Vulkan 1.1: StorageBuffer storage class is core

# opcodes
OP = dict(
    Capability=17, MemoryModel=14, EntryPoint=15, ExecutionMode=16, Decorate=71, MemberDecorate=72,
    TypeVoid=19, TypeBool=20, TypeInt=21, TypeVector=23, TypeRuntimeArray=29, TypeStruct=30,
    TypePointer=32, TypeFunction=33, Constant=43, ConstantTrue=41, ConstantFalse=42,
    Function=54, FunctionEnd=56, Variable=59, Load=61, Store=62, AccessChain=65, CompositeExtract=81,
    Label=248, Return=253, Branch=249, BranchConditional=250, SelectionMerge=247, LoopMerge=246, Phi=245,
    IAdd=128, ISub=130, IMul=132, SDiv=135, SRem=138, SNegate=126, SMulExtended=152,
    BitwiseOr=197, BitwiseXor=198, BitwiseAnd=199, ShiftLeftLogical=196, ShiftRightArithmetic=195,
    ShiftRightLogical=194, Select=169, IEqual=170, INotEqual=171, UGreaterThan=172, SGreaterThan=173,
    UGreaterThanEqual=174, SGreaterThanEqual=175, ULessThan=176, SLessThan=177, ULessThanEqual=178,
    SLessThanEqual=179, LogicalEqual=164, LogicalNotEqual=165, LogicalOr=166, LogicalAnd=167, LogicalNot=168, SConvert=114, UConvert=113,
    Bitcast=124, AtomicOr=241,
)
CAP_SHADER, CAP_INT64 = 1, 11
SC_INPUT, SC_UNIFORM, SC_FUNCTION, SC_STORAGE_BUFFER = 1, 2, 7, 12
DEC_BLOCK, DEC_ARRAY_STRIDE, DEC_BUILTIN, DEC_BINDING, DEC_SET, DEC_OFFSET, DEC_NONWRITABLE = 2, 6, 11, 33, 34, 35, 24
BUILTIN_GLOBAL_INVOCATION_ID = 28
SCOPE_DEVICE, SEM_RELAXED = 1, 0


def text(s):
    """A literal string operand: UTF-8, NUL-terminated, padded to whole words."""
    b = s.encode() + b'\0'
    b += b'\0' * (-len(b) % 4)
    return list(struct.unpack('<%dI' % (len(b) // 4), b))


class Module:
    def __init__(self):
        self.next = 1
        self.caps, self.head, self.decor, self.globals, self.code = [], [], [], [], []
        self.interned = {}

    def id(self):
        i = self.next
        self.next += 1
        return i

    @staticmethod
    def ins(section, op, *operands):
        flat = []
        for o in operands:
            flat.extend(o if isinstance(o, list) else [o])
        section.append(((len(flat) + 1) << 16) | OP[op])
        section.extend(flat)

    # ---- types and constants (interned) ----
    def _intern(self, key, op, *operands, typed=None):
        """typed: the result type, for values (constants), which SPIR-V spells before the result id."""
        if key not in self.interned:
            r = self.id()
            if typed is None:
                self.ins(self.globals, op, r, *operands)
            else:
                self.ins(self.globals, op, typed, r, *operands)
            self.interned[key] = r
        return self.interned[key]

    def void(self): return self._intern('void', 'TypeVoid')
    def bool(self): return self._intern('bool', 'TypeBool')
    def int(self, w, signed=1): return self._intern(('int', w, signed), 'TypeInt', w, signed)
    def vec(self, t, n): return self._intern(('vec', t, n), 'TypeVector', t, n)
    def ptr(self, sc, t): return self._intern(('ptr', sc, t), 'TypePointer', sc, t)
    def fn_type(self, ret): return self._intern(('fn', ret), 'TypeFunction', ret)

    def runtime_array(self, t, stride):
        key = ('rta', t, stride)
        if key not in self.interned:
            r = self._intern(key, 'TypeRuntimeArray', t)
            self.ins(self.decor, 'Decorate', r, DEC_ARRAY_STRIDE, stride)
        return self.interned[key]

    def struct(self, members, offsets, block=True):
        """Not interned: each buffer block gets its own struct type (decorations differ)."""
        r = self.id()
        self.ins(self.globals, 'TypeStruct', r, *members)
        for i, off in enumerate(offsets):
            self.ins(self.decor, 'MemberDecorate', r, i, DEC_OFFSET, off)
        if block:
            self.ins(self.decor, 'Decorate', r, DEC_BLOCK)
        return r

    def const(self, t, w, v):
        """An integer constant of type t (width w), v taken modulo 2^w."""
        v &= (1 << w) - 1
        words = [v] if w == 32 else [v & 0xffffffff, v >> 32]
        return self._intern(('const', t, v), 'Constant', *words, typed=t)

    def true(self): return self._intern('true', 'ConstantTrue', typed=self.bool())
    def false(self): return self._intern('false', 'ConstantFalse', typed=self.bool())

    def variable(self, ptr_t, sc):
        r = self.id()
        self.ins(self.globals, 'Variable', ptr_t, r, sc)
        return r

    def decorate(self, target, *operands):
        self.ins(self.decor, 'Decorate', target, *operands)

    # ---- function body ----
    def op(self, name, rtype, *operands):
        r = self.id()
        self.ins(self.code, name, rtype, r, *operands)
        return r

    def emit(self, name, *operands):
        self.ins(self.code, name, *operands)

    def label(self, r=None):
        r = r or self.id()
        self.ins(self.code, 'Label', r)
        return r

    def words(self, entry, name, interface, local_size, int64):
        out = [MAGIC, VERSION_1_3, 0, self.next, 0]
        caps = [CAP_SHADER] + ([CAP_INT64] if int64 else [])
        for c in caps:
            out += [(2 << 16) | OP['Capability'], c]
        mm = []
        self.ins(mm, 'MemoryModel', 0, 1)                       # Logical, GLSL450
        self.ins(mm, 'EntryPoint', 5, entry, text(name), *interface)   # GLCompute
        self.ins(mm, 'ExecutionMode', entry, 17, *local_size)   # LocalSize
        return out + mm + self.decor + self.globals + self.code

    def binary(self, *a, **k):
        w = self.words(*a, **k)
        return struct.pack('<%dI' % len(w), *w)
