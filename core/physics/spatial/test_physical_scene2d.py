"""Independent physical scene oracle at three resolutions; native ARM64."""
import sys,struct
from fractions import Fraction
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"core/native/android"))
from test_direct import Machine,backend,BASE,UC_HOOK_CODE
backend.BUFFER_WORDS=114704
here=Path(__file__).parent
m=Machine((here/"pressure2d.axc").read_text()+"\n"+(here/"physical_scene2d.axc").read_text()+"\nui_init()=0\nui_frame()=0\nui_touch(x:I,y:I)=0\n")
addr=BASE+m.c.labels["buffer"]
m.uc.mem_write(addr,bytes(114704*8))
m.uc.hook_del(m.code_hook)
m.uc.hook_add(UC_HOOK_CODE,m.step,begin=0x4000000,end=0x4000000)
m.uc.hook_add(UC_HOOK_CODE,m.step,begin=0x5000000,end=0x5000fff)
def c(n,*a):
    v=m.call("axiom:"+n,*a,limit=500000000)
    assert not m.fault,(n,a,m.logs)
    return v if v<2**63 else v-2**64
def arr(k,n):
    return struct.unpack("<"+"q"*n,m.uc.mem_read(addr+16384*k*8,n*8))
masses=[]
for s in (27,24,20):
    w,h,water,depth=2000,3000,1000,1000
    n=c("ps_init",w,h,water,depth,s)
    nx=(w+s-1)//s
    nw=(water+s-1)//s
    na=(h-water+s-1)//s
    assert n==nx*(nw+na) and n>=8000
    assert c("ps_water_n")==nx*nw
    x,y,d,mat,vol,mass,p=[arr(k,n) for k in range(7)]
    assert sum(vol[:nx*nw])==w*water*depth
    assert sum(vol[nx*nw:])==w*(h-water)*depth
    for i in range(n):
        wet=i<nx*nw
        j=i if wet else i-nx*nw
        rows=nw if wet else na
        height=water if wet else h-water
        off=0 if wet else water
        col,row=j%nx,j//nx
        l,r=col*w//nx,(col+1)*w//nx
        bot,top=row*height//rows,(row+1)*height//rows
        assert (x[i],y[i],d[i],mat[i],vol[i])==((l+r)*1000000,(bot+top+2*off)*1000000,2000000*min(r-l,top-bot),int(wet),(r-l)*(top-bot)*depth)
        z=Fraction(y[i]-2000000*water,2000000000)
        expected=101325+int(-Fraction(998 if wet else 1204,1 if wet else 1000)*Fraction(980665,100000)*z)
        assert p[i]==expected
        expected_mass=998000*vol[i]+int(Fraction(998000*vol[i]*(expected-101325),2200000000)) if wet else 1204*expected*vol[i]//101325
        assert mass[i]==expected_mass
        # Containment proves disjoint disk interiors across all distinct cells.
        assert d[i]<=2000000*(r-l) and d[i]<=2000000*(top-bot)
    # Full-scene independent EOS reconstruction and sub-mm^3 compression.
    # Each call uses conserved mass; nL volume allows Pa-scale response.
    for i in range(n):
        pv=vol[i]*1000
        for cv in (pv,pv-1,pv-100):
            if cv<=0: continue
            if mat[i]==1:
                ref=998000*cv
                oracle=101325+int(Fraction(2200000000*(mass[i]*1000-ref),ref))
            else:
                oracle=101325*mass[i]*1000//(1204*cv)
            if not 1<=oracle<=100101325: oracle=-1
            assert c("ps_pressure_from_mass",mat[i],mass[i],cv,100101325)==oracle
    totals=(sum(mass[:nx*nw]),sum(mass[nx*nw:]))
    masses.append(totals)
    print("PHYSICAL_SCENE",s,"mm",n,"particles","water",nx*nw,"air",nx*na,"mass_ng",totals,flush=True)
for a,b in zip(masses,masses[1:]):
    for x,y in zip(a,b):
        assert abs(x-y)*10000<=x*10 # <=0.1% resolution invariance
assert c("ps_init",2000,3000,1000,1000,10)==-1
assert c("ps_init",2000,3000,4000,1000,24)==-2
for dp,area,dt,mass in [(100,500,100,1000000),(-100,500,100,1000000),(101325,576,10,998000*13824)]:
    j=c("ps_impulse",dp,area,dt)
    assert j==dp*area*dt
    assert Fraction(c("ps_dv_num",j),c("ps_dv_den",mass))==Fraction(dp*area*dt*1000000,mass)
print("PASS physical volume, derived populations, hydrostatics, mass, dynamic EOS and SI impulse",flush=True)
