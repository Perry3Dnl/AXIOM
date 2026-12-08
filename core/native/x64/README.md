# x86-64 emitter for the scalar native profile

`emit.py` turns the AXIOM scalar profile (the language of the Android app, the Buoyancy Lab and the
water solver) into x86-64 machine code. The compiler front end is shared: `ScalarCompiler` in
`core/native/android/direct.py` makes every decision about checks, constants, operands and branches,
then asks an emitter for code. `direct.A64` emits ARM64; `emit.X64` emits x86-64 with the same
results and the same faults. Splitting them out left the ARM64 output byte-identical: 34 images,
compared with only the fault-message line numbers masked.

The x86-64 emitter only produces code. The PE32+ image, imports, the Win32 window, input, clock and
presentation belong to the Windows platform layer.

The shared scalar compiler supports signed Euclidean division and remainder, including a minimum
signed divisor. Zero divisors and the unrepresentable `MIN // -1` quotient fault before `idiv`;
`MIN % -1` returns zero. This uses one shared lowering for x64 and ARM64, with a short nonnegative
path. It does not add arbitrary-precision native arithmetic.

## Evidence

`python3 core/native/x64/test_parity.py [--quick | --ticks N]` runs the same source through both
emitters in Unicorn, using both lowerings (optimized and reference). After every call it compares:

- the result
- whether the call faulted
- the AXIOM function the fault names
- the 32 `native_get`/`native_set` slots
- every buffer word

It covers the targeted programs from `core/native/android/test_optimize_parity.py` and the water
scenes from `core/physics/water/test_native.py`. The ARM64 side of the water scenes is itself checked
bit-exact against the C engine.

Mutation checks catch each of these planted bugs:

- a wrong `<` condition
- a missing `movzx` after `setcc`
- a missing `cqo`
- a missing overflow check on `imul`

## Contract for the platform layer (Windows x64)

**Code.** `X64.finish(base, labels)` returns the bytes to load at `base`. Fault stubs and their
message strings follow the code. Everything is position-dependent only through rel32, so the code,
data and import table must lie within 2 GiB of each other.

**Labels you supply in `labels`** (absolute addresses):

| label | what |
|---|---|
| `state` | 4 KiB or more, writable. `native_get`/`native_set` slots live at `state+256`, 32 × int64. |
| `buffer` | `BUFFER_WORDS × 8` bytes, writable, zero at start (the loader zero-fills it). |
| `native_fault` | The platform's fault handler. It is entered by `jmp` with rdx = the NUL-terminated message, and must log it and exit. It never returns. |
| `iat:<name>` | Import address table slot, for any platform routine written with this emitter (`call [rip+iat:<name>]`). |

**Labels the emitter defines:**

- `axiom:<function>` for every AXIOM definition
- `native_get`, `native_set`, `native_load`, `native_store` (from `memory_capabilities`)

The platform defines the remaining capabilities as labels in its own code:

- `native_fill`, `native_clear`, `native_frame`
- `native_ms`, `native_us`

**AXIOM calling convention** (internal, the same on every call):

- Arguments 0..6 go in rax, rcx, rdx, r8, r9, r10, r11. The result comes back in rax.
- On entry, rsp ≡ 8 (mod 16): a normal `call`.
- AXIOM code clobbers only rax, rcx, rdx, r8–r11 and flags. It never touches rbx, rbp, rsi, rdi,
  r12–r15 or xmm.
- A platform capability called from AXIOM gets its arguments in the same registers. It may clobber
  the same set and must keep everything else, including Win64's callee-saved registers. That is the
  Win64 rule already.

When the platform calls `ui_init`, `ui_frame` or `ui_touch`, a three-instruction adapter is enough.
For example, from Win64:

```
mov rax, rcx
mov rcx, rdx
mov rdx, r8
call axiom:ui_touch
```

Before calling any Win32 function, a capability must itself:

- align rsp to 16
- reserve the 32-byte shadow space
- pass arguments in rcx, rdx, r8, r9

**Frames.** Each AXIOM function does `sub rsp, frame+8` … `add rsp, frame+8; ret`, with frame a
multiple of 16 and below 4 KiB. That means no stack probe is needed. Nothing is pushed and no
non-volatile register is saved, so a single `UWOP_ALLOC_SMALL` or `UWOP_ALLOC_LARGE` per function
describes it for `.pdata`/`.xdata`. Unwind data is optional, because AXIOM never raises SEH
exceptions: a fault exits through `native_fault`. It only matters if you want debuggers or crash
dumps to walk through AXIOM frames.

## Windows on ARM64

The ARM64 emitter needs no change. Its scalar code uses only x0–x12, x30 and sp, never x18 (which
Windows keeps for the TEB). Imports are reached through `adrp`/`ldr` of a `got:<name>` label, which
the PE writer can point at IAT slots.
