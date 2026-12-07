# Water solver prototype (density constraint, integers only)

This is an independent experiment for the buoyancy work on `android-buoyancy-lab` (PR 108, discussed on
PR 15). It asks one question: can water, wood and air settle, float and rise from a single pressure rule,
with no lift term and no special case for floating, in integer AXIOM?

So far the answer is yes, in reduced 2D scenes, with the limits listed below. It is a prototype to measure,
not a game engine. It has no APK and no screen, and it runs on the C engine. It is not accepted for porting.

- `solver.axc` is the whole solver.
- `verify.py` runs the scenes and checks the numbers. Python only measures positions that AXIOM computed.

```sh
python3 core/physics/water/verify.py            # about 20 minutes, 4 programs at a time
python3 core/physics/water/verify.py --quick    # fewer K values and densities
```

## How it works

Every packet (air, water, wood) stands for the same volume. Only mass differs. Walls are fixed samples.

Each tick:

1. **Predict.** `p = x + v`, then fall by `g · weight / inertia`.
2. **Neighbours.** One grid per tick, and a pair list per packet within the kernel radius of 2 spacings.
3. **Inertia.** Each packet's inertia for this tick (added mass, below).
4. **Warm start.** Apply half of the pressure each packet carried at the end of the last tick. A packet whose
   neighbour count changed by more than 2, or that has no neighbour, starts from zero instead: its old
   pressure belonged to a different contact set.
5. **K rounds of the density constraint.**
   - For packet i, the density is `d_i = Σ V_j W(r_ij)`, with `W = (h - r)^3` normalised so `W(0) = 2^21`.
   - The target `d0` is the same for every phase.
   - Each round adds the Newton step `c_i / D_i` to packet i's pressure multiplier, where `c_i = d_i - d0`
     and `D_i = Σ_k w_k |∇_k d_i|^2`. The total is kept at 0 or more, so pressure only pushes and the
     surface is free.
   - Packet j then moves by `w_j Σ_k (Δλ_j V_k + Δλ_k V_j) ∇W_jk`.
6. **Rigid wood.** The wood is fitted back to its rest shape after every round, by shape matching.
7. **Velocity.** `v = x_new - x`, then a pairwise viscosity.
8. **Sleep and trial wake** (below).

Why things float: every pair term is equal and opposite before the inverse mass is applied. A packet at
rest has moved by exactly zero, so the pressure it receives equals its weight. That is Archimedes, and it
does not depend on K or on inertia.

### What each addition is for

Each one fixed a failure that was measured, and none of them names a phase.

- **Pressure kept between ticks (1/2 reapplied).**
  - Without it, a light packet under a column has to be squeezed until the overlap alone carries the load,
    and air stayed pinned on the floor.
  - Reapplying 3/4 rang, and 7/8 diverged.
- **Shared mobility.** When several constraints in one round each mainly push the same packet (at least half
  of `D_i` on it), each keeps `1/m` of its step. Scaling a multiplier keeps every exchange equal and
  opposite.
- **Added mass (experimental closure).**
  - A packet moving through a *different* fluid has inertia `m + C · ρ_s · V_immersed`.
  - Both terms come from its neighbours `j` that are fluid of another material:
    - surrounding density: `Σ m_j W_ij / Σ W_ij`
    - immersed share: `min(1, Σ W_ij / (d0 - W(0)))`
  - The rule is the same for every packet:
    - water among water adds nothing, because it is one continuum
    - air in water gets about one water packet of inertia when fully immersed
    - air above the surface gets almost none
    - the rigid body takes the mean over its packets
  - Weight never changes, so the rest state does not depend on `C`. That is tested, not assumed.
  - The momentum the pushed-aside fluid would carry is not given to it. That is a known approximation.
  - `C = 1` is the idealised 2D cylinder.
- **Fine position units.** Positions are 1/4096 of a spacing. At 1/64, the viscosity rounded to zero and
  nothing settled.
- **Start off the lattice.** Packets start at most 1/16 spacing off it, from a fixed hash. A perfect lattice
  holds a bubble by symmetry alone.

### Sleep

- **Falling asleep.** The awake packets fall asleep together, once every one has moved at most 24 units
  (1/170 spacing) per tick for 24 ticks.
  - A sleeping packet keeps its position and pressure. It stays in the grid, and its stored pressure still
    pushes on awake neighbours.
- **Trial wake.** Every sleeping packet next to an awake one is solved with them as a trial.
  - If it would move more than 256 units (1/16 spacing), it wakes. Otherwise it is put back exactly.
  - The wake threshold is larger than the sleep threshold. With 24, any push woke the whole pool within 18
    ticks, because an incompressible pool raises its level everywhere at once.
- **Cost.** A tick with nothing awake does nothing.

## Measured (local, C engine, interpreted)

### Still column, 6 × 12 water

The column runs until it sleeps, then 1000 more ticks. "Area" is the occupied area against
N × spacing², measured by volume.

| K | sleeps at tick | unchanged for 1000 ticks | top compression | bottom / second-top density | mean d/d0 | area | surface range |
|---|---|---|---|---|---|---|---|
| 1 | 275 | yes | 10.9 % | 1.093 | 1.063 | 0.942 | 0.18 sp |
| 2 | 283 | yes | 6.2 % | 1.047 | 1.032 | 0.970 | 0.16 sp |
| 4 | 159 | yes | 3.5 % | 1.024 | 1.016 | 0.985 | 0.66 sp |
| 8 | 221 | yes | 2.6 % | 1.012 | 1.008 | 0.992 | 0.32 sp |

