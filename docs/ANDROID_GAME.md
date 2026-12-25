# Procrastinate as a native Android app: the plan

Status: steps 1 (installable web app) and 2 (app calls on ARM64) done; steps 3 to 6 planned. Perry asked for "an Android build"
(2026-12-21). The first answer is the play page installed as an app (SymbiosisAgents PR 205): an icon
on the home screen, full screen, landscape. This file plans the second answer: an APK that axs writes
itself, with no Java, no C and no browser in between.

## What exists

- **axs writes AArch64 Linux executables** (`core/native/self/axs.axc`, section "the executable"):
  static ELF, code at `base()` 0x400000, data after it, then fixed regions: eval stack, the app
  buffer (`native_load`/`native_store`, at 0x14001000), heap 0x20000000..0x60000000. Every address is
  absolute. App calls other than load, store, ms and us are refused for this target.
- **axs writes GLSL ES 3.00** for `ui_pixel` and its callees (section "GPU pixel functions"). WebGL2
  is GLSL ES 3.00, so the same shader runs on Android's OpenGL ES 3.
- **The browser host** (`web/wasm/gpu.mjs`, JavaScript) sets the GPU up, uploads the scene words
  and the overlay frame, and draws; `app.html`/`play.js` turn touches and keys into `ui_*` calls.
- **A direct Android path** (`ui/platforms/android-native`): an APK with no classes.dex, a
  NativeActivity and an ELF shared library, packaged with aapt2, zip, zipalign and apksigner. Its
  compiler is the bootstrap Python one for a scalar subset, so it cannot build the game.

## Steps

1. **Installable web app.** Done (site PR 205, AXIOM `site.axc` copies the manifest and icons).
2. **App calls on ARM64.** Done. `native_get`/`native_set` (32 slots), `native_fill`/
   `native_clear`/`native_frame` (one RGBA frame of up to 2048 x 2048) compile to machine routines
   over fixed regions in the BSS gap (0x14400000 .. 0x15700000), with the bounds of the
   WebAssembly target. One new app call, `native_c(f, a1 .. a7)` (registry code 24, effect
   `>Platform`), reaches everything else: f 0 sets the frame size, 1 gives the address of the app
   buffer, the frame or a 1 MiB byte scratch area (so GL can read them where they are), 2 and 4
   write and read a scratch byte, 5 and 6 a 32-bit scratch word, 3 sets an extra C argument (the
   eighth and later), 7 reads a frame pixel. From 16 it calls imported platform function f - 16
   with AAPCS64 (seven arguments in registers, extra ones from function 3); a Linux executable
   imports none, so those are a Range failure there. The WebAssembly target refuses `native_c`.
   Test: `compiler/tests/axs-native/app_calls_native_test.axc`.
3. **Return kinds for C calls.** An int-returning C function leaves the upper half of x0
   undefined; the import table that step 4 adds records each function's return kind (pointer,
   int32, void) so `native_c` hands AXIOM a correct whole number.
4. **An Android shared library from axs.** An output path ending in `.so` gives an ELF shared
   object: a small position-independent start (written by axs) maps the program image at its fixed
   addresses (`mmap` with `MAP_FIXED_NOREPLACE`), so the rest of the compiler stays as it is; a
   dynamic section names libandroid, libEGL, libGLESv3 and liblog, and their functions fill the
   table that `native_c` calls through; `ANativeActivity_onCreate` is exported and stores each
   callback's arguments for the program (window created, input queue, pause, resume, destroy).
   The game runs on its own thread, started with `clone`, as the direct path does.
5. **The host in AXIOM.** A module `axiom.game.android` does what `gpu.mjs` and `play.js` do:
   EGL display, context (ES 3) and window surface; compiles axs's GLSL; uploads the scene words
   and the overlay frame each frame; reads touches from the input queue and calls `ui_touch`,
   `ui_move`, `ui_key`; calls `ui_gpu(w, h)` with the window size; sound later.
6. **Package and test.** `games/procrastinate/apk.sh` (or a step of `build.sh`): manifest with
   `hasCode=false`, the library at `lib/arm64-v8a/`, aapt2, zipalign, apksigner (build-time
   tools, as the direct path uses). A CI workflow starts an emulator, installs the APK, takes a
   screenshot and checks that the game drew. Perry then tries it on a phone.

Each step is reviewed and merged on its own. Step 2 added the one app call to
`registry/registry.json` (and so to the checkers); step 4 is new compiler output; step 5 is the
largest in lines but is ordinary AXIOM.

## Open questions

- Speed: the game's CPU part (scene, shadow lists, sun map) runs about 4 to 17 ms per frame as
  WebAssembly in V8. axs's AArch64 code is a stack machine with tagged values; its speed on a phone
  is unknown until step 2 runs there (a GitHub arm64 runner gives a first number).
- Sound: `ui_audio` needs AAudio (libaaudio) through `native_c`, after the picture works.
