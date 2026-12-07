"""Differential representation checks. Same host, same compiled bytecode.
Usage: python3 compiler/tests/test_compact_sequences.py path/to/axiom-host
"""
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
HOST = Path(sys.argv[1]).resolve()

def checked(cmd):
    p = subprocess.run([str(x) for x in cmd], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, (cmd,p.stderr,p.stdout)

def run(bc, lib, compact, fill, fusion, native, bits=True):
    env = dict(os.environ)
    for var,enabled in (("AXIOM_VM_NO_COMPACT",compact),("AXIOM_VM_NO_FILL",fill),("AXIOM_VM_NO_FUSION",fusion),("AXIOM_VM_NO_BITS",bits)):
        env.pop(var,None)
        if not enabled: env[var]="1"
    env.pop("AXIOM_NATIVE_STATS",None)
    cmd = [HOST]+(["--native",lib] if native else [])+[bc]
    p = subprocess.run([str(x) for x in cmd],capture_output=True,text=True,timeout=30,env=env)
    return p.returncode,p.stdout,p.stderr

def verify(tmp,name,source,expected=None,success=True):
    src,bc,lib=(tmp/(name+ext) for ext in (".axc",".axiom",".so"))
    src.write_text(source+"\n",encoding="utf-8")
    checked([sys.executable,ROOT/"compiler/axc.py",src,"-o",bc])
    checked([sys.executable,ROOT/"compiler/axnative.py",bc,"-o",lib])
    base=run(bc,lib,False,False,False,False)
    for compact,fill,fusion,bits in ((False,False,True,True),(True,False,False,True),(True,False,True,True),
                                     (True,True,True,False),(True,True,True,True)):
        for native in (False,True):
            out=run(bc,lib,compact,fill,fusion,native,bits)
            assert out==base,(name,compact,fill,fusion,native,bits,base,out)
    if success:
        assert base[0]==0,(name,base)
        if expected is not None:assert json.loads(base[1])==expected,(name,base,expected)
    else:
        assert base[0]!=0,(name,base)
    print("PASS",name,flush=True)

def main():
    with tempfile.TemporaryDirectory() as d:
        tmp=Path(d)
        verify(tmp,"packed-concat",(ROOT/"compiler/tests/packed_concat.axc").read_text(),"packed concat ok")
        verify(tmp,"packed-snapshot",(ROOT/"compiler/tests/packed_snapshot.axc").read_text(),"packed snapshot ok")
        # Independent update oracle: endpoints, bit seams, fitting writes and promotion.
        srng=random.Random(20261208)
        updates,expected=[],[]
        for case in range(60):
            n=srng.randrange(1,140); kind=case%3
            if kind==0:
                value=srng.randrange(2); source=f"[{value} | i<-1..{n}]"; values=[value]*n
            elif kind==1:
                source=f"[i%251 | i<-1..{n}]"; values=[i%251 for i in range(1,n+1)]
            else:
                source=f"[300+i | i<-1..{n}]"; values=list(range(301,301+n))
            k=srng.randrange(n)
            v=srng.choice([0,1,7,255,300,-1,9223372036854775807,-9223372036854775808])
            literal=str(v) if v>=0 else f"(0-{-v})"
            updates.append(f"scatter({source},[{k}],(t,x)->[x],(v,x)->{literal})")
            values[k]=v; expected.append(values)
        verify(tmp,"packed-snapshot-randomized-60","main = >Out enc(Json,["+",".join(updates)+"])",expected)
        # Independent list oracle: mixed physical kinds, empty inputs and bit seams.
        crng=random.Random(20261207)
        cats,expected=[],[]
        for _ in range(60):
            parts,values=[],[]
            for side in range(2):
                n=crng.randrange(36); kind=crng.randrange(4)
                if kind==0:
                    v=crng.randrange(2); parts.append(f"[{v} | i<-1..{n}]"); values.append([v]*n)
                elif kind==1:
                    parts.append(f"[i%251 | i<-1..{n}]"); values.append([i%251 for i in range(1,n+1)])
                elif kind==2:
                    parts.append(f"300..{299+n}"); values.append(list(range(300,300+n)))
                else:
                    parts.append(f"[0-i | i<-1..{n}]"); values.append([-i for i in range(1,n+1)])
            cats.append(f"(({parts[0]}) ++ ({parts[1]}))")
            expected.append(values[0]+values[1])
        verify(tmp,"packed-concat-randomized-60","main = >Out enc(Json,["+",".join(cats)+"])",expected)
        verify(tmp,"ranges",'''
main =
  a = 0-5..9 by 3;
  b = 9223372036854775803..9223372036854775807 by 2;
  c = (0-9223372036854775807-1)..(0-9223372036854775803) by 2;
  d = (0-9223372036854775807-1)..9223372036854775807 by 9223372036854775807;
  e = 10..0 by 2;
  >Out enc(Json,[a,b,c,d,e,slice(a,1,4),a ++ [11],sort(x -> 0-x,a)])
''',[[-5,-2,1,4,7],[9223372036854775803,9223372036854775805,9223372036854775807],[-9223372036854775808,-9223372036854775806,-9223372036854775804],[-9223372036854775808,-1,9223372036854775806],[],[-2,1,4],[-5,-2,1,4,7,11],[7,4,1,-2,-5]])
        verify(tmp,"range-limit",'''
main = >Out enc(Dec,len((0-9223372036854775807-1)..9223372036854775807))
''',success=False)
        verify(tmp,"fill-and-promotion",'''
main =
  a = [7 | i<-0..10000];
  b = [i | i<-0..300];
  c = [i | i<-0-3..5];
  d = [i == 3 ? true -> 123456789012345678901234567890 | false -> i | i<-0..8];
  e = scatter(a,[1],(t,x) -> [0,10000],(v,x) -> 300);
  f = scatter(e,[1],(t,x) -> [1,9999],(v,x) -> 123456789012345678901234567890);
  >Out enc(Json,[sum(a),sum(b),sum(c),sum(d),e[0],e[10000],a[0],f[1],f[9999],e[1]])
''',[70007,45150,9,123456789012345678901234567923,300,300,7,123456789012345678901234567890,123456789012345678901234567890,7])
        verify(tmp,"copy-and-snapshot",'''
main =
  a = 0..5;
  b = scatter(a,[1],(t,x) -> [0,2,5],(v,x) -> 999);
  c = scatter([0,1,2,1],[1,2],(t,x) -> t,(v,x) -> (v+x)%4);
  d = scan(0,0..300,(s,x) -> s+x);
  >Out enc(Json,[a,b,c,slice(d,299,302)])
''',[[0,1,2,3,4,5],[999,1,999,3,4,999],[1,3,3,1],[44551,44850,45150]])
        verify(tmp,"mixed-kinds",'''
main =
  a = [[i | i<-0..n] | n<-1..3];
  b = [i%2==0 | i<-0..4];
  c = dec(Utf8,[195 as U8,169 as U8,32 as U8,226 as U8,152 as U8,131 as U8]);
  d = enc(Utf8,c);
  >Out enc(Json,{a:a,b:b,c:c,d:d})
''',{"a":[[0,1],[0,1,2],[0,1,2,3]],"b":[True,False,True,False,True],"c":"é ☃","d":[195,169,32,226,152,131]})
        verify(tmp,"bounds-and-budget",'''
work(n:N) = sum(scatter([1 | i<-0..n],[1],(t,x) -> 0..n by 2,(v,x) -> 0))
main =
  c = cost(() -> work(100));
  a = budget({steps:c.steps},() -> work(100));
  b = budget({steps:(c.steps-1) as N},() -> work(100)) ? !Budget -> 0-1 | v -> v;
  d = budget({cells:c.cells},() -> work(100));
  e = budget({cells:(c.cells-1) as N},() -> work(100)) ? !Budget -> 0-1 | v -> v;
  z = scatter([1 | i<-0..10],[1],(t,x) -> 0..11 by 1,(v,x) -> 0) ? !Oob -> [99] | v -> v;
  >Out enc(Json,[c.value,a,b,d,e,c.steps,c.cells,sum(z)])
''')
        # 1-bit storage: a constant 0/1 fill becomes bit slots; any other value promotes it.
        verify(tmp,"bits-fill-scatter-sum",'''
main =
  a = [1 | i<-0..100];
  b = scatter([0 | i<-0..1000],[3,5,7],(t,x) -> (need x>=1 !Range; 0..1000 by x),(v,x) -> 1);
  c = scatter([1 | i<-0..64],[1],(t,x) -> 3..60 by 1,(v,x) -> 0);
  d = scatter([0 | i<-0..20],[1],(t,x) -> [2,9,2],(v,x) -> 1);
  >Out enc(Json,{n: [sum(a),sum(b),sum(c),sum(d),b[0],b[1],b[999],c[2],c[3],c[60],c[61],len(b)], s: slice(d,0,10)})
''',{'n':[101,544,7,2,1,0,1,1,0,0,1,1001],'s':[0,0,1,0,0,0,0,0,0,1]})
        verify(tmp,"bits-promotion",'''
main =
  a = [0 | i<-0..40];
  b = scatter(a,[1],(t,x) -> [5],(v,x) -> 2);
  c = scatter(a,[1],(t,x) -> [6,7],(v,x) -> 300);
  d = scatter(a,[1],(t,x) -> [8],(v,x) -> 0-1);
  e = scatter(a,[1],(t,x) -> [39],(v,x) -> 123456789012345678901234567890);
  f = [1 | i<-0..9] ++ [2];
  g = [x == 1 | x <- [1 | i<-0..9]];
  >Out enc(Json,{n: [sum(a),sum(b),b[5],sum(c),c[7],sum(d),d[8],e[39],sum(f)], g: g, e: [a == [0 | i<-0..40],b == a]})
''',{'n':[0,2,2,600,300,-1,-1,123456789012345678901234567890,12],'g':[True]*10,'e':[True,False]})
        verify(tmp,"bits-copy-on-write",'''
main =
  a = [1 | i<-0..200];
  b = scatter(a,[1],(t,x) -> 0..200 by 3,(v,x) -> 0);
  c = scatter(b,[1],(t,x) -> 1..200 by 3,(v,x) -> 0);
  d = amend(a,0,[0,1,2],(t,s,x) -> {s: s+t[x], w: [{i: x*7, v: 0}]});
  >Out enc(Json,{n: [sum(a),sum(b),sum(c),d.s,sum(d.t)], s: slice(c,0,6)})
''',{'n':[201,134,67,3,198],'s':[0,0,1,0,0,1]})
        exprs,wants=[],[]
        brng=random.Random(20261203)
        for _ in range(60):
            n=brng.randrange(1,300)
            init=brng.choice([0,1])
            v=[init]*n
            parts=[]
            for _ in range(brng.randrange(1,4)):
                a=brng.randrange(n); st=brng.randrange(1,9); val=brng.choice([0,1])
                parts.append((a,st,val))
                for i in range(a,n,st):v[i]=val
            e=f"[{init} | i<-0..{n-1}]"
            for a,st,val in parts:
                e=f"scatter({e},[1],(t,x) -> {a}..{n-1} by {st},(v,x) -> {val})"
            j=brng.randrange(n)
            exprs.append(f"(t = {e}; [sum(t), t[{j}], sum(slice(t,{j},{n})), len(t)])")
            wants.append([sum(v),v[j],sum(v[j:]),n])
        verify(tmp,"bits-randomized-60","main = >Out enc(Json, ["+",".join(exprs)+"])",wants)
        rng=random.Random(20261202)
        exprs,wants=[],[]
        for _ in range(60):
            n=rng.randrange(1,50)
            k=rng.choice([0,7,255,256,999,123456789012345678901234567890])
            ix=[rng.randrange(n) for _ in range(rng.randrange(1,60))]
            v=[7]*n
            for i in ix:v[i]=k
            exprs.append(f"sum(scatter([7 | i<-0..{n-1}],[1],(t,x) -> {ix},(v,x) -> {k}))")
            wants.append(sum(v))
        verify(tmp,"randomized-60","main = >Out enc(Json, ["+",".join(exprs)+"])",wants)
    print("ALL PASS")
if __name__=="__main__":
    main()
