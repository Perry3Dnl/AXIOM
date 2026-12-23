#!/bin/sh
# Checked EXONOMS fixture, using the repository's existing Wasm host for both kernels.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
cd "$root"
fixture=benchmarks/segment-box/segment_box.axc
render=compiler/modules/axiom/game/render.axc
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT HUP INT TERM
# The renderer functions are private. Fail on source drift instead of exporting them,
# patching the renderer, or silently timing a substitute predicate.
for source in "$render" "$fixture"; do
    for definition in gk grelu gmin gabs gsep; do
        grep -q "^$definition(" "$source"
        # Select the declaration and its indented continuation (if any).
        sed -n "/^$definition(/{p; :body
            n; /^[[:blank:]]/{p; b body;}; q;}" "$source"
    done > "$scratch/$(basename "$source")"
done
diff -u "$scratch/render.axc" "$scratch/segment_box.axc"
grep -Fq 'rd == 0 ? true -> gsep(lx, ly, lz, vx, vy, vz, 2 * hx, 2 * hy, 2 * hz)' "$render"

build=tools/test/build
[ -x "$build/axs1" ] && [ -x "$build/axcheck" ] || sh tools/test/build.sh
run=""
case "$(uname -m)" in aarch64|arm64) ;; *) run=qemu-aarch64 ;; esac
$run "$build/axcheck" "$root/$fixture"
printf '%s\n%s\n' "$root/$fixture" "$scratch/segment.wasm" | $run "$build/axs1"
node web/wasm/run.mjs "$scratch/segment.wasm" </dev/null
