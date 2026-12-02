"""Distinct-point ARM64 batch scaling: raw mmap buffers, original exact update."""
from fractions import Fraction as Q
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import struct
import subprocess as S
import time

import direct
import source_native as sn
from native_speed import emit_clock,elapsed
from test_single_point import oracle,SOLVER

HERE=Path(__file__).resolve().parent
OUT=HERE/"out"
ROW=96
MAGIC=0x315450504D584141
REPEATS=5

def load(c,dest,base,offset=0):
    c.emit(0xF9400000|((offset//8)<<10)|(base<<5)|dest)
def store(c,source,base,offset=0):
    c.emit(0xF9000000|((offset//8)<<10)|(base<<5)|source)
def add(c,dest,a,b):
    c.emit(0x8B000000|(b<<16)|(a<<5)|dest)

def program(count,passes):
    n=sn.Native(SOLVER.read_text()+"\nmain = 0\n")
    c=n.c
    begin,start,end=n.alloc(),n.alloc(),n.alloc()
    emit_clock(n,begin)
    # Anonymous input + output mapping. No libc allocator/runtime.
    c.mov(0,0);c.mov(1,count*ROW*2);c.mov(2,3);c.mov(3,0x22)
    c.mov(4,-1);c.mov(5,0);c.mov(8,222);c.emit(0xD4000001)
    c.emit(0xF100001F);c.branch("native-failure","cond",11)
    c.emit(0xAA0003E0|(0<<16)|21) # mapping base
    c.mov(9,count*ROW);add(c,25,21,9) # output base
    c.emit(0xAA0003E0|(21<<16)|20)
    c.mov(19,count);c.mov(22,0)
    fill=n.label()+"fill";c.mark(fill)
    store(c,22,20,0) # x=i
    c.mov(9,1)
    for off in (8,24,40,56,72,88):store(c,9,20,off)
    c.mov(9,3)
    c.emit(0x9AC00800|(9<<16)|(22<<5)|10)
    c.emit(0x9B008000|(9<<16)|(22<<10)|(10<<5)|11)
    c.mov(9,2);c.emit(0x9B007C00|(9<<16)|(11<<5)|11)
    c.immediate(11,11,2,True) # y=2*(i%3)-2
    store(c,11,20,16)
    c.mov(9,0);store(c,9,20,32)
    c.mov(9,1);store(c,9,20,48);store(c,9,20,80)
    c.mov(9,-1);store(c,9,20,64)
    c.immediate(20,20,ROW);c.immediate(22,22,1)
    c.immediate(19,19,1,True);c.branch(fill,"nonzero",19)

    material=n.call("make_static",[n.num(1),n.num(800),n.num(Q(1,10)),n.num(1)])
    mode=n.num(2)
    c.mov(24,passes)
    emit_clock(n,start)
    batch=n.label()+"batch"
    point=n.label()+"point"
    done=n.label()+"point-done"
    cases=[n.label()+"depth"+str(i) for i in range(3)]
    c.mark(batch)
    c.emit(0xAA0003E0|(21<<16)|20)
    c.emit(0xAA0003E0|(25<<16)|23)
    c.mov(19,count)
    c.mark(point)
    load(c,9,20,16)
    c.mov(10,-2);c.emit(0xEB00001F|(10<<16)|(9<<5))
    c.branch(cases[0],"cond",0)
    c.branch(cases[1],"zero",9)
    c.mov(10,2);c.emit(0xEB00001F|(10<<16)|(9<<5))
    c.branch(cases[2],"cond",0)
    c.branch("native-failure")
    for label,y in zip(cases,(-2,0,2)):
        c.mark(label)
        values=[]
        expected=(0,y,0,1,-1,1)
        for i,value in enumerate(expected):
            slot=n.alloc()
            load(c,9,20,i*16);c.store(9,slot)
            if i==0:
                c.mov(10,count-1)
                c.emit(0xEB00001F|(10<<16)|(9<<5))
                c.branch("native-failure","cond",8) # unsigned x > count-1
            else:
                c.mov(10,value);c.emit(0xEB00001F|(10<<16)|(9<<5))
                c.branch("native-failure","cond",1)
            load(c,9,20,i*16+8);c.store(9,slot+8)
            c.mov(10,1);c.emit(0xEB00001F|(10<<16)|(9<<5))
            c.branch("native-failure","cond",1)
            values.append(sn.Value("q",Q(value),slot,(count-1,1) if i==0 else None))
        state=sn.Value("r",{"p":sn.Value("r",dict(zip("xyz",values[:3]))),
                            "v":sn.Value("r",dict(zip("xyz",values[3:])))})
        result=n.call("advance",[sn.Value("r",{"s":material,"state":state}),mode]).value["state"]
        fields=[result.value[vec].value[axis] for vec in ("p","v") for axis in "xyz"]
        for i,v in enumerate(fields):
            c.load(9,v.slot);store(c,9,23,i*16)
            c.load(9,v.slot+8);store(c,9,23,i*16+8)
        c.branch(done)
    c.mark(done)
    c.immediate(20,20,ROW);c.immediate(23,23,ROW)
    c.immediate(19,19,1,True);c.branch(point,"nonzero",19)
    c.immediate(24,24,1,True);c.branch(batch,"nonzero",24)
    emit_clock(n,end)
    duration=elapsed(n,start,end);init=elapsed(n,begin,start)
    header=n.alloc(48)
    for offset,value in ((0,MAGIC),(8,count),(16,passes),(40,ROW)):
        c.mov(9,value);c.store(9,header+offset)
    c.load(9,duration.slot);c.store(9,header+24)
    c.load(9,init.slot);c.store(9,header+32)
    text=n.alloc();c.stack_address(9,header);c.store(9,text)
    c.mov(9,48);c.store(9,text+8)
    n.emit_write(sn.Value("t",None,text))
    text=n.alloc();c.store(25,text);c.mov(9,count*ROW);c.store(9,text+8)
    n.emit_write(sn.Value("t",None,text))
    return n.finish()

def verify(data,count,passes):
    assert len(data)==48+count*ROW,(len(data),count)
    magic,size,repeats,ns,init,row=struct.unpack_from("<6Q",data)
    assert (magic,size,repeats,row)==(MAGIC,count,passes,ROW)
    assert ns>0
    refs=[]
    for y in (-2,0,2):
        state=oracle(y,1,(1,-1,1))
        refs.append(tuple(component for vector in ("p","v") for axis in "xyz"
                          for component in (state[vector][axis].numerator,state[vector][axis].denominator)))
    body=memoryview(data)[48:]
    for i,actual in enumerate(struct.iter_unpack("<qQqQqQqQqQqQ",body)):
        ref=refs[i%3]
        expected=(ref[0]+i*ref[1],)+ref[1:]
        assert actual==expected,(i,actual,expected)
    return ns,init,hashlib.sha256(body).hexdigest()

def check_bounds():
    n=sn.Native("main = 0")
    dynamic=sn.Value("q",Q(0),n.alloc(),(direct.MAX_I,1))
    try:n.arithmetic("+",dynamic,n.num(1))
    except direct.CompileError:pass
    else:raise AssertionError("unsafe dynamic numerator range accepted")
    n=sn.Native("main = 0")
    dynamic=sn.Value("q",Q(0),n.alloc(),(100000,1))
    v=n.arithmetic("+",dynamic,n.num(Q(1,3)))
    assert v.limit==(300001,3),v.limit
    # A dynamic value proven integral (denominator bound 1) compares as one signed CMP of exact int64
    # numerators: supported since the shared integer specialization (executed in test_native_collections).
    r=n.compare("<",dynamic,n.num(1))
    assert r.kind=="b" and r.limit==(1,1),(r.kind,r.limit)
    # A dynamic value that may be a fraction has no native comparison yet: rejected, never truncated.
    try:n.compare("<",v,n.num(1))
    except direct.CompileError:pass
    else:raise AssertionError("unsupported dynamic rational comparison accepted")
    n=sn.Native("main = 0");n.integer_specialization=False
    dynamic=sn.Value("q",Q(0),n.alloc(),(100000,1))
    try:n.compare("<",dynamic,n.num(1))
    except direct.CompileError:pass
    else:raise AssertionError("dynamic comparison accepted without integer specialization")
    print("PASS conservative dynamic numerator/denominator bound and reject checks",flush=True)

def main():
    if os.environ.get("GITHUB_ACTIONS")!="true" or platform.machine().lower() not in ("aarch64","arm64"):
        raise SystemExit("Use native ARM64 GitHub Actions")
    check_bounds()
    OUT.mkdir(exist_ok=True)
    (OUT/"empty").mkdir(exist_ok=True)
    env=dict(os.environ,PATH=str(OUT/"empty"))
    rows=[]
    metadata={"architecture":platform.machine(),"runner":platform.platform(),"commit":os.environ.get("GITHUB_SHA"),
              "repeats":REPEATS,"warmups":1,"row_bytes":ROW,
              "method":"Distinct x=i, y=-2/0/+2, v=(1,-1,1), U=1. Original exact variant C. Native mmap double buffers, input loads/output stores and fixture guards in timed loop. Raw clock syscalls; setup and binary stdout outside timer.",
              "scope":"Independent one-step batches. Input reused between passes; no state feedback or growing fractions. Scalar int64 bounds proved for x range; other inputs guarded to tested fixtures. Not general native scene/run support."}
    deadline=time.monotonic()+120
    for count in (10,100,1000,10000,100000):
        passes=max(1,100000//count)
        compiled=program(count,passes)
        exe=OUT/f"batch-{count}.elf";exe.write_bytes(compiled.image);exe.chmod(0o755)
        samples=[];digest=None
        for repeat in range(REPEATS+1):
            if time.monotonic()+10>deadline:raise RuntimeError("batch measurement wall budget exhausted")
            p=S.run([str(exe.resolve())],capture_output=True,env=env,timeout=10)
            assert p.returncode==0,(count,p.returncode,p.stderr)
            assert not p.stderr
            ns,init,h=verify(p.stdout,count,passes)
            if digest is None:digest=h
            else:assert h==digest
            if repeat:samples.append({"elapsed_ns":ns,"init_ns":init})
        per_update=[s["elapsed_ns"]/(count*passes) for s in samples]
        median=statistics.median(per_update)
        row={"points":count,"passes":passes,"median_ns_per_update":median,
             "median_ms_per_batch":median*count/1e6,"updates_per_second":1e9/median,
             "input_output_mib":count*ROW*2/(1024**2),"samples":samples,
             "state_sha256":digest,"code_bytes":len(compiled.code),"frame_bytes":compiled.frame_size}
        rows.append(row);print(json.dumps(row),flush=True)
        (OUT/"native-scale.json").write_text(json.dumps({"metadata":metadata,"cases":rows},indent=2))
    print("BATCH METADATA "+json.dumps(metadata),flush=True)
    report=["# Native ARM64 distinct-point batch timing","",
            "| Points | Median ms/batch | Updates/s | Input+output MiB |",
            "|---:|---:|---:|---:|"]
    for row in rows:
        report.append(f'| {row["points"]} | {row["median_ms_per_batch"]:.3f} | {row["updates_per_second"]:.0f} | {row["input_output_mib"]:.2f} |')
    report+=["","Five measured samples after warm-up. Input loads, output stores, guards and loop costs included. One-step batches; state is not fed back between passes. Every output point checked against an independent exact force oracle."]
    text="\n".join(report)+"\n"
    (OUT/"native-scale.md").write_text(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:f.write(text)
    print("PASS every distinct output point matched independent exact force oracle in every sample",flush=True)
    print("PASS native ARM64 mmap buffers and original AXIOM update; no C/QEMU runtime",flush=True)

if __name__=="__main__":main()
