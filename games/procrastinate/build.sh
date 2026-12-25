#!/bin/sh
# Build Procrastinate for the browser: games/procrastinate/build/ gets procrastinate.wasm (written by
# axs, the EXONOMS compiler written in EXONOMS) and the web host pages. Then serve that folder and
# open play.html. On a machine that is not ARM64, qemu-aarch64 runs axs1 (apt install qemu-user).
# With --site=OUT --page=DIR --header=FILE it also fills OUT with the page for a website: site.axc
# copies the game and the site's page files (DIR: index.html, play.js, game.css, manifest.webmanifest, icon-192.png, icon-512.png) and puts the site
# header (FILE) into index.html.
# With --android it also writes build/libprocrastinate.so, the game as an Android library for a phone
# (ARM64): axs writes it whole, with the graphics card host axiom.game.android inside. Package it
# with ui/platforms/android-native/package.sh and games/procrastinate/android/AndroidManifest.xml.
set -eu
site="" page="" header="" android=""
for a in "$@"; do
  case "$a" in --site=*) site=${a#--site=} ;; --page=*) page=${a#--page=} ;; --header=*) header=${a#--header=} ;; --android) android=1 ;;
    *) echo "usage: sh build.sh [--site=OUT --page=DIR --header=FILE] [--android]" >&2; exit 2 ;; esac
done
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
out="$root/games/procrastinate/build"
run=""
case "$(uname -m)" in aarch64|arm64) ;; *) run=qemu-aarch64 ;; esac
[ -x "$root/tools/mcp/build/axs1" ] && [ -x "$root/tools/mcp/build/axcheck" ] || sh "$root/tools/mcp/build.sh"
mkdir -p "$out"
# The shared checker first (AGENTS.md rule 3; axcheck, written in EXONOMS), then axs.
$run "$root/tools/mcp/build/axcheck" --path="$root/games/modules" "$root/games/procrastinate/procrastinate.axc"
printf -- '--path=%s\n--path=%s\n%s\n%s\n' "$root/compiler/modules" "$root/games/modules" \
  "$root/games/procrastinate/procrastinate.axc" "$out/procrastinate.wasm" | $run "$root/tools/mcp/build/axs1"
cp "$root/web/wasm/app.html" "$root/web/wasm/axiom-wasm.mjs" "$root/web/wasm/device.mjs" "$root/web/wasm/gpu.mjs" "$root/web/wasm/stats.mjs" "$out/"
cp "$root/games/procrastinate/play.html" "$out/"
if [ -n "$android" ]; then
  printf -- '--path=%s\n--path=%s\n%s\n%s\n' "$root/compiler/modules" "$root/games/modules" \
    "$root/games/procrastinate/procrastinate.axc" "$out/libprocrastinate.so" | $run "$root/tools/mcp/build/axs1"
fi
if [ -n "$site" ]; then
  $run "$root/tools/mcp/build/axcheck" "$root/games/procrastinate/site.axc"
  printf '%s\n%s\n' "$root/games/procrastinate/site.axc" "$out/site" | $run "$root/tools/mcp/build/axs1" >/dev/null
  chmod +x "$out/site"
  mkdir -p "$site"
  $run "$out/site" "$out" "$page" "$site" "$header"
fi
echo "built $out: serve it (for example python3 -m http.server -d $out) and open play.html"
