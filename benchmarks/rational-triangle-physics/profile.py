"""Diagnose ARTP execution, on GitHub Actions only. No engine/source semantics changed."""
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

from verify import exact, oracle

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = Path("artp-profile")
MARK = ">Out \"@artp:mark\";"
SOURCE = (HERE/"solver.axc").read_text()

def command(args, **kw):
    p = subprocess.run([str(x) for x in args], capture_output=True, text=True,
                       timeout=20, **kw)
    if p.returncode:
        print(p.stdout, p.stderr, flush=True)
        p.check_returncode()
    return p

def build_host(dest, profile=False):
    args = ["cc","-std=c11","-O2","-g","-Wall","-Wextra","-Wpedantic","-Werror",
            "-I"+str(ROOT/"axiom_memory")]
    if profile: args += ["-pg"]
    args += [ROOT/"axiom_adapter"/x for x in ("axiom_runtime.c","axiom_vm2.c","axiom_num.c")]
    args += [ROOT/"axiom_memory/axiom_memory.c",HERE/"measure_host.c","-o",dest]
    command(args)

def compile_case(tmp, name, main):
    src, bc = tmp/(name+".axc"), tmp/(name+".axiom")
    src.write_text(SOURCE+"\n"+main)
    command([sys.executable,ROOT/"compiler/axc.py",src,"-o",bc])
    return bc

def main():
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise SystemExit("Use GitHub Actions, not the local machine")
    OUT.mkdir(exist_ok=True)
    rows = []
    host = OUT.resolve()/"host"
    prof = OUT.resolve()/"host-pg"
    build_host(host)
    build_host(prof, True)
    variants = [
        ("raw", "initial = scene(100,10,false)", "next = step(ps,2)", "initial", "next"),
        ("cost", "initial = cost(() -> scene(100,10,false))", "next = cost(() -> step(ps,2))", "initial.value", "next.value"),
        ("copy", "initial = scene(100,10,false)",
         "next = [{s:p.s,state:{p:{x:p.state.p.x,y:p.state.p.y,z:p.state.p.z},v:{x:p.state.v.x,y:p.state.v.y,z:p.state.v.z}}} | p <- ps]",
         "initial", "next"),
    ]
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for label,init,step,initial,next_ in variants:
            bc = compile_case(tmp,label,
                f'main = ({MARK} {init}; {MARK} '
                f'result = fold({initial},1..2,(ps,i) -> ({step}; {MARK} {next_})); '
                f'>Out enc(Json, states(result)); {MARK[:-1]})')
            samples = []
            for repeat in range(4):
                p = command([host,bc])
                v = json.loads(p.stdout)
                if label != "copy": assert exact(v) == oracle(100,10,False,2)
                else: assert exact(v) == oracle(100,10,False,0)
                m = json.loads(p.stderr)["marks_ns"]
                assert len(m)==5
                if repeat: samples.append({"init_ms":(m[1]-m[0])/1e6,
                    "frame1_ms":(m[2]-m[1])/1e6,"frame2_ms":(m[3]-m[2])/1e6,
                    "mean_frame_ms":(m[3]-m[1])/2e6})
            row={"case":label,"points":1000,"samples":samples,
                 "median_mean_frame_ms":statistics.median(s["mean_frame_ms"] for s in samples)}
            rows.append(row); print(json.dumps(row),flush=True)

        # Native report and real entry/bail counts; process timing includes startup/output.
        native_bc = compile_case(tmp,"native",
            'main = >Out enc(Json, states(run(100,10,false,2,2)))')
        lib = tmp/"native.so"
        report = command([sys.executable,ROOT/"compiler/axnative.py",native_bc,"-o",lib,"--report"])
        (OUT/"native-report.txt").write_text(report.stdout+report.stderr)
        print("NATIVE REPORT\n"+report.stdout+report.stderr,flush=True)
        for native in (False,True):
            samples=[]
            for repeat in range(4):
                args=[ROOT/"axiom_adapter/axiom-host"]
                if native: args += ["--native",lib]
                args += [native_bc]
                env=dict(os.environ,AXIOM_NATIVE_STATS="1")
                start=time.perf_counter_ns()
                p=command(args,env=env)
                elapsed=(time.perf_counter_ns()-start)/1e6
                assert exact(json.loads(p.stdout)) == oracle(100,10,False,2)
                if repeat: samples.append({"process_ms":elapsed,"stderr":p.stderr.strip()})
            row={"case":"native-attached" if native else "ordinary-host",
                 "median_process_ms":statistics.median(s["process_ms"] for s in samples),"samples":samples}
            rows.append(row);print(json.dumps(row),flush=True)

        # Uncosted two-frame exact physics workload; -pg is for diagnosis, not timing claims.
        bc=compile_case(tmp,"profile",
            'main = >Out enc(Json, states(run(1000,10,false,2,2)))')
        p=command([prof,bc],cwd=OUT.resolve())
        assert exact(json.loads(p.stdout)) == oracle(1000,10,False,2)
        gp=command(["gprof",prof,OUT.resolve()/"gmon.out"])
        (OUT/"gprof.txt").write_text(gp.stdout)
        print("GPROF FLAT PROFILE\n"+gp.stdout.split("Call graph")[0],flush=True)

    (OUT/"summary.json").write_text(json.dumps({"cases":rows},indent=2))
    print("PASS: raw/cost/copy/native/profile results checked against exact oracle",flush=True)

if __name__=="__main__": main()
