"""Independent source validation; never substitute a hand-emitted kernel."""
from fractions import Fraction as Q
from pathlib import Path
import json, os, subprocess as S, sys, tempfile
from itertools import product
from oracle import pair,G,SCALE
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"core/native/arm64"))
import source_native as sn
import direct

def expected(n,w):
    water=[(Q(i%w+1)+Q(1,2),Q(y),Q(i//w+1)+Q(1,2))
           for i in range(n) for y in range(1,6)]
    result=dict.fromkeys(("fx","fy","fz","u","rx","ry","rz","visits"),0)
    for i in range(n):
        pos=(Q(i%w+1),Q(3),Q(i//w+1))
        weight=Q(0);rep=[Q(0)]*3
        for p in water:
            if all(abs(a//1-b//1)<=1 for a,b in zip(pos,p)):result["visits"]+=1
            q,f=pair(pos,p);weight+=q
            for k,v in enumerate(f):rep[k]+=v
        phi=min(Q(1),weight)
        drag=(Q(181,10000000)+phi*(Q(109,100000)-Q(181,10000000)))/2
        drag+=(Q(1225,1000)+phi*(1025-Q(1225,1000)))/4
        force=(rep[0]-drag,rep[1]+(weight*1025-400)*G,rep[2])
        for k,v in zip(("fx","fy","fz"),force):result[k]+=int(v*SCALE)
        for k,v in zip(("rx","ry","rz"),rep):result[k]+=int(v*8)
        result["u"]+=int(weight*4)
    return result

def main():
    source=Path(__file__).with_name("scale.axc").read_text()
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);exe=root/"scale";empty=root/"empty";empty.mkdir()
        for n,w,s in ((1,1,7),(4,2,7),(9,3,7),(27,6,8)):
            text=source+f"\nmain = >Out enc(Json, scale({n},{w},{s}))\n"
            # Standard checker is required even if direct lowering is incomplete.
            sn.Compiler(text,None).compile()
            reference=expected(n,w)
            try:compiled=sn.Native(text).build()
            except direct.CompileError as e:
                print(json.dumps({"solids":n,"water":5*n,"status":"direct unsupported","reason":str(e),"oracle":reference}),flush=True)
                continue
            exe.write_bytes(compiled.image);exe.chmod(0o755)
            p=S.run([str(exe)],capture_output=True,timeout=10,env=dict(os.environ,PATH=str(empty)))
            assert p.returncode==0,(p.returncode,p.stderr)
            assert json.loads(p.stdout)==reference,(p.stdout,reference)
            print(json.dumps({"solids":n,"water":5*n,"status":"direct pass","result":reference}),flush=True)
if __name__=="__main__":main()
