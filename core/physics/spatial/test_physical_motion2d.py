"""Physical scene variable-diameter continuous geometry, native ARM64."""
import bisect,sys,struct
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"core/native/android"))
from test_direct import Machine,backend,BASE,UC_HOOK_CODE
backend.BUFFER_WORDS=147456
here=Path(__file__).parent
m=Machine("\n".join((here/p).read_text() for p in ("pressure2d.axc","physical_scene2d.axc","physical_motion2d.axc"))+"\nui_init()=0\nui_frame()=0\nui_touch(x:I,y:I)=0\n")
addr=BASE+m.c.labels["buffer"]
m.uc.mem_write(addr,bytes(147456*8))
m.uc.hook_del(m.code_hook)
m.uc.hook_add(UC_HOOK_CODE,m.step,begin=0x4000000,end=0x4000000)
m.uc.hook_add(UC_HOOK_CODE,m.step,begin=0x5000000,end=0x5000fff)
def c(n,*a):
    v=m.call("axiom:"+n,*a,limit=500000000)
    assert not m.fault,(n,a,m.logs)
    return v if v<2**63 else v-2**64
def arr(k,n):
    return struct.unpack("<"+"q"*n,m.uc.mem_read(addr+16384*k*8,n*8))
def pos(n):
    return list(zip(arr(0,n),arr(1,n)))
def certify(old,new,d,limit,reverse):
    order=sorted(range(len(old)),key=lambda i:old[i][0])
    xs=[old[i][0] for i in order]
    cur=list(old)
    maxr=max(d)
    for i in (range(len(old)-1,-1,-1) if reverse else range(len(old))):
        x,y=cur[i]; X,Y=new[i]
        assert d[i]<=2*X<=8000000000-d[i] and d[i]<=2*Y<=12000000000-d[i]
        assert abs(X-x)<=limit and abs(Y-y)<=limit
        lo=bisect.bisect_left(xs,x-maxr-2*limit)
        hi=bisect.bisect_right(xs,x+maxr+2*limit)
        for k in range(lo,hi):
            j=order[k]
            if j==i: continue
            xx,yy=cur[j]
            r=(d[i]+d[j])//2
            if abs(x-xx)>=r+limit or abs(y-yy)>=r+limit: continue
            rx,ry=x-xx,y-yy
            sx,sy=X-xx,Y-yy
            vx,vy=sx-rx,sy-ry
            v2=vx*vx+vy*vy
            dot=rx*vx+ry*vy
            assert rx*rx+ry*ry>=r*r and sx*sx+sy*sy>=r*r
            if v2 and -v2<dot<0:
                assert (rx*rx+ry*ry)*v2-dot*dot>=r*r*v2
        cur[i]=(X,Y)
    assert cur==new
total=0
for spacing in (27,24,20):
    n=c("ps_init",2000,3000,1000,1000,spacing)
    assert n>=8000
    d=arr(2,n); original=[arr(k,n) for k in range(2,7)]
    old=pos(n)
    assert c("pm_begin",4000000,0)==1
    assert c("pm_move",1,0,0)==-1
    assert c("pm_move",0,5000000,0)==-1
    assert c("pm_end")==-1
    assert c("pm_begin",4000000,0)==-2
    for i in range(n):
        assert c("pm_move",i,0,0)==0
    assert c("pm_end")==1
    assert pos(n)==old
    for t in range(2):
        moved=c("pm_fixture",4000000,t%2,t)
        new=pos(n)
        assert moved==sum(x!=y for x,y in zip(old,new))
        certify(old,new,d,4000000,t%2)
        assert [arr(k,n) for k in range(2,7)]==original
        print("PHYSICAL_MOTION",spacing,n,t,"moved",moved,flush=True)
        total+=moved; old=new
# Full square-packed 20mm scene may be immobile. Do not mask this with
# reduced diameters. At uneven cell dimensions the available gap can permit motion.
assert total>0,"all physical scenes jammed"
print("PASS variable-diameter swept geometry and unchanged material mass",total,flush=True)

# Explicit pressure-domain packing; retain earlier square reference as regression.
# The same material mass, volume, hydrostatic state and resolution are preserved.
# Test contracts: water 100 MPa gauge, air 2 atmospheres absolute.
# They are modelling choices, not claimed universal material limits.
from math import isqrt
wmax,amax=100101325,202650
for spacing in (27,24,20):
    n=c("ps_init",2000,3000,1000,1000,spacing)
    baseline=[arr(k,n) for k in range(7)]
    assert c("ps_init_packed",2000,3000,1000,1000,spacing,wmax,amax)==n
    current=[arr(k,n) for k in range(7)]
    assert all(current[k]==baseline[k] for k in (0,1,3,4,5,6))
    d=current[2]
    for i,(ref,material,p) in enumerate(zip(baseline[2],baseline[3],baseline[6])):
        num=2200000000+p-101325 if material==1 else p
        den=2200000000+wmax-101325 if material==1 else amax
        assert d[i]==2*isqrt((ref//2)**2*num//den)
        assert 0<d[i]<=ref
    old=pos(n); total=0
    for t in range(2):
        moved=c("pm_fixture",4000000,t%2,t)
        new=pos(n)
        assert moved==sum(x!=y for x,y in zip(old,new))
        certify(old,new,d,4000000,t%2)
        assert [arr(k,n) for k in range(2,7)]==current[2:]
        total+=moved; old=new
        print("PACKED_MOTION",spacing,n,t,"moved",moved,flush=True)
    assert total>=n//2,("insufficient mobility",spacing,total)
    print("PASS pressure-domain packing",spacing,n,total,flush=True)
# Failed pressure contract must not replace the active scene.
before=pos(n)
assert c("ps_init_packed",2000,3000,1000,1000,20,101325,amax)==-3
assert c("ps_n")==n and pos(n)==before
print("PASS explicit compression geometry and material invariance")

# Water's small compression must not become an artificial millimetre gap.
side=20000000
for pmax in (101325,101326,102325,201325,100101325):
    expected=isqrt(side*side*2200000000//(2200000000+pmax-101325))
    assert c("ps_pack_side",side,1,101325,pmax)==expected
assert 0<side-c("ps_pack_side",side,1,101325,201325)<1000
print("PASS nanometre exclusion precision under 1 bar gauge compression",flush=True)
