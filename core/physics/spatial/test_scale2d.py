"""8192 particle native certification. Python checks independent local swept pairs."""
import sys,time,struct
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"core/native/android"))
from test_direct import Machine,backend,BASE,UC_HOOK_CODE
backend.BUFFER_WORDS=65536
here=Path(__file__).parent
m=Machine((here/"pressure2d.axc").read_text()+"\n"+(here/"scale2d.axc").read_text()+"\nui_init()=0\nui_frame()=0\nui_touch(x:I,y:I)=0\n")
addr=BASE+m.c.labels["buffer"]
m.uc.mem_write(addr,bytes(65536*8))
m.uc.hook_del(m.code_hook)
m.uc.hook_add(UC_HOOK_CODE,m.step,begin=0x4000000,end=0x4000000)
m.uc.hook_add(UC_HOOK_CODE,m.step,begin=0x5000000,end=0x5000fff)
def c(n,*a):
    v=m.call("axiom:"+n,*a,limit=500000000)
    assert not m.fault,(n,a,m.logs)
    return v if v<2**63 else v-2**64
def positions():
    a=struct.unpack("<16384q",m.uc.mem_read(addr,16384*8))
    return list(zip(a[:8192],a[8192:]))
def safe(a,b):
    # Independent sweep-and-prune on sorted x, exact rational comparison
    order=sorted(range(len(a)),key=lambda i:a[i][0])
    for pos,i in enumerate(order):
        x,y=a[i]; X,Y=b[i]
        assert 32<=X<=8160 and 32<=Y<=8160
        assert abs(X-x)<=16 and abs(Y-y)<=16
        for k in range(pos+1,len(order)):
            j=order[k]; xx,yy=a[j]
            if xx-x>=96: break
            if abs(yy-y)>=96: continue
            rx,ry=x-xx,y-yy
            sx,sy=X-b[j][0],Y-b[j][1]
            vx,vy=sx-rx,sy-ry
            v2=vx*vx+vy*vy
            dot=rx*vx+ry*vy
            assert rx*rx+ry*ry>=4096 and sx*sx+sy*sy>=4096
            if v2 and -v2<dot<0:
                assert (rx*rx+ry*ry)*v2-dot*dot>=4096*v2
c("sc_scene")
old=positions()
assert len(set(old))==8192
rigid=old[8000:]
total=0
for t in range(8):
    c("sc_pattern",t)
    begin=time.perf_counter()
    moved=c("sc_step")
    ms=(time.perf_counter()-begin)*1000
    new=positions()
    if moved<0: assert new==old
    else:
        assert moved==sum(x!=y for x,y in zip(old,new))
        safe(old,new)
        total+=moved
    assert new[8000:]==rigid
    print("SCALE",t,"particles",len(new),"moved",moved,"emulated_ms",round(ms,3),flush=True)
    old=new
assert total>=8192,"insufficient actual motion in scale workload"
print("PASS 8192-particle non-overlap, fixed solids, actual movement",total,flush=True)
