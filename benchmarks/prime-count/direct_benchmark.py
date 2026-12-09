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
def eam_matrix():
    """Compare the same prime count via dense odd, segmented bit, or shared EAM.
    Each group has its own matched C executable/arguments; no cross-worker reuse.
    """
    import bytecode_native
    repo = HERE.parents[1]
    module = repo / "compiler/modules/axiom/number_theory.axc"
    segmented = repo / "benchmarks/segmented-sieve"
    cases = (("odd", 10**7, 664579), ("bits", 10**8, 5761455),
             ("bits", 10**10, 455052511))
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        empty = root / "empty"; empty.mkdir()
        env = dict(os.environ, PATH=str(empty))
        refs = {}
        for kind, path in (("odd", HERE), ("bits", segmented)):
            ref = root / ("c-" + kind)
            subprocess.run(["cc", "-O3", "-march=native", "-std=c11",
                            str(path / "reference.c"), "-o", str(ref)], check=True)
            refs[kind] = ref

        def checked_code(program, name):
            src = root / (name + ".axc")
            bc = root / (name + ".axiom")
            src.write_text(program)
            subprocess.run([sys.executable, str(repo / "compiler/axc.py"),
                            str(src), "-o", str(bc)], check=True)
            return bc.read_bytes()

        for kind, n, expected in cases:
            if kind == "odd":
                program = (HERE / "solver.axc").read_text() + f"\nmain = >Out enc(Dec, odd({n}))\n"
                checked_code(program, "ordinary")
                image = CollectionNative(program).build().image
                reference = [str(refs[kind]), "odd", str(n)]
            else:
                program = (segmented / "solver.axc").read_text() + f"\nmain = >Out enc(Dec, segbits({n},512))\n"
                image = bytecode_native.compile_program(checked_code(program, "ordinary"))
                reference = [str(refs[kind]), "bits", str(n), "512"]
            ordinary = root / "ordinary"
            ordinary.write_bytes(image); ordinary.chmod(0o755)
            eam = root / "eam"
            program = f'use "{module}" (prime_count)\nmain = >Out enc(Dec, prime_count({n}))\n'
            eam.write_bytes(bytecode_native.compile_program(checked_code(program, "adaptive")))
            eam.chmod(0o755)
            commands = {"EXONOMS": [str(ordinary)], "C": reference, "EAM": [str(eam)]}
            names = list(commands)
            samples = {name: [] for name in names}
            for i in range(-1, 3):
                for name in names[i%3:] + names[:i%3]:
                    t = time.perf_counter_ns()
                    p = subprocess.run(commands[name], capture_output=True, text=True,
                                       env=env, timeout=600)
                    ms = (time.perf_counter_ns()-t)/1e6
                    assert p.returncode == 0 and p.stdout.strip() == str(expected), (kind,n,name,p.returncode,p.stdout,p.stderr)
                    if i >= 0:
                        samples[name].append(ms)
            print(json.dumps({"workload": "prime_count", "reference": kind,
                              "reference_window_bytes": 4096 if kind == "bits" else None,
                              "n": n, "result": expected, "runs": 3,
                              "method": "same native ARM64 worker; one warmup, rotating order; EAM quotient algorithm; startup and output included",
                              "best_ms": {k:min(v) for k,v in samples.items()},
                              "median_ms": {k:statistics.median(v) for k,v in samples.items()},
                              "samples_ms": samples}), flush=True)

if __name__=="__main__":
    if sys.argv[1:] == ["--eam-matrix"]: eam_matrix()
    else: main()
