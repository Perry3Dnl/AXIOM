"""Hosted scalar/native DDDB checks and conservative dynamic-branch regression."""
from fractions import Fraction as Q
import json
import os
from pathlib import Path
import platform
import subprocess as S
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"core/native/arm64"))
import source_native as sn
import direct
from oracle import pair,checks

HERE=Path(__file__).resolve().parent
SOURCE=(HERE/"solver.axc").read_text()
OUT=HERE/"out"
def point(v):
    return "{"+",".join(k+":"+str(Q(x).numerator)+"/"+str(Q(x).denominator) for k,x in zip("xyz",v))+"}"
def exact(x):
    if isinstance(x,dict):return {k:exact(v) for k,v in x.items()}
    return Q(x)
def main():
    if os.environ.get("GITHUB_ACTIONS")!="true" or platform.machine().lower() not in ("aarch64","arm64"):
        raise SystemExit("Use ARM64 GitHub Actions")
    checks();OUT.mkdir(exist_ok=True)
    env=dict(os.environ,PATH=str(OUT/"empty"));(OUT/"empty").mkdir(exist_ok=True)
    cases=[((0,0,0),(0,0,0)),((0,0,0),(1,0,0)),((0,0,0),(Q(1,2),0,0)),
           ((Q(-1,2),0,Q(1,2)),(0,0,0)),((0,0,0),(Q(3,2),0,0))]
    for i,(a,b) in enumerate(cases):
        text=SOURCE+f"\nmain = >Out enc(Json,pair({point(a)},{point(b)},1/2,1025/1,1/1))\n"
        result=sn.Native(text).build()
        exe=OUT/f"pair-{i}.elf";exe.write_bytes(result.image);exe.chmod(0o755)
        p=S.run([str(exe.resolve())],capture_output=True,env=env,timeout=10)
        assert p.returncode==0,p.stderr
        w,rep=pair(tuple(map(Q,a)),tuple(map(Q,b)))
        assert exact(json.loads(p.stdout))=={"w":w,"displaced":w*1025,"rep":dict(zip("xyz",rep))}
    text="f(x:Q) = x < 0 ? true -> 9223372036854775807/1 | false -> 0/1\nmain = 0\n"
    n=sn.Native(text)
    v=sn.Value("q",Q(0),n.alloc(),(10,1))
    selected=n.call("f",[v])
    assert selected.limit==(direct.MAX_I,1),selected.limit
    try:n.arithmetic("+",selected,n.num(1))
    except direct.CompileError:pass
    else:raise AssertionError("overflow in alternate dynamic branch accepted")
    from native import floor_half
    n=sn.Native("main = 0")
    for value in (-5,-3,-1,0,1,3,5):
        n.c.mov(9,value);floor_half(n.c,9,n.label())
        slot=n.alloc();n.c.store(9,slot);n.c.mov(9,1);n.c.store(9,slot+8)
        n.serialize(sn.Value("q",Q(0),slot),"Dec");n.emit_write(n.literal("\n"))
    result=n.finish();exe=OUT/"floor.elf";exe.write_bytes(result.image);exe.chmod(0o755)
    p=S.run([str(exe.resolve())],capture_output=True,env=env,timeout=10)
    assert p.returncode==0,p.stderr
    assert list(map(int,p.stdout.splitlines()))==[v//2 for v in (-5,-3,-1,0,1,3,5)]
    print("PASS five native Q pair cases, strict/fractional contacts, negative floor cells, alternate-branch overflow rejection",flush=True)
if __name__=="__main__":main()
