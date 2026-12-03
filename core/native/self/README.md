# AXIOM compiling itself

Goal: the whole path from AXIOM source to a running program is AXIOM. No Python compiler, no C
engine, no C compiler, assembler, linker or libc. Linux native code first (AArch64), then Android
(same machine code, different entry), then other targets.

This folder holds `axs`, the AXIOM compiler written in AXIOM, and the plan to get from here to a
compiler that compiles itself.

## What still depends on Python or C today

| Part | Language | What it does | Replaced by |
|---|---|---|---|
| `compiler/axc_parse.py` | Python | lexer and parser | axs lexer/parser (stage 0 has a subset) |
| `compiler/axc.py`, `axc_modules.py`, `axc_registry.py` | Python | checker (domains, failures, effects, linear facts, recursion measures, match coverage), modules, bytecode | axs checker (stage 4) |
| `compiler/axfacts.py` | Python | proven value facts for native code | axs facts (stage 5) |
| `core/native/arm64/bytecode_native.py`, `lowering.py`, `direct.py` | Python | bytecode to ARM64 ELF, optimizer | axs code generator (stage 0 started) |
| `core/native/android/direct.py` | Python | Android ARM64 app packaging | axs Android entry (stage 7) |
| `compiler/axnative.py` | Python, emits C | engine acceleration through a C compiler | not needed once axs output is the native path |
| `axiom_adapter/axiom_vm2.c`, `axiom_num.c` | C | the engine (interpreter) and exact numbers | native runtime written by axs (stages 2, 6) |
| `axiom_adapter/console_host.c`, DHMP, web, trace | C | devices, files, input, network, crypto | AXIOM runtime over raw system calls (stage 7) |
| `compiler/tests/*.py`, `tools/*.py` | Python | test and build drivers | AXIOM-written drivers once AXIOM can start processes |

Programs that AXIOM already compiles to native code (bytecode_native and axs) run with nothing under
them: no Python, no C, no libc. What is left is the toolchain that makes them.

## The bootstrap, stage by stage

A compiler written in AXIOM has to be run by something the first time. That is the engine, once. After
that the compiler runs as its own native executable and compiles itself; the Python and C tools then
only serve as an independent cross-check until they are retired.

**Stage 0 (this PR): AXIOM writes machine code.** `axs.axc` reads AXIOM source and writes an AArch64
Linux executable, every byte decided in AXIOM: lexer, parser, code generator, runtime routines
(decimal output, Euclidean division, buffered writes) and the ELF header. It runs on the engine today.
It compiles the integer subset: definitions over N, I, U8 and B, bindings, need, blocks, matches,
and / or / not, comparisons, + - * // %, band / bor / xor, as N / as U8, calls and recursion, and a
main of `>Out` statements built from text literals, `enc(Dec, …)` and `enc(BoolText, …)`.
Everything else is refused with a message and a line:column.
One language addition makes it possible: `>File[path] bytes` writes raw bytes (`>Out` too).

**Stage 1: the rest of the integer language.** Records (as separate machine values, as
bytecode_native does), `until` and `fold` with function values, ranges, `shl` / `shr`, `bitlen`,
`isqrt`, `powmod`, failure arms (`e ? !F -> …`), `>Out` of computed Text in any function.

**Stage 2: sequences, Text and Bytes.** A memory runtime that axs writes in machine code: sequences
with an owner (a sequence used once is changed in place, a shared one is copied; the ownership is
proven, not counted at run time where the proof exists), `++`, indexing, `slice`, comprehensions,
`scan`, `grow`, `scatter`, `split`, `enc(Utf8, …)`, `dec(Dec, …)`, `@In.line`, `@File[…]` and
`>File[…]` as Linux system calls. This is exactly the part of AXIOM that axs itself is written in.

**Stage 3: the fixed point.** The engine runs axs on its own source once and writes `axs1`, a native
executable. `axs1` compiles `axs.axc` into `axs2`; `axs2` compiles it into `axs3`. `axs2` and `axs3`
must be identical, byte for byte. From then on compiling AXIOM needs no Python and no C: the seed is
the committed `axs` executable plus its source, and anyone can rebuild the seed from the source with
the engine and get the same bytes (the engine is only needed to check that, not to build).

**Stage 4: the checker in AXIOM.** Domains, failures and effects, linear facts (Fourier–Motzkin),
recursion measures, match coverage, modules with pinned full names. Until then axc.py stays the gate
in front of axs: a program goes to axs only after axc.py accepts it, and axs adds run-time checks
where it does not prove something itself (N and U8 parameters, `as`, declared results). Parity test:
axs accepts and refuses the same programs as axc.py on the conformance suite and the test corpus,
with the same messages. Then axc.py is retired.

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

## Running stage 0

```
make -C axiom_adapter axiom-host
python3 compiler/axc.py core/native/self/axs.axc -o axs.axiom
printf 'prog.axc\nprog.elf\n' | axiom_adapter/axiom-host axs.axiom
chmod +x prog.elf && ./prog.elf          # on ARM64 Linux, or: qemu-aarch64 ./prog.elf
python3 core/native/self/test_axs.py     # every program against the interpreter (qemu on x86-64)
```

Exit codes of the executables: 0 success; 1 an AXIOM failure (need, !Div0, !Range of `as N` or a
parameter domain, !Io on output); 3 the exact result is beyond 64 bits, or the call or value stack
is full (the interpreter computes it). A `>Out` writes only once its whole text is computed, so a
failure in the middle never prints half a line.

## How axs works (stage 0)

- **Lexer**: `grow` over the source bytes, one token per step (kind, byte range, value).
- **Parser**: recursive descent straight into a flat list of stack instructions per definition: no
  tree, because the instruction list is already the order the machine runs things in. Errors are
  instructions too (ERR with a token and a message), so parsing never needs exceptions. Every parse
  function takes a depth allowance as its first argument; it goes down by one per nested call, which
  is the measure that proves the parser terminates (manual §8).
- **Machine code**: each instruction kind has a fixed number of machine words, so `scan` gives every
  instruction's address before any word is written, and labels resolve in one `scatter`. Values live
  on a value stack (x28) beside the call stack; a definition's names are slots in its frame (x27).
- **Image**: ELF header, program headers (code+data read/execute, 64 MiB writable memory without file
  bytes, stack), then the words and the text data.

Stage 0 keeps the code generator simple on purpose (stack machine, one instruction kind at a time). It
is correct first; the register allocator and proofs of stage 5 make it fast.
