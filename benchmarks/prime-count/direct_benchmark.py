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
        root=Path(d); ref=root/"reference"; exe=root/"direct"; baseline=root/"baseline"; scalar=root/"scalar"; vector=root/"vector"; tight=root/"tight"; wide=root/"wide"; empty=root/"empty";empty.mkdir()
        subprocess.run(["cc","-O3","-std=c11",str(HERE/"reference.c"),"-o",str(ref)],check=True)
        env=dict(os.environ,PATH=str(empty))
        for variant in ("dense","odd"):
            for n in (0,1,2,3,4,9,49,100,997,10000,100000,1000000,10000000):
                t=time.perf_counter_ns()
                image=CollectionNative(source+f"\nmain = >Out enc(Dec, {variant}({n}))\n").build().image
                compile_ns=time.perf_counter_ns()-t
                exe.write_bytes(image);exe.chmod(0o755)
                original=CollectionNative(source+f"\nmain = >Out enc(Dec, {variant}({n}))\n");original.bulk=False;original.fused=False
                baseline.write_bytes(original.build().image);baseline.chmod(0o755)
                first=CollectionNative(source+f"\nmain = >Out enc(Dec, {variant}({n}))\n");first.vector=False;first.tight=False;first.fused=False
                scalar.write_bytes(first.build().image);scalar.chmod(0o755)
                second=CollectionNative(source+f"\nmain = >Out enc(Dec, {variant}({n}))\n");second.tight=False;second.wide=False;second.fused=False
                vector.write_bytes(second.build().image);vector.chmod(0o755)
                third=CollectionNative(source+f"\nmain = >Out enc(Dec, {variant}({n}))\n");third.tight=True;third.wide=False;third.fused=False
                tight.write_bytes(third.build().image);tight.chmod(0o755)
                fourth=CollectionNative(source+f"\nmain = >Out enc(Dec, {variant}({n}))\n");fourth.fused=False
                wide.write_bytes(fourth.build().image);wide.chmod(0o755)
                want=subprocess.check_output([str(ref),variant,str(n)],text=True).strip()
                if n<=1000:
                    assert int(want)==sum(all(i%p for p in range(2,isqrt(i)+1)) for i in range(2,n+1))
                if n in (10000,100000,1000000,10000000):
                    assert int(want)=={10000:1229,100000:9592,1000000:78498,10000000:664579}[n]
                samples={"direct":[],"wide":[],"tight":[],"vector":[],"scalar":[],"baseline":[],"C":[]}
                for i in range(6 if n>=10000 else 1):
                    modes=("direct","wide","tight","vector","scalar","baseline","C") if i%2==0 else ("C","baseline","scalar","vector","tight","wide","direct")
                    for mode in modes:
                        cmd=[str(exe)] if mode=="direct" else [str(wide)] if mode=="wide" else [str(tight)] if mode=="tight" else [str(vector)] if mode=="vector" else [str(scalar)] if mode=="scalar" else [str(baseline)] if mode=="baseline" else [str(ref),variant,str(n)]
                        t=time.perf_counter_ns()
                        p=subprocess.run(cmd,capture_output=True,text=True,env=env,timeout=10)
                        elapsed=time.perf_counter_ns()-t
                        assert p.returncode==0 and p.stdout.strip()==want,(variant,n,mode,p.returncode,p.stdout,p.stderr,want)
                        if i or n<10000:samples[mode].append(elapsed)
                if n>=10000:
                    a,b=(statistics.median(samples[k])/1e6 for k in ("direct","C"))
                    print(json.dumps({"variant":variant,"n":n,"count":int(want),"direct_ms":a,"c_ms":b,"direct_over_c":a/b,"wide_ms":statistics.median(samples["wide"])/1e6,"tight_ms":statistics.median(samples["tight"])/1e6,"vector_ms":statistics.median(samples["vector"])/1e6,"scalar_ms":statistics.median(samples["scalar"])/1e6,"baseline_ms":statistics.median(samples["baseline"])/1e6,"speedup":statistics.median(samples["baseline"])/1e6/a,"compile_ms":compile_ns/1e6,"samples_ns":samples}),flush=True)
                else:print(f"PASS {variant} {n} -> {want}",flush=True)
if __name__=="__main__":main()
