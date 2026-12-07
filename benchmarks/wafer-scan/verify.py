from pathlib import Path
import subprocess, sys
root = Path(__file__).resolve().parents[2]
here = Path(__file__).resolve().parent
app = here / "wafer_scan.axc"
prefix = app.read_text().split("\nmain =", 1)[0]
cfg = "  cfg = {max_vel_mm_s:800,max_accel_mm_s2:16000};\n"
checks = {
"profiles": cfg + '''  distances = [0,10,39999/1000,40,40001/1000,80,1/1000000000000000000];
  expected = ["0.000","50.000","99.999","100.000","100.001","150.000","0.000"];
  actual = [certified_time([make_leg(d*d,cfg)],0,cfg,128,1024).ms | d <- distances];
  need actual == expected !Check;
  >Out "PASS profiles\\n"''',
"boundary": '''  cfg = {max_vel_mm_s:7,max_accel_mm_s2:3};
  d = 49/3;
  b = leg_bounds(make_leg(d*d,cfg),cfg,1,1);
  need b.lo == 14000/3 and b.hi == 14000/3 !Check;
  >Out "PASS boundary\\n"''',
"home": cfg + '''  fields = [] : Seq[Field];
  a = plan_wafer_scan(fields,cfg,{x:40,y:0},true);
  b = plan_wafer_scan(fields,cfg,{x:40,y:0},false);
  need a.ms == "100.000" and b.ms == "0.000" !Check;
  need len(a.order) == 0 and len(b.order) == 0 !Check;
  >Out "PASS home\\n"''',
"rounding": '''  need round_units(12345/10000,1000,1024) == 1234 !Check;
  need round_units(12355/10000,1000,1024) == 1236 !Check;
  >Out "PASS rounding\\n"''',
"large": cfg + '''  d = shl(1,90);
  b = certified_time([make_leg(d*d,cfg)],0,cfg,128,1024);
  exact = 1000*(d/800+800/16000);
  need b.bounds.lo == exact and b.bounds.hi == exact !Check;
  >Out "PASS large\\n"''',
"precision_failure": cfg + '''  b = certified_time([make_leg(2,cfg)],0,cfg,1,1024);
  >Out b.ms''',
"overlap_failure": cfg + '''  fields = [{id:102,x:15,y:-25,width:26,height:33,settle_ms:10},{id:105,x:40,y:-30,width:26,height:33,settle_ms:12}];
  b = plan_wafer_scan(fields,cfg,{x:0,y:0},false);
  >Out b.ms''',
"ties": cfg + '''  fields = [{id:201,x:10,y:0,width:1,height:1,settle_ms:0},{id:202,x:-10,y:0,width:1,height:1,settle_ms:0}];
  b = plan_wafer_scan(fields,cfg,{x:0,y:0},false);
  need b.order == [0,1] !Check;
  >Out "PASS ties\\n"''',
}
expected_fail = {"precision_failure":"!Precision","overlap_failure":"!Overlap"}
failures = []
def run(name, src, want, fail=None):
    out = src.with_suffix(".axiom")
    p = subprocess.run([sys.executable, "-I", str(root/"compiler/axc.py"), str(src), "-o", str(out)], capture_output=True,text=True,timeout=25)
    if p.returncode:
        print(f"{name}: COMPILE FAIL\n{p.stdout}{p.stderr}",flush=True)
        failures.append(name)
        return
    p = subprocess.run([str(root/"axiom_adapter/axiom-host"),str(out)],capture_output=True,text=True,timeout=25)
    ok = (p.returncode != 0 and fail in p.stdout+p.stderr) if fail else (p.returncode == 0 and p.stdout.strip() == want)
    print(f"{name}: {'PASS' if ok else 'FAIL'}\n{p.stdout}{p.stderr}",flush=True)
    if not ok: failures.append(name)
for name,body in checks.items():
    src = here / f"check_{name}.axc"
    src.write_text(prefix+"\nmain =\n"+body+"\n")
    run(name,src,f"PASS {name}",expected_fail.get(name))
run("demo",app,"Total wafer scan time: 733.461 ms\nSequence: 102 -> 105 -> 103 -> 104 -> 101 -> 106")
print(f"{9-len(failures)}/9 passed; failures: {failures}")
sys.exit(bool(failures))
