"""Independent expanded-disk oracle; never used by AXIOM solver.
Run: python3 challenges/day9-disk/verify.py 1 [--large]
"""
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

def oracle(text, part):
    disk = []
    for i, c in enumerate(text):
        disk.extend([i//2 if i%2 == 0 else None] * int(c))
    if part == 1:
        l, r = 0, len(disk)-1
        while l < r:
            if disk[l] is not None:
                l += 1
            elif disk[r] is None:
                r -= 1
            else:
                disk[l], disk[r] = disk[r], None
                l += 1
                r -= 1
    else:
        for i in range((len(text)-1)//2, -1, -1):
            size = int(text[2*i])
            if not size:
                continue
            start = disk.index(i)
            run = 0
            for pos in range(start):
                run = run+1 if disk[pos] is None else 0
                if run == size:
                    dest = pos-size+1
                    disk[dest:dest+size] = [i]*size
                    disk[start:start+size] = [None]*size
                    break
    return sum(i*f for i,f in enumerate(disk) if f is not None)

def main():
    part = int(sys.argv[1])
    assert part in (1,2)
    sample = "2333133121414131402"
    assert oracle(sample,part) == (1928 if part == 1 else 2858)
    cases = [sample,"","0","9","09","90","90909","09090","12034","12345","11111","1010101","19191","0101019","99999","12003","0123456789"]
    rng = random.Random(202409)
    cases += ["".join(str(rng.randrange(10)) for _ in range(rng.randrange(1,65))) for _ in range(150)]
    # Exercise multiple 64-gap segments and physically adjacent gaps.
    cases += ["09"*100+"9", "090"*100, "191"*100]
    for zero_rate in (0.1, 0.5, 0.9):
        for _ in range(10):
            cases.append("".join("0" if rng.random()<zero_rate else str(rng.randrange(1,10))
                                 for _ in range(rng.randrange(200,401))))
    if "--large" in sys.argv:
        cases += ["".join(str(rng.randrange(10)) for _ in range(20000))]
    source = (HERE / f"part{part}.axc").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for start in range(0,len(cases),20):
            batch = cases[start:start+20]
            axc = tmp/"test.axc"
            binary = tmp/"test.axiom"
            axc.write_text(source+"\nmain =\n  "+";\n  ".join(f'>Out enc(Dec,part{part}("{x}"))++"\\n"' for x in batch)+"\n",encoding="utf-8")
            subprocess.run([sys.executable,str(ROOT/"compiler/axc.py"),str(axc),"-o",str(binary)],check=True,timeout=60)
            t = time.monotonic()
            result = subprocess.run([str(ROOT/"axiom_adapter/axiom-host"),str(binary)],check=True,capture_output=True,text=True,timeout=90)
            elapsed = time.monotonic()-t
            actual = result.stdout.splitlines()
            expected = [str(oracle(x,part)) for x in batch]
            if actual != expected:
                for x,a,e in zip(batch,actual,expected):
                    if a != e: print("FAIL",x[:100],a,e,flush=True)
                raise AssertionError(f"batch {start}: {actual!r} != {expected!r}")
            print(f"PASS part {part}: cases {start+1}-{start+len(batch)}, native execution {elapsed:.3f}s",flush=True)
    print(f"PASS part {part}: {len(cases)} independent oracle comparisons",flush=True)

if __name__ == "__main__":
    main()
