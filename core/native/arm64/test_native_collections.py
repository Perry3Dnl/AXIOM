"""Hosted ARM64 tests for generic collection primitives, not prime-count timing."""
import os
from pathlib import Path
import platform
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

def main():
    if os.environ.get("GITHUB_ACTIONS")!="true" or platform.machine().lower() not in ("aarch64","arm64"):
        raise SystemExit("Use hosted native ARM64 runner")
    with tempfile.TemporaryDirectory() as d:
        root=Path(d); exe=root/"test.elf"; empty=root/"empty"; empty.mkdir()
        def run(image):
            exe.write_bytes(image);exe.chmod(0o755)
            return subprocess.run([str(exe)],capture_output=True,timeout=5,env=dict(os.environ,PATH=str(empty)))
        for count in (0,1,7,256,257,10000):
            p=run(program(count).image)
            assert p.returncode==0 and p.stdout==str(sum(i%256 for i in range(count))).encode(),(count,p.returncode,p.stdout,p.stderr)
        for count,value in ((1,0),(7,3),(10000,255)):
            source=f"main = t = [{value} | i <- 0..{count-1}]; >Out enc(Dec, sum(t))"
            p=run(CollectionNative(source).build().image)
            assert p.returncode==0 and p.stdout==str(count*value).encode(),(source,p.returncode,p.stdout,p.stderr)
        for expr,expected in (("sum(t)+3",24),("sum(t)*2",42),
                              ("sum(t)-30",-9),("sum(t)//4",5),
                              ("sum(t)%4",1),("t[sum(t)%7]",3)):
            source=f"main = t = [3 | i <- 0..6]; >Out enc(Dec, {expr})"
            p=run(CollectionNative(source).build().image)
            assert p.returncode==0 and p.stdout==str(expected).encode(),(source,p.returncode,p.stdout,p.stderr)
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
