#!/bin/sh
# Build axui, the AXIOM UI compiler written in EXONOMS: ui/axui/build/axui, an ARM64 Linux executable.
# axcheck (the shared checker) checks ui/axui/axui.axc followed by ui/axui/main.axc, then axs1 compiles them.
#   sh ui/axui/build.sh                     build it
#   sh ui/axui/build.sh --run ARGS...       build it, then run it with ARGS from the repository root
#   sh ui/axui/build.sh --program SRC OUT   build another program on top of axui's definitions:
#                                           ui/axui/axui.axc followed by SRC (with its own main), to OUT
#   sh ui/axui/build.sh --android APP OUT   build axui, then the app APP (.axu) as an Android library OUT
#                                           (.so): axui --target android, axcheck, axs (no Python, no NDK)
#   sh ui/axui/build.sh --android SRC.axc OUT --frame WxH [--with FILE]... [--package P]
#                                           the same for a hand-written UI program (axui --wrap)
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
if [ "${1:-}" = "--android" ]; then
  cd "$root"; mkdir -p "$(dirname "$3")"; prog="${3%.so}.axc"
  app=$2; lib=$3; shift 3
  case "$app" in *.axc) $run "$out/axui" --wrap "$app" "$@" -o "$prog" ;; *) $run "$out/axui" "$app" --target android -o "$prog" ;; esac
  $run "$root/tools/test/build/axcheck" --modules="$root/compiler/modules" --hints="$prog.hints" "$prog"
  printf -- '--path=%s\n--hints=%s\n%s\n%s\n' "$root/compiler/modules" "$prog.hints" "$prog" "$lib" | $run "$root/tools/test/build/axs1"
  exit 0
fi
if [ "${1:-}" = "--run" ]; then shift; cd "$root"; exec $run "$out/axui" "$@"; fi
echo "built $out/$name"
