# W-0005 discovery report

## Implemented reusable mathematics observed in the repository

### 1) Polynomial summation and matrix-vector evaluation
- Location: `compiler/modules/axiom/polynomial.axc`
- Contracts: `polynomial_sum(cs:Seq[I], start:I, count:N) : I !Range !Oob`; `polynomial_matrix_vector(cs:Seq[I], xs:Seq[I], row_origin:I, column_origin:I, rows:N) : Seq[I] !Range !Oob`
- Semantics: exact integer polynomial evaluation over an arithmetic progression; matrix-vector form reuses the same Horner-style polynomial kernel across rows.
- Shared-core equivalent: already in the shared compiler module rather than game code.
- Evidence: `core/exact/tests/polynomial_sum.axc` validates against direct cubic/matrix references and large counts.

### 2) Affine recurrence advancement
- Location: `compiler/modules/axiom/recurrence.axc`
- Contract: `affine_advance(a:I,b:I,x:I,n:N) : I !Bound`
- Semantics: closed-form advancement of `x <- a*x + b` over `n` steps with exact integer semantics and boundedness contract.
- Shared-core equivalent: already in the shared compiler module.
- Evidence: `core/exact/tests/polynomial_sum.axc` checks large-count agreement against explicit fold iteration.

### 3) Walsh-Hadamard and subset transforms
- Location: `compiler/modules/axiom/transforms.axc`
- Contracts: `walsh_hadamard`, `inverse_walsh_hadamard`, `subset_zeta`, `subset_mobius`, `xor_convolution`, `or_convolution` all as `Seq[I] -> Seq[I]` with `!Range !Oob`.
- Semantics: exact linear transforms over finite index sets; convolution kernels convert multiplication into transform domain and back.
- Shared-core equivalent: already in the shared compiler module.
- Evidence: `core/exact/tests/transforms.axc` cross-checks each transform against direct definitions across sizes and random seeds.

### 4) Water-solver density constraint kernel
- Location: `core/physics/water/solver.axc` with verifier in `core/physics/water/verify.py`
- Semantics: exact fixed-point density/pressure iteration with integer-only arithmetic, warm starts, sleep/wake thresholds, and added-mass handling; useful as a candidate source of reusable conservation/constraint machinery.
- Shared-core equivalent: none found in current shared core; this is application-specific today.
- Evidence: verifier doc states the kernel computes density, gradients, added mass, sleep and wake behaviour; measured examples in `core/physics/water/README.md` show the existing limits and cost model.

## Ranked migration candidates

1. **Generalize the water density/constraint kernel into a shared conservative-constraint solver.**
   - Highest general computational benefit because it combines iterative constraint satisfaction, exact fixed-point arithmetic, added-mass weighting, and sleep/wake locality.
   - Likely reusable beyond the game engine for any discrete particle or constraint-based simulation.
   - Needs careful extraction to avoid water-specific geometry, block fitting and game heuristics.
   - Tests to measure: equivalence on existing water scenes, tick cost on asleep/awake pools, and bounds on fixed-point intermediates.

2. **Promote recurrence advancement patterns into a general exact recurrence toolkit.**
   - Already shared in `compiler/modules`, but worth prioritizing for reuse and integration because the contract is small and exact.
   - Useful for all programs that repeatedly apply affine updates or similar recurrences.
   - Tests to measure: agreement with explicit folds, large-count correctness, and regression coverage for overflow/boundary cases.

3. **Expand transform utilities as a general exact transform toolkit.**
   - High general benefit for combinatorial convolution and spectral-style exact computation.
   - Already present in shared modules, so the migration priority is to reuse them from consumers rather than duplicate them.
   - Tests to measure: round-trip identity, direct convolution agreement, and scaling with transform size.

4. **Polynomial summation and polynomial matrix-vector evaluation.**
   - Useful shared exact arithmetic kernels, but already represented in the shared compiler module.
   - Migration value is lower than the water solver because it appears already centralized and tested; the remaining work is consumer reuse and broader exposure.
   - Tests to measure: direct-vs-formula agreement on higher degrees and large counts.

## Suggested bounded next work items

- Create a shared-core item to extract the water density/constraint loop into a reusable conservative-solver module, with explicit geometry and sleep/wake boundaries.
- Create a follow-on item to add measured parity tests for the water solver against the shared solver, including tick counts and fixed-point bound checks.
- Create a small integration item to route any future recurrence or transform consumers through the shared compiler modules instead of local copies.
