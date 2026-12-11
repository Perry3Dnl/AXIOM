# AXIOM Droplets for Android

Tap inside the tank to disturb the fluid. Drag the brown block to move it
between cells, and tap **RESET** to restore the scene. A gold marker confirms
where the tank received a press.

The APK runs the shared EXONOMS native pressure, phase transport, momentum
and gravity calculations. Pressure uses a finer lattice than transported
volume. The conservative repair certifies exact zero divergence before any
fluid volume is committed.

The block occupies one full interior cell. Each adjacent move transfers the
destination fluid's water, air and momentum to the vacated cell. The pressure
and transport calculations close the four faces around the block at its new
position. Motion is user-driven and grid-aligned. The app has no free rigid-body
rotation or fractional-cell boundaries.

The [physical dynamics workflow](../../../.github/workflows/aam-physical-dynamics.yml)
builds the native ARM64 library, checks the app interaction and verifies the
signed APK.
