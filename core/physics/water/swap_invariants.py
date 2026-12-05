"""EXPERIMENTAL exchange rule (wsTickSwap in solver.axc): physical checks before it can become the baseline.
TEST CODE ONLY: the physics runs as AXIOM on the C engine; Python builds scenes and checks the log.

python3 core/physics/water/swap_invariants.py      # about 10 minutes

Every awake tick the reference state before the exchange (wsTickAwake) and after it (wsExchange) is logged
when they differ, and these are checked at every swap:
- displacement: the set of occupied positions is the same (so the density field is unchanged)
- pressure: every position keeps its kept pressure and neighbour count
- momentum: every packet keeps its velocity, so the total momentum is unchanged
- energy: kinetic energy is unchanged and potential energy only goes down (a heavier packet goes down)
- segregation: only a lighter fluid packet under a heavier one ever swaps; never wood, never like with like
Scenes without trapped light fluid must give exactly wsTick's result. Bubbles at several depths and two
resolutions must leave the water.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
S = 4096
MASS = {0: 1225, 1: 1025000}


def run(cols, rows, blocks, ticks, swap=True, zz=24, k=4):
    ps = " ++ ".join([f"wsWalls({cols}, {rows})"] + [f"wsBlock({p}, {c}, {r}, {w}, {h})" for p, c, r, w, h in blocks])
    if swap:
        step = """a.st.awake == 0 ? true -> {st: wsTick(sc, K, a.st), sw: a.sw} | false -> (
            p = wsTickAwake(sc, K, a.st); q = wsExchange(sc, p);
            {st: q, sw: p.x == q.x and p.y == q.y ? true -> a.sw | false -> a.sw ++ [{t: t, p: p, q: q}]})"""
    else:
        step = "{st: wsTick(sc, K, a.st), sw: a.sw}"
    sw = """[{t: e.t, px: e.p.x, py: e.p.y, pu: e.p.u, pv: e.p.v, pl: e.p.l, pn: e.p.nc,
       qx: e.q.x, qy: e.q.y, qu: e.q.u, qv: e.q.v, ql: e.q.l, qn: e.q.nc} | e <- r.sw]""" if swap else "[0 | e <- 0..0 - 1]"
    main = f"""
main =
  sc = wsSceneP({ps}, {zz}, 2, 128, 400000);
  r = fold({{st: wsStart(sc), sw: {"[]" if swap else "[0 | e <- 0..0 - 1]"}}}, 1..{ticks}, (a, t) -> {step.replace("K", str(k))});
  >Out enc(Json, {{ph: sc.ph, y0: sc.y0, end: r.st, sw: {sw}}}) ++ "\\n"
