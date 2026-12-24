#!/bin/sh
# Bootstrap axs without Python or the C engine: the checked-in seed (core/native/self/seed/axs, an
# ARM64 Linux build of axs) compiles core/native/self/axs.axc, and that result compiles it again.
# When the source and the seed agree the two builds are byte-identical at once; after a change to
# axs.axc a third build must equal the second (the fixed point), or the bootstrap fails.
#   sh core/native/self/seed/build.sh OUTPUT      writes axs1 to OUTPUT
# On a machine that is not ARM64, qemu-aarch64 runs the seed (apt install qemu-user).
set -eu
if [ "$#" -ne 1 ]; then
    printf '%s\n' 'usage: sh core/native/self/seed/build.sh OUTPUT' >&2
    exit 2
fi
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
src="$here/../axs.axc"
out=$1
run=""
case "$(uname -m)" in aarch64|arm64) ;; *) run=qemu-aarch64 ;; esac
stage() { # compiler output
    printf '%s\n%s\n' "$src" "$2" | $run "$1" >/dev/null
    chmod +x "$2"
}
stage "$here/axs" "$out.stage1"
stage "$out.stage1" "$out.stage2"
if ! cmp -s "$out.stage1" "$out.stage2"; then
    stage "$out.stage2" "$out.stage3"
    if ! cmp -s "$out.stage2" "$out.stage3"; then
        printf '%s\n' "seed/build.sh: no fixed point: stage 2 and stage 3 of axs differ" >&2
        exit 1
    fi
    rm -f "$out.stage3"
fi
mv "$out.stage2" "$out"
rm -f "$out.stage1"
