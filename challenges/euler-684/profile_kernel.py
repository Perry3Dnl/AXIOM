"""Isolated kernel timings, matched C, separate diagnostics. Linux physical runners."""
import json, os, platform, statistics, subprocess, sys, tempfile
from pathlib import Path
here=Path(__file__).resolve().parent
root=here.parents[1]
env=dict(os.environ, AXIOM_THREADS="1")
def call(args, extra=None):
    p=subprocess.run(list(map(str,args)),capture_output=True,text=True,timeout=60,env=dict(env,**(extra or {})))
    if p.returncode: print(p.stdout,p.stderr,flush=True); p.check_returncode()
    return p
def compile_ax(d,name,source):
    src=d/(name+".axc"); src.write_text(source)
    out=d/(name+".axiom")
    call([sys.executable,root/"compiler/axc.py",src,"-o",out])
    return out
def lib(d,name,bc,enabled):
    out=d/(name+".so"); c=d/(name+".c")
    call([sys.executable,root/"compiler/axnative.py",bc,"-o",out,"--c",c],{"AXNATIVE_MOD_RANGE":str(enabled),"AXNATIVE_CFLAGS":"-march=native"})
    s=c.read_text()
    print("LOWERING",name,"identity",s.count("/* remainder identity */"),"conditional",s.count("/* bounded remainder */"),flush=True)
    return out
def main():
    print("PLATFORM",platform.machine(),platform.platform(),flush=True)
    with tempfile.TemporaryDirectory() as td:
        d=Path(td)
        host=d/"measure"; c=d/"c"
        sources=[root/"axiom_adapter"/x for x in ("axiom_runtime.c","axiom_vm2.c","axiom_num.c")]
        call(["cc","-O2","-I"+str(root/"axiom_memory"),*sources,root/"axiom_memory/axiom_memory.c",here/"measure_host.c","-ldl","-o",host])
        call(["cc","-O3","-march=native",here/"baseline_timed.c","-o",c])
        # Generic differential checks exercise identity, single subtraction, signed
        # Euclidean remainder, varying divisors, and values on each boundary.
        src='''f(x:I) = need x >= 0 !Range; need x < 17 !Range; x%17
g(x:I) = need x >= 0 !Range; need x < 34 !Range; x%17
h(x:I,m:I) = x%m
main = >Out join([enc(Dec,f(x)) | x <- 0..16]++[enc(Dec,g(x)) | x <- 0..33]++[enc(Dec,h(x,m)) | x <- (0-100)..100,m <- [0-17,0-1,1,17]]," ")'''
        # Escape source newlines inside AXIOM text literals, not Python strings.
        src=src.replace('"\n"','"\\n"')
        bc=compile_ax(d,"generic",src)
        libs=[lib(d,"generic"+str(v),bc,v) for v in (0,1)]
        lowered=(d/"generic1.c").read_text()
        assert "/* remainder identity */" in lowered, "identity lowering not exercised"
        assert "/* bounded remainder */" in lowered, "conditional lowering not exercised"
        ordinary=root/"axiom_adapter/axiom-host"
        want=call([ordinary,bc]).stdout
        expected=list(range(17))+[x%17 for x in range(34)]+[x%abs(m) for x in range(-100,101) for m in (-17,-1,1,17)]
        assert [int(x) for x in want.split()]==expected,repr(want)
        for so in libs: assert call([ordinary,"--native",so,bc]).stdout==want
        print("GENERIC_PARITY PASS",flush=True)
        solver=(here/"solver.axc").read_text()
        for n in (100000,1000000):
            bc=compile_ax(d,"kernel"+str(n),solver+f'\nmain = (>Out "@artp:mark"; result = e684prefix({n}); >Out "@artp:mark"; >Out enc(Dec,result))\n')
            before=lib(d,"before"+str(n),bc,0); after=lib(d,"after"+str(n),bc,1)
            cmds={"hosted":[host,bc],"native_before":[host,bc,before],"native_after":[host,bc,after],"C":[c,"prefix",n]}
            samples={k:[] for k in cmds}; stats={}
            expected=call(cmds["C"]).stdout.strip()
            for i in range(6):
                for k in list(cmds) if i%2==0 else reversed(cmds):
                    p=call(cmds[k]); assert p.stdout.strip()==expected,(k,n,p.stdout)
                    j=json.loads(p.stderr)
                    ns=j["kernel_ns"] if k=="C" else j["marks_ns"][1]-j["marks_ns"][0]
                    if k.startswith("native"): assert j["entries"]>0 and j["bails"]==0 and j["steps_out"]==0,j
                    if i: samples[k].append(ns)
                    stats[k]=j
            print("KERNEL",json.dumps({"n":n,"median_ns":{k:statistics.median(v) for k,v in samples.items()},"samples_ns":samples,"diagnostics":stats}),flush=True)
        # Memory instrumentation is deliberately excluded from timing. Use the same
        # workload without marker output; counters describe VM allocations only.
        bc=compile_ax(d,"memory",solver+'\nmain = >Out enc(Dec,e684prefix(100000))\n')
        so=lib(d,"memory_native",bc,1)
        mem=root/"axiom_adapter/axiom-host-memory"
        for k,cmd in [("hosted",[mem,bc]),("native",[mem,"--native",so,bc])]:
            p=call(cmd,{"AXIOM_MEMORY_STATS":"1","AXIOM_NATIVE_STATS":"1"})
            print("MEMORY",k,p.stderr.strip(),flush=True)
        print("ALL PASS",flush=True)
if __name__=="__main__": main()