"""
    src = (HERE / "solver.axc").read_text(encoding="utf-8") + "\n" + main
    with tempfile.TemporaryDirectory() as d:
        a, b = Path(d) / "s.axc", Path(d) / "s.axiom"
        a.write_text(src)
        subprocess.run([sys.executable, str(ROOT / "compiler/axc.py"), str(a), "-o", str(b)], check=True, timeout=300)
        out = subprocess.run([str(ROOT / "axiom_adapter/axiom-host"), str(b)], check=True, capture_output=True,
                             text=True, timeout=1800).stdout
    return json.loads(out)


def pool(cols, depth, air):
    """Water `depth` rows deep in a box `cols` wide; air packets at (c, r) cells."""
    blocks = []
    for r in range(depth):
        cs = sorted(c for c, rr in air if rr == r)
        c0 = 0
        for c in cs:
            if c > c0:
                blocks.append((1, c0, r, c - c0, 1))
            blocks.append((0, c, r, 1, 1))
            c0 = c + 1
        if c0 < cols:
            blocks.append((1, c0, r, cols - c0, 1))
    return blocks


class Exchange(unittest.TestCase):
    def check_swaps(self, r):
        ph = r["ph"]
        for e in r["sw"]:
            n = len(ph)
            moved = [i for i in range(n) if (e["px"][i], e["py"][i]) != (e["qx"][i], e["qy"][i])]
            self.assertTrue(moved)
            # displacement and pressure: the same (position, kept pressure, neighbour count) set
            before = sorted(zip(e["px"], e["py"], e["pl"], e["pn"]))
            after = sorted(zip(e["qx"], e["qy"], e["ql"], e["qn"]))
            self.assertEqual(before, after, f"tick {e['t']}: occupied positions or their pressure changed")
            # momentum and kinetic energy: velocities stay with the packets
            self.assertEqual((e["pu"], e["pv"]), (e["qu"], e["qv"]), f"tick {e['t']}: a velocity changed")
            # segregation: only fluid, the lighter one goes up
            for i in moved:
                self.assertIn(ph[i], MASS, f"tick {e['t']}: packet {i} of phase {ph[i]} swapped")
            pe = sum(MASS[ph[i]] * (e["qy"][i] - e["py"][i]) for i in moved)
            self.assertLess(pe, 0, f"tick {e['t']}: potential energy rose")
        return len(r["sw"])

    def test_no_trapped_air_is_unchanged(self):
        for name, cols, rows, blocks in (
                ("water", 10, 12, [(1, 0, 0, 10, 8)]),
                ("water and wood", 10, 14, [(1, 0, 0, 10, 8), (2, 4, 10, 3, 2)]),
                ("air on top", 10, 14, [(1, 0, 0, 10, 6), (0, 0, 6, 10, 2)])):
            a, b = run(cols, rows, blocks, 300, swap=True), run(cols, rows, blocks, 300, swap=False)
            self.assertEqual(a["sw"], [], name)
            self.assertEqual(a["end"], b["end"], name)
            print(f"\n  {name}: no swap in 300 ticks, identical to the baseline", end="")

    def test_bubbles_leave_the_water(self):
        # (name, cols, water depth, air cells, extra blocks, sleep after, K). "phone" is the Buoyancy Lab
        # scene where the bubble jammed on Perry's phone: a 4 x 2 wood block dropped on the pool.
        cases = [("10 wide, floor", 10, 6, [(4, 0)], [], 24, 4), ("10 wide, mid", 10, 6, [(4, 3)], [], 24, 4),
                 ("20 wide, floor", 20, 12, [(9, 0)], [], 24, 4), ("20 wide, mid", 20, 12, [(9, 6)], [], 24, 4),
                 ("20 wide, 2 x 2", 20, 12, [(9, 2), (10, 2), (9, 3), (10, 3)], [], 24, 4),
                 ("6 wide, floor, K = 3", 6, 6, [(2, 0)], [], 24, 3),
                 ("phone, sleep off", 20, 12, [(9, 2)], [(2, 8, 15, 4, 2)], 0, 4),
                 ("phone, sleep on", 20, 12, [(9, 2)], [(2, 8, 15, 4, 2)], 24, 4)]
        for name, cols, depth, air, extra, zz, k in cases:
            blocks = pool(cols, depth, air) + extra
            r = run(cols, depth + 14, blocks, 1000, zz=zz, k=k)
            base = run(cols, depth + 14, blocks, 1000, swap=False, zz=zz, k=k)
            n = self.check_swaps(r)
            ids = [i for i, p in enumerate(r["ph"]) if p == 0]
            end = r["end"]
            water_top = sorted(end["y"][i] for i, p in enumerate(r["ph"]) if p == 1)[-cols // 2] / S
            low = min(end["y"][i] for i in ids) / S
            was = min(base["end"]["y"][i] for i in ids) / S
            print(f"\n  {name}: {n} swap ticks; air from {min(r['y0'][i] for i in ids) / S:.2f} to {low:.2f} sp "
                  f"(without the swap {was:.2f}; water top {water_top:.2f}), awake at the end {end['awake']}", end="")
            self.assertGreater(low, water_top - 1.0, name + ": air still under the water")

if __name__ == "__main__":
    unittest.main(verbosity=2)
