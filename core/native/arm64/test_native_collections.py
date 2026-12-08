"""Hosted ARM64 tests for generic collection primitives, not prime-count timing."""
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
from fractions import Fraction
import direct
import source_native as sn
from native_collections import ByteBuffer,counted
from collection_source import CollectionNative

def program(count,invalid=None):
    n=sn.Native("main = 0")
    c=n.c; buf=ByteBuffer(n,max(1,count))
    def fill(i):
        # value = i modulo 256; implemented in emitted machine code.
        c.mov(10,255); c.emit(0x8A000000|(10<<16)|(i<<5)|21)
        buf.put(i,21)
    counted(n,count,19,fill)
    if invalid is not None:
        c.mov(19,invalid[0]); c.mov(21,invalid[1]); buf.put(19,21)
    c.mov(20,0)
    def accumulate(i):
        buf.get(21,i)
        c.emit(0x8B000000|(21<<16)|(20<<5)|20)
    counted(n,count,19,accumulate)
    buf.release()
    result=n.alloc(); c.store(20,result); c.mov(9,1); c.store(9,result+8)
    n.serialize(sn.Value("q",Fraction(0),result),"Dec")
    return n.finish()

def bulk_program(count,value,write=None,vector=True,tight=True,wide=False):
    n=sn.Native("main = 0");c=n.c;buf=ByteBuffer(n,count)
    if vector and wide:buf.fill_wide(value)
    elif vector:buf.fill_vector(value)
    else:buf.fill_constant(value)
    if write is not None:
        lo,hi,step,replacement=write
        buf.write_range_constant(n.num(lo),n.num(hi),n.num(step),replacement,tight=tight)
    # Verify both the exact sum and a position-sensitive checksum; a
    # misplaced write can preserve the sum but not the weighted checksum.
    reg=buf.sum_bytes_wide() if vector and wide else buf.sum_bytes_vector() if vector else buf.sum_bytes()
    total=n.alloc();c.store(reg,total);c.mov(9,1);c.store(9,total+8)
    c.mov(20,0)
    def weighted(i):
        buf.get(21,i)
        c.emit(0x9B000000|(i<<16)|(20<<10)|(21<<5)|20)
    counted(n,count,19,weighted)
    checksum=n.alloc();c.store(20,checksum);c.mov(9,1);c.store(9,checksum+8)
    buf.release()
    n.serialize(sn.Value("q",Fraction(0),total),"Dec")
    n.serialize(sn.Value("q",Fraction(0),checksum),"Dec")
    return n.finish()

