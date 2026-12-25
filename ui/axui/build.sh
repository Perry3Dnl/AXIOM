#!/bin/sh
# Build axui, the AXIOM UI compiler written in EXONOMS: ui/axui/build/axui, an ARM64 Linux executable.
# axcheck (the shared checker) checks ui/axui/axui.axc followed by ui/axui/main.axc, then axs1 compiles them.
#   sh ui/axui/build.sh                     build it
#   sh ui/axui/build.sh --run ARGS...       build it, then run it with ARGS from the repository root
#   sh ui/axui/build.sh --program SRC OUT   build another program on top of axui's definitions:
#                                           ui/axui/axui.axc followed by SRC (with its own main), to OUT
# Builds axs1 and axcheck first when they are missing (tools/test/build.sh). On a machine that is not
# ARM64, qemu-aarch64 runs them and axui.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
out="$root/ui/axui/build"
run=""
case "$(uname -m)" in aarch64|arm64) ;; *) run=qemu-aarch64 ;; esac
[ -x "$root/tools/test/build/axs1" ] && [ -x "$root/tools/test/build/axcheck" ] || sh "$root/tools/test/build.sh" >/dev/null
mkdir -p "$out"
src="$root/ui/axui/main.axc"; name=axui
if [ "${1:-}" = "--program" ]; then src=$2; name=$(basename "$3" .axc); out=$(dirname "$3"); mkdir -p "$out"; fi
cat "$root/ui/axui/axui.axc" "$src" > "$out/$name.axc"
$run "$root/tools/test/build/axcheck" "$out/$name.axc"
printf '%s\n%s\n' "$out/$name.axc" "$out/$name" | $run "$root/tools/test/build/axs1" >/dev/null
chmod +x "$out/$name"
if [ "${1:-}" = "--run" ]; then shift; cd "$root"; exec $run "$out/axui" "$@"; fi
echo "built $out/$name"
