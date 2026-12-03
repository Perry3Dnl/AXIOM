"""Bootstrap direct AArch64/ELF emitter. No assembler, linker, generated C or runtime VM."""
import argparse
from fractions import Fraction
from dataclasses import dataclass
from pathlib import Path
import struct
import sys

MIN_I, MAX_I = -(1 << 63), (1 << 63)-1
BASE, TEXT = 0x400000, 0x1000
SUPPORTED = {1:"LINT",2:"LTXT",4:"MOVE",5:"ADD",6:"SUB",7:"MUL",8:"DIV",11:"NEG",
             30:"RET",37:"ENC",39:"OUT",54:"JSON"}

class CompileError(ValueError):
    pass

def need(ok, message):
    if not ok:
        raise CompileError(message)

class Reader:
    def __init__(self, data):
        self.data, self.at = data, 0
    def take(self, n):
        need(0 <= n <= len(self.data)-self.at, "truncated bytecode")
        out = self.data[self.at:self.at+n]; self.at += n
        return out
    def u(self, bits=63):
        result, shift, count = 0, 0, 0
        while True:
            b = self.take(1)[0]; count += 1
            result |= (b & 127) << shift
            need(result.bit_length() <= bits, "integer/varint outside supported range")
            if b < 128:
                need(count == 1 or b != 0, "noncanonical varint")
                return result
            shift += 7
            need(shift < bits+7, "oversized varint")
    def done(self):
        return self.at == len(self.data)

