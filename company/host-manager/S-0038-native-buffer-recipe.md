# S-0038 native buffer recipe in the host-manager worker pack

Reviewed host-manager snapshot: `3496f73588f19a266b5a9deabc16b4170008123b`.
Patch: `S-0038-native-buffer-recipe.patch` (sha256 `79660e48ed09103361256886baef395534415a20fcd1257d8fa7bfc7de017d3a`).
It edits `deploy/company/worker.sh` (the worker pack text `TOOLS` heredoc) and adds
`deploy/company/test-pack-buffer.sh`.

Apply from the snapshot root and test:

    git apply --check --whitespace=error-all -p1 S-0038-native-buffer-recipe.patch
    git apply -p1 S-0038-native-buffer-recipe.patch
    bash deploy/company/test-pack-buffer.sh   # pack buffer recipe: 22 checks passed

The pack text now says: concatenate the `.axc` files under one `main` (module root on an `axs1`
stdin line `--path=DIR`); `native_load`/`device_*` compile only to `.wasm` and Linux `.elf`
refuses them; the host calls `setup(W,H,WORDS)` before run; without setup the buffer is 0 words so
`native_load` fails; `axiom-test --wasm` and `web/wasm/run.mjs` do not call setup (S-0040); `axs1`
leaves `.elf` at mode 644 so `chmod +x` is needed.

Verified in C-1524 (W-0386) on AXIOM base `39e973d94f6ed49c4a68c189f204c1d7e970d0b2`:
- `.elf` build of a `native_load` program: `axs1` exit 1, "app calls (native_*, device_*) are
  compiled for the WebAssembly target only (.wasm output)";
- `.wasm` build (module root `--path=compiler/modules` on stdin): exit 0; `run.mjs` without setup
  exit 1; `axiom-test --wasm` without setup exit 1; driven with `setup(4,4,16)` prints `0`, exit 0;
  same `.wasm` without setup exit 1;
- plain `.elf`: mode 644, `qemu-aarch64` exit 1 before `chmod +x` and exit 0 after (mode 755).
Recipe in AXIOM `docs/TESTING.md` (C-1009/C-1260/C-1385). On the patched snapshot, `bash -n` passes,
all 12 `deploy/company/test-*.sh` exit 0, and `worker.sh --selftest-board` / `--selftest-model` pass.
