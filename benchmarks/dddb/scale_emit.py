"""Scaling emitter for the same DDDB exact force kernel; fixed query geometry."""
from native import *
from itertools import product
def scaled_program(solids,water,side,velocity=(0,0,0)):
    variant='C'
    NS,NW=len(solids),len(water)
    cells=side**3
    assert side>=16 and side&(side-1)==0
    assert NS>0 and NW>0
    # Nonoverlapping layout bounds and proven local occupancy.
    from collections import Counter
    occupancy=Counter(tuple(int(x//1) for x in pos) for pos in water)
    assert max(occupancy.values())<=1
    heads_offset=(NS*SOLID_ROW+NW*24+7)&~7
    next_offset=heads_offset+cells*8
    allocation=next_offset+NW*8
    mass=sum(int(s['m']) for s in solids)
    assert mass<=1000000000 and NS*27*256*80000000<direct.MAX_I
    # All local candidates are within two physical units on each axis.
    assert all(-side//2+1<=int(x//1)<side//2-1 for s in solids for x in s['p'])
    assert all(-side//2<=int(x//1)<side//2 for pos in water for x in pos)
    sdata=b"".join(struct.pack("<4q",*(int(2*x) for x in s["p"]),int(s["m"])) for s in solids)
    wdata=b"".join(struct.pack("<4q",*(int(2*x) for x in p),1025) for p in water)
    # Cached static 27-cell query keys; the native program builds the bucket contents.
    neighbors=[]
    for s in solids:
        cell=tuple(int(x//1) for x in s["p"])
        for off in product((-1,0,1),repeat=3):
            x,y,z=tuple(a+b for a,b in zip(cell,off))
            assert all(-side//2<=v<side//2 for v in (x,y,z))
            neighbors.append((x+side//2)+side*(y+side//2)+side*side*(z+side//2))
    neighbor_data=struct.pack("<"+"q"*len(neighbors),*neighbors)
    n=sn.Native(SOURCE);c=n.c
    begin,start,end=n.alloc(),n.alloc(),n.alloc()
    total=[n.alloc() for _ in range(4)] # force x/y/z and mass, integer scaled
    water_base=n.alloc();water_rep=n.alloc();heads=n.alloc();nexts=n.alloc()
    c.address(21,sdata);c.address(9,wdata);c.store(9,water_base)
    c.address(20,neighbor_data)
    emit_clock(n,begin)
    c.mov(0,0);c.mov(1,allocation);c.mov(2,3);c.mov(3,0x22);c.mov(4,-1);c.mov(5,0)
    c.mov(8,222);c.emit(0xD4000001)
    c.emit(0xF100001F);c.branch("native-failure","cond",11)
    movreg(c,23,0)
    for slot,offset in ((water_rep,NS*SOLID_ROW),(heads,heads_offset),(nexts,next_offset)):
        c.mov(9,offset);add(c,9,0,9);c.store(9,slot)
    for slot in total:c.mov(9,0);c.store(9,slot)
    if variant=="C":
        c.load(22,heads);c.mov(19,cells);c.mov(9,-1)
        p=n.label()+"clear";c.mark(p)
        store(c,9,22);c.immediate(22,22,8);c.immediate(19,19,1,True);c.branch(p,"nonzero",19)
        c.load(22,water_base);c.mov(19,0)
        p=n.label()+"index";c.mark(p)
        # Native floor(coord/2) for half-grid coordinate integers.
        cell_slots=[]
        for axis in range(3):
            load(c,9,22,axis*8);floor_half(c,9,n.label())
            c.mov(10,side//2);add(c,9,9,10);slot=n.alloc();c.store(9,slot);cell_slots.append(slot)
        c.load(9,cell_slots[0]);c.load(10,cell_slots[1]);c.mov(11,side);mul(c,10,10,11);add(c,9,9,10)
        c.load(10,cell_slots[2]);c.mov(11,side*side);mul(c,10,10,11);add(c,9,9,10)
        c.mov(10,cells-1);c.emit(0xEB00001F|(10<<16)|(9<<5));c.branch("native-failure","cond",8)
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
        bound=27*4 if i==0 else 27*256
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
    c.load(9,total[3]);c.mov(10,mass);c.emit(0xEB00001F|(10<<16)|(9<<5))
    c.branch("native-failure","cond",1)
    header=n.alloc(192)
    fixed=((0,MAGIC),(8,NS),(16,NW),(56,NW*1025),(88,SCALE))
    for offset,value in fixed:c.mov(9,value);c.store(9,header+offset)
    c.store(16,header+24);c.load(9,duration.slot);c.store(9,header+32)
    c.load(9,init.slot);c.store(9,header+40)
    for offset,slot in ((48,total[3]),(64,total[0]),(72,total[1]),(80,total[2])):
        c.load(9,slot);c.store(9,header+offset)
    for offset in range(96,192,8):c.mov(9,0);c.store(9,header+offset)
    text=n.alloc();c.stack_address(9,header);c.store(9,text);c.mov(9,192);c.store(9,text+8)
    n.emit_write(sn.Value("t",None,text))
    # Output region starts before the current (advanced) solid row pointer.
    c.mov(9,NS*SOLID_ROW);sub(c,9,23,9)
    text=n.alloc();c.store(9,text);c.mov(9,NS*SOLID_ROW+NW*24);c.store(9,text+8)
    n.emit_write(sn.Value("t",None,text))
    return n.finish()
