# Exact-number optimization: paired results

Run: https://github.com/Perry3Dnl/AXIOM/actions/runs/46870174474
Engine PR: https://github.com/Perry3Dnl/AXIOM/pull/93 (stacked on benchmark PR #92).
Baseline commit: a66c6a727bf6beb6ade022224a432e5df64d7cc5.
Tested candidate commit: 31a1addd24d8b873b8e56249b496ffa93ddb52e9 (PR merge checkout).
Full raw samples (one-day artifact): https://github.com/Perry3Dnl/AXIOM/actions/runs/46870174474/artifacts/15596973958
Durable summary rows: EXACT-OPTIMIZATION-samples.json.

## Engine change

axiom_adapter/axiom_num.c now performs multi-limb division one base-2^32 quotient digit at a time, with normalization, estimate correction and add-back. It also shortcuts magnitude ordering and machine-width division. GCD uses two reusable binary-GCD work buffers and switches to hardware uint64 Euclid when possible, eliminating division and allocation on each large-GCD iteration. No external numeric library, floating-point approximation, physics/formula change, bytecode change or native-backend change.

## Paired performance

Both engines were built with identical -O2 flags on the same GitHub-hosted runner and executed identical compiled AXIOM bytecode. Each case has one warm-up and five measured samples per engine, with alternating order. No cost() wrapper. Each entry is the median of the five per-process mean times across two frames. Timed frame phases exclude initialization and final JSON/output. These are preliminary two-frame exact P0 results; phase-marker overhead remains. The shared runner is different from earlier runs, so speedups use this run's paired baseline, not prior absolute timings.

| Points | Variant | Before ms/frame | After ms/frame | Speedup | After point updates/s |
|---:|:---:|---:|---:|---:|---:|
| 1000 | A | 157.389 | 21.559 | 7.30× | 46384 |
| 1000 | B | 149.811 | 17.268 | 8.68× | 57911 |
| 1000 | C | 146.721 | 16.811 | 8.73× | 59486 |
| 10000 | A | 1580.451 | 219.605 | 7.20× | 45536 |
| 10000 | B | 1498.175 | 174.258 | 8.60× | 57386 |
| 10000 | C | 1467.991 | 170.114 | 8.63× | 58784 |

At 10,000 points, C improved 8.63× to about 58,784 updates/s. The user target is 100,000 updates/s, so about 1.70× further improvement is still required on this runner. This does not establish 144 FPS over an extended simulation.

## Longer-horizon probes

Each probe below is one fresh process per engine and includes initialization/output, so it is distinct from the repeated per-frame timing table. Both completed engines returned byte-for-byte identical output.

| Frames | Points | Before process time | After process time |
|---:|---:|---:|---:|
| 3 | 10 | 71.898 ms | 3.556 ms |
| 4 | 10 | 3224.929 ms | 20.698 ms |
| 10 | 10 | Timeout at 6 s | Timeout at 6 s |

The 10-frame exact probe still exceeded six seconds on both engines. No exact long-horizon throughput claim is made. Rational growth remains an issue even with faster primitives.

## Correctness evidence

- 12,454 signed division/GCD cases checked against Python integers and math.gcd, with input immutability and zero/sign checks. Includes 32/64-bit boundaries, up to 4096-bit numerators, quotient-boundary cases and large common powers of two. gcd(0,0) separately passed.
- 4,000 independently expected cases under AddressSanitizer and UndefinedBehaviorSanitizer passed.
- make -C axiom_adapter test passed.
- Budget tests passed; the change affects numeric scratch work and preserves the existing logical step/cell model.
- 56/56 conformance cases passed, zero known divergences.
- ARTP oracle: 39 exact state comparisons, budget recovery and mass/area conservation passed.
- Baseline and optimized engines produced identical output on every completed common paired workload. A/B/C also produced matching hashes at each size.

All execution occurred in GitHub Actions. No local benchmark execution. The dedicated workflow is restored to manual-only after this run; diagnostic artifacts have one-day retention. The original standalone benchmark branch is unchanged by the engine optimization.
