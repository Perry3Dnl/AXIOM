# Validation status

Verified on a GitHub-hosted Ubuntu runner, 2026-12-02. No local benchmark execution.

Passing run: https://github.com/Perry3Dnl/AXIOM/actions/runs/46859491797
Tested benchmark commit: 10cf8a8318c7d7150936c8a9c0636f8368eb087f (PR merge checkout).

The engine built successfully. The AXIOM-C candidate compiled and executed; the independent Fraction oracle confirmed 39 exact state comparisons across A/B/C, R=1/10, horizontal/vertical fixtures, and 0/1/2 frames. Budget recovery and mass/area conservation also passed. The first hosted attempt found uncalled zero-argument verification functions; the benchmark/harness was corrected without engine changes.

The temporary PR trigger was removed after verification. The workflow is manual-only with a five-minute timeout, no schedule, and no matrix. Benchmark execution belongs on GitHub-hosted runners.

Performance follow-up passed on GitHub-hosted run https://github.com/Perry3Dnl/AXIOM/actions/runs/46861024467 at benchmark commit 2ac6c9dfc8063bba0ed819721c3767dc7d8c05e8. See PERFORMANCE.md and PERFORMANCE-samples.json. Twenty-one case/variant combinations completed five samples after one warm-up, up to 10,000 points over two frames. C used 7.3% less median frame time than A for N=1000/R=10. The 10-frame C-only exact workload exceeded the external 6-second timeout; 60/100-frame and larger point tiers were skipped. No long-horizon or full specification completion claim.

The manual workflow now runs correctness and bounded performance checks and uploads seven-day result artifacts. No automatic triggers or schedules remain. Varied materials, quantization modes, larger tiers, allocation/normalization counters, parallel equivalence, reversed-order and atomic-frame checks remain pending.
