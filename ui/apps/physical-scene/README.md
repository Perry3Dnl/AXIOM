# AXIOM Droplets for Android

Tap the tank to disturb the fluid, or drag the cube and release it. The cube
falls under gravity, floats according to the submerged volume, exchanges
momentum with the fluid, and stops at the tank walls. **RESET** restores the
initial scene while keeping the selected view.

- **Water** shows the continuous interpolated water surface.
- **Droplets** shows the active material regions. Small tiles are fine cells,
  and large tiles are merged siblings.
- **Pressure** shows pressure relative to the average at each depth. Blue is
  lower pressure, and red is higher. The view uses a fixed color scale,
  a small neutral range, interpolation between samples, and a short
  display-only time filter.

The dashboard reports active regions, total splits and merges, the fine-grid
capacity, solver and drawing times, FPS, conserved phase volumes, pressure, cube velocity and submerged
percentage, simulation step, and solver status. Pressure and velocity are
reported in simulation lattice units. Timings are measured in microseconds.
**DT DIV** is the divisor of the nominal timestep. Fast motion can require a
shorter timestep to keep swept volume within the donor cells' capacities.

The material mesh can split 16 × 16 regions into 8 × 8, 4 × 4, 2 × 2,
and individual stencil cells. Four quiet siblings merge after 12 accepted
steps at their level. Smaller regions tolerate more small-scale velocity
variation before reopening. Interfaces and nearby solid cells still refine
to the stencil. A tap opens the relevant path through the tree. Both water
and air adapt across the whole tank.

Merged regions store exact phase volumes and total momentum. Pressure
projection and flux checks use a 32 × 48 fine stencil. Prolongation
preserves integer totals and removes only the admitted within-region
velocity variation. The full-size cube uses a 4 × 4 impermeable mask on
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
