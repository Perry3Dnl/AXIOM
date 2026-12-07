"""Dense independent oracle for pairwise exact contraction. Pass path to axiom-host."""
from fractions import Fraction as F
from itertools import product
from math import prod
from pathlib import Path
import json, random, subprocess, sys, tempfile
ROOT=Path(__file__).resolve().parents[2]
def lit(x):
    x=F(x)
    return f"(({x.numerator})/({x.denominator}))"
def ints(x): return "["+",".join(map(str,x))+"]"
def tensor(shape,data):
    return "{shape:"+ints(shape)+",data:["+",".join(map(lit,data))+"]}"
def coordinates(shape): return product(*(range(d) for d in shape))
def oracle(a,ai,x,b,bi,y):
    # Independent coordinate dictionary rather than flattened stride arithmetic.
    aa=dict(zip(coordinates(a),x)); bb=dict(zip(coordinates(b),y))
    af=a[:ai]+a[ai+1:]; bf=b[:bi]+b[bi+1:]
    out=[]
    for i in coordinates(af):
        for j in coordinates(bf):
            out.append(sum((aa[i[:ai]+(k,)+i[ai:]]*bb[j[:bi]+(k,)+j[bi:]] for k in range(a[ai])),F(0)))
    return af+bf,out
def main():
    host=Path(sys.argv[1]).resolve(); rng=random.Random(1578)
    cases=[([0],0,[0],0),([2,0,3],1,[0,2],0),([1],0,[1],0),([2,3],1,[3,4],0),([2,3,4],1,[5,3,2],1)]
    for _ in range(60):
        a=[rng.randrange(4) for _ in range(rng.randrange(1,5))]
        b=[rng.randrange(4) for _ in range(rng.randrange(1,5))]
        ai=rng.randrange(len(a)); bi=rng.randrange(len(b)); b[bi]=a[ai]
        cases.append((a,ai,b,bi))
    checks=[]
    for a,ai,b,bi in cases:
        def vals(n): return [F(rng.randrange(-9,10),rng.randrange(1,9)) for _ in range(n)]
        x,y=vals(prod(a)),vals(prod(b)); d,z=oracle(a,ai,x,b,bi,y)
        checks.append(f"aam_contract({tensor(a,x)},{ai},{tensor(b,y)},{bi}) == {tensor(d,z)}")
        checks.append(f"aam_contract_cost({ints(a)},{ai},{ints(b)},{bi}) == {{products:{prod(d)*a[ai]},output:{prod(d)}}}")
    checks.extend([
        "aam_choose_contract([{products:4000000,output:1000000},{products:8000,output:2000}])==1",
        "aam_choose_contract([{products:7,output:5},{products:7,output:4},{products:7,output:4}])==1",
        "(aam_contract_cost([2],0,[3],0) ? !Range -> true | _ -> false)",
        "(aam_contract_cost([],0,[3],0) ? !Range -> true | _ -> false)",
        "(aam_contract({shape:[2],data:[1/1]},0,{shape:[2],data:[1/1,1/1]},0) ? !Range -> true | _ -> false)"
    ])
    src0=(ROOT/"core/exact/tensor_contract.axc").read_text()
    with tempfile.TemporaryDirectory() as td:
        src=Path(td)/"test.axc"; out=Path(td)/"test.axiom"
        for off in range(0,len(checks),12):
            batch=checks[off:off+12]
            src.write_text(src0+'\nmain = >Out enc(Json, ['+', '.join(batch)+']) ++ "\\n"\n',encoding="utf-8")
            subprocess.run([sys.executable,"-I",str(ROOT/"compiler/axc.py"),str(src),"-o",str(out)],check=True,timeout=120)
            p=subprocess.run([str(host),str(out)],capture_output=True,text=True,check=True,timeout=120)
            assert json.loads(p.stdout)==[True]*len(batch),(off,p.stdout,p.stderr)
    print(f"PASS: {len(checks)} tensor contraction checks")
if __name__=="__main__": main()
