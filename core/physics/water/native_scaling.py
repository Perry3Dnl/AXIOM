"""Opt-in cost measurement of the native water port (native.axc): ARM64 instructions per tick, counted
in Unicorn, for pools of growing size. TEST CODE ONLY: Python counts executed instructions, the
physics is the compiled AXIOM. No APK, no CI job.

python3 core/physics/water/native_scaling.py [--ticks 6]
Instruction counts are exact for the emitted code (every instruction is counted); they are not
phone timings.
"""
import argparse
import sys
import time

import test_native as T
from test_native import machine, words, UC_HOOK_CODE  # noqa: F401

POOLS = [(4, 4), (8, 6), (12, 8), (16, 10), (20, 12)]


def count(m, name, *args):
    n = [0]
    # Every instruction is counted: Unicorn's block hook under-counts chained blocks.
    h = m.uc.hook_add(UC_HOOK_CODE, lambda uc, at, size, user: n.__setitem__(0, n[0] + 1))
    m.call("axiom:" + name, *args, limit=10**12)
    m.uc.hook_del(h)
    assert not m.fault
    return n[0]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--ticks", type=int, default=6)
    p.add_argument("--k", type=int, default=4)
    a = p.parse_args()
    m = machine()
    print(f"layout: {m.words:,} buffer words ({m.words * 8 / 2 ** 20:.1f} MiB) for wnCap() = {m.call('axiom:wnCap')} packets")
    print(f"{'pool':>7} {'movable':>7} {'all':>5} {'awake tick':>14} {'per movable':>11} {'asleep tick':>11} {'host s/tick':>11}")
    for cols, rows in POOLS:
        for f, args in (("wnReset", ()), ("wnWalls", (cols, rows + 4)), ("wnBlock", (1, 0, 0, cols, rows)),
                        ("wnFinish", (24, 2, 128, 400000))):
            m.call("axiom:" + f, *args, limit=10**12)
        n = words(m, 0, 1)[0]
        t0 = time.perf_counter()
        awake = [count(m, "wnTick", a.k) for _ in range(a.ticks)]
        dt = (time.perf_counter() - t0) / a.ticks
        mean = sum(awake) // len(awake)
        # Force the asleep state: every movable packet at rest counter zz (as after a group sleep).
        hs = lambda k, v: m.call("axiom:hs", k, v, limit=10**12)
        saved = words(m, 8, 1)[0]
        hs(8, 0)
        asleep = count(m, "wnTick", a.k)
        hs(8, saved)
        print(f"{cols:>3}x{rows:<3} {cols * rows:>7} {n:>5} {mean:>14,} {mean // (cols * rows):>11,} {asleep:>11,} {dt:>11.2f}")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
