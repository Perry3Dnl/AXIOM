# Why the initial ARTP implementation is slow

Measured entirely on GitHub Actions, 2026-12-02:
https://github.com/Perry3Dnl/AXIOM/actions/runs/46868606600

Tested benchmark commit: e03dfe2c1fdc9eb647756796ac68d2c0c4bc1798 (PR merge checkout).
No engine changes or quantization were used. All compared results matched the exact Fraction oracle.

## Dominant cost: rational normalization through big-integer division

A gprof run of variant C, 10,000 points, two frames, without cost(), attributed **88.13% of sampled CPU self time** to axb_divmod_trunc: 1.93 of 2.19 sampled seconds. There were **14,909,430 division calls**, 750,084 GCD calls, and 760,084 rational-result normalizations. This profile covers the entire VM run, including initialization and output, not just frame intervals. Sampling is coarse (10 ms); the profile binary uses -pg and is diagnostic, not a performance timing baseline. Inlining affects function attribution. See PROFILE-gprof.txt.

The source explains the hotspot:

- axiom_adapter/axiom_num.c, axb_divmod_trunc: divisors larger than one 32-bit limb use bit-at-a-time long division.
- axb_gcd: Euclid repeatedly calls that division and allocates quotient/remainder buffers.
- axiom_adapter/axiom_vm2.c, rat_result: every rational arithmetic result is normalized by GCD and two further divisions.
- arith: rational operands are copied; addition/subtraction cross-multiply the denominators; multiplication multiplies before normalization. It does not first cancel common factors or specialize equal denominators.

Thus small physics formulas generate many general-purpose arbitrary-precision operations. Exactness alone does not establish that this throughput is unavoidable.

## Controls isolate the issue

Each timing below uses 1,000 points, two frames, one warm-up and three measured fresh processes. Frame intervals exclude initialization and final JSON/output.

| Case | Median mean ms/frame |
|---|---:|
| Raw exact physics, no cost() | 118.944 |
| Exact physics wrapped in cost() | 117.407 |
| Rebuild the same nested records, no physics arithmetic | 0.656 |

The copy control preserves the same point/static/state/vector record shape and existing numerical values, but does not allocate new rational results. It isolates that limited record/copy workload; it is not a complete allocation-cost decomposition.

Raw frame 1 was about **15 ms**; frame 2 about **223 ms**. The second exact integration step is already roughly 15 times slower than the first in these fixtures. This is measured growth in computation cost, not a claimed fixed per-point frame time. See PROFILE-samples.json.

The earlier concern about cost() disabling fusion was valid in the source, but this control shows that removing cost() **does not recover the missing throughput for this workload**. The small raw/cost difference is not a speedup claim.

## Why prime counting runs differently

The prime sieve uses packed 0/1 tables, fused scatter marking/fill and population counts; supported integer helpers can also run natively. This rational record workload does not hit those same bulk numeric paths.

Trying the existing native compiler produced **0 of 24 functions native**, and attaching the resulting module reported 0 entries and 0 bails. Rejection reasons include DIV (exact rational division), SEQ, structured parameters and unsupported effects. Ordinary-host process median: 251.277 ms; native-attached: 252.523 ms, both including startup/output. The native option cannot accelerate a program for which it emits no native functions. See PROFILE-native-report.txt.

The checked-in segmented-sieve report records 0.86 seconds at 10^9 and 11.4 seconds at 10^10, rather than under one second at 10^10. These are that report's prior machine measurements, not a rerun here:
https://github.com/Perry3Dnl/AXIOM/blob/artp-initial-benchmark/benchmarks/segmented-sieve/README.md

## Engineering target

The user clarified **100,000 point updates per second**, about 694 active points at 144 FPS before other frame work. This is roughly an 11-fold short-horizon throughput target relative to the earlier 9,200 updates/second, not a 1,565-fold target.

The evidence supports improving the exact numeric path first: faster GCD/multi-limb division, avoiding redundant normalization, guarded small-rational operations, and cross-cancellation/equal-denominator specializations. Changes must preserve exact results, normalization, failures and logical cost/budget semantics. The profile does not prove that any one change reaches the target. Native rational/record support is a separate missing capability. Bounded-precision modes remain a separate model comparison, not a substitute for diagnosing this engine hotspot.

No engine optimization is implemented in this investigation. The original physics benchmark remains separate and unchanged. The profile script and measurements make the next engine change reviewable and measurable.
