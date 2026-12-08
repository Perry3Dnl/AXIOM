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

## Implemented foundation

compiler/axrepresentation.py introduces a pure compile-time integer shape
calculation with unbounded mathematical interval endpoints. Its tests
exercise signed and unsigned boundaries through 1024 bits and compare
small intervals against direct mathematical inequalities. `IntegerInterval`
supports addition, subtraction, negation, multiplication (including sign-sensitive
infinite bounds), join, widening, floor division and remainder by a positive
constant, and integer square root of proven nonnegative inputs.

`axfacts.semantic_integer_intervals` reuses the decoded control-flow graph and
register kinds. It propagates literals, moves and these arithmetic transfers,
joins branches and widens loops without hardware-width bounds. Negative constant
divisors use AXIOM's Euclidean quotient. Unknown parameters, calls and unsupported
transfers remain unknown. Zero divisors do not yield a known result. There is no
branch narrowing or interprocedural propagation yet.

The JSON facts export includes `semantic_integer_intervals_before` beside the
existing native `intervals_before`. Only kind-analyzed native candidates currently
appear in that export; this is not semantic analysis of every AXIOM construct.
Semantic facts are not substituted for `Ranges`, whose `FULL` and clipping are
conditional on successful native word-sized realization. Never pass those clipped
bounds as unbounded proofs or use mathematical result facts to remove failure checks.

Local verification includes exhaustive finite arithmetic, sampled semi-infinite
interval containment, widening, wide values, branches, loops, unknown writes,
division-by-zero conservatism and a real compiled 100-digit expression exported
without clipping. Run the existing tests:

```
python3 -m unittest compiler/tests/test_axrepresentation.py compiler/tests/test_unbounded_intervals.py compiler/tests/test_semantic_intervals.py
python3 compiler/tests/test_axfacts.py
```

Next: integrate proven shape facts into lowering and connect native exact overflow
continuation and storage selection. Those remain incomplete. No new opcode,
runtime ABI, interpreter or automatic native promotion is introduced here.
