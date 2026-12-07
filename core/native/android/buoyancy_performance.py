"""Compare old/new emitted ARM64 instructions, full active pool. Emulator timings only."""
import os, sys, time, subprocess, statistics, hashlib, json
from pathlib import Path
from test_direct import Machine, ROOT, BASE, backend, UC_HOOK_CODE
from unicorn.arm64_const import UC_ARM64_REG_PC

OLD = sys.argv[1]
def previous(path):
    return subprocess.check_output(["git","show",OLD+":"+path],cwd=ROOT,text=True)
physics="core/physics/dddb/dynamic.axc"
ui="ui/apps/buoyancy/particles.axc"
backend.set_frame(512,896)
backend.TOUCH_EVENTS=True
backend.BUFFER_WORDS=147456
def machine(source, optimized):
    backend.OPTIMIZE=optimized
    m=Machine(source)
    m.uc.mem_write(BASE+m.c.labels["buffer"],bytes(8*backend.BUFFER_WORDS))
    m.uc.hook_del(m.code_hook)
    m.uc.hook_add(UC_HOOK_CODE,m.step,begin=0x4000000,end=0x4000000)
    m.uc.hook_add(UC_HOOK_CODE,m.step,begin=0x5000000,end=0x5000fff)
    return m
def snapshot(m):
    # Exclude addresses and platform bookkeeping. Include all simulation scratch,
    # state, sleep, positions, forces and framebuffer for semantic identity.
    return (tuple(m.get(i) for i in range(32)),
            bytes(m.uc.mem_read(BASE+m.c.labels["buffer"],8*backend.BUFFER_WORDS)),
            m.frame())
def call(m,name,*args):
    t=time.perf_counter_ns()
    m.call("axiom:"+name,*args,limit=500000000)
    assert not m.fault,(name,m.logs)
    return (time.perf_counter_ns()-t)/1e6
# Current compiler on both versions isolates algorithmic effects. Prior generic
# compiler source is separately regression-tested through the existing test suite.
a=machine(previous(physics)+"\n"+previous(ui),True)
b=machine((ROOT/physics).read_text()+"\n"+(ROOT/ui).read_text(),True)
for m in (a,b): call(m,"ui_init")
assert a.call("axiom:total_n")==b.call("axiom:total_n")==12640
assert snapshot(a)==snapshot(b)
results=[]
for name,args in [("physics",()),("physics",()),("physics",()),
                  ("ui_touch",(256,220,0)),("ui_touch",(280,330,2)),
                  ("physics",()),("ui_touch",(280,330,1)),("physics",()),
                  ("spawn_log",()),("physics",()),("ui_frame",())]:
    t0=call(a,name,*args); t1=call(b,name,*args)
    assert snapshot(a)==snapshot(b),("state divergence",name,args)
    results.append(dict(stage=name,baseline_emulated_ms=t0,candidate_emulated_ms=t1,active=b.call("axiom:active_count"),particles=b.call("axiom:total_n")))
    print(json.dumps(results[-1]),flush=True)
active=[r for r in results if r["stage"]=="physics"]
old=sum(r["baseline_emulated_ms"] for r in active)
new=sum(r["candidate_emulated_ms"] for r in active)
print(json.dumps(dict(physics_speedup=old/new,parity="PASS",phone_fps="UNMEASURED")),flush=True)
assert new<old,"candidate did not improve active physics on this comparison"
