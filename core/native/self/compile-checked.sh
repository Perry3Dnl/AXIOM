#!/bin/sh
# Supported bootstrap entry: the shared semantic checker always runs first.
# The checker is axcheck, written in AXIOM (core/native/self/axcheck.axc, built by
# tools/test/build.sh); AXCHECK names another build of it. On a machine that is not ARM64,
# qemu-aarch64 runs it. This is compile-time orchestration; generated applications have no
# dependency on it.
set -eu
if [ "$#" -ne 3 ]; then
    printf '%s\n' 'usage: sh compile-checked.sh /path/to/native-axs source.axc output' >&2
    exit 2
fi
compiler=$1
source_file=$2
output_file=$3
root=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
checker=${AXCHECK:-$root/tools/test/build/axcheck}
if [ ! -x "$checker" ]; then
    printf '%s\n' "compile-checked.sh: no checker at $checker (build it: sh tools/test/build.sh)" >&2
    exit 2
fi
run=""
case "$(uname -m)" in aarch64|arm64) ;; *) run=qemu-aarch64 ;; esac
# The checker also writes the JSON hints axs needs for enc(Json, …) / dec(Json[T], …) (axs.axc, section JSON).
hints=$(mktemp)
trap 'rm -f "$hints"' EXIT
$run "$checker" --cwd="$PWD" --hints="$hints" "$source_file"
printf '%s\n%s\n%s\n' "--hints=$hints" "$source_file" "$output_file" | "$compiler"
