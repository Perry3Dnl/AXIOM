#!/bin/sh
# Self-check for axcheck --list-modules: sh core/native/self/list-modules-check.sh [AXCHECK]
# Runs without Python: builds a temporary module tree and compares axcheck's exact stdout, in the
# format of compiler/axc.py --modules, for the normal case and for a duplicate module name passed
# with --path (root order and the ambiguous suffix). AXCHECK defaults to tools/test/build/axcheck.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
ax=${1:-"$root/tools/test/build/axcheck"}
case "$(uname -m)" in aarch64|arm64) run="" ;; *) run=qemu-aarch64 ;; esac
unset AXIOM_PATH || true
w=$(CDPATH= cd -- "$(mktemp -d)" && pwd -P)
trap 'rm -rf "$w"' EXIT
mods="$w/root/compiler/modules"
mkdir -p "$mods/axiom/nested" "$mods/Bad" "$w/extra/axiom"
: > "$mods/axiom/stats.axc"
: > "$mods/axiom/app_state.axc"
: > "$mods/axiom/nested/deep.axc"
: > "$mods/axiom/Bad.axc"
: > "$mods/axiom/notes.txt"
: > "$mods/Bad/x.axc"
: > "$mods/top.axc"
: > "$w/extra/axiom/stats.axc"
cat > "$w/normal.expected" <<EXP
axiom.app_state  $mods/axiom/app_state.axc
axiom.nested.deep  $mods/axiom/nested/deep.axc
axiom.stats  $mods/axiom/stats.axc
EXP
cat > "$w/dup.expected" <<EXP
axiom.app_state  $mods/axiom/app_state.axc
axiom.nested.deep  $mods/axiom/nested/deep.axc
axiom.stats  $w/extra/axiom/stats.axc  (also in $mods/axiom/stats.axc: ambiguous)
EXP
$run "$ax" --list-modules --cwd="$w/root" > "$w/normal.out"
diff -u "$w/normal.expected" "$w/normal.out"
$run "$ax" --list-modules --cwd="$w/root" --path="$w/extra" > "$w/dup.out"
diff -u "$w/dup.expected" "$w/dup.out"
echo "list-modules self-check passed"
