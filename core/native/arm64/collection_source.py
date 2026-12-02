"""Restricted source-driven compact collections, extending the direct emitter.
Only constant U8 comprehensions over literal-bounded ranges, len and sum.
The normal AXIOM frontend checks source first. Other collection forms reject.
"""
from fractions import Fraction
import direct
import source_native as sn
from native_collections import ByteBuffer,counted

class CollectionNative(sn.Native):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.buffers=[]

    def expr(self,e,env):
        if e.kind in ("match","as","assert","and","or","not","index"):
            raise direct.CompileError("unsupported collection expression "+e.kind)
        if e.kind=="comp":
            direct.need(len(e.clauses)==1 and e.clauses[0][0]=="gen",
                        "native collection needs one range generator")
            _,name,r,_=e.clauses[0]
            direct.need(r.kind=="range" and r.lo.kind=="int" and r.hi.kind=="int" and r.step is None,
                        "native collection needs literal unit-step range")
            direct.need(e.head.kind=="int" and 0<=e.head.value<=255,
                        "native collection needs constant U8 element")
            lo,hi=r.lo.value,r.hi.value
            direct.need(0<=lo<=hi<=direct.MAX_I,"native collection range unsupported")
            count=hi-lo+1
            buf=ByteBuffer(self,count)
            self.buffers.append(buf)
            def fill(i):
                self.c.mov(21,e.head.value)
                buf.put(i,21)
            counted(self,count,19,fill)
            return sn.Value("buffer",(buf,count))
        if e.kind=="call" and e.fn in ("len","sum") and len(e.args)==1:
            a=self.expr(e.args[0],env)
            if a.kind=="buffer":
                buf,count=a.value
                if e.fn=="len":return self.num(count)
                direct.need(count*255<=direct.MAX_I,"native sum bound")
                c=self.c;c.mov(20,0)
                def accumulate(i):
                    buf.get(21,i)
                    c.emit(0x8B000000|(21<<16)|(20<<5)|20)
                counted(self,count,19,accumulate)
                slot=self.alloc();c.store(20,slot);c.mov(9,1);c.store(9,slot+8)
                return sn.Value("q",Fraction(0),slot,(count*255,1))
            raise direct.CompileError("collection len/sum requires native compact buffer")
        # Reject operations that would use representative metadata as actual result.
        if e.kind=="name" and e.name in env:
            return env[e.name]
        return super().expr(e,env)

    def arithmetic(self,op,a,b=None):
        direct.need(a.limit is None and (b is None or b.limit is None),
                    "dynamic collection arithmetic not yet supported")
        return super().arithmetic(op,a,b)

    def compare(self,op,a,b):
        direct.need(a.limit is None and b.limit is None,"dynamic collection comparison unsupported")
        return super().compare(op,a,b)

    def body(self,items,env):
        # No branching or guards around allocations until ownership analysis exists.
        direct.need(all(i.kind!="need" for i in items),"collection guards unsupported")
        return super().body(items,env)

    def build(self,entry="main"):
        self.call(entry,[])
        for buf in reversed(self.buffers):buf.release()
        return self.finish()

    def call(self,name,args):
        direct.need(name=="main" and not args,"collection user calls not yet supported")
        return super().call(name,args)
