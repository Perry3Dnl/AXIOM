# AXIOM UI Lab

Install the hosted-build APK on Android 9+ ARM64 phones (or x86_64 devices). Open **AXIOM UI Lab**.
It installs alongside AXIOM Pixels as package nl.perry3d.axiom.ui.lab; this is a debug-signed development app.
The standalone AAB is a publishing artifact, not a directly installable file.

The 160×128 AXIOM framebuffer is scaled to the screen. AXIOM draws bitmap text, buttons,
a checkbox, moving squares and the response-time bar. AXIOM handles raw pointer hit testing
and all control/animation state. Start with **RUN**, use **+ / -** to select 1, 2, 4, 8 or 16
shapes, and tap **CHECK** to switch the scene colour. **STOP** freezes animation while
the metrics continue updating. A gap between controls does nothing.

**FPS** is unique completed bitmap draws per second over windows of at least one second,
rounded down. It is not panel refresh rate or physical scanout FPS. **MS** is the previous
input/tick-to-bitmap-draw time, including AXIOM execution, serialization, IPC, parsing and
Android canvas submission. Startup shows zero until observations are available. The bar
represents 10 ms per logical pixel and saturates at 1440 ms. No target framerate is assumed.

Only one AXIOM frame is in flight. One most-recent raw tap can wait while a frame renders;
extra rapid taps can replace it. Work is paced after canvas drawing on Android's animation
callback. Rotation/reopening resets the demo; leaving the app stops its isolated engine process.
The load caps at 16 shapes; session has a 1,000,000-frame bound and a 30-second response
watchdog. Frames use bounded patches, never host widgets or host-rendered text.

This tests the current C interpreter and Java Android pixel bridge. It does **not** yet use
the restricted direct ARM64 Linux compiler, nor claim that the Android application is Java/C-free.
The UI workload itself is AXIOM. Device timing and bitmap presentation belong to the bridge.

CI executes actual AXIOM bytecode and checks scene RGB independently for freeze/run,
checkbox, gaps and load limits. Android tests exercise real touch events, drawn pixels,
timing calculations and recreation. Emulator performance is not a prediction of phone speed.
All project compilation and automated execution occur in GitHub Actions.
