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
        backend.BUFFER_WORDS=int(words)
        src="\n".join((ROOT/path).read_text() for path in sources)
        machine=Machine(src+"\nui_init()=0\nui_frame()=0\nui_touch(x:I,y:I)=0\n")
        if backend.BUFFER_WORDS:
            machine.uc.mem_write(BASE+machine.c.labels["buffer"],bytes(backend.BUFFER_WORDS*8))
        machine.uc.hook_del(machine.code_hook)
        machine.uc.hook_add(UC_HOOK_CODE,machine.step,begin=0x4000000,end=0x4000000)
        machine.uc.hook_add(UC_HOOK_CODE,machine.step,begin=0x5000000,end=0x5000fff)
        result=machine.call("axiom:native_test",limit=int(budget))
        ok=not machine.fault and result==0
        print(("PASS " if ok else "FAIL ")+name+" result="+str(result),flush=True)
        if not ok: failed+=1
    return int(failed!=0)
if __name__=="__main__": sys.exit(main())
