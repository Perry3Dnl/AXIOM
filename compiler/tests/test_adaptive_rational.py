"""Run with python3 compiler/tests/test_adaptive_rational.py path/to/axiom-host."""
from pathlib import Path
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
