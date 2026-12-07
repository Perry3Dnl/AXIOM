#!/bin/sh
# Build the Windows x86-64 demo zip: three AXIOM apps, each one direct-machine-code .exe.
# Usage: sh core/native/windows/build-demo.sh OUTPUT.zip
# Transitional bootstrap (Python emits the bytes); the .exe files contain no C, runtime or interpreter.
set -eu
[ "$#" -eq 1 ] || { echo "usage: $0 OUTPUT.zip" >&2; exit 2; }
root=$(cd "$(dirname "$0")/../../.." && pwd)
out=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
dir="$tmp/AXIOM-Windows-Demo"
mkdir -p "$dir"
app="python3 $root/core/native/windows/app.py"
$app "$root/ui/apps/buoyancy/particles.axc" --source-prefix "$root/core/physics/dddb/dynamic.axc" \
    --buffer-words 147456 --frame 512x896 --touch-events --fps-cap 60 \
    --title "AXIOM Buoyancy Lab" -o "$dir/AXIOM Buoyancy Lab.exe"
$app "$root/ui/platforms/android-native/lab.axc" --title "AXIOM Lab" -o "$dir/AXIOM Lab.exe"
python3 "$root/ui/axui/axui.py" "$root/ui/apps/perry/ui_test.axu" -o "$tmp/ui_test.axc" >/dev/null
$app "$tmp/ui_test.axc" --frame 180x320 --title "AXIOM UI Test" -o "$dir/AXIOM UI Test.exe"
cp "$root/core/native/windows/DEMO-README.txt" "$dir/README.txt"
rm -f "$out"
(cd "$tmp" && python3 -c 'import sys,zipfile,os
z=zipfile.ZipFile(sys.argv[1],"w",zipfile.ZIP_DEFLATED)
for f in sorted(os.listdir("AXIOM-Windows-Demo")): z.write("AXIOM-Windows-Demo/"+f)' "$out")
echo "wrote $out"
