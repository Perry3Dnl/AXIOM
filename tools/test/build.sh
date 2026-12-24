#!/bin/sh
# Build the AXIOM test runner: tools/test/build/axiom-test, an ARM64 Linux executable, and axs1, the
# AXIOM-written compiler it uses for the test programs, and axcheck, the shared checker. This is the
# documented bootstrap (core/native/self/README.md): the engine runs axs.axc once to write axs1. Then
# axcheck checks the runner and axs1 compiles it, the same two steps as
# core/native/self/compile-checked.sh.
# On a machine that is not ARM64, qemu-aarch64 runs axs1 and the runner (apt install qemu-user).
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
out="$root/tools/test/build"
run=""
case "$(uname -m)" in aarch64|arm64) ;; *) run=qemu-aarch64 ;; esac
mkdir -p "$out"
make -s -C "$root/axiom_adapter" axiom-host
python3 "$root/compiler/axc.py" "$root/core/native/self/axs.axc" -o "$out/axs.axiom"
printf '%s\n%s\n' "$root/core/native/self/axs.axc" "$out/axs1" | "$root/axiom_adapter/axiom-host" "$out/axs.axiom" >/dev/null
chmod +x "$out/axs1"
# axcheck, the checker written in AXIOM (self-hosting stage 4): the shared checker in front of every
# native compilation. axs1 compiles it, then it checks its own source; a refusal removes it.
printf '%s\n%s\n' "$root/core/native/self/axcheck.axc" "$out/axcheck" | $run "$out/axs1" >/dev/null
chmod +x "$out/axcheck"
if ! $run "$out/axcheck" "$root/core/native/self/axcheck.axc"; then rm -f "$out/axcheck"; exit 1; fi
$run "$out/axcheck" "$root/tools/test/axiom_test.axc"
printf '%s\n%s\n' "$root/tools/test/axiom_test.axc" "$out/axiom-test" | $run "$out/axs1" >/dev/null
chmod +x "$out/axiom-test"
# Refresh the worker-pack copies when this checkout is a worker sandbox: /work/tools/bin/axs1,
# axcheck and axiom-test exec /work/tools/build/*, so without this a worker that rebuilt here to
# probe its own compiler change would keep running the stale base-commit tools through the
# documented wrapper path (suggestion S-0070). The repo's own outputs in "$out" stay primary; a
# pack that is absent or unwritable only skips the refresh with a note, and a failed build never
# reaches this code, so a half-built tool never replaces a pack copy.
pack_tools=$(dirname "$root")/tools/build
if [ -d "$pack_tools" ] && [ "$pack_tools" != "$out" ]; then
  refreshed=""
  for tool in axs1 axcheck axiom-test; do
    if cp -f "$out/$tool" "$pack_tools/$tool" && chmod +x "$pack_tools/$tool"; then
      refreshed="$refreshed $tool"
    else
      echo "warning: could not refresh $pack_tools/$tool" >&2
    fi
  done
  echo "refreshed$refreshed in $pack_tools (pack wrappers serve the rebuilt tools)"
fi
echo "built $out/axiom-test and $out/axcheck"
