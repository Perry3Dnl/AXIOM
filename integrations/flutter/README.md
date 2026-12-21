# Optional Flutter integration probe

Real Flutter SDK 3.32.8, real Flutter widgets, and a checked EXONOMS program compiled to standalone ARM64 instructions. The focused workflow compiles the program, checks its output, installs Flutter and tests a button invoking that executable and displaying its exact decimal result. On the x86-64 CI runner QEMU executes the ARM64 machine code; it is a verification tool, not an EXONOMS runtime.

This is a Flutter-hosted test fixture with temporary process transport, not the intended EXONOMS-owned Flutter module. It deliberately does not pretend that process invocation implements the pinned native function ABI. No Flutter dependency is added to ordinary EXONOMS builds. Next: generic direct native function connections, then EXONOMS-owned embedding, event and resource contracts, and packaging. SDK version is pinned by release tag, not yet by verified artifact digest. Tests must pass before any support claim.
