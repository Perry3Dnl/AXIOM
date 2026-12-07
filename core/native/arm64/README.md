# Direct ARM64 backend: bounded scalar integers and rationals

This backend emits AArch64 instruction words and an ELF64 Linux executable directly
from a **restricted subset** of AXIOM format-2 bytecode. It does not generate C,
call axnative, invoke an assembler/linker, or load the AXIOM interpreter at runtime.
The executable uses Linux write/exit syscalls. It has no libc, Java, Python, dynamic
loader, shared library or VM runtime dependency. QEMU is a CI test tool on an x86
runner; real ARM64 Linux hardware would execute the same instructions directly.

The compiler/frontend and this bootstrap emitter are currently Python build-time
tools. The existing C interpreter is built **only as a comparison oracle in tests**.
Neither goes in the generated program. This is not a self-hosted compiler, a full
AXIOM implementation, an Android APK, a phone display driver, or an OS replacement.

## Supported and rejected

One zero-parameter straight-line entry function, 1..64 working registers, format 2
revision 2 or structurally valid revision-3 annexes. Instructions: LINT, LTXT, MOVE,
ADD, SUB, MUL, DIV, NEG, ENC with Dec on numbers, scalar numeric JSON, OUT on text, RET. Exact rationals use a signed int64 numerator and positive denominator up to INT64_MAX. Runtime machine instructions perform normalization by GCD and canonical text formatting.

The compiler statically tracks definedness/kinds and exact values, because this
subset has only literals and straight-line operations. All integer literals and
arithmetic intermediates and normalized numerators must fit signed int64; denominator magnitudes must fit 1..INT64_MAX. This is a bounded implementation subset, not AXIOM's arbitrary-precision numeric domain. Oversized values, use-before-definition,
wrong kinds, input, calls, branches, loops, budgets, failure matching, sequences,
non-numeric JSON and every other opcode are explicitly rejected. There is no silent
interpreter/C fallback. The output is created exclusively after full validation.

Arithmetic still executes as arithmetic instructions. Decimal formatting runs as
machine code (including signed int64 minimum), and UTF-8 literal bytes are written
with their exact lengths, including embedded NUL. Each formatting instruction has a
separate stack buffer so text aliases survive later register reuse. Linux writes
handle partial progress and retry EINTR. Returned I/O errors exit 1; success exits 0.
OS signals follow Linux process conventions; no AXIOM failure handlers or structured
host diagnostics are implemented. The entry return value is ignored, matching the
console host's observable behaviour for this subset.

The generated image is a fixed-address ET_EXEC ELF with a read/execute load segment
and a non-executable read/write stack. There is no PT_INTERP or PT_DYNAMIC. It is
not PIE and is **not an Android application**. Android PIE/platform entry/display
ABI support must be developed and tested separately. The prototype is not a sandbox
and does not implement the interpreter's resource-budget machinery.

## Build flow (on CI)

1. Existing compiler/axc.py turns source into portable bytecode.
2. direct.py validates the supported subset and writes ELF machine code directly.
3. The resulting executable runs independently of the compiler and interpreter.

Example source is examples/arithmetic.axc. It computes a product at runtime and
prints it. No C source, object file or shared module is produced in this build flow.
Tests run only in hosted Actions; do not execute the generated ELF on the owner's PC.

## Verification

The CI assembler is an **independent encoding oracle**, not an artifact build step.
It checks exact instruction/branch bytes. QEMU runs the generated programs with no
compiler/interpreter/tool directory on PATH and outputs are compared with the
existing engine for the supported bytecodes. Tests cover integer extrema, decimal
formatting, arithmetic/register aliases, text lifetime, UTF-8/NUL, annexes, rejects,
ELF flags, disassembly and guest syscalls. An assembler/linker is never called by
direct.py; it imports only Python standard-library parsing/encoding utilities.

References:
- Arm AArch64 ELF ABI: https://github.com/ARM-software/abi-aa/blob/main/aaelf64/aaelf64.rst
- A64 instruction reference: https://developer.arm.com/documentation/ddi0602/latest
- Linux syscall numbering: https://github.com/torvalds/linux/blob/master/include/uapi/asm-generic/unistd.h

## Rational milestone limitations

DIV, rational arithmetic, sign normalization, Euclidean GCD, exact signed/unsigned division and canonical Dec/JSON formatting execute as ARM64 instructions. Calculated answers are not embedded. Python Fraction is used only for compile-time range validation and tests. The straight-line subset allows static proof of all intermediate ranges; zero division and unsupported widths reject before an executable is created. There is no truncation, floating-point approximation or C/interpreter fallback. Encoding buffers have independent lifetimes.

This does **not** make the complete ARTP benchmark native. Its calls, control flow, records, sequences, budgets and multi-limb rationals are not yet supported; the acceptance suite explicitly requires the full solver to reject. No native ARTP performance claim is made. The next required stages are control flow/calls, structured storage, and arbitrary-precision runtime support. Build-time bootstrap tooling remains Python; generated executables contain only code/literals and Linux syscalls.

Next stages are tracked in ../ROADMAP.md. Do not equate this small executable
milestone with removing all C/Java from the existing Android app.

## Working native physics entry

See [SINGLE_POINT.md](SINGLE_POINT.md) for the source-level inlining/record path. It executes the original ARTP make_static/accel/advance functions for one point and one frame directly on ARM64. This is separate from direct.py's bytecode subset; it does not make the full scene driver supported. The AXIOM entry is [examples/single_point.entry.axc](examples/single_point.entry.axc).

## Bytecode path: functions, branches, recursion and closures

[bytecode_native.py](bytecode_native.py) compiles the same format-2 bytecode that the C path
(compiler/axnative.py) reads, with the same proven facts from compiler/axfacts.py: kinds, exact
intervals and unset registers. It is the shared-IR plan in ../ROADMAP.md. Every function reachable
from `main` becomes a machine function (BL/RET, its own frame, the most used values in callee-saved
registers x19..x27), so recursion, loops, `until`, `fold` over ranges, records (their fields),
closures of known functions (their captures), ranges (first, step, count) and sequences built in
native code (`[a, b]`, `xs ++ ys`, indexing, len) run directly. `main` may call such functions with integer literals and
print `enc(Dec, ...)` of the results.

Exactness is the same as the C path, with a different answer when a check fires: an operation whose
exact result might not fit int64 is checked unless the interval facts prove it fits; a check that
fires stops the program with exit code 3 ("beyond this native realization") instead of printing a
number, and AXIOM failures (need, division by zero, an unset register, a negative N) exit 1. The
program runs on its own 256 MB stack, checked at every call (exit 3). Step budgets are not enforced.

Sequences live in a 1 GB arena (exit 3 when full). `xs ++ ys` writes ys right after xs, without
copying xs, when xs ends at the arena's top: nothing live lies above the top, so xs's own cells never
change and siblings in a search (`board ++ [a]`, then `board ++ [b]`) reuse the same cells; otherwise
it copies. A call whose result holds no sequence puts the top back where it was at entry, so the
sequences it made die with it. Both are proofs about the bump arena, not runtime checks.

`test_bytecode_native.py` compares targeted programs (N-Queens, int64 edges, Euclidean division,
shifts, failures, deep recursion, records, many parameters) and random integer programs with the
interpreter. `benchmarks/nqueens/direct_arm64.py` times nqmirror and nqsym against C on the ARM64
runner. Not yet: tables (`[c | i <- r]`, `t with t[i] = v`, scatter), needed by the segmented sieve.
