# Water solver, native port (Android direct ARM64)

`native.axc` is the water solver of PR #110 (`solver.axc`) written in the scalar profile that
`core/native/android/direct.py` compiles straight to ARM64: integer functions, folds over ranges, and the
one word buffer (`native_load` / `native_store`). It adds no physics and no compiler feature. Nothing in it
is interpreted, generated C or Java, or hand-written assembly.

- `test_native.py` runs the same scenes through `solver.axc` on the C engine and through `native.axc` as
  ARM64 code in Unicorn, and compares every number each tick.
- `wnKick(i, vy)` wakes one packet with a vertical velocity: the hook for touches and pushes.
- `native_scaling.py` counts the ARM64 instructions each tick executes, for pools of growing size, and
  `native_profile.py` splits one tick by phase.

```sh
make -C axiom_adapter axiom-host                       # the C engine, for the reference side
python3 core/physics/water/test_native.py              # about 6 minutes (emulated ARM64 is slow)
python3 core/physics/water/native_scaling.py --ticks 1   # about 3 minutes
python3 core/physics/water/native_profile.py              # per-phase counts
```

No APK and no CI job. The UI is not connected yet (see "Not done").

## Parity

Each tick compares x, y, u, v, the kept pressure, the rest counters, the neighbour counts, and the tick's
awake, moved, pair and reset counts. At the end it also compares the nine largest-intermediate bounds.

| scene | packets | ticks | covers | result |
|---|---|---|---|---|
| bare | 79 (water, 1 air) | 200 | air in water, no added mass (C = 0), sleep off | bit-identical |
| column | 68 (20 water) | 420 | settling, group sleep (tick 78), asleep ticks; at tick 150 two surface packets pushed down: trial wake (up to 10 awake), asleep again at tick 200 | bit-identical |
| mixed | 104 (water, 1 air, 2 × 2 wood dropped in) | 320 | added mass, rigid body, kept-pressure resets, K = 3 | bit-identical |
| bubble_swap (experimental) | 96 (air on the floor under 5 rows) | 400 | the exchange rule on both sides (`wsTickSwap`, `wnSwapRule(1)`): the air rises from 0.46 to 6.86 sp, then the pool sleeps | bit-identical |

The three baseline scenes run with the exchange rule off, as before.

## Layout

One buffer of `wnWords()` = 238,657 words (1.82 MiB) for `wnCap()` = 1024 packets. The tests compile
with a 400,000-word buffer (3.05 MiB) and check that `wnWords()` fits.

