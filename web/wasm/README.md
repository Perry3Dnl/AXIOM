# AXIOM on WebAssembly

AXIOM programs run in browsers as WebAssembly modules written by AXIOM itself. The AXIOM-written
compiler `axs` (`core/native/self/axs.axc`) writes a `.wasm` module when the output path ends in
`.wasm`, the same way it writes AArch64 Linux executables. Every byte of the module is decided in
AXIOM. No LLVM, Emscripten, Binaryen, wat2wasm, Python or C takes part in compiling.

```
python3 compiler/axc.py core/native/self/axs.axc -o axs.axiom     # the checker, as for ARM64
printf 'prog.axc\nprog.wasm\n' | axiom_adapter/axiom-host axs.axiom
node web/wasm/run.mjs prog.wasm                                     # command line
# browser: serve this folder and open run.html?wasm=prog.wasm
```

## What runs, and how

It's the same program as the ARM64 output. Only the last step differs:

- **Instructions.** axs's stack instructions become WebAssembly bytes instead of AArch64 words.
- **Values.** An integer v is 2v (63-bit integers), a Boolean is 0 or 2, and an object is a pointer with its low bit set.
- **Objects.** Same header (count, info, length, capacity), reference counts, free lists per power-of-two size, in-place growth for a single owner, and record shapes.
- **Exactness.** A result beyond 63 bits stops with exit code 3, never a wrong number. An AXIOM failure (`need`, `!Div0`, `!Oob`, `!Range`, `!Parse`, ...) stops with exit code 1. Overflow checks use WebAssembly's 64-bit arithmetic plus a division check for products, because WebAssembly has no overflow flag.
- **Control flow.** WebAssembly has no jumps. Each AXIOM definition becomes one function: a loop around a `br_table` with one block per label. Jumping to label k sets a local `pc` to k and branches back to the loop. Loops that `fold`, `until`, `scan`, `grow` and `scatter` write stay in the function that wrote them.
- **Memory.** One linear memory holds the free lists (4 KiB), the data (record table and text literals, from 8 KiB), the value stack (64 MiB) and then the heap, which grows with `memory.grow`. When the memory can't grow, that is exit 3.
- **Call depth.** The limit is 10,000 nested AXIOM calls, which is exit 3 beyond that. AXIOM sets the limit itself, below the call stacks of current engines, so every engine stops at the same place. The ARM64 output allows far deeper recursion.

## The host

A browser can only start WebAssembly from JavaScript. `axiom-wasm.mjs` is that part and nothing
more: it instantiates the module, provides two imports and maps the result to an exit code.

| import | meaning |
|---|---|
| `axiom.exit(code)` | stop with this exit code |
| `axiom.write(fd, address, length)` | output bytes from the module's memory (fd 1) |

No AXIOM logic, formatting or arithmetic runs in JavaScript. `run.mjs` (node) and `run.html` (any
browser) are thin wrappers that collect the output.

Not on the web target yet: `@In.line`, `@File[path]` and `>File[path]`. A program that uses them is
refused at compile time ("the WebAssembly target has no files or input lines yet") instead of failing
halfway. Network access will come through DHMP (see `docs/AXIOM_DHMP.md`), and device capabilities
through the shared device interface, both as further imports.

## Evidence

`python3 core/native/self/test_axs.py` compiles every targeted program and every fuzz program to
both ARM64 and WebAssembly. It runs the module under node and applies the ARM64 rule: exit 0 means
the same output as the interpreter, exit 1 means the interpreter failed too, and exit 3 means
beyond 63 bits. It also checks that the self-compiled axs (axs3) writes the same module bytes as
the engine-run axs.

Results on 2026-12-15:

- The default run passed: 32 targeted programs and 60 fuzz programs, plus the ARM64 checks and the fixed point.
- `--fuzz 300 --seed 7` passed.
- Chromium 158.0.8127.88 (Playwright, headless) ran `run.html` with `fib(20)`, recursion to depth 9,998 (exit 0) and depth 10,001 (exit 3).
- The ARM64 executables that axs writes are byte-identical to those of main before this change, including axs compiling itself.

## Next

- AXIOM UI apps drawing into a browser canvas through the same module boundary.
- Faster code: locals instead of the memory value stack, where facts allow it (stage 5 of `core/native/self/README.md`).
- Input, files and DHMP as imports.
- The AXIOM browser (`web/README.md`, roadmap web.002 to web.007).
