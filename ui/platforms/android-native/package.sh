#!/bin/sh
# Package the directly emitted ARM64 library into an APK with Android's own packaging tools only:
# aapt2 (manifest), zip (store the library), zipalign (16 KiB page alignment), apksigner.
# No Gradle, no Java/Kotlin sources, no dexer: the APK has no classes.dex at all.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
LIB=${1:?usage: package.sh libaxiom_native.so out.apk keystore [AndroidManifest.xml]}
OUT=${2:?}
KS=${3:?}
MANIFEST=${4:-$HERE/app/src/main/AndroidManifest.xml}
BT=${ANDROID_HOME:?}/build-tools/35.0.0
JAR=$ANDROID_HOME/platforms/android-35/android.jar
WORK=$(mktemp -d)
"$BT/aapt2" link -o "$WORK/base.apk" --manifest "$MANIFEST" -I "$JAR"
mkdir -p "$WORK/stage/lib/arm64-v8a"
cp "$LIB" "$WORK/stage/lib/arm64-v8a/libaxiom_native.so"
(cd "$WORK/stage" && zip -q -0 -X "$WORK/base.apk" lib/arm64-v8a/libaxiom_native.so)
"$BT/zipalign" -f -P 16 4 "$WORK/base.apk" "$WORK/aligned.apk"
"$BT/zipalign" -c -P 16 4 "$WORK/aligned.apk"
# Release/preview workflows may supply a persistent private signing identity.
# Preserve the existing ephemeral CI contract for other callers.
if [ -n "${AXIOM_ANDROID_STORE_PASSWORD:-}" ]; then
  : "${AXIOM_ANDROID_KEY_ALIAS:?persistent signing requires a key alias}"
  export AXIOM_ANDROID_STORE_PASSWORD
  "$BT/apksigner" sign --ks "$KS" --ks-key-alias "$AXIOM_ANDROID_KEY_ALIAS" --ks-pass env:AXIOM_ANDROID_STORE_PASSWORD --key-pass env:AXIOM_ANDROID_STORE_PASSWORD --out "$OUT" "$WORK/aligned.apk"
else
  "$BT/apksigner" sign --ks "$KS" --ks-pass pass:android --key-pass pass:android --out "$OUT" "$WORK/aligned.apk"
fi
"$BT/apksigner" verify "$OUT"
rm -rf "$WORK"
