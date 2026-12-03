"""Independent exact Fraction reference; AXIOM output is never substituted."""
from fractions import Fraction as Q
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

def oracle(n,r,tilted,frames):
    weights = [(Q(1,3),)*3] if r == 1 else [(Q(a,3),Q(b,3),Q(3-a-b,3)) for a in range(4) for b in range(4-a)]
    ans=[]
    for i in range(n):
        for _,b,c in weights:
            p=[3*b,Q(i%5-2)+(4*c if tilted else 0),Q(0) if tilted else 4*c]
            v=[Q(1,10),Q(-1,10),Q(0)]
            area=Q(6,r); h=Q(1,10); mass=800*area*h
            for _ in range(frames):
                wet=p[1]<=0
                rho,mu=(Q(1025),Q(109,100000)) if wet else (Q(1225,1000),Q(181,10000000))
                force=[-x*(mu*area/(h+Q(1,100))+rho*area*sum(t*t for t in v)/2) for x in v]
                force[1]-=mass*Q(981,100)
                if wet and not tilted:
                    d=-p[1]
                    force[1]+=1025*Q(981,100)*area*h*d/(d+10)
                v=[x+f/mass/100 for x,f in zip(v,force)]
                p=[x+w/100 for x,w in zip(p,v)]
            ans.append({"p":dict(zip("xyz",p)),"v":dict(zip("xyz",v))})
    return ans

def exact(x):
    if isinstance(x,dict): return {k:exact(v) for k,v in x.items()}
    if isinstance(x,list): return [exact(v) for v in x]
    if isinstance(x,bool): return x
    return Q(x)

def main():
    cases=[(1,r,t,f) for r in (1,10) for t in (False,True) for f in (0,1,2)]
    cases += [(10,10,True,2)]
    exprs=[f"states(run({n},{r},{str(t).lower()},{m},{f}))" for n,r,t,f in cases for m in range(3)]
    exprs += ["budget_test()", "recover()", "mass_total(10,1)", "mass_total(10,10)", "area_total(10,1)", "area_total(10,10)"]
    body=" ++ ".join(f'enc(Json, {e}) ++ "\\n#\\n"' for e in exprs)
    with tempfile.TemporaryDirectory() as tmp:
        src=Path(tmp)/"run.axc"; out=Path(tmp)/"run.axiom"
        src.write_text((HERE/"solver.axc").read_text()+"\nmain = >Out "+body+"\n")
        subprocess.run([sys.executable,str(ROOT/"compiler/axc.py"),str(src),"-o",str(out)],check=True,timeout=120)
        result=subprocess.run([str(ROOT/"axiom_adapter/axiom-host"),str(out)],check=True,capture_output=True,text=True,timeout=90)
    actual=[exact(json.loads(x)) for x in result.stdout.split("#\n") if x.strip()]
    assert len(actual)==len(exprs)
    for i,case in enumerate(cases):
        expected=oracle(*case)
        for m in range(3):
            assert actual[i*3+m]==expected,(case,m)
    assert actual[-6:] == [True, True, Q(4800), Q(4800), Q(60), Q(60)]
    print(f"PASS: {len(cases)*3} exact state comparisons, budget recovery and mass/area conservation")

if __name__=="__main__": main()
