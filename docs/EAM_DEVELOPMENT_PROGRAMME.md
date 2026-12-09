# EAM development programme

EXONOMS Adaptive Mathematics is the shared advanced mathematical library and compiler intelligence of EXONOMS. Public functions have simple checked contracts; internal algorithms may be as sophisticated as needed. Exact mathematics is the default. Approximation requires an explicit compatible precision contract. All execution is native, and mathematical values have no arbitrary machine-width language limit.

The 108 milestones below organize the canonical [objective registry](development-roadmap.json), not a second set of objectives. A milestone is verified only when all referenced objectives are verified or optimized within their recorded scope. Existing implementation evidence is preserved. Tracks can proceed concurrently; integrate automatic selection as capabilities mature.

## 1. Shared mathematical foundation

Establish shared contracts, property analysis, adaptive representation, native execution and independent measurement.

| Milestone | Canonical objectives |
|---|---|
| Audit and integrate existing mathematical implementations | `core.001` |
| Consistent mathematical function contracts | `language.001` |
| Mathematical property and structure analysis | `core.002` |
| Adaptive numerical representation selection | `core.004`, `aam.storage.001` |
| Exact and certified approximation contracts | `aam.verify.001` |
| Shared mathematical workspace management | `memory.008` |
| Algorithm selection infrastructure | `aam.cost.008`, `aam.cost.009` |
| Native execution integration | `core.006`, `core.007` |
| Independent correctness verification infrastructure | `aam.verify.006`, `testing.004` |
| Performance and memory measurement infrastructure | `testing.006`, `testing.007` |

## 2. Analytical calculation elimination

Replace iteration with mathematically equivalent reductions.

| Milestone | Canonical objectives |
|---|---|
| Generalized polynomial summation | `aam.reduction.001` |
| Automatic telescoping | `aam.reduction.002` |
| Symbolic summation | `aam.reduction.003` |
| Rational function reduction | `aam.reduction.004` |
| Generating function evaluation | `aam.reduction.005` |
| Exact combinatorial identities | `aam.reduction.006` |
| Recurrence acceleration | `aam.reduction.007` |
| Linear recurrence decomposition | `aam.reduction.008` |
| Quotient-grouped calculations | `aam.reduction.009` |
| Automatic analytical method selection | `aam.reduction.010` |

## 3. Structured mathematical representations

Avoid materializing mathematical objects when their structure suffices.

| Milestone | Canonical objectives |
|---|---|
| Separable mathematical expressions | `aam.reduction.011` |
| Polynomial matrix operators | `aam.reduction.012` |
| Matrix-free computation | `aam.matrix.006` |
| Exact low-rank representations | `aam.matrix.003`, `aam.verify.013` |
| Kronecker product decomposition | `aam.reduction.013` |
| Toeplitz and Hankel operators | `aam.reduction.014` |
| Displacement-rank mathematics | `aam.reduction.015` |
| Sparse and factorized hybrid representations | `aam.storage.007`, `aam.storage.008` |
| Automatic representation contraction and expansion | `aam.storage.011`, `aam.storage.012` |
| Structure-aware operation selection | `aam.matrix.001`, `aam.matrix.011` |

## 4. Advanced arithmetic and transforms

Select efficient exact arithmetic and transform algorithms.

| Milestone | Canonical objectives |
|---|---|
| Operand-size adaptive multiplication | `aam.kernels.017`, `aam.kernels.001` |
| Karatsuba and Toom–Cook algorithms | `aam.kernels.002`, `aam.kernels.003` |
| Exact number-theoretic transforms | `aam.kernels.005` |
| Chinese remainder reconstruction | `aam.kernels.012` |
| Adaptive convolution | `aam.kernels.006` |
| Walsh–Hadamard transforms | `aam.reduction.016` |
| Zeta and Möbius transforms | `aam.reduction.017` |
| Fast modular arithmetic | `aam.kernels.010`, `aam.kernels.011` |
| Advanced GCD and division algorithms | `aam.kernels.007`, `aam.kernels.008` |
| Automatic arithmetic crossover selection | `aam.kernels.017`, `aam.cost.010` |

## 5. Quantum-inspired classical mathematics

Exploit mathematical structure on classical hardware.

| Milestone | Canonical objectives |
|---|---|
| Exact tensor decomposition | `aam.quantum.001`, `aam.quantum.013` |
| Tensor trains | `aam.quantum.002` |
| Quantics tensor trains | `aam.quantum.003` |
| Matrix product states | `aam.quantum.002` |
| Tensor contraction optimization | `aam.quantum.004`, `aam.matrix.011` |
| Stabilizer mathematics | `aam.quantum.006` |
| ZX-calculus research | `aam.quantum.005` |
| Structured probability representations | `aam.quantum.007`, `aam.ai.007` |
| Hybrid sparse tensor networks | `aam.quantum.001`, `aam.storage.007` |
| Adaptive tensor rank and expansion control | `aam.quantum.012`, `aam.quantum.014` |

## 6. Symbolic computational intelligence

Discover and verify equivalent cheaper expressions.

