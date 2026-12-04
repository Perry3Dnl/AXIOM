"""Bit-exact parity: the native port (native.axc, ARM64 via direct.py, run in Unicorn) against the
reference solver (solver.axc, PR #110, run on the C engine). TEST CODE ONLY: both sides are AXIOM;
Python builds the scenes, runs both programs and compares every number they return.

python3 core/physics/water/test_native.py          # reduced scenes (a few minutes)
Needs unicorn (as core/native/android/test_direct.py). No APK, no CI job.

Each tick compares x, y, u, v, kept pressure, rest counters, neighbour counts and the tick results
(awake, moved, pairs, invalidated); at the end also the largest-intermediate bounds.
"""
from pathlib import Path
import json
import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "core/native/android"))
from test_direct import Machine, BASE, backend, UC_HOOK_CODE  # noqa: E402

NATIVE = Path(os.environ.get("WN_SRC", HERE / "native.axc")).read_text(encoding="utf-8")
UI = "\nui_init() = 0\nui_frame() = 0\nui_touch(x:I, y:I) = 0\n"

# Scenes: walls (cols, rows), then blocks (phase, c0, r0, w, h) in order; single packets as 1 x 1 blocks.
# zz: sleep after this many quiet ticks (0 never), ca: added mass in halves, g, mw: wood mg.
SCENES = {
    # Settles, falls asleep, then costs nothing: covers group sleep and the asleep tick.
    # At tick 150 (asleep) two surface packets are pushed down: trial wake, then sleep again.
    "column": dict(cols=4, rows=8, blocks=[(1, 0, 0, 4, 5)], zz=24, ca=2, g=128, mw=400000, k=2, ticks=420,
                   kick=(150, [64, 65], -1024)),
    # Air under water, wood dropped on top: added mass, rigid body, warm-start resets, trial wake.
    "mixed": dict(cols=6, rows=11, blocks=[(1, 0, 0, 6, 1), (1, 0, 1, 2, 1), (0, 2, 1, 1, 1), (1, 3, 1, 3, 1),
                                          (1, 0, 2, 6, 4), (2, 2, 8, 2, 2)],
                  zz=24, ca=2, g=128, mw=400000, k=3, ticks=320),
    # No added mass and no sleep: the bare 1:837 air and the never-sleeping path.
    "bare": dict(cols=5, rows=9, blocks=[(1, 0, 0, 5, 1), (0, 2, 1, 1, 1), (1, 0, 1, 2, 1), (1, 3, 1, 2, 1),
                                         (1, 0, 2, 5, 3)],
                 zz=0, ca=0, g=128, mw=400000, k=2, ticks=200),
    # EXPERIMENTAL, not baseline: air on the floor under five rows of water jams in the packing until the
    # exchange rule (a quiet packet under a heavier one trades places with it) lets it up.
    "bubble_swap": dict(swap=1, cols=6, rows=10, blocks=[(1, 0, 0, 2, 1), (0, 2, 0, 1, 1), (1, 3, 0, 3, 1), (1, 0, 1, 6, 5)],
                   zz=24, ca=2, g=128, mw=400000, k=3, ticks=400, rise=4),
}
FIELDS = ["x", "y", "u", "v", "l", "rest", "nc"]
ARRAY = {"x": 2, "y": 3, "u": 4, "v": 5, "l": 6, "rest": 7, "nc": 8}
HEAD = {"awake": 8, "moved": 9, "pairs": 10, "inval": 11}
BOUNDS = ["c", "den", "num", "dl", "lam", "g", "p", "wp", "visc"]


def reference(s):
    """Run solver.axc on the C engine; per-tick state as JSON."""
    ps = " ++ ".join([f"wsWalls({s['cols']}, {s['rows']})"] + [f"wsBlock({p}, {c}, {r}, {w}, {h})" for p, c, r, w, h in s["blocks"]])
    kt, hit, vy = s.get("kick", (0, [], 0))
    main = f"""
wsKick(z) =
  hit = [{" or ".join(f"i == {i}" for i in hit) or "false"} ? true -> 1 | false -> 0 | i <- 0..len(z.x) - 1];
  {{x: z.x, y: z.y, u: z.u, v: [hit[i] == 1 ? true -> {vy} | false -> z.v[i] | i <- 0..len(z.x) - 1], l: z.l,
    rest: [hit[i] == 1 ? true -> 0 | false -> z.rest[i] | i <- 0..len(z.x) - 1], nc: z.nc, awake: z.awake + sum(hit),
    moved: z.moved, pairs: z.pairs, inval: z.inval, b: z.b}}
main =
  sc = wsSceneP({ps}, {s['zz']}, {s['ca']}, {s['g']}, {s['mw']});
  r = fold({{st: wsStart(sc), log: []}}, 1..{s['ticks']}, (a, t) -> (q = {"wsTickSwap" if s.get("swap") else "wsTick"}(sc, {s['k']}, t == {kt} ? true -> wsKick(a.st) | false -> a.st);
          {{st: q, log: a.log ++ [{{x: q.x, y: q.y, u: q.u, v: q.v, l: q.l, rest: q.rest, nc: q.nc, awake: q.awake,
                                   moved: q.moved, pairs: q.pairs, inval: q.inval}}]}}));
  >Out enc(Json, {{ph: sc.ph, log: r.log, b: r.st.b}}) ++ "\\n"
"""
    src = (HERE / "solver.axc").read_text(encoding="utf-8") + "\n" + main
    with tempfile.TemporaryDirectory(prefix="water-native-") as tmp:
        axc, binary = Path(tmp) / "run.axc", Path(tmp) / "run.axiom"
        axc.write_text(src, encoding="utf-8")
        subprocess.run([sys.executable, str(ROOT / "compiler/axc.py"), str(axc), "-o", str(binary)], check=True, timeout=300)
        r = subprocess.run([str(ROOT / "axiom_adapter/axiom-host"), str(binary)], check=True, capture_output=True,
                           text=True, timeout=3600)
    return json.loads(r.stdout)


