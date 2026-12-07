"""Execute native AXIOM material/contact kernels; independent rational oracle."""
import sys, random
from fractions import Fraction
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"core/native/android"))
from test_direct import Machine,backend,UC_HOOK_CODE
backend.BUFFER_WORDS=0
src=Path(__file__).with_name("pressure2d.axc").read_text()+"\nui_init()=0\nui_frame()=0\nui_touch(x:I,y:I)=0\n"
m=Machine(src)
m.uc.hook_del(m.code_hook)
m.uc.hook_add(UC_HOOK_CODE,m.step,begin=0x4000000,end=0x4000000)
m.uc.hook_add(UC_HOOK_CODE,m.step,begin=0x5000000,end=0x5000fff)
def call(name,*a):
    v=m.call("axiom:"+name,*a)
    assert not m.fault,(name,a,m.logs)
    return v if v<2**63 else v-2**64
def oracle(x,y,X,Y,d):
    vx,vy=X-x,Y-y
    vv=vx*vx+vy*vy
    t=max(Fraction(0),min(Fraction(1),Fraction(-(x*vx+y*vy),vv))) if vv else 0
    return int((x+t*vx)**2+(y+t*vy)**2>=d*d)
rng=random.Random(9217)
cases=[(-200,0,200,0,128),(-200,128,200,128,128),(-200,127,200,127,128),
       (128,0,128,0,128),(127,0,127,0,128),(8192,8192,-8192,-8192,8192)]
cases += [(*[rng.randint(-8192,8192) for _ in range(4)],rng.randint(1,8192)) for _ in range(4000)]
for x,y,X,Y,d in cases:
    assert call("pc_sweep",x,y,X,Y,d)==oracle(x,y,X,Y,d),(x,y,X,Y,d)
    sq=x*x+y*y-d*d
    assert call("pc_contact",x,y,d)==(sq>0)-(sq<0)
print("PASS",len(cases),"exact continuous contact and tunnelling comparisons")
for a,a0 in [(1,134217728),(134217728,1),(1000000,1000000)]+[(rng.randint(1,134217728),rng.randint(1,134217728)) for _ in range(1000)]:
    assert call("pc_water_pressure",a,a0)==max(0,int(Fraction(2200000000*(a0-a),a0)))
    assert call("pc_air_pressure",a,a0)==int(Fraction(101325*(a0-a),a))
print("PASS independent pressure equations")
assert call("pc_contact",8193,0,1)==-2
assert call("pc_sweep",0,0,8193,0,1)==-1
assert call("pc_water_pressure",0,1)==-1
assert call("pc_air_pressure",0,1)==-200000
assert [call("pc_fluid",i) for i in range(3)]==[1,1,0]
# Same geometry, different pressure, no change to solid shape.
# Locally isotropic area proxy: distance squared. Diameter=4096, rest=4100.
d=4096
x=4100
a0=x*x
last=0
for target in range(4100,4080,-1):
    x=call("pc_axis_approach",x,target,d)
    assert x>=d
    p=call("pc_water_pressure",x*x,a0)
    gas=call("pc_air_pressure",x*x,a0)
    assert p>=last and p>=gas>=0
    last=p
    print("COMPRESSION",x,p,gas,flush=True)
assert x==d
print("ALL PASS pressure2d")