| Milestone | Canonical objectives |
|---|---|
| Canonical mathematical expressions | `aam.types.014` |
| Algebraic cancellation | `aam.symbolic.005` |
| Common subexpression elimination | `aam.symbolic.004` |
| Polynomial factorization | `aam.symbolic.003`, `aam.symbolic.006` |
| Equality saturation | `aam.symbolic.001`, `aam.symbolic.002` |
| Constraint propagation | `aam.symbolic.009` |
| Proof-driven mathematical rewriting | `aam.symbolic.010` |
| Automatic differentiation | `aam.symbolic.011`, `aam.symbolic.012` |
| Bounded mathematical algorithm synthesis | `aam.synthesis.001`, `aam.synthesis.005` |
| Cost-based expression extraction | `aam.symbolic.017`, `aam.cost.008` |

## 7. Dependency-aware computation

Avoid recomputation of unchanged mathematical information.

| Milestone | Canonical objectives |
|---|---|
| Mathematical dependency analysis | `aam.incremental.003` |
| Incremental aggregates | `aam.reduction.018` |
| Incremental matrix operations | `aam.reduction.019` |
| Incremental tensor contraction | `aam.reduction.020` |
| Demand-driven computation | `aam.incremental.002` |
| Selective state recomputation | `aam.incremental.005` |
| Adaptive dependency storage | `aam.incremental.007` |
| Contract-aware result invalidation | `aam.incremental.009` |
| Automatic cache cost selection | `aam.incremental.008`, `aam.cost.007` |
| High-churn and no-change workload verification | `aam.incremental.011`, `aam.incremental.012` |

## 8. Advanced scientific mathematics

Reduce work while preserving scientific contracts.

| Milestone | Canonical objectives |
|---|---|
| Adaptive analytical integration | `aam.science.001` |
| Certified numerical integration | `aam.science.001`, `aam.science.017` |
| Adaptive time stepping | `aam.science.002` |
| Symplectic integration | `aam.science.003` |
| Implicit integration | `aam.science.004` |
| Multigrid methods | `aam.science.005` |
| Fast multipole methods | `aam.science.006` |
| Wavelet and spectral methods | `aam.science.008`, `aam.science.009` |
| Geometric algebra | `aam.science.011` |
| Conservation-aware physical computation | `aam.science.015`, `aam.science.016` |

## 9. Adaptive precision mathematics

Select precision under explicit mathematical contracts.

| Milestone | Canonical objectives |
|---|---|
| Exact algebraic numbers | `aam.types.003` |
| Symbolic mathematical constants | `aam.types.002` |
| Interval arithmetic | `aam.types.010` |
| Ball arithmetic | `aam.types.011` |
| Adaptive floating-point precision | `aam.types.009` |
| Mixed-precision calculations | `aam.types.012` |
| Certified numerical approximation | `aam.types.018` |
| Correctly rounded functions | `aam.types.013` |
| Automatic error propagation | `aam.verify.009`, `aam.science.017` |
| Precision and representation cost selection | `aam.cost.006`, `aam.cost.004` |

## 10. Automatic computational optimization

Unify EAM capabilities through proof-gated selection.

| Milestone | Canonical objectives |
|---|---|
| Mathematical algorithm recognition | `aam.reduction.021` |
| Whole-problem transformation | `aam.synthesis.005`, `aam.synthesis.007` |
| Hardware-aware cost models | `aam.cost.001`, `aam.cost.002`, `aam.cost.003` |
| Automatic algorithm crossover selection | `aam.cost.010` |
| Operation fusion | `aam.matrix.012`, `compiler.009` |
| CPU and GPU selection | `hardware.009`, `aam.matrix.013`, `aam.matrix.014` |
| Data movement elimination | `aam.cost.005`, `memory.007` |
| Parallel computation selection | `hardware.004`, `aam.cost.003` |
| Proof-gated automatic optimization | `aam.synthesis.007`, `aam.verify.003` |
| Cross-platform native performance verification | `testing.003`, `testing.006`, `aam.verify.008` |

## 11. Adaptive residue number systems

Retain exact modular representations over arithmetic chains, only where proven bounds and total cost justify them. Residues alone do not identify an unbounded integer: extending an ambiguous base cannot recover lost information. Preserve checked conversion and general integer semantics.

| Milestone | Canonical objectives |
|---|---|
| Adaptive residue bases and certified capacity | `aam.residue.001` |
| Persistent residue arithmetic | `aam.residue.002` |
| Bound propagation and deferred reconstruction | `aam.residue.003` |
| Adaptive residue expansion and base conversion | `aam.residue.004` |
| Residue comparison and division boundaries | `aam.residue.005` |
| Parallel residue realization | `aam.residue.006` |
| Automatic residue representation selection | `aam.residue.007` |
| Unbounded adaptive residue reconstruction | `aam.residue.008` |

## First implementation batch

Generalized polynomial summation; polynomial matrix operators; linear recurrence acceleration; exact structured matrix contraction; incremental aggregates. Reuse shared checked contracts, existing EAM calculators, compiler facts and adaptive memory. Research prototypes are not native verification.

## Acceptance and engineering process

Research alternatives; derive exact identities or certified bounds; compare independent implementations; implement shared reusable functions; verify domain boundaries, failures, effects, ownership and budgets; measure native execution time, arithmetic work, memory and scalability; integrate automatic selection only when validated. Include setup and conversion costs and unfavorable cases. Do not equate classical tensor methods with physical quantum acceleration.
