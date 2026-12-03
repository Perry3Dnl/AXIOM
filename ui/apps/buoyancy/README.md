# AXIOM Buoyancy Lab

Build the separate ARM64 Android preview using the buoyancy-android workflow. The app uses a 512x896 logical framebuffer, phased single-finger touch input and a 60 FPS render cap. Drag the hull and release to observe its calculated displacement and damped vertical motion.

This is a fixed-point 2D hydrostatic strip model, not the full DDDB particle solver. The APK contains no app-owned Java or C. Android system libraries remain required. Emulator and instruction tests must pass before publishing the preview. Physical phone performance is unverified.