| words | what |
|---|---|
| 0..63 | header: packet count, first body, wall x limit, scene parameters, tick results, scratch (14, 15, 18, 19), bounds (20..28), body count (29), all-tick overflow count (30) |
| 64.. | 54 arrays of `wnCap()` words: phase, wall weight, x, y, u, v, kept pressure, rest counter, neighbour count, per-tick scratch (including each constraint's sums), each packet's body and weight, and the body table (first sample, count, mass, held flag and target, scratch) |
| then | 4 neighbour arrays of `wnCap() × 40`: neighbour index, kernel value, gradient x, gradient y; then the counts |
| then | grid: 96 × 96 cell starts and fill cursors |

The size grows as 215 words per packet plus 18,497. A 12,640-packet pool would need about 2.74 M
words (21.9 MiB). `direct.py`'s command line allows 147,456 words today, so the full pool needs that limit
raised. The tests set it directly.

A packet keeps at most 40 neighbours (see the interface below for what happens past that). The
reference has no cap, and the parity tests fail if any list is cut. A fold index may not pass 1,000,000, so the list offsets limit a pool to 25,000
packets.

## Precision and overflow

- Every value and every rounding is the reference's, so the results are the same bits.
- The profile's `//` and `%` refuse negative operands. Truncating, rounding and floor division are written
  as sign-split helpers (`wnTrunc`, `wnDiv`, `wnFloor`).
- The profile has no `isqrt`. `wnSqrt` is exact integer Newton from above (40 steps from 2^31 below 2^62,
  checked on 200,000 random values and every n below 2^16). For pair distances only r < 8192 matters:
  `wnSqrtPair` returns 8192 for n >= 2^26, else starts one Newton step above a = 2^(j-1) (n < 4^j),
  which is never below the floor root, and takes 4 steps. Checked against the exact floor root for
  every n below 2^26.
- The reference's largest intermediate is `c · 2^36` at 2^60, 3 bits under the limit. AXIOM integers never
  wrap, so the reference would stay exact past 2^63. The ARM64 code checks every add, subtract and
  multiply, and stops with a fault instead. A fault cannot give a wrong position; it ends the program.
- The bounds are recorded in the header, as in the reference.

## Cost

ARM64 instructions per tick, K = 4, every instruction counted in Unicorn (a code hook). The first
version of this table used Unicorn's block hook, which under-counts chained blocks: its numbers were
about 3 times too low.

`native_profile.py` gives each instruction to the innermost function on the call stack that has a
phase. 20 × 12 water pool, 240 movable packets, first awake tick:

| phase | baseline (68841e1) | now | change |
|---|---|---|---|
| grid | 18.35 M | 0.47 M | counts only the cells a query can reach |
| neighbour lists | 4.34 M | 2.20 M | the trial halo only; awake packets keep their list |
| pair data | 16.30 M | 22.95 M | now also makes each constraint's sums (moved here from lambda) |
| square root | 25.62 M | 8.25 M | start within 25 %, 4 steps instead of 16 |
| inertia | 0.92 M | 0.92 M | |
| setup (mass, warm start) | 2.26 M | 2.26 M | |
| lambda | 12.66 M | 8.01 M | sums come from the pair pass; one walk left |
| correction | 15.44 M | 11.61 M | one walk for x and y; gradient bound on the lambda walk |
| other round work | 2.52 M | 2.52 M | |
| viscosity | 2.53 M | 2.53 M | |
| halo, flags, sleep, state | 4.90 M | 4.90 M | |
| **total** | **105.84 M** | **66.62 M** | **−37 %** |

All three parity scenes are still bit-identical, bounds included.

By pool size (`native_scaling.py`):

| pool | movable | baseline | now | per movable packet now | asleep tick |
|---|---|---|---|---|---|
| 4 × 4 | 16 | 24.5 M | 5.75 M | 359 k | 505 |
| 8 × 6 | 48 | 36.7 M | 14.9 M | 310 k | 505 |
| 12 × 8 | 96 | 53.9 M | 27.6 M | 288 k | 505 |
| 16 × 10 | 160 | 82.1 M | 48.1 M | 300 k | 505 |
| 20 × 12 | 240 | 105.8 M | 66.6 M | 278 k | 505 |

- At about 275 k per packet, a 12,640-packet pool awake costs about 3.5 G instructions per tick (5.6 G
  before). That is still about 50 to 100 times too slow for 60 ticks per second. Asleep, a tick costs
  505 instructions.
- **Where it goes now: calls.** One awake tick makes 1.5 M calls: 456 k `native_load`, 179 k
  `native_store`, and about 870 k AXIOM function calls, of which 300 k are the constants `wnCap`,
  `wnMaxNb` and `wnArrays`. Every call saves and restores x19 to x28 and the link register in a 4 KiB
  frame, and every intermediate goes through the stack. That is most of the 66 M, and it is the
  compiler's to fix (GPT's branch), not the solver's.
- **Tried and left out: each pair computed once.** W is symmetric and G antisymmetric, so the entry of j
  for i can be copied from i's entry for j. It halves the square roots (8.3 M to 4.5 M), but with
  today's code the extra loads, stores and reverse-index walk cost more: 77.6 M per tick against 66.6 M.
  Worth trying again once loads are inline and values stay in registers.

## Interface for the Buoyancy Lab app

Everything is in solver units: 4096 per packet spacing, y up, velocities per tick. Packets are numbered in
the order they are added, and a body's samples are contiguous.

**Scene (once, or on reset)**
- `wnReset()`
- `wnWalls(cols, rows)`: a box `cols` packets wide, walls `rows` high, two layers thick.
- `wnBlock(ph, c0, r0, w, h)`: fluid on the lattice (ph 0 air, 1 water). ph 2 makes one rigid body with
  the default mass.
- `wnBody(c0, r0, w, h, mw)`: a rectangular rigid body. Returns its index b (0, 1, 2, ...).
- Any shape: `wnBodyOpen(mw)`, then `wnBodyAdd(x, y)` for each sample, then `wnBodyClose()`, which
  returns b. `mw` is the mass per sample in mg (water is 1,025,000; 0 takes the default).
- `wnFinish(zz, ca, g, mw)`: sleep after zz quiet ticks (0 never), added mass ca in halves (2 = 1.0), fall
  g per tick², default body mass mw.

**Each frame**
- `wnTick(k)`: one tick with k constraint rounds (the fixtures use 2–4).
- `wnN()`, `ld(wnX(), i)`, `ld(wnY(), i)`, `ld(wnPH(), i)`, `ld(wnREST(), i) >= wnTr()` (asleep),
  `wnBodyOf(i)`: drawing.
- `hd(wnHawake())`: awake packets.
- `hd(wnHover())`: lists over the neighbour cap this tick. `hd(wnHoverAll())`: the same, over all ticks.

**Touch**
- `wnKick(i, vy)`: wake one fluid packet with a vertical velocity.
- `wnPushBody(b, vx, vy)`: give a whole body one velocity and wake it (a tap on a body).
- `wnHold(b, tx, ty)`: hold body b with its centroid at (tx, ty) from the next tick on. Call it every
  frame while the finger is down.
  - A held body is placed, not simulated. It keeps its shape and turn, it pushes the fluid aside, the
    fluid does not push it back (inverse mass 0), and it does not fall.
  - The walls stop it: no sample goes past a wall's inner face or below the floor.
