"""Hosted acceptance of the original ARTP single-point update as native instructions."""
from fractions import Fraction as Q
import hashlib
import json
import os
import platform
from pathlib import Path
import shutil
import struct
import subprocess as S
import sys
import tempfile
import source_native

ROOT=Path(__file__).resolve().parents[3]
HERE=Path(__file__).resolve().parent
OUT=HERE/"out"
OUT.mkdir(exist_ok=True)
NATIVE=os.environ.get("AXIOM_NATIVE_HOST")=="1"
if NATIVE:assert platform.machine().lower() in ("aarch64","arm64"),platform.machine()
QEMU=None if NATIVE else shutil.which("qemu-aarch64")
READELF=shutil.which("aarch64-linux-gnu-readelf") or shutil.which("readelf")
OBJDUMP=shutil.which("aarch64-linux-gnu-objdump") or shutil.which("objdump")
assert (NATIVE or QEMU) and READELF and OBJDUMP
empty=OUT/"empty";empty.mkdir(exist_ok=True)
env=dict(os.environ,PATH=str(empty))
SOLVER=ROOT/"benchmarks/rational-triangle-physics/solver.axc"
solver=SOLVER.read_text()

def run(args,**kw):
    p=S.run([str(x) for x in args if x is not None],capture_output=True,timeout=10,**kw)
    assert p.returncode==0,(args,p.stdout,p.stderr)
    return p

def oracle(y,u,velocity):
    # Independent force/mass formulation; native code is the original A/B/C solver.
    p=[Q(0),Q(y),Q(0)]
    v=list(map(Q,velocity))
    area=Q(6);h=Q(1,10);mass=Q(800)*area*h
    wet=p[1]<=0
    rho,mu=(Q(1025),Q(109,100000)) if wet else (Q(1225,1000),Q(181,10000000))
    drag=mu*area/(h+Q(1,100))+rho*area*sum(t*t for t in v)/2
    force=[-drag*t for t in v]
    force[1]-=mass*Q(981,100)
    if wet:
        depth=-p[1]
        force[1]+=Q(1025)*Q(981,100)*area*h*u*depth/(depth+10)
    v=[x+f/mass/100 for x,f in zip(v,force)]
    p=[x+w/100 for x,w in zip(p,v)]
    return {"p":dict(zip("xyz",p)),"v":dict(zip("xyz",v))}

def exact(value):
    if isinstance(value,dict):return {k:exact(v) for k,v in value.items()}
    if isinstance(value,list):return list(map(exact,value))
    return Q(value)

def entry(y,u,velocity,mode):
    vx,vy,vz=velocity
    return f'''
main = >Out enc(Json, advance(
  {{s:make_static(1,800/1,1/10,{u}/1),
    state:{{p:{{x:0/1,y:{y}/1,z:0/1}},v:{{x:{vx}/1,y:{vy}/1,z:{vz}/1}}}}}},
  {mode}).state)
'''

