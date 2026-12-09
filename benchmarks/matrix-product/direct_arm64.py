"""Native execution only; Python independently constructs exact reference results."""
import json, os, platform, statistics, subprocess, sys, tempfile, time
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT/"core/native/arm64"))
import bytecode_native

def oracle(n,r,seed):
    u=[(i*7+seed*3)%17-8 for i in range(n*r)]
    v=[(i*11+seed*5)%19-9 for i in range(n*r)]
    b=[(i*13+seed*7)%23-11 for i in range(n*n)]
    # Independent factor contraction, Python arbitrary precision.
    mid=[sum(v[k*r+t]*b[k*n+j] for k in range(n)) for t in range(r) for j in range(n)]
    return [sum(u[i*r+t]*mid[t*n+j] for t in range(r)) for i in range(n) for j in range(n)]

def main():
    assert platform.machine().lower() in ("aarch64","arm64")
    body=(HERE/"solver.axc").read_text().replace("../../compiler/",str(ROOT/"compiler")+"/")
    with tempfile.TemporaryDirectory() as d:
        root=Path(d); empty=root/"empty";empty.mkdir()
        env=dict(os.environ,PATH=str(empty))
        ref=root/"reference"
        subprocess.run(["cc","-O3","-march=native","-std=c11",str(HERE/"reference.c"),"-o",str(ref)],check=True)
        def compile_entry(name,expr):
            src=root/(name+".axc");bc=root/(name+".axiom");exe=root/name
            src.write_text(body+"\nmain = >Out enc(Dec,"+expr+")\n")
            subprocess.run([sys.executable,str(ROOT/"compiler/axc.py"),str(src),"-o",str(bc)],check=True)
            exe.write_bytes(bytecode_native.compile_program(bc.read_bytes()));exe.chmod(0o755)
            return [str(exe)]
        def run(cmd):
            p=subprocess.run(cmd,capture_output=True,text=True,env=env,timeout=120)
            assert p.returncode==0,(cmd,p.returncode,p.stderr)
            return p.stdout.strip()
        assert run(compile_entry("verify","check()"))=="0"
        print(json.dumps({"verification":"elementwise native equivalence","cases":90}),flush=True)
        for n,r in ((16,2),(64,4),(128,4),(256,4)):
            seed=3
            want=oracle(n,r,seed)
            expected=str(sum(v*(1+i%97) for i,v in enumerate(want)))
            assert list(map(int,run([str(ref),str(n),str(r),str(seed),"full"]).split()))==want
            commands={"EXONOMS":compile_entry("ordinary",f"digest(ordinary({n},{r},{seed}))"),
                      "C":[str(ref),str(n),str(r),str(seed),"digest"],
                      "EAM":compile_entry("adaptive",f"digest(adaptive({n},{r},{seed}))")}
            samples={k:[] for k in commands};names=list(commands)
            for i in range(-1,5):
                for name in names[i%3:]+names[:i%3]:
                    t=time.perf_counter_ns()
                    got=run(commands[name])
                    ms=(time.perf_counter_ns()-t)/1e6
                    assert got==expected,(n,r,name,got,expected)
                    if i>=0:samples[name].append(ms)
            print(json.dumps({"workload":"factorized_matrix_product","n":n,"rank":r,"result":expected,
                "method":"same ARM64 worker, median of five after warmup; input construction, full output computation and digest included",
                "dense_multiply_add_terms":n*n*r+n*n*n,"eam_multiply_add_terms":2*n*n*r,
                "median_ms":{k:statistics.median(v) for k,v in samples.items()},"best_ms":{k:min(v) for k,v in samples.items()},"samples_ms":samples}),flush=True)
if __name__=="__main__":main()
