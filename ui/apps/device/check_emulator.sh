#!/bin/sh
# Emulator check of the AXIOM device demo: emulated sensors reach AXIOM, the app turns with the
# device, and AXIOM's own file (file 2, written once a second) holds what it saw.
# Needs a booted emulator with the app installed (debuggable, so run-as can read its files).
set -eu
PKG=nl.perry3d.axiom.device
# Android's emulator quantizes sensor values before delivery (the first run
# reported 9.600013 for a requested 9.6). 100 millionths is 0.0001 m/s^2;
# units, signs, changed axes and zero/missing samples still fail.
near() { delta=$(( $1 - $2 )); [ "$delta" -ge -100 ] && [ "$delta" -le 100 ]; }
snap() {   # prints: ax ay az orientation width height launches readings lat lon accuracy fixes permission
  adb exec-out run-as $PKG cat files/2.axw > snap.bin 2>/dev/null || true
  [ -s snap.bin ] && od -An -t d8 -v snap.bin | tr -s ' \n' ' ' || echo ""
}
wait_for() {  # wait_for <description> <shell test on $1..$8>
  what=$1; test=$2; i=0
  while [ $i -lt 20 ]; do
    set -- $(snap)
    if [ $# -ge 8 ] && eval "$test"; then echo "ok: $what: $*"; return 0; fi
    sleep 2; i=$((i+1))
  done
  echo "FAILED: $what; last snapshot: $(snap)"; return 1
}
adb emu sensor set acceleration 0.5:9.6:1.2
adb shell pm grant $PKG android.permission.ACCESS_FINE_LOCATION
timeout 60 adb shell am start -W -n $PKG/android.app.NativeActivity || true
wait_for "accelerometer values in AXIOM's file, portrait" \
  'near "$1" 500000 && near "$2" 9600000 && near "$3" 1200000 && [ "$4" = 1 ] && [ "$5" -lt "$6" ] && [ "$7" -ge 1 ] && [ "$8" -gt 0 ]'
adb exec-out screencap -p > device-portrait.png || true
# Hold the phone sideways: gravity along x. The app follows (fullSensor) and AXIOM sees it.
adb emu sensor set acceleration 9.6:0.5:1.2
wait_for "landscape after turning the device" 'near "$1" 9600000 && near "$2" 500000 && near "$3" 1200000 && [ "$4" = 2 ] && [ "$5" -gt "$6" ] && [ "$8" -gt 0 ]' || {
  adb emu rotate
  # rotate also resets the synthetic sensor pose; restore the requested inputs.
  adb emu sensor set acceleration 9.6:0.5:1.2
  wait_for "landscape after emulator rotate" 'near "$1" 9600000 && near "$2" 500000 && near "$3" 1200000 && [ "$4" = 2 ] && [ "$5" -gt "$6" ] && [ "$8" -gt 0 ]'; }
adb exec-out screencap -p > device-landscape.png || true
# Launch count lives in file 1: a fresh start reads it and adds one.
adb shell am force-stop $PKG
timeout 60 adb shell am start -W -n $PKG/android.app.NativeActivity || true
wait_for "launch count kept across starts" '[ "$7" -ge 2 ]'
# Location. Precise location was allowed before the first start (so no prompt covered the app
# while the sensor checks ran): give the emulator a fix (Amsterdam) and read it back.
adb shell settings put secure location_mode 3 || true
for i in 1 2 3; do adb emu geo fix 4.895168 52.370216; sleep 2; done
fix='[ $# -ge 13 ] && near "$9" 52370216 && near "${10}" 4895168 && [ "${12}" -ge 1 ] && [ "${13}" = 1 ]'
wait_for "GPS fix in AXIOM's file" "$fix" || { adb emu geo fix 4.895168 52.370216; wait_for "GPS fix (second try)" "$fix"; }
# Without the permission, starting the app shows Android's own prompt (revoking stops the app).
adb shell pm revoke $PKG android.permission.ACCESS_FINE_LOCATION
adb shell pm revoke $PKG android.permission.ACCESS_COARSE_LOCATION || true
timeout 60 adb shell am start -W -n $PKG/android.app.NativeActivity || true
i=0; until adb shell dumpsys activity activities | grep -q GrantPermissionsActivity; do
  i=$((i+1)); [ $i -lt 15 ] || { echo "FAILED: no location permission prompt"; exit 1; }; sleep 2; done
echo "ok: Android's location prompt is showing"
adb exec-out screencap -p > device-prompt.png || true
