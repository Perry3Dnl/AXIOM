#!/bin/sh
# Build Procrastinate for the browser: games/procrastinate/build/ gets procrastinate.wasm (written by
# axs, the EXONOMS compiler written in EXONOMS) and the web host pages. Then serve that folder and
# open play.html. On a machine that is not ARM64, qemu-aarch64 runs axs1 (apt install qemu-user).
set -eu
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
echo "built $out: serve it (for example python3 -m http.server -d $out) and open play.html"
