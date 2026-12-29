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
  $run "$root/tools/test/build/axcheck" $(for p in "$@"; do printf -- '--path=%s ' "$p"; done) "$src"
  { for p in "$@"; do printf -- '--path=%s\n' "$p"; done; printf '%s\n%s\n' "$src" "$exe"; } | $run "$axs" >/dev/null
  chmod +x "$exe"
}
build "$root/company/exco.axc" "$out/exco" "$root/company/modules" "$root/compiler/modules"
build "$root/company/tests/workloop.axc" "$out/workloop" "$root/compiler/modules"
build "$root/company/advisor.axc" "$out/advisor" "$root/company/modules" "$root/compiler/modules"
build "$root/company/codex.axc" "$out/codex" "$root/company/modules" "$root/compiler/modules"
build "$root/company/exam.axc" "$out/exam" "$root/compiler/modules"
build "$root/company/steps.axc" "$out/steps" "$root/company/modules" "$root/compiler/modules"
# relay and practice read JSON into records: the checker tells the compiler which ones (--hints).
roots="--path=$root/company/modules --path=$root/compiler/modules"
$run "$root/tools/test/build/axcheck" --hints="$out/relay.hints" $roots "$root/company/relay.axc"
printf "%s\n" --hints="$out/relay.hints" $roots "$root/company/relay.axc" "$out/relay" | $run "$axs" >/dev/null; chmod +x "$out/relay"
$run "$root/tools/test/build/axcheck" --hints="$out/practice.hints" $roots "$root/company/practice.axc"
printf "%s\n" --hints="$out/practice.hints" $roots "$root/company/practice.axc" "$out/practice" | $run "$axs" >/dev/null; chmod +x "$out/practice"
[ "${1:-}" = "--no-test" ] && exit 0
$run "$root/tools/test/build/axiom-test" --root="$root" --path="$root/company/modules" "$root/company/tests"
scratch=$(mktemp -d); trap 'rm -rf "$scratch"' EXIT
$run "$out/workloop" "$root/company" "$out/exco" "$scratch/company" $q
mkdir "$scratch/exam"; $run "$out/exam" self "$root/company/exam" "$root/tools/test/build" "$scratch/exam"
# The tasks are judged through links, as in a work session.
d="$scratch/practice"; mkdir -p "$d/w"; ln -s "$root" "$d/axiom"; ln -s "$root/tools/test/build" "$d/tools"; cp -r "$root/company/practice" "$d/tasks"; $run "$out/practice" self "$d"
