"""Time the original single-point update on native ARM64; no C/QEMU runtime."""
from fractions import Fraction as Q
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess as S
import sys
import time

import direct
import source_native as sn
from test_single_point import oracle,exact,SOLVER

HERE=Path(__file__).resolve().parent
OUT=HERE/"out"
COUNT=100000
REPEATS=5

def emit_clock(n,slot):
    c=n.c
    c.mov(0,1)                        # CLOCK_MONOTONIC
    c.stack_address(1,slot)
    c.mov(8,113)                      # Linux AArch64 clock_gettime
    c.emit(0xD4000001)
    c.branch("native-failure","nonzero",0)

def elapsed(n,begin,end):
    c=n.c
    slot=n.alloc()
    c.load(9,end);c.load(10,begin)
    c.emit(0xCB000000|(10<<16)|(9<<5)|9)
    c.mov(11,1000000000)
    c.emit(0x9B007C00|(11<<16)|(9<<5)|9)
    c.load(12,end+8);c.load(13,begin+8)
    c.emit(0xCB000000|(13<<16)|(12<<5)|12)
    c.emit(0x8B000000|(12<<16)|(9<<5)|9)
    c.store(9,slot);c.mov(9,1);c.store(9,slot+8)
    return sn.Value("q",Q(0),slot)     # unknown clock value; numeric serializer reads its runtime slot

def program(y,mode,empty=False):
    n=sn.Native(SOLVER.read_text()+"\nmain = 0\n")
    begin,start,end=n.alloc(),n.alloc(),n.alloc()
    emit_clock(n,begin)
    material=n.call("make_static",[n.num(1),n.num(800),n.num(Q(1,10)),n.num(1)])
    point=sn.Value("r",{"s":material,"state":sn.Value("r",{
        "p":sn.Value("r",{"x":n.num(0),"y":n.num(y),"z":n.num(0)}),
        "v":sn.Value("r",{"x":n.num(1),"y":n.num(-1),"z":n.num(1)})})})
    variant=n.num(mode)
    n.c.mov(19,COUNT)
    emit_clock(n,start)
    loop=n.label()+"repeat"
    n.c.mark(loop)
    # This is emitted once, then executed COUNT times by a native counted loop.
    # Inputs reset to the same point each iteration; no rational growth across iterations.
    result=point if empty else n.call("advance",[point,variant])
    n.c.immediate(19,19,1,True)
    n.c.branch(loop,"nonzero",19)
    emit_clock(n,end)
    duration=elapsed(n,start,end)
    init=elapsed(n,begin,start)
    payload=sn.Value("r",{"elapsed_ns":duration,"init_ns":init,"iterations":n.num(COUNT),
                          "state":result.value["state"]})
    n.serialize(payload)
    return n.finish()

def main():
    if os.environ.get("GITHUB_ACTIONS")!="true" or platform.machine().lower() not in ("aarch64","arm64"):
        raise SystemExit("Use the native ARM64 GitHub runner")
    OUT.mkdir(exist_ok=True)
    env=dict(os.environ,PATH=str(OUT/"empty"))
    (OUT/"empty").mkdir(exist_ok=True)
    metadata={"architecture":platform.machine(),"runner":platform.platform(),
        "cpu":next((line.split(":",1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                    if line.startswith(("model name","CPU part"))),"unknown"),
        "count":COUNT,"repeats":REPEATS,"warmups":1,"candidate":os.environ.get("GITHUB_SHA"),
        "method":"Direct ARM64, clock_gettime syscalls around a native counted loop; unchanged advance() inlined once. Material/initial state outside loop; final JSON after timer. One identical initial point reset per iteration. No C/QEMU, no interpreter.",
        "scope":"Cache-hot, independent one-step updates with int64 exact fractions. Not a changing-state simulation, distinct-point scaling, 144 FPS or phone result.",
        "sample_note":"P95 nearest rank over five samples is the maximum, not a robust tail estimate."}
    rows=[]
    deadline=time.monotonic()+120
    cases=[("counter-only",-2,2,True)]+[(label,y,m,False) for label,y in (("water",-2),("boundary",0),("air",2)) for m in range(3)]
    for label,y,mode,empty in cases:
        exe=OUT/f"timing-{label}-{mode}.elf"
        compiled=program(y,mode,empty)
        exe.write_bytes(compiled.image);exe.chmod(0o755)
        expected=oracle(y,1,(1,-1,1))
        if empty:expected={"p":{"x":Q(0),"y":Q(y),"z":Q(0)},"v":{"x":Q(1),"y":Q(-1),"z":Q(1)}}
        samples=[]
        for repeat in range(REPEATS+1):
            if time.monotonic()+5>deadline:raise RuntimeError("native timing budget exhausted")
            before=time.perf_counter_ns()
            p=S.run([str(exe.resolve())],capture_output=True,env=env,timeout=5)
            after=time.perf_counter_ns()
            assert p.returncode==0,(p.returncode,p.stderr)
            assert not p.stderr
            data=json.loads(p.stdout)
            assert exact(data["state"])==expected,(label,mode,data["state"],expected)
            assert data["iterations"]==COUNT and data["elapsed_ns"]>0
            assert data["elapsed_ns"]<after-before
            if repeat:samples.append({"elapsed_ns":data["elapsed_ns"],"init_ns":data["init_ns"],
                                      "process_wall_ns":after-before})
        times=[s["elapsed_ns"]/COUNT for s in samples]
        median=statistics.median(times)
        row={"case":label,"variant":"ABC"[mode] if not empty else "counter","iterations":COUNT,
             "median_ns_per_update":median,"max_ns_per_update":max(times),
             "updates_per_second":1e9/median,"samples":samples,
             "elf_sha256":hashlib.sha256(compiled.image).hexdigest(),
             "code_bytes":len(compiled.code),"frame_bytes":compiled.frame_size}
        rows.append(row)
        print(json.dumps(row),flush=True)
        (OUT/"native-speed.json").write_text(json.dumps({"metadata":metadata,"cases":rows},indent=2))
    print("NATIVE SPEED METADATA "+json.dumps(metadata),flush=True)
    summary=["# Native ARM64 single-point timing","",metadata["scope"],"",
        "| Case | Variant | Median microseconds/update | Updates/s |",
        "|:---|:---:|---:|---:|"]
    for row in rows:
        summary.append(f'| {row["case"]} | {row["variant"]} | {row["median_ns_per_update"]/1000:.3f} | {row["updates_per_second"]:.0f} |')
    summary+=["","Material/state initialization and final JSON excluded. Five timed samples after one warm-up; raw counter-loop overhead is included, not subtracted. One initial point is reused each iteration, so this is not multi-point or evolving-state simulation throughput."]
    text="\n".join(summary)+"\n"
    (OUT/"native-speed.md").write_text(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:f.write(text)
    print("PASS native-only timing samples; each final state matched independent exact force oracle",flush=True)

if __name__=="__main__":main()
