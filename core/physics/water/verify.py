"""Checks the water solver prototype (solver.axc). TEST CODE ONLY: every position is computed by AXIOM.

Run: python3 core/physics/water/verify.py [--quick] [--jobs N]
Python builds the scene calls, runs the compiled program on the C engine and measures the
positions AXIOM returns. It never moves a packet itself. Programs run N at a time (default 4);
costs are reported as engine step counts, which do not depend on that.

Targets from the PR 15 discussion (B1-B5) and GPT's follow-up (#15, coordination #2):
  column     still column per K: sleeps, then 1000 ticks unchanged (B1); compression, density ratio,
             occupied area, surface variation (B2)
  added mass coefficient 0 / 0.5 / 1: air rise and wood draft (equilibrium must not move)
  timestep   g per tick 128 vs 32 (half the time step): same draft, same rise in physical time
  air out    an air packet above the water: falls back and rests at the surface, is not flung
  density    wood at 200 / 400 / 600 / 800 g/L: draft against rho / 1025
  drift      sleep off vs on over 1000 ticks: macroscopic outcome and residual motion
  locality   two separated disturbances in a 40-wide pool: how far the awake set spreads (B3)
  cost       steps per tick asleep / partly awake / all awake, and the grid rebuild alone (B5)
  bounds     the largest magnitude of every fixed-point intermediate in all runs, against 2^63
  source     no lift, bubble, buoyancy or float term in solver code
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import re
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
S = 4096  # rest spacing in position units
WATER = 1025000
BOUNDS = {}


def run_axiom(main_src, timeout=3600):
    src = (HERE / "solver.axc").read_text(encoding="utf-8") + "\n" + main_src
    with tempfile.TemporaryDirectory(prefix="water-") as tmp:
        axc, binary = Path(tmp) / "run.axc", Path(tmp) / "run.axiom"
        axc.write_text(src, encoding="utf-8")
        subprocess.run([sys.executable, str(ROOT / "compiler/axc.py"), str(axc), "-o", str(binary)],
                       check=True, timeout=300)
        t0 = time.time()
        r = subprocess.run([str(ROOT / "axiom_adapter/axiom-host"), str(binary)],
                           check=True, capture_output=True, text=True, timeout=timeout)
        dt = time.time() - t0
    o = json.loads(r.stdout)
    for b in find_bounds(o):
        for k, v in b.items():
            BOUNDS[k] = max(BOUNDS.get(k, 0), v)
    return o, dt


def find_bounds(o):
    if isinstance(o, dict):
        if set(o) >= {"c", "den", "num", "wp"}:
            yield o
        for v in o.values():
            yield from find_bounds(v)
    elif isinstance(o, list):
        for v in o:
            yield from find_bounds(v)


failures = []


def check(name, ok, detail):
    print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}")
    if not ok:
        failures.append(name)


def scene(ps, zz="wsRest()", ca=2, g=128, mw=400000):
    return f"wsSceneP({ps}, {zz}, {ca}, {g}, {mw})"


# ---- measurements (Python, on AXIOM's positions) ------------------------------------------------
def water_area(ph, d, d0, sel=None):
    """Area the water occupies, each packet standing for S^2 * d0 / d_i."""
    return sum(S * S * d0 / d[i] for i, p in enumerate(ph) if p == 1 and (sel is None or sel(i)))


def surface(ph, x, y, sel=lambda i: True):
    """Top packet centre of each lattice column (x // S), in spacings."""
    tops = {}
    for i, p in enumerate(ph):
        if p == 1 and sel(i):
            c = x[i] // S
            tops[c] = max(tops.get(c, -10 ** 18), y[i])
    return {c: v / S for c, v in tops.items()}


def draft_of(o, bh):
    """Draft as a fraction of block height. The water level away from the block is measured by
    volume: the packets left and right of the block, spread over the width they occupy."""
    ph, x, y, d, d0, xw = o["ph"], o["x"], o["y"], o["d"], o["d0"], o["xw"]
    wood = [(X, Y) for p, X, Y in zip(ph, x, y) if p == 2]
    bot = min(Y for _, Y in wood) - S // 2
    x0 = min(X for X, _ in wood) - 2 * S
    x1 = max(X for X, _ in wood) + 2 * S
    area = water_area(ph, d, d0, lambda i: x[i] < x0 or x[i] > x1)
    level = area / (x0 + (xw - x1))
    return (level - bot) / (bh * S)


# ---- scenes -------------------------------------------------------------------------------------
def column(K, cols=6, rows=12, extra=1000):
    ps = f"wsWalls({cols}, {rows + 4}) ++ wsBlock(1, 0, 0, {cols}, {rows})"
    main = f"""
main =
  sc = {scene(ps)};
  a = wsSettle(sc, {K}, wsStart(sc), 3000);
  b = fold(a.st, 1..{extra}, (s, t) -> wsTick(sc, {K}, s));
  >Out enc(Json, {{ph: sc.ph, t: a.t, x: a.st.x, y: a.st.y, still: b.x == a.st.x and b.y == a.st.y and b.awake == 0,
                   d: wsDensity(sc, a.st.x, a.st.y), d0: wsD0(), b: a.st.b}}) ++ "\\n"
"""
    o, dt = run_axiom(main)
    ph, y, d = o["ph"], o["y"], o["d"]
    water = sorted((i for i, p in enumerate(ph) if p == 1), key=lambda i: y[i])
    dbot = sum(d[i] for i in water[:cols]) / cols
    d2 = sum(d[i] for i in water[-2 * cols:-cols]) / cols
    top = sorted(y[i] for i in water)[-cols:]
    surf = surface(ph, o["x"], y)
    return {"K": K, "sleep_tick": o["t"], "still": o["still"],
            "compression": 1 - (sum(top) / cols + S // 2) / (S * rows), "ratio": dbot / d2,
            "mean_d": sum(d[i] for i in water) / len(water) / o["d0"],
            "area": water_area(ph, d, o["d0"]) / (len(water) * S * S),
            "surf_range": max(surf.values()) - min(surf.values()), "secs": dt}


def wood(K=4, cols=24, rows=10, bw=8, bh=6, ticks=600, ca=2, g=128, mw=400000):
    c0 = (cols - bw) // 2
    ps = f"wsWalls({cols}, {rows + bh + 4}) ++ wsBlock(1, 0, 0, {cols}, {rows}) ++ wsBlock(2, {c0}, {rows}, {bw}, {bh})"
    main = f"""
main =
  sc = {scene(ps, 0, ca, g, mw)};
  r = fold(wsStart(sc), 1..{ticks}, (s, t) -> wsTick(sc, {K}, s));
  >Out enc(Json, {{ph: sc.ph, x: r.x, y: r.y, d: wsDensity(sc, r.x, r.y), d0: wsD0(), xw: sc.xw, b: r.b}}) ++ "\\n"
"""
    o, dt = run_axiom(main)
    return draft_of(o, bh), dt


def air(K=4, cols=8, rows=10, ticks=1000, ca=2, g=128, start_row=0):
    """One air packet at start_row (rows or more: above the water). Logs [air y, top water y]."""
    ac = cols // 2
    main = f"""
main =
  walls = wsWalls({cols}, {rows + 8});
  ps = walls ++ [{{ph: 0, x: wsAt({ac}), y: wsAt({start_row})}}] ++
       [{{ph: 1, x: wsAt(c), y: wsAt(r)}} | r <- 0..{rows - 1}, c <- 0..{cols - 1}, r != {start_row} or c != {ac}];
  sc = wsSceneP(ps, 0, {ca}, {g}, 400000);
  ai = len(walls); n = len(sc.ph);
  r = fold({{st: wsStart(sc), log: []}}, 1..{ticks}, (a, t) -> (s = wsTick(sc, {K}, a.st);
          {{st: s, log: a.log ++ [[s.y[ai], fold(0, ai + 1..n - 1, (m, i) -> s.y[i as N] > m ? true -> s.y[i as N] | false -> m)]]}}));
  >Out enc(Json, {{log: r.log, b: r.st.b}}) ++ "\\n"
"""
    o, dt = run_axiom(main)
    log = o["log"]
    hit = next((t + 1 for t, (a, w) in enumerate(log) if a >= w), None)
    return {"hit": hit, "final": log[-1], "max": max(a for a, _ in log), "secs": dt}


def invariance(K=4, cols=24, rows=10, bw=8, bh=6, ticks=600, after=300):
    """Settle the wood scene with C = 1, then continue the same state with C = 0, 0.5 and 1. If the
    rest state does not depend on inertia, the block stays where it is."""
    c0 = (cols - bw) // 2
    ps = f"wsWalls({cols}, {rows + bh + 4}) ++ wsBlock(1, 0, 0, {cols}, {rows}) ++ wsBlock(2, {c0}, {rows}, {bw}, {bh})"
    main = f"""
wsCom(sc, s) = (w = [s.y[i] | i <- 0..len(sc.ph) - 1, sc.ph[i] == 2]; sum(w) // len(w))
wsGo(ps, s0, ca:N) =
  sc = {scene("ps", 0, "ca")};
  r = fold({{st: s0, m: 0}}, 1..{after}, (z, t) -> (s = wsTick(sc, {K}, z.st);
          {{st: s, m: (c = wsAbs(wsCom(sc, s) - wsCom(sc, s0)); c > z.m ? true -> c | false -> z.m)}}));
  {{end: wsCom(sc, r.st) - wsCom(sc, s0), most: r.m, b: r.st.b}}
main =
  ps = {ps};
  sc = {scene("ps", 0, 2)};
  s0 = fold(wsStart(sc), 1..{ticks}, (s, t) -> wsTick(sc, {K}, s));
  >Out enc(Json, [wsGo(ps, s0, 0), wsGo(ps, s0, 1), wsGo(ps, s0, 2)]) ++ "\\n"
"""
    o, dt = run_axiom(main)
    return {ca: {"end": r["end"] / S, "most": r["most"] / S} for ca, r in zip((0, 1, 2), o)}


def drift(K=4, cols=20, rows=8, ticks=1000):
    """The same pool with sleep on and off: macroscopic outcome and residual motion."""
    ps = f"wsWalls({cols}, {rows + 6}) ++ wsBlock(1, 0, 0, {cols}, {rows})"
    out = {}
    for name, zz in (("sleep", "wsRest()"), ("no sleep", 0)):
        main = f"""
main =
  sc = {scene(ps, zz)};
  a = fold(wsStart(sc), 1..{ticks - 500}, (s, t) -> wsTick(sc, {K}, s));
  b = fold({{st: a, m: 0}}, 1..500, (z, t) -> (s = wsTick(sc, {K}, z.st); {{st: s, m: s.moved > z.m ? true -> s.moved | false -> z.m}}));
  >Out enc(Json, {{ph: sc.ph, x0: a.x, y0: a.y, x: b.st.x, y: b.st.y, last: b.m, d: wsDensity(sc, b.st.x, b.st.y), d0: wsD0(),
                   b: b.st.b}}) ++ "\\n"
"""
        o, dt = run_axiom(main)
        ph, x, y, d = o["ph"], o["x"], o["y"], o["d"]
        water = [i for i, p in enumerate(ph) if p == 1]
        surf = surface(ph, x, y)
        disp = [abs(o["x"][i] - o["x0"][i]) + abs(o["y"][i] - o["y0"][i]) for i in water]
        out[name] = {"area": water_area(ph, d, o["d0"]) / (len(water) * S * S),
                     "mean_d": sum(d[i] for i in water) / len(water) / o["d0"],
                     "surf_mean": sum(surf.values()) / len(surf), "surf_range": max(surf.values()) - min(surf.values()),
                     "com_y": sum(y[i] for i in water) / len(water) / S,
                     "moved500_mean": sum(disp) / len(disp) / S, "moved500_max": max(disp) / S,
                     "last_tick_max": o["last"] / S, "secs": dt}
    return out


def locality(K=4, cols=40, rows=6, after=400):
    """Two separated disturbances in a sleeping pool: a downward push on the surface at the left end,
    then (after the pool sleeps again) at the right end. Logs awake count, awake x-extent and steps."""
    ps = f"wsWalls({cols}, {rows + 6}) ++ wsBlock(1, 0, 0, {cols}, {rows})"
    main = f"""
wsKick(sc, z, hit:Seq[I]) =
  n = len(sc.ph);
  {{x: z.x, y: z.y, u: z.u, v: [hit[i] == 1 ? true -> 0 - 1024 | false -> z.v[i] | i <- 0..n - 1], l: z.l,
    rest: [hit[i] == 1 ? true -> 0 | false -> z.rest[i] | i <- 0..n - 1], nc: z.nc, awake: sum(hit), moved: 0, pairs: 0, inval: 0, b: z.b}}
wsHit(sc, z, c0:I) =
  n = len(sc.ph);
  top = fold(0, 0..n - 1, (m, i) -> sc.ph[i] == 1 and z.y[i] > m ? true -> z.y[i] | false -> m);
  [sc.ph[i] == 1 and z.y[i] >= top - 2048 and z.x[i] >= wsAt(c0) - 2048 and z.x[i] < wsAt(c0 + 3) - 2048 ? true -> 1 | false -> 0
   | i <- 0..n - 1]
wsWatch(sc, k:N, z0, t:N) =
  n = len(sc.ph); tr = sc.zz;
  fold({{st: z0, log: []}}, 1..t, (a, i) -> (
    c = cost(() -> wsTick(sc, k, a.st)); s = c.value;
    xs = [s.x[j] | j <- 0..n - 1, sc.ph[j] != 3, s.rest[j] < tr];
    {{st: s, log: a.log ++ [[s.awake, s.pairs, c.steps, fold(0, xs, (m, v) -> v > m ? true -> v | false -> m),
                            fold(1000000000, xs, (m, v) -> v < m ? true -> v | false -> m)]]}}))
main =
  sc = {scene(ps)};
  n = len(sc.ph);
  all = [sc.ph[i] == 3 ? true -> 0 | false -> 1 | i <- 0..n - 1];
  s0 = cost(() -> wsSettle(sc, {K}, wsStart(sc), 3000));
  z = s0.value.st;
  idle = cost(() -> fold(z, 1..100, (s, t) -> wsTick(sc, {K}, s)));
  grid = cost(() -> wsNb(sc, [0 | i <- 0..n - 1], z.x, z.y));
  full = cost(() -> wsNb(sc, all, z.x, z.y));
  a = wsWatch(sc, {K}, wsKick(sc, z, wsHit(sc, z, 1)), {after});
  b = wsWatch(sc, {K}, wsKick(sc, a.st, wsHit(sc, a.st, {cols - 4})), {after});
  # Reference: the same pool and pushes with sleep off.
  rf = {scene(ps, 0)};
  r0 = fold(wsStart(rf), 1..s0.value.t, (s, t) -> wsTick(rf, {K}, s));
  r1 = fold(wsKick(rf, r0, wsHit(rf, r0, 1)), 1..{after}, (s, t) -> wsTick(rf, {K}, s));
  r2 = fold(wsKick(rf, r1, wsHit(rf, r1, {cols - 4})), 1..{after}, (s, t) -> wsTick(rf, {K}, s));
  >Out enc(Json, {{t: s0.value.t, settle_steps: s0.steps, idle_steps: idle.steps, grid_steps: grid.steps, nb_steps: full.steps,
                   left: a.log, right: b.log, b: b.st.b, xw: sc.xw, ph: sc.ph,
                   x: b.st.x, y: b.st.y, d: wsDensity(sc, b.st.x, b.st.y), rx: r2.x, ry: r2.y, rd: wsDensity(rf, r2.x, r2.y), d0: wsD0()}}) ++ "\\n"
"""
    o, dt = run_axiom(main)
    o["secs"] = dt
    return o


def drop(K=4, cols=20, rows=8, bw=6, bh=3, after=1000):
    c0 = (cols - bw) // 2
    main = f"""
main =
  ps = wsWalls({cols}, {rows + bh + 6}) ++ wsBlock(1, 0, 0, {cols}, {rows});
  sa = wsScene(ps);
  a = wsSettle(sa, {K}, wsStart(sa), 3000);
  z = a.st;
  wood = wsBlock(2, {c0}, {rows + 2}, {bw}, {bh});
  sb = wsScene(ps ++ wood);
  s0 = wsStart(sb);
  m = len(ps);
  st = {{x: z.x ++ [s0.x[(m + i) as N] | i <- 0..len(wood) - 1], y: z.y ++ [s0.y[(m + i) as N] | i <- 0..len(wood) - 1],
        u: z.u ++ [0 | w <- wood], v: z.v ++ [0 | w <- wood], l: z.l ++ [0 | w <- wood],
        rest: z.rest ++ [0 | w <- wood], nc: z.nc ++ [0 | w <- wood], awake: len(wood), moved: 0, pairs: 0, inval: 0, b: z.b}};
  b = fold({{st: st, log: []}}, 1..{after}, (q, t) -> (s = wsTick(sb, {K}, q.st); {{st: s, log: q.log ++ [[s.awake, s.pairs, s.inval]]}}));
  >Out enc(Json, {{ph: sb.ph, t: a.t, x: b.st.x, y: b.st.y, log: b.log, d: wsDensity(sb, b.st.x, b.st.y), d0: wsD0(), xw: sb.xw,
                   b: b.st.b}}) ++ "\\n"
"""
    return run_axiom(main)


def native_vs_interp(K=4):
    """Wall time of one program on the interpreter and with the native backend (same output)."""
    main = f"""
main =
  sc = wsSceneZ(wsWalls(6, 16) ++ wsBlock(1, 0, 0, 6, 12), 0);
  r = fold(wsStart(sc), 1..200, (a, t) -> wsTick(sc, {K}, a));
  >Out enc(Json, {{x: r.x, y: r.y}}) ++ "\\n"
"""
    src = (HERE / "solver.axc").read_text(encoding="utf-8") + "\n" + main
    with tempfile.TemporaryDirectory(prefix="water-n-") as tmp:
        t = Path(tmp)
        (t / "r.axc").write_text(src, encoding="utf-8")
        subprocess.run([sys.executable, str(ROOT / "compiler/axc.py"), str(t / "r.axc"), "-o", str(t / "r.axiom")], check=True)
        t0 = time.time()
        a = subprocess.run([str(ROOT / "axiom_adapter/axiom-host"), str(t / "r.axiom")], capture_output=True, text=True, check=True).stdout
        ti = time.time() - t0
        rep = subprocess.run([sys.executable, str(ROOT / "compiler/axnative.py"), str(t / "r.axiom"), "-o", str(t / "r.so"), "--report"],
                             capture_output=True, text=True, check=True).stdout
        t0 = time.time()
        b = subprocess.run([str(ROOT / "axiom_adapter/axiom-host"), "--native", str(t / "r.so"), str(t / "r.axiom")],
                           capture_output=True, text=True, check=True).stdout
        tn = time.time() - t0
    m = re.search(r"(\d+) of (\d+) functions native", rep)
    return {"interp": ti, "native": tn, "same": a == b, "native_fns": m.group(0) if m else "?"}


# ---- main ---------------------------------------------------------------------------------------
def main():
    quick = "--quick" in sys.argv
    jobs = int(sys.argv[sys.argv.index("--jobs") + 1]) if "--jobs" in sys.argv else 4
    ks = [2, 4] if quick else [1, 2, 4, 8]
    pool = ThreadPoolExecutor(jobs)
    sub = pool.submit
    f_col = [sub(column, K) for K in ks]
    f_am = {ca: (sub(air, ca=ca, ticks=2000), sub(air, ca=ca, start_row=2), sub(wood, ca=ca)) for ca in (0, 1, 2)}
    f_inv = sub(invariance)
    f_dt = (sub(wood, g=32, ticks=1200), sub(air, g=32, ticks=2000, start_row=2))
    f_out = sub(air, start_row=13, ticks=400)
    f_den = {mw: sub(wood, mw=mw) for mw in ([400000] if quick else [200000, 400000, 600000, 800000])}
    f_k8 = sub(wood, K=8)
    f_drift = sub(drift)
    f_loc = sub(locality)
    f_drop = sub(drop)

    print("== column (6 x 12 water), per K rounds ==")
    print(f"{'K':>3} {'asleep at':>9} {'still 1000':>10} {'top compr.':>10} {'bottom/2nd-top d':>16} {'mean d/d0':>9} "
          f"{'area/nominal':>12} {'surface range':>13}")
    for f in f_col:
        r = f.result()
        print(f"{r['K']:>3} {r['sleep_tick']:>9} {str(r['still']):>10} {100 * r['compression']:>9.2f}% {r['ratio']:>16.4f} "
              f"{r['mean_d']:>9.4f} {r['area']:>12.4f} {r['surf_range']:>10.3f} sp")
        check(f"column K={r['K']} sleeps and stays still for 1000 ticks (B1)", r["still"], f"asleep at tick {r['sleep_tick']}")
        if r["K"] >= 4:
            check(f"column K={r['K']} bottom/top density <= 1.05, area within 3%, surface range <= 1 spacing (B2)",
                  r["ratio"] <= 1.05 and abs(r["area"] - 1) <= 0.03 and r["surf_range"] <= 1,
                  f"{r['ratio']:.4f}, {r['area']:.4f}, {r['surf_range']:.3f}")

    print("== added-mass coefficient: one air packet in 8 x 10 water (from the floor, 2000 ticks; from row 2, 1000 ticks) ==")
    drafts = {}
    for ca, (fa, f2, fw) in f_am.items():
        a, a2, (dr, _) = fa.result(), f2.result(), fw.result()
        drafts[ca] = dr
        print(f"  C = {ca / 2:.1f}: from the floor reaches the surface at tick {a['hit']}, from row 2 at tick {a2['hit']}; "
              f"highest {max(a['max'], a2['max']) / S:.1f} sp (top water {a['final'][1] / S:.1f}); 400 g/L wood draft {dr:.3f}")
        if ca > 0:
            check(f"C={ca / 2:.1f}: air rises to the surface from the floor and from row 2, and is not flung (< 2 sp above the water)",
                  a["hit"] is not None and a2["hit"] is not None and max(a["max"], a2["max"]) <= a["final"][1] + 2 * S,
                  f"ticks {a['hit']} and {a2['hit']}")
        else:
            print("  (C = 0 is the bare 1:837 mass ratio, reported for comparison)")
    print("  wood drafts by C: " + ", ".join(f"C={c / 2:.1f}: {d:.3f}" for c, d in drafts.items())
          + " (separate runs; a draft reading is good to about +-0.03)")
    inv = f_inv.result()
    for ca, r in inv.items():
        print(f"  settled with C = 1, continued 300 ticks with C = {ca / 2:.1f}: block moved {r['end']:+.4f} sp "
              f"(at most {r['most']:.4f})")
    check("equilibrium does not depend on C: a block settled with C = 1 stays within 0.05 sp when C changes",
          all(abs(r["most"]) <= 0.05 for r in inv.values()), ", ".join(f"{r['most']:.4f}" for r in inv.values()))

    print("== time step: g = 32 per tick (half the step, twice the ticks) against g = 128 ==")
    (dr32, _), a32 = f_dt[0].result(), f_dt[1].result()
    a128 = f_am[2][1].result()
    check("draft at half step within 0.03 of full step", abs(dr32 - drafts[2]) <= 0.03, f"{dr32:.3f} vs {drafts[2]:.3f}")
    print(f"  air from row 2: full step reaches the surface at t = {a128['hit']}; half step at tick {a32['hit']} = "
          f"t = {a32['hit'] / 2 if a32['hit'] else None} (viscosity and the warm-start share act per tick, not per unit of time)")

    print("== air packet released 3 spacings above the water ==")
    o = f_out.result()
    check("air outside water falls back and rests at the surface, never flung", o["max"] <= 14 * S + 2048
          and abs(o["final"][0] - o["final"][1]) <= 2 * S,
          f"highest {o['max'] / S:.1f} sp, final {o['final'][0] / S:.1f} sp, top water {o['final'][1] / S:.1f} sp")

    print("== density sweep (K = 4) ==")
    for mw, f in f_den.items():
        dr, _ = f.result()
        want = mw / WATER
        check(f"wood {mw // 1000} g/L draft within 0.05 of {want:.3f}", abs(dr - want) <= 0.05, f"{dr:.3f}")
    dr8, _ = f_k8.result()
    check("wood 400 g/L at K = 8 within 0.05 of 0.390", abs(dr8 - 0.390) <= 0.05, f"{dr8:.3f}")

    print("== 20 x 8 pool over 1000 ticks, sleep on vs off ==")
    dd = f_drift.result()
    for name, r in dd.items():
        print(f"  {name:>8}: area/nominal {r['area']:.4f}, mean d/d0 {r['mean_d']:.4f}, surface {r['surf_mean']:.3f} sp "
              f"(range {r['surf_range']:.3f}), water COM y {r['com_y']:.3f} sp; last 500 ticks moved mean {r['moved500_mean']:.4f} "
              f"max {r['moved500_max']:.4f} sp, max per tick at the end {r['last_tick_max']:.4f} sp")
    a, b = dd["sleep"], dd["no sleep"]
    check("sleep does not change the macroscopic outcome (area 0.5 %, surface 0.05 sp, COM 0.05 sp)",
          abs(a["area"] - b["area"]) <= 0.005 and abs(a["surf_mean"] - b["surf_mean"]) <= 0.05 and abs(a["com_y"] - b["com_y"]) <= 0.05,
          f"area {a['area']:.4f}/{b['area']:.4f}, surface {a['surf_mean']:.3f}/{b['surf_mean']:.3f}, COM {a['com_y']:.3f}/{b['com_y']:.3f}")

    print("== locality: 40 x 6 pool, a push on the surface at the left end, then at the right end ==")
    o = f_loc.result()
    width = o["xw"] / S
    for side in ("left", "right"):
        log = o[side]
        awake = [e for e in log if e[0] > 0]
        peak = max(e[0] for e in log)
        lo = min(e[4] for e in awake) / S
        hi = max(e[3] for e in awake) / S
        back = next((t + 1 for t, e in enumerate(log) if e[0] == 0), None)
        steps = [e[2] for e in awake]
        print(f"  {side}: up to {peak} of 240 awake, awake packets spanned x = {lo:.1f} .. {hi:.1f} of {width:.0f} sp, "
              f"asleep again at tick {back}; {sum(steps) / len(steps):,.0f} steps per awake tick")
        check(f"{side} push wakes at most a third of the pool and it sleeps again", peak <= 80 and back is not None,
              f"{peak} awake, asleep again at tick {back}")
    ph = o["ph"]
    water = [i for i, p in enumerate(ph) if p == 1]
    sa, sb = surface(ph, o["x"], o["y"]), surface(ph, o["rx"], o["ry"])
    ma, mb = sum(sa.values()) / len(sa), sum(sb.values()) / len(sb)
    aa = water_area(ph, o["d"], o["d0"]) / (len(water) * S * S)
    ab = water_area(ph, o["rd"], o["d0"]) / (len(water) * S * S)
    ca = sum(o["y"][i] for i in water) / len(water) / S
    cb = sum(o["ry"][i] for i in water) / len(water) / S
    check("after both pushes, same outcome as with sleep off (area 0.5 %, surface 0.05 sp, COM 0.05 sp; B3)",
          abs(aa - ab) <= 0.005 and abs(ma - mb) <= 0.05 and abs(ca - cb) <= 0.05,
          f"area {aa:.4f}/{ab:.4f}, surface {ma:.3f}/{mb:.3f}, COM {ca:.3f}/{cb:.3f}")
    settle = o["settle_steps"] / o["t"]
    part = [e[2] for e in o["left"] + o["right"] if e[0] > 0]
    print(f"  steps per tick: all awake (settling, mean) {settle:,.0f}; partly awake (mean) {sum(part) / len(part):,.0f}; "
          f"asleep {o['idle_steps'] / 100:,.1f}")
    print(f"  grid rebuild alone (sort + bins, no neighbour lists): {o['grid_steps']:,} steps; with every packet's list "
          f"{o['nb_steps']:,} steps")
    check("asleep <= 10 % of all-awake steps per tick (B5)", o["idle_steps"] / 100 <= 0.1 * settle,
          f"{o['idle_steps'] / 100:.1f} vs {settle:,.0f}")

    print("== wood block dropped into a sleeping 20 x 8 pool ==")
    o, _ = f_drop.result()
    log = o["log"]
    resleep = next((t + 1 for t, e in enumerate(log) if e[0] == 0), None)
    check("pool sleeps, wakes for the drop and sleeps again", resleep is not None,
          f"pool asleep at tick {o['t']}; after the drop up to {max(e[0] for e in log)} awake, asleep again at tick {resleep}; "
          f"kept pressure reset {sum(e[2] for e in log)} times (neighbour count changed by > 2)")
    print(f"  dropped block draft {draft_of(o, 3):.3f} (3 rows tall: one row is 0.33 of the height)")

    print("== native backend (wall time; the steps above are the C engine's own count) ==")
    n = native_vs_interp()
    print(f"  6 x 12 column, 200 ticks: interpreter {n['interp']:.2f} s, native {n['native']:.2f} s, same output {n['same']}, "
          f"{n['native_fns']}")

    print("== fixed-point bounds: largest magnitude seen in any run ==")
    names = {"c": "density excess c", "den": "D = sum w |grad|^2", "num": "c * 2^36", "dl": "multiplier step",
             "lam": "kept multiplier", "g": "gradient component", "p": "sum (lam V) G", "wp": "w * sum (lam V) G",
             "visc": "viscosity sum"}
    for k, label in names.items():
        v = BOUNDS.get(k, 0)
        print(f"  {label:>22}: {v:>22,}  = 2^{v.bit_length():<2}  ({v / 2 ** 63:.1e} of 2^63)")
    worst = max(BOUNDS.values())
    check("every intermediate stays below 2^62", worst < 2 ** 62, f"largest 2^{worst.bit_length()}")

    print("== source ==")
    src = (HERE / "solver.axc").read_text(encoding="utf-8")
    code = "\n".join(line.split("#")[0] for line in src.splitlines())
    hits = re.findall(r"lift|bubble|buoy|float", code, re.I)
    check("no lift, bubble, buoyancy or float term in solver code", not hits, f"{len(hits)} hits")
    branch = re.findall(r"ph\s*==\s*0|ph\[[^]]*\]\s*==\s*0", code)
    check("no air-only branch (phase 0 never singled out in solver code)", not branch, f"{len(branch)} hits")

    print(f"{len(failures)} failure(s)" if failures else "all passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
