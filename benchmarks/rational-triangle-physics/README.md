# ARTP — AXIOM Rational Triangle Physics Benchmark

Status: initial exact candidate passed GitHub-hosted smoke verification: 39 exact state comparisons, budget recovery and mass/area conservation. See VALIDATION.md for evidence and remaining work. No performance claims.

Independent material points, no interactions or water-plane clipping. See SPECIFICATION.md. First milestone uses a translated 3-4-5 right triangle (area 6, perimeter 12), with horizontal or vertical orientation, deterministic inputs, R=1/10, persistent exact state and A/B/C arithmetic. Python is strictly the independent oracle and harness. The AXIOM engine performs all reported simulation calculations.

Run through GitHub Actions using the ARTP smoke verification workflow on a GitHub-hosted runner. The workflow builds the host and runs the independent verifier. Do not execute benchmark workloads on the user's local machine.

Manual workflow ARTP smoke verification, bounded to 5 minutes. No automatic runs, schedules or artifacts. Quantization, remainder policies, large-scale timing and parallel execution are follow-up milestones, not implemented in this candidate.
