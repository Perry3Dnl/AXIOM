# Water solver prototype (density constraint, integers only)

An independent experiment for the buoyancy work on `android-buoyancy-lab` (PR 108, discussion on PR 15).
It asks one question: can water, wood and air settle, float and rise from a single pressure rule, with
no lift term and no special case for floating, in integer AXIOM? Answer so far: yes, in reduced 2D scenes.
It is a prototype to measure, not a game engine: no APK, no screen, runs on the C engine.

`solver.axc` is the whole solver. `verify.py` runs the scenes and checks the numbers; Python only measures
positions that AXIOM computed.

```sh
python3 core/physics/water/verify.py          # about 12 minutes
python3 core/physics/water/verify.py --quick  # K = 2 and 4 only
```

## How it works

Every packet (air, water, wood) stands for the same volume. Only mass differs. Walls are fixed samples.

1. **Predict.** `p = x + v - g`.
2. **Neighbours.** One grid per tick; a pair list per packet within the kernel radius (2 spacings).
3. **Warm start.** Apply half of the pressure each packet carried at the end of the last tick.
4. **K rounds of the density constraint.** For packet i, `d_i = Σ V_j W(r_ij)` with
   `W = (h - r)^3`, normalised so `W(0) = 2^21`. The target `d0` is the same for every phase.
   Each round adds the Newton step `c_i / D_i` (with `c_i = d_i - d0`,
   `D_i = Σ_k w_k |∇_k d_i|^2`) to packet i's pressure multiplier and keeps the total at least 0. So
   pressure only pushes, and the surface is free. Packet j then moves by
   `w_j Σ_k (Δλ_j V_k + Δλ_k V_j) ∇W_jk`.
5. **Rigid wood.** The wood packets are fitted back to their rest shape after every round (shape matching:
   cos and sin come straight from the matching sums, with no trigonometry).
6. **Velocity.** `v = x_new - x`, smoothed by a pairwise viscosity.

Why things float: every pair term is equal and opposite before the inverse mass `w = 1/m` is applied.
A packet at rest has moved by exactly `-g + w·(its pressure share) = 0`, so its pressure carries exactly
its weight. That is Archimedes, and it holds at any K. Lighter packets are pushed further by the same
pressure, so wood rises until it displaces its own weight, and air rises.

### The pieces that are AXIOM's own, and why each one exists

Each one fixed a failure I measured. None of them is special-cased by phase or by "is this floating".

- **Pressure kept between ticks.** Without it, every tick starts from zero pressure. A packet under load
  then has to be squeezed until the violation alone produces enough push. For a light packet under a
  column, that means a large overlap, and air on the floor stayed pinned there. Keeping half of last tick's
  pressure removes the pinning, and the column compresses less. Keeping 3/4 rang, and keeping 7/8 blew up,
  so the share is 1/2.
- **Shared mobility.** When several constraints in one round each mainly push the same packet (at least
  half of `D_i` sits on that one packet), each alone would move it the full distance, so together they
  overshoot. Each one keeps `1/m` of its step. Scaling a multiplier keeps every exchange equal and
  opposite, unlike the usual per-particle averaging.
- **Added mass for air.** With 1225 mg against 1025000 mg, an air packet takes 837 times water's
  correction and was flung out of the box (measured: it reached 300 spacings). Physically, a bubble cannot
  accelerate faster than the water it pushes aside, so air's inertia counts one displaced packet of water
  (coefficient 1 for a 2D cylinder). Its weight stays 1225 mg. Equilibrium is unchanged, because rest
  balances weight, not inertia.
- **Fine position units.** Positions are 1/4096 of a spacing. At 1/64, the viscosity rounded to zero at
  creep speeds and nothing ever settled.
- **Start off the lattice.** A perfect lattice is a crystal that holds a bubble in place by symmetry alone.
  Packets start at most 1/16 spacing off it, from a fixed hash, so the run is still deterministic.

### Sleep

- **Falling asleep.** The awake packets fall asleep together once every one of them has moved at most
  24 units (1/170 spacing) per tick for 24 ticks in a row. Freezing part of a moving body made the rest of
  it ring (measured), so they sleep together. A sleeping packet keeps its position and its pressure, and
  has no velocity.
