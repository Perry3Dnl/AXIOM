"""Same-run kernel and VM allocation comparison; no Euler answer printed."""
import json,os,platform,statistics,subprocess,sys,tempfile
from pathlib import Path
from oracle import pairs
here=Path(__file__).resolve().parent
root=here.parents[1]
env=dict(os.environ,AXIOM_THREADS="1")
def call(args,extra=None):
    p=subprocess.run(list(map(str,args)),capture_output=True,text=True,timeout=90,env=dict(env,**(extra or {})))
    if p.returncode:
        print(p.stderr,flush=True)
        p.check_returncode()
    return p
def main():
    print("PLATFORM",platform.machine(),platform.platform(),flush=True)
    source=(here/"solver.axc").read_text()
    with tempfile.TemporaryDirectory() as td:
        d=Path(td); host=d/"measure"; c=d/"c"
        sources=[root/"axiom_adapter"/x for x in ("axiom_runtime.c","axiom_vm2.c","axiom_num.c")]
        call(["cc","-O2","-I"+str(root/"axiom_memory"),*sources,root/"axiom_memory/axiom_memory.c",here/"measure_host.c","-ldl","-o",host])
        call(["cc","-O3","-march=native",here/"baseline.c","-o",c])
        # Generic range-storage tests. Keep results scalar, so the complete
        # operation can enter the native kernel; compare against an independent oracle.
        generic = '''r(a:I,b:I,v:I) =
  t = scatter(a..b, 0..2, (t,i) -> [i], (old,i) -> v+i);
  need len(t) >= 3 !Range;
  fold(0,0..2,(s,i) -> s+t[i])
main = >Out enc(Dec,r(START,END,VALUE))
'''
        # 3-element ranges: bit/byte/u16/u32/signed and out-of-layout writes.
        for lo,hi,value in [(0,2,0),(253,255,253),(254,256,254),
                            (65533,65535,65533),(65534,65536,65534),
                            (4294967293,4294967295,4294967293),
                            (4294967294,4294967296,4294967294),
                            (-3,-1,-3),(0,2,65536),(0,2,2**80)]:
            src=d/"range.axc"; bc=d/"range.axiom"; so=d/"range.so"
            src.write_text(generic.replace("START",str(lo)).replace("END",str(hi)).replace("VALUE",str(value)))
            call([sys.executable,root/"compiler/axc.py",src,"-o",bc])
            call([sys.executable,root/"compiler/axnative.py",bc,"-o",so])
            ordinary=root/"axiom_adapter/axiom-host"
            expected=str(3*value+3)
            for args in ([ordinary,bc],[ordinary,"--native",so,bc]):
                assert call(args).stdout.strip()==expected, (lo,hi,value)
        print("RANGE_STORAGE_PARITY PASS",flush=True)
        for n in (0,1,8,100000,1000000):
            expected=str(pairs(n))
            cmds={"C":[c,n]}; programs={}
            for label,fn in [("original","e72count"),("direct","e72count_direct")]:
                src=d/(label+".axc"); bc=d/(label+".axiom"); so=d/(label+".so")
                src.write_text(source+f'\nmain = (>Out "@artp:mark"; result = {fn}({n}); >Out "@artp:mark"; >Out enc(Dec,result))\n')
                call([sys.executable,root/"compiler/axc.py",src,"-o",bc])
                report=call([sys.executable,root/"compiler/axnative.py",bc,"-o",so,"--report"],{"AXNATIVE_CFLAGS":"-march=native"})
                old=d/(label+"_before.so")
                call([sys.executable,root/"compiler/axnative.py",bc,"-o",old],{"AXNATIVE_CFLAGS":"-march=native","AXNATIVE_RANGE_TABLES":"0"})
                cmds[label+"_before"]=[host,bc,old]
                print("NATIVE_REPORT",label,n,report.stdout.strip(),flush=True)
                cmds[label+"_hosted"]=[host,bc]
                cmds[label+"_native"]=[host,bc,so]
                programs[label]=(bc,so)
            samples={k:[] for k in cmds}; stats={}
            for i in range(6 if n>=100000 else 1):
                for k in list(cmds) if i%2==0 else reversed(cmds):
                    p=call(cmds[k]); assert p.stdout.strip()==expected,(k,n,"oracle mismatch")
                    j=json.loads(p.stderr)
                    ns=j["kernel_ns"] if k=="C" else j["marks_ns"][1]-j["marks_ns"][0]
                    if i or n<100000:samples[k].append(ns)
                    stats[k]=j
            print("KERNEL",json.dumps({"n":n,"median_ns":{k:statistics.median(v) for k,v in samples.items()},"samples_ns":samples,"diagnostics":stats}),flush=True)
            if n==100000:
                mem=root/"axiom_adapter/axiom-host-memory"
                for label,(bc,so) in programs.items():
                    for mode,args in [("hosted",[mem,bc]),("native",[mem,"--native",so,bc])]:
                        p=call(args,{"AXIOM_MEMORY_STATS":"1","AXIOM_NATIVE_STATS":"1"})
                        assert p.stdout.replace("@artp:mark","").strip()==expected
                        print("MEMORY",label,mode,p.stderr.strip(),flush=True)
    print("ALL PASS",flush=True)
if __name__=="__main__":main()
