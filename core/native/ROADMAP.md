# Native-only execution and self-hosting

Binding owner decision: [NATIVE_ONLY.md](NATIVE_ONLY.md). Migration tracked in #undefined. No fallback execution backend in the final architecture.

1. **Direct instruction/executable emission:** restricted AArch64/Linux subset,
   no generated C or runtime interpreter (arm64/). Bootstrap compiler is Python.
2. Add verified control flow, calls, failures and exact numeric runtime support.
   Reject unsupported programs until their semantics are implemented; never
   silently wrap integers or assume int64 means AXIOM's unbounded integer domain.
3. Port the emitter/compiler/runtime support into AXIOM. Bootstrap with the current
   toolchain, then test compiler self-reproduction and cross-stage program parity.
4. Implement platform entry/ABI and framebuffer/raw-input bindings for native
   Android applications; preserve the AXIOM UI renderer. Android-specific build,
   packaging, lifecycle and device requirements need separate hosted/phone evidence.
5. Replace the existing C interpreter/Java Android bridge only as the native
   AXIOM implementation becomes complete and verified.

A compiler being written in AXIOM and an AXIOM program executing as machine code
are separate milestones. Existing bootstrap tools and test infrastructure can be
implemented in other languages without being dependencies of the generated program.
A stock phone's OS, graphics stack and drivers remain platform dependencies; no
claim of an all-AXIOM operating system is made.

All execution by this agent stays in GitHub Actions, never the owner's PC. Keep
native work in core/native/ and UI implementation in ui/. Do not modify the stable
engine/registry ABI to make the experimental backend appear complete.

## Shared native architecture

The benchmark suite measures compiler capabilities; it does not define them.
Use common typed lowering and mathematical proofs for all programs. Do not
recognize a benchmark name or substitute a benchmark implementation.

First consolidation: the Linux ARM64 source compiler owns bounded integer
arithmetic, integer comparison, bitwise instruction selection and scalar
representation. Collection lowering inherits those operations; its buffer
primitives remain reusable ARM64 emitters. This is not yet a shared typed IR.

Next: explicit value facts and control-flow joins, typed virtual registers,
liveness/allocation, ownership and memory lifetime, exact general integers,
record-valued loops, callable functions and recursion, then portable
optimization passes and target-specific instruction selection. Android and
the existing C-backed native backend remain separate until integration is
reviewed. Preserve exact semantics, reject unsupported programs, and keep
reference C confined to independent verification. Cross-benchmark correctness
is mandatory; compare performance on the same runner before making claims.

## Platform compatibility priority

See [shared device implementation roadmap](device/PLATFORM_ROADMAP.md) for desktop parity, acceptance tests and coordination with ongoing Android and self-hosting work.
