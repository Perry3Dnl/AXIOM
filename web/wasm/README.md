# AXIOM on WebAssembly

AXIOM programs run in browsers as WebAssembly modules written by AXIOM itself. The AXIOM-written
compiler `axs` (`core/native/self/axs.axc`) writes a `.wasm` module when the output path ends in
`.wasm`, the same way it writes AArch64 Linux executables. Every byte of the module is decided in
AXIOM. No LLVM, Emscripten, Binaryen, wat2wasm, Python or C takes part in compiling.

```
sh core/native/self/seed/build.sh axs1                              # axs, from the seed
printf 'prog.axc\nprog.wasm\n' | ./axs1
node web/wasm/run.mjs prog.wasm                                     # command line
# browser: serve this folder and open run.html?wasm=prog.wasm
```

## What runs, and how

It's the same program as the ARM64 output. Only the last step differs:

- **Instructions.** axs's stack instructions become WebAssembly bytes instead of AArch64 words.
- **Values.** An integer v is 2v (63-bit integers), a Boolean is 0 or 2, and an object is a pointer with its low bit set.
- **Objects.** Same header (count, info, length, capacity), reference counts, free lists per power-of-two size, in-place growth for a single owner, and record shapes.
- **Exactness.** A result beyond 63 bits stops with exit code 3, never a wrong number. An AXIOM failure (`need`, `!Div0`, `!Oob`, `!Range`, `!Parse`, ...) stops with exit code 1. Overflow checks use WebAssembly's 64-bit arithmetic plus a division check for products, because WebAssembly has no overflow flag.
- **Value stack in locals.** The stack depth before every instruction is known when compiling, so stack entry k is WebAssembly local k. Only call arguments go to the value stack in memory, where they become the callee's first slots. Reference counting is skipped inline for integers and Booleans (low bit 0), and checked `+` and `-` are inline.
- **Control flow.** WebAssembly has no jumps. Each AXIOM definition becomes one function: a loop around a `br_table` with one block per label. Jumping to label k sets a local `pc` to k and branches back to the loop. Loops that `fold`, `until`, `scan`, `grow` and `scatter` write stay in the function that wrote them.
- **Memory.** One linear memory holds the free lists (4 KiB), the data (record table and text literals, from 8 KiB), the value stack (64 MiB) and then the heap, which grows with `memory.grow`. When the memory can't grow, that is exit 3.
- **Call depth.** The limit is 10,000 nested AXIOM calls, which is exit 3 beyond that. AXIOM sets the limit itself, below the call stacks of current engines, so every engine stops at the same place. The ARM64 output allows far deeper recursion.

## UI apps in a canvas

The AXIOM UI apps (the ones Android and Windows run: `ui_init`, `ui_frame`, `ui_touch`, `native_*`
calls) compile to WebAssembly too. axs exports their entries, and `app.html` shows them:

```
cat core/physics/dddb/dynamic.axc ui/apps/buoyancy/particles.axc > particles.axc
printf 'particles.axc\nparticles.wasm\n' | ./axs1
# serve web/wasm with the module, open app.html?wasm=particles.wasm&w=512&h=896&words=147456
```

- **State and buffer.** `native_get`/`native_set` (32 state slots) and `native_load`/`native_store` (the app buffer) live in the module's memory, with the Android bounds. An index out of range is a fault, which is exit 1 here.
- **Drawing.** `native_fill` and `native_clear` write a W×H RGBA frame in the module's memory, and every pixel is computed in AXIOM code. The page only copies that frame to the canvas (`putImageData`).
- **Other calls.** `native_ms`/`native_us` read the host clock. `native_frame` is 0, because there is one frame and it keeps its pixels.
- **Setup.** `setup(width, height, words)` gives the size and buffer, with the same limits as Android's `--frame` and buffer options.
- **Command-line setup.** `runAxiom` calls `setup(4, 4, 16)` (`runSetup` in `axiom-wasm.mjs`) before `run`, so a program run by `run.mjs` or `axiom-test --wasm` has a small 4x4 frame and 16-word buffer: `native_load`/`native_store` at words 0..15 work and a higher index fails with exit 1. `app.html` still calls `setup` from its own URL parameters.
- **Pointer.** A three-parameter `ui_touch(x, y, phase)` gets 0 down, 2 move, 1 up and 3 cancel. A two-parameter one gets the up, alongside `ui_move` and `ui_cancel` when the app has them. Positions are logical pixels.
- **Device.** `device_*` calls (core/native/device/INTERFACE.md) go to one import, `axiom.device`. AXIOM checks every argument's range first, with the Android limits (kind 1..12, axis 0..5, field 0..2, file 0..999,999,999, word 0..2^20-1), so an out-of-range argument is a fault (exit 1) before the host sees it. `device.mjs` is the browser's backend: motion sensors 1, 2, 7 and 8 from `devicemotion` (gyroscope converted to rad/s), the screen from the window (width and height in device pixels, orientation, dpi, device pixels per logical pixel), place from `navigator.geolocation` (the browser asks the person), and files as words in `localStorage` under the app's name. It reports state codes the way INTERFACE.md says. On iOS the first tap asks for motion permission. Hosts without a device use `noDevice` in `axiom-wasm.mjs`: everything missing (0, -1, state unsupported).

Evidence: the old harness (test_axs.py, until 12-24) drove the lab app through 15 steps (frames, touches, clock jumps) as WebAssembly and as the ARM64 Android build in Unicorn. After every step the frame bytes and all 32 state slots are equal. With `--apps-full` it does the same for the particle water app (`dynamic.axc` + `particles.axc`, 512×896, 147,456 buffer words) over 9 steps, and they are equal there too. In headless Chromium 158 the lab app ran at about 59 FPS and the particle app at about 18 FPS. Under node, a particle frame went from 301 ms with the first version (every instruction through the memory value stack) to 65 ms with the value stack in locals and inline reference-count checks. Next: frame slots in locals and structured loops instead of the `br_table` dispatch. Since 12-24, `compiler/tests/axs-native/ui_apps_wasm_test.axc` checks the lab, device and device-range apps step by step against the recorded frames and slots (recorded while they still equalled the ARM64 build).

