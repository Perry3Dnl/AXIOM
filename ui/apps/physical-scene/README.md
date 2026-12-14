# EXONOMS Droplets for Android

Tap the tank to disturb the fluid, or drag the cube and release it. The cube
falls under gravity, floats according to the submerged volume, exchanges
momentum with the fluid, and stops at the tank walls. **RESET** restores the
initial scene while keeping the selected view.

When the cube crosses a grid line, the entering strip displaces fluid along
the cube’s flanks. The uncovered strip fills from the fluid immediately
beside it. The remap conserves water, air, and fluid momentum exactly.

- **Water** shows the continuous interpolated water surface.
- **Droplets** shows the active material regions. Small tiles are fine cells,
  and large tiles are merged siblings.
- **Pressure** shows gauge pressure relative to the top row. The fixed 0–64
  color key shows the depth gradient and local pressure changes. A 350 ms
  display filter limits the effect of spikes and delayed frames.

The dashboard reports active regions, total splits and merges, the fine-grid
capacity, solver and drawing times, FPS, conserved phase volumes, pressure, cube velocity and submerged
percentage, simulation step, and solver status. Pressure and velocity are
reported in simulation lattice units. Timings are measured in microseconds.
**P BOT AVG** tracks the mean bottom-row pressure relative to the mean top
row. Both rows exclude solid cells. The readout and color map use the accepted
timestep to normalize the projected pressure, and they retain their readings
when a solver step is rejected.
**DT DIV** is the divisor of the nominal timestep. Fast motion can require a
shorter timestep to keep swept volume within the donor cells' capacities. Fractional
sweeps enter the pressure projection before rounding. This retains gravity
on short steps. The projected sweeps still undergo exact conservation and
donor-capacity checks. Buoyancy samples the reconstructed water on the two
flanks of the cube over its current height.


The material mesh can split 32 × 32 regions into 16 × 16, 8 × 8, 4 × 4,
2 × 2, and individual stencil cells. Four quiet siblings merge after 12 accepted
steps at their level. Smaller regions tolerate more small-scale velocity
variation before reopening. Interfaces and nearby solid cells still refine
to the stencil. A tap opens the relevant path through the tree. Both water
and air adapt across the whole tank.

The cube carries nested refinement bands as it moves. Nearby fluid
can reopen at walls. The quiet-step merge delay also applies to regions
that leave those bands.

Pressure and gravity impulses are accumulated on active regions.
Internal pressure faces cancel within each region, and a face crossing
a region boundary contributes the same signed impulse to both sides
with opposite signs. The fine pressure solve and geometric transport
still certify pressure and phase sweeps on the 64 × 96 grid.

Merged regions store exact phase volumes and total momentum. Pressure,
phase advection and momentum exchange use a 64 × 96 stencil. The dashboard
shows volumes in the same units as Build 70. Prolongation
preserves integer totals and removes only the admitted within-region
velocity variation. The full-size cube uses an 8 × 8 impermeable mask on
that stencil and moves conservatively between adjacent positions. Buoyancy integrates submerged volume from the neighboring water
columns. The reciprocal drag impulse conserves the represented total momentum
of the cube and fluid. Wall impacts are inelastic, and the cube stays
axis-aligned.

A rejected flow candidate is retried at half the timestep. Pressure, gravity,
and cube motion use the accepted duration, and donor and conservation checks
run on each candidate. The solver applies pressure and gravity to the donor
momentum before transport, so departing material carries its share of impulse.

The [physical dynamics workflow](../../../.github/workflows/aam-physical-dynamics.yml)
checks the native solver, interaction, views and signed Android APK.
