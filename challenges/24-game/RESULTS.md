# Verification results

Verified 2026-12-07 on GitHub Actions Ubuntu x86-64, hosted AXIOM engine (not direct native code generation). Tested revision: [f2a65d0](https://github.com/Perry3Dnl/AXIOM/commit/f2a65d08c41aabdbde26cc62098d6b9267d71544). [Run #47809335914](https://github.com/Perry3Dnl/AXIOM/actions/runs/47809335914). One shared engine build; elapsed times include compilation, process overhead and independent verification, excluding the shared engine build. No performance comparison is implied.

- **PASS: 3/3**; 154 ms total.
- Source blob: `16e85d68b1b59fa53acfc9bea3a7087f64e67c13`.
- Exact rational witnesses: `8/(3-(8/3))` and `6/(1-(3/4))` evaluate to 24 and consume the supplied digits; [1,1,1,1] reports no solution.
- Scope: existing three-case verifier, not exhaustive.
