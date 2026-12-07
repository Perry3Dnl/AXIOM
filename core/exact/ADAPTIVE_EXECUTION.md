# Unified adaptive execution

Owner direction, 2026-12-07: one AXIOM source, one computational meaning,
hardware-specific realization managed by AXIOM. No inherited word-width
language limits or mandatory additional runtime abstraction layers.

## Implementation contract

- Keep semantic facts independent of target storage and instruction widths.
- Reuse the existing compiler fact infrastructure (compiler/axfacts.py);
  do not build a parallel optimizer or per-platform language.
- Select register, packed, multi-limb or other representations according
  to proven bounds, lifetime, access pattern and target cost. Minimum payload
  width is not necessarily the fastest physical layout.
- Unknown bounds require an exact general path or a proven runtime guard
  with exact continuation. Until implemented, reject unsupported native
  compilation explicitly; never truncate, silently approximate or restart
  observable effects.
- Keep host capability, ABI, executable packaging and machine instruction
  selection target-specific. Resolve choices at build time where practical.
- Preserve exact values, failures, budgets, effect ordering and ownership
  across realizations. Device availability and external inputs can differ.
- No mandatory tracing GC. Prefer proven lifetime reuse, explicit ownership
  and safe dynamic reclamation where necessary.
- Evaluate improvements with matched algorithms, independent reference
  checks, memory traffic, peak allocation and elapsed execution time.

## First increment

compiler/axrepresentation.py introduces a pure compile-time integer shape
calculation with unbounded mathematical interval endpoints. Its tests
exercise signed and unsigned boundaries through 1024 bits and compare
small intervals against direct mathematical inequalities. It is not yet
wired into axfacts or an emitter. Never pass clipped int64 analysis bounds
as if they were proven exact intervals.

Next: audit the existing interval lattice and separate unknown bounds from
machine-width limits; integrate proven shape facts into existing lowering,
then connect exact overflow continuation and storage selection. Coordinate
with #140 (arithmetic), #136/#138 (hosted memory), #137/#139 (device
backends). No new opcode or runtime ABI in this increment.

Status: standalone fact helper implemented and locally executed. Four unit tests
pass, including 34,320 exhaustive interval/slot comparisons and boundaries
through 1024 bits. Initial test caught zero-only signed one-bit fit; corrected.
Tested source and test blob hashes matched GitHub. Existing axfacts FULL and
clamp use signed int64 limits, so integration remains blocked on separating
semantic bounds from native realization bounds. No emitter or performance
claim; no Actions run.