Since 12-24, `compiler/tests/axs-native/ui_apps_wasm_test.axc` drives the lab, device and device-range apps step by step and compares every step with the recorded frames and slots. The recordings were made while they still matched the ARM64 build.

The device app (`ui/apps/device/device.axc`) is checked the same way, over 4 steps: `drive.mjs`
answers its `device_*` calls the way the ARM64 test machine's stubbed Android services answer them,
and frames and state are equal. A small app with an out-of-range axis fails on both. In headless
Chromium with a faked location and motion events, the device app showed the accelerometer
(0.5, 9.7, 1.2 m/s²), the gyroscope in rad/s, the window size, orientation, dpi and scale, and the
position, and it kept its launch counter and snapshot in `localStorage`.

## GPU scenes

`gpu.mjs` runs an app's pixel function on the graphics card (core/native/device/INTERFACE.md, "GPU
scenes"). When the module has the custom section `axiom.glsl` (axs writes it for apps with
`ui_pixel`) and WebGL2 works, `app.html` calls `ui_gpu` before `ui_init`; then each frame it hands
the buffer words to a texture, turns the scene's polygons into triangles and lets the card run the
app's GLSL with a depth test (see-through polygons last, blended: a colour 0xTTRRGGBB has opacity
(255 - 2T)/255), then draws the app's own frame over it. `app.html?gpu=0` keeps the CPU
path. `gpu-check.mjs` runs the GLSL and the export `ui_pixel` at the same points in headless Chromium
and checks that every colour is equal.

## The host

A browser can only start WebAssembly from JavaScript. `axiom-wasm.mjs` is that part and nothing
more: it instantiates the module, provides its imports and maps the result to an exit code.

| import | meaning |
|---|---|
| `axiom.exit(code)` | stop with this exit code |
| `axiom.write(fd, address, length)` | output bytes from the module's memory (fd 1) |
| `axiom.clock_us()` | monotonic microseconds (f64), for `native_ms`/`native_us` |
| `axiom.device(id, a, b, c)` | a `device_*` call, id 10 + its index in axs's `devnames()`; arguments already range-checked (i64) |

No AXIOM logic, formatting or arithmetic runs in JavaScript. `run.mjs` (node) and `run.html` (any
browser) are thin wrappers that collect the output. `app.html` is the platform layer for UI apps
(canvas, pointer, animation frames), the counterpart of Android's and Windows' platform code.
`drive.mjs` is the test driver with a model clock.

**Input lines and files.** `@In.line`, `@File[path]` and `>File[path]` go through three imports:
`axiom.input(kind, path, length)` gives the byte count of the next line (kind 0) or of a file
(kind 1), or -1 when there is none; `axiom.take(address)` copies those bytes; and
`axiom.save(path, length, data, length)` writes a whole file. Packing paths and data, turning the bytes
back into a byte list and dropping a carriage return before a newline are all done in AXIOM. The end
of the input and a missing file are failures (exit 1), as on ARM64. `run.mjs` gives node's standard
input and the files of the current directory. `run.html` takes input lines from a text box and keeps
files in the page: pick them, fetch them with `&files=a.axc,b.txt`, download what the program wrote, or
run a module that it wrote.

**The compiler in the browser.** axs reads its two lines and its source and writes its output this
way, so axs itself runs as WebAssembly:

```
printf 'core/native/self/axs.axc\naxs.wasm\n' | ./axs1
printf 'prog.axc\nprog.wasm\n' | node web/wasm/run.mjs axs.wasm          # axs on node
# browser: run.html?wasm=axs.wasm&files=prog.axc&input=prog.axc%0Aprog.wasm, then "use as module"
```

Network access will come through DHMP (see `docs/AXIOM_DHMP.md`) as a further import.

## Evidence

The case programs in `compiler/tests/axs` run as ARM64 executables and as WebAssembly modules under
node (`axiom-test` and `axiom-test --wasm`, workflow self-hosting.yml); a case says with `#wasm-exit 3`
where the web realization stops at 63 bits. `compiler/tests/axs-native/axs_fuzz_test.axc` compiles 60
random programs to both targets and compares them with the results it works out itself. Until
2026-12-24 a Python harness (test_axs.py) compared both targets with the interpreter; the results below
are from that harness.

Results on 2026-12-15:

- The default run passed: 32 targeted programs and 60 fuzz programs, plus the ARM64 checks and the fixed point.
- `--fuzz 300 --seed 7` passed.
- Chromium 158.0.8127.88 (Playwright, headless) ran `run.html` with `fib(20)`, recursion to depth 9,998 (exit 0) and depth 10,001 (exit 3).
- The ARM64 executables that axs writes are byte-identical to those of main before this change, including axs compiling itself.

Input lines and files, 2026-12-15: the harness ran `stdin-and-files`, `crlf-line`, `end-of-input`
and `missing-file` on both targets. axs as WebAssembly (521 KB) compiles `axs.axc` under node into the
same ARM64 executable as the engine-run axs (axs1), byte for byte, and into itself (fixed point). In
headless Chromium it compiled a fib program in 67 ms and itself in 0.48 s. The module it wrote ran
right there, reading its input line.

## Next

- Faster code: frame slots in locals and structured loops (stage 5 of `core/native/self/README.md`).
- DHMP as an import.
- The AXIOM browser (`web/README.md`, roadmap web.002 to web.007).