_MACHINE = None


def machine():
    """One compiled image for all scenes (each scene resets the buffer header and rewrites every array)."""
    global _MACHINE
    if _MACHINE is None:
        # The layout size is a source constant (wnWords); compile with room for it, then check.
        backend.BUFFER_WORDS = 400000
        m = Machine(NATIVE + UI)
        m.uc.hook_del(m.code_hook)   # only the return sentinel and platform stubs need Python
        m.uc.hook_add(UC_HOOK_CODE, m.step, begin=0x4000000, end=0x4000000)
        m.uc.hook_add(UC_HOOK_CODE, m.step, begin=0x5000000, end=0x5000fff)
        words = m.call("axiom:wnWords")
        assert words <= backend.BUFFER_WORDS, words
        m.words = words
        _MACHINE = m
    return _MACHINE


def words(m, at, n):
    return list(struct.unpack("<" + "q" * n, m.uc.mem_read(BASE + m.c.labels["buffer"] + 8 * at, 8 * n)))


def native(s, budget=4_000_000_000):
    m = machine()
    cap = m.call("axiom:wnCap")
    call = lambda name, *a: (m.call("axiom:" + name, *a, limit=budget), m.fault)[1]
    assert not call("wnReset")
    assert not call("wnWalls", s["cols"], s["rows"])
    for b in s["blocks"]:
        assert not call("wnBlock", *b)
    assert not call("wnFinish", s["zz"], s["ca"], s["g"], s["mw"])
    assert not call("wnSwapRule", s.get("swap", 0))
    n = words(m, 0, 1)[0]
    assert n < cap
    log, secs = [], []
    kt, hit, vy = s.get("kick", (0, [], 0))
    for t in range(s["ticks"]):
        if t + 1 == kt:
            for i in hit:
                assert not call("wnKick", i, vy)
        t0 = time.perf_counter()
        assert not call("wnTick", s["k"]), f"native fault at tick {t + 1}"
        secs.append(time.perf_counter() - t0)
        head = words(m, 0, 64)
        assert head[13] == 0, f"neighbour list overflow at tick {t + 1}"
        e = {f: words(m, 64 + a * cap, n) for f, a in ARRAY.items()}
        e.update({f: head[k] for f, k in HEAD.items()})
        log.append(e)
    head = words(m, 0, 64)
    ph = words(m, 64, n)
    return {"ph": ph, "log": log, "b": dict(zip(BOUNDS, head[20:29])), "secs": secs}


class Parity(unittest.TestCase):
    pass


def make(name, s):
    def test(self):
        t0 = time.time()
        ref = reference(s)
        t1 = time.time()
        got = native(s)
        t2 = time.time()
        self.assertEqual(got["ph"], ref["ph"])
        for t, (a, b) in enumerate(zip(ref["log"], got["log"])):
            for f in FIELDS + list(HEAD):
                if a[f] != b[f]:
                    diff = [i for i in range(len(a[f])) if a[f][i] != b[f][i]] if isinstance(a[f], list) else None
                    self.fail(f"{name}: tick {t + 1}, field {f} differs (packets {diff[:8] if diff else ''}): "
                              f"{a[f] if diff is None else [a[f][i] for i in diff[:4]]} vs "
                              f"{b[f] if diff is None else [b[f][i] for i in diff[:4]]}")
        self.assertEqual(len(ref["log"]), len(got["log"]))
        self.assertEqual({k: ref["b"][k] for k in BOUNDS}, got["b"], name + ": bounds")
        last = ref["log"][-1]
        asleep = next((t + 1 for t, e in enumerate(ref["log"]) if e["awake"] == 0), None)
        if "kick" in s:
            kt = s["kick"][0]
            woke = max(e["awake"] for e in ref["log"][kt - 1:])
            again = next((t + 1 for t, e in enumerate(ref["log"]) if t + 1 > kt and e["awake"] == 0), None)
            self.assertTrue(asleep < kt and woke > len(s["kick"][1]) and again, name + ": kick must wake neighbours, then sleep")
            print(f"\n  {name}: pushed at tick {kt}, up to {woke} awake, asleep again at tick {again}", end="")
        if "rise" in s:
            air = ref["ph"].index(0)
            y0, y1 = ref["log"][0]["y"][air] / 4096, last["y"][air] / 4096
            self.assertGreater(y1 - y0, s["rise"], name + ": the air must get out from under the water")
            print(f"\n  {name}: air from {y0:.2f} to {y1:.2f} spacings", end="")
        print(f"\n  {name}: {len(ref['ph'])} packets, {s['ticks']} ticks bit-identical; asleep from tick {asleep}; "
              f"final awake {last['awake']}; reference {t1 - t0:.1f} s, native (emulated) {t2 - t1:.1f} s", flush=True)
    return test


for _name, _s in SCENES.items():
    setattr(Parity, "test_" + _name, make(_name, _s))

if __name__ == "__main__":
    unittest.main(verbosity=2)
