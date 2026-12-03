"""Checks the water solver prototype (solver.axc). TEST CODE ONLY: every position is computed by AXIOM.

Run: python3 core/physics/water/verify.py [--quick]
Python builds the scene calls, runs the compiled program on the C engine and measures the
positions AXIOM returns. It never moves a packet itself.

Tests (targets from the PR 15 discussion, B1-B5):
  column   a water column settles, sleeps, then 1000 more ticks change nothing (B1);
           compression and bottom/top density ratio against K, and creep with sleep off (B2)
  wood     a wood block (400 g per litre packet against water 1025) floats at draft 0.39 +- 0.05 (B4)
  air      one air packet released on the floor reaches the surface (B4)
  drop     a wood block dropped into a sleeping pool wakes it, floats, and the pool sleeps again (B3)
  cost     ms per tick of a sleeping pool against the same pool awake (B5)
  source   no lift, bubble or buoyancy term in the solver (B4)
"""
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


def run_axiom(main_src, timeout=1800):
    src = (HERE / "solver.axc").read_text(encoding="utf-8") + "\n" + main_src
    with tempfile.TemporaryDirectory(prefix="water-") as tmp:
        axc, binary = Path(tmp) / "run.axc", Path(tmp) / "run.axiom"
        axc.write_text(src, encoding="utf-8")
        subprocess.run([sys.executable, str(ROOT / "compiler/axc.py"), str(axc), "-o", str(binary)],
                       check=True, timeout=120)
        t0 = time.time()
        r = subprocess.run([str(ROOT / "axiom_adapter/axiom-host"), str(binary)],
                           check=True, capture_output=True, text=True, timeout=timeout)
        dt = time.time() - t0
    return json.loads(r.stdout), dt


failures = []


def check(name, ok, detail):
    print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}")
    if not ok:
        failures.append(name)


def layers(ph, y, phase, count):
    ys = sorted(v for p, v in zip(ph, y) if p == phase)
    return ys[:count], ys[-count:]


