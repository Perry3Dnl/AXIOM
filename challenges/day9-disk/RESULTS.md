# Verification results

Verified 2026-12-07 on GitHub Actions Ubuntu x86-64, hosted AXIOM engine (not direct native code generation). Tested revision: [f2a65d0](https://github.com/Perry3Dnl/AXIOM/commit/f2a65d08c41aabdbde26cc62098d6b9267d71544). [Run #47809335914](https://github.com/Perry3Dnl/AXIOM/actions/runs/47809335914). One shared engine build; elapsed times include compilation, process overhead and independent verification, excluding the shared engine build. No performance comparison is implied.

| Part | Independent oracle comparisons | Total elapsed | Sum of reported hosted execution times (rounded batches) |
|---|---:|---:|---:|
| 1 | 200/200 PASS | 1236 ms | 39 ms |
| 2 | 200/200 PASS | 1368 ms | 138 ms |

Source blobs: part1 `d89c0b3ea4085abf63d3f6b1152ada6d37b3aa1f`, part2 `c16d472acbde35201496c8ae7e23d7ee95e41382`.
Default verifier: example, edge cases, deterministic random inputs, zero-heavy and multi-segment inputs; optional --large was not run. Example checksums 1928 and 2858 respectively.

## Independent verification (EXONOMS, since 12-24)

`verify1_test.axc` and `verify2_test.axc` (run by `axiom-test`, workflow challenges.yml) compare each
part with a reference that expands the disk block by block: part 1 fills free blocks with the last file
blocks in reverse order, part 2 keeps the free spans as a list (touching spans merged) and moves each
file, highest id first, to the first span that fits. 200 cases (the sample, edge shapes, runs of 0 and 9,
random strings with 10 %, 50 % and 90 % zeros) and one 2,000-digit string. Changing the solver's series
sum makes both fail. The Python `verify.py` and its workflow `day9-part1.yml` were removed.
