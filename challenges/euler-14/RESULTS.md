# Verification results

Verified 2026-12-07 on GitHub Actions Ubuntu x86-64, hosted AXIOM engine (not direct native code generation). Tested revision: [f2a65d0](https://github.com/Perry3Dnl/AXIOM/commit/f2a65d08c41aabdbde26cc62098d6b9267d71544). [Run #47809335914](https://github.com/Perry3Dnl/AXIOM/actions/runs/47809335914). One shared engine build; elapsed times include compilation, process overhead and independent verification, excluding the shared engine build. No performance comparison is implied.

- **PASS: 24/24 grouped checks**; 25 AXIOM expressions, 4.2 s reported hosted execution, 4513 ms total.
- Source blob: `edda49aee0b384f7abd03dfc816bd7d12908485d`.
- Chain lengths 0..3000 entry by entry, best starts for limits 1..300, edge tables, twenty larger limits through 200000, and published example (13 has 10 terms). Independent Python and C plain walks.
- Default scope only; full million-start test not executed. Final answer omitted.
