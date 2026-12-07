"""Matrix-free differential checks. Run with path to axiom-host."""
from fractions import Fraction as F
import random,json,sys,tempfile,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
def lit(x):
    x=F(x)
    return f"(({x.numerator})/({x.denominator}))"
def seq(x): return "["+",".join(map(lit,x))+"]"
def main():
    host=Path(sys.argv[1]).resolve()
    rng=random.Random(158)
    checks=[]
    for m,n,r in [(0,0,0),(0,3,2),(4,0,2),(3,4,0),(1,1,1),(3,5,2),(5,2,7)]+[tuple(rng.randrange(0,7) for _ in range(3)) for _ in range(60)]:
        def vals(k): return [F(rng.randrange(-100,101),rng.randrange(1,13)) for _ in range(k)]
        u,v,x=vals(m*r),vals(r*n),vals(n)
        dense=[[sum((u[i*r+k]*v[k*n+j] for k in range(r)),F(0)) for j in range(n)] for i in range(m)]
        y=[sum((a*b for a,b in zip(row,x)),F(0)) for row in dense]
        checks.append(f"aam_factor_apply({{rows:{m},cols:{n},rank:{r},u:{seq(u)},v:{seq(v)}}},{seq(x)}) == {seq(y)}")
        diag=vals(n)
        checks.append(f"aam_diag_apply({seq(diag)},{seq(x)}) == {seq([a*b for a,b in zip(diag,x)])}")
        checks.append(f"aam_identity_apply({n},{seq(x)}) == {seq(x)}")
        entries=[(rng.randrange(m),rng.randrange(n),z) for z in vals(15)] if m and n else []
        dense=[[F(0) for _ in range(n)] for _ in range(m)]
        for i,j,z in entries: dense[i][j]+=z
        e="["+",".join(f"{{row:{i},col:{j},value:{lit(z)}}}" for i,j,z in entries)+"]"
        y=[sum((a*b for a,b in zip(row,x)),F(0)) for row in dense]
        checks.append(f"aam_sparse_apply({m},{n},{e},{seq(x)}) == {seq(y)}")
    checks.extend([
        "(aam_identity_apply(2,[1/1]) ? !Range -> true | _ -> false)",
        "(aam_factor_apply({rows:2,cols:1,rank:1,u:[1/1],v:[1/1]},[1/1]) ? !Range -> true | _ -> false)",
        "(aam_sparse_apply(1,1,[{row:1,col:0,value:1/1}],[1/1]) ? !Range -> true | _ -> false)",
        "(aam_diag_apply([1/1,2/1],[1/1]) ? !Range -> true | _ -> false)"
    ])
    source=(ROOT/"core/exact/structured_matrix.axc").read_text()
    with tempfile.TemporaryDirectory() as td:
        src=Path(td)/"test.axc"; out=Path(td)/"test.axiom"
        for off in range(0,len(checks),20):
            batch=checks[off:off+20]
            src.write_text(source+'\nmain = >Out enc(Json, ['+', '.join(batch)+']) ++ "\\n"\n',encoding="utf-8")
            subprocess.run([sys.executable,"-I",str(ROOT/"compiler/axc.py"),str(src),"-o",str(out)],check=True,timeout=120)
            p=subprocess.run([str(host),str(out)],capture_output=True,text=True,check=True,timeout=120)
            assert json.loads(p.stdout)==[True]*len(batch),(off,p.stdout,p.stderr)
    print(f"PASS: {len(checks)} structured matrix checks")
if __name__=="__main__": main()
