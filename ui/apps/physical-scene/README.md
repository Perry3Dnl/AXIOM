# AXIOM Droplets for Android

Tap the tank to disturb the fluid, or drag the cube and release it. The cube
falls under gravity, floats according to the submerged volume, exchanges
momentum with the fluid, and stops at the tank walls. **RESET** restores the
initial scene while keeping the selected view.

- **Water** shows the continuous interpolated water surface.
- **Droplets** shows the water slabs and cell boundaries used by the transport model.
- **Pressure** shows pressure relative to the average at each depth. Blue is
  lower pressure, and red is higher.

The dashboard reports the build, cell count and capacity, solver and drawing
times, FPS, conserved phase volumes, pressure, cube velocity and submerged
percentage, simulation step, and solver status. Pressure and velocity are
reported in simulation lattice units. Timings are measured in microseconds.

At startup, each of the 96 base cells splits into four, producing a
16 × 24 solver grid across the whole tank. Water, air and solid volumes
use the same totals as the coarser build. The cube translates continuously
on the fixed-point lattice, with a full-size two-by-two impermeable mask
that moves conservatively between adjacent positions. Buoyancy integrates submerged volume from the neighboring water
columns. The reciprocal drag impulse conserves the represented total momentum
of the cube and fluid. Wall impacts are inelastic, and the cube stays
axis-aligned.

The [physical dynamics workflow](../../../.github/workflows/aam-physical-dynamics.yml)
checks the native solver, interaction, views and signed Android APK.
