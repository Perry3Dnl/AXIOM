"""Run with python3 compiler/tests/test_adaptive_multiply.py path/to/axiom-host."""
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile

def main():
    host = Path(sys.argv[1]).resolve()
    axc = Path(__file__).resolve().parents[1] / "axc.py"
    edge = [0, 1, -1, 2, -2, 2**31-1, 2**31, -2**31, 2**32,
            -(2**32), 2**62, -(2**62), 2**63-1, -2**63,
            2**63, -2**63-1, 2**128, -2**256]
    rng = random.Random(140)
    pairs = [(a,b) for a in edge for b in edge]
    pairs += [(rng.randrange(-2**63,2**63), rng.randrange(-8,9)) for _ in range(500)]
    def lit(x):
        return str(x) if x >= 0 else f"(0 - {-x})"
    with tempfile.TemporaryDirectory() as td:
        src, out = Path(td)/"test.axc", Path(td)/"test.axiom"
        for i in range(0,len(pairs),80):
            chunk = pairs[i:i+80]
            # A fold calls multiplication with runtime values instead of
            # constant expressions; compare all products including promotions.
            data = ", ".join(f"[{lit(a)}, {lit(b)}]" for a,b in chunk)
            src.write_text(f'main = >Out enc(Json, [p[0] * p[1] | p <- [{data}]])\n')
            subprocess.run([sys.executable,"-I",str(axc),str(src),"-o",str(out)],check=True)
            result = subprocess.run([str(host),str(out)],capture_output=True,text=True,check=True)
            assert not result.stderr, result.stderr
            assert json.loads(result.stdout) == [a*b for a,b in chunk], (i,result.stdout)
    print(f"PASS: {len(pairs)} exact runtime products")

if __name__ == "__main__":
    main()
