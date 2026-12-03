"""Bounded GitHub-hosted instrumented VM measurements; no Python physics in timings."""
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import resource
import statistics
import subprocess
import sys
import tempfile
import time

from verify import exact, oracle

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = Path(os.environ.get("ARTP_RESULTS", "artp-results"))
REPEATS = 5
CAP_SECONDS = 150
PROCESS_SECONDS = 6
MAX_POINTS = 10000

def limits():
    resource.setrlimit(resource.RLIMIT_AS, (768 * 1024**2,) * 2)
    resource.setrlimit(resource.RLIMIT_CPU, (PROCESS_SECONDS + 1,) * 2)

def execute(command, timeout):
    return subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                          preexec_fn=limits)

def summarize(values):
    return {"median": statistics.median(values),
            "p95_nearest_rank": sorted(values)[math.ceil(.95 * len(values))-1],
            "samples": values}

def main():
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise SystemExit("Run this benchmark on GitHub Actions, not the local machine.")
    OUT.mkdir(parents=True, exist_ok=True)
    metadata = {
        "commit": os.environ.get("GITHUB_SHA"), "runner_os": platform.platform(),
        "cpu": next((x.split(":",1)[1].strip() for x in Path("/proc/cpuinfo").read_text().splitlines()
                     if x.startswith("model name")), "unknown"),
        "repeats": REPEATS, "warmups_per_case": 1, "process_timeout_s": PROCESS_SECONDS,
        "wall_budget_s": CAP_SECONDS, "point_cap": MAX_POINTS,
        "measurement": "Instrumented VM phases, CLOCK_MONOTONIC ns; cost() and phase-marker overhead included. Compilation and JSON output excluded from frame times.",
        "p95_note": "Five samples: nearest-rank P95 is the maximum; preliminary, not a tail-latency estimate.",
        "memory_note": "RSS is peak of entire child VM process, including decoding and JSON; cells are cost() peak live growth per phase, not bytes.",
        "lifetime_note": "AXIOM fold preserves dynamic state; instrumentation retains the initial scene and per-frame cost records.",
    }
    metadata["compiler"] = subprocess.check_output(["cc","--version"], text=True).splitlines()[0]
    rows = []
    digests = {}
    deadline = time.monotonic() + CAP_SECONDS
    source = (HERE / "solver.axc").read_text()
    host = OUT.resolve() / "artp-host"
    command = ["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Wpedantic", "-Werror",
               "-I" + str(ROOT/"axiom_memory")]
    command += [str(ROOT/"axiom_adapter"/name) for name in
                ("axiom_runtime.c", "axiom_vm2.c", "axiom_num.c")]
    command += [str(ROOT/"axiom_memory/axiom_memory.c"), str(HERE/"measure_host.c"), "-o", str(host)]
    subprocess.run(command, check=True, timeout=30)

    def save():
        (OUT/"results.json").write_text(json.dumps({"metadata":metadata,"cases":rows}, indent=2))
        lines = ["# ARTP exact P0: GitHub-hosted measurements", "",
                 "All simulation arithmetic executes in the AXIOM VM. Five measured fresh processes after one warm-up per case. Compilation and serialization excluded from instrumented frame intervals. P95 is the maximum of five samples.", "",
                 "| N triangles | R | Frames | Variant | Status | Init median ms | Frame median ms | P95 frame ms | Point updates/s | Peak RSS MiB |",
                 "|---:|---:|---:|:---:|:---|---:|---:|---:|---:|---:|"]
        for row in rows:
            vals = [str(row["n"]),str(row["r"]),str(row["frames"]),row["variant"],row["status"]]
            if row["status"] == "ok":
                vals += [f'{row["init_ms"]["median"]:.3f}', f'{row["frame_ms"]["median"]:.3f}',
                         f'{row["frame_ms"]["p95_nearest_rank"]:.3f}', f'{row["point_updates_per_second"]:.0f}',
                         f'{row["peak_rss_kib"]/1024:.1f}']
            else: vals += ["—"]*5
            lines.append("| " + " | ".join(vals) + " |")
        lines += ["", "CPU: " + metadata["cpu"], "",
                  "Frame samples are per-process means across the requested frames; raw individual frame intervals, compilation times, serialization, logical steps/cells and rational widths are in results.json.",
                  "RSS covers the whole child process; cost() and marker overhead are included. A timeout is an external timeout, never a successful !Budget check. Unattempted tiers are explicitly skipped. No hardware-independent or pure-kernel speed claim.",
                  "Precision modes, allocation/normalization counters, constant-reuse counters and parallel execution are not measured by this harness."]
        (OUT/"results.md").write_text("\n".join(lines)+"\n")

    cases = [(n,r,2,m) for n in (10,100,1000,10000) for r in (1,10) for m in range(3)]
    cases += [(10,1,f,2) for f in (10,60,100)]
    growth_failed = False
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for n,r,frames,mode in cases:
            row = {"n":n,"r":r,"frames":frames,"tilted":False,"variant":"ABC"[mode]}
            if n*r > MAX_POINTS:
                row["status"] = "skipped_point_cap"
                rows.append(row); save(); continue
            if frames>2 and growth_failed:
                row["status"] = "skipped_after_growth_limit"
                rows.append(row); save(); continue
            if time.monotonic()+2 >= deadline:
                row["status"] = "skipped_wall_budget"
                rows.append(row); save(); continue
            src = tmp/"measure.axc"
            bytecode = tmp/"measure.axiom"
            main_source = f'''
main = (
  >Out "@artp:mark";
  initial = cost(() -> scene({n},{r},false));
  >Out "@artp:mark";
  result = fold({{ps:initial.value,stats:[]}},1..{frames},(acc,i) -> (
    measured = cost(() -> step(acc.ps,{mode}));
    >Out "@artp:mark";
    {{ps:measured.value,stats:acc.stats ++ [{{steps:measured.steps,cells:measured.cells}}]}}
  ));
  >Out enc(Json, {{initial:{{steps:initial.steps,cells:initial.cells}},frames:result.stats,states:states(result.ps)}});
  >Out "@artp:mark"
)
'''
            src.write_text(source + "\n" + main_source)
            start = time.perf_counter_ns()
            compiled = execute([sys.executable,str(ROOT/"compiler/axc.py"),str(src),"-o",str(bytecode)],
                               min(10,max(.1,deadline-time.monotonic())))
            row["compile_ms"] = (time.perf_counter_ns()-start)/1e6
            if compiled.returncode:
                raise RuntimeError(compiled.stderr)
            samples = []
            payload = None
            try:
                for repeat in range(REPEATS+1):
                    remaining = deadline-time.monotonic()
                    if remaining <= .1:
                        row["status"] = "wall_budget_partial"
                        break
                    start = time.perf_counter_ns()
                    run = execute([str(host),str(bytecode)], min(PROCESS_SECONDS, remaining))
                    elapsed = time.perf_counter_ns()-start
                    if run.returncode:
                        row["status"] = "vm_failure"
                        row["diagnostic"] = run.stderr[-2000:]
                        break
                    metrics = json.loads(run.stderr)
                    marks = metrics["marks_ns"]
                    if len(marks) != frames+3:
                        raise AssertionError(("phase marker count",len(marks),frames+3))
                    state = json.loads(run.stdout)
                    state_hash = hashlib.sha256(json.dumps(state["states"], sort_keys=True).encode()).hexdigest()
                    key = (n,r,frames)
                    if key in digests and state_hash != digests[key]:
                        raise AssertionError(("variant/repetition mismatch",key,mode))
                    digests[key] = state_hash
                    if payload is None and n*r <= 100 and frames<=2:
                        assert exact(state["states"]) == oracle(n,r,False,frames)
                    payload = state
                    if repeat:
                        samples.append({
                            "init_ns": marks[1]-marks[0],
                            "frame_ns": [marks[i+2]-marks[i+1] for i in range(frames)],
                            "serialization_ns": marks[-1]-marks[-2],
                            "vm_total_ns": metrics["vm_total_ns"],
                            "process_wall_ns": elapsed,
                            "peak_rss_kib": metrics["peak_rss_kib"],
                        })
                else:
                    row["status"] = "ok"
            except subprocess.TimeoutExpired:
                row["status"] = "external_timeout"
            row["completed_measured_samples"] = len(samples)
            row["samples"] = samples
            if row["status"] == "ok":
                frame_means = [statistics.mean(s["frame_ns"])/1e6 for s in samples]
                row["init_ms"] = summarize([s["init_ns"]/1e6 for s in samples])
                row["frame_ms"] = summarize(frame_means)
                row["serialization_ms"] = summarize([s["serialization_ns"]/1e6 for s in samples])
                row["point_updates_per_second"] = n*r/(row["frame_ms"]["median"]/1000)
                row["peak_rss_kib"] = max(s["peak_rss_kib"] for s in samples)
                row["logical_initial"] = payload["initial"]
                row["logical_frames"] = payload["frames"]
                row["state_sha256"] = digests[(n,r,frames)]
                row["verified_against"] = "independent Fraction oracle + variant/repetition equality" if n*r<=100 and frames<=2 else "variant/repetition equality (C-only growth cases: repetition equality)"
                values = [v for s in exact(payload["states"]) for vector in s.values() for v in vector.values()]
                row["max_numerator_bits"] = max(abs(v.numerator).bit_length() for v in values)
                row["max_denominator_bits"] = max(v.denominator.bit_length() for v in values)
            if frames>2 and row["status"] != "ok": growth_failed = True
            rows.append(row)
            save()
            print(json.dumps({k:v for k,v in row.items() if k not in ("samples","logical_frames")}),flush=True)
    # Reserve larger specification tiers explicitly, without running unbounded allocations.
    for n in (100000,1000000):
        for r in (1,10):
            rows.append({"n":n,"r":r,"frames":2,"variant":"A/B/C","status":"skipped_point_cap"})
    save()
    if not any(r["status"]=="ok" for r in rows):
        raise SystemExit("No completed measurements")
    if any(r["status"]=="vm_failure" for r in rows):
        raise SystemExit("A VM workload failed; inspect results")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as summary:
            summary.write((OUT/"results.md").read_text())

if __name__ == "__main__":
    main()
