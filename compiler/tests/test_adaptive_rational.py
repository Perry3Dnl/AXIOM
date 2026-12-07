"""Run with python3 compiler/tests/test_adaptive_rational.py path/to/axiom-host."""
from pathlib import Path
from fractions import Fraction
import random
import subprocess
import sys
import tempfile

def main():
    host = Path(sys.argv[1]).resolve()
    axc = Path(__file__).resolve().parents[1] / "axc.py"
    # Runtime operands rather than compile-time-only arithmetic.
    cases = [
        ("add", 3, 17, 5, 17, 8, 17),
        ("add", 1, 6, 5, 6, 1, 1),
        ("sub", 3, 17, 3, 17, 0, 1),
        ("sub", 3, 17, 5, 17, -2, 17),
        ("add", 1, 6, 1, 15, 7, 30),
        ("mul", 3, 7, 14, 9, 2, 3),
        ("div", 3, 7, -9, 14, -2, 3),
        ("add", 2**130, 17, 1, 17, 2**130+1, 17),
        ("add", -2**63, 1, 1, 3, -3*2**63+1, 3),
    ]
    # Large reciprocal and common-factor cases; both signs and zero.
    for k in (65,128,256,512,1024):
        x=2**k
        for op,a,b,c,d in [
            ("mul",x+1,x+3,x+3,x+1),
            ("mul",-(x+1),x+3,x+3,x+1),
            ("mul",x+1,3,7,x+1),
            ("div",x+1,x+3,x+1,x+3),
            ("div",x+1,x+3,-(x+1),x+3),
            ("div",0,1,x+1,x+3),
            ("mul",0,1,x+1,x+3),
        ]:
            p,q=Fraction(a,b),Fraction(c,d)
            v=p*q if op=="mul" else p/q
            cases.append((op,a,b,c,d,v.numerator,v.denominator))
    rng=random.Random(140)
    for _ in range(40):
        a,b,c,d=[rng.getrandbits(128) or 1 for _ in range(4)]
        if rng.randrange(2): a=-a
        if rng.randrange(2): c=-c
        op=rng.choice(("mul","div"))
        p,q=Fraction(a,b),Fraction(c,d)
        v=p*q if op=="mul" else p/q
        cases.append((op,a,b,c,d,v.numerator,v.denominator))
    def lit(x): return str(x) if x >= 0 else f"(0 - {-x})"
    ops={"add":"+","sub":"-","mul":"*","div":"/"}
    with tempfile.TemporaryDirectory() as td:
        src,out=Path(td)/"test.axc",Path(td)/"test.axiom"
        for op,a,b,c,d,n,m in cases:
            source=(f"f(a:I,b:I,c:I,d:I) = (a / b) {ops[op]} (c / d)\n"
                    f"main = >Out enc(Json, f({lit(a)},{lit(b)},{lit(c)},{lit(d)}) == ({lit(n)} / {lit(m)}))\n")
            src.write_text(source)
            subprocess.run([sys.executable,"-I",str(axc),str(src),"-o",str(out)],check=True)
            result=subprocess.run([str(host),str(out)],capture_output=True,text=True,check=True)
            assert result.stdout.strip()=="true" and not result.stderr,(source,result.stdout,result.stderr)
    print(f"PASS: {len(cases)} rational regression cases")

if __name__=="__main__": main()
