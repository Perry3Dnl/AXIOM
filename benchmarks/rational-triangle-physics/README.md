# ARTP — AXIOM Rational Triangle Physics Benchmark

Status: initial implementation candidate, not compiler- or runtime-validated. No performance claims.

Independent material points, no interactions or water-plane clipping. See SPECIFICATION.md. First milestone uses a translated 3-4-5 right triangle (area 6, perimeter 12), with horizontal or vertical orientation, deterministic inputs, R=1/10, persistent exact state and A/B/C arithmetic. Python is strictly the independent oracle and harness. The AXIOM engine performs all reported simulation calculations.

Run locally on Linux after building the host:
    make -C axiom_adapter
    python3 benchmarks/rational-triangle-physics/verify.py

Manual workflow ARTP smoke verification, bounded to 5 minutes. No automatic runs, schedules or artifacts. Quantization, remainder policies, large-scale timing and parallel execution are follow-up milestones, not implemented in this candidate.
