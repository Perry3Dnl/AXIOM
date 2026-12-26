# AXIOM Device demo

`device.axc` uses the AXIOM device interface (`core/native/device/INTERFACE.md`) from plain
scalar AXIOM: a ball rolls with the tilt, rows show the accelerometer (A), gyroscope (R),
magnetometer (M), light (L), screen size and orientation (S), how often the app was started
(N, kept in app file 1) and the location (P). Every second it writes a snapshot to app file 2.

Its functions declare what they touch: `@Sensor`, `@Screen`, `@Place`, `@File`, `>File`. axui
sends those calls to the Android host (`axiom.game.android`: `sensor`, `screen`, `place`), and
`AndroidManifest.xml` lets the app turn with the device and ask for location.

Build the library with axs (no Python), then package as usual:

    sh ui/axui/build.sh --android ui/apps/device/device.axc build/libaxiom_native.so --frame 160x128 \
      --package nl.perry3d.axiom.device
    ui/platforms/android-native/package.sh build/libaxiom_native.so axiom-device.apk key.jks ui/apps/device/AndroidManifest.xml

`check_emulator.axc` drives a booted emulator: it sets emulated acceleration, turns the device,
restarts the app, gives a GPS fix and revokes the permission, reading AXIOM's own snapshot file
each time (workflow `android-device.yml`, on demand: the `device` label or a dispatch). Build it
with `sh ui/axui/build.sh --program ui/apps/device/check_emulator.axc build/check_device`.
