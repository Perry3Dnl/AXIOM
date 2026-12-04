# AXIOM Device demo

`device.axc` uses the AXIOM device interface (`core/native/device/INTERFACE.md`) from plain
scalar AXIOM: a ball rolls with the tilt, rows show the accelerometer (A), gyroscope (R),
magnetometer (M), light (L), screen size and orientation (S) and how often the app was started
(N, kept in app file 1). Every second it writes a snapshot to app file 2.

Its functions declare what they touch: `@Sensor`, `@Screen`, `@File`, `>File`. Because it uses
`@Screen`, the generated manifest lets the app turn with the device.

Build the library and manifest, then package as usual:

    python3 core/native/android/direct.py ui/apps/device/device.axc -o build/libaxiom_native.so \
      --manifest build/AndroidManifest.xml --package nl.perry3d.axiom.device --label "AXIOM Device"
    ui/platforms/android-native/package.sh build/libaxiom_native.so axiom-device.apk key.jks build/AndroidManifest.xml

`check_emulator.sh` drives a booted emulator: it sets emulated acceleration, turns the device and
restarts the app, reading AXIOM's own snapshot file each time (workflow `android-device.yml`, on
demand: the `device` label or a dispatch).
