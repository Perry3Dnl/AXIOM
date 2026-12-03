# Direct ARM64 rational milestone: hosted evidence

Run: https://github.com/Perry3Dnl/AXIOM/actions/runs/46874541156
Tested implementation: 9955aa4babb8151c13596b54c120d09a526d11b1 (PR merge checkout).
Artifact (one-day retention): https://github.com/Perry3Dnl/AXIOM/actions/runs/46874541156/artifacts/15597579854

Passed on 2026-12-02:
- Existing 84 direct ARM64 integer/text executions match the comparison oracle.
- 107 rational JSON cases and four fractional Dec/alias/lifetime cases match exact answers.
- Independent assembler oracle checks native GCD/reduction instruction encodings.
- A patched input instruction in the emitted ELF changes the computed fraction correctly.
- Calculated fraction output is not embedded as an answer.
- Native artifacts run under QEMU with an empty tool PATH; no runtime interpreter, dynamic loader or libc. Guest syscall traces use write/exit.
- Existing malformed/unsupported/overwrite tests and new rational-range/descriptor rejects pass.
- The complete ARTP solver explicitly rejects: "only one straight-line entry function supported".

This is an actual direct native arithmetic extension, not a C engine change. The bootstrap frontend/emitter are Python build tools; neither Python nor the comparison C interpreter is part of the executable. GNU assembler is an independent test oracle, not part of artifact generation.

Limits remain: one straight-line entry, signed int64 numerator and all intermediates, denominator through INT64_MAX. No automatic wraparound, approximation or fallback. Calls/control flow, record/sequence runtime storage and multi-limb arithmetic are still required for the complete physics benchmark. No native ARTP throughput or physical-device performance is claimed.

All execution was hosted; no local machine execution. PR #94 is a bounded foundation, not completion of the native physics work.
