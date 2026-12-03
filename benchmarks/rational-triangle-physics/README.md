# ARTP — AXIOM Rational Triangle Physics Benchmark

Status: initial exact candidate passed GitHub-hosted smoke verification: 39 exact state comparisons, budget recovery and mass/area conservation. See VALIDATION.md for evidence and remaining work. Preliminary exact P0 timings are recorded in PERFORMANCE.md; this is not full benchmark completion.

Independent material points, no interactions or water-plane clipping. See SPECIFICATION.md. First milestone uses a translated 3-4-5 right triangle (area 6, perimeter 12), with horizontal or vertical orientation, deterministic inputs, R=1/10, persistent exact state and A/B/C arithmetic. Python is strictly the independent oracle and harness. The AXIOM engine performs all reported simulation calculations.

Run through GitHub Actions using the ARTP smoke verification workflow on a GitHub-hosted runner. The workflow builds the host and runs the independent verifier. Do not execute benchmark workloads on the user's local machine.

Manual workflow ARTP verification and performance, bounded to 5 minutes. No automatic triggers, schedules or matrices. It checks correctness, then collects five samples per case after a warm-up, up to 10,000 points and a 150-second harness budget. Seven-day artifacts contain raw timing/memory/cost/rational-width data and a summary. Run only on GitHub-hosted runners. Quantization, remainder policies, larger tiers and parallel execution remain follow-ups.
