"""Compile and benchmark each native solver independently on identical inputs."""
import json
from pathlib import Path
import subprocess
import tempfile
import time
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
COUNTS = {0:1,1:1,2:0,3:0,4:2,8:92,10:724,12:14200,14:365596,15:2279184}

def reference(n):
    def visit(cols, left, right):
        if cols == mask:
            return 1
        avail = mask & ~(cols | left | right)
        total = 0
        while avail:
            bit = avail & -avail
            avail ^= bit
            total += visit(cols | bit, (left | bit) << 1, (right | bit) >> 1)
        return total
    mask = (1 << n) - 1
    return visit(0,0,0)

def main():
    print(subprocess.run(["lscpu"],capture_output=True,text=True,check=True).stdout,flush=True)
    rows = []
    failed = False
    for n in (0,1,2,3,4,8,10,12):
        assert reference(n) == COUNTS[n]
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for variant in ("bitboard",):
            source = (HERE / (variant + ".axc")).read_text()
            for n in (0,1,2,3,4,8,10,12,15):
                axc, binary, stats = tmp/"test.axc", tmp/"test.axiom", tmp/"time.txt"
                axc.write_text(source + '\nmain =\n  >Out enc(Dec,nqueens('+str(n)+'))++"\\n"\n')
                t = time.perf_counter()
                compile_result = subprocess.run([sys.executable,str(ROOT/"compiler/axc.py"),str(axc),"-o",str(binary)],capture_output=True,text=True,timeout=20)
                row = dict(variant=variant,n=n,compile_s=round(time.perf_counter()-t,4))
                if compile_result.returncode:
                    row.update(status="compile_error",detail=compile_result.stderr)
                    rows.append(row)
                    print(json.dumps(row),flush=True)
                    failed = True
                    break
                t = time.perf_counter()
                result = subprocess.run(["/usr/bin/time","-f","%M","-o",str(stats),"timeout",("180s" if n==15 else "20s"),str(ROOT/"axiom_adapter/axiom-host"),str(binary)],capture_output=True,text=True)
                row.update(native_s=round(time.perf_counter()-t,4),peak_rss_kib=int(stats.read_text().splitlines()[-1]))
                if result.returncode == 124:
                    row["status"]="timeout"
                    rows.append(row)
                    print(json.dumps(row),flush=True)
                    if n <= 12:
                        failed = True
                    break
                if result.returncode or result.stdout.strip()!=str(COUNTS[n]):
                    row.update(status="failure",stdout=result.stdout,stderr=result.stderr)
                    failed = True
                else:
                    row.update(status="pass",solutions=COUNTS[n])
                rows.append(row)
                print(json.dumps(row),flush=True)
                if row["status"]!="pass":
                    break
    Path("nqueens-results.json").write_text(json.dumps(rows,indent=2))
    if failed:
        sys.exit(1)

if __name__=="__main__":
    main()
