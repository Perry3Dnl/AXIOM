"""Original AXIOM source vs independent C on the same hosted ARM64 worker.
C is reference only. Timing includes process startup and output on both sides.
"""
import json, os, platform, statistics, subprocess, sys, tempfile, time
from pathlib import Path
from math import isqrt
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"core/native/arm64"))
from collection_source import CollectionNative

def main():
    assert platform.machine().lower() in ("aarch64","arm64")
    source=(HERE/"solver.axc").read_text()
    with tempfile.TemporaryDirectory() as d:
        root=Path(d); ref=root/"reference"; exe=root/"direct"; empty=root/"empty";empty.mkdir()
        subprocess.run(["cc","-O3","-std=c11",str(HERE/"reference.c"),"-o",str(ref)],check=True)
        env=dict(os.environ,PATH=str(empty))
        for variant in ("dense","odd"):
            for n in (0,1,2,3,4,9,49,100,997,10000,100000,1000000,10000000):
                t=time.perf_counter_ns()
                image=CollectionNative(source+f"\nmain = >Out enc(Dec, {variant}({n}))\n").build().image
                compile_ns=time.perf_counter_ns()-t
                exe.write_bytes(image);exe.chmod(0o755)
                want=subprocess.check_output([str(ref),variant,str(n)],text=True).strip()
                if n<=1000:
                    assert int(want)==sum(all(i%p for p in range(2,isqrt(i)+1)) for i in range(2,n+1))
                if n in (10000,100000,1000000,10000000):
                    assert int(want)=={10000:1229,100000:9592,1000000:78498,10000000:664579}[n]
                samples={"direct":[],"C":[]}
                for i in range(6 if n>=10000 else 1):
                    modes=("direct","C") if i%2==0 else ("C","direct")
                    for mode in modes:
                        cmd=[str(exe)] if mode=="direct" else [str(ref),variant,str(n)]
                        t=time.perf_counter_ns()
                        p=subprocess.run(cmd,capture_output=True,text=True,env=env,timeout=10)
                        elapsed=time.perf_counter_ns()-t
                        assert p.returncode==0 and p.stdout.strip()==want,(variant,n,mode,p.returncode,p.stdout,p.stderr,want)
                        if i or n<10000:samples[mode].append(elapsed)
                if n>=10000:
                    a,b=(statistics.median(samples[k])/1e6 for k in ("direct","C"))
                    print(json.dumps({"variant":variant,"n":n,"count":int(want),"direct_ms":a,"c_ms":b,"direct_over_c":a/b,"compile_ms":compile_ns/1e6,"samples_ns":samples}),flush=True)
                else:print(f"PASS {variant} {n} -> {want}",flush=True)
if __name__=="__main__":main()
