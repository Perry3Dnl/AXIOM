"""Differential verification of exact bytecode loop fusion (same host and program).
Usage: python3 compiler/tests/test_loop_fusion.py path/to/axiom-host
All execution occurs on the CI runner. The off switch is a control, not a second solver.
"""
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
HOST = Path(sys.argv[1]).resolve()

def checked(cmd):
    p = subprocess.run([str(x) for x in cmd], capture_output=True, text=True, timeout=30)
    if p.returncode:
        raise AssertionError(p.stderr + p.stdout)
    return p

def run(bc, lib, disabled, native):
    env = dict(os.environ)
    env.pop("AXIOM_VM_NO_FUSION", None)
    env.pop("AXIOM_NATIVE_STATS", None)
    if disabled:
        env["AXIOM_VM_NO_FUSION"] = "1"
    if native:
        env["AXIOM_NATIVE_STATS"] = "1"
    cmd = [HOST] + (["--native", lib] if native else []) + [bc]
    p = subprocess.run([str(x) for x in cmd], capture_output=True, text=True, timeout=30, env=env)
    stats, err = None, []
    for line in p.stderr.splitlines(keepends=True):
        if line.startswith('{"native"'):
            stats = json.loads(line)["native"]
        else:
            err.append(line)
    return (p.returncode, p.stdout, "".join(err)), stats

def verify(tmp, name, source, expected=None, exercise=False):
    src, bc, lib = (tmp / (name+ext) for ext in (".axc",".axiom",".so"))
    src.write_text(source+"\n", encoding="utf-8")
    checked([sys.executable, ROOT/"compiler/axc.py", src, "-o", bc])
    checked([sys.executable, ROOT/"compiler/axnative.py", bc, "-o", lib])
    base,_=run(bc,lib,True,False)
    opt,_=run(bc,lib,False,False)
    nb,ns=run(bc,lib,True,True)
    no,os_=run(bc,lib,False,True)
    assert base==opt==nb==no, (name,base,opt,nb,no)
    assert base[0]==0, (name,base)
    if expected is not None:
        assert json.loads(base[1])==expected,(name,base,expected)
    if exercise:
        assert ns is not None and os_ is not None and ns["entries"]>os_["entries"]*10,(name,ns,os_)
    print(json.dumps({"test":name,"status":"pass","native_off":ns,"native_on":os_}),flush=True)

def main():
    with tempfile.TemporaryDirectory() as d:
        tmp=Path(d)
        verify(tmp,"activation",'''
main =
  a = sum(0..10000);
  b = sum(scatter([1 | i<-0..10000], [1], (t,x) -> 0..10000 by 2, (v,x) -> 0));
  >Out enc(Json,[a,b])
''',[50005000,5000],True)
        verify(tmp,"shared-and-snapshot",'''
main =
  t = [0,1,2,1];
  a = scatter(t,[1,2],(s,x) -> s,(v,x) -> 3);
  b = scatter(t,[1],(s,x) -> [2,0,2,1],(v,x) -> 9);
  >Out enc(Json,[t,a,b])
''',[[0,1,2,1],[3,3,3,3],[9,9,9,1]])
        verify(tmp,"out-of-bounds-prefix",'''
main =
  t = [1,2,3,4];
  a = scatter(t,[1],(s,x) -> [0,1,2,9],(v,x) -> 0) ? !Oob -> [99] | v -> v;
  b = scatter(t,[1],(s,x) -> [0,1,2,0-1],(v,x) -> 0) ? !Oob -> [98] | v -> v;
  >Out enc(Json,[t,a,b])
''',[[1,2,3,4],[99],[98]])
        verify(tmp,"exact-overflow",'''
main =
  a = sum([0,1,9223372036854775807,0-9223372036854775807,8]);
  b = sum([0,0-1,0-9223372036854775807-1,9223372036854775807,0-9]);
  c = sum([0,1,123456789012345678901234567890,0-123456789012345678901234567890,2]);
  d = scatter([1,2,123456789012345678901234567890,4],[1],(t,x) -> [0,1,2,3],(v,x) -> 0-5);
  >Out enc(Json,[a,b,c,sum(d)])
''',[9,-11,3,-20])
        verify(tmp,"empty-and-nonconstant",'''
main =
  a = scatter([1,2,3],[1,2],(t,x) -> [] : Seq[N],(v,x) -> 0);
  b = scatter([1,2,3],[2,3],(t,x) -> [0,1,0],(v,x) -> v+x);
  c = fold(0,[1,2,3,4],(v,x) -> v*10+x);
  >Out enc(Json,[sum(a),sum(b),c,sum([] : Seq[N])])
''',[6,21,1234,0])
        verify(tmp,"cost-and-budgets",'''
work(n:N) = sum(scatter([1 | i<-0..n],[1],(t,x) -> 0..n by 2,(v,x) -> 0))
main =
  c = cost(() -> work(100));
  a = budget({steps:c.steps},() -> work(100));
  b = budget({steps:(c.steps-1) as N},() -> work(100)) ? !Budget -> 0-1 | v -> v;
  d = budget({cells:c.cells},() -> work(100));
  e = budget({cells:(c.cells-1) as N},() -> work(100)) ? !Budget -> 0-1 | v -> v;
  >Out enc(Json,[c.value,a,b,d,e,c.steps,c.cells])
''')
        rng=random.Random(20261201)
        defs, vals=[],[]
        for _ in range(80):
            n=rng.randrange(1,35)
            xs=[rng.randrange(100) for _ in range(n)]
            idx=[rng.randrange(n) for _ in range(rng.randrange(0,70))]
            k=rng.randrange(20)
            t=xs[:]
            for i in idx:t[i]=k
            ix=str(idx) if idx else "[] : Seq[N]"
            defs.append(f"sum(scatter({xs},[1],(t,x) -> {ix},(v,x) -> {k}))")
            vals.append(sum(t))
        verify(tmp,"randomized-80","main = >Out enc(Json, ["+",".join(defs)+"])",vals)
    print("ALL PASS")
if __name__=="__main__":
    main()
