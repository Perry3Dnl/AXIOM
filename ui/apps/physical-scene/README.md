# AXIOM Droplets for Android

Tap the tank to disturb the fluid, or drag the cube and release it. The cube
falls under gravity, floats according to the submerged volume, exchanges
momentum with the fluid, and stops at the tank walls. **RESET** restores the
initial scene while keeping the selected view.

- **Water** shows the continuous interpolated water surface.
- **Droplets** shows the active material regions. Small tiles are fine cells,
  and large tiles are merged siblings.
- **Pressure** shows pressure relative to the average at each depth. Blue is
  lower pressure, and red is higher.

The dashboard reports active regions, total splits and merges, the fine-grid
capacity, solver and drawing
times, FPS, conserved phase volumes, pressure, cube velocity and submerged
percentage, simulation step, and solver status. Pressure and velocity are
reported in simulation lattice units. Timings are measured in microseconds.

The material mesh can merge four neighboring siblings into one parent
after 12 quiet accepted steps. Interfaces, nearby solid cells and velocity
gradients reopen the parent automatically. A tap also opens its own
region. Both water and air participate across the whole tank.
A merged parent stores exact phase volumes and total momentum. The
existing pressure projection and flux checks still use the 16 × 24
fine stencil. The parent is reconstructed on that stencil before the
next step, preserving integer totals and discarding only the admitted
within-region velocity variation. The cube translates continuously
on the fixed-point lattice, with a full-size two-by-two impermeable mask
that moves conservatively between adjacent positions. Buoyancy integrates submerged volume from the neighboring water
columns. The reciprocal drag impulse conserves the represented total momentum
of the cube and fluid. Wall impacts are inelastic, and the cube stays
axis-aligned.

The [physical dynamics workflow](../../../.github/workflows/aam-physical-dynamics.yml)
checks the native solver, interaction, views and signed Android APK.
