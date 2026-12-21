#!/bin/sh
# Build the AXIOM tool server: tools/mcp/build/axiom-mcp, an ARM64 Linux executable, axs1, the
# AXIOM-written compiler it uses as its second native compiler, and axiom-test, the test runner. This is the documented bootstrap
# (core/native/self/README.md): the engine runs axs.axc once to write axs1. Then axcheck, the shared
# checker written in AXIOM, checks the server and axs1 compiles it, the same two steps as core/native/self/compile-checked.sh.
# On a machine that is not ARM64, qemu-aarch64 runs axs1 (apt install qemu-user).
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
out="$root/tools/mcp/build"
run=""
case "$(uname -m)" in aarch64|arm64) ;; *) run=qemu-aarch64 ;; esac
mkdir -p "$out"
make -s -C "$root/axiom_adapter" axiom-host
python3 "$root/compiler/axc.py" "$root/core/native/self/axs.axc" -o "$out/axs.axiom"
printf '%s\n%s\n' "$root/core/native/self/axs.axc" "$out/axs1" | "$root/axiom_adapter/axiom-host" "$out/axs.axiom" >/dev/null
chmod +x "$out/axs1"
# axcheck, the shared checker written in AXIOM: axs1 compiles it, then it checks its own source.
printf '%s\n%s\n' "$root/core/native/self/axcheck.axc" "$out/axcheck" | $run "$out/axs1" >/dev/null
chmod +x "$out/axcheck"
if ! $run "$out/axcheck" "$root/core/native/self/axcheck.axc"; then rm -f "$out/axcheck"; exit 1; fi
$run "$out/axcheck" "$root/tools/mcp/axiom_mcp.axc"
printf '%s\n%s\n' "$root/tools/mcp/axiom_mcp.axc" "$out/axiom-mcp" | $run "$out/axs1" >/dev/null
chmod +x "$out/axiom-mcp"
# The AXIOM test runner (tools/test/axiom_test.axc), which the tool axiom_test runs.
$run "$out/axcheck" "$root/tools/test/axiom_test.axc"
printf '%s\n%s\n' "$root/tools/test/axiom_test.axc" "$out/axiom-test" | $run "$out/axs1" >/dev/null
chmod +x "$out/axiom-test"
echo "built $out/axiom-mcp, $out/axiom-test and $out/axcheck"
