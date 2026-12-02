# Validation status

Verified on a GitHub-hosted Ubuntu runner, 2026-12-02. No local benchmark execution.

Passing run: https://github.com/Perry3Dnl/AXIOM/actions/runs/46859491797
Tested benchmark commit: 10cf8a8318c7d7150936c8a9c0636f8368eb087f (PR merge checkout).

The engine built successfully. The AXIOM-C candidate compiled and executed; the independent Fraction oracle confirmed 39 exact state comparisons across A/B/C, R=1/10, horizontal/vertical fixtures, and 0/1/2 frames. Budget recovery and mass/area conservation also passed. The first hosted attempt found uncalled zero-argument verification functions; the benchmark/harness was corrected without engine changes.

The temporary PR trigger was removed after verification. The workflow is manual-only with a five-minute timeout, no schedule, and no matrix. Benchmark execution belongs on GitHub-hosted runners.

This is a correctness smoke result, not a performance or full specification completion claim. Varied materials, quantization modes, larger tiers, detailed instrumentation, parallel equivalence, reversed-order and atomic-frame checks remain pending.
