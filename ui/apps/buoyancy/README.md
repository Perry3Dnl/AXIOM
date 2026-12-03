# AXIOM Buoyancy Lab

Build the separate ARM64 Android preview using the buoyancy-android workflow. The app uses a 512x896 logical framebuffer, phased single-finger touch input and a 60 FPS render cap. Drag the hull and release to observe its calculated displacement and damped vertical motion.

This is a fixed-point 2D hydrostatic strip model, not the full DDDB particle solver. The APK contains no app-owned Java or C. Android system libraries remain required. Emulator and instruction tests must pass before publishing the preview. Physical phone performance is unverified.

## Particle visualization update

The boat uses 320 half-pixel hydrostatic samples. The scene displays 2,400 water markers, 1,200 air markers and 320 hull markers. ADD LOG replaces the previous log with a new 256-sample wooden body at a pseudorandom orientation (eight angles). Its vertical force depends on its submerged samples; orientation stays fixed. Air and water markers are not independently integrated, and boat/log collisions are not modeled. The 60 FPS render cap remains unchanged.

## Particle collision preview

The particle scene uses persistent air, water and solid positions. Gas gravity is downward, with thermal perturbations and density pressure. A shared occupancy grid limits movement into crowded fluid cells. This is a reduced collision approximation, not a pairwise contact solver; solid-to-solid collisions are not yet implemented.
