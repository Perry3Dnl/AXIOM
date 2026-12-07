#!/bin/sh
# Build the headless Linux probe; compiler bootstrap is shared with Windows.
set -eu
[ "$#" -eq 2 ] || { echo 'usage: build-storage.sh SOURCE.axc OUTPUT' >&2; exit 2; }
root=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
work=$(mktemp -d "${TMPDIR:-.}/axiom-storage.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
sh "$root/core/native/device/compile-storage.sh" "$1" "$work/app.o"
as --64 -o "$work/files.o" "$root/core/native/linux/files.S"
as --64 -o "$work/entry.o" "$root/core/native/linux/entry.S"
ld -z noexecstack --build-id=none -o "$2" "$work/entry.o" "$work/app.o" "$work/files.o"
