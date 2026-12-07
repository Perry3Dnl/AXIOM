"""Matched workload; no final Euler answer published. Timings include process startup."""
from pathlib import Path
import os, subprocess, sys, tempfile, time, statistics
here=Path(__file__).resolve().parent
root=here.parents[1]
host=root/"axiom_adapter/axiom-host"
old=sys.argv[1]
N=3000
def call(cmd, env=None):
    t=time.perf_counter()
    p=subprocess.run(list(map(str,cmd)), capture_output=True,text=True,check=True,timeout=45,env=env)
    return p.stdout.strip(),time.perf_counter()-t,p.stderr
def measure(label,cmd,env=None):
    values=[call(cmd,env) for _ in range(3)]
    assert len({v[0] for v in values})==1
    print(f"BENCH {label} median_ms={statistics.median(v[1] for v in values)*1000:.3f} repeats=3",flush=True)
    if env: print("NATIVE_STATS",values[-1][2][-1500:],flush=True)
    return values[0][0]
with tempfile.TemporaryDirectory() as d:
    d=Path(d)
    entry='\nmain = >Out enc(Dec,fold(0,1..'+str(N)+', (s,i) -> (s+e684prefix(2+i%89))%1000000007))++"\\n"\n'
    results=[]
    for label,source in [("old",Path(old)),("new",here/"solver.axc")]:
        axc=d/(label+".axc"); axc.write_text(source.read_text()+entry)
        prog=d/(label+".axiom"); lib=d/(label+".so")
        _,dt,_=call([sys.executable,root/"compiler/axc.py",axc,"-o",prog])
        print(f"COMPILE {label} ms={dt*1000:.3f}",flush=True)
        results.append(measure(label+"_hosted",[host,prog]))
        try:
            _,dt,_=call([sys.executable,root/"compiler/axnative.py",prog,"-o",lib])
            print(f"NATIVE_COMPILE {label} ms={dt*1000:.3f}",flush=True)
            results.append(measure(label+"_native",[host,"--native",lib,prog],dict(os.environ,AXIOM_NATIVE_STATS="1")))
        except subprocess.CalledProcessError as e:
            print(f"NATIVE_UNAVAILABLE {label}: {e.stderr[-1000:]}",flush=True)
    exe=d/"baseline"
    call(["cc","-O3","-march=native",here/"baseline.c","-o",exe])
    results.append(measure("c_O3",[exe,str(N)]))
    assert len(set(results))==1, "matched workload mismatch"
    print("MATCHED_OUTPUT PASS",flush=True)