def main():
    # Hosted Actions, or a local run that asks for it (core/native/arm64/check_tier.py sets this).
    if os.environ.get("GITHUB_ACTIONS")!="true" and os.environ.get("AXIOM_ARM64_LOCAL")!="1":
        raise SystemExit("Use hosted Actions, or core/native/arm64/check_tier.py locally")
    count=0
    digests={}
    for y in (-2,0,2):
        for u in (0,1):
            for velocity in ((0,0,0),(1,0,0),(1,-1,1)):
                expected=oracle(y,u,velocity)
                for mode in range(3):
                    name=f"single-{count}"
                    text=solver+entry(y,u,velocity,mode)
                    src=OUT/(name+".axc");exe=OUT/(name+".elf")
                    src.write_text(text)
                    compiled=source_native.Native(text,src).build()
                    # CLI build and execution have no compiler/assembler/interpreter tools on PATH.
                    run([sys.executable,HERE/"source_native.py",src,"-o",exe],env=env)
                    assert exe.read_bytes()==compiled.image
                    p=run([QEMU,exe],cwd=empty,env=env)
                    assert not p.stderr
                    actual=json.loads(p.stdout)
                    assert exact(actual)==expected,(y,u,velocity,mode,actual,expected)
                    key=(y,u,velocity)
                    digest=hashlib.sha256(p.stdout).hexdigest()
                    if key in digests:assert digest==digests[key],("variant mismatch",key,mode)
                    digests[key]=digest
                    header=struct.unpack_from("<16sHHIQQQIHHHHHH",compiled.image)
                    ph=[struct.unpack_from("<IIQQQQQQ",compiled.image,64+i*56) for i in range(2)]
                    assert header[1:4]==(2,183,1) and header[6]==0
                    assert [x[0] for x in ph]==[1,0x6474E551] and ph[0][1]==5 and ph[1][1]==6
                    if y==-2 and u==1 and velocity==(1,-1,1) and mode==2:
                        (OUT/"single-point.elf").write_bytes(compiled.image)
                        (OUT/"single-point.elf").chmod(0o755)
                        (OUT/"single-point.axc").write_text(text)
                        (OUT/"single-point-output.json").write_bytes(p.stdout)
                        raw=OUT/"single-point-code.bin";raw.write_bytes(compiled.code)
                        dis=run([OBJDUMP,"-D","-b","binary","-m","aarch64",raw]).stdout.decode()
                        assert all(x in dis for x in ("mul","udiv","sdiv","cmp","svc"))
                        (OUT/"single-point-disassembly.txt").write_text(dis)
                        trace_cmd=[shutil.which("strace"),exe] if NATIVE else [QEMU,"-strace",exe]
                        trace=run(trace_cmd,cwd=empty,env=env).stderr.decode()
                        assert "write(" in trace and "exit(0)" in trace and "openat(" not in trace
                        (OUT/"single-point-syscalls.txt").write_text(trace)
                        elf=run([READELF,"-h","-l",exe]).stdout.decode()
                        assert "INTERP" not in elf and "DYNAMIC" not in elf and "AArch64" in elf
                        (OUT/"single-point-elf.txt").write_text(elf)
                        answer=str(expected["p"]["y"]).encode()
                        assert len(answer)>8 and answer not in compiled.image,"embedded calculated answer"
                    count+=1
    # Reuse the same executable with a changed literal input instruction.
    # No recompilation: the native physics must compute the changed position.
    import direct
    text=solver+entry(-2,1,(1,0,0),2).replace("x:0/1,y","x:12345/1,y",1)
    compiled=source_native.Native(text).build()
    image=bytearray(compiled.image)
    old=struct.pack("<I",direct.mov_words(9,12345)[0])
    sites=[i for i in range(direct.TEXT,direct.TEXT+len(compiled.code),4) if image[i:i+4]==old]
    assert len(sites)==1,sites
    image[sites[0]:sites[0]+4]=struct.pack("<I",direct.mov_words(9,12346)[0])
    exe=OUT/"single-point-patched.elf";exe.write_bytes(image);exe.chmod(0o755)
    expected=oracle(-2,1,(1,0,0));expected["p"]["x"]+=12346
    assert exact(json.loads(run([QEMU,exe],cwd=empty,env=env).stdout))==expected
    print("PASS patched native point input changes the exact computed result without recompilation",flush=True)
    # General inlining/record lifetime/conditional tests, including both runtime match arms.
    programs=[
        ('f(x:Q) = {old:x,new:x+1/3}\nmain = >Out enc(Json, f(2/3))',
         {"old":Q(2,3),"new":Q(1)}),
        ('f(x:Q) = x <= 0 ? true -> {v:x-1/3} | false -> {v:x+1/2}\nmain = >Out enc(Json, f(-2/1))',
         {"v":Q(-7,3)}),
        ('f(x:Q) = x <= 0 ? true -> {v:x-1/3} | false -> {v:x+1/2}\nmain = >Out enc(Json, f(2/1))',
         {"v":Q(5,2)}),
        ('main = (p={x:1/3,y:2/3}; q={p:p,v:{x:p.y,y:p.x}}; >Out enc(Json,q))',
         {"p":{"x":Q(1,3),"y":Q(2,3)},"v":{"x":Q(2,3),"y":Q(1,3)}}),
    ]
    for i,(text,expected) in enumerate(programs):
        compiled=source_native.Native(text).build()
        exe=OUT/f"structured-{i}.elf";exe.write_bytes(compiled.image);exe.chmod(0o755)
        assert exact(json.loads(run([QEMU,exe],env=env).stdout))==expected
    # Unsupported full-scene loops and oversized exact values still reject without creating output.
    rejects=[
        solver+"\nmain = >Out enc(Json, states(run(1,1,false,2,2)))\n",
        "main = >Out enc(Json, 9223372036854775807*2)",
        "main = >Out enc(Json, budget({steps:1},() -> 3))",
        "main = >Out enc(Json, (-1 as N))",
    ]
    for i,text in enumerate(rejects):
        src=OUT/f"source-bad-{i}.axc";dest=OUT/f"source-bad-{i}.elf";src.write_text(text)
        p=S.run([sys.executable,str(HERE/"source_native.py"),str(src),"-o",str(dest)],
                capture_output=True,env=env,timeout=10)
        assert p.returncode!=0 and not dest.exists() and not p.stdout
    print("EXECUTION:",platform.machine(),"direct ARM64" if NATIVE else "QEMU validation",flush=True)
    print(f"PASS {count} original ARTP single-point/frame executions: A/B/C, air/water/boundary, U=0/1, rest/moving vectors",flush=True)
    print("PASS independent exact force oracle, matching A/B/C JSON; four inline/record/branch cases",flush=True)
    print("PASS direct ELF generation and execution with empty tool PATH; no runtime C/interpreter/libc",flush=True)
    print("PASS native arithmetic/branches/disassembly, ELF headers, write/exit syscall trace; no embedded answer",flush=True)
    print("PASS explicit full-scene/budget/oversized-number rejects; no fallback",flush=True)
if __name__=="__main__":main()
