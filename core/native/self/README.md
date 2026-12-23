# AXIOM compiling itself

Binding function framework (2026-12-08): supported source admission uses
`sh core/native/self/compile-checked.sh /absolute/path/to/native-axs source.axc output`.
This invokes the shared checker before the bootstrap generator and never launches
the generator after rejection. Raw `axs` invocation below is for internal bootstrap
and cross-stage verification of already checked inputs; it is not an alternative
semantic authority. Full self-hosted checker parity remains stage 4.

Goal: the whole path from AXIOM source to a running program is AXIOM. No Python compiler, no C
engine, no C compiler, assembler, linker or libc. Linux native code first (AArch64), then Android
(same machine code, different entry), then other targets.

This folder holds `axs`, the AXIOM compiler written in AXIOM, and the plan to get from here to a
compiler that compiles itself.

## What still depends on Python or C today

| Part | Language | What it does | Replaced by |
|---|---|---|---|
| `compiler/axc_parse.py` | Python | lexer and parser | axs lexer/parser (covers the language axs is written in) |
| `compiler/axc.py`, `axc_modules.py`, `axc_registry.py` | Python | checker (domains, failures, effects, linear facts, recursion measures, match coverage), modules, bytecode | axs checker (stage 4) |
| `compiler/axfacts.py` | Python | proven value facts for native code | axs facts (stage 5) |
| `core/native/arm64/bytecode_native.py`, `lowering.py`, `direct.py` | Python | bytecode to ARM64 ELF, optimizer | axs code generator (stage 0 started) |
| `core/native/android/direct.py` | Python | Android ARM64 app packaging | axs Android entry (stage 7) |
| `axiom_adapter/axiom_vm2.c`, `axiom_num.c` | C | the engine (interpreter) and exact numbers | native runtime written by axs (stages 2, 6) |
| `axiom_adapter/console_host.c`, DHMP, web, trace | C | devices, files, input, network, crypto | AXIOM runtime over raw system calls (stage 7) |
| `compiler/tests/*.py`, `tools/*.py` | Python | test and build drivers | AXIOM-written drivers once AXIOM can start processes |

Programs that AXIOM already compiles to native code (bytecode_native and axs) run with nothing under
them: no Python, no C, no libc. What is left is the toolchain that makes them.

## The bootstrap, stage by stage

A compiler written in AXIOM has to be run by something the first time. That is the engine, once. After
that the compiler runs as its own native executable and compiles itself; the Python and C tools then
only serve as an independent cross-check until they are retired.

**Stage 0: AXIOM writes machine code.** Done. `axs.axc` reads AXIOM source and writes an AArch64 Linux
executable, every byte decided in AXIOM: lexer, parser, code generator, runtime routines and the ELF
header. One language addition made it possible: `>File[path] bytes` writes raw bytes (`>Out` too).

**Stages 1 and 2: the language axs is written in.** Done. Records, sequences, Text and Bytes; list
literals and comprehensions (generators over sequences and ranges, conditions); `++`, indexing, `len`,
`slice`, `==` on any values; `fold`, `until`, `scan`, `grow`, `scatter` with function values written in
place; text-literal match arms; `enc`/`dec` with Dec, Utf8 and BoolText; `@In.line`, `@File[path]`,
`>Out`, `>File[path]` as Linux system calls. Other programs: `run_process` and `program_args`
(memfd_create, clone, execve, wait4; [PROCESSES.md](../../../docs/PROCESSES.md)), which the AXIOM tool server for AI models
(`tools/mcp/axiom_mcp.axc`) uses. A program that uses something else is refused with a
message and a line:column (for example a function value stored in a name).

