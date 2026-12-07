"""Independent dense oracle for exact separable tensors. Pass path to axiom-host."""
from fractions import Fraction as F
from itertools import product
from math import prod
from pathlib import Path
import json, random, subprocess, sys, tempfile
ROOT=Path(__file__).resolve().parents[2]
def lit(x):
    x=F(x)
    return f"(({x.numerator})/({x.denominator}))"
def seq(x): return "["+",".join(map(lit,x))+"]"
def factors(x): return "["+",".join(map(seq,x))+"]"
def dense(x): return [prod(t) for t in product(*x)]
def main():
    host=Path(sys.argv[1]).resolve(); rng=random.Random(157)
    cases=[[],[0],[1],[2,0,3],[2,3,4]]+[[rng.randrange(0,4) for _ in range(rng.randrange(0,5))] for _ in range(60)]
    checks=[]
    for shape in cases:
        def make(): return [[F(rng.randrange(-9,10),rng.randrange(1,8)) for _ in range(n)] for n in shape]
        a,b=make(),make(); x,y=dense(a),dense(b); aa,bb=factors(a),factors(b)
        checks.extend([f"aam_tensor_size({aa}) == {len(x)}",f"aam_tensor_sum({aa}) == {lit(sum(x))}",f"aam_tensor_norm2({aa}) == {lit(sum(v*v for v in x))}",f"aam_tensor_dot({aa},{bb}) == {lit(sum(u*v for u,v in zip(x,y)))}"])
        if x:
            idx=[rng.randrange(n) for n in shape]
            checks.append(f"aam_tensor_at({aa},[{','.join(map(str,idx))}]) == {lit(prod(a[i][j] for i,j in enumerate(idx)))}")
    checks.extend(["(aam_tensor_dot([[1/1]],[[1/1,2/1]]) ? !Range -> true | _ -> false)","(aam_tensor_at([[1/1]],[1]) ? !Range -> true | _ -> false)"])
    # 2^80 logical entries, only 160 coefficients; oracle uses a closed-form result.
    checks.append("aam_tensor_size([ [1/1,2/1] | i<-1..80]) == 1208925819614629174706176")
    checks.append(f"aam_tensor_sum([ [1/1,2/1] | i<-1..80]) == {3**80}")
    src0=(ROOT/"core/exact/separable_tensor.axc").read_text()
    with tempfile.TemporaryDirectory() as td:
        src=Path(td)/"test.axc"; out=Path(td)/"test.axiom"
        for off in range(0,len(checks),20):
            batch=checks[off:off+20]
            src.write_text(src0+'\nmain = >Out enc(Json, ['+', '.join(batch)+']) ++ "\\n"\n')
            subprocess.run([sys.executable,"-I",str(ROOT/"compiler/axc.py"),str(src),"-o",str(out)],check=True,timeout=120)
            p=subprocess.run([str(host),str(out)],capture_output=True,text=True,check=True,timeout=120)
            assert json.loads(p.stdout)==[True]*len(batch),(off,p.stdout,p.stderr)
    print(f"PASS: {len(checks)} separable tensor checks")
if __name__=="__main__": main()
