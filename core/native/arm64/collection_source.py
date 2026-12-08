"""Restricted source-driven compact collections, extending the direct emitter.
Only constant U8 comprehensions over literal-bounded ranges, len and sum.
The normal AXIOM frontend checks source first. Other collection forms reject.
"""
from fractions import Fraction
import direct
import source_native as sn
from native_collections import ByteBuffer,counted
from axrepresentation import constant_reduction

class CollectionNative(sn.Native):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.buffers=[]
        self.aam=True
        self.aam_decisions=[]
        self.bulk=True
        self.vector=True
        self.tight=False
        self.wide=True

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
        if e.kind=="call" and e.fn=="isqrt" and len(e.args)==1:
            # Exact integer square root at run time: a float estimate, then corrected with exact
            # integer squares (r*r <= n < (r+1)*(r+1)); n < 0 is a failure.
            v=self.expr(e.args[0],env);bound=self.int_bound(v)
            c=self.c;c.load(11,v.slot)
            c.emit(0xF100001F|(11<<5));c.branch("native-failure","cond",11)
            c.emit(0x9E220000|(11<<5)|0)        # scvtf d0, x11
            c.emit(0x1E61C000|(0<<5)|0)         # fsqrt d0, d0
            c.emit(0x9E790000|(0<<5)|12)        # fcvtzu x12, d0
            top=self.label()+"isqrt-down";up=self.label()+"isqrt-up";done=self.label()+"isqrt-done"
            c.mark(top)
            c.emit(0x9B007C00|(12<<16)|(12<<5)|13)               # mul x13, x12, x12
            c.emit(0xEB00001F|(11<<16)|(13<<5));c.branch(up,"cond",9)   # r*r <= n (unsigned)
            c.immediate(12,12,1,True);c.branch(top)
            c.mark(up)
            c.immediate(14,12,1)
            c.emit(0x9B007C00|(14<<16)|(14<<5)|13)               # (r+1)^2 < 2^64 for n < 2^63
            c.emit(0xEB00001F|(11<<16)|(13<<5));c.branch(done,"cond",8)  # > n: done
            c.emit(0xAA0003E0|(14<<16)|12);c.branch(up)
            c.mark(done)
            from math import isqrt
            return self.runtime_int(12,isqrt(bound))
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
            # A fresh constant comprehension consumed directly by a reduction
            # has no observable intermediate storage. Evaluate both endpoints
            # and retain the same admitted domain before replacing allocation.
            arg=e.args[0]
            if self.aam and arg.kind=="comp" and len(arg.clauses)==1:
                clause=arg.clauses[0]
                if (clause[0]=="gen" and clause[2].kind=="range" and clause[2].step is None
                        and arg.head.kind=="int" and 0<=arg.head.value<=255):
                    r=clause[2]
                    # Only literal bounds here: evaluating speculative
                    # expressions could duplicate effects or failures.
                    if r.lo.kind=="int" and r.hi.kind=="int":
                        lo,hi=r.lo.value,r.hi.value
                        if 0<=lo<=hi<=direct.MAX_I and hi-lo+1<=1<<30:
                            result=constant_reduction(e.fn,hi-lo+1,arg.head.value)
                            if result<=direct.MAX_I:
                                self.aam_decisions.append("constant-"+e.fn)
                                return self.num(result)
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
