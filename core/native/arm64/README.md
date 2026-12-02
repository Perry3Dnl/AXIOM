# Direct ARM64 backend: first bootstrap milestone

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
ADD, SUB, MUL, NEG, ENC with Dec on integers, OUT on text, RET.

The compiler statically tracks definedness/kinds and exact values, because this
subset has only literals and straight-line operations. All integer literals and
arithmetic results must fit signed int64. Oversized values, use-before-definition,
wrong kinds, input, calls, branches, loops, budgets, failure matching, sequences,
rationals and every other opcode are explicitly rejected. There is no silent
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

Next stages are tracked in ../ROADMAP.md. Do not equate this small executable
milestone with removing all C/Java from the existing Android app.
