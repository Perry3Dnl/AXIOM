"""Hosted exact-rational milestone; full ARTP must continue to reject, never fallback."""
from fractions import Fraction
import json
import random
import struct
import subprocess
import sys
import test_direct as t  # also executes the existing integer/ELF/encoding suite
import direct

# Independent instruction-encoding oracle for runtime GCD and exact reduction.
c=direct.Code(); direct.normalize(c,"q-")
t.oracle("rational-normalize",r""".text
cmp x10,#0
b.ge den_positive
neg x9,x9
neg x10,x10
den_positive:
mov x12,x9
cmp x12,#0
b.ge magnitude
neg x12,x12
magnitude:
mov x13,x10
gcd:
cbz x13,reduced
udiv x14,x12,x13
msub x15,x14,x13,x12
mov x12,x13
mov x13,x15
b gcd
reduced:
sdiv x9,x9,x12
udiv x10,x10,x12
""",c.finish()[0])
rng=random.Random(20261202)
cases=[(1,3,1,6,5),(2,6,3,9,5),(-1,3,2,7,6),(0,17,5,7,7),
       (3,-7,4,9,8),(direct.MIN_I,1,1,1,8),(1,3,-1,3,5)]
cases += [(rng.randrange(-1000,1001),rng.randrange(1,32),
           rng.randrange(-1000,1001) or 1,rng.randrange(1,32),rng.choice((5,6,7,8)))
          for _ in range(100)]
for index,(an,ad,bn,bd,op) in enumerate(cases):
    code=(t.lint(0,an)+t.lint(1,ad)+t.ins(8,2,0,1)+
          t.lint(3,bn)+t.lint(4,bd)+t.ins(8,5,3,4)+t.ins(op,6,2,5)+
          t.ins(54,7,6,0)+t.ins(39,7)+t.ins(30,6))
    data=t.program(code,(b"q",),regs=12)
    exe,image=t.check("rational-"+str(index),data)
    a,b=Fraction(an,ad),Fraction(bn,bd)
    answer={5:lambda:a+b,6:lambda:a-b,7:lambda:a*b,8:lambda:a/b}[op]()
    expected=answer.numerator if answer.denominator==1 else str(answer)
    assert json.loads(t.run([t.QEMU,str(exe)],cwd=t.EMPTY,env=t.env).stdout)==expected
    if index==0:
        assert b"1/2" not in image.image, "calculated answer must not be embedded"
        raw=t.OUT/"rational-code.bin";raw.write_bytes(image.code)
        dis=t.run([t.OBJDUMP,"-D","-b","binary","-m","aarch64",str(raw)]).stdout.decode()
        assert "sdiv" in dis and "udiv" in dis and "msub" in dis
        (t.OUT/"rational-disassembly.txt").write_text(dis)
        trace=t.run([t.QEMU,"-strace",str(exe)],cwd=t.EMPTY,env=t.env).stderr.decode()
        assert "write(" in trace and "exit(0)" in trace and "openat(" not in trace
        (t.OUT/"rational-syscalls.txt").write_text(trace)

# Canonical fraction Dec, negative sign, moved value lifetime and source/destination aliasing.
for index,(n,d) in enumerate([(7,3),(-7,3),(0,9),(direct.MIN_I,3)]):
    code=(t.lint(0,n)+t.lint(1,d)+t.ins(8,0,0,1)+t.ins(4,2,0)+
          t.lint(0,99)+t.ins(37,2,1,2)+t.ins(39,2)+t.ins(30,0))
    exe,_=t.check("fraction-alias-"+str(index),t.program(code,regs=8))
    assert t.run([t.QEMU,str(exe)],cwd=t.EMPTY,env=t.env).stdout.decode()==str(Fraction(n,d))

# Same native ELF, patched *input instruction*, different correctly computed answer.
# This demonstrates that execution is not returning the compiler's tracked answer.
code=t.lint(0,7)+t.lint(1,3)+t.ins(8,2,0,1)+t.ins(54,3,2,0)+t.ins(39,3)+t.ins(30,2)
image=bytearray(direct.compile_program(t.program(code,(b"q",))).image)
old=struct.pack("<I",direct.mov_words(9,7)[0])
at=image.find(old,direct.TEXT)
assert at>=direct.TEXT
image[at:at+4]=struct.pack("<I",direct.mov_words(9,8)[0])
exe=t.OUT/"rational-patched.elf";exe.write_bytes(image);exe.chmod(0o755)
assert t.run([t.QEMU,str(exe)],cwd=t.EMPTY,env=t.env).stdout==b'"8/3"'

bad=[
    t.program(t.lint(0,1)+t.lint(1,0)+t.ins(8,2,0,1)+t.ins(30,2)),
    t.program(t.lint(0,1)+t.lint(1,direct.MIN_I)+t.ins(8,2,0,1)+t.ins(30,2)),
    t.program(t.lint(0,1)+t.lint(1,3)+t.ins(8,2,0,1)+t.ins(54,3,2,0)+t.ins(30,3),(b"n",)),
    t.program(t.lint(0,1)+t.ins(54,1,0,0)+t.ins(30,1),(b"{x:q}",)),
]
for data in bad:
    try: direct.compile_program(data)
    except direct.CompileError: pass
    else: raise AssertionError("unsupported numeric program accepted")

# Explicit full-benchmark gate, so scalar support is never presented as ARTP coverage.
src=t.ROOT/"benchmarks/rational-triangle-physics/solver.axc"
bc=t.OUT/"artp-full.axiom"
entry=t.OUT/"artp-full.axc"
entry.write_text(src.read_text()+"\nmain = >Out enc(Json, states(run(1,1,false,2,2)))\n")
t.run([sys.executable,str(t.ROOT/"compiler/axc.py"),str(entry),"-o",str(bc)])
try: direct.compile_program(bc.read_bytes())
except direct.CompileError as error:
    print("EXPECTED FULL ARTP REJECTION:",error,flush=True)
else: raise AssertionError("full benchmark unexpectedly accepted; expand its verification first")
print(f"PASS {len(cases)} native rational JSON cases plus four alias/Dec cases against exact oracle",flush=True)
print("PASS runtime GCD instruction bytes; patched ELF input changes computed fraction; no embedded answer",flush=True)
print("PASS bounded scalar rejects and full ARTP rejection, no C/interpreter fallback",flush=True)
