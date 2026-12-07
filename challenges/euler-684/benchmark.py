"""Same-run comparison: V2, V3, and C with the V3 recurrence.

Compilation is separate. Wall times include one process startup, not correctness
oracle execution. Native stats are collected in a separate untimed invocation.
The scaling workload computes one prefix rather than repeating known answers.
"""
from pathlib import Path
import os, subprocess, sys, tempfile, time, statistics, json
here=Path(__file__).resolve().parent
root=here.parents[1]
host=root/"axiom_adapter/axiom-host"
def call(cmd, env=None):
    t=time.perf_counter_ns()
    p=subprocess.run(list(map(str,cmd)), capture_output=True,text=True,check=True,timeout=40,env=env)
    return p.stdout.strip(),(time.perf_counter_ns()-t)/1e6,p.stderr
def measure(label,cmd):
    warm=call(cmd)[0]
    v=[call(cmd) for _ in range(5)]
    assert all(x[0]==warm for x in v)
    print(f"BENCH {label} median_ms={statistics.median(x[1] for x in v):.3f} min_ms={min(x[1] for x in v):.3f} repeats=5",flush=True)
    return warm
def axiom(d,label,source,expr):
    axc=d/(label+".axc"); axc.write_text(source.read_text()+'\nmain = >Out enc(Dec,'+expr+')++"\\n"\n')
    prog=d/(label+".axiom"); lib=d/(label+".so")
    _,dt,_=call([sys.executable,root/"compiler/axc.py",axc,"-o",prog])
    print(f"COMPILE {label} ms={dt:.3f}",flush=True)
    hosted=measure(label+"_hosted",[host,prog])
    _,dt,_=call([sys.executable,root/"compiler/axnative.py",prog,"-o",lib])
    print(f"NATIVE_COMPILE {label} ms={dt:.3f}",flush=True)
    cmd=[host,"--native",lib,prog]
    native=measure(label+"_native",cmd)
    assert native==hosted
    _,_,stats=call(cmd,dict(os.environ,AXIOM_NATIVE_STATS="1"))
    print(f"NATIVE_STATS {label} {stats.strip()}",flush=True)
    return hosted
with tempfile.TemporaryDirectory() as tmp:
    d=Path(tmp)
    exe=d/"baseline"
    call(["cc","-O3","-march=native",here/"baseline.c","-o",exe])
    source=here/"solver.axc"
    expr="fold(0,1..3000,(s,i) -> (s+e684prefix(2+i%89))%1000000007)"
    old=axiom(d,"v2_batch",here/"solver_v2.axc",expr)
    new=axiom(d,"v3_batch",source,expr)
    c=measure("c_batch",[exe,"batch",3000])
    assert old==new==c
    print("MATCHED_OUTPUT batch PASS",flush=True)
    # A single generalized problem: 99,999 consecutive terms, no repeated prefixes.
    scale=axiom(d,"v3_scale",source,"e684prefix(100000)")
    c=measure("c_scale",[exe,"prefix",100000])
    assert scale==c
    print("MATCHED_OUTPUT scale PASS",flush=True)
