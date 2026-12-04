"""Opt-in per-phase instruction profile of the native water port (native.axc). TEST CODE ONLY.

python3 core/physics/water/native_profile.py [--cols 20 --rows 12 --ticks 2 --k 4]

Counts the ARM64 instructions executed in Unicorn and gives each one to the innermost function on the
call stack that has a phase (a helper such as wnTrunc counts for the phase that called it).
A function is entered at its label (the return address is taken from x30) and left when execution
reaches that return address.
"""
import argparse
import collections
import sys

import test_native as T
from test_native import BASE
from unicorn import UC_HOOK_CODE
from unicorn.arm64_const import UC_ARM64_REG_X30

PHASES = {
    "wnGrid": "grid", "wnList": "lists", "wnLists": "lists", "wnListsHalo": "lists", "wnRevs": "lists",
    "wnPair": "pairs", "wnPairs": "pairs", "wnPairsSolve": "pairs", "wnSqrtPair": "isqrt", "wnNewton": "isqrt",
    "wsInertia": "inertia",
    "wsLam": "lambda", "wsShare": "lambda",
    "wsMove": "correction", "wsApply": "correction",
    "wsRigid": "rigid",
    "wsRound": "round other",
    "wsVisc": "viscosity", "wsPart": "viscosity",
    "wnPhase1": "halo + flags", "wnPhase2": "setup (mass, warm start)", "wnPhase3": "sleep + state",
}
ORDER = ["grid", "lists", "pairs", "isqrt", "inertia", "setup (mass, warm start)", "lambda", "correction", "rigid",
         "round other", "viscosity", "halo + flags", "sleep + state", "other"]


def profile(m, k, ticks):
    """Instructions per tick by phase. Every instruction is counted (a code hook): Unicorn's block
    hook under-counts chained blocks, so it is not used for counting."""
    ent = {BASE + v: PHASES.get(n[6:]) for n, v in m.c.labels.items() if n.startswith("axiom:")}
    stack = [("other", None)]
    cnt = collections.Counter()

    def hook(uc, at, size, user):
        while len(stack) > 1 and at == stack[-1][1]:
            stack.pop()
        if at in ent:
            stack.append((ent[at] or stack[-1][0], uc.reg_read(UC_ARM64_REG_X30)))
        cnt[stack[-1][0]] += 1

    h = m.uc.hook_add(UC_HOOK_CODE, hook, begin=BASE, end=BASE + 0x1000000)
    for _ in range(ticks):
        stack[:] = [("other", None)]
        m.call("axiom:wnTick", k, limit=10 ** 12)
        assert not m.fault
    m.uc.hook_del(h)
    return {p: v // ticks for p, v in cnt.items()}


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--cols", type=int, default=20)
    a.add_argument("--rows", type=int, default=12)
    a.add_argument("--ticks", type=int, default=2)
    a.add_argument("--k", type=int, default=4)
    o = a.parse_args()
    m = T.machine()
    for f, args in (("wnReset", ()), ("wnWalls", (o.cols, o.rows + 4)), ("wnBlock", (1, 0, 0, o.cols, o.rows)),
                    ("wnFinish", (24, 2, 128, 400000))):
        m.call("axiom:" + f, *args, limit=10 ** 12)
    c = profile(m, o.k, o.ticks)
    tot = sum(c.values()); mov = o.cols * o.rows
    pairs = T.words(m, 10, 1)[0]  # header 10: list entries in the last tick
    print(f"{o.cols} x {o.rows} pool, {mov} movable, K = {o.k}: {tot:,} instructions per awake tick, "
          f"{tot // mov:,} per packet, {pairs:,} list entries")
    for p in ORDER:
        if c.get(p):
            print(f"  {p:26} {c[p]:>12,}  {100 * c[p] / tot:5.1f} %  {c[p] // mov:>8,} per packet")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
