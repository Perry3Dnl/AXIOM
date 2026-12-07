"""Hosted exact quadratic arithmetic using AAM. Run with path to axiom-host."""
import json
import math
from pathlib import Path
import random
import subprocess
import sys
import tempfile
from root2_adaptive import adaptive_source

ROOT = Path(__file__).resolve().parents[2]

def lit(n):
    return str(n) if n >= 0 else f"(0-{-n})"

def main():
    host = Path(sys.argv[1]).resolve()
    rng = random.Random(147)
    pairs = [(0,0),(1,0),(0,1),(0,-1)]
    x,y=1,1
    while x.bit_length() <= 1024:
        pairs.extend(((x,-y),(-x,y)))
        x,y=x+2*y,x+y
    for bits in (32,63,64,65,128,256,512,1024,2048):
        for _ in range(12):
            pairs.append((rng.getrandbits(bits)*rng.choice((-1,1)),rng.getrandbits(bits)*rng.choice((-1,1))))
    cases=[]
    for a,b in pairs:
        d=1+rng.getrandbits(31)
        z=a*a-2*b*b
        sign=((a>0)-(a<0)) if b==0 else ((b>0)-(b<0)) if a==0 else ((a>0)-(a<0)) if (a>0)==(b>0) else (((z>0)-(z<0))*(1 if a>0 else -1))
        t=math.isqrt(2*b*b) if b>=0 else -math.isqrt(2*b*b)-1
        cases.extend(((f"r2_sign({lit(a)},{lit(b)})",sign),(f"r2_floor({lit(a)},{lit(b)},{d})",(a+t)//d)))
    with tempfile.TemporaryDirectory() as td:
        src=Path(td)/"test.axc"; out=Path(td)/"test.axiom"
        for off in range(0,len(cases),50):
            batch=cases[off:off+50]
            src.write_text(adaptive_source()+'\nmain = >Out enc(Json, ['+', '.join(e for e,_ in batch)+']) ++ "\\n"\n',encoding="utf-8")
            subprocess.run([sys.executable,"-I",str(ROOT/"compiler/axc.py"),str(src),"-o",str(out)],check=True,timeout=120)
            result=subprocess.run([str(host),str(out)],capture_output=True,text=True,check=True,timeout=120)
            assert json.loads(result.stdout)==[v for _,v in batch], (off,result.stdout,result.stderr)
    print(f"PASS: {len(cases)} exact quadratic sign/floor cases")

if __name__ == "__main__": main()
