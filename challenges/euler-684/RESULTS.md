# Verification results

Verified 2026-12-07 on GitHub Actions Ubuntu x86-64, hosted AXIOM engine (not direct native code generation). Tested revision: [f2a65d0](https://github.com/Perry3Dnl/AXIOM/commit/f2a65d08c41aabdbde26cc62098d6b9267d71544). [Run #47809335914](https://github.com/Perry3Dnl/AXIOM/actions/runs/47809335914). One shared engine build; elapsed times include compilation, process overhead and independent verification, excluding the shared engine build. No performance comparison is implied.

- **PASS: 384/384** independent comparisons; total 1988 ms; verifier-reported compilation plus execution 1.904 s.
- Source blob: `2daf9bb4477994a5d7d4b2437fc17ded37da74f9`.
- Independent enumeration and geometric-series oracle; Fibonacci prefix checks and full problem included. Final answer omitted.
