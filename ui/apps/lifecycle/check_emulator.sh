#!/bin/sh
# Target acceptance: AXIOM callbacks persist their own observations, including while paused.
set -eu
PKG=nl.perry3d.axiom.lifecycle
snap() {
  adb exec-out run-as "$PKG" cat files/0.axw > lifecycle-snap.bin 2>/dev/null || true
  od -An -t d8 -v lifecycle-snap.bin | tr -s ' \n' ' '
}
wait_for() {
  description=$1; predicate=$2; i=0
  while [ "$i" -lt 20 ]; do
    set -- $(snap)
    if [ "$#" -eq 7 ] && eval "$predicate"; then echo "ok: $description: $*"; return 0; fi
    sleep 1; i=$((i+1))
  done
  echo "FAILED: $description: $(snap)"; exit 1
}
timeout 60 adb shell am start -W -n "$PKG/android.app.NativeActivity"
wait_for "resume delivered" '[ "$1" -ge 1 ]'
adb shell input keyevent 66
wait_for "Enter down/up delivered" '[ "$4" -ge 2 ] && [ "$5" -eq 2 ] && [ "$6" -eq 1 ]'
# A held pointer must cancel when the activity loses focus/backgrounds.
adb shell input touchscreen motionevent DOWN 300 500
adb shell input keyevent 3
wait_for "pause and focus loss delivered without rendering" '[ "$2" -ge 1 ] && [ "$3" -ge 1 ] && [ "$7" -ge 1 ]'
timeout 60 adb shell am start -W -n "$PKG/android.app.NativeActivity"
wait_for "resume preserves app state" '[ "$1" -ge 2 ] && [ "$4" -ge 2 ]'
adb shell input keyevent 4
wait_for "Back delivered to opting-in app" '[ "$4" -ge 4 ] && [ "$5" -eq 1 ] && [ "$6" -eq 1 ]'
adb shell dumpsys activity activities | grep -E "mResumedActivity.*$PKG"
adb shell am force-stop "$PKG"
echo "ok: Android lifecycle/navigation target acceptance"
