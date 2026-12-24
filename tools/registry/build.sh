#!/bin/sh
# Build the registry generator (tools/gen_registry.axc, EXONOMS) and run it from the repository root.
#   sh tools/registry/build.sh            write the generated files
#   sh tools/registry/build.sh --check    fail, naming each reason, if registry.json is invalid or a file is stale
#   sh tools/registry/build.sh --fixtures=registry/fixtures   every invalid fixture must be rejected
# Needs axs1 and axcheck (sh tools/test/build.sh). On a machine that is not ARM64, qemu-aarch64 runs them.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
out="$root/tools/registry/build"
run=""
case "$(uname -m)" in aarch64|arm64) ;; *) run=qemu-aarch64 ;; esac
mkdir -p "$out"
cd "$root"
$run tools/test/build/axcheck tools/gen_registry.axc
printf '%s\n%s\n' "$root/tools/gen_registry.axc" "$out/gen_registry" | $run tools/test/build/axs1 >/dev/null
chmod +x "$out/gen_registry"
exec $run "$out/gen_registry" "$@"
