"""Independent oracle; execute emitted ARM64 instructions, never an AXIOM interpreter."""
import sys, random, struct, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"core/native/android"))
from test_direct import Machine, BASE, backend, UC_HOOK_CODE
backend.BUFFER_WORDS=147456
source=Path(__file__).with_name("spatial.axc").read_text()+"\nui_init() = 0\nui_frame() = 0\nui_touch(x:I,y:I) = 0\n"
m=Machine(source)
m.uc.mem_write(BASE+m.c.labels["buffer"],bytes(8*backend.BUFFER_WORDS))
m.uc.hook_del(m.code_hook)
m.uc.hook_add(UC_HOOK_CODE,m.step,begin=0x4000000,end=0x4000000)
m.uc.hook_add(UC_HOOK_CODE,m.step,begin=0x5000000,end=0x5000fff)
def call(name,*args):
    v=m.call("axiom:"+name,*args,limit=500000000)
    assert not m.fault,(name,args,m.logs)
    return v if v<2**63 else v-2**64
def oracle(ps,i):
    winners={}
    count=0
    for j,p in enumerate(ps):
        if i==j: continue
        d=tuple(a-b for a,b in zip(p,ps[i]))
        d2=sum(a*a for a in d)
        if d2>=128**2: continue
        count+=1
        k=sum(((a>0)-(a<0)+1)*3**n for n,a in enumerate(d))
        winners[k]=min(winners.get(k,(d2,j)),(d2,j))
    return count,[winners.get(k,(0,-1))[1] for k in range(27)]
rng=random.Random(9217)
scenes=[
 [(0,0,0),(127,0,0),(128,0,0),(0,0,0),(0,127,0),(4095,4095,4095)],
 [(127,127,127),(128,128,128),(129,126,125),(126,129,130),(128,128,128)],
 [(rng.randrange(512),rng.randrange(512),rng.randrange(512)) for _ in range(320)],
 [(rng.randrange(4096),rng.randrange(4096),rng.randrange(4096)) for _ in range(8192)]
]
for ps in scenes:
    for i,p in enumerate(ps): assert call("sp_put",i,*p)==1
    assert call("sp_build",len(ps))==1
    ids=range(len(ps)) if len(ps)<1000 else [0,1,8191]+rng.sample(range(len(ps)),64)
    t=time.perf_counter()
    for i in ids:
        count,winners=oracle(ps,i)
        assert call("sp_query",i,0)==count,(i,"count")
        assert call("sp_query",i,1)==count,(i,"directional count")
        assert [call("sp_winner",k) for k in range(27)]==winners,(i,"directional winners")
    print("PASS scene",len(ps),"queries",len(ids),"oracle+emulation seconds",time.perf_counter()-t,flush=True)
# Rebuild after movement, tie breaking, and residual conservation across signs.
for v in range(-257,258):
    q=call("sp_move",v); r=call("sp_residual",v)
    assert 32*q+r==v and abs(r)<32
    assert q==(abs(v)//32)*(1 if v>=0 else -1)
for a,b,s in [(0,0,0),(5,6,11),(5,6,10),(-1,0,10),(10,0,9)]:
    assert call("sp_cache_valid",a,b,s)==int(min(a,b,s)>=0 and a+b<=s)
assert call("sp_put",8192,0,0,0)==0
assert call("sp_put",0,-1,0,0)==0
assert call("sp_build",8193)==0
print("ALL PASS: exact counts, directional minima, deterministic ties, residuals, cache predicate",flush=True)
