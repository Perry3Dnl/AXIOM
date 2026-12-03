"""Independent exact DDDB oracle and explicit sealed/flooded fixture initialization."""
from fractions import Fraction as Q
from itertools import product

G=Q(981,100)
DT=Q(1,100)
SCALE=80000000
R=Q(1,2)
VD=Q(1)
WATER_RHO=Q(1025)

def fixture(sealed=True):
    solids=[]
    for x,y,z in product(range(3),range(-2,1),range(3)):
        inner=(x,y,z)==(1,-1,1)
        solids.append({"p":(Q(x),Q(y),Q(z)),"m":Q(1200 if inner else 400),
                       "role":"inner" if inner else "shell"})
    waters=[(Q(2*x-1,2),Q(y),Q(2*z-1,2)) for x,y,z in product(range(5),range(-5,0),range(5))]
    if sealed:
        # Fixed probes need an explicitly dry initial cavity. Geometry, not role tags.
        kept=[p for p in waters if not (0<p[0]<2 and -2<p[1]<0 and 0<p[2]<2)]
        removed=len(waters)-len(kept)
        waters=kept+[(Q(-3-i),Q(-5),Q(-3)) for i in range(removed)]
        assert removed==4
    assert len(solids)==27 and len(waters)==125
    return solids,waters

def pair(a,b,r=R,k=Q(1)):
    delta=tuple(x-y for x,y in zip(a,b))
    squared=sum(x*x for x in delta)
    threshold=4*r*r
    w=max(Q(0),1-squared/threshold) if squared<threshold else Q(0)
    return w,tuple(k*w*x for x in delta)

def evaluate(sealed=True,velocity=(0,0,0)):
    solids,water=fixture(sealed)
    water_force=[[Q(0)]*3 for _ in water]
    results=[]
    for solid in solids:
        weight=Q(0);rep=[Q(0)]*3
        for j,p in enumerate(water):
            w,force=pair(solid["p"],p)
            weight+=w
            for axis,f in enumerate(force):
                rep[axis]+=f
                water_force[j][axis]-=f
        displaced=weight*WATER_RHO
        phi=min(Q(1),weight)
        mu=Q(181,10000000)+phi*(Q(109,100000)-Q(181,10000000))
        rho=Q(1225,1000)+phi*(WATER_RHO-Q(1225,1000))
        v=tuple(map(Q,velocity))
        drag=mu*R+rho*R*R*sum(x*x for x in v)
        force=[rep[a]-drag*v[a] for a in range(3)]
        force[1]+=(displaced-solid["m"])*G
        results.append({"weight":weight,"phi":phi,"displaced":displaced,"rep":tuple(rep),"force":tuple(force)})
    total_mass=sum(s["m"] for s in solids)
    total_force=tuple(sum(row["force"][a] for row in results) for a in range(3))
    v=tuple(Q(velocity[a])+total_force[a]/total_mass*DT for a in range(3))
    p=tuple(Q((1,-1,1)[a])+v[a]*DT for a in range(3))
    return {"solids":solids,"water":water,"results":results,"water_rep":water_force,
            "mass":total_mass,"water_mass":WATER_RHO*len(water),
            "force":total_force,"next":{"p":p,"v":v}}

def cells(p):
    # Python // is floor for negative rational positions.
    return tuple(int(x//(2*R)) for x in p)

def grid_candidates(solid,water):
    buckets={}
    for i,p in enumerate(water):buckets.setdefault(cells(p),[]).append(i)
    cell=cells(solid)
    return [j for off in product((-1,0,1),repeat=3)
            for j in buckets.get(tuple(x+y for x,y in zip(cell,off)),[])]

def checks():
    assert pair((Q(0),)*3,(Q(0),)*3)[0]==1
    assert pair((Q(0),)*3,(Q(1),Q(0),Q(0)))[0]==0
    assert pair((Q(0),)*3,(Q(1,2),Q(0),Q(0)))[0]==Q(3,4)
    assert cells((Q(-1,2),Q(-3,2),Q(0)))==(-1,-2,0)
    for sealed in (False,True):
        scene=evaluate(sealed)
        assert scene["mass"]==11600 and scene["water_mass"]==128125
        assert sum(s["role"]=="shell" for s in scene["solids"])==26
        for axis in range(3):
            assert sum(x["rep"][axis] for x in scene["results"])+sum(x[axis] for x in scene["water_rep"])==0
        for solid,expected in zip(scene["solids"],scene["results"]):
            indices=grid_candidates(solid["p"],scene["water"])
            assert len(indices)==len(set(indices))
            assert sum(pair(solid["p"],scene["water"][j])[0] for j in indices)==expected["weight"]
        inner=next(i for i,s in enumerate(scene["solids"]) if s["role"]=="inner")
        if sealed:
            assert scene["results"][inner]["weight"]==0 and scene["results"][inner]["displaced"]==0
            assert scene["force"][1]>0 and scene["next"]["v"][1]>0
        else:assert scene["results"][inner]["weight"]>0
    print("PASS exact DDDB oracle: mass, strict threshold, fractional weights, floor cells, force cancellation and sealed/flooded controls",flush=True)
