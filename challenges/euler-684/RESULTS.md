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

V2 native stats: 5 functions, 3000 entries, 0 bails. Original native stats: 5 functions, 56 entries, 56 bails. No claim of superiority over C. Final answer omitted.


## V3 (modular recurrence), 2026-12-07

[Successful run #47811219180](https://github.com/Perry3Dnl/AXIOM/actions/runs/47811219180), tested revision `1c1aff37575739fb2bab1101eaf5cce5b0627bbc`. Ubuntu 26.04 x86-64 hosted runner. **400/400 independent hosted comparisons passed**, including prefixes through index 1000 and single-value inputs beyond 1000 decimal digits. The benchmark separately compared native and hosted output against the matched C recurrence. Native stats collected outside timed trials.

| Workload | V2 hosted | V2 native | V3 hosted | V3 native | C -O3 -march=native (V3) |
|---|---:|---:|---:|---:|---:|
| 3000 varying prefixes | 70.120 ms | 9.059 ms | 68.147 ms | 2.062 ms | 1.167 ms |
| One prefix through index 100000 | — | — | 53.386 ms | 1.779 ms | 1.108 ms |

Median of five process wall times after one warm-up, compilation excluded, startup included. Both workloads returned identical outputs in all compared modes. Native stats: V3 batch 3000 entries, zero bails; V3 scale one entry, zero bails. V3 native is 4.39x faster than V2 native in the same run; C remains 1.77x and 1.61x faster for batch and scale respectively. C baseline is matched to the recurrence, not a claim about the fastest available online implementation. Batch is a synthetic repeated-prefix workload; scale computes one generalized problem without repeated prefixes. No final Euler answer published. No isolated kernel timing, allocation metrics or cross-platform measurements collected.

Compile times (AXC / native library): V2 batch 51.012 / 188.806 ms; V3 batch 60.898 / 160.844 ms; V3 scale 55.172 / 149.255 ms. Independent correctness suite compilation plus hosted execution: 1.179 s.
