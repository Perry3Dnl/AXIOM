"""Hosted-only direct-codegen acceptance. Assembler is an oracle, never the build path."""
from pathlib import Path
import importlib.util
import json
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import direct
OUT = HERE / "out"
OUT.mkdir(exist_ok=True)
QEMU = shutil.which("qemu-aarch64")
ASSEMBLER = shutil.which("aarch64-linux-gnu-as")
OBJCOPY = shutil.which("aarch64-linux-gnu-objcopy")
READELF = shutil.which("aarch64-linux-gnu-readelf")
OBJDUMP = shutil.which("aarch64-linux-gnu-objdump")
assert all((QEMU,ASSEMBLER,OBJCOPY,READELF,OBJDUMP)), "hosted verification tools required"
EMPTY = OUT / "empty"
EMPTY.mkdir(exist_ok=True)
env = dict(os.environ,PATH=str(EMPTY))
def run(command, **kw):
    return subprocess.run(command,check=True,capture_output=True,timeout=10,**kw)

# Independent GNU assembler oracle for exact encodings used in emitted programs.
words = direct.mov_words(9,0x56781234)
c = direct.Code()
c.load(9,16); c.store(11,40)
c.emit(0x8B000000|(10<<16)|(9<<5)|11)
c.emit(0xCB000000|(10<<16)|(9<<5)|11)
c.emit(0x9B007C00|(10<<16)|(9<<5)|11)
c.emit(0xCB0003E0|(9<<16)|11)
c.emit(0x9AC00800|(13<<16)|(9<<5)|14)
c.emit(0x9B008000|(13<<16)|(9<<10)|(14<<5)|15)
c.emit(0x39000000|(10<<5)|15)
c.emit(0xF100001F|(9<<5))
c.emit(0xEB00001F|(9<<16))
c.immediate(10,31,96)
c.immediate(10,10,1,True)
c.emit(0xD4000001)
words += c.words
assembly = """.text
movz x9,#0x1234
movk x9,#0x5678,lsl #16
ldr x9,[sp,#16]
str x11,[sp,#40]
add x11,x9,x10
sub x11,x9,x10
mul x11,x9,x10
neg x11,x9
udiv x14,x9,x13
msub x15,x14,x13,x9
strb w15,[x10]
cmp x9,#0
cmp x0,x9
add x10,sp,#96
sub x10,x10,#1
svc #0
"""
def oracle(name,source,expected):
    asm,obj,raw = (OUT / (name+suffix) for suffix in (".s",".o",".bin"))
    asm.write_text(source)
    run([ASSEMBLER,str(asm),"-o",str(obj)])
    run([OBJCOPY,"-O","binary","--only-section=.text",str(obj),str(raw)])
    assert raw.read_bytes()==expected, name
oracle("encodings",assembly,b"".join(struct.pack("<I",w) for w in words))
c = direct.Code(); c.mark("start"); c.mov(0,1)
c.branch("end","zero",0); c.branch("start","nonzero",0)
c.branch("start","cond",0); c.branch("end"); c.mark("end"); c.emit(0xD4000001)
oracle("branches",".text\nstart:\nmovz x0,#1\ncbz x0,end\ncbnz x0,start\nb.eq start\nb end\nend:\nsvc #0\n",c.finish()[0])
print("PASS independent assembler oracle: arithmetic, loads/stores, formatter, syscalls and relative branches")

def u(value):
    out=bytearray()
    while value>=128:
        out.append((value&127)|128); value >>= 7
    out.append(value)
    return bytes(out)
def ins(op,*args):
    return u(op)+b"".join(u(a) for a in args)
def lint(d,n):
    return ins(1,d,2*n if n>=0 else -2*n-1)
def program(code,constants=(),regs=8,revision=2):
    return (b"AXM\x02"+u(revision)+u(len(constants))+
            b"".join(u(len(s))+s for s in constants)+u(0)+u(1)+u(0)+u(regs)+u(len(code))+code+u(0))
count = 0
def check(name,data):
    global count
    bytecode = OUT / (name+".axiom")
    exe = OUT / (name+".elf")
    bytecode.write_bytes(data)
    compiled = direct.compile_program(data)
    # Exercise the CLI with no compiler/assembler/linker tools on PATH.
    run([sys.executable,str(HERE / "direct.py"),str(bytecode),"-o",str(exe)],env=env)
    assert exe.read_bytes()==compiled.image
    native = run([QEMU,str(exe)],cwd=EMPTY,env=env)
    reference = run([str(ROOT / "axiom_adapter/axiom-host"),str(bytecode)])
    assert native.stdout==reference.stdout and native.stderr==reference.stderr, name
    header = struct.unpack_from("<16sHHIQQQIHHHHHH",compiled.image)
    assert header[1:4]==(2,183,1) and header[4]==0x401000
    assert header[6]==0 and header[10]==2  # no section/dynamic metadata needed
    ph = [struct.unpack_from("<IIQQQQQQ",compiled.image,64+i*56) for i in range(2)]
    assert [p[0] for p in ph]==[1,0x6474E551] and ph[0][1]==5 and ph[1][1]==6
    count += 1
    return exe,compiled