- B2 (density ratio ≤ 1.05, area within 3 %, surface range ≤ 1 spacing) holds from K = 4.
- K = 2 misses the area target by 0.03 %.
- K = 4 is a candidate, not a final choice.

### Added mass coefficient, air in 8 × 10 water, 400 g/L wood

| C | air from the floor reaches the surface | air from row 2 | highest air | wood draft (expected 0.390) |
|---|---|---|---|---|
| 0 (bare 1:837) | tick 255 | tick 6 | **2827 spacings: flung out** | 0.419 |
| 0.5 | tick 1808 | tick 290 | 11.0 (at the surface) | 0.389 |
| 1 | tick 954 | tick 322 | 11.0 | 0.389 |

- **Equilibrium invariance.** A block settled with C = 1 and then continued for 300 ticks with C = 0, 0.5
  or 1 moves at most 0.018, 0.009 and 0.015 spacing. The different draft readings at C = 0 come from a
  separate run. A draft reading is good to about ±0.03.
- **Air outside water.** Released 3 spacings above the surface, it falls back and rests at the surface. Its
  highest point is 13.5 spacings and it is never flung.
- **Time step.** At half the step (g = 32 per tick, twice the ticks) the draft is 0.405 against 0.389. Air
  from row 2 reaches the surface at t = 934 against t = 322. Viscosity and the warm-start share act per
  tick, not per unit of time, so the rise speed is not converged in the step.

### Density sweep (K = 4)

| wood g/L | 200 | 400 | 600 | 800 |
|---|---|---|---|---|
| expected draft | 0.195 | 0.390 | 0.585 | 0.780 |
| measured | 0.211 | 0.389 | 0.615 | 0.781 |

At K = 8 and 400 g/L the draft is 0.401.

### Sleep vs no sleep, 20 × 8 pool over 1000 ticks

| | area | mean d/d0 | surface (range) | water COM y | movement in the last 500 ticks |
|---|---|---|---|---|---|
| sleep | 0.9898 | 1.0103 | 7.197 (0.26) sp | 3.888 sp | 0 |
| no sleep | 0.9899 | 1.0102 | 7.172 (0.16) sp | 3.887 sp | mean 0.11 sp, max 0.59 sp; 0.005 sp/tick at the end |

### Locality, 40 × 6 pool (240 water)

There are two separated disturbances. Three surface packets are pushed down at the left end, then at the
right end after the pool sleeps again.

| push | awake at most | awake x-extent | asleep again after |
|---|---|---|---|
| left | 46 of 240 | 0.2 to 38.8 of 40 sp | 51 ticks |
| right | 56 of 240 | 4.0 to 39.8 sp | 52 ticks |

- **Outcome.** After both pushes the result matches the same sequence with sleep off: area 0.9920 against
  0.9922, surface 5.248 against 5.237 sp, COM 2.929 against 2.927 sp.
- **Locality in count, not in space.** A push makes a surface wave, so the awake set is mostly the surface
  layer along the whole pool.

### Cost (C engine steps, deterministic)

40 × 6 pool:

| state | steps per tick |
|---|---|
| all awake (mean while settling) | 867,111 |
| partly awake (19–23 % awake, mean) | 576,044 |
| asleep | 3 |
| grid rebuild alone (sort + bins) | 33,291 |
| grid plus every packet's neighbour list | 56,995 |

Partly-awake work is high because the trial halo sits under the whole surface. It is solved too, so the
packets in the solve outnumber the awake ones. The grid is a small part of it.

### Native wall time

6 × 12 column, 200 ticks: interpreter 4.7 s, native 5.2 s, same output. Only 36 of 94 functions are
translated, because records and nested lists stay interpreted. Speed was not the goal here.

### Fixed-point bounds

These are the largest magnitudes seen in all runs above, including C = 0 flinging and the drop splash.

| intermediate | largest | bits |
|---|---|---|
| density excess c | 14,950,294 | 2^24 |
| D = Σ w \|∇\|² | 4.1e16 | 2^56 |
| c · 2^36 | 1.03e18 | **2^60** (closest to 2^63) |
| multiplier step | 8.7e16 | 2^57 (an isolated packet, D ≈ 0, clamped to 0 at once) |
| kept multiplier | 516,470 | 2^19 |
| gradient component | 49,152 | 2^16 |
| Σ (λV) G | 1.0e10 | 2^34 |
| w · Σ (λV) G | 9.1e14 | 2^50 |
| viscosity sum | 2.8e13 | 2^45 |

Every value stays inside 64 bits. AXIOM integers never wrap, so an excursion would still be exact, only
slower. `c · 2^36` has 3 bits of margin. A shift of 34 would give 5.

The kept pressure was reset 22 times during the drop (a neighbour count changed by more than 2).

## Known limits

- **Air rise.**
  - Air on the floor rises slowly; at C = 0.5 it took 1808 ticks, because contact with the wall pins it.
  - Rise speed depends on the time step.
  - Air is incompressible, like water.
- **Locality is by count only.** A surface push wakes a thin layer along the whole pool. Partly-awake cost is
  about 2/3 of all-awake at 20 % awake.
- **Waking threshold.** It is 256 units against a sleep threshold of 24. Waking more eagerly woke everything.
- **Added mass is an experimental closure.**
  - `C` is one number for all shapes.
  - The reaction momentum is not given to the surrounding fluid.
- **One rigid body per scene, 2D, interpreted.**
- **Hard stop at the walls.** Positions are clamped at the inner faces of the walls, as a safety stop.
