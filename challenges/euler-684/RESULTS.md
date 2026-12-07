# Verification results

## V2 (core powmod), 2026-12-07

[Successful run #47810685852](https://github.com/Perry3Dnl/AXIOM/actions/runs/47810685852), revision be3ed9c23aeecd5d460c26a50f5c73fcf9eaf596. All 392 independent comparisons passed on the hosted engine. Matched 3000 varying prefixes, median of three process wall times; compilation excluded. Output agreement verified.

| Implementation | Median ms |
|---|---:|
| Original hosted | 905.792 |
| Original native requested (fallback) | 915.356 |
| V2 hosted | 92.689 |
| V2 native | 11.890 |
| C -O3 -march=native (V2 algorithm) | 7.410 |

V2 native stats: 5 functions, 3000 entries, 0 bails. Original native stats: 5 functions, 56 entries, 56 bails. No claim of superiority over C. Final answer omitted. V3 pending verification.
