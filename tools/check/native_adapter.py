"""Transitional ARM64 execution adapter for AXIOM-authored native checks.

No mathematical assertions here. AXIOM native_test returns a result code.
Unicorn executes emitted machine code; no AXIOM instruction interpreter.
"""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"core/native/android"))
from test_direct import Machine,backend,BASE,UC_HOOK_CODE
def main():
    failed=0
    for line in (ROOT/"tools/check/native-manifest.txt").read_text().splitlines():
        if not line.strip() or line.startswith("#"): continue
        name,words,budget,*sources=line.split()
        ui=sources[0].startswith("@ui:")
        repeat=int(sources.pop(0).split(":")[1]) if ui else 1
        backend.set_frame(512,896) if ui else backend.set_frame(160,128)
        backend.TOUCH_EVENTS=ui
        backend.BUFFER_WORDS=int(words)
        src="\n".join((ROOT/path).read_text() for path in sources)
        suffix="\npv_build()=0\n" if ui else "\nui_init()=0\nui_frame()=0\nui_touch(x:I,y:I)=0\n"
        machine=Machine(src+suffix)
        if backend.BUFFER_WORDS:
            machine.uc.mem_write(BASE+machine.c.labels["buffer"],bytes(backend.BUFFER_WORDS*8))
        machine.uc.hook_del(machine.code_hook)
        machine.uc.hook_add(UC_HOOK_CODE,machine.step,begin=0x4000000,end=0x4000000)
        machine.uc.hook_add(UC_HOOK_CODE,machine.step,begin=0x5000000,end=0x5000fff)
        result=machine.call("axiom:native_test_init",limit=int(budget)) if ui else 0
        ok=not machine.fault and result==0
        for frame in range(repeat):
            if not ok: break
            result=machine.call("axiom:native_test",limit=int(budget))
            ok=not machine.fault and result==0
        print(("PASS " if ok else "FAIL ")+name+" result="+str(result)+(" frame="+str(frame) if ui else ""),flush=True)
        if not ok:
            if ui and result==112:
                n=machine.call("axiom:ps_n")
                nx=machine.call("axiom:pq_nx")
                cell=machine.call("native_load",114704+2*n+2*nx)
                pressure=machine.call("native_load",114705+2*n+2*nx)
                signed=lambda x: x-(1<<64) if x>=(1<<63) else x
                print("EOS diagnostic cell="+str(cell)+" pressure="+str(signed(pressure))+" material="+str(machine.call("axiom:ps_material",cell))+" volume_nL="+str(signed(machine.call("axiom:pq_volume",cell)))+" baseline="+str(machine.call("axiom:ps_p",cell)),flush=True)
            failed+=1
    return int(failed!=0)
if __name__=="__main__": sys.exit(main())