**Modules in axs.** A program's header lines (`stats => axiom.stats#pin`) are compiled by axs too:
it reads each module from a module root and compiles it with the program, and modules they name in
turn. The roots are `--path=DIR` input lines given before the source path, then the first
`compiler/modules` folder in the program's folder or above it
(`printf -- '--path=DIR\nprog.axc\nprog\n' | ./axs1`). A module's definitions are renamed with the
chain of aliases that reached it, so `stats.mean_of` in the program and `mean_of` in the module are
the same definition, and private helpers of different modules never meet. The program keeps its
byte positions, so messages point at the right line; a message inside a module names the module
(`axiom.text: line 3:66: ...`). The pins, exports and contracts stay the shared checker's job until
stage 4. The test framework (`axiom.test`, `tools/test`, [TESTING.md](../../../docs/TESTING.md)) uses this.

**Stage 3: the fixed point.** Reached. The engine runs axs on its own source once and writes `axs1`,
a native executable. `axs1` compiles `axs.axc` into `axs2`; `axs2` compiles it into `axs3`. All three
are the same bytes, and the native axs writes the same executable as the engine-run axs for every test
program (test_axs.py checks both). From here compiling AXIOM (the part axs covers) needs no Python and
no C: the engine is only needed to build the first `axs1`, or to check that anyone rebuilding from the
source gets the same bytes. Under qemu on x86-64, axs1 compiles its own 1,040 lines in about 2 seconds.

**Stage 4: the checker in AXIOM.** Done as `axcheck.axc` (slices 4a to 4g: parsing, domains, linear
facts (Fourier–Motzkin), failures and effects, recursion measures, match coverage, modules with
pinned full names, screen observations, app calls; plan and progress in
[NO_PYTHON.md](../../../docs/NO_PYTHON.md)). It is the gate in front of axs: `compile-checked.sh`,
the test runner, the tool server and the build scripts send a program to axs only after axcheck
accepts it, and axs adds run-time checks where it does not prove something itself (N and U8
parameters, `as`, declared results). What it does not judge yet (artifact declarations) it refuses.
Parity (tools/parity, written in AXIOM) keeps comparing it with axc.py on every program in the
repository: same verdicts, same messages. axc.py still writes the engine bytecode for the first
`axs1` and for the Python native path (stage 2 and group A2 of NO_PYTHON.md).

**Stage 5: proofs and speed.** The facts of axfacts.py (intervals, loop summaries, liveness,
ownership) in AXIOM, register allocation instead of the value stack, check removal only where a proof
says the check can never fire. Then bytecode_native.py, lowering.py and axfacts.py are retired, once
axs output is at least as fast on the same runner.

**Stage 6: exact numbers natively.** Big integers and rationals in machine code, so a result beyond
64 bits is computed instead of stopping with exit code 3. After this the engine is no longer the only
complete implementation of AXIOM.

**Stage 7: devices and platforms.** Console, files, input, entropy (getrandom), clock, then DHMP
and its cryptography in AXIOM over raw system calls; the Android entry and UI binding (no Java/C/Rust
layer, continuing the native Android UI work); an x86-64 Linux code generator. Then the C engine and
hosts are retired, and the reference for tests becomes cross-stage parity, the manual's derived
examples and independent oracles.

## WebAssembly

An output path ending in `.wasm` makes axs write a WebAssembly module instead of an ELF executable:
the same instructions, values, objects and exit codes, with WebAssembly bytes in place of AArch64
words. Files and input lines are refused on this target for now. UI apps (`ui_init`, `ui_frame`,
`ui_touch`, `native_*` calls) compile to WebAssembly too and run in a browser canvas; app calls are
refused for ARM64 executables (those apps go through the Android backend). See `web/wasm/README.md`.

## Running axs

