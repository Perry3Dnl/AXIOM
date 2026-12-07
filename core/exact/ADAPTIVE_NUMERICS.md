# Adaptive exact numerics

Status: incremental implementation, not a new language contract.

Mathematical semantics determine the value; representation and execution strategy are optimizer decisions. No arbitrary fixed language width for exact integers. Resource exhaustion is explicit; never silently wrap or approximate. Explicit fixed-width/approximate contracts, where supported, retain their semantics.

## Existing foundations and gaps

- axiom_adapter/axiom_num.c already implements signed variable-length integers with 32-bit limbs and some hardware fast paths. Limb width is an implementation choice, not a mathematical limit.
- axiom_memory is a separate deterministic allocation prototype, not yet integrated with all numerical paths.
- Direct native profiles have bounded scalar/rational paths. Hosted arbitrary precision is not evidence that native has equivalent support.
- core/exact/root2.axc and ui/apps/quantum/qsim.axc use bounded coefficients; the simulator is an application, not a first-class quantum type.

## Migration

1. Specialize existing arithmetic by operand magnitude, preserving exact results and the existing API. Initial multiplication change skips zero products and handles single-limb products in a machine word.
2. Measure allocations and throughput; investigate inline small values, reusable scratch space, capacity tracking, and limb width by target. Do not change ABI without auditing callers.
3. Define shared integer lowering contracts for hosted and native, including promotion on overflow, ownership, failure atomicity and budget behavior. Implement and test x64 and ARM64 paths without requiring a hosted interpreter.
4. Implement exact algebraic coefficient operations using the shared arbitrary-precision primitives; migrate quantum register storage and remove coefficient-width refusal only when equivalent safety is established. Exponential state-vector memory remains; investigate sparse and stabilizer paths where semantics permit.
5. Apply proven algebraic simplification, deferred normalization, operation fusion and parallel execution across applications. Preserve observable failures, side effects, measurement and resource contracts.

## Acceptance

Differential tests against independent integer and algebraic oracles, zero/sign/limb boundaries, allocation failure and lifetime tests, hosted/native parity and benchmarks split by operand size and workload. Report both wins and regressions. No speed claim without measurement. No new tracing GC or mandatory execution layer.