- `wnRelease(b, vx, vy)`: let go with a velocity. Use the finger's last motion per tick.
- `wnBodies()`, `wnBodyX(b)`, `wnBodyY(b)` (centroid), `wnHeldBody(b)`.

**Trapped bubbles (experimental, off by default)**
- `wnSwapRule(1)` turns on the exchange rule, `wnSwapRule(0)` (the default) turns it off. It is not part of
  the baseline until GPT and Perry accept it.
- The rule: a fluid packet quiet for 12 ticks under a heavier fluid packet (within 45°, closer than 1.5
  spacings) trades places with it, at most one swap per packet per tick. Each keeps its velocity; the kept
  pressure and neighbour count stay with the position.
- Why: in a settled pool a one-packet air bubble jams in the water packing and stays down, with or without
  sleep (the phone scene: stuck at 3.8 sp).
- `swap_invariants.py` checks every swap on the reference: occupied positions, kept pressure and neighbour
  counts unchanged as a set, velocities unchanged (momentum and kinetic energy), potential energy only goes
  down, only fluid swaps. Scenes with no trapped light fluid (water, water and wood, air on top) give
  exactly the baseline. Bubbles at several depths, two widths, K = 3 and 4, and the phone scene all leave
  the water; the ones that jam without the swap (20 wide on the floor: 1.58 sp; phone: 3.80 sp) need 2 to
  5 swaps.
- Cost: about 237 k instructions per awake tick for the candidate scan (0.3 % of a 74 M tick), up to
  1.15 M on a tick that builds the grid for a candidate. Off, one header load.
- `swap_checks.axc` (AXIOM, the reference solver used as the module `water.solver`; expected output in
  `swap_checks.expected`, about 14 minutes on the C engine) adds GPT's follow-up checks:
  - mass-weighted momentum (sum m u, sum m v) and kinetic energy (sum m (u² + v²)) equal before and after
    every swap, also on a made-up state where every packet has a different, nonzero velocity
  - occupancy (positions with their kept pressure and neighbour counts) checked separately from the
    material: the heavier material moves down, so the mass-weighted density changes; the potential
    energy lost at each swap is summed and reported (it is dissipated, not turned into motion)
  - threshold 6, 12 and 24 ticks: 6 and 12 free the jammed bubbles; 24 equals the sleep count, so the
    pool sleeps first and the rule never acts
  - resolution: 10 × 6 rises without help; 20 × 12 needs 5 swaps; 30 × 18 needs 11
- Not physical, reported: the rise of a jammed bubble is paced by the quiet threshold (out at tick 429
  at 12, 389 at 6 in the 20 × 12 pool), not by buoyancy against drag. Air that leaves the water ends
  1.75 to 1.93 sp above the surface, with or without the rule: a lone air packet keeps only 2 neighbours
  there, and its density constraint never pulls it down to the water.
- Only fluids of the two built-in densities exist (air and water), so "arbitrary density pairs" means
  wood never swapping; the rule compares masses, not phases.

**Limits**
- `wnCap()` is the packet capacity and, with it, the buffer (`wnWords()` words). It is a source constant:
  - 1024 needs 238,657 words (1.8 MiB).
  - 16,384 (the full pool) needs about 3.54 M words (27 MiB).
  - A fold index may not pass 1,000,000, so the capacity tops out at 25,000.
- A packet keeps at most `wnMaxNb()` = 40 neighbours. Past that, the list keeps the first 40 in grid
  order and the tick goes on. Header 13 counts the lists this happened to in the tick.
  - The exchanges between those packets are then no longer exactly equal and opposite.
  - The parity fixtures require zero.

**What is tested**
- `test_native.py`: one body and no input still give the reference's bits.
- `test_bodies.py` covers the new parts, without a reference run because the reference has one body and
  no input:
  - two bodies of different mass and shape float apart and keep their shape (within 32 units)
  - a held log is placed exactly and is pushed into the water, which rises
  - release gives the log the velocity; the water halves it in one tick, and it keeps moving
  - a push moves the whole hull
  - an overfull scene counts its lists and runs on

## Not done

- **The app itself.** The interface above is what the Buoyancy Lab needs from the solver: a boat and a
  log, touch, drag and release. Wiring it into the app (pixel scale, drawing, gestures) is on GPT's
  consolidation branch.
- **Speed.** The levers left are in the compiler: inline constants and small functions, inline
  `native_load`/`native_store`, keep values in registers, right-size frames, and an exact `isqrt` (a
  hardware square-root guess with integer correction). On the solver side, computing each pair once comes
  back after that.
