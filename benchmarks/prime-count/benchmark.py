"""Prime count differential and scaling test; bounded single-run measurements."""
import json, os, random, re, statistics, subprocess, sys, tempfile, time
from pathlib import Path
from math import isqrt
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
COUNTS = {10000:1229,100000:9592,1000000:78498,10000000:664579}
HOST = ROOT/"axiom_adapter/axiom-host"
SOURCE = (HERE/"solver.axc").read_text()
rows = []

def run(cmd, limit=30, stats=False, unfused=False, generic=False, nofill=False, switches=None):
    env = dict(os.environ)
    env.pop("AXIOM_NATIVE_STATS",None)
    env.pop("AXIOM_VM_NO_FUSION",None)
    env.pop("AXIOM_VM_NO_COMPACT",None)
    env.pop("AXIOM_VM_NO_FILL",None)
    if generic: env["AXIOM_VM_NO_COMPACT"]="1"
    if nofill: env["AXIOM_VM_NO_FILL"]="1"
    if unfused: env["AXIOM_VM_NO_FUSION"]="1"
    for key in ("AXIOM_VM_NO_FRAMES","AXIOM_VM_NO_DIRECT_BYTES","AXIOM_VM_NO_CURSOR"):
        env.pop(key,None)
    if switches: env.update(switches)
    if stats: env["AXIOM_NATIVE_STATS"]="1"
    t=time.perf_counter()
    p=subprocess.run([str(x) for x in cmd],capture_output=True,text=True,timeout=limit,env=env)
    return p, time.perf_counter()-t

def build(source, tmp, name):
    src, bc, lib = [tmp/(name+ext) for ext in (".axc",".axiom",".so")]
    src.write_text(source)
    p, ac=run([sys.executable,ROOT/"compiler/axc.py",src,"-o",bc])
    if p.returncode: raise RuntimeError(p.stderr)
    p, nc=run([sys.executable,ROOT/"compiler/axnative.py",bc,"-o",lib,"--report"])
    if p.returncode: raise RuntimeError(p.stderr)
    print("Native report",name,p.stdout,p.stderr,flush=True)
    return bc,lib,ac,nc

def native_stats(stderr):
    for line in stderr.splitlines():
        try:
            v=json.loads(line)
            if "native" in v:return v["native"]
        except ValueError: pass
    return None

def measure(cmd, tmp, expected, stats=False, unfused=False, generic=False, nofill=False):
    rss=tmp/"rss.txt"
    rss.unlink(missing_ok=True)
    p,t=run(["/usr/bin/time","-f","%M","-o",rss,"timeout","30s",*cmd],limit=35,stats=stats,unfused=unfused,generic=generic,nofill=nofill)
    row={"runtime_s":round(t,6),"peak_rss_kib":int(rss.read_text().splitlines()[-1]),
         "status":"timeout" if p.returncode==124 else "pass" if p.returncode==0 and p.stdout.strip()==str(expected) else "failure",
         "output":p.stdout.strip()}
    if stats: row["native_stats"]=native_stats(p.stderr)
    if row["status"]=="failure":row["stderr"]=p.stderr
    return row

def trial_count(n):
    return sum(all(i%p for p in range(2,isqrt(i)+1)) for i in range(2,n+1))

# Pinned, verified compact-sequence engine preceding this PR. No different solver
# or compiler is used for the comparison. Build both hosts on this runner.
BASELINE="44771b01b5437ad0530ab0c349591dc94cd01bc9"

def compare_engines(tmp):
    old=tmp/"baseline"
    # Actions checkout is normally shallow. Fetch only the known project commit.
    p=subprocess.run(["git","-C",str(ROOT),"fetch","--no-tags","--depth=1","origin",BASELINE],
                     capture_output=True,text=True,timeout=30)
    if p.returncode: raise RuntimeError(p.stderr)
    subprocess.run(["git","-C",str(ROOT),"worktree","add","--detach",str(old),BASELINE],
                   check=True,timeout=30)
    try:
        subprocess.run(["make","-C",str(old/"axiom_adapter"),"axiom-host"],check=True,timeout=60)
        off={"AXIOM_VM_NO_FRAMES":"1","AXIOM_VM_NO_DIRECT_BYTES":"1","AXIOM_VM_NO_CURSOR":"1"}
        for n in (1000000,10000000):
            want=COUNTS[n]
            bc,lib,_,_=build(SOURCE+"\nmain = >Out enc(Dec, odd("+str(n)+"))\n",tmp,"compare"+str(n))
            # Expose isolated contributions in both execution modes; native ABI
            # and program bytes must match. Rotate order to limit thermal bias.
            for native in (False,True):
                args=["--native",lib,bc] if native else [bc]
                modes=[
                    ("previous",old/"axiom_adapter/axiom-host",{}),
                    ("new-all-off",HOST,off),
                    ("new-cursor-only",HOST,{k:v for k,v in off.items() if k!="AXIOM_VM_NO_CURSOR"}),
                    ("new-frames-only",HOST,{k:v for k,v in off.items() if k!="AXIOM_VM_NO_FRAMES"}),
                    ("new-direct-only",HOST,{k:v for k,v in off.items() if k!="AXIOM_VM_NO_DIRECT_BYTES"}),
                    ("new-all-on",HOST,{})]
                samples={name:[] for name,_,_ in modes}
                for iteration in range(5):
                    order=modes[iteration%len(modes):]+modes[:iteration%len(modes)]
                    for name,host,switches in order:
                        p,t=run([host,*args],switches=switches)
                        if p.returncode or p.stdout.strip()!=str(want):
                            raise RuntimeError((name,n,p.stdout,p.stderr))
                        samples[name].append(t)
                med={k:statistics.median(v) for k,v in samples.items()}
                record={"comparison":"same-runner","baseline":BASELINE,"n":n,
                        "execution":"native" if native else "interpreter","expected":want,
                        "samples_s":samples,"median_s":med}
                print(json.dumps(record),flush=True)
                rows.append(record)
    finally:
        subprocess.run(["git","-C",str(ROOT),"worktree","remove","--force",str(old)],
                       check=True,timeout=30)

