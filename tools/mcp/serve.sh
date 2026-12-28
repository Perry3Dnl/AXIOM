#!/bin/sh
# Start the AXIOM tool server for an MCP client (stdio transport): the command in .mcp.json.
# Builds the server first (tools/mcp/build.sh, a few seconds) when it is missing or older than its
# sources; build output goes to stderr, so stdout carries only the protocol. On a machine that is
# not ARM64 the server runs under qemu-aarch64 (apt install qemu-user).
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
out="$root/tools/mcp/build"
stale=no
[ -x "$out/axiom-mcp" ] && [ -x "$out/axiom-test" ] && [ -x "$out/axs1" ] || stale=yes
for f in tools/mcp/axiom_mcp.axc tools/test/axiom_test.axc core/native/self/axs.axc core/native/self/axcheck.axc compiler/modules/axiom/lookup.axc; do
  if [ "$stale" = no ] && [ "$root/$f" -nt "$out/axiom-mcp" ]; then stale=yes; fi
done
if [ "$stale" = yes ]; then sh "$root/tools/mcp/build.sh" >&2; fi
case "$(uname -m)" in aarch64|arm64) exec "$out/axiom-mcp" "$root" ;; esac
if ! command -v qemu-aarch64 >/dev/null 2>&1; then
  echo "axiom-mcp: this machine is not ARM64 and qemu-aarch64 is missing (apt install qemu-user)" >&2
  exit 1
fi
exec qemu-aarch64 "$out/axiom-mcp" "$root"
