#!/bin/sh
# Transitional comparison only. Never count hybrid execution as native-only.
set -eu
cd "$(dirname "$0")/../.."
root=$PWD
dir="$root/benchmarks/exact-determinism"
out="$1"
mkdir -p "$out"
out=$(cd "$out" && pwd)
host="$root/axiom_adapter/axiom-host"
export AXIOM_THREADS=1
python3 -I compiler/axc.py "$dir/suite.axc" -o "$out/suite.axiom"
python3 compiler/axnative.py "$out/suite.axiom" -o "$out/suite.so" --report > "$out/native-report.txt"
for mode in hosted hybrid; do
  if [ "$mode" = hybrid ]; then
    set -- --native "$out/suite.so"
  else
    set --
  fi
  "$host" "$@" "$out/suite.axiom" > "$out/$mode.txt"
  for i in 1 2 3; do
    "$host" "$@" "$out/suite.axiom" > "$out/repeat.txt"
    cmp "$out/$mode.txt" "$out/repeat.txt"
  done
  "$host" "$@" --record "$out/$mode.trace" "$out/suite.axiom" > "$out/record.txt"
  cmp "$out/$mode.txt" "$out/record.txt"
  "$host" "$@" --replay "$out/$mode.trace" "$out/suite.axiom" > "$out/replay.txt"
  cmp "$out/$mode.txt" "$out/replay.txt"
  grep -Fx 'ALL PASS' "$out/$mode.txt"
  test "$(grep -c 'budgets=PASS$' "$out/$mode.txt")" -eq 6
done
cmp "$out/hosted.txt" "$out/hybrid.txt"
"$host" --native "$out/suite.so" --replay "$out/hosted.trace" "$out/suite.axiom" > "$out/cross-replay.txt"
cmp "$out/hosted.txt" "$out/cross-replay.txt"
AXIOM_NATIVE_STATS=1 "$host" --native "$out/suite.so" "$out/suite.axiom" > "$out/stats-output.txt" 2> "$out/native-stats.txt"
cmp "$out/hosted.txt" "$out/stats-output.txt"
cat "$out/hosted.txt" "$out/native-report.txt" "$out/native-stats.txt"
printf '%s\n' 'TRANSITIONAL MODE PARITY PASS'
if [ "$(uname -m)" = aarch64 ]; then
  if python3 core/native/arm64/bytecode_native.py "$out/suite.axiom" -o "$out/suite-native" > "$out/direct-report.txt" 2>&1; then
    if "$out/suite-native" > "$out/direct.txt" 2>> "$out/direct-report.txt" && cmp "$out/hosted.txt" "$out/direct.txt"; then
      printf '%s\n' 'DIRECT BASIC OUTPUT PASS; native record/replay and resource contract still require verification'
    else
      printf '%s\n' 'DIRECT NATIVE BLOCKED: execution or output mismatch'
    fi
  else
    printf '%s\n' 'DIRECT NATIVE BLOCKED: unsupported lowering'
  fi
  cat "$out/direct-report.txt"
else
  printf '%s\n' 'DIRECT NATIVE BLOCKED: no complete Linux x86-64 suite emitter'
fi
