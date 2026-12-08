"""Native hard-disk step acceptance and rational impulse checks."""
import sys, random
from fractions import Fraction
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"core/native/android"))
from test_direct import Machine,backend,BASE,UC_HOOK_CODE
backend.BUFFER_WORDS=2048
here=Path(__file__).parent
m=Machine((here/"pressure2d.axc").read_text()+"\n"+(here/"harddisk2d.axc").read_text()+"\nui_init()=0\nui_frame()=0\nui_touch(x:I,y:I)=0\n")
m.uc.mem_write(BASE+m.c.labels["buffer"],bytes(16384))
m.uc.hook_del(m.code_hook)
m.uc.hook_add(UC_HOOK_CODE,m.step,begin=0x4000000,end=0x4000000)
m.uc.hook_add(UC_HOOK_CODE,m.step,begin=0x5000000,end=0x5000fff)
def c(n,*a):
    v=m.call("axiom:"+n,*a,limit=500000000)
    assert not m.fault,(n,a,m.logs)
    return v if v<2**63 else v-2**64
def oracle(ps,vs,d):
    for (x,y),(u,v) in zip(ps,vs):
        if not (d<=2*(x+u)<=16384-d and d<=2*(y+v)<=16384-d): return False
    for i,(x,y) in enumerate(ps):
        for j in range(i+1,len(ps)):
            a,b=x-ps[j][0],y-ps[j][1]
            u,v=vs[i][0]-vs[j][0],vs[i][1]-vs[j][1]
            q=u*u+v*v
            t=max(Fraction(0),min(Fraction(1),Fraction(-(a*u+b*v),q))) if q else 0
            if (a+t*u)**2+(b+t*v)**2<d*d:return False
    return True
def case(ps,vs,d):
    assert c("hd_reset",len(ps),d)==1
    for i,((x,y),(u,v)) in enumerate(zip(ps,vs)):
        assert c("hd_put",i,x,y,i%3,1+i)==1
        assert c("hd_propose",i,u,v)==1
    ok=oracle(ps,vs,d)
    assert c("hd_step")==int(ok)
    actual=[(c("hd_x",i),c("hd_y",i)) for i in range(len(ps))]
    expected=[(x+u,y+v) for (x,y),(u,v) in zip(ps,vs)] if ok else ps
    assert actual==expected
    return ok
assert not case([(1000,1000),(1300,1000)],[(300,0),(-300,0)],128)
assert case([(1000,1000),(1300,1128)],[(300,0),(-300,0)],128)
assert not case([(1000,1000),(1300,1127)],[(300,0),(-300,0)],128)
assert not case([(100,100)], [(-100,0)],128)
rng=random.Random(301)
ps=[(1000+i%8*256,1000+i//8*256) for i in range(64)]
accepted=0
for k in range(40):
    scale=20 if k%2==0 else 300
    accepted+=case(ps,[(rng.randint(-scale,scale),rng.randint(-scale,scale)) for _ in ps],128)
assert 0<accepted<40
print("PASS 44 multi-particle step cases; accepted",accepted,"of 40 randomized")
for _ in range(1000):
    u,v=[rng.randint(-8192,8192) for _ in range(2)]
    a,b=[rng.randint(1,1000000) for _ in range(2)]
    J=Fraction(c("hd_impulse_num",u,v,a,b),c("hd_impulse_den",a,b))
    U,V=u-J/a,v+J/b
    assert a*U+b*V==a*u+b*v
    assert a*U*U+b*V*V==a*u*u+b*v*v
print("PASS 1000 reciprocal elastic impulse cases, exact momentum and energy")
