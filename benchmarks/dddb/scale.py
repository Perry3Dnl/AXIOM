"""Measure fixed-probe DDDB force capacity at 5 ms, including index construction.
Separate from rendering and time integration. Exact independent local oracle.
"""
from scale_emit import *
from collections import defaultdict
from math import ceil

def scene(count):
    # A growing submerged rectangular lattice, not copies of precomputed forces.
    # Each solid has nearby water; water density is fixed at five probes per solid.
    side=16
    while (side-4)**2<count:side*=2
    width=side-4
    solids=[];waters=[]
    for i in range(count):
        x=i%width-side//2+2;z=i//width-side//2+2
        solids.append({"p":(Q(x),Q(-2),Q(z)),"m":Q(400),"role":"shell"})
        for y in range(-4,1):
            waters.append((Q(x)+Q(1,2),Q(y),Q(z)+Q(1,2)))
    return solids,waters,side

def expected(solids,water,velocity):
    from oracle import pair,G
    buckets=defaultdict(list)
    for j,p in enumerate(water):buckets[tuple(int(x//1) for x in p)].append(j)
    wr=[[0,0,0] for _ in water];rows=[];visits=0
    for s in solids:
        cell=tuple(int(x//1) for x in s["p"]);u=0;rep=[0,0,0]
        for off in product((-1,0,1),repeat=3):
            for j in buckets.get(tuple(x+y for x,y in zip(cell,off)),()):
                visits+=1
                w,f=pair(s["p"],water[j]);u+=int(w*4)
                for k,v in enumerate(f):
                    q=int(v*8);rep[k]+=q;wr[j][k]-=q
        phi=min(Q(1),Q(u,4))
        mu=Q(181,10000000)+phi*(Q(109,100000)-Q(181,10000000))
        rho=Q(1225,1000)+phi*(1025-Q(1225,1000))
        drag=mu/2+rho/4*sum(v*v for v in velocity)
        force=[Q(rep[k],8)-drag*velocity[k] for k in range(3)]
        force[1]+=(Q(u*1025,4)-s["m"])*G
        rows.append((u,*rep,*(int(v*SCALE) for v in force)))
    assert all(sum(r[k+1] for r in rows)+sum(r[k] for r in wr)==0 for k in range(3))
    return visits,rows,wr

def main():
    if os.environ.get("GITHUB_ACTIONS")!="true" or platform.machine().lower() not in ("aarch64","arm64"):
        raise SystemExit("Use hosted ARM64")
    OUT.mkdir(exist_ok=True);(OUT/"empty").mkdir(exist_ok=True)
    env=dict(os.environ,PATH=str(OUT/"empty"))
    best=0;velocity=(1,0,0)
    for count in (27,100,250,500,1000,2000,4000,8000,16000):
        solids,water,side=scene(count)
        visits,rows,wr=expected(solids,water,velocity)
        compiled=scaled_program(solids,water,side,velocity)
        exe=OUT/"scale.elf";exe.write_bytes(compiled.image);exe.chmod(0o755)
        times=[]
        for i in range(6):
            p=S.run([str(exe.resolve())],capture_output=True,env=env,timeout=10)
            assert p.returncode==0,(count,p.returncode,p.stderr)
            assert len(p.stdout)==192+count*SOLID_ROW+len(water)*24
            magic,ns,nw,actual,force,init,sm,wm,fx,fy,fz,scale=struct.unpack_from("<8Q3qQ",p.stdout)
            assert (magic,ns,nw,actual,sm,wm,scale)==(MAGIC,count,len(water),visits,count*400,len(water)*1025,SCALE)
            assert (fx,fy,fz)==tuple(sum(r[k] for r in rows) for k in (4,5,6))
            assert list(struct.iter_unpack("<7q",p.stdout[192:192+count*SOLID_ROW]))==rows
            assert list(struct.iter_unpack("<3q",p.stdout[192+count*SOLID_ROW:]))==list(map(tuple,wr))
            if i:times.append((init,force))
        ms=statistics.median(a+b for a,b in times)/1e6
        if ms<=5:best=max(best,count+len(water))
        print(json.dumps({"solids":count,"water":len(water),"total":count+len(water),"candidate_pairs":visits,"median_total_ms":ms,"median_init_ms":statistics.median(a for a,b in times)/1e6,"median_force_ms":statistics.median(b for a,b in times)/1e6,"force_updates_per_second":1000/ms,"meets_200hz":ms<=5,"samples_ns":times}),flush=True)
        if ms>5:break
    print(json.dumps({"largest_tested_total_at_200hz":best,"scope":"fixed probe force only, allocation/index included, cached solid query keys excluded"}),flush=True)
if __name__=="__main__":main()
