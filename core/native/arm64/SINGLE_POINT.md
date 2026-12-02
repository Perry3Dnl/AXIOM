# Native single-point ARTP

The original AXIOM material-point physics code now executes **one point for one complete
semi-implicit Euler update** as a standalone AArch64 Linux ELF. The artifact has no AXIOM
interpreter, C runtime, generated C, dynamic loader or shared-library dependency.

The entry in examples/single_point.entry.axc is appended to the unchanged
benchmarks/rational-triangle-physics/solver.axc. It calls that file's actual make_static,
accel and advance definitions; the physics formulas are not rewritten in the compiler.

## Compilation and execution

source_native.py uses the standard Python AXIOM parser/checker at build time, then:
- Inlines supported nonrecursive AXIOM function calls.
- Lowers immutable vector/material/state records into native stack slots.
- Emits ARM64 comparisons, literal-match branches and need guards.
- Emits arithmetic, GCD normalization and numeric JSON formatting as machine instructions.
- Writes the ELF headers and instruction words directly.

No assembler, linker, C compiler or interpreter is called by this generation path. The Python
bootstrap tools are not in the executable. Fixed record/sequence shapes are compile-time
layouts; their scalar fields are computed and stored at runtime. Numeric JSON checks the
stored denominator at runtime to select integer or quoted canonical fraction formatting.

A runnable combined source, ELF, exact JSON output, disassembly, ELF headers and syscall trace
are in the hosted artifact. Build and execution remain in GitHub Actions, not on the owner's PC.

## Executed evidence

Run: https://github.com/Perry3Dnl/AXIOM/actions/runs/46877585490
Tested implementation: be19f7e11050f4977fc18ae0f09d47ec48894bed (PR merge checkout).

The native-arm64 job ran directly on an aarch64 Ubuntu runner:
- No QEMU; the job did not build or invoke the C AXIOM engine.
- 54 original-solver executions: A/B/C, y=-2/0/+2, U=0/1,
  resting velocity, moving x velocity, and a moving three-component velocity.
- Every state matched an independent Python Fraction force/mass oracle.
- A/B/C produced identical canonical JSON for the same initial conditions.
- Four additional inlining/record-lifetime/native-branch cases passed.
- A patched input instruction in the same ELF changed the exact computed result,
  without recompilation.
- Calculated state output is not embedded as an answer.
- Generation/execution passed with an empty tool PATH; ELF headers have no PT_INTERP
  or PT_DYNAMIC and mark the stack non-executable. strace shows the application doing
  write/exit syscalls (plus the launcher's initial execve), without opening runtime files.
- Unsupported full-scene loops, budgets, oversized values and failing casts rejected
  without an executable or fallback.

The separate x86/QEMU job also passed these cases, the 84 previous integer/text cases,
107 scalar rational cases and four fractional alias/format cases, with independent
instruction-encoding checks.

Direct ARM64 artifact:
https://github.com/Perry3Dnl/AXIOM/actions/runs/46877585490/artifacts/15598894814
(one-day diagnostic retention; source/tests are persistent in the repository).

## Limits

This is bounded exact scalar arithmetic: signed int64 numerators/intermediates and
positive denominators through INT64_MAX, checked before creating the artifact.
Supported source values flow from literal inputs; dynamic host input is not implemented.
No wraparound, approximation or C fallback is used.

The complete multi-point/frame driver, recursive functions, general sequence loops,
budgets and arbitrary-precision arithmetic are not supported. The single-point entry
does not call scene/run; acceptance requires those unsupported paths to reject.
No native throughput, 144 FPS, extended-simulation or phone-performance claim is made.
The earlier C-interpreter timings are not native measurements.

PR #95 is stacked on the scalar rational foundation in PR #94.