```
make -C axiom_adapter axiom-host
python3 compiler/axc.py core/native/self/axs.axc -o axs.axiom      # engine bytecode for the first axs1 (stage 2 retires it)
printf 'core/native/self/axs.axc\naxs1\n' | axiom_adapter/axiom-host axs.axiom
chmod +x axs1
printf 'core/native/self/axcheck.axc\naxcheck\n' | ./axs1 && chmod +x axcheck   # the checker
./axcheck prog.axc                                                  # accepted: exit 0
printf 'prog.axc\nprog\n' | ./axs1 && chmod +x prog && ./prog       # or: qemu-aarch64 ./axs1 / ./prog
printf 'prog.axc\nprog.wasm\n' | ./axs1 && node web/wasm/run.mjs prog.wasm   # WebAssembly
printf -- '--path=more/modules\nprog.axc\nprog\n' | ./axs1   # an extra module root
printf -- '--map=prog.map\nprog.axc\nprog\n' | ./axs1        # optional function entry map (same ELF bytes)
python3 core/native/self/test_axs.py     # fixed point + every program against the interpreter (qemu on x86-64)
```

`--map=FILE` writes one `PC name` line per function entry label: the runtime labels (`start`, `lalloc`,
`lrelease`, ...) and every program and module definition, as 16 hexadecimal digits and the name. The
emitted ELF does not change. To attribute a `qemu-aarch64 -one-insn-per-tb -d exec` trace to functions,
take each trace guest PC from the `[flags/PC/...]` field and use the map entry with the greatest PC
not above it.

Exit codes of the executables: 0 success; 1 an AXIOM failure (need, !Div0, !Oob, !Range, !Parse,
!Io, !Empty, !Bound); 3 the exact result is beyond 63 bits, or the call stack, value stack or memory
is full (the interpreter computes it). A `>Out` writes only once its whole text is computed, so a
failure in the middle never prints half a line.

## How axs works

- **Lexer**: `grow` over the source bytes, one token per step (kind, byte range, value).
- **Parser**: recursive descent straight into a flat list of stack instructions per definition: no
  tree, because the instruction list is already the order the machine runs things in. Errors are
  instructions too (ERR with a token and a message), so parsing never needs exceptions. Every parse
  function takes a depth allowance as its first argument; it goes down by one per nested call, which
  is the measure that proves the parser terminates (manual §8).
- **Values**: one 64-bit word each. An integer v is 2v (so integers are 63-bit), a Boolean 0 or 2,
  everything else a pointer to an object with its low bit set, so telling them apart is one bit test.
- **Memory**: objects are reference counted, with free lists per power-of-two size. Ownership follows
  the instructions: a value on the value stack or in a frame slot owns one reference, reading a name
  takes a new reference, a name's last use moves it. A sequence with one owner grows in place, so
  `xs ++ [x]` in a loop does not copy. Literals live in the data segment and are never freed.
- **Prelude in AXIOM**: Dec and UTF-8 conversion, output, files and input lines are AXIOM source inside
  axs (`prelude()`), compiled with the user's program. Only a few primitive routines are machine code
  (raw system calls, allocation, copying).
- **Machine code**: a small assembler in AXIOM (words, labels, branches); every item has a known size,
  so `scan` gives every address before any word is written and labels resolve in one `scatter`.
- **Image**: ELF header, program headers (code, data, 1.25 GiB of memory without file bytes, stack),
  then the words and the data.

Stage 0 to 3 keep the code generator simple on purpose (stack machine, one instruction kind at a time).
It is correct first; the register allocator and proofs of stage 5 make it fast.

### ARM64 singleton-append regression

The ARM64 emitter transfers the accumulator slot's reference only for the contiguous
`LOAD s; LOAD i; SEQNEW 1; CAT; STORE s` window with `i != s`. The shared instruction
list and the WebAssembly emitter are unchanged.

To compare builds, check and compile `compiler/tests/axiom/accumulator_append_test.axc`
and `accumulator_alias_test.axc` from that same directory with both the baseline and
candidate `axs` (use `compile-checked.sh`, with a qemu wrapper for `axs` on x86-64).
Run the executables and compare their output with the `#>` lines. Use `readelf -lW`
to compare the file sizes of the executable `LOAD` segments, not the ELF file sizes:
subtract the 512-byte code offset and divide by four to count instruction words.
The append case loses three words (a four-word retain becomes a one-word slot clear).
The near miss reads `s` again to compute `len(s)` and must remain byte-identical.
