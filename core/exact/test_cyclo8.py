"""Exact cyclotomic differential test. Run with path to axiom-host."""
from fractions import Fraction as F
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[2]
def mul(x,y):
    p=[F(0)]*7
    for i,a in enumerate(x):
        for j,b in enumerate(y): p[i+j]+=a*b
    return tuple(p[i]-(p[i+4] if i+4<len(p) else 0) for i in range(4))
def inverse(x):
    # Independent Gaussian elimination on the multiplication matrix.
    cols=[mul(x,tuple(F(i==j) for i in range(4))) for j in range(4)]
    a=[[cols[j][i] for j in range(4)]+[F(i==0)] for i in range(4)]
    for j in range(4):
        k=next(i for i in range(j,4) if a[i][j])
        a[j],a[k]=a[k],a[j]
        d=a[j][j]; a[j]=[v/d for v in a[j]]
        for i in range(4):
            if i!=j:
                d=a[i][j]; a[i]=[u-d*v for u,v in zip(a[i],a[j])]
    return tuple(row[-1] for row in a)
def lit(x):
    return f"(({x.numerator})/({x.denominator}))"
def rec(x):
    return "{"+",".join(k+":"+lit(v) for k,v in zip("abcd",x))+"}"
def main():
    host=Path(sys.argv[1]).resolve()
    rng=random.Random(1478)
    zero=(F(0),)*4
    basis=[tuple(F(i==j) for i in range(4)) for j in range(4)]
    cases=[]
    for x in [zero]+basis:
        for y in [zero]+basis: cases.append((x,y))
    for bits in (8,32,64,128,256):
        for _ in range(12):
            def val(): return tuple(F(rng.getrandbits(bits)*rng.choice((-1,1)),rng.randrange(1,32)) for _ in range(4))
            cases.append((val(),val()))
    source=(ROOT/"core/exact/cyclo8.axc").read_text()
    checks=[]
    for x,y in cases:
        a,b=rec(x),rec(y)
        checks.append(f"cy8_mul({a},{b}) == {rec(mul(x,y))}")
        checks.append(f"cy8_add({a},{b}) == {rec(tuple(u+v for u,v in zip(x,y)))}")
        checks.append(f"cy8_sub({a},{b}) == {rec(tuple(u-v for u,v in zip(x,y)))}")
        checks.append(f"cy8_conj({a}) == {rec((x[0],-x[3],-x[2],-x[1]))}")
        if any(y): checks.append(f"cy8_div({a},{b}) == {rec(mul(x,inverse(y)))}")
    for x,_ in cases[:30]:
        for k in range(-9,10):
            w=tuple(F((1 if k%8<4 else -1) if i==k%4 else 0) for i in range(4))
            checks.append(f"cy8_rotate({rec(x)},{k}) == {rec(mul(x,w))}")
    with tempfile.TemporaryDirectory() as td:
        src=Path(td)/"test.axc"; out=Path(td)/"test.axiom"
        for off in range(0,len(checks),30):
            batch=checks[off:off+30]
            src.write_text(source+'\nmain = >Out enc(Json, ['+', '.join(batch)+']) ++ "\\n"\n')
            subprocess.run([sys.executable,"-I",str(ROOT/"compiler/axc.py"),str(src),"-o",str(out)],check=True,timeout=120)
            p=subprocess.run([str(host),str(out)],capture_output=True,text=True,check=True,timeout=120)
            assert json.loads(p.stdout)==[True]*len(batch),(off,p.stdout,p.stderr)
    print(f"PASS: {len(checks)} exact cyclotomic checks")
if __name__=="__main__": main()