- **Neighbours still feel it.** A sleeping packet stays in the grid, and its stored pressure still pushes
  on awake neighbours. That is what holds up awake water that sits on sleeping water.
- **Waking.** Every sleeping packet next to an awake one is solved with them, as a trial. If it would move
  more than 24 units, it wakes. Otherwise it is put back exactly where it was.
- **Cost.** When nothing is awake, a tick does nothing at all.

## Measured (local, C engine, interpreted)

Column of 6 × 12 water, run until it sleeps, then 1000 more ticks:

| K rounds | sleeps at tick | unchanged for 1000 ticks | top compression | bottom / second-top density | creep with sleep off (last 100 of 600 ticks) |
|---|---|---|---|---|---|
| 1 | 318 | yes | 10.9 % | 1.094 | 0.0068 spacing/tick |
| 2 | 303 | yes | 6.6 % | 1.048 | 0.0010 |
| 4 | 154 | yes | 3.6 % | 1.024 | 0.0015 |
| 8 | 222 | yes | 2.6 % | 1.012 | 0.0029 |

So the integer solve converges with K: compression roughly halves from K = 2 to 4 and drops again at 8,
while the rest creep stays around 1/1000 spacing per tick. The creep is not zero. That small creep is
exactly what sleep is for, and why B1 tests displacement rather than C.

| test | result |
|---|---|
| Wood block 8 × 6 packets, 400 g/L, in 24 × 10 water (expected draft 400/1025 = 0.390) | K = 4: **0.417**, K = 8: **0.396** |
| Same with wood at 700 g/L, measured during development by top-packet level (expected 0.683) | 0.696 |
| One air packet released on the floor of 8 × 10 water | reaches the surface at tick 443 |
| 6 × 3 wood block dropped into a sleeping 20 × 8 pool | pool slept at tick 226; the drop woke all 178 packets; all asleep again 192 ticks later; draft 0.419 |
| Engine steps per tick, 20 × 8 pool | awake: 530,000 (mean over settling); asleep: 3, which is 0.0006 % |
| `lift`, `bubble`, `buoy` or `float` in solver code | none |

The draft is measured by volume. The water away from the block is spread over its width, each packet
counting `S^2 · d0 / d_i` of area. The centre of the top packet is a poor level gauge: by that method the
same run reads 0.32 to 0.37, depending on which top packets are averaged.

## Known limits (honest list)

- **Air.** Above the water there is no atmosphere, so a weightless air packet that leaves the surface keeps
  drifting up. In the test it was at 40 spacings by tick 1000. Real bubbles burst into the air. Air is
  incompressible here, like water.
- **Wake locality (B3) not shown.** The 20-wide pool is small enough that the drop wakes all of it. A wider
  pool is needed to show that the awake set stays near the splash.
- **Grid cost.** The grid is still rebuilt over all packets whenever anything is awake. Sleep removes the
  pair work, which is the bulk of it, but a partly awake big pool still pays O(n log n) per tick for the
  sort.
- **Native.** The native backend leaves most of the solver interpreted (records and nested lists), so it
  runs about 10 % faster. Speed was not the goal here. The interpreter runs about 20 to 50 ms per tick
  for 200 to 300 packets.
- **One rigid body per scene**, and 2D only.
- **Positions are clamped at the inner faces of the walls** as a safety stop. The walls' own pressure
  normally keeps packets well away from them.

## Integer ranges

- **Kernel.** `W ≤ 2^21`. A density sum over about 15 neighbours stays under 2^26.
- **Gradient.** At most 49152 per 1/64 spacing.
- **`D_i`.** The heaviest inverse mass is 2684 (wood), so `D_i ≤ 2684 · (15 · 49152)^2 ≈ 1.5e15`.
- **Multiplier numerator.** `c_i · 2^36 ≤ 3e7 · 6.9e10 ≈ 2e18`, which is under 2^63.

AXIOM integers never wrap, so an excursion past 64 bits would stay exact and only run slower.
