#!/bin/sh
# Assemble AXIOM fixture entry points with the unchanged application definitions.
# Only orchestration and expected process-failure checks live outside AXIOM.
set -eu
cd "$(dirname "$0")/../.."
root=$PWD
dir="$root/benchmarks/wafer-scan"
host="$root/axiom_adapter/axiom-host"
tmp=$(mktemp -d "$dir/.verify.XXXXXX")
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
compile() { python3 -I "$root/compiler/axc.py" "$1" -o "$2"; }
# Keep generated source alongside the application so relative imports resolve.
src="$dir/.verify-$$.axc"
trap 'rm -f "$src"; rm -rf "$tmp"' EXIT HUP INT TERM
sed '/^main =/,$d' "$dir/wafer_scan.axc" > "$tmp/prefix"
for fixture in "$dir"/tests/*.axc; do
    name=$(basename "$fixture" .axc)
    cat "$tmp/prefix" "$fixture" > "$src"
    compile "$src" "$tmp/check.axiom"
    case "$name" in
      precision_failure) expected='!Precision';;
      overlap_failure) expected='!Overlap';;
      *) expected='';;
    esac
    if "$host" "$tmp/check.axiom" > "$tmp/out" 2>&1; then
        test -z "$expected"
        test "$(cat "$tmp/out")" = "PASS $name"
    else
        test -n "$expected"
        grep -F -- "$expected" "$tmp/out" >/dev/null
    fi
    printf 'PASS %s\n' "$name"
done
compile "$dir/wafer_scan.axc" "$tmp/demo.axiom"
actual=$("$host" "$tmp/demo.axiom")
expected='Total wafer scan time: 733.461 ms
Sequence: 102 -> 105 -> 103 -> 104 -> 101 -> 106'
test "$actual" = "$expected"
printf '%s\n' "$actual" 'PASS demo' '9/9 passed'
