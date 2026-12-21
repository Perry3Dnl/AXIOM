#!/bin/sh
# Build exco, the company tool (company/build/exco, a Linux ARM64 executable written by axs, the
# AXIOM compiler written in AXIOM), and run the company's tests: the module tests through the AXIOM
# test runner and the work loop end to end. On a machine that is not ARM64, qemu-aarch64 runs them.
# Needs tools/test/build (sh tools/test/build.sh).
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
out="$root/company/build"
run=""; q=""
case "$(uname -m)" in aarch64|arm64) ;; *) run=qemu-aarch64; q=qemu ;; esac
mkdir -p "$out"
axs="$root/tools/test/build/axs1"
build() { # source, output, module roots...
  src=$1; exe=$2; shift 2
  python3 "$root/compiler/axc.py" "$src" -o "$exe.axiom" $(for p in "$@"; do printf ' --path=%s' "$p"; done)
  { for p in "$@"; do printf -- '--path=%s\n' "$p"; done; printf '%s\n%s\n' "$src" "$exe"; } | $run "$axs" >/dev/null
  chmod +x "$exe"; rm -f "$exe.axiom"
}
build "$root/company/exco.axc" "$out/exco" "$root/company/modules" "$root/compiler/modules"
build "$root/company/tests/workloop.axc" "$out/workloop" "$root/compiler/modules"
echo "built $out/exco"
[ "${1:-}" = "--no-test" ] && exit 0
$run "$root/tools/test/build/axiom-test" --root="$root" --path="$root/company/modules" "$root/company/tests"
scratch=$(mktemp -d); trap 'rm -rf "$scratch"' EXIT
$run "$out/workloop" "$root/company" "$out/exco" "$scratch/company" $q
