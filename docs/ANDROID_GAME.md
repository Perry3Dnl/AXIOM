# Procrastinate as a native Android app: the plan

Status: steps 1 to 5 done, step 6 (the APK and an emulator test) in CI. Perry asked for "an Android build"
(2026-12-21). The first answer is the play page installed as an app (SymbiosisAgents PR 205): an icon
on the home screen, full screen, landscape. This file plans the second answer: an APK that axs writes
itself, with no Java, no C and no browser in between.

## What exists

- **axs writes AArch64 Linux executables** (`core/native/self/axs.axc`, section "the executable"):
  static ELF, code at `base()` (0xFF0400000 since step 4), data after it, then fixed regions: eval stack, the app
  buffer (`native_load`/`native_store`), the heap. Every address is
  absolute.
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
   over fixed regions after the app buffer, with the bounds of the WebAssembly target. One new app
   call, `native_c(f, a1 .. a7)` (registry code 24, effect `>Platform`), reaches everything else:
   f 0 sets the frame size, 1 gives the address of the app buffer, the frame or a 1 MiB scratch
   area (so GL can read them where they are), 2 and 4 write and read a scratch byte, 5 and 6 a
   32-bit scratch word, 10 and 11 a 64-bit one, 3 sets an extra C argument (the eighth and later),
   7 reads a frame pixel, 8 and 9 read and write a mailbox word (what the library's callbacks
   left, see step 4). From 16 it calls imported platform function f - 16 with AAPCS64 (seven
   arguments in registers, extra ones from function 3); a Linux executable imports none, so those
   are a Range failure there. On WebAssembly `native_c` compiles and faults when it runs (a page
   never reaches it: the game calls it only from `main`, and only inside the library). Test:
   `compiler/tests/axs-native/app_calls_native_test.axc`.
3. **Return kinds for C calls.** Done. The import table records each function's return kind: the
   whole x0 (pointers, sizes), a 32-bit integer (sign-extended) or a float (s0, truncated: the
   touch positions).
4. **An Android shared library from axs.** Done (section "the Android library" of axs.axc). An
   output path ending in `.so` gives an ELF shared object around the unchanged executable image.
   Every ARM64 program now keeps its fixed memory above 64 GiB (code at 0xFF0400000, the regions
   from 0x1000000000), out of the way of Android's own heap in the low 4 GiB, and its data starts
   on a 16 KiB page. A small position-independent start, `ANativeActivity_onCreate`, maps the
   image at its addresses (`mmap` with `MAP_FIXED_NOREPLACE`), makes the code pages executable,
   copies the 84 imported functions (libc, liblog, libandroid, libEGL, libGLESv3, bound at load
   time) into the table `native_c` calls through, starts the program on its own thread (64 MiB
   stack) and returns. Its callbacks write a mailbox: the window, the input queue, resumed and
   focused, destroy; when the window or the queue goes away the callback waits (up to 3 s) until
   the program says it let go. The game's GLSL travels in the library; mailbox words 9 and 10 give
   its address and length.
5. **The host in AXIOM.** Done, not yet seen on a device: `compiler/modules/axiom/game/android.axc`
   (`axiom.game.android`) does what `gpu.mjs` and `app.html` do. `start()` takes a looper and EGL
   (ES 3, 24-bit depth); `poll()` sleeps until there is a window and the app is in front, makes the
   surface (the frame keeps the window's shape, at most 720 rows; the screen scales it), compiles
   the shaders and answers the new frame size, whether to call `ui_init`, and the touches in frame
   coordinates; `show()` draws as `gpu.mjs` draws: the buffer words as an RG32I texture straight
   from the app buffer, the scene's polygons as integer vertices, a depth pass, the pixel function,
   the see-through faces blended, a moving scene again every 33 ms, then the app's frame on top.
   Procrastinate's `main` runs `poll`, the `ui_*` entries and `show` in a loop when
   `droid.here()` (inside the library only); elsewhere `main` still does nothing.
6. **Package and test.** `sh games/procrastinate/build.sh --android` writes
   `build/libprocrastinate.so`; `ui/platforms/android-native/package.sh` with
   `games/procrastinate/android/AndroidManifest.xml` (`hasCode=false`, landscape, GLES 3) makes the
   APK. The workflow "Procrastinate on Android (emulator)" builds, packages, starts an Android 11
   emulator with ARM64 translation and checks the game's own log: the graphics card set up, the
   day's card drawn, then the cabin drawn on the graphics card, and no stop. The APK and the logs are
   kept as the run's artifact "procrastinate-android", and the APK is also put at https://github.com/Perry3Dnl/AXIOM/releases/download/procrastinate-android/procrastinate.apk for a phone's browser. The emulator's software GPU is too slow and
   too fragile for more (it stops answering after the first scene, and its screenshot tool knocks it
   over), so touches and speed are tried on a phone.

Sound (`ui_audio` through AAudio) comes after the picture works.

## Open questions

- Speed: the game's CPU part (scene, shadow lists, sun map) runs about 4 to 17 ms per frame as
  WebAssembly in V8. axs's AArch64 code is a stack machine with tagged values; its speed on a phone
  is unknown until step 2 runs there (a GitHub arm64 runner gives a first number).
- Sound: `ui_audio` needs AAudio (libaaudio) through `native_c`, after the picture works.
