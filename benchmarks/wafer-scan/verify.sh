#!/bin/sh
# The example plan and all checks, compiled by axs: wafer_test.axc through axiom-test.
set -eu
cd "$(dirname "$0")/../.."
[ -x tools/test/build/axiom-test ] || sh tools/test/build.sh
run=""
case "$(uname -m)" in aarch64|arm64) ;; *) run=qemu-aarch64 ;; esac
$run tools/test/build/axiom-test benchmarks/wafer-scan
