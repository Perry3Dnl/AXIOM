#!/bin/sh
set -eu
verify=$1
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT HUP INT TERM
first='(8/(3-(8/3)))'
third='(6/(1-(3/4)))'
write_case() { printf '%s\n%s\n%s\n' "$1" "$2" "$3" > "$work/out"; }
accept() { timeout 10s "$verify" "$work/out"; }
reject() {
    rc=0
    timeout 10s "$verify" "$work/out" || rc=$?
    if [ "$rc" -ne 1 ]; then
        printf 'FAIL expected semantic rejection (1), got %s\n' "$rc" >&2
        exit 1
    fi
}
write_case "$first" 'No solution' "$third"
accept
printf '%s\r\n%s\r\n%s' "$first" 'No solution' "$third" > "$work/out"
accept
# Wrong value with the right leaves.
write_case '((3+3)+(8+8))' 'No solution' "$third"
reject
# Correct value but wrong leaves.
write_case '((6+6)+(6+6))' 'No solution' "$third"
reject
# Division by zero, invalid operator, malformed parentheses and non-digit token.
write_case '(8/(3-(3/1)))' 'No solution' "$third"
reject
write_case '(8/(3^(8/3)))' 'No solution' "$third"
reject
write_case '(8/(3-(8/3))(' 'No solution' "$third"
reject
write_case '(x/(3-(8/3)))' 'No solution' "$third"
reject
write_case "$first" 'solution' "$third"
reject
write_case "$first" 'No solution' "$first"
reject
write_case "$first" 'No solution' "$third"
printf '\n' >> "$work/out"
reject
printf '%s\n%s\n' "$first" 'No solution' > "$work/out"
reject
printf 'PASS verifier rejection fixtures\n'
