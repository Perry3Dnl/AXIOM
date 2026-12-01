"""DHMP-inspired frame arena and packed-byte destination tests.
Usage: python3 compiler/tests/test_execution_storage.py path/to/axiom-host [--bench]
Same program and binary, independently toggle each execution optimization.
"""
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[2]
HOST=Path(sys.argv[1]).resolve()

def build(tmp,name,source):
    src,bc=tmp/(name+".axc"),tmp/(name+".axiom")
    src.write_text(source+"\n",encoding="utf-8")
    p=subprocess.run([sys.executable,str(ROOT/"compiler/axc.py"),str(src),"-o",str(bc)],capture_output=True,timeout=30)
    assert p.returncode==0,(name,p.stderr)
    return bc

def run(bc,frames,direct,extra=()):
    env=dict(os.environ)
    for k in ("AXIOM_VM_NO_FRAMES","AXIOM_VM_NO_DIRECT_BYTES","AXIOM_VM_NO_COMPACT"):
        env.pop(k,None)
    if not frames:env["AXIOM_VM_NO_FRAMES"]="1"
    if not direct:env["AXIOM_VM_NO_DIRECT_BYTES"]="1"
    p=subprocess.run([str(HOST),*map(str,extra),str(bc)],env=env,capture_output=True,timeout=30)
    return p.returncode,p.stdout,p.stderr

def verify(tmp,name,source,expected=None):
    bc=build(tmp,name,source)
    base=run(bc,False,False)
    assert base[0]==0,(name,base)
    for frames,direct in ((False,True),(True,False),(True,True)):
        assert run(bc,frames,direct)==base,(name,frames,direct,base)
    if expected is not None:assert json.loads(base[1])==expected,(name,base,expected)
    print("PASS",name,flush=True)
    return bc

def main():
    with tempfile.TemporaryDirectory() as d:
        tmp=Path(d)
        verify(tmp,"frame-and-overflow",'''
fact(n:N) : N =
  n == 0 ? true -> 1 | false -> (
    need n>0 !Range;
    n*fact(n-1))
chain(n:N) : N =
  n == 0 ? true -> 0 | false -> (
    need n>0 !Range;
    1+chain(n-1))
main =
  a = fact(35);
  b = chain(150);
  c = fold(0,0..1000,(s,x) -> s+x%97);
  >Out enc(Json,[a,b,c])
''',[10333147966386144929666651337523200000000,150,sum(x%97 for x in range(1001))])
        verify(tmp,"capture-and-failure",'''
work(n:N) =
  xs = [n | i<-0..4];
  fold(0,0..4,(s,x) -> s+xs[x as N])
main =
  a = [work(n) | n<-0..40];
  b = fold(0,[1,0,2],(s,x) -> s+10//x) ? !Div0 -> 99 | v -> v;
  c = cost(() -> work(10));
  d = budget({steps:c.steps},() -> work(10));
  e = budget({steps:(c.steps-1) as N},() -> work(10)) ? !Budget -> 99 | v -> v;
  >Out enc(Json,{a:a,b:b,c:c.value,d:d,e:e,steps:c.steps,cells:c.cells})
''')
        bc=verify(tmp,"byte-ownership",'''
main =
  a = enc(Utf8,"é ☃ AXIOM");
  b = enc(Utf8,"");
  c = dec(Utf8,a);
  d = dec(Utf8,[255 as U8]) ? !Parse -> "bad" | v -> v;
  e = scatter(a,[1],(t,x) -> [0],(v,x) -> 65);
  >Out enc(Json,{a:a,b:b,c:c,d:d,e:e})
''',{"a":list("é ☃ AXIOM".encode()),"b":[],"c":"é ☃ AXIOM","d":"bad","e":[65]+list("é ☃ AXIOM".encode())[1:]})
        tr=tmp/"byte.trace"
        rec=run(bc,True,True,("--record",tr))
        assert rec[0]==0,rec
        assert run(bc,False,False,("--replay",tr))==rec
        print("PASS record/replay across storage controls",flush=True)
        if "--bench" in sys.argv:
            workloads=[
              ("frames","main = >Out enc(Dec,fold(0,0..999999,(s,x) -> s+x%97))",sum(x%97 for x in range(1000000)),[(False,False),(True,False)]),
              ("utf8-boundary",'main = >Out enc(Dec,fold(0,1..100000,(s,x) -> s+len(enc(Utf8,dec(Utf8,enc(Utf8,"é ☃ AXIOM"))))))',100000*len("é ☃ AXIOM".encode()),[(True,False),(True,True)])]
            for name,src,want,settings in workloads:
                bc=build(tmp,name,src)
                samples={str(k):[] for k in settings}
                for i in range(3):
                    for frames,direct in (settings if i%2==0 else settings[::-1]):
                        t=time.perf_counter();out=run(bc,frames,direct);dt=time.perf_counter()-t
                        assert out[0]==0 and int(out[1])==want,(name,out,want)
                        samples[str((frames,direct))].append(dt)
                print(json.dumps({"workload":name,"samples_s":samples,"median_s":{k:statistics.median(v) for k,v in samples.items()},"expected":want}),flush=True)
    print("ALL PASS")
if __name__=="__main__":
    main()
