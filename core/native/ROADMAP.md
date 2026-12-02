# Toward AXIOM-authored native applications and self-hosting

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
