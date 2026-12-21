#!/bin/sh
# Build the parity tool (tools/parity/parity.axc) and axcheck, the checker written in AXIOM, into
# tools/parity/build. Same bootstrap as tools/test/build.sh: the engine runs axs.axc once to write
# axs1, then axs1 compiles both programs. On a machine that is not ARM64, qemu-aarch64 runs them.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
out="$root/tools/parity/build"
run=""
case "$(uname -m)" in aarch64|arm64) ;; *) run=qemu-aarch64 ;; esac
mkdir -p "$out"
make -s -C "$root/axiom_adapter" axiom-host
python3 "$root/compiler/axc.py" "$root/core/native/self/axs.axc" -o "$out/axs.axiom"
printf '%s\n%s\n' "$root/core/native/self/axs.axc" "$out/axs1" | "$root/axiom_adapter/axiom-host" "$out/axs.axiom" >/dev/null
chmod +x "$out/axs1"
for p in core/native/self/axcheck tools/parity/parity; do
  n=$(basename "$p")
  printf '%s\n%s\n' "$root/$p.axc" "$out/$n" | $run "$out/axs1" >/dev/null
  chmod +x "$out/$n"
  # The shared checker: axcheck, built first, checks itself and the parity tool.
  $run "$out/axcheck" "$root/$p.axc"
done
echo "built $out/parity and $out/axcheck"
