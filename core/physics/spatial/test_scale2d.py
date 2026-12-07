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
def safe(a,b,reverse):
    # Independent sweep-and-prune on start x, then reconstruct exact sequential
    # order. Current positions update only after each segment is certified.
    import bisect
    order=sorted(range(len(a)),key=lambda i:a[i][0])
    xs=[a[i][0] for i in order]
    cur=list(a)
    for i in (range(len(a)-1,-1,-1) if reverse else range(len(a))):
        x,y=cur[i]; X,Y=b[i]
        assert 32<=X<=8160 and 32<=Y<=8160
        assert abs(X-x)<=16 and abs(Y-y)<=16
        lo=bisect.bisect_left(xs,x-96)
        hi=bisect.bisect_right(xs,x+96)
        for k in range(lo,hi):
            j=order[k]
            if j==i: continue
            xx,yy=cur[j]
            if abs(yy-y)>=80 or abs(xx-x)>=80: continue
            rx,ry=x-xx,y-yy
            sx,sy=X-xx,Y-yy
            vx,vy=sx-rx,sy-ry
            v2=vx*vx+vy*vy
            dot=rx*vx+ry*vy
            assert rx*rx+ry*ry>=4096 and sx*sx+sy*sy>=4096
            if v2 and -v2<dot<0:
                assert (rx*rx+ry*ry)*v2-dot*dot>=4096*v2
        cur[i]=(X,Y)
    assert cur==b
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
        safe(old,new,t%2)
        total+=moved
    assert new[8000:]==rigid
    print("SCALE",t,"particles",len(new),"moved",moved,"emulated_ms",round(ms,3),flush=True)
    old=new
assert total>=32000,"less than half of mobile particles moved on average"
print("PASS 8192-particle non-overlap, fixed solids, actual movement",total,flush=True)
