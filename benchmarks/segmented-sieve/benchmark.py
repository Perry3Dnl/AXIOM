"""Segmented prime count: differential test and bounded single-run measurements.

Default (bounded, about a minute): both AXIOM variants, interpreted and native (axnative), against a
trial-division oracle for small n and several window sizes (segment boundaries at every position), known
pi(10^k) up to 10^7, and the C reference for the same cases. `--full` adds the timing table up to 10^9
(AXIOM `segbits` to 10^8) and, with `--1e10`, pi(10^10). Results go to segmented-sieve-results.json.

`segbytes(n, span)` is written with one 0/1 flag per odd number; the engine stores such a table as bits
(docs/COMPACT_SEQUENCES.md), so its matched C program is the bit window with span/64 words.
"""
import json, os, random, statistics, subprocess, sys, tempfile, time
from math import isqrt
from pathlib import Path
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
HOST = ROOT / "axiom_adapter/axiom-host"
SOURCE = (HERE / "solver.axc").read_text()
KNOWN = {10**4: 1229, 10**5: 9592, 10**6: 78498, 10**7: 664579, 10**8: 5761455,
         10**9: 50847534, 10**10: 455052511}
# Matched windows: the bit window of 4096 words and the byte window of 262144 flags cover the same
# 262144 odd numbers (32 KiB vs 256 KiB); the 2 MiB byte window is the L2-sized alternative.
WINDOWS = [("bits", 4096), ("bytes", 262144), ("bytes", 2097152), ("bytes", 4194304)]
rows = []

def trial_count(n):
    return sum(all(i % p for p in range(2, isqrt(i) + 1)) for i in range(2, n + 1))

def rss_cmd(cmd, rss):
    timer = Path(tempfile.gettempdir()) / "axiom-segsieve-timer"
    if not timer.exists():
        src = timer.with_suffix(".c")
        src.write_text(r'''#define _GNU_SOURCE
#include <stdio.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>
int main(int c, char **v) { (void)c; FILE *f = fopen(v[1], "w"); pid_t p = fork();
  if (!p) { execvp(v[2], v + 2); _exit(127); }
  int st; struct rusage ru; wait4(p, &st, 0, &ru); fprintf(f, "%ld\n", ru.ru_maxrss); fclose(f);
  return WIFEXITED(st) ? WEXITSTATUS(st) : 128; }''')
        subprocess.run(["cc", "-O2", str(src), "-o", str(timer)], check=True)
    return [str(timer), str(rss), *[str(x) for x in cmd]]

def build(expr, tmp, name):
    src, bc, lib = tmp / (name + ".axc"), tmp / (name + ".axiom"), tmp / (name + ".so")
    src.write_text(SOURCE + "\nmain = >Out enc(Json, " + expr + ")\n")
    p = subprocess.run([sys.executable, str(ROOT / "compiler/axc.py"), str(src), "-o", str(bc)], capture_output=True, text=True)
    if p.returncode: raise RuntimeError(p.stderr)
    p = subprocess.run([sys.executable, str(ROOT / "compiler/axnative.py"), str(bc), "-o", str(lib)], capture_output=True, text=True)
    if p.returncode: raise RuntimeError(p.stderr)
    return bc, lib

def measure(cmd, tmp, expected, limit):
    rss = tmp / "rss.txt"
    t = time.perf_counter()
    try:
        p = subprocess.run(rss_cmd(cmd, rss), capture_output=True, text=True, timeout=limit)
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "runtime_s": limit}
    dt = time.perf_counter() - t
    out = p.stdout.strip()
    return {"status": "pass" if p.returncode == 0 and out == str(expected) else "failure", "runtime_s": round(dt, 4),
            "peak_rss_kib": int(rss.read_text()), "output": out, **({"stderr": p.stderr[-400:]} if p.returncode else {})}

def correctness(tmp, c):
    rng = random.Random(20261201)
    small = sorted(set(range(0, 40)) | {48, 49, 50, 120, 121, 122, 168, 169, 170, 288, 289, 290, 997, 1000, 3000}
                   | {rng.randrange(3001) for _ in range(30)})
    want = [trial_count(n) for n in small]
    calls = ",".join(map(str, small))
    for variant, sizes in (("segbits", (1, 2, 3, 5)), ("segbytes", (1, 2, 7, 64, 100))):
        for w in sizes:
            bc, lib = build("[" + variant + "(n, " + str(w) + ") | n <- [" + calls + "]]", tmp, f"{variant}-{w}")
            for mode, cmd in (("interpreter", [HOST, bc]), ("native", [HOST, "--native", lib, bc])):
                p = subprocess.run([str(x) for x in cmd], capture_output=True, text=True, timeout=300)
                ok = p.returncode == 0 and json.loads(p.stdout) == want
                print(json.dumps({"check": "small-n", "variant": variant, "mode": mode, "window": w, "cases": len(small),
                                  "status": "pass" if ok else "failure"}), flush=True)
                if not ok: raise RuntimeError(p.stdout + p.stderr)
            mode = "bits" if variant == "segbits" else "bytes"
            for n, x in zip(small, want):
                p = subprocess.run([str(c), mode, str(n), str(w)], capture_output=True, text=True)
                assert p.returncode == 0 and p.stdout.strip() == str(x), (mode, n, w, p.stdout)
    print(json.dumps({"check": "small-n", "variant": "C bits/bytes", "status": "pass"}), flush=True)

def main():
    full = "--full" in sys.argv
    big = "--1e10" in sys.argv
    print(subprocess.check_output(["lscpu"], text=True), flush=True)
    failed = False
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        c = tmp / "reference"
        subprocess.run(["cc", "-O3", "-std=c11", "-Wall", "-Wextra", str(HERE / "reference.c"), "-o", str(c)], check=True)
        correctness(tmp, c)
        top = 10**10 if big else 10**9 if full else 10**7
        for n, want in KNOWN.items():
            if n > top: continue
            for mode, w in WINDOWS:
                variant = "segbits" if mode == "bits" else "segbytes"
                axiom_too = not (mode == "bits" and n > (10**8 if full else 10**7))    # interpreted marking: see README
                if mode == "bytes" and w == 262144 and n > 10**9: continue
                bc, lib = build(f"{variant}({n}, {w})", tmp, f"{variant}-{n}-{w}")
                runs_for = [("C bits", [c, "bits", n, w if mode == "bits" else w // 64])]
                if mode == "bytes": runs_for.append(("C bytes", [c, "bytes", n, w]))
                if axiom_too: runs_for += [("AXIOM", [HOST, bc]), ("AXIOM native", [HOST, "--native", lib, bc])]
                for who, cmd in runs_for:
                    reps = 3 if n <= 10**8 else 1
                    runs = []
                    for _ in range(reps):
                        r = measure(cmd, tmp, want, 900)
                        runs.append(r)
                        if r["status"] != "pass": break
                    status = next((r["status"] for r in runs if r["status"] != "pass"), "pass")
                    row = {"impl": who, "window": f"{mode} {w}", "n": n, "expected": want, "status": status,
                           "median_s": statistics.median(r["runtime_s"] for r in runs),
                           "peak_rss_kib": max(r.get("peak_rss_kib", 0) for r in runs), "runs": runs}
                    rows.append(row); print(json.dumps(row), flush=True)
                    if status != "pass": failed = True
    return 1 if failed else 0

if __name__ == "__main__":
    try: sys.exit(main())
    finally: Path("segmented-sieve-results.json").write_text(json.dumps(rows, indent=2))
