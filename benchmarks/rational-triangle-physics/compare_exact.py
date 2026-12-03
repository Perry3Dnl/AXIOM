"""Paired exact ARTP comparison: baseline and candidate, identical bytecode/runner."""
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess as S
import sys
import tempfile
import time
from verify import exact,oracle

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
OUT=Path("artp-exact-results")
BASE="a66c6a727bf6beb6ade022224a432e5df64d7cc5"
def run(args,**kw):
    p=S.run([str(x) for x in args],capture_output=True,text=True,**({"timeout":12}|kw))
    if p.returncode:
        print(p.stdout,p.stderr,flush=True)
        p.check_returncode()
    return p
def main():
    if os.environ.get("GITHUB_ACTIONS")!="true": raise SystemExit("Use GitHub Actions")
    OUT.mkdir(exist_ok=True)
    metadata={"baseline":BASE,"candidate":os.environ.get("GITHUB_SHA"),"repeats":5,
              "cpu":next(x.split(":",1)[1].strip() for x in Path("/proc/cpuinfo").read_text().splitlines() if x.startswith("model name")),
              "method":"Same bytecode, raw exact P0, no cost(), alternating paired order; one warm-up, 5 samples; phase timers exclude init and JSON."}
    rows=[]
    source=(HERE/"solver.axc").read_text()
    deadline=time.monotonic()+150
    with tempfile.TemporaryDirectory() as td:
        tmp=Path(td)
        old=tmp/"old_num.c"
        old.write_text(run(["git","show",BASE+":axiom_adapter/axiom_num.c"]).stdout)
        hosts={}
        for label,num in (("baseline",old),("optimized",ROOT/"axiom_adapter/axiom_num.c")):
            host=tmp/label
            run(["cc","-O2","-std=c11","-Wall","-Wextra","-Wpedantic","-Werror",
                 "-I"+str(ROOT/"axiom_memory"),"-I"+str(ROOT/"axiom_adapter"),
                 ROOT/"axiom_adapter/axiom_runtime.c",ROOT/"axiom_adapter/axiom_vm2.c",num,
                 ROOT/"axiom_memory/axiom_memory.c",HERE/"measure_host.c","-o",host])
            hosts[label]=host
        for n,r,frames,mode in [(n,10,2,m) for n in (100,1000) for m in range(3)]:
            if time.monotonic()+10>deadline: raise RuntimeError("Comparison wall budget exhausted")
            src=tmp/"run.axc";bc=tmp/"run.axiom"
            src.write_text(source+f'''
main = (
  >Out "@artp:mark";
  initial = scene({n},{r},false);
  >Out "@artp:mark";
  result = fold(initial,1..{frames},(ps,i) -> (
    next = step(ps,{mode});
    >Out "@artp:mark";
    next
  ));
  >Out enc(Json, states(result));
  >Out "@artp:mark"
)
''')
            run([sys.executable,ROOT/"compiler/axc.py",src,"-o",bc])
            samples={label:[] for label in hosts};digest=None
            for repeat in range(6):
                labels=list(hosts)
                if repeat%2: labels.reverse()
                for label in labels:
                    p=run([hosts[label],bc])
                    actual_hash=hashlib.sha256(p.stdout.encode()).hexdigest()
                    if digest is None:
                        digest=actual_hash
                        if n*r<=1000: assert exact(json.loads(p.stdout))==oracle(n,r,False,frames)
                    assert actual_hash==digest,(n,r,mode,label)
                    metrics=json.loads(p.stderr);marks=metrics["marks_ns"]
                    assert len(marks)==frames+3
                    if repeat:
                        samples[label].append({"init_ms":(marks[1]-marks[0])/1e6,
                            "frame_ms":[(marks[i+2]-marks[i+1])/1e6 for i in range(frames)],
                            "mean_frame_ms":(marks[-2]-marks[1])/frames/1e6,
                            "serialization_ms":(marks[-1]-marks[-2])/1e6,
                            "peak_rss_kib":metrics["peak_rss_kib"]})
            med={label:statistics.median(s["mean_frame_ms"] for s in ss) for label,ss in samples.items()}
            row={"points":n*r,"n":n,"r":r,"frames":frames,"variant":"ABC"[mode],
                 "median_frame_ms":med,"speedup":med["baseline"]/med["optimized"],
                 "optimized_updates_per_second":n*r/med["optimized"]*1000,
                 "state_sha256":digest,"samples":samples}
            rows.append(row)
            (OUT/"results.json").write_text(json.dumps({"metadata":metadata,"cases":rows},indent=2))
            print(json.dumps({k:v for k,v in row.items() if k!="samples"}),flush=True)

        # Small longer-horizon probes, with explicit timeout status; never turn a timeout into !Budget.
        for frames in (3,4,10):
            src=tmp/"growth.axc";bc=tmp/"growth.axiom"
            src.write_text(source+f'\nmain = >Out enc(Json, states(run(1,10,false,2,{frames})))\n')
            run([sys.executable,ROOT/"compiler/axc.py",src,"-o",bc])
            row={"probe_frames":frames,"points":10,"runs":{}}
            digest=None
            for label,host in hosts.items():
                started=time.monotonic()
                try:
                    p=run([host,bc],timeout=6)
                    h=hashlib.sha256(p.stdout.encode()).hexdigest()
                    if digest is None: digest=h
                    else: assert h==digest
                    row["runs"][label]={"status":"ok","process_s":time.monotonic()-started,"sha256":h}
                except S.TimeoutExpired:
                    row["runs"][label]={"status":"external_timeout","limit_s":6}
            rows.append(row);print(json.dumps(row),flush=True)
    (OUT/"results.json").write_text(json.dumps({"metadata":metadata,"cases":rows},indent=2))
    print("PASS: paired engines agree exactly on every completed common workload",flush=True)
if __name__=="__main__": main()