def decode(data):
    need(len(data) <= 65536, "program exceeds 64 KiB")
    r = Reader(data)
    need(r.take(4) == b"AXM\x02", "only format 2 supported")
    revision = r.u(); need(revision in (2,3), "unsupported registry revision")
    count = r.u(); need(count <= 256, "too many constants")
    constants = []
    for _ in range(count):
        raw = r.take(r.u())
        try:
            raw.decode("utf-8", "strict")
        except UnicodeError as error:
            raise CompileError("invalid UTF-8 constant") from error
        constants.append(raw)
    need(r.u() == 0, "user failure declarations unsupported")
    need(r.u() == 1, "only one straight-line entry function supported")
    need(r.u() == 0, "entry parameters unsupported")
    regs = r.u(); need(1 <= regs <= 64, "register count outside 1..64")
    code = Reader(r.take(r.u()))
    need(r.u() == 0, "entry must be function 0")
    if revision == 3:
        while not r.done():
            need(r.u() > 0, "invalid annex kind")
            r.take(r.u())
    need(r.done(), "trailing bytecode")
    instructions = []
    def reg():
        v = code.u(); need(v < regs, "register out of bounds"); return v
    while not code.done():
        need(len(instructions) < 256, "too many instructions")
        op = code.u(); need(op in SUPPORTED, f"unsupported opcode {op}")
        if op == 1:
            d, z = reg(), code.u(64)
            args = (d, -(z//2)-1 if z & 1 else z//2)
        elif op == 2:
            d, c = reg(), code.u()
            need(c < len(constants), "constant out of bounds"); args = (d,c)
        elif op in (4,11):
            args = (reg(),reg())
        elif op in (5,6,7,8):
            args = (reg(),reg(),reg())
        elif op == 37:
            d, rep, a = reg(), code.u(), reg()
            need(rep == 1, "only enc(Dec, integer) supported"); args = (d,a)
        elif op == 54:
            d,a,k = reg(),reg(),code.u()
            need(k < len(constants), "JSON descriptor out of bounds")
            args = (d,a,k)
        else:
            args = (reg(),)
        instructions.append((op,args))
        if op == 30:
            need(code.done(), "instructions after RET unsupported")
    need(instructions and instructions[-1][0] == 30, "missing final RET")
    return constants, regs, instructions

def mov_words(reg, value, fixed=False):
    value &= (1 << 64)-1
    words = [0xD2800000 | ((value & 65535) << 5) | reg]
    for half in range(1,4):
        imm = (value >> (16*half)) & 65535
        if imm or fixed:
            words.append(0xF2800000 | (half << 21) | (imm << 5) | reg)
    return words

class Code:
    def __init__(self):
        self.words, self.labels, self.fixups, self.addresses, self.data = [], {}, [], [], []
    def emit(self, word):
        self.words.append(word)
    def mov(self, reg, value):
        self.words.extend(mov_words(reg,value))
    def mark(self, name):
        need(name not in self.labels, "duplicate machine label")
        self.labels[name] = len(self.words)
    def branch(self, name, kind="b", arg=0):
        self.fixups.append((len(self.words),name,kind,arg)); self.emit(0)
    def address(self, reg, data):
        index = len(self.data); self.data.append(data)
        self.addresses.append((len(self.words),reg,index))
        self.words.extend([0]*4)
    def load(self, reg, offset):
        need(offset % 8 == 0 and offset < 32768, "stack offset")
        self.emit(0xF9400000 | ((offset//8) << 10) | (31 << 5) | reg)
    def store(self, reg, offset):
        need(offset % 8 == 0 and offset < 32768, "stack offset")
        self.emit(0xF9000000 | ((offset//8) << 10) | (31 << 5) | reg)
    def immediate(self, dest, source, value, subtract=False):
        need(0 <= value < 4096, "immediate offset")
        self.emit((0xD1000000 if subtract else 0x91000000) | (value << 10) | (source << 5) | dest)
    def finish(self):
        for at,name,kind,arg in self.fixups:
            need(name in self.labels, "missing machine label")
            delta = self.labels[name]-at
            bits = 26 if kind == "b" else 19
            need(-(1 << (bits-1)) <= delta < (1 << (bits-1)), "branch too far")
            imm = delta & ((1 << bits)-1)
            if kind == "b": word = 0x14000000 | imm
            elif kind == "cond": word = 0x54000000 | (imm << 5) | arg
            elif kind == "zero": word = 0xB4000000 | (imm << 5) | arg
            elif kind == "nonzero": word = 0xB5000000 | (imm << 5) | arg
            else: raise CompileError("unknown machine branch")
            self.words[at] = word
        offset = BASE+TEXT+4*len(self.words)
        for at,reg,index in self.addresses:
            address = offset+sum(map(len,self.data[:index]))
            self.words[at:at+4] = mov_words(reg,address,True)
        return b"".join(struct.pack("<I",w) for w in self.words), b"".join(self.data)

def decimal(c, source, dest, regs, buffer_end, prefix):
    c.load(9,8*source)
    c.immediate(10,31,buffer_end)
    c.mov(11,0); c.mov(12,0)
    c.emit(0xF100001F | (9 << 5))  # cmp x9, #0
    c.branch(prefix+"positive","cond",10)  # signed >=
    c.emit(0xCB0003E0 | (9 << 16) | 9)  # neg x9, x9 (unsigned magnitude for MIN_I)
    c.mov(12,1)
    c.mark(prefix+"positive"); c.mov(13,10)
    c.mark(prefix+"digits")
    c.emit(0x9AC00800 | (13 << 16) | (9 << 5) | 14)  # udiv x14,x9,x13
    c.emit(0x9B008000 | (13 << 16) | (9 << 10) | (14 << 5) | 15)  # msub remainder
    c.immediate(15,15,48); c.immediate(10,10,1,True)
    c.emit(0x39000000 | (10 << 5) | 15)  # strb w15,[x10]
    c.immediate(11,11,1)
    c.emit(0xAA0003E0 | (14 << 16) | 9)  # mov x9,x14
    c.branch(prefix+"digits","nonzero",9)
    c.branch(prefix+"done","zero",12)
    c.immediate(10,10,1,True); c.mov(15,45)
    c.emit(0x39000000 | (10 << 5) | 15); c.immediate(11,11,1)
    c.mark(prefix+"done")
    c.store(10,8*dest); c.store(11,8*(regs+dest))

def write(c, source, regs, prefix):
    c.load(1,8*source); c.load(2,8*(regs+source))
    c.mark(prefix+"retry")
    c.mov(0,1); c.mov(8,64); c.emit(0xD4000001)  # Linux write, svc #0
    c.emit(0xF100001F)  # cmp x0,#0
    c.branch(prefix+"error","cond",11)
    c.branch(prefix+"done","zero",2)  # successful zero-length write
    c.branch("io-error","zero",0)  # no progress on nonempty write
    c.emit(0x8B000000 | (0 << 16) | (1 << 5) | 1)
    c.emit(0xCB000000 | (0 << 16) | (2 << 5) | 2)
    c.branch(prefix+"retry","nonzero",2)
    c.branch(prefix+"done")
    c.mark(prefix+"error"); c.mov(9,-4)  # retry EINTR, fail other returned errors
    c.emit(0xEB00001F | (9 << 16))
    c.branch(prefix+"retry","cond",0)
    c.branch("io-error")
    c.mark(prefix+"done")


def normalize(c, prefix):
    """x9/x10 -> canonical signed numerator / positive denominator.
    The straight-line validator proves all products and sign changes fit int64.
    GCD and both divisions still execute in the emitted program."""
    c.emit(0xF100001F | (10 << 5))
    c.branch(prefix+"den-positive", "cond", 10)
    c.emit(0xCB0003E0 | (9 << 16) | 9)
    c.emit(0xCB0003E0 | (10 << 16) | 10)
    c.mark(prefix+"den-positive")
    c.emit(0xAA0003E0 | (9 << 16) | 12)
    c.emit(0xF100001F | (12 << 5))
    c.branch(prefix+"abs", "cond", 10)
    c.emit(0xCB0003E0 | (12 << 16) | 12)
    c.mark(prefix+"abs")
    c.emit(0xAA0003E0 | (10 << 16) | 13)
    c.mark(prefix+"gcd")
    c.branch(prefix+"reduced", "zero", 13)
    c.emit(0x9AC00800 | (13 << 16) | (12 << 5) | 14)
    c.emit(0x9B008000 | (13 << 16) | (12 << 10) | (14 << 5) | 15)
    c.emit(0xAA0003E0 | (13 << 16) | 12)
    c.emit(0xAA0003E0 | (15 << 16) | 13)
    c.branch(prefix+"gcd")
    c.mark(prefix+"reduced")
    c.emit(0x9AC00C00 | (12 << 16) | (9 << 5) | 9)  # sdiv numerator
    c.emit(0x9AC00800 | (12 << 16) | (10 << 5) | 10) # udiv denominator

def number_text(c, source, dest, regs, end, prefix, fraction, quoted):
    c.immediate(10,31,end)
    c.mov(11,0)
    def char(value):
        c.mov(15,value); c.immediate(10,10,1,True)
        c.emit(0x39000000 | (10 << 5) | 15)
        c.immediate(11,11,1)
    def digits(part, signed):
        if signed:
            c.mov(12,0)
            c.emit(0xF100001F | (9 << 5))
            c.branch(prefix+part+"positive","cond",10)
            c.emit(0xCB0003E0 | (9 << 16) | 9)
            c.mov(12,1)
            c.mark(prefix+part+"positive")
        c.mov(13,10); c.mark(prefix+part+"digits")
        c.emit(0x9AC00800 | (13 << 16) | (9 << 5) | 14)
        c.emit(0x9B008000 | (13 << 16) | (9 << 10) | (14 << 5) | 15)
        c.immediate(15,15,48); c.immediate(10,10,1,True)
        c.emit(0x39000000 | (10 << 5) | 15)
        c.immediate(11,11,1)
        c.emit(0xAA0003E0 | (14 << 16) | 9)
        c.branch(prefix+part+"digits","nonzero",9)
        if signed:
            c.branch(prefix+part+"done","zero",12)
            char(45)
            c.mark(prefix+part+"done")
    if quoted: char(34)
    if fraction:
        c.load(9,8*(regs+source)); digits("den-",False); char(47)
    c.load(9,8*source); digits("num-",True)
    if quoted: char(34)
    c.store(10,8*dest); c.store(11,8*(regs+dest))

@dataclass
class Compiled:
    image: bytes
    code: bytes
    frame_size: int

def compile_program(data):
    constants, regs, instructions = decode(data)
    encs = sum(op in (37,54) for op,_ in instructions)
    need(encs <= 32, "too many formatting buffers")
    frame_size = ((16*regs+64*encs+15)//16)*16
    need(frame_size < 4096, "stack frame too large")
    c = Code(); c.immediate(31,31,frame_size,True)
    values = {}
    def get(r, kind=None):
        need(r in values, "read of undefined register")
        value = values[r]
        need(kind is None or value[0] == kind, "unsupported operand kind")
        return value[1]
    enc_index = 0
    for index,(op,args) in enumerate(instructions):
        prefix = f"i{index}-"
        if op == 1:
            d,n = args; need(MIN_I <= n <= MAX_I, "literal outside int64")
            c.mov(9,n); c.store(9,8*d)
            c.mov(9,1); c.store(9,8*(regs+d)); values[d] = ("i",Fraction(n))
        elif op == 2:
            d,k = args; raw = constants[k]
            c.address(9,raw); c.store(9,8*d); c.mov(9,len(raw)); c.store(9,8*(regs+d))
            values[d] = ("t",raw)
        elif op == 4:
            d,a = args; get(a); kind,value = values[a]
            c.load(9,8*a); c.store(9,8*d)
            c.load(9,8*(regs+a)); c.store(9,8*(regs+d))
            values[d] = (kind,value)
        elif op in (5,6,7,8,11):
            d,a = args[:2]
            av = get(a)
            need(values[a][0] in ("i","q"), "unsupported numeric operand kind")
            bv = Fraction(0)
            if op != 11:
                b = args[2]; bv = get(b)
                need(values[b][0] in ("i","q"), "unsupported numeric operand kind")
            if op == 8: need(bv != 0, "division by zero unsupported")
            an,ad = av.numerator,av.denominator
            bn,bd = bv.numerator,bv.denominator
            if op in (5,6):
                terms = [an*bd,bn*ad]
                raw_num = terms[0]+terms[1] if op==5 else terms[0]-terms[1]
                raw_den = ad*bd
            elif op == 7: terms=[]; raw_num=an*bn; raw_den=ad*bd
            elif op == 8: terms=[]; raw_num=an*bd; raw_den=ad*bn
            else: terms=[]; raw_num=-an; raw_den=ad
            for n in terms+[raw_num]:
                need(MIN_I <= n <= MAX_I, "exact arithmetic intermediate outside int64")
            need(0 < abs(raw_den) <= MAX_I, "exact denominator outside supported range")
            need(raw_den > 0 or MIN_I <= -raw_num <= MAX_I, "numerator sign change outside int64")
            result = Fraction(raw_num,raw_den)
            c.load(9,8*a); c.load(10,8*(regs+a))
            if op == 11:
                c.emit(0xCB0003E0 | (9 << 16) | 9)
            else:
                c.load(11,8*b); c.load(12,8*(regs+b))
                def mul(d,x,y):
                    c.emit(0x9B007C00 | (y << 16) | (x << 5) | d)
                if op in (5,6):
                    mul(13,9,12); mul(14,11,10)
                    c.emit((0x8B000000 if op==5 else 0xCB000000) | (14 << 16) | (13 << 5) | 9)
                    mul(10,10,12)
                elif op == 7:
                    mul(9,9,11); mul(10,10,12)
                else:
                    mul(9,9,12); mul(10,10,11)
            normalize(c,prefix)
            c.store(9,8*d); c.store(10,8*(regs+d))
            values[d] = ("i" if result.denominator==1 else "q",result)
        elif op in (37,54):
            d,a = args[:2]; number = get(a)
            need(values[a][0] in ("i","q"), "unsupported numeric formatting kind")
            if op == 54:
                descriptor = constants[args[2]]
                need(descriptor in (b"n",b"q"), "unsupported JSON descriptor")
                need(descriptor == b"q" or number.denominator == 1, "integer JSON descriptor with fraction")
            enc_index += 1
            fraction = number.denominator != 1
            number_text(c,a,d,regs,16*regs+64*enc_index,prefix,fraction,op==54 and fraction)
            text = str(number).encode()
            if op == 54 and fraction: text = b'"'+text+b'"'
            values[d] = ("t",text) # validation metadata only; never embedded as calculated output
        elif op == 39:
            get(args[0],"t"); write(c,args[0],regs,prefix)
        elif op == 30:
            get(args[0])
            c.mov(0,0); c.mov(8,93); c.emit(0xD4000001)  # Linux exit(0)
    c.mark("io-error"); c.mov(0,1); c.mov(8,93); c.emit(0xD4000001)
    code, literal_data = c.finish()
    size = TEXT+len(code)+len(literal_data)
    ident = b"\x7fELF"+bytes((2,1,1,0,0))+b"\0"*7
    header = struct.pack("<16sHHIQQQIHHHHHH",ident,2,183,1,BASE+TEXT,64,0,0,64,56,2,0,0,0)
    load = struct.pack("<IIQQQQQQ",1,5,0,BASE,BASE,size,size,0x1000)  # read/execute only
    stack = struct.pack("<IIQQQQQQ",0x6474E551,6,0,0,0,0,0,16)  # non-executable RW stack
    image = (header+load+stack).ljust(TEXT,b"\0")+code+literal_data
    return Compiled(image,code,frame_size)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("program",type=Path)
    parser.add_argument("-o","--output",required=True,type=Path)
    args = parser.parse_args()
    try:
        result = compile_program(args.program.read_bytes())
        with args.output.open("xb") as out:
            out.write(result.image)
        args.output.chmod(0o755)
    except (CompileError,OSError) as error:
        print(f"direct-arm64: {error}",file=sys.stderr)
        return 2
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
