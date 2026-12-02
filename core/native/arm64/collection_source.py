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
        if e.kind in ("match","as","assert","and","or","not"):
            raise direct.CompileError("unsupported collection expression "+e.kind)
        if e.kind=="call" and e.fn=="until":
            return self.until_scalar(e,env)
        if e.kind=="index":
            a=self.expr(e.a,env); i=self.expr(e.i,env)
            direct.need(a.kind=="buffer","native index requires compact buffer")
            self.int_bound(i)
            self.c.load(19,i.slot)
            a.value[0].get(21,19)
            return self.runtime_int(21,255)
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

    def until_scalar(self,e,env):
        # Restricted scalar affine recurrence. No effects, allocations or
        # arbitrary calls inside either lambda. Bound is proved before emission.
        direct.need(len(e.args)==4,"native until arity")
        pred,step,initial,maximum=e.args
        for lam in (pred,step):
            direct.need(lam.kind=="lam" and len(lam.params)==1 and
                        len(lam.body)==1 and lam.body[0].kind=="stmt",
                        "native until requires single-expression unary lambdas")
        def pure(x):
            if x.kind in ("int","bool","name"):return
            if x.kind in ("bin","cmp"):
                direct.need(x.op in ("+","-","*","//","%","==","!=","<","<=",">",">="),
                            "unsupported native until operator")
                pure(x.a);pure(x.b);return
            if x.kind=="neg":pure(x.a);return
            raise direct.CompileError("unsupported native until lambda expression "+x.kind)
        p=pred.body[0].expr; q=step.body[0].expr
        pure(p);pure(q)
        direct.need(q.kind=="bin" and q.op in ("+","-") and
                    q.a.kind=="name" and q.a.name==step.params[0] and q.b.kind=="int",
                    "native until requires state +/- integer literal")
        s0=self.expr(initial,env); m=self.expr(maximum,env)
        sb=self.int_bound(s0); mb=self.int_bound(m)
        bound=sb+mb*abs(q.b.value)
        direct.need(bound<=direct.MAX_I,"native until state exceeds int64")
        c=self.c
        c.load(11,m.slot);c.emit(0xF100001F|(11<<5))
        c.branch("native-failure","cond",11)
        c.load(11,s0.slot)
        state=self.runtime_int(11,bound)
        counter=self.alloc();c.mov(9,0);c.store(9,counter)
        top=self.label()+"until";done=self.label()+"done"
        c.mark(top)
        # Reject implicit zero-argument calls from names in these lambdas.
        def local_expr(x,local):
            def names(y):
                if y.kind=="name":direct.need(y.name in local,"unknown native until capture")
                elif y.kind in ("bin","cmp"):names(y.a);names(y.b)
                elif y.kind=="neg":names(y.a)
            names(x)
            return self.expr(x,local)
        condition=local_expr(p,{**env,pred.params[0]:state})
        direct.need(condition.kind=="b","native until predicate must return B")
        c.load(9,condition.slot);c.branch(done,"nonzero",9)
        c.load(11,counter);c.load(12,m.slot)
        c.emit(0xEB00001F|(12<<16)|(11<<5))
        c.branch("native-failure","cond",0) # unhandled !Bound; no recovery yet
        next_state=local_expr(q,{**env,step.params[0]:state})
        self.int_bound(next_state)
        c.load(11,next_state.slot);c.store(11,state.slot)
        c.load(11,counter);c.immediate(11,11,1);c.store(11,counter)
        c.branch(top);c.mark(done)
        return state

    def int_bound(self,v):
        direct.need(v.kind=="q" and v.value.denominator==1 and
                    (v.limit is None or v.limit[1]==1),"native bounded integer required")
        return v.limit[0] if v.limit is not None else abs(v.value.numerator)

    def runtime_int(self,reg,bound):
        slot=self.alloc();self.c.store(reg,slot);self.c.mov(9,1);self.c.store(9,slot+8)
        return sn.Value("q",Fraction(0),slot,(bound,1))

    def arithmetic(self,op,a,b=None):
        if a.limit is None and (b is None or b.limit is None) and op not in ("//","%"):
            return super().arithmetic(op,a,b)
        aa=self.int_bound(a);bb=self.int_bound(b) if b is not None else 0
        direct.need(op in ("+","-","*","neg","//","%"),"unsupported bounded integer operator")
        bound=aa+bb if op in ("+","-") else aa*bb if op=="*" else aa
        if op=="%":bound=bb
        direct.need(bound<=direct.MAX_I,"native integer bound exceeds int64")
        c=self.c;c.load(11,a.slot)
        if b is not None:c.load(12,b.slot)
        if op in ("//","%"):
            # Restrict division to nonnegative numerator and positive divisor;
            # other signed floor semantics are not implemented yet.
            for reg,cond in ((11,11),(12,13)):
                c.emit(0xF100001F|(reg<<5))
                c.branch("native-failure","cond",cond)
            c.emit(0x9AC00800|(12<<16)|(11<<5)|13)
            if op=="%":c.emit(0x9B008000|(12<<16)|(11<<10)|(13<<5)|13)
        elif op=="neg":c.emit(0xCB0003E0|(11<<16)|13)
        else:
            c.emit({"+":0x8B000000,"-":0xCB000000,"*":0x9B007C00}[op]|(12<<16)|(11<<5)|13)
        return self.runtime_int(13,bound)

    def compare(self,op,a,b):
        if a.limit is None and b.limit is None:return super().compare(op,a,b)
        self.int_bound(a);self.int_bound(b)
        c=self.c;c.load(11,a.slot);c.load(12,b.slot)
        c.emit(0xEB00001F|(12<<16)|(11<<5))
        cond={"==":0,"!=":1,"<":11,"<=":13,">":12,">=":10}[op]
        p=self.label();c.branch(p+"true","cond",cond)
        c.mov(9,0);c.branch(p+"done");c.mark(p+"true");c.mov(9,1);c.mark(p+"done")
        slot=self.alloc();c.store(9,slot)
        return sn.Value("b",False,slot,(1,1))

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
