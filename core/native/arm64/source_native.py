"""Restricted AXIOM source -> inlined AArch64 instructions -> standalone Linux ELF.
No generated C, assembler, linker, interpreter or runtime library.
"""
import argparse
from dataclasses import dataclass
from fractions import Fraction
import json
from pathlib import Path
import struct
import sys
import direct

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"compiler"))
from axc import Compiler
from axc_parse import parse_module, CompileError as FrontendError

@dataclass(frozen=True)
class Value:
    kind: str
    value: object
    slot: int = -1
    limit: tuple = None  # optional conservative (absolute numerator, denominator) bounds

class Machine(direct.Code):
    def stack_address(self,reg,offset):
        super().immediate(reg,31,0)
        while offset:
            chunk=min(offset,4080)
            super().immediate(reg,reg,chunk)
            offset-=chunk
    def immediate(self,dest,source,value,subtract=False):
        if source==31 and value>=4096 and not subtract:
            self.stack_address(dest,value)
        else:
            super().immediate(dest,source,value,subtract)

class Native:
    def __init__(self,source,path=None):
        # The standard AXIOM frontend remains the language/type/effect checker.
        Compiler(source,str(path) if path else None).compile()
        parser,(defs,types)=parse_module(source)
        direct.need(not parser.uses,"native source imports not supported")
        self.defs={d.name:d for d in defs}
        self.c=Machine()
        self.c.words=[0xD503201F]*9 # patched stack prologue; labels remain stable
        self.used=0
        self.serial=0
        self.active=[]
        self.output=False
        self.fused=True
        self.bits=True
        self.integer_specialization=True

    def alloc(self,size=16):
        slot=self.used
        self.used+=(size+15)//16*16
        direct.need(self.used<=32752,"native stack resource limit")
        return slot
    def label(self):
        self.serial+=1
        return "s"+str(self.serial)+"-"
    def num(self,n):
        n=Fraction(n)
        direct.need(direct.MIN_I<=n.numerator<=direct.MAX_I and n.denominator<=direct.MAX_I,
                    "exact value outside native scalar range")
        slot=self.alloc()
        self.c.mov(9,n.numerator);self.c.store(9,slot)
        self.c.mov(9,n.denominator);self.c.store(9,slot+8)
        return Value("q",n,slot)
    def boolean(self,b):
        slot=self.alloc();self.c.mov(9,int(b));self.c.store(9,slot)
        return Value("b",bool(b),slot)
    def literal(self,text):
        raw=text.encode() if isinstance(text,str) else text
        slot=self.alloc()
        self.c.address(9,raw);self.c.store(9,slot)
        self.c.mov(9,len(raw));self.c.store(9,slot+8)
        return Value("t",raw,slot)
    def emit_write(self,v):
        direct.need(v.kind=="t","native Out requires text")
        direct.write(self.c,v.slot//8,1,self.label())
        self.output=True
    def copy(self,target,source):
        direct.need(target.kind==source.kind,"native branch kinds differ")
        if target.kind=="r":
            direct.need(set(target.value)==set(source.value),"native branch record shapes differ")
            for name in target.value:self.copy(target.value[name],source.value[name])
        elif target.kind=="s":
            direct.need(len(target.value)==len(source.value),"native branch sequence sizes differ")
            for a,b in zip(target.value,source.value):self.copy(a,b)
        else:
            self.c.load(9,source.slot);self.c.store(9,target.slot)
            if source.kind in ("q","t"):
                self.c.load(9,source.slot+8);self.c.store(9,target.slot+8)
    def fresh(self,v):
        if v.kind=="r":return Value("r",{k:self.fresh(x) for k,x in v.value.items()})
        if v.kind=="s":return Value("s",[self.fresh(x) for x in v.value])
        return Value(v.kind,v.value,self.alloc(),v.limit)
    def metadata(self,target,actual):
        if target.kind=="r":
            return Value("r",{k:self.metadata(x,actual.value[k]) for k,x in target.value.items()})
        if target.kind=="s":
            return Value("s",[self.metadata(x,y) for x,y in zip(target.value,actual.value)])
        return Value(target.kind,actual.value,target.slot,actual.limit)

    def merged(self,target,actual,alternatives):
        """Conservative bounds over every native branch, not just the representative input."""
        if target.kind=="r":
            return Value("r",{k:self.merged(v,actual.value[k],[a.value[k] for a in alternatives])
                              for k,v in target.value.items()})
        if target.kind=="s":
            return Value("s",[self.merged(v,actual.value[i],[a.value[i] for a in alternatives])
                              for i,v in enumerate(target.value)])
        if target.kind=="q":
            limits=[a.limit if a.limit is not None else (abs(a.value.numerator),a.value.denominator)
                    for a in alternatives]
            bound=(max(x[0] for x in limits),max(x[1] for x in limits))
        elif target.kind=="b":bound=(1,1)
        else:raise direct.CompileError("dynamic branch result kind unsupported")
        return Value(target.kind,actual.value,target.slot,bound)

    def rational_arithmetic(self,op,a,b=None):
        direct.need(a.kind=="q" and (b is None or b.kind=="q"),"native numeric operands required")
        av=a.value;bv=b.value if b else Fraction(0)
        direct.need(op!="/" or bv!=0,"native division by zero")
        an,ad=av.numerator,av.denominator
        bn,bd=bv.numerator,bv.denominator
        if op in ("+","-"):
            terms=[an*bd,bn*ad]
            n=terms[0]+terms[1] if op=="+" else terms[0]-terms[1];d=ad*bd
        elif op=="*":terms=[];n=an*bn;d=ad*bd
        elif op=="/":terms=[];n=an*bd;d=ad*bn
        elif op=="neg":terms=[];n=-an;d=ad
        else:raise direct.CompileError("unsupported native numeric operator "+op)
        bounds=None
        if a.limit is not None or (b is not None and b.limit is not None):
            aa=a.limit if a.limit is not None else (abs(an),ad)
            bb=b.limit if b is not None and b.limit is not None else (abs(bn),bd)
            direct.need(op!="/" or b.limit is None,"dynamic native divisors unsupported")
            if op in ("+","-"):bounds=(aa[0]*bb[1]+bb[0]*aa[1],aa[1]*bb[1])
            elif op=="*":bounds=(aa[0]*bb[0],aa[1]*bb[1])
            elif op=="/":bounds=(aa[0]*bb[1],aa[1]*bb[0])
            else:bounds=aa
            direct.need(bounds[0]<=direct.MAX_I and 0<bounds[1]<=direct.MAX_I,
                        "dynamic exact intermediate exceeds native scalar range")
        for x in terms+[n]:
            direct.need(direct.MIN_I<=x<=direct.MAX_I,"exact intermediate outside native scalar range")
        direct.need(0<abs(d)<=direct.MAX_I,"exact denominator outside native scalar range")
        direct.need(d>0 or direct.MIN_I<=-n<=direct.MAX_I,"native sign normalization exceeds range")
        c=self.c
        c.load(9,a.slot);c.load(10,a.slot+8)
        def mul(dest,x,y):c.emit(0x9B007C00|(y<<16)|(x<<5)|dest)
        if op=="neg":c.emit(0xCB0003E0|(9<<16)|9)
        else:
            c.load(11,b.slot);c.load(12,b.slot+8)
            if op=="/":c.branch("native-failure","zero",11)
            if op in ("+","-"):
                mul(13,9,12);mul(14,11,10)
                c.emit((0x8B000000 if op=="+" else 0xCB000000)|(14<<16)|(13<<5)|9)
                mul(10,10,12)
            elif op=="*":mul(9,9,11);mul(10,10,12)
            else:mul(9,9,12);mul(10,10,11)
        direct.normalize(c,self.label())
        slot=self.alloc();c.store(9,slot);c.store(10,slot+8)
        return Value("q",Fraction(n,d),slot,bounds)

    def scalar_compare(self,op,a,b):
        direct.need(a.kind==b.kind and a.kind in ("q","b"),"native comparison kinds")
        c=self.c
        c.load(9,a.slot);c.load(10,b.slot)
        if a.kind=="q":
            aa=a.limit if a.limit is not None else (abs(a.value.numerator),a.value.denominator)
            bb=b.limit if b.limit is not None else (abs(b.value.numerator),b.value.denominator)
            direct.need(aa[0]*bb[1]<=direct.MAX_I and bb[0]*aa[1]<=direct.MAX_I,
                        "dynamic comparison intermediate exceeds range")
            direct.need(abs(a.value.numerator*b.value.denominator)<=direct.MAX_I and
                        abs(b.value.numerator*a.value.denominator)<=direct.MAX_I,
                        "native comparison intermediate exceeds range")
            c.load(11,a.slot+8);c.load(12,b.slot+8)
            c.emit(0x9B007C00|(12<<16)|(9<<5)|9)
            c.emit(0x9B007C00|(11<<16)|(10<<5)|10)
        c.emit(0xEB00001F|(10<<16)|(9<<5))
        cond={"==":0,"!=":1,"<":11,"<=":13,">":12,">=":10}[op]
        p=self.label();c.branch(p+"true","cond",cond)
        c.mov(9,0);c.branch(p+"done")
        c.mark(p+"true");c.mov(9,1);c.mark(p+"done")
        slot=self.alloc();c.store(9,slot)
        f={"==":lambda:a.value==b.value,"!=":lambda:a.value!=b.value,
           "<":lambda:a.value<b.value,"<=":lambda:a.value<=b.value,
           ">":lambda:a.value>b.value,">=":lambda:a.value>=b.value}[op]
        return Value("b",f(),slot,(1,1) if a.limit is not None or b.limit is not None else None)

    def bit_integer(self,op,args):
        direct.need(len(args)==2,"native bit operator arity")
        a,b=args;aa=self.int_bound(a);bb=self.int_bound(b)
        c=self.c;c.load(11,a.slot);c.load(12,b.slot)
        if op in ("band","bor"):
            # Infinite two's complement agrees with signed int64 for
            # binary bitwise operations on representable signed operands.
            width=max(aa.bit_length(),bb.bit_length())
            bound=min(direct.MAX_I,(1<<width)-1) if width<63 else direct.MAX_I
            # A negative result can be one larger in absolute magnitude.
            bound=min(direct.MAX_I,bound+1)
            c.emit({"band":0x8A000000,"bor":0xAA000000}[op]|(12<<16)|(11<<5)|13)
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
            v={"band":lambda:x&y,"bor":lambda:x|y,
               "shl":lambda:x<<y,"shr":lambda:x>>y}[op]()
            direct.need(-direct.MAX_I<=v<=direct.MAX_I,"native bit result range")
            return Value("q",Fraction(v),result.slot)
        return result

    def int_bound(self,v):
        direct.need(v.kind=="q" and v.value.denominator==1 and
                    (v.limit is None or v.limit[1]==1),"native bounded integer required")
        return v.limit[0] if v.limit is not None else abs(v.value.numerator)

    def runtime_int(self,reg,bound):
        slot=self.alloc();self.c.store(reg,slot);self.c.mov(9,1);self.c.store(9,slot+8)
        return Value("q",Fraction(0),slot,(bound,1))

    def arithmetic(self,op,a,b=None):
        if not self.integer_specialization:return self.rational_arithmetic(op,a,b)
        if op not in ("//","%") and (a.kind!="q" or a.value.denominator!=1 or (a.limit is not None and a.limit[1]!=1) or (b is not None and (b.kind!="q" or b.value.denominator!=1 or (b.limit is not None and b.limit[1]!=1))) or op=="/"):
            return self.rational_arithmetic(op,a,b)
        if a.limit is None and (b is None or b.limit is None) and op in ("//","%"):
            self.int_bound(a);self.int_bound(b)
            direct.need(a.value>=0 and b.value>0,"native nonnegative division")
            c=self.c;c.load(11,a.slot);c.load(12,b.slot)
            c.emit(0x9AC00800|(12<<16)|(11<<5)|13)
            if op=="%":c.emit(0x9B008000|(12<<16)|(11<<10)|(13<<5)|13)
            slot=self.alloc();c.store(13,slot);c.mov(9,1);c.store(9,slot+8)
            return Value("q",Fraction(int(a.value)//int(b.value) if op=="//" else int(a.value)%int(b.value)),slot)
        if a.limit is None and (b is None or b.limit is None) and op not in ("//","%"):
            # Preserve the rational path for static metadata: legacy branch
            # joins can carry a representative rather than a proven value.
            return self.rational_arithmetic(op,a,b)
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
        if a.limit is None and b.limit is None:return self.scalar_compare(op,a,b)
        direct.need(self.integer_specialization,"dynamic integer comparison disabled")
        if a.kind=="b" or any(v.value.denominator!=1 or (v.limit is not None and v.limit[1]!=1) for v in (a,b)):
            return self.scalar_compare(op,a,b)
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
        return Value("b",False,slot,(1,1))

    def call(self,name,args):
        direct.need(name in self.defs,"unsupported native call "+name)
        direct.need(name not in self.active and len(self.active)<32,"native recursive calls unsupported")
        d=self.defs[name]
        direct.need(len(args)==len(d.params),"native call arity")
        self.active.append(name)
        try:return self.body(d.body,{param[0]:v for param,v in zip(d.params,args)})
        finally:self.active.pop()

    def body(self,items,env):
        env=dict(env);result=None
        for item in items:
            if item.kind=="bind":env[item.name]=self.expr(item.expr,env)
            elif item.kind=="need":
                v=self.expr(item.cond,env)
                direct.need(v.kind=="b" and v.value,"need fails for native literal inputs")
                self.c.load(9,v.slot);self.c.branch("native-failure","zero",9)
            elif item.kind=="stmt":result=self.expr(item.expr,env)
            else:raise direct.CompileError("unsupported native body "+item.kind)
        direct.need(result is not None,"native body has no result")
        return result

    def expr(self,e,env):
        k=e.kind
        if k=="int":return self.num(e.value)
        if k=="bool":return self.boolean(e.value)
        if k=="text":return self.literal(e.value)
        if k=="name":
            if e.name in env:return env[e.name]
            return self.call(e.name,[])
        if k=="field":
            a=self.expr(e.a,env)
            direct.need(a.kind=="r" and e.name in a.value,"native record field")
            return a.value[e.name]
        if k=="rec":return Value("r",{name:self.expr(x,env) for name,x in e.fields})
        if k=="seq":return Value("s",[self.expr(x,env) for x in e.items])
        if k=="assert":return self.expr(e.a,env) # static assertion checked by frontend
        if k=="as":
            v=self.expr(e.a,env)
            direct.need(e.t[0]=="NameT" and e.t[1] in ("N","I","U8","Q"),
                        "unsupported native cast target")
            direct.need(v.kind=="q","native numeric cast kind")
            name=e.t[1]
            direct.need(name=="Q" or v.value.denominator==1,"native cast is not integral")
            direct.need(name!="N" or v.value>=0,"native cast outside N")
            direct.need(name!="U8" or 0<=v.value<=255,"native cast outside U8")
            return v
        if k=="block":return self.body(e.items,env)
        if k=="neg":return self.arithmetic("neg",self.expr(e.a,env))
        if k in ("bin","cmp"):
            a=self.expr(e.a,env);b=self.expr(e.b,env)
            if e.op in ("==","!=","<","<=",">",">="):return self.compare(e.op,a,b)
            return self.arithmetic(e.op,a,b)
        if k=="call":
            if self.bits and e.fn in ("band","bor","shl","shr"):
                return self.bit_integer(e.fn,[self.expr(x,env) for x in e.args])
            if e.fn=="len":
                a=self.expr(e.args[0],env);direct.need(a.kind=="s","native len requires fixed sequence")
                return self.num(len(a.value))
            return self.call(e.fn,[self.expr(x,env) for x in e.args])
        if k=="index":
            a=self.expr(e.a,env);i=self.expr(e.i,env)
            direct.need(a.kind=="s" and i.kind=="q" and i.value.denominator==1,
                        "native fixed sequence index")
            ix=int(i.value);direct.need(0<=ix<len(a.value),"native sequence index out of bounds")
            return a.value[ix]
        if k=="match":
            subject=self.expr(e.subject,env)
            direct.need(subject.kind in ("b","q"),"native literal match subject")
            end=self.label()+"join"
            phi=None;selected=None;covered=False;alternatives=[]
            for pat,body,pos in e.arms:
                direct.need(not covered,"native arms after wildcard")
                p=self.label();tag,value=pat
                if tag=="lit":
                    want=self.boolean(value) if isinstance(value,bool) else self.num(value)
                    eq=self.compare("==",subject,want)
                    self.c.load(9,eq.slot);self.c.branch(p+"next","zero",9)
                    applies=subject.value==value
                elif tag in ("any","var"):
                    applies=True;covered=True
                else:raise direct.CompileError("native failure patterns unsupported")
                local=dict(env)
                if tag=="var":local[value]=subject
                result=self.expr(body,local)
                alternatives.append(result)
                if phi is None:phi=self.fresh(result)
                self.copy(phi,result)
                if selected is None and applies:selected=result
                self.c.branch(end)
                self.c.mark(p+"next")
            direct.need(selected is not None,"native match is nonexhaustive for literal input")
            if not covered:self.c.branch("native-failure")
            self.c.mark(end)
            return self.merged(phi,selected,alternatives) if subject.limit is not None else self.metadata(phi,selected)
        if k=="enc":
            direct.need(e.rep in ("Json","Dec"),"native text representation")
            return Value("encoded",(self.expr(e.a,env),e.rep))
        if k=="write":
            direct.need(e.dev=="Out" and e.target is None,"native only supports Out")
            value=self.expr(e.value,env)
            if value.kind=="encoded":self.serialize(*value.value)
            else:self.emit_write(value)
            return self.num(0)
        raise direct.CompileError("unsupported native source node "+k)

    def serialize(self,v,rep="Json"):
        if v.kind=="r":
            direct.need(rep=="Json","native record needs JSON")
            self.emit_write(self.literal("{"))
            for i,(name,field) in enumerate(sorted(v.value.items())):
                if i:self.emit_write(self.literal(","))
                self.emit_write(self.literal(json.dumps(name,ensure_ascii=False)+":"))
                self.serialize(field,rep)
            self.emit_write(self.literal("}"))
        elif v.kind=="s":
            direct.need(rep=="Json","native sequence needs JSON")
            self.emit_write(self.literal("["))
            for i,field in enumerate(v.value):
                if i:self.emit_write(self.literal(","))
                self.serialize(field,rep)
            self.emit_write(self.literal("]"))
        elif v.kind=="q":
            dest=self.alloc();buffer=self.alloc(64)
            fraction=v.value.denominator!=1
            p=self.label()
            self.c.load(9,v.slot+8);self.c.mov(10,1)
            self.c.emit(0xEB00001F|(10<<16)|(9<<5))
            self.c.branch(p+"integer","cond",0)
            direct.number_text(self.c,v.slot//8,dest//8,1,buffer+64,self.label(),True,rep=="Json")
            self.c.branch(p+"done")
            self.c.mark(p+"integer")
            direct.number_text(self.c,v.slot//8,dest//8,1,buffer+64,self.label(),False,False)
            self.c.mark(p+"done")
            self.emit_write(Value("t",None,dest))
        else:raise direct.CompileError("native serializer supports numeric records/sequences only")

    def build(self,entry="main"):
        direct.need(entry in self.defs,"missing native entry")
        self.call(entry,[])
        return self.finish()

    def finish(self):
        """Finalize already-emitted code; also used by native benchmark instrumentation."""
        self.c.mov(0,0);self.c.mov(8,93);self.c.emit(0xD4000001)
        self.c.mark("io-error");self.c.mov(0,1);self.c.mov(8,93);self.c.emit(0xD4000001)
        self.c.mark("native-failure");self.c.mov(0,2);self.c.mov(8,93);self.c.emit(0xD4000001)
        remaining=(self.used+15)//16*16
        at=0
        while remaining:
            chunk=min(4080,remaining)
            self.c.words[at]=0xD1000000|(chunk<<10)|(31<<5)|31
            remaining-=chunk;at+=1
        code,literals=self.c.finish()
        size=direct.TEXT+len(code)+len(literals)
        ident=b"\x7fELF"+bytes((2,1,1,0,0))+b"\0"*7
        header=struct.pack("<16sHHIQQQIHHHHHH",ident,2,183,1,direct.BASE+direct.TEXT,64,0,0,64,56,2,0,0,0)
        load=struct.pack("<IIQQQQQQ",1,5,0,direct.BASE,direct.BASE,size,size,0x1000)
        stack=struct.pack("<IIQQQQQQ",0x6474E551,6,0,0,0,0,0,16)
        image=(header+load+stack).ljust(direct.TEXT,b"\0")+code+literals
        return direct.Compiled(image,code,self.used)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path);p.add_argument("-o",required=True,type=Path)
    p.add_argument("--entry",default="main")
    a=p.parse_args()
    try:
        result=Native(a.source.read_text(),a.source).build(a.entry)
        with a.o.open("xb") as out:out.write(result.image)
        a.o.chmod(0o755)
    except (ValueError,OSError,FrontendError) as error:
        print("native-source:",error,file=sys.stderr);return 2
    return 0
if __name__=="__main__":raise SystemExit(main())
