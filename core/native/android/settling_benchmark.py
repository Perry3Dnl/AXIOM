"""Opt-in full-pool benchmark: execute the compiled AXIOM physics, never a Python solver.

python3 core/native/android/settling_benchmark.py --ticks 3600 --idle-ticks 1000
Requires unicorn and pillow (same as test_direct.py). No APK, no automatic CI.
Host timings are emulator timings, not phone performance.
"""
import argparse
import json
import math
import struct
import time
from test_direct import Machine, ROOT, BASE, backend, UC_HOOK_CODE

def snapshot(m, a, w, b):
    # Read actual native arrays directly, without invoking 4*N emulator calls.
    buf = BASE + m.c.labels["buffer"]
    n = a + w + b + m.get(16)*256
    arrays = [struct.unpack("<"+"q"*n, m.uc.mem_read(buf+8*off,8*n))
              for off in (0,13312,26624,39936,101376)]
    return arrays

def metrics(state, a, w):
    x,y,u,v,age = state
    ids=range(a,a+w)
    water_sleep=sum(age[i]==12 for i in ids)
    air_sleep=sum(age[i]==12 for i in range(a))
    # Occupied area proxy: median column surface to floor, excluding empty
    # columns. Not a calibrated liquid volume (solid displacement and holes).
    cols=[[] for _ in range(100)]
    for i in ids:
        cols[min(99,max(0,(x[i]-64)*100//8048))].append(y[i])
    top=[sorted(c)[max(0,len(c)//20-1)] for c in cols if c]
    surface=sorted(top)
    surface_span=(surface[int(.95*(len(surface)-1))]-surface[int(.05*(len(surface)-1))])/16 if surface else None
    depth=(805*16-surface[len(surface)//2])/16 if surface else 0
    # Equal-area horizontal bands entirely below median surface. Ratio is
    # a diagnostic proxy, not a local kernel density or exact volume metric.
    mid=805*16-int(depth*16)
    band=max(1,int(depth*16)//4)
    upper=sum(mid+band<=y[i]<mid+2*band for i in ids)
    lower=sum(805*16-band<y[i]<=805*16 for i in ids)
    return dict(water_sleep=water_sleep,air_sleep=air_sleep,
                water_sleep_fraction=water_sleep/w,
                water_rms_speed=math.sqrt(sum(u[i]**2+v[i]**2 for i in ids)/w)/16,
                water_max_speed=max(math.hypot(u[i],v[i]) for i in ids)/16,
                surface_p90_span_px=surface_span,median_depth_px=depth,
                occupied_columns=len(top),area_proxy_px2=depth*503,
                bottom_to_upper_count_ratio=lower/upper if upper else None)

def run(args):
    backend.set_frame(512,896)
    backend.TOUCH_EVENTS=True
    backend.BUFFER_WORDS=147456
    src=(ROOT/"core/physics/dddb/dynamic.axc").read_text()+"\n"+(ROOT/"ui/apps/buoyancy/particles.axc").read_text()
    m=Machine(src)
    # Machine's code hook normally invokes Python for every instruction.
    # Restrict it to the actual return sentinel and imported platform stubs.
    # The physics itself still runs as emitted ARM64 instructions.
    # test_direct retains the hook handle for this opt-in benchmark.
    m.uc.hook_del(m.code_hook)
    m.uc.hook_add(UC_HOOK_CODE,m.step,begin=0x4000000,end=0x4000000)
    m.uc.hook_add(UC_HOOK_CODE,m.step,begin=0x5000000,end=0x5000fff)
    a,w,b=2400,9600,640
    m.call("axiom:init_scene",a,w,b,limit=args.budget)
    assert not m.fault
    initial=snapshot(m,a,w,b)
    def step():
        start=time.perf_counter()
        m.call("axiom:physics",limit=args.budget)
        if m.fault:
            raise RuntimeError("native fault at physics tick "+str(m.get(27)))
        return (time.perf_counter()-start)*1000
    def report(stage,tick,state,elapsed):
        result=dict(stage=stage,tick=tick,emulated_ms=elapsed,**metrics(state,a,w))
        print(json.dumps(result),flush=True)
        return result
    report("initial",0,initial,None)
    awake=[]
    stable_tick=None
    for tick in range(1,args.ticks+1):
        ms=step()
        if tick<=10: awake.append(ms)
        if tick%args.sample==0 or tick==args.ticks:
            state=snapshot(m,a,w,b)
            result=report("settling",tick,state,ms)
            if result["water_sleep_fraction"]>=.95:
                stable_tick=tick
                break
    settled=snapshot(m,a,w,b)
    sleeping=[i for i in range(a,a+w) if settled[4][i]==12]
    moved=set()
    idle=[]
    # Verify position invariance every tick, not only endpoints.
    for tick in range(args.idle_ticks):
        idle.append(step())
        st=snapshot(m,a,w,b)
        moved.update(i for i in sleeping if st[0][i]!=settled[0][i] or st[1][i]!=settled[1][i])
    final=snapshot(m,a,w,b)
    mean=lambda seq: sum(seq)/len(seq) if seq else None
    cost_ratio=mean(idle)/mean(awake) if idle and awake else None
    summary=dict(settled_tick=stable_tick,water_sleep_fraction=metrics(final,a,w)["water_sleep_fraction"],
                 sleeping_particles_moved=len(moved),idle_cost_ratio=cost_ratio,
                 B1_pass=stable_tick is not None and not moved and args.idle_ticks>=1000,
                 B5_pass=cost_ratio is not None and cost_ratio<=.10 and stable_tick is not None,
                 B2_status="diagnostic proxies only; calibrated area/density test pending",
                 B3_status="wake smoke only; full-update reference pending",
                 B4_status="separate controlled material fixtures pending")
    # Wake test: insert an actual log, allow it to fall; record per-material
    # active count and positions. No direct modifications to fluid arrays.
    m.call("axiom:spawn_log",limit=args.budget)
    assert not m.fault
    for tick in range(1,args.wake_ticks+1):
        ms=step()
        if tick%args.sample==0 or tick==args.wake_ticks:
            report("log_wake",tick,snapshot(m,a,w,b),ms)
    summary["post_log_water_sleep_fraction"]=metrics(snapshot(m,a,w,b),a,w)["water_sleep_fraction"]
    print(json.dumps(summary),flush=True)
    return 0 if summary["B1_pass"] and summary["B5_pass"] else 1

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--ticks",type=int,default=3600)
    p.add_argument("--idle-ticks",type=int,default=1000)
    p.add_argument("--wake-ticks",type=int,default=600)
    p.add_argument("--sample",type=int,default=30)
    p.add_argument("--budget",type=int,default=500000000)
    args=p.parse_args()
    if min(args.ticks,args.idle_ticks,args.wake_ticks,args.sample,args.budget)<=0:
        p.error("all arguments must be positive")
    raise SystemExit(run(args))
