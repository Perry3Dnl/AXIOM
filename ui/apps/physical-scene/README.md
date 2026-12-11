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

The cube translates continuously on the fixed-point lattice. Its impermeable
fluid mask occupies one full cell and moves conservatively between adjacent
cells. Buoyancy integrates submerged volume from the neighboring water
columns. The reciprocal drag impulse conserves the represented total momentum
of the cube and fluid. Wall impacts are inelastic, and the cube stays
axis-aligned.

The [physical dynamics workflow](../../../.github/workflows/aam-physical-dynamics.yml)
checks the native solver, interaction, views and signed Android APK.