def main():
    print(subprocess.check_output(["lscpu"],text=True),flush=True)
    print(subprocess.check_output(["cc","--version"],text=True),flush=True)
    rng=random.Random(20261201)
    small=sorted(set(range(0,40))|{48,49,50,120,121,122,168,169,170,288,289,290,997,1000}|{rng.randrange(1001) for _ in range(30)})
    expected=[trial_count(n) for n in small]
    failed=False
    with tempfile.TemporaryDirectory() as d:
        tmp=Path(d)
        c=tmp/"sieve"
        p,ct=run(["cc","-O3","-std=c11","-Wall","-Wextra",HERE/"reference.c","-o",c])
        if p.returncode: raise RuntimeError(p.stderr)
        for variant in ("dense","odd"):
            calls=",".join(str(n) for n in small)
            source=SOURCE+"\nmain = >Out enc(Json, ["+variant+"(n) | n <- ["+calls+"]])\n"
            bc,lib,_,_=build(source,tmp,variant+"-correct")
            for mode,cmd in [("interpreter-generic",[HOST,bc]),("interpreter",[HOST,bc]),("native-generic",[HOST,"--native",lib,bc]),("native-compact-nofill",[HOST,"--native",lib,bc]),("native",[HOST,"--native",lib,bc])]:
                p,t=run(cmd,stats=mode.startswith("native"),generic=mode.endswith("-generic"),nofill=mode.endswith("-nofill"))
                ok=p.returncode==0 and json.loads(p.stdout)==expected
                print(json.dumps({"variant":variant,"mode":mode,"correctness_cases":len(small),"status":"pass" if ok else "failure","native_stats":native_stats(p.stderr)}),flush=True)
                if not ok: raise RuntimeError(p.stderr+" "+p.stdout)
            for n,want in zip(small,expected):
                p,_=run([c,variant,str(n)])
                assert p.returncode==0 and p.stdout.strip()==str(want)
            for n,want in COUNTS.items():
                if variant=="dense" and n==10000000:continue
                bc,lib,ac,nc=build(SOURCE+"\nmain = >Out enc(Dec, "+variant+"("+str(n)+")) ++ \"\\n\"\n",tmp,variant+str(n))
                for mode,cmd in [("C",[c,variant,str(n)]),("interpreter-generic",[HOST,bc]),("interpreter",[HOST,bc]),("native-generic",[HOST,"--native",lib,bc]),("native-compact-nofill",[HOST,"--native",lib,bc]),("native",[HOST,"--native",lib,bc])]:
                    repeats=3
                    runs=[]
                    for _ in range(repeats):
                        result=measure(cmd,tmp,want,stats=mode.startswith("native"),generic=mode.endswith("-generic"),nofill=mode.endswith("-nofill"))
                        runs.append(result)
                        if result["status"]!="pass":break
                    status=next((x["status"] for x in runs if x["status"]!="pass"),"pass")
                    row={"variant":variant,"mode":mode,"n":n,"expected":want,"status":status,
                         "compile_s":round(ct if mode=="C" else ac,6),
                         "native_compile_s":round(nc,6) if mode.startswith("native") else None,
                         "median_s":statistics.median(x["runtime_s"] for x in runs),
                         "peak_rss_kib":max(x["peak_rss_kib"] for x in runs),"runs":runs}
                    rows.append(row);print(json.dumps(row),flush=True)
                    Path("prime-count-results.json").write_text(json.dumps(rows,indent=2))
                    if status!="pass" and (status!="timeout" or n<=1000000):failed=True
        if os.environ.get("GITHUB_ACTIONS")=="true" and not failed:
            compare_engines(tmp)
    return 1 if failed else 0
if __name__=="__main__":
    try: sys.exit(main())
    finally: Path("prime-count-results.json").write_text(json.dumps(rows,indent=2))