# ---- column -------------------------------------------------------------------------------------
def column(K, cols=6, rows=12, extra=1000, creep_ticks=600):
    main = f"""
main =
  ps = wsWalls({cols}, {rows + 4}) ++ wsBlock(1, 0, 0, {cols}, {rows});
  sc = wsScene(ps);
  a = wsSettle(sc, {K}, wsStart(sc), 3000);
  b = fold(a.st, 1..{extra}, (s, t) -> wsTick(sc, {K}, s));
  nz = wsSceneZ(ps, 0);
  c = fold({{st: wsStart(nz), m: 0}}, 1..{creep_ticks}, (z, t) -> (s = wsTick(nz, {K}, z.st);
          {{st: s, m: t > {creep_ticks - 100} and s.moved > z.m ? true -> s.moved | false -> z.m}}));
  >Out enc(Json, {{ph: sc.ph, t: a.t, x: a.st.x, y: a.st.y, x2: b.x, y2: b.y, pairs2: b.pairs, awake2: b.awake,
                   d: wsDensity(sc, a.st.x, a.st.y), creep: c.m, d0: wsD0()}}) ++ "\\n"
"""
    o, dt = run_axiom(main)
    ph, y = o["ph"], o["y"]
    bot, top = layers(ph, y, 1, cols)
    comp = 1 - (sum(top) / cols + S // 2) / (S * rows)
    water = [i for i, p in enumerate(ph) if p == 1]
    order = sorted(water, key=lambda i: y[i])
    dbot = sum(o["d"][i] for i in order[:cols]) / cols
    d2 = sum(o["d"][i] for i in order[-2 * cols:-cols]) / cols
    return {"K": K, "sleep_tick": o["t"], "still": o["x"] == o["x2"] and o["y"] == o["y2"] and o["awake2"] == 0,
            "compression": comp, "ratio": dbot / d2, "bottom_density": dbot / o["d0"],
            "creep_units": o["creep"], "secs": dt}


# ---- wood ---------------------------------------------------------------------------------------
def draft_of(ph, x, y, d, d0, bh, xw):
    """Draft as a fraction of block height. The water level away from the block is measured by
    volume, not from the top packets (a free-surface packet's centre is a poor level gauge): the
    packets left and right of the block, each standing for S^2 * d0 / d of area, spread over the
    width they occupy, from the floor at y = 0."""
    wood = [(X, Y) for p, X, Y in zip(ph, x, y) if p == 2]
    bot = min(Y for _, Y in wood) - S // 2
    x0 = min(X for X, _ in wood) - 2 * S
    x1 = max(X for X, _ in wood) + 2 * S
    far = [i for i, p in enumerate(ph) if p == 1 and (x[i] < x0 or x[i] > x1)]
    area = sum(S * S * d0 / d[i] for i in far)
    level = area / (x0 + (xw - x1))
    return (level - bot) / (bh * S)


def wood(K, cols=24, rows=10, bw=8, bh=6, ticks=600):
    c0 = (cols - bw) // 2
    main = f"""
main =
  sc = wsSceneZ(wsWalls({cols}, {rows + bh + 4}) ++ wsBlock(1, 0, 0, {cols}, {rows}) ++ wsBlock(2, {c0}, {rows}, {bw}, {bh}), 0);
  r = fold(wsStart(sc), 1..{ticks}, (s, t) -> wsTick(sc, {K}, s));
  >Out enc(Json, {{ph: sc.ph, x: r.x, y: r.y, d: wsDensity(sc, r.x, r.y), d0: wsD0(), xw: sc.xw}}) ++ "\\n"
"""
    o, dt = run_axiom(main)
    return draft_of(o["ph"], o["x"], o["y"], o["d"], o["d0"], bh, o["xw"]), dt


# ---- air ----------------------------------------------------------------------------------------
def air(K, cols=8, rows=10, ticks=1000):
    ac = cols // 2
    main = f"""
main =
  walls = wsWalls({cols}, {rows + 4});
  sc = wsSceneZ(walls ++ [{{ph: 0, x: wsAt({ac}), y: wsAt(0)}}] ++
                [{{ph: 1, x: wsAt(c), y: wsAt(r)}} | r <- 0..{rows - 1}, c <- 0..{cols - 1}, r > 0 or c != {ac}], 0);
  ai = len(walls); n = len(sc.ph);
  r = fold({{st: wsStart(sc), log: []}}, 1..{ticks}, (a, t) -> (s = wsTick(sc, {K}, a.st);
          {{st: s, log: a.log ++ [[s.y[ai], fold(0, ai + 1..n - 1, (m, i) -> s.y[i as N] > m ? true -> s.y[i as N] | false -> m)]]}}));
  >Out enc(Json, r.log) ++ "\\n"
"""
    o, dt = run_axiom(main)
    hit = next((t + 1 for t, (a, w) in enumerate(o) if a >= w), None)
    return hit, o[-1], dt


# ---- drop and cost --------------------------------------------------------------------------------
def drop(K, cols=20, rows=8, bw=6, bh=3, after=1000, idle=0):
    c0 = (cols - bw) // 2
    main = f"""
main =
  ps = wsWalls({cols}, {rows + bh + 6}) ++ wsBlock(1, 0, 0, {cols}, {rows});
  sa = wsScene(ps);
  a = wsSettle(sa, {K}, wsStart(sa), 3000);
  z = fold(a.st, 1..{idle}, (s, t) -> wsTick(sa, {K}, s));
  wood = wsBlock(2, {c0}, {rows + 2}, {bw}, {bh});
  sb = wsScene(ps ++ wood);
  s0 = wsStart(sb);
  m = len(ps);
  st = {{x: z.x ++ [s0.x[(m + i) as N] | i <- 0..len(wood) - 1], y: z.y ++ [s0.y[(m + i) as N] | i <- 0..len(wood) - 1],
        u: z.u ++ [0 | w <- wood], v: z.v ++ [0 | w <- wood], l: z.l ++ [0 | w <- wood],
        rest: z.rest ++ [0 | w <- wood], awake: len(wood), moved: 0, pairs: 0}};
  b = fold({{st: st, log: []}}, 1..{after}, (q, t) -> (s = wsTick(sb, {K}, q.st); {{st: s, log: q.log ++ [[s.awake, s.pairs]]}}));
  >Out enc(Json, {{ph: sb.ph, t: a.t, x: b.st.x, y: b.st.y, log: b.log, d: wsDensity(sb, b.st.x, b.st.y), d0: wsD0(), xw: sb.xw}}) ++ "\\n"
"""
    return run_axiom(main)


def cost(K, cols=20, rows=8, idle=2000):
    main = f"""
main =
  sc = wsScene(wsWalls({cols}, {rows + 6}) ++ wsBlock(1, 0, 0, {cols}, {rows}));
  a = cost(() -> wsSettle(sc, {K}, wsStart(sc), 3000));
  b = cost(() -> fold(a.value.st, 1..{idle}, (s, t) -> wsTick(sc, {K}, s)));
  >Out enc(Json, {{t: a.value.t, awake: a.steps, asleep: b.steps, still: b.value.x == a.value.st.x}}) ++ "\\n"
"""
    o, dt = run_axiom(main)
    o["secs"] = dt
    return o


def main():
    quick = "--quick" in sys.argv
    ks = [2, 4] if quick else [1, 2, 4, 8]

    print("== column (6 x 12 water), per K rounds ==")
    rows = [column(K) for K in ks]
    print(f"{'K':>3} {'sleeps at':>9} {'still 1000':>10} {'compression':>11} {'bottom/2nd-top':>14} {'bottom d/d0':>11} {'creep (no sleep)':>16}")
    for r in rows:
        print(f"{r['K']:>3} {r['sleep_tick']:>9} {str(r['still']):>10} {100 * r['compression']:>10.2f}% "
              f"{r['ratio']:>14.4f} {r['bottom_density']:>11.4f} {r['creep_units'] / S:>13.4f} sp")
    for r in rows:
        check(f"column K={r['K']} sleeps and stays still for 1000 ticks", r["still"], f"asleep at tick {r['sleep_tick']}")
        if r["K"] >= 2:
            check(f"column K={r['K']} bottom/top density ratio <= 1.05", r["ratio"] <= 1.05, f"{r['ratio']:.4f}")

    print("== wood draft (8 x 6 block, 400 g/L, in 24 x 10 water); expected 400/1025 = 0.390 ==")
    for K in ([4] if quick else [4, 8]):
        dr, dt = wood(K)
        check(f"wood draft K={K} within 0.39 +- 0.05", abs(dr - 400 / 1025) <= 0.05, f"draft {dr:.3f} ({dt:.0f} s)")

    print("== air packet released on the floor of 8 x 10 water ==")
    hit, last, dt = air(4)
    check("air reaches the surface", hit is not None, f"at tick {hit}; final air y {last[0] / S:.1f} sp, top water {last[1] / S:.1f} sp ({dt:.0f} s)")

    print("== wood block dropped into a sleeping 20 x 8 pool ==")
    o, dt = drop(4)
    log = o["log"]
    resleep = next((t + 1 for t, (aw, _) in enumerate(log) if aw == 0), None)
    peak = max(aw for aw, _ in log)
    dr = draft_of(o["ph"], o["x"], o["y"], o["d"], o["d0"], 3, o["xw"])
    check("pool sleeps, wakes for the drop and sleeps again", resleep is not None,
          f"pool asleep at tick {o['t']}; after the drop up to {peak} awake, all asleep again at tick {resleep}")
    check("dropped block floats at draft 0.39 +- 0.05 (3 rows tall: +-1/6 per row of resolution)",
          abs(dr - 400 / 1025) <= 0.05, f"draft {dr:.3f}")

    print("== cost: the same 20 x 8 pool awake vs asleep (engine steps, deterministic) ==")
    c = cost(4)
    aw, sl = c["awake"] / c["t"], c["asleep"] / 2000
    check("sleeping pool costs <= 10% of the awake pool per tick", sl <= 0.1 * aw,
          f"awake {aw:,.0f} steps/tick (mean over {c['t']} settling ticks), asleep {sl:,.1f} steps/tick "
          f"({100 * sl / aw:.4f}%); wall time awake {1000 * c['secs'] / c['t']:.1f} ms/tick incl. idle part")

    print("== source ==")
    src = (HERE / "solver.axc").read_text(encoding="utf-8")
    code = "\n".join(line.split("#")[0] for line in src.splitlines())
    hits = re.findall(r"lift|bubble|buoy|float", code, re.I)
    check("no lift, bubble, buoyancy or float term in solver code", not hits, f"{len(hits)} hits")

    print(f"{len(failures)} failure(s)" if failures else "all passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
