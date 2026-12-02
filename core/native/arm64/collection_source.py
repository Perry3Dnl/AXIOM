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
        self.bulk=True
        self.vector=True
        self.tight=False
        self.wide=True
        self.fused=True
        self.bits=True

    def expr(self,e,env):
        if e.kind in ("assert","and","or","not"):
            raise direct.CompileError("unsupported collection expression "+e.kind)
        if e.kind=="as":
            v=self.expr(e.a,env)
            direct.need(e.t[0]=="NameT" and e.t[1] in ("N","I","U8"),"native integer cast")
            self.int_bound(v)
            c=self.c;c.load(11,v.slot)
            if e.t[1]!="I":
                c.emit(0xF100001F|(11<<5));c.branch("native-failure","cond",11)
            if e.t[1]=="U8":
                c.mov(12,255);c.emit(0xEB00001F|(12<<16)|(11<<5));c.branch("native-failure","cond",8)
            return v
        if e.kind=="match":
            # Only compile-time fixed branch selection. Conditions must not
            # depend on dynamic values. The standard frontend checks both arms.
            subject=self.expr(e.subject,env)
            direct.need(subject.kind=="b" and subject.limit is None,"native match requires static Boolean")
            direct.need(len(e.arms)==2 and all(p[0]=="lit" and isinstance(p[1],bool) for p,_,_ in e.arms)
                        and {p[1] for p,_,_ in e.arms}=={True,False},"native static Boolean match arms")
            # Verify the runtime condition agrees with specialization.
            self.c.load(9,subject.slot)
            self.c.branch("native-failure","zero" if subject.value else "nonzero",9)
            return self.expr(next(b for p,b,_ in e.arms if p[1]==subject.value),env)
        if self.bits and e.kind=="call" and e.fn in ("band","bor","bxor","shl","shr"):
            return self.bit_integer(e.fn,[self.expr(x,env) for x in e.args])
        if e.kind=="call" and e.fn=="scatter":
            return self.scatter_range(e,env)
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
            direct.need(r.kind=="range" and r.step is None,
                        "native collection needs literal unit-step range")
            direct.need(e.head.kind=="int" and 0<=e.head.value<=255,
                        "native collection needs constant U8 element")
            low=self.expr(r.lo,env); high=self.expr(r.hi,env)
            direct.need(low.limit is None and high.limit is None,"native collection needs static capacity")
            self.int_bound(low);self.int_bound(high)
            lo,hi=int(low.value),int(high.value)
            direct.need(0<=lo<=hi<=direct.MAX_I,"native collection range unsupported")
            count=hi-lo+1
            buf=ByteBuffer(self,count)
            self.buffers.append(buf)
            def fill(i):
                self.c.mov(21,e.head.value)
                buf.put(i,21)
            if self.bulk and self.vector and self.wide:buf.fill_wide(e.head.value)
            elif self.bulk and self.vector:buf.fill_vector(e.head.value)
            elif self.bulk:buf.fill_constant(e.head.value)
            else:counted(self,count,19,fill)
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
                if self.bulk and self.vector and self.wide:total=buf.sum_bytes_wide()
                elif self.bulk and self.vector:total=buf.sum_bytes_vector()
                elif self.bulk:total=buf.sum_bytes()
                else:
                    counted(self,count,19,accumulate);total=20
                slot=self.alloc();c.store(total,slot);c.mov(9,1);c.store(9,slot+8)
                return sn.Value("q",Fraction(0),slot,(count*255,1))
            raise direct.CompileError("collection len/sum requires native compact buffer")
        # Reject operations that would use representative metadata as actual result.
        if e.kind=="name" and e.name in env:
            return env[e.name]
        return super().expr(e,env)

    def range_loop(self,lo,hi,step,body):
        # Inclusive increasing integer range; empty when lo > hi.
        # Save induction variable in its own slot: nested loops and index
        # operations may clobber any scratch register.
        bound=max(self.int_bound(lo),self.int_bound(hi))
        self.int_bound(step)
        c=self.c
        c.load(11,step.slot);c.emit(0xF100001F|(11<<5))
        c.branch("native-failure","cond",13)
        c.load(11,lo.slot);v=self.runtime_int(11,bound)
        top=self.label()+"range";done=self.label()+"done"
        c.mark(top)
        c.load(11,v.slot);c.load(12,hi.slot)
        c.emit(0xEB00001F|(12<<16)|(11<<5));c.branch(done,"cond",12)
        body(v)
        c.load(11,v.slot);c.load(12,step.slot)
        # Signed overflow on positive increment means mathematical next
        # value is above every representable upper endpoint: terminate.
        c.emit(0xAB000000|(12<<16)|(11<<5)|11)
        c.branch(done,"cond",6)
        c.store(11,v.slot);c.branch(top);c.mark(done)

    def range_values(self,r,env):
        direct.need(r.kind=="range","native scatter requires increasing range")
        return (self.expr(r.lo,env),self.expr(r.hi,env),
                self.expr(r.step,env) if r.step is not None else self.num(1))

    def scatter_range(self,e,env):
        direct.need(len(e.args)==4,"native scatter arity")
        initial,xs,g,f=e.args
        # Fresh comprehension only: no aliases to mutate.
        direct.need(initial.kind=="comp","native scatter requires fresh compact table")
        for lam in (g,f):
            direct.need(lam.kind=="lam" and len(lam.params)==2 and
                        len(lam.body)>=1 and lam.body[-1].kind=="stmt",
                        "native scatter requires expression lambdas")
        table=self.expr(initial,env);buf,count=table.value
        items=g.body
        if len(items)==1 and items[0].expr.kind=="block":
            items=items[0].expr.items
        direct.need(items and items[-1].kind=="stmt","native scatter block needs result")
        ge=items[-1].expr;fe=f.body[-1].expr
        direct.need(len(f.body)==1,"native scatter replacement must be pure literal")
        # Constant replacement guarantees compact U8 domain.
        direct.need(fe.kind=="int" and 0<=fe.value<=255,
                    "native scatter requires constant byte replacement")
        def safe(x,local):
            if x.kind=="int":return
            if x.kind=="name":
                direct.need(x.name in local,"unknown scatter capture");return
            if x.kind=="as":safe(x.a,local);return
            if x.kind in ("bin","cmp","index"):
                safe(x.a,local);safe(x.i if x.kind=="index" else x.b,local);return
            raise direct.CompileError("unsupported scatter expression "+x.kind)
        def outer(x):
            local={**env,g.params[0]:table,g.params[1]:x}
            for item in items[:-1]:
                if item.kind=="need":
                    safe(item.cond,local);v=self.expr(item.cond,local)
                    direct.need(v.kind=="b","native scatter guard");self.c.load(9,v.slot);self.c.branch("native-failure","zero",9)
                elif item.kind=="bind":
                    safe(item.expr,local);local[item.name]=self.expr(item.expr,local)
                else:raise direct.CompileError("unsupported scatter body")
            def indices(r):
                if r.kind=="seq" and not r.items:return
                direct.need(r.kind=="range","native scatter indices must be range or empty")
                for a in (r.lo,r.hi,r.step):
                    if a is not None:safe(a,local)
                def write(i):
                    self.c.load(19,i.slot);self.c.mov(21,fe.value);buf.put(19,21)
                bounds=self.range_values(r,local)
                if self.bulk:buf.write_range_constant(*bounds,fe.value,tight=self.tight)
                else:self.range_loop(*bounds,write)
            if ge.kind=="match":
                safe(ge.subject,local)
                cond=self.expr(ge.subject,local)
                direct.need(cond.kind=="b","native scatter requires Boolean match")
                direct.need(len(ge.arms)==2 and
                            {pat[1] for pat,_,_ in ge.arms if pat[0]=="lit"}=={True,False},
                            "native scatter requires exhaustive Boolean arms")
                for pat,arm,_ in ge.arms:
                    skip=self.label()+"skip"
                    self.c.load(9,cond.slot)
                    self.c.branch(skip,"zero" if pat[1] else "nonzero",9)
                    indices(arm);self.c.mark(skip)
            else:indices(ge)
        self.range_loop(*self.range_values(xs,env),outer)
        return table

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

    def bit_integer(self,op,args):
        direct.need(len(args)==2,"native bit operator arity")
        a,b=args;aa=self.int_bound(a);bb=self.int_bound(b)
        c=self.c;c.load(11,a.slot);c.load(12,b.slot)
        if op in ("band","bor","bxor"):
            # Infinite two's complement agrees with signed int64 for
            # binary bitwise operations on representable signed operands.
            width=max(aa.bit_length(),bb.bit_length())
            bound=min(direct.MAX_I,(1<<width)-1) if width<63 else direct.MAX_I
            # A negative result can be one larger in absolute magnitude.
            bound=min(direct.MAX_I,bound+1)
            c.emit({"band":0x8A000000,"bor":0xAA000000,"bxor":0xCA000000}[op]|(12<<16)|(11<<5)|13)
            # Reject INT64_MIN, which our absolute-bound representation cannot carry.
            c.mov(14,direct.MIN_I);c.emit(0xEB00001F|(14<<16)|(13<<5));c.branch("native-failure","cond",0)
        else:
            # Only provably bounded nonnegative shift counts; no modulo-64
            # hardware masking of language-level shift counts.
            direct.need(bb<=62,"native shift count bound")
            c.emit(0xF100001F|(12<<5));c.branch("native-failure","cond",11)
            bound=aa if op=="shr" else aa<<bb
            direct.need(bound<=direct.MAX_I,"native left shift exceeds int64 bound")
            c.emit((0x9AC02800 if op=="shr" else 0x9AC02000)|(12<<16)|(11<<5)|13)
        result=self.runtime_int(13,bound)
        if a.limit is None and b.limit is None:
            x,y=int(a.value),int(b.value)
            direct.need(op not in ("shl","shr") or y>=0,"native negative shift")
            v={"band":lambda:x&y,"bor":lambda:x|y,"bxor":lambda:x^y,
               "shl":lambda:x<<y,"shr":lambda:x>>y}[op]()
            direct.need(-direct.MAX_I<=v<=direct.MAX_I,"native bit result range")
            return sn.Value("q",Fraction(v),result.slot)
        return result

    def int_bound(self,v):
        direct.need(v.kind=="q" and v.value.denominator==1 and
                    (v.limit is None or v.limit[1]==1),"native bounded integer required")
        return v.limit[0] if v.limit is not None else abs(v.value.numerator)

    def runtime_int(self,reg,bound):
        slot=self.alloc();self.c.store(reg,slot);self.c.mov(9,1);self.c.store(9,slot+8)
        return sn.Value("q",Fraction(0),slot,(bound,1))

    def arithmetic(self,op,a,b=None):
        if a.limit is None and (b is None or b.limit is None) and op in ("//","%"):
            self.int_bound(a);self.int_bound(b)
            direct.need(a.value>=0 and b.value>0,"native nonnegative division")
            c=self.c;c.load(11,a.slot);c.load(12,b.slot)
            c.emit(0x9AC00800|(12<<16)|(11<<5)|13)
            if op=="%":c.emit(0x9B008000|(12<<16)|(11<<10)|(13<<5)|13)
            slot=self.alloc();c.store(13,slot);c.mov(9,1);c.store(9,slot+8)
            return sn.Value("q",Fraction(int(a.value)//int(b.value) if op=="//" else int(a.value)%int(b.value)),slot)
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
            if self.fused and b.limit is None and int(b.value)>0 and int(b.value)&(int(b.value)-1)==0:
                shift=int(b.value).bit_length()-1
                if op=="//":c.emit(0xD340FC00|(shift<<16)|(11<<5)|13) # LSR
                else:
                    c.mov(12,int(b.value)-1);c.emit(0x8A000000|(12<<16)|(11<<5)|13)
            else:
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
        if self.fused:
            c.emit(0x9A9F07E0|((cond^1)<<12)|9) # CSET X9,cond
        else:
            p=self.label();c.branch(p+"true","cond",cond)
            c.mov(9,0);c.branch(p+"done");c.mark(p+"true");c.mov(9,1);c.mark(p+"done")
        slot=self.alloc();c.store(9,slot)
        return sn.Value("b",False,slot,(1,1))

    def body(self,items,env):
        # No branching or guards around allocations until ownership analysis exists.
        env=dict(env);result=None
        for i in items:
            if i.kind=="need":
                v=self.expr(i.cond,env);direct.need(v.kind=="b","native guard needs Boolean")
                self.c.load(9,v.slot);self.c.branch("native-failure","zero",9)
            elif i.kind=="bind":env[i.name]=self.expr(i.expr,env)
            elif i.kind=="stmt":result=self.expr(i.expr,env)
            else:raise direct.CompileError("unsupported native body")
        direct.need(result is not None,"native body has no result");return result

    def build(self,entry="main"):
        self.call(entry,[])
        for buf in reversed(self.buffers):buf.release()
        return self.finish()

    def call(self,name,args):
        direct.need(all(a.kind=="q" for a in args),"native calls require numeric arguments")
        return super().call(name,args)
