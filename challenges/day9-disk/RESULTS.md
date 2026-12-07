# Verification results

Verified 2026-12-07 on GitHub Actions Ubuntu x86-64, hosted AXIOM engine (not direct native code generation). Tested revision: [f2a65d0](https://github.com/Perry3Dnl/AXIOM/commit/f2a65d08c41aabdbde26cc62098d6b9267d71544). [Run #47809335914](https://github.com/Perry3Dnl/AXIOM/actions/runs/47809335914). One shared engine build; elapsed times include compilation, process overhead and independent verification, excluding the shared engine build. No performance comparison is implied.

| Part | Independent oracle comparisons | Total elapsed | Sum of reported hosted execution times (rounded batches) |
|---|---:|---:|---:|
| 1 | 200/200 PASS | 1236 ms | 39 ms |
| 2 | 200/200 PASS | 1368 ms | 138 ms |

Source blobs: part1 `d89c0b3ea4085abf63d3f6b1152ada6d37b3aa1f`, part2 `c16d472acbde35201496c8ae7e23d7ee95e41382`.
Default verifier: example, edge cases, deterministic random inputs, zero-heavy and multi-segment inputs; optional --large was not run. Example checksums 1928 and 2858 respectively.