boundary = [0,1,-1,9,10,-10,99,100,65535,65536,1<<32,-(1<<32),direct.MIN_I,direct.MAX_I]
rng = random.Random(20261202)
for i,n in enumerate(boundary+[rng.randrange(direct.MIN_I,direct.MAX_I+1) for _ in range(32)]):
    check(f"number-{i}",program(lint(0,n)+ins(37,1,1,0)+ins(39,1)+ins(30,0)))
for i in range(32):
    a,b = rng.randrange(-1000000,1000000),rng.randrange(-1000000,1000000)
    op = (5,6,7)[i%3]
    code = lint(0,a)+lint(1,b)+ins(op,0,0,1)+ins(11,2,0)+ins(37,3,1,2)+ins(39,3)+ins(30,2)
    check(f"arithmetic-{i}",program(code))
# Formatting/aliasing: old text must survive register reuse, and ENC may replace its source.
code = (lint(0,123)+ins(37,1,1,0)+ins(4,2,1)+lint(0,-9)+ins(37,1,1,0)+
        ins(39,2)+ins(39,1)+lint(0,42)+ins(37,0,1,0)+ins(39,0)+ins(30,0))
check("text-lifetimes",program(code))
for text in (b"",b"Hello, native AXIOM!\n","hé測試🙂\0after-NUL\n".encode()):
    check("literal-"+str(count),program(ins(2,0,0)+ins(39,0)+ins(30,0),(text,)))
annex = program(lint(0,7)+ins(37,1,1,0)+ins(39,1)+ins(30,0),revision=3)+u(999)+u(3)+b"abc"
check("annex",annex)
source = HERE / "examples/arithmetic.axc"
demo_bc = OUT / "arithmetic.axiom"
run([sys.executable,"-I",str(ROOT / "compiler/axc.py"),str(source),"-o",str(demo_bc)])
exe,compiled = check("arithmetic",demo_bc.read_bytes())
assert str(1234567*7654321).encode() not in compiled.image, "result must not be embedded as output text"
(OUT / "arithmetic-code.bin").write_bytes(compiled.code)
dis = run([OBJDUMP,"-D","-b","binary","-m","aarch64",str(OUT / "arithmetic-code.bin")]).stdout.decode()
assert "mul" in dis and "udiv" in dis and "svc" in dis
(OUT / "arithmetic-disassembly.txt").write_text(dis)
headers = run([READELF,"-h","-l",str(exe)]).stdout.decode()
assert "AArch64" in headers and "INTERP" not in headers and "DYNAMIC" not in headers
(OUT / "arithmetic-elf.txt").write_text(headers)
trace = run([QEMU,"-strace",str(exe)],cwd=EMPTY,env=env).stderr.decode()
assert "write(" in trace and "exit(0)" in trace and "openat(" not in trace
(OUT / "arithmetic-syscalls.txt").write_text(trace)

# Malformed and unsupported inputs reject before any output executable is created.
good = program(lint(0,0)+ins(30,0))
bad = [b"",b"AXM\x01",good+b"x",good[:-1],program(ins(30,0)),
       program(lint(0,direct.MAX_I)+lint(1,1)+ins(5,2,0,1)+ins(30,2)),
       program(lint(0,direct.MIN_I)+ins(11,1,0)+ins(30,1)),
       program(lint(0,1<<63)+ins(30,0)),
       program(ins(2,0,0)+ins(39,0)+ins(51,1)+ins(30,1),(b"must not execute",)),
       program(ins(3,0,1)+ins(30,0)),
       program(lint(0,1)+ins(37,1,2,0)+ins(30,1)),
       program(lint(0,1)+ins(39,0)+ins(30,0)),
       program(ins(2,0,1)+ins(30,0),(b"x",))]
for i,data in enumerate(bad):
    src,target = OUT / f"bad-{i}.axiom",OUT / f"bad-{i}.elf"
    src.write_bytes(data)
    p = subprocess.run([sys.executable,str(HERE / "direct.py"),str(src),"-o",str(target)],
                       env=env,capture_output=True,timeout=5)
    assert p.returncode==2 and not target.exists() and not p.stdout,(i,p)
sentinel = OUT / "existing.elf"; sentinel.write_bytes(b"keep")
p = subprocess.run([sys.executable,str(HERE / "direct.py"),str(OUT / "arithmetic.axiom"),"-o",str(sentinel)],
                   env=env,capture_output=True,timeout=5)
assert p.returncode==2 and sentinel.read_bytes()==b"keep"
print(f"PASS {count} direct ARM64 executions match interpreter bytes, including int64 extrema and Unicode/NUL text")
print(f"PASS {len(bad)} unsupported/malformed cases reject without creating an executable; no overwrite")
print("PASS runtime decimal formatting and arithmetic instructions, no embedded calculated answer")
print("PASS ELF has no interpreter/dynamic loader/libc; guest syscalls are write and exit; empty tool PATH")
