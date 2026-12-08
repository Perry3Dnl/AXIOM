#!/bin/sh
# Supported bootstrap entry: the shared semantic checker always runs first.
# This is compile-time orchestration; generated applications have no dependency on it.
set -eu
if [ "$#" -ne 3 ]; then
    printf '%s\n' 'usage: sh compile-checked.sh /path/to/native-axs source.axc output' >&2
    exit 2
fi
compiler=$1
source_file=$2
output_file=$3
root=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
check_root=${TMPDIR:-$PWD}
if [ ! -d "$check_root" ]; then check_root=$PWD; fi
check_dir=$(mktemp -d "$check_root/axiom-function-check.XXXXXX")
trap 'rm -rf "$check_dir"' EXIT HUP INT TERM
python3 "$root/compiler/axc.py" "$source_file" -o "$check_dir/checked.axiom"
printf '%s\n%s\n' "$source_file" "$output_file" | "$compiler"