def main():
    native=platform.machine().lower() in ("aarch64","arm64")
    # Off ARM64, qemu-aarch64 (user mode) runs the same images: a local check before using CI.
    qemu=None if native else shutil.which("qemu-aarch64")
    if not native and not qemu:
        raise SystemExit("Use hosted native ARM64 runner, or install qemu-aarch64")
    with tempfile.TemporaryDirectory() as d:
        root=Path(d); exe=root/"test.elf"; empty=root/"empty"; empty.mkdir()
        def run(image):
            exe.write_bytes(image);exe.chmod(0o755)
            return subprocess.run([x for x in (qemu,str(exe)) if x],capture_output=True,timeout=30,env=dict(os.environ,PATH=str(empty)))
        for count in (0,1,7,256,257,10000):
            p=run(program(count).image)
            assert p.returncode==0 and p.stdout==str(sum(i%256 for i in range(count))).encode(),(count,p.returncode,p.stdout,p.stderr)
        for count,value in ((1,0),(7,3),(10000,255)):
            source=f"main = t = [{value} | i <- 0..{count-1}]; >Out enc(Dec, sum(t))"
            p=run(CollectionNative(source).build().image)
            assert p.returncode==0 and p.stdout==str(count*value).encode(),(source,p.returncode,p.stdout,p.stderr)
        # AAM can eliminate an unobservable constant table entirely.
        for count,value in ((1,0),(7,3),(65537,255)):
            for operation,expected in (("len",count),("sum",count*value)):
                source=f"main = >Out enc(Dec, {operation}([{value} | i <- 0..{count-1}]))"
                for enabled in (False,True):
                    n=CollectionNative(source);n.aam=enabled
                    p=run(n.build().image)
                    assert p.returncode==0 and p.stdout==str(expected).encode(),(source,enabled,p.stdout,p.stderr)
                    assert bool(n.aam_decisions)==enabled
                    assert len(n.buffers)==(0 if enabled else 1)
        for expr,expected in (("sum(t)+3",24),("sum(t)*2",42),
                              ("sum(t)-30",-9),("sum(t)//4",5),
                              ("sum(t)%4",1),("t[sum(t)%7]",3)):
            source=f"main = t = [3 | i <- 0..6]; >Out enc(Dec, {expr})"
            p=run(CollectionNative(source).build().image)
            assert p.returncode==0 and p.stdout==str(expected).encode(),(source,p.returncode,p.stdout,p.stderr)
        for op in ("==","!=","<","<=",">",">="):
            for rhs in (20,21,22):
                # Dynamic match is not supported outside scatter; exercise
                # comparisons as until predicates instead.
                source=f"main = t = [3 | i <- 0..6]; >Out enc(Dec, until(x -> x {op} {rhs}, x -> x+1, sum(t), 3))"
                import operator
                compare={"==":operator.eq,"!=":operator.ne,"<":operator.lt,"<=":operator.le,">":operator.gt,">=":operator.ge}[op]
                expected=next((x for x in range(21,25) if compare(x,rhs)),None)
                for fused in (False,True):
                    n=CollectionNative(source);n.fused=fused;p=run(n.build().image)
                    if expected is None:assert p.returncode==2 and not p.stdout,(source,fused,p.stdout)
                    else:assert p.returncode==0 and p.stdout==str(expected).encode(),(source,fused,p.stdout,p.stderr)
        # Signed and wide operands: the comparison is one signed CMP of exact int64 numerators.
        for start,op,rhs,step,expected in ((-21,"<","0 - 23","x-1",-24),(-21,">=","0 - 18","x+1",-18),
                                           (-21,"==","0 - 21","x+1",-21),(-21,">","0","x+1",1)):
            source=f"main = t = [3 | i <- 0..6]; >Out enc(Dec, until(x -> x {op} {rhs}, x -> {step}, 0 - sum(t), 30))"
            for fused in (False,True):
                n=CollectionNative(source);n.fused=fused;p=run(n.build().image)
                assert p.returncode==0 and p.stdout==str(expected).encode(),(source,fused,p.returncode,p.stdout,p.stderr)
        for divisor in (1,2,4,8,16,32,3,7):
            for op in ("//","%"):
                source=f"main = t = [255 | i <- 0..16]; >Out enc(Dec, sum(t) {op} {divisor})"
                expected=4335//divisor if op=="//" else 4335%divisor
                for fused in (False,True):
                    n=CollectionNative(source);n.fused=fused;p=run(n.build().image)
                    assert p.returncode==0 and p.stdout==str(expected).encode(),(source,fused,p.stdout,p.stderr)
        for expr,expected in (
            ("until(x -> x == 10, x -> x+1, 0, 10)",10),
            ("until(x -> x == 0, x -> x+1, 0, 0)",0),
            ("until(x -> (x+1)*(x+1)>100, x -> x+1, 0, 100)",10),
            ("until(x -> x == 3, x -> x+1, 0, sum(t))",3)):
            source=f"main = t = [1 | i <- 0..6]; >Out enc(Dec, {expr})"
            p=run(CollectionNative(source).build().image)
            assert p.returncode==0 and p.stdout==str(expected).encode(),(source,p.returncode,p.stdout,p.stderr)
        source="main = >Out enc(Dec, until(x -> x == 10, x -> x+1, 0, 9))"
        p=run(CollectionNative(source).build().image)
        assert p.returncode==2 and not p.stdout,(p.returncode,p.stdout,p.stderr)
        for expr,expected in (
            ("scatter([1 | i <- 0..9], 2..3, (t,p) -> p*p..9 by p, (v,p) -> 0)",6),
            ("scatter([1 | i <- 0..9], 2..4, (t,p) -> t[p] == 1 ? true -> p*p..9 by p | false -> [], (v,p) -> 0)",6),
            ("scatter([3 | i <- 0..9], 5..2, (t,p) -> p..9, (v,p) -> 0)",30),
            ("scatter([1 | i <- 0..9], 2..2, (t,p) -> 0..9 by p, (v,p) -> 7)",40)):
            source=f"main = t = {expr}; >Out enc(Dec, sum(t))"
            p=run(CollectionNative(source).build().image)
            assert p.returncode==0 and p.stdout==str(expected).encode(),(source,p.returncode,p.stdout,p.stderr)
        for count in (1,7,8,9,15,16,17,31,32,33,63,64,65,127,128,129,255,256,257):
            for value in (0,1,127,128,255):
                for vector,wide in ((False,False),(True,False),(True,True)):
                    p=run(bulk_program(count,value,vector=vector,wide=wide).image)
                    expected=str(count*value)+str(value*count*(count-1)//2)
                    assert p.returncode==0 and p.stdout==expected.encode(),(count,value,vector,p.returncode,p.stdout,p.stderr)
        for write in ((0,16,1,255),(1,15,2,7),(0,16,3,7),
                      (5,4,1,7),(16,16,2**63-1,7),
                      (0,17,16,7),(0,18,16,7)):
            lo,hi,step,v=write
            data=[3]*17
            for i in range(lo,hi+1,step):data[i]=v
            expected=str(sum(data))+str(sum(i*x for i,x in enumerate(data)))
            for tight in (False,True):
                p=run(bulk_program(17,3,write,tight=tight).image)
                assert p.returncode==0 and p.stdout==expected.encode(),(write,tight,p.returncode,p.stdout,p.stderr)
        for write in ((-1,5,1,7),(0,17,1,7),(0,16,0,7),(0,16,-1,7)):
            for tight in (False,True):
                p=run(bulk_program(17,3,write,tight=tight).image)
                assert p.returncode==2 and not p.stdout,(write,tight,p.returncode,p.stdout)
        for expr,expected in (
            ("band(sum(t), 0 - sum(t))",1),
            ("bor(sum(t), 32)",53),
            ("shr(0 - sum(t), 2)",-6),
            ("shl(sum(t), 3)",168),
            ("band(0 - sum(t), 31)",11),
            ("band(7, 3)",3),
            ("shl(1, 24)",16777216)):
            source=f"main = t = [3 | i <- 0..6]; >Out enc(Dec, {expr})"
            p=run(CollectionNative(source).build().image)
            assert p.returncode==0 and p.stdout==str(expected).encode(),(source,p.returncode,p.stdout,p.stderr)
        # Shared source compiler must expose the same scalar operations
        # without requiring the collection frontend.
        for expr,expected in (("band(21, 0 - 21)",1),("bor(21,32)",53),
                              ("shr(0 - 21,2)",-6),("shl(21,3)",168),
                              ("21//4",5),("21%4",1)):
            for cls in (sn.Native,CollectionNative):
                p=run(cls(f"main = >Out enc(Dec, {expr})").build().image)
                assert p.returncode==0 and p.stdout==str(expected).encode(),(cls,expr,p.returncode,p.stdout,p.stderr)
        for source in ("main = >Out enc(Dec, sum([256 | i <- 0..3]))",
                       "main = >Out enc(Dec, sum([i | i <- 0..3]))"):
            try: CollectionNative(source).build()
            except direct.CompileError: pass
            else: raise AssertionError("unsupported comprehension accepted")
        for bad in ((-1,0),(8,0),(0,256),(0,-1)):
            p=run(program(8,bad).image)
            assert p.returncode==2 and not p.stdout,(bad,p.returncode,p.stdout)
    print("PASS native counted loops, U8 memory, bounds and value checks")
if __name__=="__main__":main()
