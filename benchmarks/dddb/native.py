"""DDDB Tier-1 native fixed-probe force evaluation; ARM64 only, no C runtime."""
from fractions import Fraction as Q
import hashlib
from itertools import product
import json
import os
from pathlib import Path
import platform
import statistics
import struct
import subprocess as S
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"core/native/arm64"))
import source_native as sn
import direct
from oracle import fixture,evaluate,checks,SCALE

HERE=Path(__file__).resolve().parent
OUT=HERE/"out"
MAGIC=0x314244444D584141
NS,NW=27,125
SOLID_ROW=56
SOURCE=(HERE/"solver.axc").read_text()+"\nmain = 0\n"

def load(c,dest,base,offset=0):
    c.emit(0xF9400000|((offset//8)<<10)|(base<<5)|dest)
def store(c,source,base,offset=0):
    c.emit(0xF9000000|((offset//8)<<10)|(base<<5)|source)
def add(c,dest,a,b):
    c.emit(0x8B000000|(b<<16)|(a<<5)|dest)
def emit_clock(n,slot):
    c=n.c;c.mov(0,1);c.stack_address(1,slot);c.mov(8,113);c.emit(0xD4000001)
    c.branch("native-failure","nonzero",0)
def elapsed(n,begin,end):
    c=n.c;slot=n.alloc()
    c.load(9,end);c.load(10,begin);c.emit(0xCB000000|(10<<16)|(9<<5)|9)
    c.mov(11,1000000000);c.emit(0x9B007C00|(11<<16)|(9<<5)|9)
    c.load(12,end+8);c.load(13,begin+8);c.emit(0xCB000000|(13<<16)|(12<<5)|12)
    c.emit(0x8B000000|(12<<16)|(9<<5)|9);c.store(9,slot)
    c.mov(9,1);c.store(9,slot+8)
    return sn.Value("q",Q(0),slot)

def movreg(c,d,s):c.emit(0xAA0003E0|(s<<16)|d)
def mul(c,d,a,b):c.emit(0x9B007C00|(b<<16)|(a<<5)|d)
def sub(c,d,a,b):c.emit(0xCB000000|(b<<16)|(a<<5)|d)

def floor_half(c,reg,prefix):
    c.mov(10,2)
    c.emit(0x9AC00C00|(10<<16)|(reg<<5)|11)
    c.emit(0x9B008000|(10<<16)|(reg<<10)|(11<<5)|12)
    c.emit(0xF100001F|(12<<5));c.branch(prefix+"done","cond",10)
    c.immediate(11,11,1,True)
    c.mark(prefix+"done");movreg(c,reg,11)

def pointer(n,base,offset):
    n.c.mov(9,offset);add(n.c,9,base,9)
    slot=n.alloc();n.c.store(9,slot)
    return slot

def program(variant,sealed,velocity):
    solids,water=fixture(sealed)
    sdata=b"".join(struct.pack("<4q",*(int(2*x) for x in s["p"]),int(s["m"])) for s in solids)
    wdata=b"".join(struct.pack("<4q",*(int(2*x) for x in p),1025) for p in water)
    # Cached static 27-cell query keys; the native program builds the bucket contents.
    neighbors=[]
    for s in solids:
        cell=tuple(int(x//1) for x in s["p"])
        for off in product((-1,0,1),repeat=3):
            x,y,z=tuple(a+b for a,b in zip(cell,off))
            assert all(-8<=v<8 for v in (x,y,z))
            neighbors.append((x+8)+16*(y+8)+256*(z+8))
    neighbor_data=struct.pack("<"+"q"*len(neighbors),*neighbors)
    n=sn.Native(SOURCE);c=n.c
    begin,start,end=n.alloc(),n.alloc(),n.alloc()
    total=[n.alloc() for _ in range(4)] # force x/y/z and mass, integer scaled
    water_base=n.alloc();water_rep=n.alloc();heads=n.alloc();nexts=n.alloc()
    c.address(21,sdata);c.address(9,wdata);c.store(9,water_base)
    c.address(20,neighbor_data)
    emit_clock(n,begin)
    c.mov(0,0);c.mov(1,65536);c.mov(2,3);c.mov(3,0x22);c.mov(4,-1);c.mov(5,0)
    c.mov(8,222);c.emit(0xD4000001)
    c.emit(0xF100001F);c.branch("native-failure","cond",11)
    movreg(c,23,0)
    for slot,offset in ((water_rep,NS*SOLID_ROW),(heads,8192),(nexts,8192+4096*8)):
        c.mov(9,offset);add(c,9,0,9);c.store(9,slot)
    for slot in total:c.mov(9,0);c.store(9,slot)
    if variant=="C":
        c.load(22,heads);c.mov(19,4096);c.mov(9,-1)
        p=n.label()+"clear";c.mark(p)
        store(c,9,22);c.immediate(22,22,8);c.immediate(19,19,1,True);c.branch(p,"nonzero",19)
        c.load(22,water_base);c.mov(19,0)
        p=n.label()+"index";c.mark(p)
        # Native floor(coord/2) for half-grid coordinate integers.
        cell_slots=[]
        for axis in range(3):
            load(c,9,22,axis*8);floor_half(c,9,n.label())
            c.immediate(9,9,8);slot=n.alloc();c.store(9,slot);cell_slots.append(slot)
        c.load(9,cell_slots[0]);c.load(10,cell_slots[1]);c.mov(11,16);mul(c,10,10,11);add(c,9,9,10)
        c.load(10,cell_slots[2]);c.mov(11,256);mul(c,10,10,11);add(c,9,9,10)
        c.mov(10,4095);c.emit(0xEB00001F|(10<<16)|(9<<5));c.branch("native-failure","cond",8)
        c.mov(10,8);mul(c,9,9,10);c.load(10,heads);add(c,10,10,9)
        load(c,11,10)
        c.mov(9,8);mul(c,9,19,9);c.load(12,nexts);add(c,12,12,9)
        store(c,11,12);store(c,19,10)
        c.immediate(22,22,32);c.immediate(19,19,1)
        c.mov(9,NW);c.emit(0xEB00001F|(9<<16)|(19<<5));c.branch(p,"cond",11)
    # Validate constant packet masses, without using role tags.
    c.load(22,water_base);c.mov(19,NW);p=n.label()+"wm";c.mark(p)
    load(c,9,22,24);c.mov(10,1025);c.emit(0xEB00001F|(10<<16)|(9<<5))
    c.branch("native-failure","cond",1)
    c.immediate(22,22,32);c.immediate(19,19,1,True);c.branch(p,"nonzero",19)
    vv=sn.Value("r",dict(zip("xyz",[n.num(v) for v in velocity])))
    c.mov(30,NS);c.mov(16,0)
    emit_clock(n,start)
    solid_loop=n.label()+"solid";pair_loop=n.label()+"pair";finish_solid=n.label()+"solid-finish"
    next_bucket=n.label()+"next-bucket";bucket_loop=n.label()+"bucket"
    c.mark(solid_loop)
    for reg in (26,27,28,29):c.mov(reg,0)
    if variant=="C":
        c.mov(17,27);c.mark(bucket_loop)
        load(c,9,20);c.immediate(20,20,8)
        c.mov(10,8);mul(c,9,9,10);c.load(10,heads);add(c,10,10,9)
        load(c,19,10)
        c.mark(pair_loop);c.mov(9,-1);c.emit(0xEB00001F|(9<<16)|(19<<5))
        c.branch(next_bucket,"cond",0)
    else:
        c.mov(19,0);c.mark(pair_loop)
        c.mov(9,NW);c.emit(0xEB00001F|(9<<16)|(19<<5))
        c.branch(finish_solid,"cond",0)
    c.mov(9,32);mul(c,9,19,9);c.load(22,water_base);add(c,22,22,9)
    c.mov(9,24);mul(c,9,19,9);c.load(24,water_rep);add(c,24,24,9)
    delta={}
    for axis,name in enumerate("xyz"):
        load(c,9,21,axis*8);load(c,10,22,axis*8);sub(c,9,9,10)
        c.mov(10,64);c.emit(0xEB00001F|(10<<16)|(9<<5));c.branch("native-failure","cond",12)
        c.mov(10,-64);c.emit(0xEB00001F|(10<<16)|(9<<5));c.branch("native-failure","cond",11)
        slot=n.alloc();c.store(9,slot);c.mov(9,1);c.store(9,slot+8)
        delta[name]=sn.Value("q",Q(0),slot,(64,1))
    pair=n.call("pair_grid_a" if variant=="A" else "pair_grid_b",[sn.Value("r",delta)])
    for i,name in enumerate(("units","rx","ry","rz")):
        v=pair.value[name];c.load(9,v.slot+8);c.mov(10,1)
        c.emit(0xEB00001F|(10<<16)|(9<<5));c.branch("native-failure","cond",1)
        c.load(9,v.slot)
        if i==0:
            c.mov(10,4);c.emit(0xEB00001F|(10<<16)|(9<<5));c.branch("native-failure","cond",8)
        else:
            c.mov(10,256);c.emit(0xEB00001F|(10<<16)|(9<<5));c.branch("native-failure","cond",12)
            c.mov(10,-256);c.emit(0xEB00001F|(10<<16)|(9<<5));c.branch("native-failure","cond",11)
        add(c,26+i,26+i,9)
        if i:
            load(c,10,24,(i-1)*8);sub(c,10,10,9);store(c,10,24,(i-1)*8)
    c.immediate(16,16,1)
    if variant=="C":
        c.mov(9,8);mul(c,9,19,9);c.load(10,nexts);add(c,10,10,9);load(c,19,10);c.branch(pair_loop)
        c.mark(next_bucket);c.immediate(17,17,1,True);c.branch(bucket_loop,"nonzero",17)
    else:c.immediate(19,19,1);c.branch(pair_loop)
    c.mark(finish_solid)
    dynamic=[]
    for i,reg in enumerate((26,27,28,29)):
        slot=n.alloc();c.store(reg,slot);c.mov(9,1);c.store(9,slot+8)
        bound=NW*4 if i==0 else NW*256
        dynamic.append(sn.Value("q",Q(0),slot,(bound,1)))
    load(c,9,21,24);slot=n.alloc();c.store(9,slot)
    c.mov(10,1200);c.emit(0xEB00001F|(10<<16)|(9<<5));c.branch("native-failure","cond",8)
    c.branch("native-failure","zero",9)
    c.load(10,total[3]);add(c,10,10,9);c.store(10,total[3])
    c.mov(9,1);c.store(9,slot+8)
    mm=sn.Value("q",Q(400),slot,(1200,1))
    force=n.call("force_scaled",[dynamic[0],sn.Value("r",dict(zip("xyz",dynamic[1:]))),mm,vv])
    for i,reg in enumerate((26,27,28,29)):store(c,reg,23,i*8)
    for i,axis in enumerate("xyz"):
        v=force.value[axis];c.load(9,v.slot+8);c.mov(10,1)
        c.emit(0xEB00001F|(10<<16)|(9<<5));c.branch("native-failure","cond",1)
        c.load(9,v.slot);store(c,9,23,32+i*8)
        c.load(10,total[i]);add(c,10,10,9);c.store(10,total[i])
    c.immediate(21,21,32);c.immediate(23,23,SOLID_ROW)
    c.immediate(30,30,1,True);c.branch(solid_loop,"nonzero",30)
    emit_clock(n,end)
    duration=elapsed(n,start,end);init=elapsed(n,begin,start)
    c.load(9,total[3]);c.mov(10,11600);c.emit(0xEB00001F|(10<<16)|(9<<5))
    c.branch("native-failure","cond",1)
    total_force={}
    for i,axis in enumerate("xyz"):
        slot=n.alloc();c.load(9,total[i]);c.store(9,slot);c.mov(9,1);c.store(9,slot+8)
        total_force[axis]=sn.Value("q",Q(0),slot,(4000000000000000,1))
    body=n.call("rigid_step",[sn.Value("r",total_force),n.num(11600),
                               sn.Value("r",dict(zip("xyz",[n.num(1),n.num(-1),n.num(1)]))),vv])
    header=n.alloc(192)
    fixed=((0,MAGIC),(8,NS),(16,NW),(56,NW*1025),(88,SCALE))
    for offset,value in fixed:c.mov(9,value);c.store(9,header+offset)
    c.store(16,header+24);c.load(9,duration.slot);c.store(9,header+32)
    c.load(9,init.slot);c.store(9,header+40)
    for offset,slot in ((48,total[3]),(64,total[0]),(72,total[1]),(80,total[2])):
        c.load(9,slot);c.store(9,header+offset)
    fields=[body.value[vec].value[axis] for vec in ("p","v") for axis in "xyz"]
    for i,v in enumerate(fields):
        c.load(9,v.slot);c.store(9,header+96+i*16)
        c.load(9,v.slot+8);c.store(9,header+104+i*16)
    text=n.alloc();c.stack_address(9,header);c.store(9,text);c.mov(9,192);c.store(9,text+8)
    n.emit_write(sn.Value("t",None,text))
    # Output region starts before the current (advanced) solid row pointer.
    c.mov(9,NS*SOLID_ROW);sub(c,9,23,9)
    text=n.alloc();c.store(9,text);c.mov(9,NS*SOLID_ROW+NW*24);c.store(9,text+8)
    n.emit_write(sn.Value("t",None,text))
    return n.finish()

def verify(data,variant,sealed,velocity):
    ref=evaluate(sealed,velocity)
    assert len(data)==192+NS*SOLID_ROW+NW*24,len(data)
    magic,s,w,visits,ns,init,sm,wm,fx,fy,fz,scale=struct.unpack_from("<8Q3qQ",data)
    assert (magic,s,w,sm,wm,scale)==(MAGIC,NS,NW,11600,128125,SCALE)
    assert ns>0
    assert (fx,fy,fz)==tuple(int(v*SCALE) for v in ref["force"])
    body=struct.unpack_from("<qQqQqQqQqQqQ",data,96)
    expected=tuple(item for vec in ("p","v") for value in ref["next"][vec]
                   for item in (value.numerator,value.denominator))
    assert body==expected,(body,expected)
    pairs=[]
    for i,(units,rx,ry,rz,a,b,c) in enumerate(struct.iter_unpack("<7q",data[192:192+NS*SOLID_ROW])):
        row=ref["results"][i]
        expected=(int(row["weight"]*4),*(int(v*8) for v in row["rep"]),
                  *(int(v*SCALE) for v in row["force"]))
        assert (units,rx,ry,rz,a,b,c)==expected,(i,(units,rx,ry,rz,a,b,c),expected)
        pairs.append((rx,ry,rz))
    water_rows=list(struct.iter_unpack("<3q",data[192+NS*SOLID_ROW:]))
    assert water_rows==[tuple(int(v*8) for v in row) for row in ref["water_rep"]]
    for axis in range(3):assert sum(p[axis] for p in pairs)+sum(p[axis] for p in water_rows)==0
    if variant!="C":assert visits==NS*NW
    else:assert 0<visits<NS*NW
    inner=next(i for i,s in enumerate(ref["solids"]) if s["role"]=="inner")
    if sealed:assert ref["results"][inner]["weight"]==0 and ref["results"][inner]["displaced"]==0
    else:assert ref["results"][inner]["weight"]>0
    return ns,init,visits,hashlib.sha256(data[96:]).hexdigest(),ref

def main():
    if os.environ.get("GITHUB_ACTIONS")!="true" or platform.machine().lower() not in ("aarch64","arm64"):
        raise SystemExit("Use native ARM64 GitHub Actions")
    checks();OUT.mkdir(exist_ok=True)
    env=dict(os.environ,PATH=str(OUT/"empty"));(OUT/"empty").mkdir(exist_ok=True)
    rows=[]
    for sealed in (True,False):
        for velocity in ((0,0,0),(1,0,0)):
            common=None
            for variant in "ABC":
                compiled=program(variant,sealed,velocity)
                name=f"{'sealed' if sealed else 'flooded'}-{velocity[0]}-{variant}"
                exe=OUT/(name+".elf");exe.write_bytes(compiled.image);exe.chmod(0o755)
                samples=[]
                for repeat in range(6):
                    p=S.run([str(exe.resolve())],capture_output=True,env=env,timeout=10)
                    assert p.returncode==0,(name,p.returncode,p.stderr)
                    ns,init,visits,digest,ref=verify(p.stdout,variant,sealed,velocity)
                    if common is None:common=digest
                    else:assert digest==common,("variant mismatch",name)
                    if repeat:samples.append({"force_ns":ns,"init_ns":init})
                inner=next(i for i,s in enumerate(ref["solids"]) if s["role"]=="inner")
                row={"case":name,"variant":variant,"sealed":sealed,"velocity":velocity,
                     "solid_count":NS,"water_count":NW,"candidate_pairs":visits,
                     "median_force_ms":statistics.median(s["force_ns"] for s in samples)/1e6,
                     "inner_weight":str(ref["results"][inner]["weight"]),
                     "inner_displaced_mass":str(ref["results"][inner]["displaced"]),
                     "total_solid_mass":11600,"total_displaced_mass":str(sum(r["displaced"] for r in ref["results"])),
                     "force":list(map(str,ref["force"])),"samples":samples,
                     "state_sha256":common,"code_bytes":len(compiled.code),"frame_bytes":compiled.frame_size}
                rows.append(row);print(json.dumps(row),flush=True)
                (OUT/"results.json").write_text(json.dumps({"cases":rows},indent=2))
    print("PASS native DDDB Tier-1 A/B/C, exact oracle, rigid payload mass, flooded contact control and symmetric pair cancellation",flush=True)
    print("PENDING native AXIOM !Budget recovery, moving water/impermeability, rotation and higher tiers",flush=True)
if __name__=="__main__":main()
